"""Batch 3 (2026-12-17 on): the small findings about data, secrets, alerts and wrong information, each proven here."""
import json
import os
import re
import subprocess

import pytest

from conftest import load_bm

BM = load_bm()
LOGINS = [("rest:https://alex:p@ss@nas:8000/repo", "p@ss"), ("rest:https://alex:s3cr:t@nas/r", "s3cr:t"),
          ("s3:https://KEY:se cret@s3.example.invalid/b", "se cret"), ("rest:https://alex:plain@nas/r", "plain")]


def _fn(text: str, name: str) -> str:
    """One bash function, as the script has it."""
    m = re.search(rf"(?ms)^{name}\(\) \{{.*?^\}}\n", text) or re.search(rf"(?m)^{name}\(\) \{{.*\}};?[^\n]*\n", text)
    assert m, f"{name} isn't in the script"
    return m.group(0)


@pytest.mark.parametrize("addr,pw", LOGINS)
def test_a_password_with_an_at_sign_never_shows_in_a_jobs_alerts(addr, pw):
    """r2-backrest-7: the job scripts hid a login up to the FIRST @: of "p@ss" the "ss" went into root's log and every alert."""
    fn = _fn(BM.SOURCES_BASH, "bm_hide_login")
    out = subprocess.run(["bash", "-c", fn + 'bm_hide_login "$1"', "x", addr], capture_output=True, text=True).stdout
    assert pw not in out and pw.split("@")[-1] not in out.split("***@")[0] and "***@nas" in out or "***@s3." in out, out
    assert not re.search(r"(?:p@)?ss@|cr:t|se cret|plain", out), out
    from test_screens import _br_plan
    br = BM.br_script(dict(_br_plan("p", addr)))
    out = subprocess.run(["bash", "-c", _fn(br, "repo_show") + "repo_show"], capture_output=True, text=True,
                         env={**os.environ, "RESTIC_REPOSITORY": addr}).stdout.strip()
    assert out.endswith(addr.split("@")[-1]) and pw not in out and "alex" not in out and "KEY" not in out, out


def test_a_repositorys_password_is_never_on_the_screen(monkeypatch):
    """r2-backrest-8, r2-app-b-10: 📍 Choose… listed repositories with their password in the address, and saving a job showed it
    in the status line, the notices and the questions."""
    import asyncio
    addr = "rest:https://alex:Hunter2pw@nas:8000/repo"

    async def go():
        app = BM.BackupManagerApp()
        async with app.run_test(size=(140, 50)) as pilot:
            await pilot.pause(0.3)
            shown = []
            monkeypatch.setattr(app, "_known_repos", lambda kind: [{"repo": addr, "password_file": "", "used_by": "docs"}])
            monkeypatch.setattr(app, "_menu_fns", lambda title, items: shown.extend(t for t, _f in items))
            app._pick_backup_location("restic", "docs", lambda *a: None)
            assert any("nas:8000/repo" in t for t in shown) and not any("Hunter2pw" in t for t in shown), shown
            said = []
            monkeypatch.setattr(app, "set_status", lambda t: said.append(t))
            monkeypatch.setattr(app, "notify", lambda t, **k: said.append(t))
            monkeypatch.setattr(app, "push_screen", lambda scr, cb=None: said.append(str(getattr(scr, "fields", scr))))
            for state in ("exists", "badpass", "missing", "error", "skipped"):
                monkeypatch.setattr(app, "_probe_worker", lambda k, r, p, e, done, pre, st=state: done(st, f"restic says: {addr} is busy"))
                app._check_repo_then("restic", "restic", addr, "pw", True, state == "missing", lambda *a: None, said.append)
            assert said and not [t for t in said if "Hunter2pw" in t], [t for t in said if "Hunter2pw" in t]
    asyncio.run(go())


def test_reissued_devices_never_share_a_config_file(monkeypatch, tmp_path):
    """r2-wireguard-remote-8: two devices of a taken-over server, named by comments without Latin letters, were both re-issued
    into wg0-.conf - the second overwrote the first one's config and private key."""
    import asyncio
    import itertools
    monkeypatch.setattr(BM, "WG_CLIENT_DIR", tmp_path / "clients")
    keys = itertools.count(1)
    monkeypatch.setattr(BM, "wg_genkey", lambda: (f"PRIV{next(keys)}", "PUB"))
    monkeypatch.setattr(BM, "apply_wg_tunnel", lambda t, *a: (True, "ok"))
    monkeypatch.setattr(BM, "wg_iface_up", lambda n: False)
    monkeypatch.setattr(BM, "wg_client_conf", lambda t, p, priv, ep, r: f"[Interface]\nPrivateKey = {priv}\n")
    t = {"name": "wg0", "peers": [{"name": "дом", "public_key": "a", "ip": "10.8.0.2", "allowed_ips": "10.8.0.2/32"}, {"name": "пам", "public_key": "b", "ip": "10.8.0.3", "allowed_ips": "10.8.0.3/32"}]}

    async def go():
        app = BM.BackupManagerApp()
        async with app.run_test(size=(140, 50)) as pilot:
            await pilot.pause(0.3)
            app.state["wg_tunnels"] = [t]
            monkeypatch.setattr(app, "_prime_sudo", lambda: True)
            for name in ("refresh_wg_page", "_wg_peer_show", "_result"):
                monkeypatch.setattr(app, name, lambda *a, **k: None)
            monkeypatch.setattr(app, "push_screen", lambda scr, cb=None: cb({"route": "lan", "endpoint": "vpn.example.invalid:51820", "dns": ""}))
            for p in t["peers"]:
                app._wg_peer_reissue(t, p)
            app.state["wg_tunnels"] = []
    asyncio.run(go())
    a, b = (BM.Path(p["conf_file"]) for p in t["peers"])
    assert a != b and a.read_text().count("PRIV1") == 1 and b.read_text().count("PRIV2") == 1, (a, b)


def test_a_restore_where_it_was_leaves_a_folder_you_closed_closed(tmp_path):
    """r2-kit-6: restic gives the folders it brings files back into the backup's permissions: a folder made private (700)
    after the backup was open (775) again after the app's own restore to the original place."""
    import shutil
    if not shutil.which("restic"):
        pytest.skip("needs restic")
    top = tmp_path / "home/docs"
    (top / "sub").mkdir(parents=True)
    (top / "f").write_text("f")
    (top / "sub/g").write_text("g")
    for d in (top, top / "sub"):
        d.chmod(0o775)
    env = {**os.environ, "RESTIC_PASSWORD": "t", "RESTIC_REPOSITORY": str(tmp_path / "repo")}
    for c in (["init"], ["backup", str(top)]):
        subprocess.run(["restic", "-q", *c], env=env, check=True, capture_output=True, timeout=120)
    restore = ["restic", "restore", "latest", "--target", "/", "--include", str(top)]

    def closed_then_restored(cmd):
        for d in (top, top / "sub"):
            d.chmod(0o700)
        (top / "sub/g").unlink()
        r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=120)
        assert r.returncode == 0 and (top / "sub/g").read_text() == "g", r
        return [oct(d.stat().st_mode & 0o777) for d in (top, top / "sub")]

    assert closed_then_restored(restore) == ["0o775", "0o775"]       # (restic by itself: why this is needed)
    assert closed_then_restored(BM.restore_on_disk(restore, [str(top)])) == ["0o700", "0o700"]


def test_sambas_settings_never_lie_around_readable_by_everyone(monkeypatch, tmp_path):
    """r2-shares-8: smb.conf, readable by root only on purpose, was copied to /tmp readable by everyone (0644) and put back as
    0644; "Stop sharing?" made its copies before asking, and Cancel left them in /tmp."""
    import glob
    import tempfile
    from test_round8_remote_app import _bare
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "t"))
    (tmp_path / "t").mkdir()
    conf = tmp_path / "smb.conf"
    conf.write_text("[global]\n")
    conf.chmod(0o600)
    monkeypatch.setattr(BM, "SMB_CONF", conf)
    monkeypatch.setattr(BM, "smb_validate", lambda *a: (True, ""))
    monkeypatch.setattr(BM, "read_bytes_maybe_root", lambda p: b"[global]\n")
    left = lambda: glob.glob(str(tmp_path / "t/backupmanager-*"))      # noqa: E731
    assert os.stat(BM.write_temp("secret")).st_mode & 0o777 == 0o600
    for f in left():
        os.unlink(f)
    app = _bare(monkeypatch)
    sh = {"name": "x", "path": "/srv/share", "users": ["alex"], "guest": True}
    steps, tmps, err = app._smb_apply_plan([sh], sh, False, False, "")
    assert not err and ["sudo", "install", "-D", "-m", "600", tmps[0], str(conf)] in steps, steps
    for t in tmps:
        os.unlink(t)
    monkeypatch.setattr(app, "_confirm", lambda *a, **k: None)      # (Cancel: what it would do never happens)
    app._smb_remove({"name": "x", "path": "/srv/share"})
    ex = {"path": "/srv/x", "clients": "*"}
    app.state["nfs_exports"] = [ex]
    monkeypatch.setattr(app, "_nfs_selected", lambda: ex)
    app._handle_nfs_button("btn-nfs-del")
    assert left() == []


def test_undo_hardening_stays_undone_when_a_later_try_was_waiting(tmp_path):
    """r2-ssh-firewall-4: a confirmed hardening, a second try not confirmed (its test login failed), then Undo Hardening within
    the two minutes: the second try's waiting undo put the FIRST hardening back afterwards — passwords off, no record of it."""
    import shutil
    if not shutil.which("unshare") or not shutil.which("ssh"):
        pytest.skip("needs unshare and ssh")
    b = tmp_path
    for d in ("bin", "etc/sshd_config.d", "state"):
        (b / d).mkdir(parents=True)
    (b / "etc/sshd_config").write_text("Include /etc/ssh/sshd_config.d/*.conf\n")
    (b / "bin/sshd").write_text("#!/bin/sh\nexit 0\n")
    (b / "bin/systemctl").write_text("#!/bin/sh\nexit 0\n")
    (b / "bin/systemd-run").write_text("#!/bin/sh\nexit 1\n")
    for f in (b / "bin").iterdir():
        f.chmod(0o755)
    (b / "helper.sh").write_text(BM.SSHD_HELPER_SCRIPT)
    (b / "a.conf").write_text("PasswordAuthentication no\n")
    (b / "b.conf").write_text("PasswordAuthentication no\nMaxAuthTries 3\n")
    tok = f"t{os.getpid()}"
    env = {**os.environ, "PATH": f"{b}/bin:{os.environ['PATH']}", "BACKUPMANAGER_SSH_ETC": str(b / "etc"),
           "BACKUPMANAGER_STATE_DIR": str(b / "state")}
    confirm = f"/tmp/backupmanager-ssh-confirm-{tok}a"
    try:
        go = f'''H={b}/helper.sh
sh $H apply {b}/a.conf {tok}a 600 | grep -E "ERROR|APPLIED"; touch {confirm}; sleep 2.5
sh $H apply {b}/b.conf {tok}b 3 | grep -E "ERROR|APPLIED"
sh $H remove | grep -E "ERROR|REMOVED"; sleep 5; ls {b}/etc/sshd_config.d; ls {b}/state | grep restore- || echo "no undo waiting"'''
        r = subprocess.run(["unshare", "-r", "sh", "-c", go], env=env, capture_output=True, text=True, timeout=60)
        if "unshare" in r.stderr:
            pytest.skip("no private namespaces here: " + r.stderr[-200:])
        out = r.stdout.splitlines()
        assert out[:2] == ["APPLIED=yes", "APPLIED=yes"] and out[2].startswith("REMOVED=yes"), r
        assert "01-backupmanager-hardening.conf" not in out and out[-1] == "no undo waiting", r
    finally:
        for t in ("a", "b"):
            with __import__("contextlib").suppress(OSError):
                os.unlink(f"/tmp/backupmanager-ssh-confirm-{tok}{t}")


def test_the_self_test_changes_nothing(tmp_path):
    """r2-state-updates-2: --self-test ("see whether it works here before installing it") replaced your installed copy and the one
    the timers run, wrote the launcher and the alert helper and added a PATH block to ~/.bashrc."""
    import sys
    home = tmp_path / "h"
    (home / ".local/bin").mkdir(parents=True)
    (home / ".config/backupmanager").mkdir(parents=True)
    (home / ".local/bin/backupmanager.py").write_text("# the installed one\n")
    (home / ".bashrc").write_text("# mine\n")
    (home / ".config/backupmanager/state.json").write_text('{"cfgbak_jobs": [{"name": "c", "schedule": "daily"}]}')
    before = {p: p.read_bytes() for p in home.rglob("*") if p.is_file()}
    env = {k: v for k, v in os.environ.items() if k not in ("PYTEST_CURRENT_TEST", "CI")}
    from conftest import ROOT
    r = subprocess.run([sys.executable, str(ROOT / "backupmanager.py"), "--self-test"], cwd=home, env={**env, "HOME": str(home)},
                       capture_output=True, text=True, timeout=500)
    assert "page(s) opened" in r.stdout, (r.stdout[-1500:], r.stderr[-1500:])
    after = {p: p.read_bytes() for p in home.rglob("*") if p.is_file()}
    mine = lambda p: not str(p.relative_to(home)).startswith((".cache/", ".local/share/containers/", ".config/cni/"))      # noqa: E731
    changed = sorted(str(p.relative_to(home)) for p in after.keys() | before.keys() if mine(p) and before.get(p) != after.get(p))
    assert changed == [], changed


@pytest.mark.parametrize("hold", [None, "", "x"])
def test_an_empty_hold_percentage_never_turns_the_ransomware_stop_off(hold):
    """r2-sync-3-11: change_hold_pct null or "" (a hand edit, an imported config) became 0 — the hold for a two-way sync where many
    files changed at once was off, without a word. And a check's percent "" read 0% of the data, "x" crashed every check script."""
    job = {"id": "b3hold", "label": "s", "source": "/srv/a", "dest": "/srv/b", "mode": "bisync", "tool": "rclone", "trigger": "manual",
           "change_hold_pct": hold}
    st = {"syncs": [job], "sync_change_hold_pct": 25}
    assert re.search(r"local MC_PCT=25 ", BM.render_sync_script(st, job))
    assert re.search(r"local MC_PCT=30 ", BM.render_sync_script({"syncs": [job]}, job))
    assert "local MC_PCT=0 " in BM.render_sync_script(st, {**job, "change_hold_pct": 0})      # (turned off on purpose stays off)
    chk = BM.check_script("restic", {"name": "j", "repo": "/r", "check": {"enabled": True, "percent": hold}}, {})
    assert "5%" in chk and "0%" not in chk, chk[:400]


def test_saving_a_copy_of_a_missing_file_never_makes_it_one_the_app_made(monkeypatch):
    """r2-app-b-2: 💾 "save a copy of everything" while you had no crontab yet noted it as "made by backupmanager". Later, after
    you made your own and the app added a line, "Put back the ORIGINAL" emptied it — your own lines too."""
    import uuid
    monkeypatch.setattr(BM, "save_state", lambda st: None)
    f = BM.HOME / f"b3-{uuid.uuid4().hex}.conf"
    BM.fh_keep(str(f), "saved by you", only_look=True)
    assert str(f) not in BM.fh_load()["files"]
    f.write_text("my own line\n")
    BM.fh_keep(str(f), "a sync line added", "my own line\nthe app's line\n")
    assert BM.fh_original_data(str(f)) == (b"my own line\n", "copies folder")


def test_a_plan_merged_into_another_isnt_brought_back_by_undo_and_goes_with_all_its_files(monkeypatch, tmp_path):
    """r2-backrest-6: the activity log's Undo brought back a plan merged into another one — two timers on one history; removing it
    then deleted the password file the merged plan's destination uses. r2-backrest-9: removing a merged plan left every other
    destination's password and cloud-key files in root's folder."""
    import json as _json
    b = {"name": "b", "plan_id": "b", "uri": "/srv/repo-b", "paths": ["/srv/b"], "tags": ["plan:b"]}
    a = {"name": "a", "plan_id": "a", "uri": "/srv/repo-a", "paths": ["/srv/a"], "tags": ["plan:a"], "merged_plans": [dict(b)]}
    snap = tmp_path / "before.json"
    snap.write_text(_json.dumps({"backrest_jobs": [a, b]}))
    st = {"backrest_jobs": [a]}
    ok, why = BM.activity_undo_entry(st, {"path": str(snap), "key": "backrest_jobs", "id": BM._act_ident(BM._act_clean(b)),
                                          "change": "removed"})
    assert not ok and len(st["backrest_jobs"]) == 1 and "merged into" in why, why
    gone = []
    monkeypatch.setattr(BM, "trash_save", lambda kind, job, files, units: gone.append(("kept", [str(f) for f in files])))
    monkeypatch.setattr(BM, "root_systemctl", lambda *x, **k: (True, ""))
    monkeypatch.setattr(BM, "remove_job_side_files", lambda *x, **k: None)
    monkeypatch.setattr(BM.subprocess, "run", lambda c, **k: gone.append(("rm", list(c))) or subprocess.CompletedProcess(c, 0, "", ""))
    BM.remove_br_job(a)
    rm = next(c for w, c in gone if w == "rm" and "rm" in c)
    kept = next(c for w, c in gone if w == "kept")
    for n in ("a", "b"):
        for x in (".pass", ".env"):
            assert f"{BM.BR_SECRET_DIR / n}{x}" in rm and f"{BM.BR_SECRET_DIR / n}{x}" in kept, (n, x, rm)


def test_wiping_a_place_names_the_config_backups_stored_there():
    """r2-import-drills-11: wiping a sync's remote said which syncs, mounts and backups lose their data, but not the
    scheduled config backups stored inside it."""
    job = {"id": "s", "source": "/home/alex/docs", "dest": "gd:sync", "mode": "copy"}
    st = {"syncs": [job], "cfgbak_jobs": [
        {"name": "in-it", "dests": [{"source": "gd:", "folder": "/sync/cfg"}]},
        {"name": "elsewhere", "dests": [{"source": "gd:", "folder": "/other"}]},
        {"name": "local", "dests": [{"source": BM.LOCAL_SOURCE, "folder": "/mnt/usb/cfg"}]},
        {"name": "odd", "dests": [{"bad": 1}, "text"]}, {"name": "none"}]}
    assert BM.other_users_of_location(st, "gd:sync", job) == ["config backup 'in-it'"]
    assert BM.other_users_of_location(st, "/mnt/usb", job) == ["config backup 'local'"]


def test_a_sync_saved_where_systemd_files_cant_be_written_is_a_refusal_not_a_crash(tmp_path, monkeypatch):
    """r2-app-a-3: a real-time sync saved while ~/.config/systemd/user can't be written (a full disk, or root owns it after a sudo)
    ended the save's background step with an error: no result, the job shown as saved."""
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir(); b.mkdir()
    job = {"id": "rtro", "label": "rtro", "source": str(a), "dest": str(b), "dests": [str(b)], "mode": "oneway", "trigger": "realtime"}
    st = {"syncs": [job]}
    real_put = BM.put_file
    def full(path, *a_, **k):
        if "systemd" in str(path):
            raise OSError(28, "No space left on device", str(path))
        return real_put(path, *a_, **k)
    monkeypatch.setattr(BM, "put_file", full)
    ok, msg = BM.apply_sync_job(st, job)
    assert not ok and "No space left on device" in msg


async def test_what_you_type_on_settings_survives_a_refresh_until_you_save(bm):
    """r2-app-a-7: typing new values on the Settings page while a backup or a saved sync ended: refresh_all put the saved values back."""
    from test_screens import close_popups
    app = bm.BackupManagerApp()
    async with app.run_test(size=(220, 70)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app._switch_to_view("view-settings")
        await pilot.pause(0.2)
        app.refresh_all()
        f = app.query_one("#cfg-settle", bm.Input)
        assert f.value == "30"
        f.value = "45"
        app.refresh_all()           # (something in the background ended)
        assert f.value == "45"
        app.state["max_wait_seconds"] = 120     # (a field you didn't touch follows the settings)
        app.refresh_all()
        assert app.query_one("#cfg-maxwait", bm.Input).value == "120"
        app._handle_settings_button("btn-save-settings")
        await pilot.pause(0.3)
        assert app.state["settle_seconds"] == 45
        app.state["settle_seconds"] = 50        # (saved: it follows the settings again)
        app.refresh_all()
        assert f.value == "50"


@pytest.mark.parametrize("tool", ["borg", "kopia"])
def test_odd_names_that_are_there_are_not_missing(tmp_path, tool):
    """r2-kit-7: Borg gives each byte of a name that isn't UTF-8 as "?" (an old résumé.doc from a Latin-1 computer, checked with
    Borg 1.2.8), and Kopia's listing has one line per name: both counted as missing what was there."""
    import json as _json
    import shutil
    import socket
    from test_round8_restore_kit import _helper, _needs
    from test_round9_kit import _backup
    _needs(tool)
    docs = tmp_path / "home/Docs"
    src = docs if tool == "kopia" else tmp_path / "old/Docs"
    src.mkdir(parents=True)
    latin = os.fsencode(str(src)) + b"/r\xe9sum\xe9.doc"
    with open(latin, "w") as f:
        f.write("cv")
    (src / "line\nbreak.txt").write_text("z")
    (src / "plain.txt").write_text("p")
    job = _backup(tmp_path, tool, tmp_path / "repo", src)
    if tool != "kopia":
        shutil.copytree(os.fsencode(str(src)), os.fsencode(str(docs)))
    D = _helper(tmp_path, {"backup_jobs": [job]}, host=socket.gethostname() if tool == "borg" else "pc")
    if tool != "kopia":
        man = tmp_path / "w/x/manifest.json"
        man.write_text(_json.dumps({**_json.loads(man.read_text()), "home": str(tmp_path / "old"), "files": [
            {"cat": "app", "path": "~/.config/backupmanager/state.json", "member": "files/0"}]}))
    key = f"{tool}:j"
    # (Kopia gives those bytes as "\ufffd": not comparable, so said as such — never "missing". Borg's "?" is matched)
    odd = ["  (1 file(s) there have names that can't be compared: look yourself)"] if tool == "kopia" else []
    assert D("check", key) == ["ok", f"whole: {docs}", *odd]
    gone = os.fsencode(str(docs)) + (b"/line\nbreak.txt" if tool == "kopia" else b"/r\xe9sum\xe9.doc")
    os.unlink(gone)       # (really gone: still said)
    assert D("check", key)[0] != "ok"


def test_advanced_opened_before_the_folders_are_filled_in_doesnt_fix_keep_extra():
    """r2-modals-3: ⚙️ Advanced opened on a new rsync job before both folders were filled in: 'Use These' kept "keep hard links and
    ACLs" as worked out from empty folders, so a job between two Linux disks no longer kept them."""
    from test_review_2026_12_15 import _in_app

    async def check(app, pilot):
        for tick, kept in ((None, None), (True, True)):
            m = BM.SyncJobModal(remotes=[])
            app.push_screen(m, lambda v: None)
            await pilot.pause(0.4)
            m.tool = "rsync"
            m.query_one("#s-advanced", BM.Button).press()
            await pilot.pause(0.5)
            f = app.screen
            v = f.collect()
            assert v["adv_keep_extra"] is False         # (worked out from no folders)
            f.dismiss(v if tick is None else {**v, "adv_keep_extra": tick})
            await pilot.pause(0.3)
            assert m.adv.get("keep_extra") == kept, m.adv
            app.pop_screen()
            await pilot.pause(0.2)
    _in_app(check)


def test_clonezilla_never_says_uploaded_when_sudo_cant_look(tmp_path):
    """r2-app-b-1: after hours of uploading an image, sudo's password had run out; nobody was there, so the count of files not yet
    uploaded came out 0 and "Everything is uploaded" was said — the next step unmounts the remote."""
    (tmp_path / "bin").mkdir()
    s = tmp_path / "bin" / "sudo"
    s.write_text("#!/bin/bash\nexit 1\n")       # (a password is wanted, and nobody types it)
    s.chmod(0o755)
    meta = tmp_path / "cache/vfsMeta/r"
    meta.mkdir(parents=True)
    (meta / "image.gz").write_text('{"Dirty": true}')
    sc = f"CACHE={tmp_path}/cache; RNAME=r; CONF={tmp_path}/conf; RC_DIR={tmp_path}/rcd\n" + BM.CLONEZILLA_UPLOAD_BASH + "\nexit 0\n"
    r = subprocess.run(["bash", "-c", sc], capture_output=True, text=True, timeout=60,
                       env={**os.environ, "PATH": f"{tmp_path}/bin:{os.environ['PATH']}"})
    assert "Everything is uploaded" not in r.stdout and r.returncode == 75, (r.returncode, r.stdout)
    assert "can't be told whether the image is uploaded" in r.stdout


async def test_the_copies_folder_is_a_full_path(bm):
    """r2-app-b-3: Keep Settings took 'backups/copies' (no leading /): the copies went under whatever folder the app was started in."""
    from test_screens import close_popups
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 60)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app._fh_settings_form()
        await pilot.pause(0.2)
        f = app.screen
        assert isinstance(f, bm.FormModal)
        v = f.collect()
        assert f.validate({**v, "dir": "backups/copies"}) and not f.validate({**v, "dir": "~/copies"})
        assert not f.validate({**v, "dir": "/srv/copies"})
    # (one saved like that by an older version: the usual folder)
    assert bm.fh_dir({"file_history": {"dir": "backups/copies"}}) == bm.FH_DIR_DEFAULT
    assert str(bm.fh_dir({"file_history": {"dir": "/srv/copies"}})) == "/srv/copies"


async def test_a_job_removed_while_its_save_was_checking_stays_removed(bm, monkeypatch):
    """r2-app-b-7: Remove chosen while a save was still checking the repository. The save ended while the question was open and put a
    new copy in its place, so Remove (which looked for the old one) left the job listed without its files; and a save that ended
    after the Remove brought it back."""
    from test_screens import close_popups
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 60)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        old = {"engine": "borg", "name": "a", "repo": "/r", "sources": ["/s"], "source": "/s"}
        other = {"engine": "kopia", "name": "a", "repo": "/k", "sources": ["/s"], "source": "/s"}
        app.state["backup_jobs"] = [old, other]
        asked = []
        monkeypatch.setattr(app, "_confirm", lambda *a, **k: asked.append(a[3]))
        monkeypatch.setattr(app, "_table_row", lambda *a, **k: old)
        monkeypatch.setattr(bm, "remove_backup_job_files", lambda *a, **k: None)
        app._handle_engine_button("btn-borg-del")
        app.state["backup_jobs"][0] = {**old, "repo": "/r2"}       # (the save ended meanwhile)
        asked[0]()
        assert app.state["backup_jobs"] == [other]
        said = []
        monkeypatch.setattr(app, "_result", lambda *a, **k: said.append(a))
        app._commit_backup_entry("borg", {"name": "a", "source": ["/s"], "repo": "/r2"}, old)    # (or it ends after)
        assert app.state["backup_jobs"] == [other] and said and "removed while" in said[0][2]


@pytest.mark.parametrize("which", ["restic", "engine"])
def test_job_files_that_cant_be_written_are_a_refusal_not_a_crash(tmp_path, monkeypatch, which):
    """r2-app-b-8: 'Back up now' for a restic job whose script was missing, or its timer switched on, on a full disk: the error ended
    the queue's worker (the jobs after it never ran) — and the same for Borg, Kopia and tar."""
    monkeypatch.setattr(BM, "SCRIPTS_DIR", tmp_path / "ro")
    (tmp_path / "ro").mkdir()
    (tmp_path / "ro").chmod(0o500)
    try:
        if which == "restic":
            job = {"name": "r", "repo": str(tmp_path / "repo"), "sources": ["/s"], "source": "/s", "password_file": str(tmp_path / "p")}
            ok, msg = BM.generate_restic_backup_files(job, {"restic_jobs": [job]})
        else:
            job = {"engine": "borg", "name": "b", "repo": str(tmp_path / "repo"), "sources": ["/s"], "source": "/s",
                   "password_file": str(tmp_path / "p"), "keep_daily": 7}
            ok, msg = BM.generate_engine_backup_files(job, {"backup_jobs": [job]})
    finally:
        (tmp_path / "ro").chmod(0o700)
    assert not ok and "couldn't be written" in msg, msg


def test_a_copy_that_cant_be_kept_is_said_and_never_lands_under_an_empty_mount_point(tmp_path, monkeypatch):
    """r2-config-3: the copies folder on a USB drive that isn't connected: the folder was made on this disk under the empty mount
    point, or the copy failed without a word — and backupmanager went on to change ~/.bashrc, fstab… with nothing to undo it."""
    f = tmp_path / "bashrc"
    f.write_text("mine\n")
    away = tmp_path / "media/usb/copies"
    monkeypatch.setattr(BM, "FH_SETTINGS", {"dir": str(away)})
    BM.FH_FAILED.clear()
    assert BM.fh_keep(f, "before adding to PATH", "mine\nnew\n") == ""
    assert not (tmp_path / "media").exists()
    assert BM.FH_FAILED and "isn't there" in BM.FH_FAILED[0][1] and BM.FH_FAILED[0][0] == str(f)
    BM.FH_FAILED.clear()
    away.mkdir(parents=True)        # (connected: kept)
    assert BM.fh_keep(f, "before adding to PATH", "mine\nnew\n") and not BM.FH_FAILED


async def test_save_a_copy_now_says_what_wasnt_saved(bm, tmp_path, monkeypatch):
    """r2-app-b-11: 'Save a copy of it now' with the copies folder away said "Saved 0 new copies (the others were unchanged)"."""
    from test_screens import close_popups
    f = tmp_path / "f.conf"
    f.write_text("x\n")
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 60)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app.state["file_history"] = {"dir": str(tmp_path / "media/usb/copies")}
        monkeypatch.setattr(bm, "FH_SETTINGS", app.state["file_history"])
        said = []
        monkeypatch.setattr(app, "_result", lambda *a, **k: said.append(a))
        app._fh_save_now([{"path": str(f), "root": False}])
        for _ in range(30):
            await pilot.pause(0.1)
            if said:
                break
        assert said and said[0][1] is False and "Not saved" in said[0][2] and "isn't there" in said[0][2], said


# ---------- r2-config-5: a file that's a link into your dotfiles folder stays a link when it's put back
@pytest.fixture
def dotlink():
    """Makes ~/.NAME a link into ~/dotfiles; taken away after the test: a home copied with it left a link to nowhere
    where the next tests write ~/.bashrc (2026-12-22)."""
    made = []

    def make(name):
        dots = BM.HOME / "dotfiles"
        dots.mkdir(exist_ok=True)
        real = dots / name
        real.write_text("NEW\n")
        link = BM.HOME / f".{name}"
        link.unlink(missing_ok=True)
        link.symlink_to(real)
        made.append(link)
        return link, real
    yield make
    for link in made:
        if link.is_symlink():
            link.unlink()


def test_a_config_restore_keeps_a_dotfiles_link(dotlink):
    link, real = dotlink("bashrc")
    item = {"cat": "shell", "path": str(link), "dest": str(link), "status": "changed", "data": b"OLD\n", "mode": 0o644,
            "root": False, "unit": None, "member": "m"}
    rep = BM.apply_config_restore([item], {"shell"}, False, False)
    assert not rep["failed"], rep
    assert link.is_symlink() and real.read_text() == "OLD\n", (link.is_symlink(), real.read_text())
    assert rep["through_links"] == [f"{link} → {real}"]


def test_an_earlier_version_put_back_keeps_a_dotfiles_link(dotlink):
    link, real = dotlink("gitconfig")
    ok, msg = BM.fh_restore_user(str(link), b"OLD\n", 0o644)
    assert ok and link.is_symlink() and real.read_text() == "OLD\n", (ok, msg)
    assert str(real) in msg


def test_a_link_out_of_your_home_is_still_replaced(tmp_path):
    outside = tmp_path / "elsewhere"
    outside.write_text("NEW\n")
    link = BM.HOME / ".profile-out"
    link.unlink(missing_ok=True)
    link.symlink_to(outside)
    assert BM.fh_restore_user(str(link), b"OLD\n", 0o644)[0]
    assert not link.is_symlink() and link.read_text() == "OLD\n" and outside.read_text() == "NEW\n"


# ---------- r2-config-7: a replication's folder on the other computer isn't moved to your new user name
def test_a_replications_target_on_the_other_computer_keeps_its_home():
    st = {"replications": [{"name": "r", "fs": "btrfs", "source": "/home/alex/data", "host": "nas", "target": "/home/alex/Copy"},
                           {"name": "l", "fs": "btrfs", "source": "/home/alex/data", "host": "", "target": "/home/alex/Local"}],
          "mounts": [{"name": "m", "target": "/home/alex/mnt"}]}
    out = __import__("json").loads(BM.remap_home_json(__import__("json").dumps(st).encode(), "/home/alex", "/home/sam"))
    r, l_ = out["replications"]
    assert r["source"] == "/home/sam/data" and r["target"] == "/home/alex/Copy", r
    assert l_["target"] == "/home/sam/Local" and out["mounts"][0]["target"] == "/home/sam/mnt", out


# ---------- r2-sync-1-7: an old combined sync script with a ")" in a folder's name is read whole
def test_an_old_sync_script_with_a_bracket_in_a_path_is_read_whole(tmp_path):
    sh = tmp_path / "rclone-sync.sh"
    sh.write_text('#!/bin/bash\nSYNC_MAPPINGS=(\n# Photos\n"/data/Photos (2024)|gdrive:Photos|oneway"\n'
                  '"/data/Docs|gdrive:Docs|bisync"\n)\n\nLOG_DIR="/tmp/x"\n')
    got = BM.parse_existing_sync_script(sh)
    assert [(x["source"], x["dest"], x["mode"]) for x in got["syncs"]] == [
        ("/data/Photos (2024)", "gdrive:Photos", "oneway"), ("/data/Docs", "gdrive:Docs", "bisync")], got["syncs"]


# ---------- r2-sync-2-5: a destination held for your answer never hides the other one's failure (that one is tried again)
def _combine(rc0, codes):
    t = BM.SYNC_SCRIPT_TEMPLATE
    loop = t[t.index('    for P in "${PIDS[@]}"; do'):]
    loop = loop[:loop.index("    done\n") + len("    done\n")]
    procs = "".join(f"( exit {c} ) & PIDS+=($!)\n" for c in codes)
    out = subprocess.run(["bash", "-c", f"RC={rc0}; PIDS=()\n{procs}{loop}echo $RC"], capture_output=True, text=True)
    return int(out.stdout.strip())


@pytest.mark.parametrize("codes,rc0,want", [
    ([7, 1], 0, 1), ([1, 7], 0, 1),      # a failure: tried again
    ([7, 4], 0, 4), ([4, 7], 0, 4),      # busy: tried again
    ([7, 12], 0, 12),                    # another computer syncing
    ([7], 3, 3),                         # the other destination skipped (away)
    ([7, 0], 0, 7), ([0, 7], 0, 7),      # only the held one left: it waits for you
    ([1, 3], 0, 1),                      # (as before) a real error wins over a skip
])
def test_a_held_destination_never_hides_the_others_failure(codes, rc0, want):
    assert _combine(rc0, codes) == want


# ---------- r2-disks-4: a moved mount point is seen in a compose volume line ("/mnt/data:/data")
def test_a_moved_folder_is_seen_in_a_compose_volume():
    move = BM.path_mover({}, "/mnt/data", "/srv/data")
    assert move.text("    volumes:\n      - /mnt/data:/data\n") == "    volumes:\n      - /srv/data:/data\n"
    assert move.text("      - /mnt/data/photos:/photos:ro\n") == "      - /srv/data/photos:/photos:ro\n"
    for same in ("      - /opt/x:/mnt/data\n", "      - /mnt/data2:/data\n", "nas:/mnt/data\n"):
        assert move.text(same) == same, same


# ---------- r2-disks-3: a remote renamed in a merged Backrest plan: each destination by its own rclone config
def test_renaming_a_remote_follows_each_merged_plans_own_config(monkeypatch, tmp_path):
    conf = tmp_path / "rclone.conf"
    conf.write_text("[nas]\ntype = sftp\n")
    monkeypatch.setattr(BM, "rclone_config_path", lambda: conf)
    monkeypatch.setattr(BM, "install_br_job", lambda upd, _o: (True, "written"))
    theirs = str(tmp_path / "backrest-rclone.conf")
    st = {"backrest_jobs": [{"name": "main", "plan_id": "main", "uri": "rclone:nas:main", "merged_plans": [
        {"name": "other", "plan_id": "other", "uri": "rclone:nas:other", "rclone_conf": theirs}]}]}
    said = BM.rename_remote_everywhere(st, "nas", "box", True)
    j = st["backrest_jobs"][0]
    assert j["uri"] == "rclone:box:main" and j["merged_plans"][0]["uri"] == "rclone:nas:other", (j, said)
    assert any("other" in x and "own rclone config" in x for x in said), said
    # the other way round: the main plan on Backrest's own config, the merged one on this computer's
    st = {"backrest_jobs": [{"name": "main", "plan_id": "main", "uri": "rclone:nas:main", "rclone_conf": theirs, "merged_plans": [
        {"name": "other", "plan_id": "other", "uri": "rclone:nas:other"}]}]}
    BM.rename_remote_everywhere(st, "nas", "box", True)
    j = st["backrest_jobs"][0]
    assert j["uri"] == "rclone:nas:main" and j["merged_plans"][0]["uri"] == "rclone:box:other", j


def test_an_hour_step_that_doesnt_fit_a_day_runs_evenly_and_more_often(bm):
    """import-drills-10: 'every 18 hours' became 00:00 and 18:00 — twice a day, 6 hours apart — and was called every 18 hours."""
    import shutil, subprocess
    for n in range(1, 24):
        cal, note = bm.backrest_schedule({"schedule": {"maxFrequencyHours": n}})
        step = int(cal.split("/")[1].split(":")[0])
        assert 24 % step == 0 and step <= n and (step == n or f"every {step} hours here" in note), (n, cal, note)
        if step != n:
            assert "keep the last" in note, note
    if shutil.which("systemd-analyze"):
        out = subprocess.run(["systemd-analyze", "calendar", "--iterations=4",
                              bm.backrest_schedule({"schedule": {"maxFrequencyHours": 18}})[0]],
                             capture_output=True, text=True).stdout
        hours = [ln.split()[-2][:2] for ln in out.splitlines() if "Iter" in ln or "Next" in ln]
        assert hours[:4] == ["00", "12", "00", "12"] or hours[:4] == ["12", "00", "12", "00"], out


def test_a_drill_or_check_that_couldnt_be_installed_isnt_left_switched_on(bm, monkeypatch):
    """import-drills-12: 'Fix the simple ones' saved drill/check as on before installing; a refused install left it on."""
    monkeypatch.setattr(bm, "install_drill_timer", lambda kind, job: (False, "root's files were refused"))
    monkeypatch.setattr(bm, "install_check", lambda kind, job, state: (False, "sudo is gone", None))
    job = {"name": "docs", "drill": {"schedule": "*-*-01 03:00:00"}}
    st = {"restic_jobs": [job]}
    ok, msg = bm.sec_apply(st, {"action": "drill", "kind": "restic", "ref": job})
    assert not ok and job["drill"] == {"schedule": "*-*-01 03:00:00"} and "stays as it was" in msg, (job, msg)
    ok, msg = bm.sec_apply(st, {"action": "check", "kind": "restic", "ref": job})
    assert not ok and "check" not in job and "stays as it was" in msg, (job, msg)
    saved = json.loads((bm.STATE_FILE).read_text())
    assert not saved["restic_jobs"][0].get("check") and not saved["restic_jobs"][0]["drill"].get("enabled"), saved


def test_merging_says_when_acls_and_hard_links_stop_being_kept(bm):
    """tools-doctor-8: merge_syncs drops keep_extra when only one sync had it; the notes said nothing."""
    a = {"id": "a", "label": "Photos", "tool": "rsync", "keep_extra": True}
    b = {"id": "b", "label": "Photos 2", "tool": "rsync"}
    notes = bm.sync_merge_notes(a, b) + bm.sync_merge_notes(b, a)
    assert sum("'Photos' keeps permissions lists" in n and "won't" in n for n in notes) == 2, notes
    assert not any("keeps permissions lists" in n for n in bm.sync_merge_notes(a, {**b, "keep_extra": True}))


def test_splitting_says_when_the_first_destination_is_switched_on_again(bm):
    """tools-doctor-10: the first destination off, the second on, the second split off: the first came back on, unsaid."""
    job = {"name": "docs", "repo": "/srv/one", "disabled": True, "extra_repos": [{"repo": "/srv/two"}, {"repo": "/srv/three", "disabled": True}]}
    note = bm.split_notes(job, [{"repo": "/srv/two"}])
    assert "/srv/one) is switched on again" in note, note
    assert "switched on again" not in bm.split_notes(job, [{"repo": "/srv/three", "disabled": True}])   # (two stays on)
    assert "switched on again" not in bm.split_notes({**job, "disabled": False}, [{"repo": "/srv/two"}])


def test_disk_health_reads_ext4s_own_error_count(bm, tmp_path):
    """Road map no. 12: ext4 keeps a count of its errors (with the first and last error's time) until it's checked unmounted.
    A bad cable or a dying disk shows there before files are lost, and SMART may say nothing. Real bash, a stand-in /sys."""
    sysd, st, fake = tmp_path / "sys", tmp_path / "state", tmp_path / "bin"
    for d in (sysd / "sdz1", sysd / "dm-0", st, fake):
        d.mkdir(parents=True)
    (sysd / "sdz1" / "errors_count").write_text("3\n")
    (sysd / "sdz1" / "first_error_time").write_text("1766000000\n")
    (sysd / "sdz1" / "last_error_time").write_text("1766100000\n")
    (sysd / "dm-0" / "errors_count").write_text("0\n")
    (fake / "lsblk").write_text('#!/bin/sh\ncase "$*" in *UUID*) echo "uuid-${3##*/}";; esac\n')
    (fake / "findmnt").write_text('#!/bin/sh\ncase "$*" in *sdz1*) echo "/mnt/photos\\\\x20disk";; esac\n')
    (fake / "smartctl").write_text("#!/bin/sh\nexit 2\n")
    for f in fake.iterdir():
        f.chmod(0o755)
    text = bm.disk_health_script({}).replace("STATE=/var/lib/backupmanager", f"STATE={st}").replace("/sys/fs/ext4/", f"{sysd}/")
    script = tmp_path / "dh.sh"
    script.write_text(text)
    env = {**os.environ, "PATH": f"{fake}:{os.environ['PATH']}"}
    out = subprocess.run(["bash", str(script), "--dry-run"], capture_output=True, text=True, timeout=60, env=env).stdout
    assert "ext4 /dev/sdz1 (/mnt/photos disk) has recorded 3 error(s)" in out and "e2fsck -f /dev/sdz1" in out, out
    assert "dm-0" not in out, out
    # checked and reset: it's said no more
    (sysd / "sdz1" / "errors_count").write_text("0\n")
    out = subprocess.run(["bash", str(script), "--dry-run"], capture_output=True, text=True, timeout=60, env=env).stdout
    assert "ext4" not in out, out


def test_a_two_way_sync_with_a_whole_remote_finds_its_deleted_and_replaced_folders(bm, monkeypatch):
    """r2-sync-3-10: with 'gdrive:' as a side, the deleted-/replaced-<date> folders were looked for in 'gdrive:/.backupmanager-kept'
    and never matched — the kept copies of 'apply the deletion' / 'bring them back' couldn't be found or cleaned up."""
    job = {"id": "w", "source": "/data/w", "dest": "gdrive:", "dests": ["gdrive:"], "mode": "bisync", "tool": "rclone"}
    monkeypatch.setattr(bm, "_run_quiet", lambda argv, **k: (0, "deleted-2026-12-01_101010/\n") if argv[-1] == "gdrive:.backupmanager-kept"
                        else (0, ""))
    got = bm.sync_kept_folders(job, {"syncs": [job]})
    assert [f["path"] for f in got] == ["gdrive:.backupmanager-kept/deleted-2026-12-01_101010"], got


def test_merging_says_when_the_other_jobs_check_and_drill_stop(bm):
    """r2-tools-doctor-9: b's scheduled check and restore drill went away with it; the merge plan said nothing."""
    a = {"name": "docs", "repo": "/r/a", "password_file": "/p"}
    b = {"name": "photos", "repo": "/r/b", "password_file": "/p", "check": {"enabled": True}, "drill": {"enabled": True}}
    t = bm.merge_plan_text(a, b, "daily", "union", "backup")
    assert "'photos's scheduled repository check and monthly restore drill stop with it" in t, t
    assert "stop" not in bm.merge_plan_text({**a, "check": {"enabled": True}, "drill": {"enabled": True}}, b, "daily", "union", "backup").split("removed")[0].split("Notifications")[1]


def test_kopias_whole_snapshot_restore_says_it_is_one_folder_of_several(bm, monkeypatch):
    """x-journeys-6: Kopia keeps a snapshot per folder; 'Restore Whole Snapshot' said 'the whole backup' and restored one folder
    of a two-folder job — after losing everything, the other folder stayed lost without a word."""
    app = bm.BackupManagerApp()
    shown = []
    monkeypatch.setattr(app, "push_screen", lambda scr, *a, **k: shown.append(scr))
    ctx = {"kind": "kopia", "name": "home", "sources": ["/data/Photos [2024]", "/data/Docs"]}
    app._engine_restore(ctx, {"short_id": "k1", "time": "2026-12-18T10:00", "paths": ["/data/Photos [2024]"]}, None, True)
    notes = " ".join(f.get("value", "") for f in shown[-1].fields if f.get("kind") == "note")
    assert "the whole backup" not in notes and "of /data/Photos \\[2024]" in notes, notes
    assert "only this one" in notes and "/data/Docs" in notes, notes
    shown.clear()
    app._engine_restore({**ctx, "sources": ["/data/Photos [2024]"]}, {"short_id": "k1", "time": "", "paths": ["/data/Photos [2024]"]}, None, True)
    assert "only this one" not in " ".join(f.get("value", "") for f in shown[-1].fields if f.get("kind") == "note")
