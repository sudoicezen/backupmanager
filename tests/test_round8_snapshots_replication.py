"""Round 8, snapshots and replication: each fix is run — the generated script with stand-in tools, the function, or the
headless app. Nothing here needs Btrfs, ZFS, root or a network."""
import asyncio
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from conftest import load_bm

BM = load_bm()
needs_bash = pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")


def _tools(folder: Path, **tools) -> Path:
    folder.mkdir(exist_ok=True)
    for name, text in tools.items():
        p = folder / name.replace("_", "-")
        p.write_text("#!/bin/bash\n" + text)
        p.chmod(0o755)
    return folder


# ---------------------------------------------------------------- Btrfs replication (1, 2, 3)
BTRFS = r'''
case "$1 $2" in
  "subvolume snapshot") mkdir "$5" && tar -C "$4" --exclude=./.bmrep -cf - . | tar -C "$5" -xf - ;;
  "subvolume delete") for X; do :; done; [ -d "$X" ] || exit 1; rm -rf -- "$X" ;;
  "subvolume list") [ -n "$SUBVOLS" ] && printf '%s\n' "$SUBVOLS"; exit 0 ;;
  "send "*) for X; do :; done; tar -cf - "$X" ;;
  "receive "*) T=$(mktemp -d "$2/.rx-XXXX"); tar -C "$T" -xf - || exit 1
      N=$(ls "$T"); [ -e "$2/$N" ] && { rm -rf "$T"; echo "File exists" >&2; exit 1; }
      [ -n "$CUT" ] && { mv "$T/$N" "$2/$N"; rm -rf "$T"; kill -9 $(cat "$CUT"); exit 1; }
      mv "$T/$N" "$2/$N"; rm -rf "$T" ;;
esac
'''


class Rep:
    """Generated Btrfs replication scripts, with btrfs, ssh, sudo, the clock and "who owns this folder" stood in for."""

    def __init__(self, tmp):
        self.tmp = tmp
        real_stat, real_date = shutil.which("stat"), shutil.which("date")
        self.bin = _tools(tmp / "bin", btrfs=BTRFS, ssh='[ -e "$SSHDOWN" ] && exit 255\nexec bash -c "${@: -1}"\n',
                          sudo='[ "$1" = -n ] && shift\nexec "$@"\n',
                          stat=f'[ "$*" = "-c %u ." ] && {{ echo 0; exit; }}\nexec {real_stat} "$@"\n',
                          date=f'exec {real_date} -d "@$(( 1790000000 + ${{AT:-0}} ))" "$@"\n', sync="exit 0\n",
                          findmnt='for X; do :; done; [ "$X" = "$OWN_DISK" ] && echo disk-2 || echo disk-1\n')
        self.there = tmp / "there"
        self.there.mkdir()

    def script(self, name, src, **kw):
        job = {"name": name, "fs": "btrfs", "source": str(src), "host": "nas", "user": "bk", "key_file": "/k",
               "target": str(self.there), "keep": 3, "remote_sudo": True, **kw}
        return BM.rep_script(job)

    def run(self, text, hours, **env):
        return subprocess.run(["bash", "-c", text], capture_output=True, text=True, timeout=60, env={
            **os.environ, "PATH": f"{self.bin}:{os.environ['PATH']}", "AT": str(int(hours * 3600)), "BM_WATCHDOG_MIN": "0",
            "SSHDOWN": str(self.tmp / "DOWN"), **env})

    def copies(self):
        return sorted(p.name for p in self.there.glob("bmrep-*"))


@needs_bash
def test_btrfs_two_jobs_in_one_folder_keep_their_own_copies(tmp_path):
    rep = Rep(tmp_path)
    for n in ("home", "data"):
        (tmp_path / n).mkdir()
        (tmp_path / n / "who").write_text(n)
    home, data = rep.script("home", tmp_path / "home"), rep.script("data", tmp_path / "data")
    (rep.there / "bmrep-20200101-000000").mkdir()             # (another computer's)
    for h in (0, 1):
        r = rep.run(home, h)
        assert r.returncode == 0, r.stdout + r.stderr
    for h in range(2, 8):
        r = rep.run(data, h)
        assert r.returncode == 0 and "couldn't prune" not in r.stdout, r.stdout + r.stderr
    who = [(rep.there / c / "who").read_text() for c in rep.copies() if (rep.there / c / "who").exists()]
    assert sorted(who) == ["data"] * 3 + ["home"] * 2, "each job's clean-up leaves the other's copies"
    assert (rep.there / "bmrep-20200101-000000").is_dir()
    r = rep.run(home, 9)
    assert "incremental: " in r.stdout, r.stdout
    # both in the same second: neither takes the other's name
    assert rep.run(home, 10).returncode == 0 and rep.run(data, 10).returncode == 0
    assert len({c[:21] for c in rep.copies()[-2:]}) == 1


@needs_bash
def test_btrfs_after_days_with_the_clock_ahead_new_copies_stay(tmp_path):
    rep = Rep(tmp_path)
    src = tmp_path / "home"
    src.mkdir()
    s = rep.script("home", src)
    for h in range(4):
        assert rep.run(s, 400 * 24 + h).returncode == 0
    for h in range(3):
        (src / "new").write_text(str(h))
        r = rep.run(s, h)
        assert r.returncode == 0, r.stdout + r.stderr
        news = [(rep.there / c / "new").read_text() for c in rep.copies() if (rep.there / c / "new").exists()]
        assert str(h) in news, "the one just sent is there"
        assert len(rep.copies()) == 3
    assert sorted(news) == ["0", "1", "2"]
    here = sorted(p.name for p in (tmp_path / ".bmrep-home").glob("bmrep-*"))
    assert here == rep.copies()
    assert re.search(r"incremental: (\S+)", r.stdout).group(1) == here[1], "built on the last one sent"


@needs_bash
def test_btrfs_a_job_from_before_the_list_and_a_cut_off_run(tmp_path):
    rep = Rep(tmp_path)
    src, snaps = tmp_path / "home", tmp_path / ".bmrep-home"
    src.mkdir()
    snaps.mkdir(mode=0o700)
    old = [f"bmrep-2026010{i}-000000" for i in range(1, 4)]
    for o in old:                                             # (as an older version's script left them)
        (snaps / o).mkdir()
        (rep.there / o).mkdir()
    (snaps / ".sent-ok-home").write_text("\n".join(old) + "\n")
    s = rep.script("home", src)
    r = rep.run(s, 0)
    assert r.returncode == 0 and f"incremental: {old[-1]}" in r.stdout, r.stdout + r.stderr
    assert old[0] not in rep.copies() and len(rep.copies()) == 3
    # killed while sending: its half copy there goes at the next run, the whole ones stay
    pid = tmp_path / "pid"
    cut = subprocess.run(["bash", "-c", f"echo $$ > {pid}\n" + s], capture_output=True, text=True, timeout=60, env={
        **os.environ, "PATH": f"{rep.bin}:{os.environ['PATH']}", "AT": "3600", "BM_WATCHDOG_MIN": "0", "CUT": str(pid)})
    assert cut.returncode != 0 and len(rep.copies()) == 4
    half = rep.copies()[-1]
    whole = rep.copies()[:-1]
    r = rep.run(s, 2)
    assert r.returncode == 0 and half not in rep.copies(), r.stdout + r.stderr
    assert rep.copies()[:2] == whole[1:] and len(rep.copies()) == 3


@needs_bash
def test_btrfs_disk_mounted_at_its_own_folder(tmp_path):
    rep = Rep(tmp_path)
    src = tmp_path / "data"
    src.mkdir()
    (src / "f").write_text("x")
    s = rep.script("data", src)
    for h in range(2):
        r = rep.run(s, h, OWN_DISK=str(src), SUBVOLS="ID 260 gen 9 top level 5 path .bmrep/bmrep-20260101-000000\n"
                                                     "ID 261 gen 9 top level 5 path photos")
        assert r.returncode == 0, r.stdout + r.stderr
    assert len(list((src / ".bmrep").glob("bmrep-*"))) == 2 and not (tmp_path / ".bmrep-data").exists()
    assert "each needs its own): photos\n" in r.stdout and len(rep.copies()) == 2


def test_replication_lists_go_with_a_rename_and_with_removal(monkeypatch):
    ran = []
    monkeypatch.setattr(BM.subprocess, "run", lambda c, *a, **k: ran.append(c) or subprocess.CompletedProcess(c, 0, "", ""))
    job = {"name": "a", "fs": "btrfs", "source": "/mnt/data", "target": "/b", "host": "nas", "user": "x"}
    BM.remove_replication(job, "b")
    assert ["sudo", "-n", "mv", "-f", "--", "/mnt/.bmrep-data/.sent-there-a", "/mnt/.bmrep-data/.sent-there-b"] in ran
    ran.clear()
    BM.remove_replication(job)
    gone = [c[-1] for c in ran if c[2:4] == ["rm", "-f"]]
    assert "/mnt/data/.bmrep/.sent-ok-a" in gone and "/mnt/.bmrep-data/.sending-a" in gone


# ---------------------------------------------------------------- a mount point moved (4, 15)
def test_moved_folder_names_and_moves_every_job(monkeypatch):
    made = []
    monkeypatch.setattr(BM, "install_pbs_job", lambda j: made.append(("pbs", j["sources"])) or (True, "ok"))
    monkeypatch.setattr(BM, "generate_snapshot_job", lambda j: made.append(("snap", j["target"], j["dest_dir"])) or (True, "ok"))
    monkeypatch.setattr(BM, "save_state", lambda st: None)

    def state():
        return {"pbs_jobs": [{"name": "p", "sources": ["/mnt/Größe/a"], "repository": "u@pbs@h:d"}],
                "replications": [{"name": "r", "fs": "btrfs", "source": "/mnt/Größe/sub", "target": "/x"},
                                 {"name": "other", "fs": "btrfs", "source": "/home", "target": "/mnt/Größe"}],
                "snapshot_jobs": [{"name": "s", "fs": "btrfs", "target": "/mnt/Größe", "dest_dir": "/mnt/Größe/.snapshots"}]}
    st = state()
    users = "\n".join(BM.path_users(st, "/mnt/Größe"))
    assert "Proxmox Backup job p" in users and "replication r" in users and "snapshot schedule s" in users
    assert "other" not in users, "the target is a folder on the other computer"
    rep = "\n".join(BM.move_path_everywhere(st, "/mnt/Größe", "/srv/data", True))
    assert made == [("snap", "/srv/data", "/srv/data/.snapshots"), ("pbs", ["/srv/data/a"])]
    assert st["snapshot_jobs"][0]["target"] == "/srv/data" and st["pbs_jobs"][0]["sources"] == ["/srv/data/a"]
    assert "⚠️ replication r" in rep and st["replications"] == state()["replications"]
    st = state()
    rep = "\n".join(BM.move_path_everywhere(st, "/mnt/Größe", "/srv/data", False))      # (no sudo: nothing half-changed)
    assert "⚠️ snapshot schedule s" in rep and st["snapshot_jobs"] == state()["snapshot_jobs"]


# ---------------------------------------------------------------- Proxmox Backup: a disk that isn't mounted (x1)
@needs_bash
def test_proxmox_backup_never_prunes_for_an_unmounted_disk(tmp_path, monkeypatch):
    monkeypatch.setattr(BM, "alert_call_bash", lambda args, env="": f"echo ALERT {args}")
    a, b = tmp_path / "usb disk", tmp_path / "docs"
    for d in (a, b):
        d.mkdir()
        (d / "f").write_text("x")
    log, tab = tmp_path / "log", tmp_path / "fstab"
    tab.write_text("")
    bins = _tools(tmp_path / "bin", proxmox_backup_client=f'printf "%s|" "$@" >> {log}; echo >> {log}\n',
                  findmnt=f'case "$*" in "-srn -o TARGET") cat {tab} ;; *-M*) exit 1 ;; *-T*) echo / ;; esac\n')

    def run(name, *src):
        log.write_text("")
        r = subprocess.run(["bash", "-c", BM.pbs_script({"name": name, "sources": [str(s) for s in src], "repository": "u@pbs@h:d",
                                                         "password_file": "/p", "keep": {"daily": 7}})],
                           capture_output=True, text=True, timeout=60, env={**os.environ, "PATH": f"{bins}:{os.environ['PATH']}"})
        return r, log.read_text()
    r, did = run("one", a)
    assert r.returncode == 0 and "backup|" in did and "prune|" in did, r.stdout + r.stderr
    (a / "f").unlink()                                       # (its disk isn't mounted: an empty folder)
    (a / ".sync").write_text("")
    r, did = run("one", a)
    assert r.returncode == 1 and did == "" and "ALERT" in r.stdout and "disk mounted" in r.stdout
    (a / "f").write_text("x")
    run("two", a, b)
    (a / "f").unlink()
    r, did = run("two", a, b)
    assert r.returncode == 0 and "docs.pxar:" in did and "usb_disk.pxar" not in did and "prune" not in did, did
    assert "folder(s) skipped" in r.stdout and "NOT thinned" in r.stdout
    r, did = run("two", a, b)
    assert "folder(s) skipped" not in r.stdout and "prune" not in did, "said once, then weekly"
    (a / "f").write_text("x")
    r, did = run("two", a, b)
    assert "usb_disk.pxar" in did and "prune" in did
    (a / "f").unlink()
    # a first run with this script: nothing known of the folder, but /etc/fstab puts a disk there
    tab.write_text(str(a).replace(" ", "\\x20") + "\n")
    r, did = run("three", a, b)
    assert "usb_disk.pxar" not in did and "prune" not in did, did
    assert "no disk is mounted there" in r.stdout and "rm -f" not in r.stdout, "that advice wouldn't help here"
    tab.write_text("")
    r, did = run("four", a, b)                                # (empty from the start, no disk missing: fine)
    assert "usb_disk.pxar" in did and "prune" in did
    r, did = run("five", a)                                   # (nothing but empty folders: saved, nothing removed)
    assert r.returncode == 0 and "usb_disk.pxar" in did and "prune" not in did


# ---------------------------------------------------------------- headless helpers
def _app(bm, body):
    async def go():
        app = bm.BackupManagerApp()
        async with app.run_test(size=(140, 45)) as pilot:
            await pilot.pause(0.5)
            await body(app, pilot)
    asyncio.run(go())


def _forms(app, monkeypatch):
    """What would open: (window, what its answer goes to); and what's said."""
    opened, said = [], []
    monkeypatch.setattr(app, "push_screen", lambda scr, cb=None, **k: opened.append((scr, cb)))
    monkeypatch.setattr(app, "_result", lambda t, ok, text="", **k: said.append((ok, text)))
    return opened, said


# ---------------------------------------------------------------- sending an encrypted dataset (5)
@pytest.mark.parametrize("answer,flag", [((0, "aes-256-gcm\n"), "-w"), ((0, "off\n"), "-c"),
                                         ((2, "bad property list: invalid property 'encryption'"), "-c"), ((124, ""), None)])
def test_encrypted_dataset_is_sent_encrypted(bm, monkeypatch, tmp_path, answer, flag):
    async def body(app, pilot):
        opened, said = _forms(app, monkeypatch)
        real = bm._run_quiet
        monkeypatch.setattr(bm, "_run_quiet", lambda c, *a, **k: answer if c[:2] == ["zfs", "get"] else real(c, *a, **k))
        monkeypatch.setattr(app, "_zsnap_selected", lambda: {"name": "tank/secret@s1"})
        monkeypatch.setattr(app, "require_dep_ids", lambda *a, **k: True)
        ran = []
        monkeypatch.setattr(bm.subprocess, "run", lambda c, *a, **k: ran.append(c) or subprocess.CompletedProcess(c, 1, "", ""))
        monkeypatch.setattr("builtins.input", lambda *a: "")
        app._snap_send("zfs")
        if flag is None:
            assert not opened and said and not said[0][0]
            return
        form, cb = opened[0]
        assert ("passphrase" in str(form.fields)) == (flag == "-w")
        cb({"dest": str(tmp_path / "out.zst")})
        cmd = next(c[-1] for c in ran if c[0] == "bash")
        assert f"zfs send {flag} tank/secret@s1" in cmd
    _app(bm, body)


# ---------------------------------------------------------------- the forecast of an unplugged drive (6)
def test_no_forecast_for_a_drive_that_isnt_mounted(monkeypatch):
    now = BM.time.time()
    st = {"restic_jobs": [{"name": "usb", "repo": "/mnt/nobody-here-usb/repo", "source": "/s", "password_file": "/p"}],
          "repo_sizes": {"restic:usb": {"bytes": 2e9, "history": [[now - 10 * 86400, 1e9], [now - 5 * 86400, 1.5e9], [now, 2e9]]}}}
    monkeypatch.setattr(BM, "_free_bytes", lambda d: 5 * 10**8)
    monkeypatch.setattr(BM, "dest_not_mounted", lambda d: True)
    row = BM.disk_forecast(st)[0]
    assert row["days"] is None and row["free"] is None and "full in" not in BM.forecast_text([row])
    monkeypatch.setattr(BM, "dest_not_mounted", lambda d: False)
    assert BM.disk_forecast(st)[0]["days"] is not None


# ---------------------------------------------------------------- what uses a remote; renaming one (7, 14)
def test_remote_users_include_backrest_plans_and_config_backups(bm):
    st = {"backrest_jobs": [{"name": "plan", "plan_id": "plan", "uri": "/r", "merged_plans": [{"name": "m", "uri": "rclone:nas:b"}]},
                            {"name": "own", "plan_id": "own", "uri": "rclone:nas:c", "rclone_conf": "/root/other.conf"}],
          "cfgbak_jobs": [{"name": "cfg", "dests": [{"source": "nas:"}]}, {"name": "no", "dests": [{"source": "/usb"}]}]}
    deps = BM.find_remote_dependents(st, "nas:")
    assert [j["name"] for j in deps["backrest"]] == ["plan"] and [j["name"] for j in deps["cfgbak"]] == ["cfg"]

    async def body(app, pilot):
        box = bm.RemoteRemovalModal(deps)
        app.push_screen(box)
        await pilot.pause(0.5)
        text = "\n".join(str(w.render()) for w in box.query(bm.Label))
        assert "Backrest plan plan" in text and "config backup cfg" in text and "No mount services" not in text
        assert not box.query("#remove-cascade"), "those two are only named"
    _app(bm, body)


def test_renaming_a_remote_leaves_one_that_ends_the_same(monkeypatch, tmp_path):
    conf = tmp_path / "rclone.conf"
    conf.write_text("[gdrive]\ntype = drive\n\n[my drive]\ntype = drive\n")
    monkeypatch.setattr(BM, "rclone_config_path", lambda: conf)
    monkeypatch.setattr(BM, "apply_sync_job", lambda st, upd, j: (True, "ok"))
    st = {"syncs": [{"id": "a", "source": "/a", "dest": "my drive:x", "dests": ["my drive:x", "rclone:my drive:y"]},
                    {"id": "b", "source": "/b", "dest": "drive:x", "dests": ["drive:x", "rclone:drive:y"]}]}
    BM.rename_remote_everywhere(st, "drive", "gdrive", True)
    assert st["syncs"][0]["dests"] == ["my drive:x", "rclone:my drive:y"]
    assert st["syncs"][1]["dests"] == ["gdrive:x", "rclone:gdrive:y"]


# ---------------------------------------------------------------- forms (3, 8, 11)
def test_forms_say_no_instead_of_failing(bm, monkeypatch):
    async def body(app, pilot):
        opened, said = _forms(app, monkeypatch)
        app.state["ssh_hosts"] = [{"user": "bk", "host": "nas", "key_file": "/k"}]
        app._rep_new("btrfs")
        form = opened.pop()[0]
        v = {"name": "r", "source": "/", "target": "/b", "keep": "7", "host": "0", "schedule": "hourly", "sudo": True}
        assert "/home" in form.validate(v) and form.validate({**v, "source": "/home"}) is None
        assert form.validate({**v, "source": "/home", "target": "/"})
        monkeypatch.setattr(bm, "syncthing_cli", lambda *a: pytest.fail("nothing may be shared"))
        app.st_status = {"running": True, "id": "X", "devices": []}
        app._st_share()
        assert opened, said
        opened.pop()[1]({"path": "/proc/nope/Sync", "label": "S", "dev": "AAAAAAA", "newid": "", "newname": "", "ver": False})
        assert said and said[-1][0] is False and "/proc/nope/Sync" in said[-1][1]
    _app(bm, body)


def test_a_second_job_on_one_server_gets_its_own_repository(bm, monkeypatch):
    monkeypatch.setattr(bm, "generate_restic_backup_files", lambda j, st: (True, "ok"))

    async def body(app, pilot):
        opened, said = _forms(app, monkeypatch)
        shown = []
        monkeypatch.setattr(app, "_show_text", lambda t, text, *a, **k: shown.append(text))
        monkeypatch.setattr(app, "_run_terminal_steps", lambda *a, **k: True)
        monkeypatch.setattr(app, "_regenerate_job", lambda k, j: (True, "ok"))
        monkeypatch.setattr(app, "refresh_all", lambda: None)
        jobs = [{"name": n, "repo": f"/r/{n}", "source": "/s", "password_file": f"/pw/{pw}"}
                for n, pw in (("one", "1"), ("data", "2"), ("same", "1"))]
        app.state.update(restic_jobs=jobs, ssh_hosts=[{"user": "bk", "host": "nas", "key_file": "/k"}], rest_servers=[],
                         backup_jobs=[{"name": "b1", "engine": "borg", "repo": "/b1", "source": "/s", "password_file": "/pw/3"},
                                      {"name": "b2", "engine": "borg", "repo": "/b2", "source": "/s", "password_file": "/pw/4"}])
        base = {"host": "0", "data": "/srv/restic", "port": "8000", "user": "pc", "ao": True}
        for n in ("one", "data", "same", "data"):
            app._srv_rest_new()
            opened.pop()[1]({**base, "job": n})
        extra = lambda j: [r["repo"] for r in j.get("extra_repos", [])]  # noqa: E731
        assert extra(jobs[0]) == extra(jobs[2]) == ["rest:http://nas:8000/pc/"]
        assert extra(jobs[1]) == ["rest:http://nas:8000/pc/job-data/"], "its own place, and added once"
        env = [Path(j["extra_repos"][0]["env_file"]).read_text() for j in jobs]
        assert "/pc/job-data/" in env[1] and env[0] == env[2] and "/pc/\n" in env[0].replace("'", "")
        pw = lambda t: re.search(r"://pc:([^@]+)@", t).group(1)  # noqa: E731
        assert pw(env[0]) == pw(env[1]), "a new password reaches every job under that login"
        app._srv_rest_new()
        opened.pop()[1]({**base, "ao": False, "job": "data"})
        assert len(jobs[1]["extra_repos"]) == 1 and jobs[1]["extra_repos"][0]["append_only"] is False
        # a provider
        for n in ("restic:one", "restic:data"):
            app._srv_provider()
            opened.pop()[1]({"pid": "hetzner", "user": "u1", "host": "", "job": n})
        assert extra(jobs[1])[-1] == extra(jobs[0])[-1] + "-job-data"
        for n in ("borg:b1", "borg:b2"):
            app._srv_provider()
            opened.pop()[1]({"pid": "borgbase", "user": "abcd", "host": "", "job": n})
        assert len(extra(app.state["backup_jobs"][0])) == 1 and extra(app.state["backup_jobs"][1]) == []
        assert said[-1][0] is False and "b1" in said[-1][1]
    _app(bm, body)


# ---------------------------------------------------------------- the daily disk check (9, 10)
@needs_bash
def test_disk_check_reports_a_sleeping_disks_problem_once(tmp_path):
    text = BM.disk_health_script({})
    st = tmp_path / "state"
    st.mkdir()
    out, plan = tmp_path / "out", tmp_path / "plan"
    text = text.replace("STATE=/var/lib/backupmanager;", f"STATE={st};").replace(
        "MSG=(); SIGS", f'bm_outbox() {{ echo "[$1$4] $3" >> {out}; }}\nMSG=(); SIGS', 1)
    bins = _tools(
        tmp_path / "bin",
        lsblk=f'. {plan}\ncase "$*" in *SERIAL*) case "$*" in *$DISK*) echo SER1 ;; *) echo SER2 ;; esac ;;\n'
              '*) echo "/dev/zd0 disk"; echo "/dev/mmcblk0 disk"; echo "/dev/sdz disk"; [ "$IS" != gone ] && echo "$DISK disk" ;; esac\n',
        smartctl=f'. {plan}\ncase "$*" in *zd0*|*mmcblk0*) exit 1 ;; *sdz*) exit 0 ;; esac\n'
                 'case "$IS" in asleep) exit 7 ;; bad*) echo "  5 Realloc x x x x x x x ${IS#bad}" ;; esac\nexit 0\n',
        zpool='echo "all pools are healthy"\n', btrfs="exit 0\n", findmnt="exit 0\n")

    def run(now, disk="/dev/sdb"):
        out.write_text("")
        plan.write_text(f"IS={now}; DISK={disk}\n")
        for f in st.glob("disk-unreadable-*"):
            os.utime(f, (1, 1))                            # (a week and more)
        r = subprocess.run(["bash", "-c", text, "x", ""], capture_output=True, text=True, timeout=60,
                           env={**os.environ, "PATH": f"{bins}:{os.environ['PATH']}"})
        assert r.returncode == 0, r.stdout + r.stderr
        return out.read_text()
    first = run("bad12")
    assert "/dev/sdb: 12 reallocated sectors" in first
    for now in ("asleep", "bad12", "gone", "bad12", "asleep"):
        assert run(now) == "", now
    assert run("bad12", "/dev/sdc") == "", "another name today, the same disk and problem"
    assert "13 reallocated" in run("bad13")
    assert "ok" in run("fine") and run("asleep") == "" and "12 reallocated" in run("bad12")
    assert not [f.name for f in st.iterdir() if "zd0" in f.name or "mmcblk" in f.name]


@needs_bash
def test_disk_check_after_an_update_doesnt_repeat_what_was_reported(tmp_path):
    """The note of what was reported, as an older script wrote it, still counts."""
    text = BM.disk_health_script({})
    st = tmp_path / "state"
    st.mkdir()
    line = "⚠️ /dev/sdb: 12 reallocated sectors"
    sig = subprocess.run("md5sum | cut -c1-12", shell=True, input=line + "\n", capture_output=True, text=True).stdout
    (st / "disk-health.sig").write_text(sig)
    out = tmp_path / "out"
    text = text.replace("STATE=/var/lib/backupmanager;", f"STATE={st};").replace(
        "MSG=(); SIGS", f'bm_outbox() {{ echo "$3" >> {out}; }}\nMSG=(); SIGS', 1)
    bins = _tools(tmp_path / "bin", lsblk='case "$*" in *SERIAL*) echo S ;; *) echo "/dev/sdb disk" ;; esac\n',
                  smartctl='echo "  5 Realloc x x x x x x x 12"\n', zpool="exit 0\n", btrfs="exit 0\n", findmnt="exit 0\n")
    for _ in range(2):
        subprocess.run(["bash", "-c", text, "x", ""], capture_output=True, text=True, timeout=60, check=True,
                       env={**os.environ, "PATH": f"{bins}:{os.environ['PATH']}"})
        assert not out.exists()


@needs_bash
def test_disk_check_reports_what_comes_back_while_a_bad_disk_is_unplugged(tmp_path):
    """A pool's problem that went away and came back is news, also when a disk with a known problem isn't here."""
    st, out, plan, box = (tmp_path / n for n in ("state", "out", "plan", "box"))
    st.mkdir()
    box.mkdir()
    text = BM.disk_health_script({}).replace("STATE=/var/lib/backupmanager;", f"STATE={st};").replace(
        "MSG=(); SIGS", f'bm_outbox() {{ [ -d {box} ] || return 1; echo "[$1$4] $3" >> {out}; }}\nMSG=(); SIGS', 1)
    bins = _tools(tmp_path / "bin",
                  lsblk=f'. {plan}\ncase "$*" in *SERIAL*) echo S ;; *) [ "$HERE" = 1 ] && echo "/dev/sdb disk" ;; esac\nexit 0\n',
                  smartctl='echo "  5 Realloc x x x x x x x 12"\n',
                  zpool=f'. {plan}\n[ "$POOL" = bad ] && echo "pool tank DEGRADED" || echo "all pools are healthy"\n',
                  btrfs="exit 0\n", findmnt="exit 0\n")

    def run(here, pool):
        out.write_text("")
        plan.write_text(f"HERE={here}; POOL={pool}\n")
        r = subprocess.run(["bash", "-c", text, "x", ""], capture_output=True, text=True, timeout=60,
                           env={**os.environ, "PATH": f"{bins}:{os.environ['PATH']}"})
        return r.returncode, out.read_text()
    assert "12 reallocated" in run(1, "ok")[1]
    assert "DEGRADED" in run(0, "bad")[1] and run(0, "bad") == (0, "")
    assert run(0, "ok") == (0, "")
    assert "DEGRADED" in run(0, "bad")[1], "it came back"
    assert run(0, "ok") == (0, "") and run(1, "ok") == (0, ""), "the disk is back with what was reported"
    # couldn't be handed over: the disk's problem isn't taken for a reported one later
    for f in st.iterdir():
        f.unlink()
    assert "DEGRADED" in run(0, "bad")[1]
    box.rmdir()
    assert run(1, "bad")[0] == 1
    box.mkdir()
    run(0, "ok")
    assert "12 reallocated" in run(1, "ok")[1]


# ---------------------------------------------------------------- the restic form opened again (12)
def test_the_advanced_choice_survives_a_wrong_password(bm, monkeypatch):
    async def body(app, pilot):
        opened, _said = _forms(app, monkeypatch)
        monkeypatch.setattr(app, "_check_repo_then", lambda *a, **k: a[-1]("wrong password"))
        app.state["restic_jobs"] = []
        res = {"name": "n", "source": "/s", "sources": ["/s"], "repo": "/r", "schedule": "manual", "keep_daily": 7, "keep_weekly": 4,
               "keep_monthly": 6, "excludes": "", "raw_pass": "x", "adv": {"hold_days": 0}}
        app._save_restic_entry(res)
        assert opened[-1][0].adv == {"hold_days": 0}
    _app(bm, body)


# ---------------------------------------------------------------- a Btrfs disk with a space in its name (13)
def test_scrub_list_decodes_mount_paths(monkeypatch):
    asked = []

    def quiet(cmd, *a, **k):
        asked.append(cmd)
        if cmd[0] == "findmnt":
            return 0, "/mnt/My\\x20Disk /dev/sdb1\n/mnt/Gr\\xc3\\xb6\\xc3\\x9fe /dev/sdc1\n"
        if cmd[0] == "systemd-escape":
            return 0, "OLD" if "\\x20" in cmd[-1] else "NEW"
        return (0, "Scrub started:    Mon\nError summary:    csum=3\n") if cmd[:1] == ["btrfs"] else (1, "")
    monkeypatch.setattr(BM, "_run_quiet", quiet)
    monkeypatch.setattr(BM.shutil, "which", lambda n: "/x" if n == "btrfs" else None)
    monkeypatch.setattr(BM, "run_systemctl_system_enabled", lambda u: "scrub-btrfs-OLD" in u)
    a, b = BM.scrub_targets()
    assert a["target"] == "/mnt/My Disk" and a["problem"] and a["last"] == "Mon" and a["schedule"] == "monthly (backupmanager)"
    assert b["target"] == "/mnt/Größe" and ["btrfs", "scrub", "status", "/mnt/Größe"] in asked
    monkeypatch.setattr(BM, "_run_quiet", lambda *a, **k: (0, "/srv/My\\x20Disk\n"))
    assert BM.btrfs_nested_mounts("/srv") == ["/srv/My Disk"]


# ---------------------------------------------------------------- rebuild the index on an older restic (16)
@pytest.mark.parametrize("version,args", [((0, 14, 0), ["rebuild-index"]), ((0, 16, 4), ["repair", "index"])])
def test_rebuild_index_fits_the_restic_here(bm, monkeypatch, version, args):
    async def body(app, pilot):
        monkeypatch.setattr(bm, "restic_version", lambda: version)
        monkeypatch.setattr(app, "_table_row", lambda *a: {"repo": "/r", "ctx": {"pass_file": "/p", "sudo": False}})
        did = []
        monkeypatch.setattr(app, "_repo_act", lambda e, what, a, *r, **k: did.append(a))
        items = dict(app._repos_row_menu())
        next(fn for t, fn in items.items() if "Rebuild the index" in t)()
        assert did == [args]
        assert any("Repair damaged" in t for t in items) == (version >= (0, 16, 0))
    _app(bm, body)


# ---------------------------------------------------------------- ZFS replication: cut off, or two at once
ZFS = r'''
D=$ZDIR; mkdir -p "$D"; s() { tr '/@#' '___' <<<"$1"; }
case "$1" in
  snapshot) [ -e "$D/snap.$(s "$2")" ] && { echo "dataset already exists" >&2; exit 1; }; : > "$D/snap.$(s "$2")"; echo "snapshot $2" >> "$D/log" ;;
  bookmark) : > "$D/book.$(s "$3")"; echo "bookmark $3" >> "$D/log" ;;
  destroy) rm -f "$D/snap.$(s "${@: -1}")"; echo "destroy ${@: -1}" >> "$D/log" ;;
  send) echo "send ${@: -1}" >> "$D/log"; echo data ;;
  receive) cat >/dev/null; exit 1 ;;
  list) X="${@: -1}"; case "$X" in *@*|*"#"*) [ -e "$D/snap.$(s "$X")" ] || [ -e "$D/book.$(s "$X")" ] ;; back/*) true ;; *) exit 1 ;; esac ;;
  get) case "$*" in *receive_resume_token*) echo - ;; *encryption*) echo off ;; esac ;;
esac
'''


@needs_bash
def test_zfs_a_snapshot_is_noted_before_it_is_sent(tmp_path):
    """arena-zfs-2, -3: the connection dropped when the snapshot had just arrived: this side removed it, nothing here knew it
    any more, and every later run failed until the copy was rolled back by hand. (With real ZFS: tools/root-checks.sh.)"""
    b = _tools(tmp_path / "bin", zfs=ZFS, ssh='exec bash -c "${@: -1}"\n')
    text = BM.rep_script({"name": "r", "fs": "zfs", "source": "tank/data", "target": "nope", "host": "nas", "user": "bk", "keep": 3}).replace("/var/lib/backupmanager", str(tmp_path / "lib"))
    r = subprocess.run(["bash", "-c", text], capture_output=True, text=True, timeout=60, env={
        **os.environ, "PATH": f"{b}:{os.environ['PATH']}", "ZDIR": str(tmp_path / "z"), "BM_WATCHDOG_MIN": "0"})
    did = [ln.split()[0] for ln in (tmp_path / "z" / "log").read_text().splitlines()]
    assert r.returncode == 1 and did == ["snapshot", "bookmark", "send", "destroy"], r.stdout + r.stderr
    assert list((tmp_path / "z").glob("book.*")) and not list((tmp_path / "z").glob("snap.*"))


@needs_bash
def test_zfs_two_replications_in_the_same_second(tmp_path):
    """arena-zfs-1: the second one's snapshot had the same name: a red alert for nothing."""
    b = _tools(tmp_path / "bin", zfs=ZFS, ssh='exec bash -c "${@: -1}"\n', sleep="exit 0\n",
               date=f'[ "$1" = +%Y%m%d-%H%M%S ] || exec {shutil.which("date")} "$@"\nN=$(cat "$ZDIR.n" 2>/dev/null || echo 0); echo $((N + 1)) > "$ZDIR.n"; echo 20261218-00000$(( N / 2 ))\n')
    text = BM.rep_script({"name": "r", "fs": "zfs", "source": "tank/data", "target": "nope", "host": "nas", "user": "bk", "keep": 3}).replace("/var/lib/backupmanager", str(tmp_path / "lib"))
    (tmp_path / "z").mkdir()
    (tmp_path / "z" / "snap.tank_data_bmrep-20261218-000000").touch()        # (the other one's, made this very second)
    r = subprocess.run(["bash", "-c", text], capture_output=True, text=True, timeout=60, env={
        **os.environ, "PATH": f"{b}:{os.environ['PATH']}", "ZDIR": str(tmp_path / "z"), "BM_WATCHDOG_MIN": "0"})
    log = (tmp_path / "z" / "log").read_text()
    assert "snapshot tank/data@bmrep-20261218-000001" in log and "couldn't snapshot" not in r.stdout, r.stdout + r.stderr
    assert (tmp_path / "z" / "snap.tank_data_bmrep-20261218-000000").exists()
