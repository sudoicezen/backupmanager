"""Round 8 (2026-12-16), browsing and restoring backups: one test per fix, each running the thing itself — the restore
form, the generated command with a real restic / tar / Kopia in a temporary folder, or the search. Skipped where the
tool isn't installed."""
import os
import shutil
import stat
import subprocess
import threading
from pathlib import Path

import pytest

from conftest import load_bm

BM = load_bm()
REAL_RUN = subprocess.run
SID = "0123456789abcdef"


def need(*tools):
    for t in tools:
        if not shutil.which(t):
            pytest.skip(f"{t} isn't installed")


async def settle(pilot, done, tries=200):
    """Wait until done() is true (a worker on another thread has finished)."""
    for _ in range(tries):
        await pilot.pause(0.05)
        if done():
            return
    raise AssertionError("it never finished")


async def ready(app, pilot):
    await pilot.pause(0.3)
    while len(app.screen_stack) > 1:
        app.pop_screen()
        await pilot.pause(0.05)


def catch(app, monkeypatch):
    """What the app shows and starts, instead of showing it: forms [(modal, callback)], results, runs."""
    got = {"forms": [], "results": [], "runs": [], "menus": [], "texts": []}
    monkeypatch.setattr(app, "push_screen", lambda m, cb=None, *a, **k: got["forms"].append((m, cb)))
    monkeypatch.setattr(app, "_result", lambda t, ok, text: got["results"].append((ok, text)))
    monkeypatch.setattr(app, "_menu_fns", lambda t, items, *a, **k: got["menus"].append((t, items)))
    monkeypatch.setattr(app, "_show_text", lambda t, text, *a, **k: got["texts"].append(text))
    monkeypatch.setattr(app, "_snapshot_restore_run", lambda t, cmd, left=None: got["runs"].append((cmd, left or [])))
    return got


class Repo:
    """A real restic repository in a temporary folder."""
    def __init__(self, tmp):
        need("restic")
        self.pw = tmp / "pw"
        self.pw.write_text("test-pw\n")
        self.repo = tmp / "repo"
        self.env = {**os.environ, "RESTIC_REPOSITORY": str(self.repo), "RESTIC_PASSWORD_FILE": str(self.pw),
                    "RESTIC_CACHE_DIR": str(tmp / "cache")}
        self("init")
        self.ctx = {"kind": "restic", "label": "t", "name": "t", "repo": str(self.repo), "pass_file": str(self.pw), "sudo": False,
                    "env": {"RESTIC_CACHE_DIR": str(tmp / "cache")}, "flags": [], "filter": [], "maps": []}

    def __call__(self, *a):
        r = REAL_RUN(["restic", *map(str, a)], env=self.env, capture_output=True, text=True, errors="replace", timeout=120)
        assert r.returncode == 0, r.stderr
        return r.stdout

    def snaps(self):
        snaps, err = BM.snap_list(self.ctx)
        assert snaps, err
        return snaps


def put(p, text="x"):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


# --- 1: a mapping inside another ---
async def test_a_mapping_inside_another_goes_to_its_own_folder(bm, monkeypatch, tmp_path):
    """/data on disk 1, /data/photos on disk 2: a photo and the whole backup were put on disk 1, and said done."""
    r = Repo(tmp_path)
    c, h = tmp_path / "c", tmp_path / "h"
    put(c / "data" / "a.txt")
    put(c / "data" / "photos" / "x.jpg", "photo")
    put(c / "data" / "one.conf", "conf")
    put(c / "config" / "k")
    r("backup", c / "data", c / "config")
    snap = r.snaps()[0]
    ctx = {**r.ctx, "maps": [{"snap": f"{c}/data", "host": str(h / "d1")}, {"snap": f"{c}/data/photos", "host": str(h / "d2")},
                             {"snap": f"{c}/data/one.conf", "host": str(h / "etc" / "one.conf")},
                             {"snap": f"{c}/data/left-out", "host": str(h / "d4")}]}
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await ready(app, pilot)
        got = catch(app, monkeypatch)

        async def restore(path, is_dir):
            app._snapshot_restore(ctx, snap, path, is_dir)
            form, go = got["forms"].pop()
            v = {"where": "original", "target": "", "overwrite": "always", "override": False}
            why = form.validate(v)
            assert why is None, why
            got["runs"].clear()
            go(v)
            await settle(pilot, lambda: got["runs"])
            cmd, left = got["runs"].pop()
            res = REAL_RUN(cmd, capture_output=True, text=True, timeout=120)
            assert res.returncode == 0, res.stderr
            return form, left
        await restore(f"{c}/data/photos/x.jpg", False)
        assert (h / "d2" / "x.jpg").read_text() == "photo" and not (h / "d1").exists()
        shutil.rmtree(h)
        form, left = await restore(None, True)
        assert (h / "d2" / "x.jpg").read_text() == "photo" and (h / "d1" / "a.txt").exists()
        assert not (h / "d1" / "photos").exists() and (h / "etc" / "one.conf").read_text() == "conf"
        assert not (h / "d1" / "one.conf").exists() and not (h / "d4").exists()
        # what has no place here is said before and after, and so is a mapping that isn't in this backup
        assert any(f"{c}/config" in str(f.get("value")) for f in form.fields if f["kind"] == "note")
        assert any(f"{c}/config" in x for x in left) and any("left-out" in x for x in left)
        # every place that's written over is checked, not only the first
        ctx["maps"][1]["host"] = "/etc"
        app._snapshot_restore(ctx, snap, None, True)
        form, _go = got["forms"].pop()
        assert "/etc" in form.validate({"where": "original", "target": "", "override": False})


def test_mappings_that_arent_nested_give_one_plain_restore_each():
    one = BM.put_back_units("S", "/sonarr/x", True, [{"snap": "/sonarr", "host": "/srv/sonarr"}])
    assert [(u["src"], u["to"], u["inc"], u["cut"], u["look"]) for u in one] == [("S:/sonarr/x", "/srv/sonarr/x", "", [], "")]
    # one that only says the same again (/data/photos is in /data on this computer too) changes nothing
    same = BM.put_back_units("S", "/data", True, [{"snap": "/data/photos", "host": "/srv/data/photos"},
                                                  {"snap": "/data", "host": "/srv/data"}])
    assert [(u["src"], u["to"], u["cut"]) for u in same] == [("S:/data", "/srv/data", [])]
    assert BM.put_back_units("S", "/config", True, [{"snap": "/data", "host": "/srv/data"}]) == []


def test_drills_compare_with_the_innermost_mapping():
    maps = [{"snap": "/data", "host": "/d1"}, {"snap": "/data/photos", "host": "/d2"}]
    assert BM._drill_live_path({"maps": maps}, "/data/photos/x.jpg") == "/d2/x.jpg"
    assert BM._drill_live_path({"maps": maps}, "/data/a") == "/d1/a" and BM._drill_live_path({"maps": maps}, "/q") == "/q"
    src, ns = BM.BR_DRILL_PY, {}
    exec(src[src.index("def live_path("):src.index("def one(")], ns)
    assert ns["live_path"](maps, "/data/photos/x.jpg") == "/d2/x.jpg" and ns["live_path"](maps, "/data/a") == "/d1/a"


# --- 2: a listing that fails isn't "not in that backup" ---
async def test_stack_restore_stops_when_it_cant_look(bm, monkeypatch, tmp_path):
    r = Repo(tmp_path)
    app_dir, data, dumps = tmp_path / "s" / "app", tmp_path / "s" / "data", tmp_path / "s" / "dumps"
    put(app_dir / "compose.yaml")
    put(data / "f")
    put(dumps / "db-2026-01-01_000000.sql.gz")
    r("backup", tmp_path / "s")
    snap = r.snaps()[0]
    job = {"name": "j", "sources": [str(tmp_path / "s")], "source": str(tmp_path / "s"), "repo": str(r.repo),
           "password_file": str(r.pw), "pre_steps": [{"type": "postgres", "container": "db", "folder": str(dumps), "user": "p"}]}
    stack = {"name": "app", "containers": [{"name": "db", "labels": {}}]}
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await ready(app, pilot)
        got = catch(app, monkeypatch)
        plans = []
        monkeypatch.setattr(app, "_stack_restore_confirm", lambda *a: plans.append(a))
        app.state["restic_jobs"] = [job]
        away = {"p": ""}
        real = bm._run_quiet

        def flaky(cmd, *a, **k):
            if "ls" in cmd and away["p"] and cmd[-1] in (away["p"], str(tmp_path / "s")):
                return 1, "Fatal: unable to open the repository: connection refused"
            return real(cmd, *a, **k)
        monkeypatch.setattr(bm, "_run_quiet", flaky)
        for folder in (data, dumps):
            away["p"] = str(folder)
            app._stack_restore_plan(stack, ["docker"], ["docker", "compose"], [str(app_dir), str(data)], "restic", job, r.ctx, snap)
            await settle(pilot, lambda: got["results"] or plans)
            assert not plans and "Couldn't look into that backup" in got["results"].pop()[1]
        # all fine: the folder that really isn't in it is said as that, the dump is found
        away["p"] = ""
        app._stack_restore_plan(stack, ["docker"], ["docker", "compose"], [str(app_dir), str(data), str(tmp_path / "s" / "new" / "x")],
                                "restic", job, r.ctx, snap)
        await settle(pilot, lambda: got["results"] or plans)
        covered, missing, dbs = plans[0][3], plans[0][4], plans[0][8]
        assert covered == [str(app_dir), str(data)] and missing == [str(tmp_path / "s" / "new" / "x")] and len(dbs) == 1


# --- 3: one private file made yours ---
async def test_the_password_is_asked_before_the_backup_is_read(bm, monkeypatch, tmp_path):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await ready(app, pilot)
        got = catch(app, monkeypatch)
        order = []
        monkeypatch.setattr(app, "_prime_sudo", lambda: order.append("sudo") or True)
        monkeypatch.setattr(bm, "_run_quiet", lambda cmd, *a, **k: (order.append(
            ("ls", threading.current_thread() is threading.main_thread())) if "ls" in cmd else None, (1, "no"))[1])
        ctx = {"kind": "restic", "label": "p", "name": "p", "repo": "/r", "pass_file": "/p", "sudo": True, "env": {}, "flags": [],
               "filter": [], "maps": []}
        app._snapshot_restore(ctx, {"id": SID, "paths": ["/k"]}, "/k/id_ed25519", False)
        _form, go = got["forms"].pop()
        go({"where": "folder", "target": str(tmp_path / "t"), "mine": True, "overwrite": "always"})
        await settle(pilot, lambda: got["runs"])
    assert [x for x in order if x == "sudo" or x[0] == "ls"] == ["sudo", ("ls", False)]


def test_a_private_file_never_comes_back_readable_by_others(monkeypatch, tmp_path):
    r = Repo(tmp_path)
    key = tmp_path / "src" / "key"
    put(key, "SECRET")
    key.chmod(0o640)
    r("backup", tmp_path / "src")
    old = os.umask(0o022)
    try:
        out = tmp_path / "t" / str(key).lstrip("/")
        for known, want in ((True, 0o640), (False, 0o600)):
            with monkeypatch.context() as m:
                if not known:
                    m.setattr(BM, "_run_quiet", lambda *a, **k: (1, "sudo: a password is required"))
                cmd = BM.mine_restore_cmd(r.ctx, "latest", str(key), False, str(tmp_path / "t"))
            res = REAL_RUN(cmd, capture_output=True, text=True, timeout=120)
            assert res.returncode == 0 and out.read_text() == "SECRET", res.stderr
            assert stat.S_IMODE(out.stat().st_mode) == want
            assert ("permissions" in res.stdout) is not known
        # while it's being written it's yours only too (a stand-in restic looks at the file it writes to)
        fake = tmp_path / "bin" / "restic"
        put(fake, '#!/bin/sh\nstat -L -c %a "$PART" > "$SEEN"\necho data\n')
        fake.chmod(0o755)
        res = REAL_RUN(cmd, capture_output=True, timeout=60, env={**os.environ, "PATH": f"{fake.parent}:{os.environ['PATH']}",
                                                                  "PART": f"{out}.part", "SEEN": str(tmp_path / "seen")})
        assert res.returncode == 0 and (tmp_path / "seen").read_text().strip() == "600"
    finally:
        os.umask(old)


# --- 4, 6, 12: comparing two backups ---
async def test_compare_survives_names_that_arent_utf8(bm, monkeypatch, tmp_path):
    r = Repo(tmp_path)
    src = tmp_path / "src"
    put(src / "a")
    r("backup", src)
    try:
        with open(os.fsencode(src) + b"/caf\xe9", "w") as fh:
            fh.write("x")
    except OSError:
        pytest.skip("this disk only takes UTF-8 names")
    r("backup", src)
    new, old = r.snaps()[:2]
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await ready(app, pilot)
        got = catch(app, monkeypatch)
        app._diff_run("restic", r.ctx, old, new)
        await settle(pilot, lambda: got["texts"])
        assert "caf" in got["texts"][0] and "1 added" in got["texts"][0]


async def test_a_missing_program_is_said_not_a_crash(bm, monkeypatch, tmp_path):
    def none(cmd, *a, **k):
        if cmd[0] in ("borg", "kopia"):
            raise FileNotFoundError(2, "No such file or directory", cmd[0])
        raise subprocess.TimeoutExpired(cmd, 600)
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await ready(app, pilot)
        got = catch(app, monkeypatch)
        monkeypatch.setattr(bm.subprocess, "run", none)
        ctx = {"kind": "borg", "repo": "/r", "prefix": "x", "envd": {}}
        app._diff_pick("borg", {"name": "x"}, ctx)
        await settle(pilot, lambda: got["results"])
        assert "borg isn't installed" in got["results"][0][1]
        assert bm.snap_ls(ctx, {"id": "a"}, "/")[0] == [] and "borg" in bm.snap_ls(ctx, {"id": "a"}, "/")[1]
        snaps, why = bm.snap_list({"kind": "tar", "repo": "/r", "script": "/x.sh"})
        assert snaps is None and "10 minutes" in why


async def test_kopia_compare_counts_files_and_shows_no_contents(bm, monkeypatch, tmp_path):
    need("kopia")
    src = tmp_path / "src"
    for n in ("gone", "ch"):
        put(src / n, "password=old")
    env = {"KOPIA_CONFIG_PATH": str(tmp_path / "k.config"), "KOPIA_PASSWORD": "x", "KOPIA_CHECK_FOR_UPDATES": "false",
           "KOPIA_CACHE_DIRECTORY": str(tmp_path / "kc"), "KOPIA_LOG_DIR": str(tmp_path / "kl")}

    def k(*a):
        res = REAL_RUN(["kopia", *map(str, a)], env={**os.environ, **env}, capture_output=True, text=True, timeout=120)
        assert res.returncode == 0, res.stderr
        return res.stdout
    (tmp_path / "repo").mkdir()
    k("repository", "create", "filesystem", "--path", tmp_path / "repo")
    k("snapshot", "create", src)
    (src / "gone").unlink()
    put(src / "ch", "password=newer")
    put(src / "new", "password=third")
    k("snapshot", "create", src)
    roots = [x["rootEntry"]["obj"] for x in BM.json.loads(k("snapshot", "list", "--json", src))]
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await ready(app, pilot)
        got = catch(app, monkeypatch)
        app._diff_run("kopia", {"repo": "r", "envd": env}, {"id": "a", "root": roots[0]}, {"id": "b", "root": roots[1]})
        await settle(pilot, lambda: got["texts"])
    t = got["texts"][0]
    assert "1 added" in t and "1 removed" in t and "1 changed" in t, t
    assert "password" not in t and "fileEntries" not in t


# --- 5: a folder that can't be made ---
async def test_a_target_folder_that_cant_be_made_is_said(bm, monkeypatch, tmp_path):
    put(tmp_path / "file")
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await ready(app, pilot)
        got = catch(app, monkeypatch)
        monkeypatch.setattr(app, "_prime_sudo", lambda: True)
        for sudo in (False, True):
            app._snapshot_restore({"kind": "restic", "name": "p", "repo": "/r", "pass_file": "/p", "sudo": sudo, "env": {}, "flags": []},
                                  {"id": SID, "paths": ["/k"]}, None, True)
            _form, go = got["forms"].pop()
            go({"where": "folder", "target": str(tmp_path / "file" / "sub"), "mine": True})
            assert "can't be made" in got["results"].pop()[1] and not got["runs"]


# --- 7, 15: tar archives ---
def tar_ctx(tmp_path, names):
    script = tmp_path / "list.sh"
    put(script, "#!/bin/sh\n" + "".join(f"echo {n}\n" for n in names))
    script.chmod(0o755)
    return {"kind": "tar", "label": "t", "name": "t", "repo": str(tmp_path / "arch"), "script": str(script), "envd": {},
            "sources": ["/home/x/Docs"], "tar_base": "/home/x", "pass_file": ""}


def cut_archive(tmp_path):
    """Two archives of 40 files: an older whole one, and a newer one that was cut in half."""
    need("tar", "bash")
    for i in range(40):
        put(tmp_path / "src" / "Docs" / f"f{i:02}", "x" * 3000)
    a = tmp_path / "arch"
    a.mkdir()
    old, new = "t-2026-01-01_00-00-00.tar", "t-2026-01-02_00-00-00.tar"
    REAL_RUN(["tar", "-C", str(tmp_path / "src"), "--sort=name", "-cf", str(a / old), "Docs"], check=True, timeout=60)
    data = (a / old).read_bytes()
    (a / new).write_bytes(data[:len(data) // 2 + 100])
    return tar_ctx(tmp_path, [old, new]), old, new


def test_a_cut_off_archive_is_never_shown_as_whole(tmp_path):
    ctx, old, new = cut_archive(tmp_path)
    nodes, err = BM.snap_ls(ctx, {"id": new}, "/home/x/Docs")
    assert 5 < len(nodes) < 40 and err
    assert BM.snap_ls(ctx, {"id": new}, "/home/x/Docs")[1]                            # (the second look too)
    assert BM.snap_ls({**ctx, "partial": {}}, {"id": new}, "/home/x/Docs")[1]         # (and in a window opened again)
    assert BM.snap_ls(ctx, {"id": old}, "/home/x/Docs")[1] == ""
    # Find keeps what it found, searches the older archive as well, and says which one it couldn't read
    found, err = BM.search_backup(ctx, "f*")
    by = {n: len([m for m in found if m["snap"]["id"] == n]) for n in (old, new)}
    assert by[old] == 40 and by[new] == len(nodes) and "2026-01-02" in err


async def test_the_browser_says_a_list_is_incomplete_and_waits_for_the_archive(bm, monkeypatch, tmp_path):
    ctx, old, new = cut_archive(tmp_path)
    monkeypatch.setattr(bm.subprocess, "run", REAL_RUN)
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await ready(app, pilot)
        asked = []
        monkeypatch.setattr(app, "_snapshot_restore", lambda *a: asked.append(a))
        hold = threading.Event()
        real = bm.snap_ls
        monkeypatch.setattr(bm, "snap_ls", lambda *a: (hold.wait(20), real(*a))[1])
        m = bm.SnapshotBrowserModal(ctx)
        said = []
        monkeypatch.setattr(m, "status", said.append)
        app.push_screen(m)
        await settle(pilot, lambda: m.snap is not None and m.loading)
        press = bm.Button.Pressed(m.query_one("#snap-restore-all"))
        m.on_button_pressed(press)
        assert not asked and "still being read" in said[-1]           # (where its files belong isn't known yet)
        hold.set()
        await settle(pilot, lambda: not m.loading)
        assert "may not be complete" in said[-1] and m.entries
        m.on_button_pressed(press)
        assert asked


# --- 8, 9: finding a file ---
def test_one_unreadable_snapshot_folder_doesnt_end_the_search(monkeypatch, tmp_path):
    a, b = tmp_path / "root", tmp_path / "my disk"
    (a / ".snapshots").mkdir(parents=True)
    put(b / ".snapshots" / "1" / "snapshot" / "taxes.pdf")
    mounts = tmp_path / "mounts"
    mounts.write_text(f"/dev/a {a} btrfs rw 0 0\n/dev/b {str(b).replace(' ', chr(92) + '040')} btrfs rw 0 0\n")
    monkeypatch.setattr(BM, "Path", lambda p="", *x: mounts if p == "/proc/mounts" else Path(p, *x))
    monkeypatch.setattr(BM.shutil, "which", lambda t, *x, **k: None)
    real = os.listdir

    def listdir(p="."):
        if str(p) == str(a / ".snapshots"):
            raise PermissionError(13, "Permission denied", str(p))
        return real(p)
    monkeypatch.setattr(BM.os, "listdir", listdir)
    unread = []
    found = BM.search_fs_snapshots("taxes", unread=unread)
    assert [m["path"] for m in found] == [str(b / "taxes.pdf")]
    assert len(unread) == 1 and str(a / ".snapshots") in unread[0]


def test_find_patterns_with_a_folder_or_brackets(tmp_path):
    ok = BM._find_match
    assert ok("Documents/taxes*", True)("/home/x/Documents/taxes-2024.pdf") and ok("Photos/*.jpg", True)("/mnt/Photos/a.JPG")
    assert not ok("Photos/*.jpg", True)("/mnt/Photos/a.png") and not ok("Photos/*.jpg", True)("/mnt/OldPhotos/a.jpg")
    assert ok("/mnt/*.jpg", True)("/mnt/a.jpg") and not ok("/mnt/*.jpg", True)("/srv/mnt/a.jpg")
    assert ok("song [live].mp3", True)("/m/Song [Live].mp3") and not ok("song [live].mp3", True)("/m/song l.mp3")
    assert ok("[ab]*.txt", True)("/m/b1.txt") and not ok("[ab]*.txt", True)("/m/c1.txt")       # (a letter choice, with a *)
    r = Repo(tmp_path)
    put(tmp_path / "src" / "Documents" / "taxes-2024.pdf")
    put(tmp_path / "src" / "song [live].mp3")
    put(tmp_path / "src" / "a\\b")
    r("backup", tmp_path / "src")
    for pat, name in (("Documents/taxes*", "taxes-2024.pdf"), ("Song [live].mp3", "song [live].mp3"), ("a\\b", "a\\b"),
                      (str(tmp_path / "src" / "Documents" / "taxes-2024.pdf"), "taxes-2024.pdf")):       # (a full path, too)
        found, err = BM.search_backup(r.ctx, pat)
        assert [os.path.basename(m["path"]) for m in found] == [name], (pat, err)


async def test_find_in_the_browser_takes_brackets_as_typed(bm, monkeypatch, tmp_path):
    r = Repo(tmp_path)
    put(tmp_path / "src" / "song [live].mp3")
    r("backup", tmp_path / "src")
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await ready(app, pilot)
        m = bm.SnapshotBrowserModal(r.ctx)
        app.push_screen(m)
        await settle(pilot, lambda: m.snap is not None and not m.loading)
        got = catch(app, monkeypatch)
        m.find_dialog()
        got["forms"].pop()[1]({"pat": "song [live].mp3", "icase": True})
        await settle(pilot, lambda: got["forms"])          # (the list of matches)
        # a search that stopped half-way says so beside what it found
        said = []
        monkeypatch.setattr(m, "status", said.append)
        hit = [{"snapshot": m.snap["id"], "matches": [{"path": "/a"}]}]
        m._find_done(hit, "Fatal: connection [lost]")
        assert "Found 1" in said[-1] and "Not everything" in said[-1]
        m._find_done(hit, "")
        assert said[-1] == "Found 1 match(es)."


# --- 10: a password file an encrypted tar job uses too ---
def test_a_password_file_of_a_tar_job_is_left_alone(tmp_path, monkeypatch):
    pa, pb = tmp_path / "a.pass", tmp_path / "b.pass"
    pa.write_text("old\n")
    pb.write_text("old\n")
    app = BM.BackupManagerApp()
    app.state = {"restic_jobs": [{"name": "a", "repo": "/r/x", "password_file": str(pa)}, {"name": "b", "repo": "/r/x", "password_file": str(pb)}],
                 "backup_jobs": [{"name": "t", "engine": "tar", "repo": "/r/x", "password_file": str(pb)}], "backrest_jobs": [], "syncs": []}
    monkeypatch.setattr(BM, "RESTIC_SECRETS_DIR", tmp_path / "own")
    monkeypatch.setattr(BM, "save_state", lambda st: None)
    monkeypatch.setattr(BM, "generate_restic_backup_files", lambda job, st: (True, ""))
    res = {"kind": "restic", "pl": {"repo": "/r/x", "pass_file": str(pa)}, "name": "a", "done": set(), "left": set(), "copies": {},
           "updated": [], "failed": [], "log": [], "scripts": [], "old_key": "", "kept": ""}
    BM.store_repo_password(app.state, res, "NEW")
    assert pb.read_text() == "old\n" and app.state["backup_jobs"][0]["password_file"] == str(pb)
    assert pa.read_text() == "NEW" == Path(app.state["restic_jobs"][1]["password_file"]).read_text()


# --- 11: how long a sync keeps what it deletes ---
async def test_two_way_gets_its_own_default_unless_you_chose(bm, tmp_path):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 60)) as pilot:
        await ready(app, pilot)

        async def after(existing, pick=None):
            m = bm.SyncJobModal(existing=existing, remotes=[])
            app.push_screen(m)
            await pilot.pause(0.4)
            days = m.query_one("#s-keepdays", bm.Select)
            for v in pick or ():
                days.value = v
                await pilot.pause(0.1)
            m.query_one("#s-mode", bm.Select).value = "bisync"
            await pilot.pause(0.3)
            out = str(days.value)
            app.pop_screen()
            await pilot.pause(0.1)
            return out
        job = {"name": "s", "source": str(tmp_path / "a"), "dest": str(tmp_path / "b"), "mode": "oneway", "trigger": "manual"}
        assert await after(None) == "30"
        assert await after(None, ["7"]) == "7" and await after(None, ["7", "14"]) == "14"
        assert await after({**job, "keep_deleted_days": 14}) == "14"           # (saved: your own choice)


# --- 13, 14: buckets and logins ---
async def test_the_undeletable_guide_names_the_bucket_and_hides_the_login(bm, monkeypatch):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await ready(app, pilot)
        got = catch(app, monkeypatch)
        for repo, want in (("s3:s3.amazonaws.com/mybucket", "'mybucket'"), ("s3:https://host:9000/mybucket/sub", "'mybucket'"),
                           ("b2:mybucket:restic", "--bucket mybucket "), ("b2:mybucket", "--bucket mybucket "),
                           ("rclone:s3:mybucket/x", "'mybucket'"), ("rclone:b2:mybucket/x", "--bucket mybucket ")):
            app._immutable_guide({"name": "j", "repo": repo}, 0)
            text = next(v for v in vars(got["forms"].pop()[0]).values() if isinstance(v, str) and "undeletable" in v)
            assert want in text, (repo, text)
        job = {"name": "j", "repo": "rest:https://al:hunter2@nas:8000/x", "password_file": "/p", "source": "/s", "sources": ["/s"]}
        app._immutable_guide(job, 0)
        form, cb = got["forms"].pop()
        cb()
        assert "hunter2" not in str(vars(form)) and "hunter2" not in got["menus"].pop()[0]
        ctx = app._restic_ctx_for_job(job)
        assert "hunter2" not in ctx["label"] and "nas:8000/x" in ctx["label"] and ctx["repo"] == job["repo"]
        app.state["restic_jobs"] = [job]
        app._immutable_pick()
        assert "hunter2" not in str([x[0] for x in got["menus"].pop()[1]])
        app._pick_restic_jobs_to_run()
        app._pick_restic_job_to_edit()
        app._pick_restic_repo({**job, "extra_repos": [{"repo": job["repo"] + "2", "password_file": "/p"}]}, "t", lambda i: None)
        assert got["forms"]
        for f, _cb in got["forms"]:
            assert "hunter2" not in str([getattr(f, a, "") for a in ("items", "fields", "options")])


# --- 16: a backslash in a name ---
def test_a_name_with_a_backslash_comes_back(tmp_path):
    r = Repo(tmp_path)
    src = tmp_path / "src"
    for n in ("tab\\tx", "c:\\new"):
        put(src / n, n)
    r("backup", src)
    for n in ("tab\\tx", "c:\\new"):
        res = REAL_RUN(BM.mine_restore_cmd(r.ctx, "latest", str(src / n), False, str(tmp_path / "t"), "if-newer"), capture_output=True,
                       text=True, timeout=120)
        assert res.returncode == 0, res.stderr
        assert (tmp_path / "t" / str(src / n).lstrip("/")).read_text() == n


# --- 17: the user of a MySQL database ---
async def test_mysql_restore_starts_with_root_as_the_user(bm, monkeypatch):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await ready(app, pilot)
        app.state["restic_jobs"] = []
        app._db_restore("db", ["docker"])
        await pilot.pause(0.3)
        form = app.screen
        assert form.query_one("#f-user", bm.Input).value == "postgres"
        form.query_one("#f-type", bm.Select).value = "mysql"
        await pilot.pause(0.2)
        assert form.query_one("#f-user", bm.Input).value == "root"


def test_a_snapshot_copy_into_a_folder_that_cant_be_made(monkeypatch, tmp_path):
    """The same crash as restic's, in Find a File's restore from a ZFS / Btrfs snapshot."""
    put(tmp_path / "file")
    put(tmp_path / "snap" / "a")
    app = BM.BackupManagerApp()
    got = catch(app, monkeypatch)
    app._ff_restore({"kind": "fs"}, {"path": "/x/a", "src": str(tmp_path / "snap" / "a"), "type": "file",
                                     "snap": {"id": "s", "short_id": "s", "time": ""}})
    app._in_background = lambda work, done, *_a: done(work())
    app.set_status = lambda *_a: None
    got["forms"].pop()[1]({"where": "folder", "target": str(tmp_path / "file" / "sub")})
    assert got["results"] and not got["results"][0][0] and "can't be made" in got["results"][0][1]


def test_a_snapshot_copy_back_to_where_its_whole_folder_was_deleted(monkeypatch, tmp_path):
    """r2-app-c-7: 'The original location' went straight to cp — with the whole folder deleted too, cp failed: exactly when the
    file was needed most. Its folder is made again first."""
    put(tmp_path / "snap" / "a")
    gone = tmp_path / "Documents" / "Taxes 2025"
    app = BM.BackupManagerApp()
    got = catch(app, monkeypatch)
    monkeypatch.setattr(app, "_markers_after_restore", lambda *a: None)
    app._ff_restore({"kind": "fs"}, {"path": str(gone / "a"), "src": str(tmp_path / "snap" / "a"), "type": "file",
                                     "snap": {"id": "s", "short_id": "s", "time": ""}})
    app._in_background = lambda work, done, *_a: done(work())
    app.set_status = lambda *_a: None
    got["forms"].pop()[1]({"where": "original", "target": ""})
    assert got["results"] and got["results"][0][0], got["results"]
    assert (gone / "a").read_bytes() == (tmp_path / "snap" / "a").read_bytes()
