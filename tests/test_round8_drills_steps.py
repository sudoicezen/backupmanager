"""Round 8 of the review, area "drills and steps": what root runs, repairs, checks, drills, and a repository's password."""
import os
import shlex
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from conftest import load_bm
from test_screens import close_popups

BM = load_bm()
pytestmark = pytest.mark.filterwarnings("ignore")


def _tool(folder: Path, name: str, body: str) -> None:
    folder.mkdir(exist_ok=True)
    (folder / name).write_text("#!/bin/bash\n" + body)
    (folder / name).chmod(0o755)


async def _until(pilot, cond, secs: float = 40) -> None:
    end = time.time() + secs
    while not cond() and time.time() < end:
        await pilot.pause(0.1)
    assert cond()


# ----- 2: what root runs is shown and asked about -----
def _root_files(monkeypatch) -> dict:
    files: dict = {}
    monkeypatch.setattr(BM, "_sudo_install_file", lambda text, dest, mode: (files.__setitem__(str(dest), text), (True, ""))[1])
    monkeypatch.setattr(BM, "read_bytes_maybe_root", lambda p: files[p].encode() if p in files else None)
    monkeypatch.setattr(BM.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, "", ""))
    monkeypatch.setattr(BM, "ROOT_CMDS_OK", set())
    return files


def test_a_wake_steps_command_is_asked_about(monkeypatch):
    files = _root_files(monkeypatch)
    wake = {"type": "wake", "host": "nas", "mac": "aa:bb:cc:dd:ee:ff", "sleep_after": "touch '/x y'"}
    job = {"id": "w1", "trigger": "cron-root", "source": "/a", "dest": "/b", "pre_steps": [wake]}
    assert BM.root_commands("sync", job) == ["touch '/x y'"]
    ok, msg = BM.install_pre_hook("sync", job)
    assert not ok and "touch '/x y'" in msg and not files
    BM.ROOT_CMDS_OK.add((BM.job_stem("sync", job), "touch '/x y'"))
    assert BM.install_pre_hook("sync", job)[0]
    BM.ROOT_CMDS_OK.clear()
    assert BM.install_pre_hook("sync", job)[0]                # (agreed to once: remembered in root's own file)
    # a file of root's from before this was asked: it runs the command already
    p, text = next(iter(files.items()))
    files[p] = "\n".join(x for x in text.splitlines() if not x.startswith(BM.ROOT_CMD_MARK)) + "\n"
    assert BM.root_commands_new("sync", job) == []
    wake["sleep_after"] = "touch /other"
    assert BM.root_commands_new("sync", job) == ["touch /other"]
    assert BM.root_commands("sync", {**job, "trigger": "manual"}) == []


def test_a_step_of_an_unknown_kind_is_a_command_too(monkeypatch):
    files = _root_files(monkeypatch)
    job = {"id": "u1", "trigger": "cron-root", "pre_steps": [{"type": "other", "command": "touch /x"}]}
    assert BM.root_commands_new("sync", job) == ["touch /x"] and not BM.install_pre_hook("sync", job)[0] and not files


def test_a_setting_cant_write_an_agreement_itself(monkeypatch):
    files = _root_files(monkeypatch)
    fake = "/srv\n" + BM.ROOT_CMD_MARK + BM.root_cmd_id("touch /x") + "\n"
    job = {"id": "f1", "trigger": "cron-root", "pre_steps": [{"type": "postgres", "container": "db", "folder": fake}]}
    ok, msg = BM.install_pre_hook("sync", job)
    assert not ok and "line break" in msg and not files


def test_roots_vm_step_asks_only_this_computers_libvirt(tmp_path):
    ran = tmp_path / "asked"
    _tool(tmp_path / "bin", "virsh", f'echo "$*" >> {shlex.quote(str(ran))}; echo "shut off"\n')
    env = {**os.environ, "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}"}

    def run(uri: str, root: bool, mode: str = "pause"):
        ran.unlink(missing_ok=True)
        h = tmp_path / "x.pre.sh"
        h.write_text(BM.pre_hook_script([{"type": "vm", "vm": "web", "mode": mode, "uri": uri}], "docker", root))
        return subprocess.run(["bash", str(h)], env=env, capture_output=True, text=True, timeout=60)
    r = run("qemu+ext:///system?command=/tmp/evil", True)
    assert r.returncode == 1 and "FAILED" in r.stdout and not ran.exists()
    assert run("qemu:///system", True).returncode == 0 and ran.exists()
    assert run("qemu:///session", False).returncode == 0 and "qemu:///session" in ran.read_text()
    run("qemu:///system", True, f"$(touch {tmp_path}/evil)")
    assert not (tmp_path / "evil").exists()


# ----- 6: a good definition is never emptied -----
def test_a_vm_definition_survives_a_silent_libvirt(tmp_path):
    out = tmp_path / "defs"
    out.mkdir()
    good = out / "win 11.xml"
    good.write_text("<domain>good</domain>")
    _tool(tmp_path / "bin", "virsh", 'case "$*" in *dumpxml*) [ -n "$XML" ] || exit 1; echo "$XML" ;; *domstate*) echo "shut off" ;; esac\n')
    h = tmp_path / "x.pre.sh"
    h.write_text(BM.pre_hook_script([{"type": "vm", "vm": "win 11", "mode": "pause", "folder": str(out)}], "docker"))

    def run(xml: str) -> str:
        return subprocess.run(["bash", str(h)], capture_output=True, text=True, timeout=60, env={
            **os.environ, "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}", "XML": xml}).stdout
    (out / "win 11.xml.part").write_text("left by a killed run")
    assert "WARNING: couldn't save" in run("")
    assert good.read_text() == "<domain>good</domain>" and os.listdir(out) == ["win 11.xml"]
    assert "WARNING" not in run("<domain>new</domain>")
    assert good.read_text() == "<domain>new</domain>\n" and os.listdir(out) == ["win 11.xml"]


# ----- 3, x2: who else uses the place that's about to be wiped -----
def test_every_other_user_of_a_place_is_named():
    def who(loc: str, **state) -> list[str]:
        return BM.other_users_of_location(state, loc, {})
    g = "gdrive:Photos"
    assert who(g, syncs=[{"id": "s", "source": "gdrive:", "dest": "/copy"}]) == ["sync 's'"]
    assert who(g, mounts=[{"mount_point": "/mnt/g", "remote": "gdrive:"}]) == ["mount /mnt/g"]
    plan = {"name": "p", "plan_id": "p", "uri": "/r", "merged_plans": [{"name": "q", "plan_id": "q", "uri": "rclone:gdrive:Photos/repo"}]}
    assert who(g, backrest_jobs=[plan]) == ["Backrest plan 'q'"]
    s = "bob@nas:/d/P"
    for repo in ("sftp:bob@nas:/d/P/borg", "sftp://bob@nas:22//d/P/borg", "ssh://bob@nas/d/P/borg", "ssh://bob@nas:2222/d//P/borg",
                 "bob@nas:/d/P/borg", "ssh://nas/d/P", "sftp:nas:/d", "ssh://bob@NAS/./P/borg"):
        assert who(s, backup_jobs=[{"name": "b", "repo": repo}]) == ["backup 'b'"], repo
    for repo in ("sftp:bob@nas:/d/Pictures", "ssh://bob@other/d/P/borg", "/d/P/borg", "gdrive:d/P/borg", "ssh://bob@nas/./borg", "rest:https://nas/d/P"):
        assert who(s, backup_jobs=[{"name": "b", "repo": repo}]) == [], repo
    assert who(g, syncs=[{"id": "s", "source": "gdrive:Photos2", "dest": "other:Photos"}]) == []
    assert who(g, syncs=[{"id": "s", "source": "/x", "dest": "gdrive:/Photos//2024/"}]) == ["sync 's'"]


# ----- 7: a check that looked at nothing -----
@pytest.mark.parametrize("kind", ["restic", "backrest"])
def test_a_check_with_everything_switched_off_isnt_ok(tmp_path, monkeypatch, kind):
    monkeypatch.setattr(BM, "RESTIC_LOGS_DIR", tmp_path / "logs")
    monkeypatch.setattr(BM, "BR_LOG_DIR", tmp_path / "logs")
    monkeypatch.setattr(BM, "outbox_bash", lambda *a, **k: "bm_outbox() { echo SENT; }")
    job = {"name": "off", "repo": "/nowhere", "password_file": "/p", "sources": ["/x"], "disabled": True} if kind == "restic" else \
        {"name": "off", "plan_id": "off", "uri": "/nowhere", "paths": ["/x"], "disabled": True}
    r = subprocess.run(["bash", "-c", BM.check_script(kind, job, {})], capture_output=True, text=True, timeout=60)
    time.sleep(0.2)      # (its log is written by tee, a moment after)
    assert r.returncode == 0 and "nothing checked" in r.stdout and "repositories OK" not in r.stdout and "SENT" not in r.stdout
    said = BM.last_check_result(kind, job)
    assert "nothing checked" in said and "✅" not in said and "unfinished" not in said
    assert BM._log_time(kind, job, "check") is None


def test_a_check_that_found_the_repository_in_use_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(BM, "RESTIC_LOGS_DIR", tmp_path)
    (tmp_path / "check-restic-backup-b-2026-01-01_00-00-00.log").write_text(
        "=== RESULT: no problems found; in use, so not checked: /r (checked next time) ===\n")
    said = BM.last_check_result("restic", {"name": "b"})
    assert "in use" in said and "unfinished" not in said


# ----- 4: a switched-off destination isn't repaired or unlocked -----
async def test_repair_and_unlock_leave_out_whats_switched_off(bm, tmp_path, monkeypatch):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        ran, shown = [], []

        async def fake(title, cmd, *a, **k):
            ran.append(cmd[-1])
            return 0, ""
        monkeypatch.setattr(app, "_run_backup_with_progress", fake)
        monkeypatch.setattr(app, "_engine_restore_run", lambda title, cmd, env: ran.append(cmd[-1]))
        monkeypatch.setattr(app, "_result", lambda *a, **k: shown.append(a))
        monkeypatch.setattr(app, "_prime_sudo", lambda: True)
        monkeypatch.setattr(bm, "repo_activity", lambda *a, **k: [])
        job = {"name": "two", "repo": "/good", "password_file": "/p", "sources": ["/x"],
               "extra_repos": [{"repo": "/gone", "password_file": "/p", "disabled": True}]}
        plan = {"name": "pl", "plan_id": "pl", "uri": "/good", "paths": ["/x"], "host": "h",
                "merged_plans": [{"name": "p2", "plan_id": "p2", "uri": "/gone", "paths": ["/x"], "host": "h", "disabled": True}]}
        for kind, j in (("restic", job), ("backrest", plan), ("borg", {**job, "engine": "borg"})):
            ran.clear()
            if kind != "borg":
                app._repair_run(kind, j, 1, True)
                await _until(pilot, lambda: ran, 10)
            app._unlock_dialog(kind, j)
            await pilot.pause(0.2)
            app.screen.query_one("#form-ok", bm.Button).press()
            await _until(pilot, lambda: len(ran) == (1 if kind == "borg" else 2), 10)
            for sh in ran:
                used = [ln for ln in sh.splitlines() if not ln.startswith("echo ")]
                assert "/gone: switched off" in sh and not any("/gone" in ln or "p2." in ln for ln in used), sh
        ran.clear()
        app._repair_run("restic", {**job, "disabled": True}, 1, True)
        await _until(pilot, lambda: shown, 10)
        assert not ran and "switched off" in shown[0][2]


# ----- 5: root's file wasn't written: the step isn't kept either -----
async def test_steps_root_didnt_get_arent_kept(bm, monkeypatch):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        old = {"type": "postgres", "container": "db", "folder": "/d", "label": "old"}
        plan = {"name": "pl", "plan_id": "pl", "uri": "/r", "paths": ["/x"], "pre_steps": [dict(old)]}
        app.state["backrest_jobs"] = [plan]
        got: list = []
        said: list = []
        monkeypatch.setattr(app, "set_status", said.append)
        monkeypatch.setattr(app, "_presteps_add_cmd", lambda kind, job, saved: got.append(saved))

        async def add(sudo: bool, pick: str) -> None:
            monkeypatch.setattr(app, "_prime_sudo", lambda: sudo)
            app._presteps_dialog("backrest", plan)
            await pilot.pause(0.2)
            app.screen.dismiss(pick)
            await pilot.pause(0.2)
            if pick == "cmd":
                plan["pre_steps"].append({"type": "redis", "container": "c", "folder": "/d"})
                got.pop()("Added")
                await pilot.pause(0.2)
        await add(False, "cmd")      # the password question was cancelled
        assert plan["pre_steps"] == [old] and "Nothing was changed" in said[-1]
        await add(False, "strict")
        assert not plan.get("pre_strict")
        monkeypatch.setattr(bm, "install_pre_hook", lambda kind, job: (False, "no room on the disk"))
        await add(True, "cmd")       # root's file couldn't be written
        assert plan["pre_steps"] == [old]
        monkeypatch.setattr(bm, "install_pre_hook", lambda kind, job: (True, "Saved"))
        await add(True, "cmd")
        assert len(plan["pre_steps"]) == 2


# ----- 8, 9: the forms say who runs a step, and the database's own user -----
async def test_the_step_forms_know_who_runs_them(bm, monkeypatch):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 60)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        handed: list = []
        monkeypatch.setattr(app, "_presteps_dialog", lambda kind, work, changed: handed.append(work))
        app.state["syncs"] = [{"id": "r1", "label": "r", "source": "/a", "dest": "/b", "mode": "oneway", "tool": "rsync",
                               "trigger": "cron-root", "schedule": "0 3 * * *"}]
        app.push_screen(bm.SyncJobModal(existing=app.state["syncs"][0], remotes=[]))
        await pilot.pause(0.5)
        app.screen.query_one("#s-presteps", bm.Button).press()
        await _until(pilot, lambda: handed, 10)
        work = handed[0]
        assert bm._root_hook("sync", work)
        await close_popups(app, pilot)

        def labels() -> str:
            return " ".join(str(w.render()) for w in app.screen.query(bm.Label))
        app._presteps_add_cmd("sync", work, lambda *a, **k: None)
        await pilot.pause(0.3)
        assert "as root" in labels()
        app.pop_screen()
        app._presteps_add_cmd("sync", {**work, "trigger": "manual"}, lambda *a, **k: None)
        await pilot.pause(0.3)
        assert "as you" in labels()
        app.pop_screen()
        # docker only answers with sudo: that's fine for a job root runs
        said: list = []
        monkeypatch.setattr(bm, "_container_cli", lambda: ["sudo", "-n", "docker"])
        monkeypatch.setattr(bm, "container_cli_plain", lambda: "")
        monkeypatch.setattr(bm, "_run_quiet", lambda *a, **k: (0, ""))
        monkeypatch.setattr(app, "_result", lambda t, ok, text: said.append(text))
        app._presteps_add_quiesce("sync", work, lambda *a, **k: None)
        app._presteps_add_quiesce("sync", {**work, "trigger": "manual"}, lambda *a, **k: None)
        assert "No containers found" in said[0] and "runs as you" in said[1]
        # a MariaDB container found first
        monkeypatch.setattr(bm, "list_db_containers", lambda cli: [{"name": "maria", "image": "mariadb:11", "kind": "mysql"}])
        monkeypatch.setattr(app, "_dump_folder_check", lambda kind, job, dirs, add, retry: add(""))
        job: dict = {"trigger": "cron-root", "sources": ["/a"]}
        app._presteps_add_db("sync", job, lambda *a, **k: None)
        await pilot.pause(0.3)
        assert app.screen.query_one("#f-type", bm.Select).value == "mysql"
        app.screen.query_one("#form-ok", bm.Button).press()
        await _until(pilot, lambda: job.get("pre_steps"), 10)
        assert job["pre_steps"][0]["user"] == "root"
        assert "--all-databases" in bm.pre_hook_script(job["pre_steps"], "docker")


# ----- 10: a drill on a schedule needs a schedule -----
async def test_a_drill_on_a_schedule_needs_one(bm, monkeypatch):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        put: list = []
        monkeypatch.setattr(bm, "install_drill_timer", lambda kind, job: (put.append(job["drill"]["schedule"]), (True, ""))[1])
        job = {"name": "d", "repo": "/r", "password_file": "/p", "sources": ["/x"]}
        app._drill_dialog("restic", job)
        await pilot.pause(0.3)
        form = app.screen
        form.query_one("#f-action", bm.Select).value = "schedule"
        for bad in ("manual", "  "):
            form.query_one("#f-sched-custom", bm.Input).value = bad
            form.query_one("#form-ok", bm.Button).press()
            await pilot.pause(0.3)
            assert app.screen is form and not put and not job["drill"].get("enabled")
        form.query_one("#f-sched-custom", bm.Input).value = "weekly"
        form.query_one("#form-ok", bm.Button).press()
        await _until(pilot, lambda: put, 10)
        assert put == ["weekly"]


# ----- 1, x1: a repository's new password is never only in memory -----
@pytest.fixture()
def repo(tmp_path, monkeypatch):
    real = shutil.which("restic")
    if not real:
        pytest.skip("restic isn't installed here")
    monkeypatch.setenv("RESTIC_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(BM, "RESTIC_SECRETS_DIR", tmp_path / "secrets")
    (tmp_path / "secrets").mkdir()
    pf = tmp_path / "secrets" / "job.pass"
    pf.write_text("old-password")
    subprocess.run([real, "-r", str(tmp_path / "repo"), "--password-file", str(pf), "init"], check=True, capture_output=True)
    _tool(tmp_path / "bin", "restic", f'''case "$*" in *"key passwd"*|*"key add"*)
    touch {shlex.quote(str(tmp_path))}/started
    ls {shlex.quote(str(tmp_path))}/secrets/new-password-*.pass > {shlex.quote(str(tmp_path))}/kept-then
    sleep "${{SLOW:-0}}"; [ -z "$REFUSE" ] || exit 1
    {shlex.quote(real)} "$@"; rc=$?; [ -z "$CUT" ] || rm -rf {shlex.quote(str(tmp_path))}/gone
    [ -z "$CUT" ] && exit $rc; [ "$CUT" = away ] && mv {shlex.quote(str(tmp_path))}/repo {shlex.quote(str(tmp_path))}/gone; exit 1 ;;
esac
exec {shlex.quote(real)} "$@"
''')
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{os.environ['PATH']}")

    def opens(folder: str = "repo") -> bool:
        return subprocess.run([real, "-r", str(tmp_path / folder), "--password-file", str(pf), "cat", "config"], capture_output=True).returncode == 0
    return {"pl": {"label": "r", "repo": str(tmp_path / "repo"), "pass_file": str(pf), "sudo": False, "env": {}}, "opens": opens, "pf": pf,
            "dir": tmp_path}


def _change(repo, action: str, new: str, others=()) -> dict:
    jobs = [{"name": n, "repo": repo["pl"]["repo"], "password_file": f} for n, f in [("job", str(repo["pf"])), *others]]
    return BM.repo_password_change({"restic_jobs": jobs}, "restic", repo["pl"], action, new, "job")


def _left(repo) -> list[Path]:
    return sorted((repo["dir"] / "secrets").glob("new-password-*"))


async def test_quitting_while_the_password_changes_keeps_it(bm, repo, monkeypatch):
    monkeypatch.setenv("SLOW", "3")
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 60)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        job = {"name": "job", "repo": repo["pl"]["repo"], "password_file": str(repo["pf"]), "sources": ["/x"]}
        app.state["restic_jobs"] = [job]
        app._restic_key_dialog("restic job 'job'", [repo["pl"]])
        await pilot.pause(0.3)
        app.screen.query_one("#form-ok", bm.Button).press()
        await _until(pilot, (repo["dir"] / "started").exists, 20)
        left: list = []
        monkeypatch.setattr(app, "exit", lambda *a, **k: left.append(1))
        await app.action_quit()
        assert not left                    # (said, and waited for)
        await app.action_quit()
        assert left                        # (asked again: never blocked)
        # from here on the window is gone: nothing it would do may be needed
        monkeypatch.setattr(app, "call_from_thread", lambda *a, **k: None)
        await _until(pilot, lambda: not app._key_change, 60)
    assert repo["pf"].read_text() != "old-password" and repo["opens"]()
    assert (repo["dir"] / "kept-then").read_text().strip() and not _left(repo)


@pytest.mark.parametrize("action", ["passwd", "rotate", "add"])
def test_a_changed_password_is_stored_for_every_job(repo, action):
    other = repo["dir"] / "other.pass"
    other.write_text("old-password")
    res = _change(repo, action, "a new password", [("b", str(other))])
    assert res["ok"] and not res["failed"] and not _left(repo)
    assert repo["pf"].read_text() == other.read_text() == "a new password" and repo["opens"]()


def test_a_password_change_that_stops_half_way(repo, monkeypatch):
    def change(new: str, **env) -> dict:
        for k in ("REFUSE", "CUT"):
            monkeypatch.delenv(k, raising=False)
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        return _change(repo, "passwd", new)
    res = change("never used", REFUSE="1")                   # refused: the old one stays, nothing is left behind
    assert not res["ok"] and not res["kept"] and not _left(repo) and repo["pf"].read_text() == "old-password"
    res = change("second one", CUT="after")                  # restic said it failed, and had changed it
    assert res["ok"] and repo["pf"].read_text() == "second one" and repo["opens"]() and not _left(repo)
    res = change("third one", CUT="away")                    # ... and the repository is out of reach: not known, so kept
    assert not res["ok"] and res["kept"] and Path(res["kept"]).read_text().strip() == "third one"
    assert Path(res["kept"]).stat().st_mode & 0o077 == 0 and repo["pf"].read_text() == "second one"
    os.utime(res["kept"], (time.time() - 7200,) * 2)
    assert any(res["kept"] in str(r) for r in BM.doctor_checks({}))


def test_a_stored_copy_that_cant_be_written_keeps_the_new_one(repo):
    bad = str(repo["pf"]) + "/no-such-folder/x.pass"          # (a file is in the way)
    res = _change(repo, "passwd", "a new password", [("bad", bad)])
    assert res["ok"] and [f[0] for f in res["failed"]] == ["Restic job 'bad'"] and repo["opens"]()
    assert Path(res["kept"]).read_text().strip() == "a new password"


def test_nothing_changes_when_the_new_password_cant_be_put_down(repo, monkeypatch):
    blocked = repo["dir"] / "a-file"
    blocked.write_text("")
    monkeypatch.setattr(BM, "RESTIC_SECRETS_DIR", blocked / "x")
    res = _change(repo, "passwd", "a new password")
    assert not res["ok"] and not (repo["dir"] / "started").exists() and repo["opens"]()




# ----- the second look: what the fixes themselves got wrong -----
def test_a_place_is_the_same_however_its_owner_is_written():
    same = BM.places_overlap
    assert same("My Drive:", "My Drive:Photos") and same("rclone:My Drive:Photos/repo", "My Drive:Photos")
    assert not same("My Drive:Photos", "My Other Drive:Photos") and not same("/a/My Drive:x", "My Drive:x")
    assert same("bob@nas:/d/P", "nas:/d/P/borg") and same("nas:/d", "ssh://bob@NAS:22/d/P")      # (an SSH host without its user)
    assert not same("bob@nas:/d/P", "nas:/d/Pictures") and not same("bob@nas:/d/P", "other:/d/P")
    assert BM.place_parts("g:mail/x@y:z") == ("remote g", "mail/x@y:z") and same("g:x@y:z", "g:")


async def test_a_step_root_never_ran_can_always_be_removed(bm, monkeypatch):
    """Two unwanted commands in a restored setup: removing one asked about the other, and a no brought the first back."""
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        good, a, b, bad = ({"type": "command", "command": c, "label": c} for c in ("good", "evil a", "evil b", "x"))
        bad.update(type="postgres", container="db\nx", folder="/d")
        plan = {"name": "pl", "plan_id": "pl", "uri": "/r", "paths": ["/x"], "pre_steps": [good, a, b]}
        app.state["backrest_jobs"] = [plan]
        root = f"#!/bin/bash\n{bm.ROOT_CMD_MARK}{bm.root_cmd_id('good')}\n".encode()
        monkeypatch.setattr(bm, "read_bytes_maybe_root", lambda p: root)
        monkeypatch.setattr(bm, "ROOT_CMDS_OK", set())
        monkeypatch.setattr(app, "_prime_sudo", lambda: True)
        monkeypatch.setattr(app, "_root_commands_ask", lambda found, go, otherwise=None: otherwise())

        async def remove(i: int) -> list[str]:
            app._presteps_dialog("backrest", plan)
            await pilot.pause(0.2)
            app.screen.dismiss("remove")
            await pilot.pause(0.2)
            app.screen.dismiss(str(i))
            await pilot.pause(0.2)
            return [x["label"] for x in plan["pre_steps"]]
        assert await remove(1) == ["good", "evil b"]
        assert await remove(0) == ["good", "evil b"]      # (root runs this one: it stays listed while root's file isn't written)
        plan["pre_steps"] = [good, dict(bad, label="bad 1"), dict(bad, label="bad 2")]
        assert await remove(1) == ["good", "bad 2"]


def test_a_destination_switched_on_again_is_checked(tmp_path, monkeypatch):
    """The check's script was only written from its own form: a destination switched on later was never checked."""
    for name in ("SCRIPTS_DIR", "SYSTEMD_USER_DIR", "RESTIC_LOGS_DIR"):
        monkeypatch.setattr(BM, name, tmp_path / name)
        (tmp_path / name).mkdir()
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a: (True, ""))
    for kind, make in (("restic", BM.generate_restic_backup_files), ("borg", BM.generate_engine_backup_files)):
        job = {"name": "j", "engine": kind, "repo": "/r", "password_file": "/p", "sources": ["/x"], "schedule": "daily",
               "extra_repos": [{"repo": "/second", "password_file": "/p", "disabled": True}]}
        script = tmp_path / "SCRIPTS_DIR" / f"{BM.check_unit_base(kind, job)}.sh"
        make(job, {})
        assert not script.exists()      # (a job without a check gets none)
        BM.install_check(kind, job, {})
        assert "/second: switched off" in script.read_text()
        job["extra_repos"][0]["disabled"] = False
        make(job, {})
        assert "switched off" not in script.read_text() and "/second: OK" in script.read_text()
