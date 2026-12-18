"""Round 8 (2026-12-16): plans imported from Backrest, run by root. Each test runs the thing: the plan's own script with the
real restic on throw-away folders, the function, or the headless app."""
import json
import os
import shutil
import subprocess
import time
import types

import pytest
from conftest import load_bm
from test_screens import close_popups

BM = load_bm()
DOCKER_VOL = "/var/lib/docker/volumes/app/_data"


def plan_of(name: str = "p", uri: str = "/srv/repo", **more) -> dict:
    return {"name": name, "plan_id": name, "uri": uri, "paths": ["/data"], "maps": [], "host": "hs", "tags": [f"plan:{name}"],
            "retention": {"keep-last": 1}, "excludes": [], "iexcludes": [], "flags": [], "repo_flags": [], "env": {},
            "rclone_conf": "", "webhook": "", "repo_id": "r-" + name, "max_unused": 10, "schedule": "daily",
            "timer_enabled": True, "check": {"enabled": False}, "alert": "", **more}


class Run:
    """A plan's script, with every place of root's moved into a throw-away folder, run with the real restic."""

    def __init__(self, tmp_path, plan: dict, root: bool = True) -> None:
        if not shutil.which("restic"):
            pytest.skip("needs restic")
        if not shutil.which("unshare") or subprocess.run(["unshare", "-rm", "true"], capture_output=True).returncode:
            pytest.skip("no private mounts here")
        self.root = root
        sysd = str(tmp_path / "sys")
        t = BM.br_script(plan)
        for x in ("/etc/backupmanager", "/var/lib/backupmanager", "/var/log/backupmanager", "/var/cache/backupmanager"):
            t = t.replace(x, sysd + x)
        self.pw = BM.Path(sysd + str(BM.BR_SECRET_DIR)) / f"{plan['name']}.pass"
        self.pw.parent.mkdir(parents=True, exist_ok=True)
        self.pw.write_text("pw\n")
        (tmp_path / "sys/var/cache/backupmanager").mkdir(parents=True, exist_ok=True)
        self.script = tmp_path / "plan.sh"
        self.script.write_text(t)
        self.script.chmod(0o755)
        self.env = {**os.environ, "HOME": str(tmp_path / "h"), "RESTIC_REPOSITORY": plan["uri"], "RESTIC_PASSWORD_FILE": str(self.pw),
                    "RESTIC_CACHE_DIR": str(tmp_path / "cache")}
        if not (BM.Path(plan["uri"]) / "config").exists():
            subprocess.run(["restic", "init"], env=self.env, check=True, capture_output=True)

    def __call__(self, *args: str) -> tuple[int, str]:
        time.sleep(1.1)
        r = subprocess.run([*(["unshare", "-rm"] if self.root else []), "bash", str(self.script), *args],   # (root in a world of its own)
                           env=self.env, capture_output=True, text=True, timeout=200)
        return r.returncode, r.stdout + r.stderr

    def restic(self, *args: str) -> str:
        return subprocess.run(["restic", *args], env=self.env, capture_output=True, text=True).stdout

    def snaps(self) -> list:
        return [x["paths"] for x in json.loads(self.restic("snapshots", "--json"))]


def folder(p, text: str = "x"):
    p.mkdir(parents=True, exist_ok=True)
    (p / "f").write_text(text)
    return p


def test_a_plan_without_mappings_never_thins_while_a_folder_is_away(tmp_path):
    """1: Backrest ran on this computer (no mappings): a folder on a drive that isn't there was skipped with ✅, and the
    retention removed the snapshots that held it."""
    a, b = folder(tmp_path / "a"), folder(tmp_path / "b")
    run = Run(tmp_path, plan_of(uri=str(tmp_path / "repo"), paths=[str(a), str(b)]))
    rc, out = run()
    assert rc == 0 and run.snaps() == [[str(a), str(b)]], out[-1500:]
    b.rename(tmp_path / "away")
    rc, out = run()
    assert "not there, so skipped" in out and [str(a), str(b)] in run.snaps(), (run.snaps(), out[-1500:])
    b.mkdir()                                                        # (the drive's empty mount point)
    rc, out = run()
    assert "empty now, it had files before" in out and len(run.snaps()) == 3, (run.snaps(), out[-1500:])
    b.rmdir()
    (tmp_path / "away").rename(b)
    rc, out = run()
    assert "NOT thinned" not in out and run.snaps() == [[str(a), str(b)]], (run.snaps(), out[-1500:])
    # (it can switch to the real folders: they are the same ones)
    assert BM.br_expand("/data/x", []) == ["/data/x"]


def test_a_folder_known_only_in_the_container_doesnt_switch_off_the_others_check(tmp_path):
    """x1: one folder without a mapping took the check away from the mapped ones too — and never a hold on a guess."""
    a, ct = folder(tmp_path / "a"), tmp_path / "ct"
    only = folder(tmp_path / "only")
    run = Run(tmp_path, plan_of(uri=str(tmp_path / "repo"), paths=[str(ct / "a"), str(only)],
                                maps=[{"host": str(a), "snap": str(ct / "a")}]))
    rc, out = run()
    assert rc == 0 and "NOT thinned" not in out and len(run.snaps()) == 1, out[-1500:]
    (a / "f").unlink()
    rc, out = run()
    assert "empty now, it had files before" in out and len(run.snaps()) == 2, (run.snaps(), out[-1500:])


def test_a_folder_mounted_inside_another_is_a_folder_of_the_plan_too():
    """2: /userdata from one disk, /userdata/photos from another: on the real folders only the first was backed up."""
    maps = [{"snap": "/userdata/photos", "host": "/mnt/b"}, {"snap": "/userdata", "host": "/mnt/a"}]
    job = {"paths": ["/userdata"], "maps": maps, "real_paths": True}
    assert BM.br_live_paths(job) == ["/mnt/a", "/mnt/b"]
    assert BM.br_live_paths({**job, "excludes": ["/userdata/photos"]}) == ["/mnt/a"]
    assert BM.br_live_paths({**job, "excludes": ["photos"]}) == ["/mnt/a"]
    assert BM.br_live_paths({**job, "excludes": ["/userdata/photos/tmp"]}) == ["/mnt/a", "/mnt/b"]
    # one that comes along anyway isn't named twice (root's layer refuses a folder inside another)
    assert BM.br_expand("/u", [{"snap": "/u", "host": "/s"}, {"snap": "/u/x", "host": "/s/x"}]) == ["/s"]
    assert BM.br_expand("/u", [{"snap": "/u", "host": "/s/x"}, {"snap": "/u/x", "host": "/s"}]) == ["/s"]
    # only a parent of mapped folders, one of which has another inside it
    assert BM.br_expand("/i", [{"snap": "/i/core", "host": "/a"}, {"snap": "/i/core/db", "host": "/b"}]) == ["/a", "/b"]


def test_nested_folders_on_the_real_paths_run(tmp_path):
    """2: the plan's script on the real folders reads both disks — also when the second one's place is inside the first."""
    ct = tmp_path / "ct"
    a, b = folder(tmp_path / "a", "one"), folder(tmp_path / "b", "two")
    folder(a / "in", "three")
    run = Run(tmp_path, plan_of(uri=str(tmp_path / "repo"), paths=[str(ct / "u")], real_paths=True, maps=[
        {"host": str(a), "snap": str(ct / "u")}, {"host": str(b), "snap": str(ct / "u/photos")},
        {"host": str(a / "in"), "snap": str(ct / "u/in")}]), root=False)   # (the password is in /tmp too: behind root's layer)
    rc, out = run()
    assert rc == 0 and "REFUSED" not in out and run.snaps() == [[str(a), str(b)]], out[-1500:]
    ls = run.restic("ls", "latest").splitlines()
    assert str(b / "f") in ls and str(a / "in" / "f") in ls
    # root's own layer takes the plan's list (it refuses one folder named inside another)
    saved = next(ln for ln in run.script.read_text().splitlines() if ln.strip().startswith("SAVED=("))
    r = subprocess.run(["unshare", "-rm", "bash", "-c", f"{BM.SHIELD_BASH}\n{saved}\n"
                        'BM_SHIELD_PAIRS=$(printf "%s\\n" "${SAVED[@]}") bm_shielded cat "$@"', "x", str(b / "f"), str(a / "in/f")],
                       capture_output=True, text=True, timeout=60)
    assert r.stdout == "twothree", r


def test_a_folder_named_inside_another_is_never_read_through_a_swapped_link(tmp_path):
    """2: a plan with /u and /u/l/x on the real folders: only /u is pinned to its place, so /u/l/x isn't handed to restic by
    itself — with /u/l swapped for a link, root read what that led to. Gone, it still holds the old snapshots."""
    ct, a, secret = tmp_path / "ct", folder(tmp_path / "a"), folder(tmp_path / "secret" / "x", "not yours")
    folder(a / "l/x", "mine")
    run = Run(tmp_path, plan_of(uri=str(tmp_path / "repo"), paths=[str(ct / "u"), str(ct / "u/l/x")], real_paths=True,
                                maps=[{"host": str(a), "snap": str(ct / "u")}]), root=False)
    rc, out = run()
    assert rc == 0 and run.snaps() == [[str(a)]] and str(a / "l/x/f") in run.restic("ls", "latest").splitlines(), out[-1500:]
    (a / "l").rename(tmp_path / "was")
    (a / "l").symlink_to(secret.parent)
    rc, out = run()
    assert str(a / "l/x/f") not in run.restic("ls", "latest").splitlines(), out[-1500:]
    (a / "l").unlink()
    rc, out = run()
    assert f"not there, so skipped: {a / 'l/x'}" in out and [str(a)] in run.snaps() and len(run.snaps()) > 1, out[-1500:]


@pytest.mark.parametrize("order", [(0, 1, 2), (2, 1, 0), (1, 2, 0)])
def test_nested_mounts_never_cover_each_other(tmp_path, order):
    """3: the inner folder mounted first was covered by the outer one — backed up empty, with ✅."""
    ct = tmp_path / "ct"
    a, b, c = folder(tmp_path / "a"), folder(tmp_path / "b", "photo"), folder(tmp_path / "c", "2024")
    (a / "photos").mkdir()                                           # (Docker made these mount points)
    (b / "2024").mkdir()
    maps = [{"host": str(a), "snap": str(ct / "u")}, {"host": str(b), "snap": str(ct / "u/photos")},
            {"host": str(c), "snap": str(ct / "u/photos/2024")}]
    run = Run(tmp_path, plan_of(uri=str(tmp_path / "repo"), paths=[str(ct / "u")], maps=[maps[i] for i in order]))
    rc, out = run()
    assert rc == 0, out[-1500:]
    for f, want in (("u/f", "x"), ("u/photos/f", "photo"), ("u/photos/2024/f", "2024")):
        assert run.restic("dump", "latest", str(ct / f)) == want, (f, out[-1500:])


def test_a_mount_never_covers_the_place_another_is_read_from(tmp_path):
    """3: a pool shown at /data, and this computer's own /data/photos at /data/photos: opened before anything is mounted."""
    data, pool = tmp_path / "data", folder(tmp_path / "pool")
    folder(data / "photos", "mine")
    (pool / "photos").mkdir()
    run = Run(tmp_path, plan_of(uri=str(tmp_path / "repo"), paths=[str(data)], maps=[
        {"host": str(pool), "snap": str(data)}, {"host": str(data / "photos"), "snap": str(data / "photos")}]))
    rc, out = run()
    assert rc == 0 and run.restic("dump", "latest", str(data / "photos/f")) == "mine", out[-1500:]


def test_a_dry_run_that_couldnt_open_the_repository_fails(tmp_path):
    """13: it said ✅ done whatever happened."""
    a = folder(tmp_path / "a")
    run = Run(tmp_path, plan_of(uri=str(tmp_path / "repo"), paths=[str(a)]))
    assert run("--dry-run")[0] == 0
    run.pw.write_text("wrong\n")
    rc, out = run("--dry-run")
    assert rc == 1 and "wrong password" in out and not list((tmp_path / "sys/var/lib").rglob("*.json")), out[-1500:]


# ── the importer ────────────────────────────────────────────────────────────────────────────────────────────────

def view_of(name: str, uri: str, **more) -> dict:
    return {**{k: v for k, v in plan_of(name, uri).items() if k != "name"}, "instance": "", "password": "pw", "pass_file_host": "",
            "problems": [], "schedule_note": "", **more}


OPTS = {"alert": "", "alert_extras": False, "prune": True, "timers": True, "userconf": False}


class App:
    """The app, with what root would do written down instead of done."""

    def __init__(self, bm, app, monkeypatch) -> None:
        self.app, self.installs, self.ran, self.shown, self.asked = app, [], [], [], []
        self.fail: set = set()
        self.cb: list = []
        monkeypatch.setattr(app, "_prime_sudo", lambda: True)
        monkeypatch.setattr(bm, "_install_br_job", lambda job, pw: self.installs.append(json.loads(json.dumps(job))) or (
            (False, "refused") if job["name"] in self.fail else (True, "ok")))
        monkeypatch.setattr(bm, "install_outbox", lambda *a: (True, ""))
        monkeypatch.setattr(bm, "install_check", lambda *a: (True, "", None))
        monkeypatch.setattr(bm, "root_realpath", lambda p: p)
        monkeypatch.setattr(bm, "_run_quiet", lambda argv, **k: self.ran.append(list(argv)) or (1 if "cat" in argv else 0, ""))
        monkeypatch.setattr(app, "push_screen", lambda scr, fn=None, **k: self.cb.append((scr, fn)))
        monkeypatch.setattr(app, "_show_text", lambda t, x: self.shown.append(x))
        monkeypatch.setattr(app, "_result", lambda t, ok, x: self.shown.append((ok, x)))
        monkeypatch.setattr(app, "_confirm", lambda title, body, label, yes, variant="error", *a, **k:
                            self.asked.append((title, body, variant)) or yes())

    def confirm_import(self, views: list, opts: dict | None = None, container=None, errors=()) -> str:
        self.app._br_confirm([(v, {"error": "wrong password"} if v["plan_id"] in errors else {"count": 0}) for v in views],
                             {**OPTS, **(opts or {})}, container)
        self.cb[-1][1]({})
        return self.shown[-1]


async def with_app(bm, monkeypatch, body) -> None:
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        with monkeypatch.context() as mp:
            r = body(App(bm, app, mp), app)
            if r is not None:
                await r


async def test_importing_again_keeps_the_folders_added_here(bm, monkeypatch):
    """4: the added folders left destination 1 while the editor still showed them."""
    def body(w, app):
        old = plan_of("docs", "/srv/repo", paths=["/data", "/srv/add"], maps=[{"host": "/srv/a", "snap": "/data"}],
                      real_paths=True, added_paths=["/srv/add"])
        app.state["backrest_jobs"] = [old]
        w.confirm_import([view_of("docs", "/srv/repo", maps=[{"host": "/srv/a", "snap": "/data"}])])
        job = app.state["backrest_jobs"][0]
        assert job["added_paths"] == ["/srv/add"] and bm.br_live_paths(job) == ["/srv/a", "/srv/add"]
    await with_app(bm, monkeypatch, body)


async def test_a_new_plan_never_takes_a_merged_plans_files(bm, monkeypatch):
    """5: 'photos' merged into 'docs' still reads photos.pass; another 'photos' imported later wrote over it."""
    def body(w, app):
        merged = plan_of("photos", "/srv/one")
        app.state["backrest_jobs"] = [plan_of("docs", "/srv/docs", merged_plans=[merged])]
        w.confirm_import([view_of("photos", "/srv/two", repo_id="other")])
        assert [d["name"] for j in app.state["backrest_jobs"] for d in bm.br_dests(j)] == ["docs", "photos", "photos-2"]
        # nor does a removed plan that comes back
        m = {"kind": "br", "entry": plan_of("photos", "/srv/three"), "dir": "/nonexistent", "files": []}
        ok, notes = bm.trash_restore(m, {"backrest_jobs": app.state["backrest_jobs"][:1]})
        assert not ok and "password file" in notes[0]
    await with_app(bm, monkeypatch, body)


async def test_docker_volumes_can_be_imported_split_and_brought_back(bm, monkeypatch, tmp_path):
    """6: refused with "open the plan and save it" — a plan that isn't there can't be opened. You're asked, typed."""
    def body(w, app):
        maps = [{"host": DOCKER_VOL, "snap": "/data"}]
        out = w.confirm_import([view_of("vol", "/srv/repo", maps=maps)])
        assert "✅ vol" in out and [j["name"] for j in app.state["backrest_jobs"]] == ["vol"]
        assert DOCKER_VOL in w.asked[-1][1] and w.asked[-1][2] == "error"
        assert not any("_places_ok" in j for j in app.state["backrest_jobs"])
        # split
        m = plan_of("b", "/srv/b", maps=maps)
        app.state["backrest_jobs"] = [plan_of("lead", "/srv/l", merged_plans=[m])]
        w.installs.clear()
        app._split_br([m])
        assert "b" in [j["name"] for j in w.installs] and DOCKER_VOL in w.asked[-1][1], w.shown[-1]
        # a removed plan: never by a word in the deleted copy itself
        d = tmp_path / "t"
        (d / "files").mkdir(parents=True)
        (d / "files" / "pw").write_text("pw\n")
        item = {"kind": "br", "entry": {**plan_of("c", "/srv/c", maps=maps), "_places_ok": True}, "dir": str(d), "label": "c", "files": [
            {"stored": "pw", "path": str(bm.BR_SECRET_DIR / "c") + ".pass", "root": True, "mode": 0o600}]}
        ok, notes = bm.trash_restore(json.loads(json.dumps(item)), {"backrest_jobs": []})
        assert not ok and "lead somewhere else" in notes[0]
        app.state["backrest_jobs"] = []
        app._trash_selected = lambda: item
        n = len(w.asked)
        assert app._handle_trash_button("btn-trash-restore")
        assert len(w.asked) == n + 2 and [j["name"] for j in app.state["backrest_jobs"]] == ["c"], w.shown[-1]
    await with_app(bm, monkeypatch, body)


async def test_saying_no_to_the_folders_imports_nothing(bm, monkeypatch):
    """6: declined: no plan, nothing installed, the container left alone."""
    def body(w, app):
        app.state["backrest_jobs"] = []
        app._confirm = lambda *a, **k: w.asked.append(a)
        app._br_confirm([(view_of("vol", "/srv/repo", maps=[{"host": DOCKER_VOL, "snap": "/data"}]), {"count": 0})],
                        {**OPTS, "stop": True}, {"id": "abc", "name": "backrest", "cli": ["docker"]})
        w.cb[-1][1]({})
        assert w.asked and not w.installs and not app.state["backrest_jobs"] and ["docker", "stop", "abc"] not in w.ran
    await with_app(bm, monkeypatch, body)


async def test_backrest_is_only_stopped_when_every_plan_made_it(bm, monkeypatch):
    """7: the container was stopped although a plan couldn't be installed (or its repository not opened)."""
    cont = {"id": "abc", "name": "backrest", "cli": ["docker"]}
    stop = ["docker", "stop", "abc"]

    def body(w, app):
        app.state["backrest_jobs"] = []
        a, b = view_of("a", "/srv/a"), view_of("b", "/srv/b")
        w.fail = {"b"}
        out = w.confirm_import([a, b], {"stop": True}, cont)
        assert stop not in w.ran and "left running: b is" in out
        w.fail = set()
        app.state["backrest_jobs"] = []
        out = w.confirm_import([a, b], {"stop": True}, cont, errors=("a",))
        assert stop not in w.ran and "left running: a is" in out
        app.state["backrest_jobs"] = []
        out = w.confirm_import([a, b], {"stop": True, "unticked": ["music"]}, cont)
        assert stop in w.ran and "Stopped container" in out and "music" in out
    await with_app(bm, monkeypatch, body)


@pytest.mark.parametrize("bad", [{"repo_flags": ["-o", "sftp.command=/home/x/evil.sh"]}, {"uri": "rclone::sftp,ssh=/home/x/evil:x"},
                                 {"env": {"RCLONE_PASSWORD_COMMAND": "/home/x/evil.sh"}}, {"conf": "[n]\ntype = sftp\nssh = /home/x/evil.sh\n"}])
def test_the_check_before_an_import_refuses_what_saving_refuses(monkeypatch, tmp_path, bad):
    """8: Check Repositories ran restic as root with settings the plan itself would be refused for."""
    ran = []
    monkeypatch.setattr(BM, "restic_env_run", lambda env, args, **k: ran.append(args) or (0, "[]"))
    monkeypatch.setattr(BM, "_sudo_install_bytes", lambda data, dest, mode: ran.append(str(dest)) or (True, ""))
    conf = tmp_path / "rclone.conf"
    conf.write_text(bad.pop("conf", "[n]\ntype = b2\n"))
    good = view_of("p", "rclone:n:x", rclone_conf=str(conf))
    res = BM.br_probe({**good, **bad}, "pw")
    assert res.get("error") and not ran, (res, ran)
    conf.write_text("[n]\ntype = b2\n")
    assert BM.br_probe(good, "pw") == {"snap": None, "count": 0} and ran


async def test_a_switched_off_destination_runs_again_once_split_off(bm, monkeypatch):
    """9: the split plan stayed switched off: every run failed, and no page could switch it on."""
    def body(w, app):
        m = plan_of("b", "/srv/b", disabled=True)
        app.state["backrest_jobs"] = [plan_of("lead", "/srv/l", merged_plans=[m])]
        app._split_br([m])
        assert all("ON=1" in bm.br_script(j) for j in app.state["backrest_jobs"])
        assert "b: switched off now" in w.asked[0][1] and w.shown[-1][0] and "backs up again now" in w.shown[-1][1]
        # the other way round: the first one switched off, the last other one split off
        m = plan_of("b", "/srv/b")
        app.state["backrest_jobs"] = [plan_of("lead", "/srv/l", disabled=True, merged_plans=[m])]
        app._split_br([m])
        assert all("ON=1" in bm.br_script(j) for j in app.state["backrest_jobs"]) and "lead: switched off" in w.asked[-1][1]
        # split off by an older version: the editor shows the tick
        app._br_edit(plan_of("old", "/srv/o", disabled=True))
        assert "dest0" in [f.get("id") for f in w.cb[-1][0].fields]
    await with_app(bm, monkeypatch, body)


def config_file(tmp_path, password, repo_id: str = "nas.local", uri: str = "/srv/repo") -> str:
    f = tmp_path / "config.json"
    f.write_text(json.dumps({"instance": "i", "repos": [{"id": repo_id, "uri": uri, "password": password}],
                             "plans": [{"id": "docs", "repo": repo_id, "paths": ["/srv/a"]}]}))
    return str(f)


@pytest.mark.parametrize("password", ["", "${MY_PW}"])
async def test_a_missing_password_is_asked_for(bm, monkeypatch, tmp_path, password):
    """10, 15: a repository called nas.local ended the app; a password Backrest fills in itself had no field to type it in."""
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app.state["backrest_jobs"] = []
        probed = []
        monkeypatch.setattr(bm, "br_probe", lambda view, pw: probed.append(pw) or {"error": "x"})
        app._br_load(config_file(tmp_path, password, uri="rest:https://alex:hunter22@nas:8000/x"), [], {}, "manual", None)
        await pilot.pause(0.3)
        form = app.screen
        field = [f for f in form.fields if f.get("password")]
        assert len(field) == 1 and "nas.local" in field[0]["label"]
        assert "hunter22" not in json.dumps(form.fields, default=str)          # (16: no login on the screen)
        form.query_one(f"#f-{field[0]['id']}").value = "real"
        vals = form.collect()
        form.dismiss(vals)
        for _ in range(40):
            await pilot.pause(0.05)
            if probed:
                break
        assert probed == ["real"]


async def test_logins_stay_out_of_the_plan_windows(bm, monkeypatch):
    """16: the edit window and the split menu showed the repository's password."""
    def body(w, app):
        m = plan_of("b", "rest:https://alex:hunter22@nas/b")
        lead = plan_of("a", "rest:https://alex:hunter22@nas/a", merged_plans=[m])
        app.state["backrest_jobs"] = [lead]
        app._br_edit(lead)
        assert "hunter22" not in json.dumps(w.cb[-1][0].fields, default=str)
        menus = []
        app._menu_fns = lambda title, opts: menus.append([t for t, _f in opts])
        app._split_job("backrest", lead)
        app._split_br([m])
        assert "hunter22" not in json.dumps([menus, w.shown, w.asked]) and menus
    await with_app(bm, monkeypatch, body)


async def test_a_plan_without_mappings_switches_to_the_real_folders(bm, monkeypatch):
    """1, 2: "these folders aren't mapped" for a plan whose paths are the real ones; a nested folder is in the list."""
    def body(w, app):
        monkeypatch.setattr(bm.subprocess, "run", lambda a, *x, **k: subprocess.CompletedProcess(a, 0, "", ""))
        app._menu_fns = lambda *a: None
        job = plan_of("n", "/srv/r", paths=["/srv/a"])
        app.state["backrest_jobs"] = [job]
        app._br_real_paths(job)
        assert job.get("real_paths") and bm.br_live_paths(job) == ["/srv/a"], w.shown
        job = plan_of("n", "/srv/r", paths=["/u"], maps=[{"host": "/srv/a", "snap": "/u"}, {"host": "/srv/b", "snap": "/u/p"}])
        app._br_real_paths(job)
        assert "/srv/a, /srv/b" in w.asked[-1][1]
    await with_app(bm, monkeypatch, body)


def test_a_plan_set_to_manual_stops_its_timer(monkeypatch):
    """11: the timer's file was deleted while systemd kept it running on the old schedule."""
    ran = []
    monkeypatch.setattr(BM.subprocess, "run", lambda a, *x, **k: ran.append(" ".join(map(str, a))) or
                        subprocess.CompletedProcess(a, 0, "", ""))
    monkeypatch.setattr(BM, "_sudo_install_file", lambda *a: (True, ""))
    monkeypatch.setattr(BM, "_sudo_install_bytes", lambda *a: (True, ""))
    assert BM._install_br_job(plan_of("m", schedule=""), None)[0]
    at = [next(i for i, c in enumerate(ran) if w in c) for w in
          ("disable --now backupmanager-backrest-m.timer", "rm -f /etc/systemd/system/backupmanager-backrest-m.timer", "daemon-reload")]
    assert at == sorted(at), ran


def test_an_option_that_runs_its_folder_as_a_program_is_refused():
    """12: restic 0.17's --stdin-from-command runs the first path, here as root."""
    assert BM.br_plan_problem(plan_of("p", flags=["--stdin-from-command"]))
    assert BM.br_plan_problem(plan_of("p", repo_flags=["--stdin-from-command=true"]))
    assert BM.br_plan_problem(plan_of("p", flags=["--exclude-caches"])) is None


def test_the_last_log_is_the_plans_own(monkeypatch, tmp_path):
    """14: 'media' showed the newest run of 'media-photos'."""
    monkeypatch.setattr(BM, "BR_LOG_DIR", tmp_path)
    for n in ("media-2026-01-01_02-00-00", "media-photos-2026-02-02_02-00-00"):
        (tmp_path / f"backupmanager-backrest-{n}.log").write_text("x")
    last = BM.BackupManagerApp._br_last_log(types.SimpleNamespace(), {"name": "media"})
    assert last.name == "backupmanager-backrest-media-2026-01-01_02-00-00.log"


async def test_a_plan_that_failed_to_import_is_never_said_to_turn_off(bm, monkeypatch):
    """import-drills-8: one plan failed, the container kept: 'turn these plans off in Backrest' named them all."""
    def body(w, app):
        app.state["backrest_jobs"] = []
        w.fail = {"photos"}
        out = w.confirm_import([view_of("docs", "/srv/docs"), view_of("photos", "/srv/photos", repo_id="p")])
        assert "❌ photos" in out and "✅ docs" in out, out
        off = next(x for x in out.splitlines() if "off in Backrest" in x)
        assert "docs" in off and "photos" not in off, out
        assert any("Leave this plan on in Backrest: photos" in x for x in out.splitlines()), out
        # nothing moved: nothing to turn off, nothing newly listed
        w.fail = {"music"}
        out = w.confirm_import([view_of("music", "/srv/music", repo_id="m")])
        assert "off in Backrest (" not in out and "now listed" not in out and "Leave this plan on" in out, out
    await with_app(bm, monkeypatch, body)
