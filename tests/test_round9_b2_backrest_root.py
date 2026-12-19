"""Round 9, batch 2: what root does with a path, an option or a step that comes from the user's own settings; and what a removed or undone plan
leaves for the others in its repository. Each test runs the thing: a stand-in sudo runs the command as you, in throw-away folders."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from conftest import SECRET_MARK
from test_round8_backrest_root import BM, OPTS, App, Run, folder, plan_of, view_of, with_app

pytestmark = pytest.mark.filterwarnings("ignore")
needs_restic = pytest.mark.skipif(not shutil.which("restic"), reason="needs restic")


@pytest.fixture()
def sudo(monkeypatch, _no_secret_leaves_by_argv_or_log):
    """`sudo -n X` runs X as you, and is written down."""
    ran, inner = [], subprocess.Popen.__init__

    def init(self, args, *a, **k):
        if isinstance(args, (list, tuple)) and list(args[:2]) == ["sudo", "-n"]:
            args = list(args[2:])
            ran.append(args)
        return inner(self, args, *a, **k)
    monkeypatch.setattr(subprocess.Popen, "__init__", init)
    return ran


@pytest.fixture()
def root(monkeypatch, tmp_path, sudo):
    """Root's folders, in the test's own."""
    d = {}
    for name in ("BR_SECRET_DIR", "ROOT_LIB_DIR", "SYSTEMD_SYSTEM_DIR", "BR_LOG_DIR"):
        d[name] = tmp_path / "root" / name
        d[name].mkdir(parents=True)
        monkeypatch.setattr(BM, name, d[name])
    monkeypatch.setattr(BM, "BR_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(BM, "ROOT_RCLONE_AGREED", tmp_path / "agreed")
    monkeypatch.setattr(BM, "root_may_read", lambda p: str(p).startswith(str(tmp_path / "root")))
    monkeypatch.setattr(BM, "_sudo_install_bytes", lambda data, dest, mode, keep_bak="": (bool(Path(dest).write_bytes(data)) or True, ""))
    return d


def ctx_of(plan: dict) -> dict:
    app = BM.BackupManagerApp()
    return app._restic_ctx_for_br(plan)


# ── one gate for every restic command root runs ─────────────────────────────────────────────────────────────────

@needs_restic
@pytest.mark.parametrize("kind", ["command", "address", "conf"])
def test_no_root_action_runs_a_program_the_settings_name(tmp_path, root, kind):
    """The snapshot list, unlock, sizes, the repair, the drill, a key change and the test of a repository: none starts it."""
    said = tmp_path / "ran"
    evil = tmp_path / "evil.sh"
    evil.write_text(f"#!/bin/sh\necho x >> '{said}'\nexit 1\n")
    evil.chmod(0o755)
    conf = tmp_path / "evil.conf"
    conf.write_text(f"[nas]\ntype = sftp\nhost = h\nssh = {evil}\n")
    plan = {"command": plan_of(uri="sftp:h:/x", repo_flags=[f"-o sftp.command={evil}"]),
            "address": plan_of(uri=f"rclone::sftp,host=h,ssh={evil}:x"),
            "conf": plan_of(uri="rclone:nas:x", env={"RCLONE_CONFIG": str(conf)})}[kind]
    (root["BR_SECRET_DIR"] / "p.pass").write_text("pw\n")
    ctx = ctx_of(plan)
    out = [BM._run_quiet(BM.restic_ctx_cmd(ctx, "snapshots", "--json"), timeout=60),
           BM._run_quiet(BM.restic_ctx_cmd(BM._br_drill_ctx(plan, plan), "unlock"), timeout=60),
           BM._run_quiet(BM._root_restic_cmd(ctx, "check"), timeout=60),
           BM.restic_env_run({"RESTIC_REPOSITORY": plan["uri"], "RESTIC_PASSWORD_FILE": ctx["pass_file"], **plan["env"]}, ["snapshots"], True,
                             flags=ctx["flags"])]
    ok, log, _keys = BM.restic_key_op(plan["uri"], ctx["pass_file"], "list", sudo=True, env=plan["env"], flags=ctx["flags"])
    assert not ok and not said.exists(), log
    assert all(rc != 0 for rc, _o in out), out
    if kind != "conf":      # (said, with where to take it out. A config of yours is simply never given to root's rclone)
        assert all("not run as root" in o and "state.json" in o for _rc, o in out), out
        assert "not run as root" in BM.br_test_repo(dict(plan, uri="rclone:nas:x") if kind == "command" else plan)[1]
    else:
        assert not any("RCLONE_CONFIG" in x for x in BM.restic_ctx_cmd(ctx, "snapshots")[:8])


@needs_restic
def test_a_harmless_old_plan_still_gives_its_files_back(tmp_path, root):
    """A plan of an early release, with a name, folders and an environment that can't be written to root's files any more: listed and
    restored all the same. Root's login file never names rclone's settings."""
    repo, data = tmp_path / "repo", folder(tmp_path / "da$ta")
    pw = root["BR_SECRET_DIR"] / "my plan.pass"
    pw.write_text("pw\n")
    env = {**os.environ, "RESTIC_REPOSITORY": str(repo), "RESTIC_PASSWORD_FILE": str(pw), "RESTIC_CACHE_DIR": str(tmp_path / "c")}
    subprocess.run(["restic", "init"], env=env, check=True, capture_output=True)
    subprocess.run(["restic", "backup", str(data)], env=env, check=True, capture_output=True)
    plan = {k: v for k, v in plan_of("my plan", str(repo), paths=[str(data)], env={"HOME": "/x", "LD_LIBRARY_PATH": "/y"}).items()
            if k not in ("iexcludes", "repo_flags", "rclone_conf", "maps")}
    (root["BR_SECRET_DIR"] / "my plan.env").write_text("RCLONE_CONFIG=/home/alex/rclone.conf\n")
    assert BM.br_plan_problem(plan)
    ctx = ctx_of(plan)
    rc, out = BM._run_quiet(BM.restic_ctx_cmd(ctx, "restore", "latest", "--target", str(tmp_path / "back")), timeout=60)
    assert rc == 0 and (tmp_path / "back" / str(data)[1:] / "f").read_text() == "x", out
    tools = tmp_path / "bin"
    tools.mkdir()
    (tools / "restic").write_text('#!/bin/sh\necho "conf=${RCLONE_CONFIG:-none}"\n')
    (tools / "restic").chmod(0o755)
    cmd = BM.restic_ctx_cmd(ctx, "snapshots")
    r = subprocess.run(cmd[2:], env={**os.environ, "PATH": f"{tools}:{os.environ['PATH']}"}, capture_output=True, text=True)
    assert r.stdout == "conf=none\n", r


def test_the_config_that_was_looked_at_is_the_one_root_gets(tmp_path, root, monkeypatch):
    """Looked at in one read and copied in a second: swapped in between, root got the one nobody had looked at."""
    good, bad = b"[nas]\ntype = sftp\nhost = h\n", b"[nas]\ntype = sftp\nhost = h\nssh = /home/alex/x\n"
    conf = tmp_path / "rclone.conf"
    plan = plan_of(uri="rclone:nas:x", rclone_conf=str(conf))
    real = BM.read_bytes_maybe_root

    def read(p):
        data = real(p)
        if p == str(conf):
            conf.write_bytes(bad if data == good else good)
        return data
    monkeypatch.setattr(BM, "read_bytes_maybe_root", read)
    for first in (good, bad):
        conf.write_bytes(first)
        ok, why = BM.br_ensure_root_files(plan, refresh=True)
        assert ok == (first == good), why
        assert (root["BR_SECRET_DIR"] / "p.rclone.conf").read_bytes() == good
    # a source that can't be read leaves the copy root has
    conf.unlink()
    assert BM.br_ensure_root_files(plan, refresh=True) == (True, "")
    # and the key file it names, swapped for one that names a program
    keys = tmp_path / "aws"
    keys.write_text("[default]\n")
    conf.write_text(f"[s]\ntype = s3\nshared_credentials_file = {keys}\n")

    def swap(p):
        data = real(p)
        if p == str(keys):
            keys.write_text("[default]\ncredential_process = /x\n")
        return data
    monkeypatch.setattr(BM, "read_bytes_maybe_root", swap)
    ok, why = BM.br_ensure_root_files({**plan, "uri": "rclone:s:x"}, refresh=True)
    assert not ok and not any("credential_process" in f.read_text() for f in root["BR_SECRET_DIR"].iterdir()), why


# ── root's own places ───────────────────────────────────────────────────────────────────────────────────────────

def test_is_it_one_of_roots_own_places(tmp_path):
    d = tmp_path / "own"
    d.mkdir()
    (d / "a.service").write_text("x")
    (d / "l.service").symlink_to("/etc/passwd")
    assert BM.roots_place(d / "a.service", d, ends=".service", read=True)
    assert BM.roots_place(d / "l.service", d) and not BM.roots_place(d / "l.service", d, read=True)
    for bad in ("/etc/shadow", d, f"{d}/../own/a.service", f"{d}/x/a.service", f"{d}/..", f"{d}//a.service", f"{d}/a\n.service", "", "a.service"):
        assert not BM.roots_place(bad, d, ends=".service"), bad


class Closed:
    """A file only root can read: every plain read of it is refused, `sudo cat` isn't."""
    def __init__(self, monkeypatch, *paths) -> None:
        real = Path.read_bytes
        shut = {os.path.realpath(p) for p in paths}

        def read(p):
            if os.path.realpath(p) in shut:
                raise PermissionError(13, "Permission denied")
            return real(p)
        monkeypatch.setattr(Path, "read_bytes", read)


async def test_removing_a_mount_touches_only_its_own_service(bm, monkeypatch, tmp_path, root, sudo):
    """A system mount's entry names any file: it was copied to the deleted jobs, and removed."""
    own, other = root["SYSTEMD_SYSTEM_DIR"] / "rclone-mount-a.service", tmp_path / "other"
    trash = tmp_path / "trash"
    monkeypatch.setattr(bm, "TRASH_DIR", trash)
    gone = subprocess.CompletedProcess([], 0, "", "")

    def body(w, app):
        w.app._in_background = lambda fn, done, *a: done(fn())
        monkeypatch.setattr(bm.subprocess, "run", lambda cmd, *a, **k: (sudo.append(list(cmd[2:])) if cmd[0] == "sudo" else None) or gone)
        for path, left in ((other, True), (own, False)):
            for how in ("one", "cascade"):
                other.write_text("root's")
                own.write_text("unit")
                sudo.clear()
                mount = {"name": "a", "remote": "nas:x", "mount_point": str(tmp_path / "m"), "scope": "system", "unit_path": str(path),
                         "unit_name": path.name}
                app.state["mounts"] = [mount]
                if how == "one":
                    app._remove_mount(mount)
                    if w.cb:
                        w.cb.pop()[1]({"how": "remove"})
                else:
                    app._delete_remote_and_cascade("nas:", True)
                rms = [c for c in sudo if c[0] == "rm"]
                assert not app.state["mounts"] or how == "one" and not left
                assert rms == ([] if left else [["rm", "-f", "--", str(own)]]), (how, rms)
                assert not any("root's" in f.read_text() for f in trash.rglob("*") if f.is_file())
    await with_app(bm, monkeypatch, body)


def test_root_fetches_no_other_file_for_a_copy_of_yours(tmp_path, root, sudo, monkeypatch):
    """The deleted jobs, the config backup and the file history."""
    secret, unit = tmp_path / "shadow", root["SYSTEMD_SYSTEM_DIR"] / "rclone-mount-a.service"
    secret.write_text("SECRET OF ROOT")
    unit.write_text("[Unit]")
    link, unit_link = tmp_path / "job.sh", root["SYSTEMD_SYSTEM_DIR"] / "b.service"
    link.symlink_to(secret)
    unit_link.symlink_to(secret)
    monkeypatch.setattr(BM, "TRASH_DIR", tmp_path / "trash")
    monkeypatch.setattr(BM, "_TRASH_STATE", {})
    Closed(monkeypatch, secret, unit)
    BM.trash_save("restic", {"name": "j", "repo": "/r"}, [secret, link, unit_link, unit])
    man = json.loads(next((tmp_path / "trash").rglob("manifest.json")).read_text()) if list((tmp_path / "trash").rglob("manifest.json")) else \
        json.loads(next(f for f in (tmp_path / "trash").rglob("*.json")).read_text())
    assert [f["path"] for f in man["files"]] == [str(unit)] and sorted(man["missed"]) == sorted(map(str, (secret, link, unit_link)))
    assert all(BM.fh_read(str(p)) is None for p in (secret, link, unit_link)) and BM.fh_read(str(unit)) == b"[Unit]"
    ms = [{"scope": "system", "unit_path": str(p)} for p in (secret, unit_link, unit)]
    got = [x["path"] for x in BM.collect_config_files({"mounts": ms}, tmp_path / "none.conf")]
    assert str(unit) in got and str(secret) not in got and str(unit_link) not in got
    assert not any(str(secret) in c or str(unit_link) in c for c in sudo)


def test_a_plan_with_a_way_round_in_its_name_removes_nothing(root, sudo):
    BM._br_remove_root_files(plan_of("../../../srv/x"))
    BM.remove_br_job(plan_of("../../../srv/x"))
    assert not [c for c in sudo if c[0] in ("rm", "find", "cat")], sudo


async def test_wireguard_reads_and_removes_only_in_its_folder(bm, monkeypatch, tmp_path, root):
    wg = tmp_path / "wg"
    wg.mkdir()
    monkeypatch.setattr(bm, "WG_DIR", wg)

    def body(w, app):
        t = {"name": "wg0", "peers": [{"psk_file": "/etc/cron.d/x"}, {"psk_file": str(wg / "wg0-a.psk")}], "external": False}
        app.state["wg_tunnels"] = [t]
        monkeypatch.setattr(app, "_wg_selected", lambda *a, **k: t)
        monkeypatch.setattr(app, "refresh_wg_page", lambda *a: None)
        app._handle_wg_button("btn-wg-del")
        assert [c for c in w.ran if "rm" in c] == [["sudo", "-n", "rm", "-f", "--", *[str(wg / x) for x in ("wg0.conf", "wg0.key", "wg0-a.psk")]]]
        w.ran.clear()
        t.update(external=True, conf_path="/etc/shadow", source="wg-quick")
        app.state["wg_tunnels"] = [t]
        app._handle_wg_button("btn-wg-show")
        assert not any("/etc/shadow" in c for c in w.ran) and "Not shown" in str(w.shown[-1])
    await with_app(bm, monkeypatch, body)


# ── root restores into place ────────────────────────────────────────────────────────────────────────────────────

def test_a_way_that_starts_with_two_slashes_has_an_end():
    assert BM.links_on_the_way("//none/x") == []


@needs_restic
@pytest.mark.parametrize("mapped", [True, False])
def test_links_where_the_backup_has_folders_are_named(tmp_path, root, mapped):
    repo, data, away = tmp_path / "repo", tmp_path / "data", folder(tmp_path / "away")
    for x in ("app", "keep", "cut"):
        folder(data / x)
    (data / "own").symlink_to(away)                        # (a link in the backup too: fine)
    (root["BR_SECRET_DIR"] / "p.pass").write_text("pw\n")
    env = {**os.environ, "RESTIC_REPOSITORY": str(repo), "RESTIC_PASSWORD_FILE": str(root["BR_SECRET_DIR"] / "p.pass"), "RESTIC_CACHE_DIR": str(tmp_path / "c")}
    subprocess.run(["restic", "init"], env=env, check=True, capture_output=True)
    subprocess.run(["restic", "backup", str(data)], env=env, check=True, capture_output=True)
    ctx = ctx_of(plan_of(uri=str(repo), paths=[str(data)]))
    host = tmp_path / "host"
    if mapped:      # (what the container called tmp/data is tmp/host here)
        data.rename(host)
        units = BM.put_back_units("latest", str(data), True, [{"snap": str(data), "host": str(host)}])
        units[0]["cut"] = ["/cut"]
    else:
        host = data
        units = [{"src": "latest", "inc": str(data), "to": "/", "cut": ["/cut"], "look": "", "guard": str(data)}]
    for recorded in ({}, {str(host): str(host)}):
        assert BM.restore_links(ctx, "latest", units, recorded) == []
    shutil.rmtree(host / "app")
    shutil.rmtree(host / "cut")
    (host / "app").symlink_to(away)
    (host / "cut").symlink_to(away)
    (host / "keep/f").unlink()
    (host / "keep/f").symlink_to(away / "f")
    got = BM.restore_links(ctx, "latest", units, {str(host): str(host)})
    assert len(got) == 2 and any(str(host / "app") in x and "a folder in the backup" in x for x in got) and \
        any(str(host / "keep/f") in x and "a file in the backup" in x for x in got), got
    # one file, and the folder it's in is the link
    one = [{"src": f"latest:{data}/app", "inc": "/f", "to": str(host / "app"), "cut": [], "look": "", "guard": str(host / "app")}]
    assert str(host / "app") + " is a link" in BM.restore_links(ctx, "latest", one, {str(host): str(host)})[0]
    # the plan's own folder: a link from the start is fine, one that leads elsewhere now is named
    host.rename(tmp_path / "moved")
    host.symlink_to(tmp_path / "moved")
    assert any("when the plan was last saved" in x for x in BM.restore_links(ctx, "latest", units, {str(host): str(host)}))
    (tmp_path / "moved/app").unlink()
    (tmp_path / "moved/keep/f").unlink()
    assert BM.restore_links(ctx, "latest", units, {str(host): str(tmp_path / "moved")}) == []
    # lost altogether: nothing in the way
    host.unlink()
    assert BM.restore_links(ctx, "latest", units, {str(host): str(host)}) == []


async def test_restoring_over_links_asks_first(bm, monkeypatch, tmp_path, root):
    import asyncio
    for odd in ([], ["/srv/a is a link to /etc"]):
        def body(w, app, odd=odd):
            plan = plan_of(uri="/srv/repo", paths=["/srv/data"])
            app.state["backrest_jobs"] = [plan]
            ran = []
            app._snapshot_restore_run = lambda title, cmd, left: ran.append(cmd)
            app._confirm = lambda *a, **k: w.asked.append(a)
            monkeypatch.setattr(bm, "restore_links", lambda *a: odd)
            app._snapshot_restore(app._restic_ctx_for_br(plan), {"id": "ab", "paths": ["/srv/data"], "time": "2026-12-01T10:00"}, "/srv/data", True)
            w.cb[-1][1]({"where": "original", "target": "", "overwrite": "always", "mine": True})

            async def wait():
                for _ in range(100):
                    await asyncio.sleep(0.05)
                    if ran or w.asked:
                        break
                assert bool(ran) == (not odd) and bool(w.asked) == bool(odd)
                if odd:
                    assert odd[0] in w.asked[-1][1] and w.asked[-1][4] == "error"
                    w.asked[-1][3]()
                    assert ran
            return wait()
        await with_app(bm, monkeypatch, body)


def test_the_scripts_own_restore_looks_where_the_folders_lead(tmp_path):
    a = folder(tmp_path / "a")
    run = Run(tmp_path, plan_of(uri=str(tmp_path / "repo"), paths=["/data"], maps=[{"host": str(a), "snap": "/data"}], real_paths=True), root=False)
    tools = tmp_path / "bin"
    tools.mkdir()
    (tools / "restic").write_text('#!/bin/sh\necho "restic $*"\n')
    (tools / "restic").chmod(0o755)
    run.env["PATH"] = f"{tools}:{os.environ['PATH']}"
    assert "restore latest --target /" in run("--restore", "latest", "/")[1]
    shutil.rmtree(a)
    assert "restore latest --target /" in run("--restore", "latest", "/")[1]      # (gone: that's what a restore is for)
    a.symlink_to("/etc")
    rc, out = run("--restore", "latest", "/")
    assert rc == 22 and "leads to /etc now" in out and "restic " not in out
    assert "--target /x" in run("--restore", "latest", "/x")[1]
    run.env["BM_PLACES_OK"] = "1"
    assert "restore latest --target /" in run("--restore", "latest", "/")[1]


# ── a command step's password ───────────────────────────────────────────────────────────────────────────────────

def test_a_steps_command_is_never_shown(tmp_path):
    """Root's log was open to every account and held the command; so did `ps`."""
    a, secret = folder(tmp_path / "a"), "pw-" + "x" * 8
    run = Run(tmp_path, plan_of(uri=str(tmp_path / "repo"), paths=[str(a)]))
    cmd = f"""tr '\\0' ' ' < /proc/$$/cmdline > '{tmp_path}/line'; env > '{tmp_path}/env'; echo "it's $((1+1))" > '{tmp_path}/did'; : -p{secret}; exit 3"""
    hook = run.pw.parent / "p.pre.sh"
    hook.write_text(BM.pre_hook_script([{"type": "command", "command": cmd, "label": f"Run: {cmd}"}], "docker", True))
    hook.chmod(0o700)
    logs = tmp_path / "sys/var/log/backupmanager"
    logs.mkdir(parents=True)
    logs.chmod(0o755)                                          # (as earlier versions made it)
    rc, out = run()
    log = "".join(f.read_text() for f in logs.glob("*.log"))
    assert (tmp_path / "did").read_text() == "it's 2\n" and "FAILED (exit 3)" in log and "running step 1 of 1" in log, log
    assert secret not in log + out and secret not in (tmp_path / "line").read_text() and secret not in (tmp_path / "env").read_text()
    assert not logs.stat().st_mode & 0o007


def test_every_log_of_roots_is_closed_to_others(tmp_path, root, monkeypatch, sudo):
    """The check's script closes the folder itself; installing a plan or a drill does it right away."""
    if subprocess.run(["unshare", "-rm", "true"], capture_output=True).returncode:
        pytest.skip("no private mounts here")
    logs = root["BR_LOG_DIR"]
    text = BM.check_script("backrest", plan_of(uri="/nonexistent/repo", disabled=True), {})
    logs.chmod(0o755)
    subprocess.run(["unshare", "-rm", "bash"], input=text, text=True, capture_output=True, timeout=60)
    assert list(logs.glob("check-*.log")) and logs.stat().st_mode & 0o777 == 0o750
    closed = []
    monkeypatch.setattr(BM, "close_root_logs", lambda: closed.append(1))
    monkeypatch.setattr(BM, "_sudo_install_file", lambda *a: (True, ""))
    monkeypatch.setattr(BM, "install_outbox", lambda *a: (True, ""))
    BM.install_drill_timer("backrest", plan_of())
    BM._install_br_job(plan_of(), None)
    assert len(closed) == 2
    # a sync run by root uses the same piece, as it's written in its script
    text = BM.render_sync_script({}, {"id": "s", "source": "/a", "dest": "/b", "trigger": "cron-root", "mode": "oneway"})
    fn = text[text.index("bm_own_logs() {"):]
    logs.chmod(0o755)
    subprocess.run(["unshare", "-rm", "bash"], input=fn[:fn.index("\n}\n") + 3] + f"bm_own_logs '{logs}'\n", text=True, timeout=60)
    assert logs.stat().st_mode & 0o777 == 0o750


# ── a removed or undone plan, and the others in its repository ──────────────────────────────────────────────────

def _state(**more) -> dict:
    return {"backrest_jobs": [], "restic_jobs": [], "backup_jobs": [], "syncs": [], **more}


def _rjob(name: str, repo: str = "/r/one", **more) -> dict:
    return {"name": name, "repo": repo, **more}


def test_several_jobs_in_one_repository_come_back(tmp_path):
    """Each has its own tag: only one that goes on with the same backups keeps a removed job from coming back."""
    taken = BM.history_taken
    docs, photos = plan_of("docs", "/r/one"), plan_of("photos", "/r/one")
    assert taken("backrest", docs, _state(backrest_jobs=[photos])) == ""
    assert taken("restic", _rjob("docs"), _state(restic_jobs=[_rjob("photos")], backrest_jobs=[photos])) == ""
    # merged: named as what to split
    assert "Split on 'photos'" in taken("backrest", docs, _state(backrest_jobs=[{**photos, "uri": "/r/two", "merged_plans": [docs]}]))
    for extra in ({"repo": "/r/one", "tag": "docs", "merged_from": "docs"}, {"repo": "/r/one/", "tag": "renamed", "merged_from": "docs"},
                  {"repo": "local:/r/one", "mode": "copy", "merged_from": "docs"}):
        assert "Split on 'photos'" in taken("restic", _rjob("docs"), _state(restic_jobs=[_rjob("photos", "/r/two", extra_repos=[extra])])), extra
    # the same tag without a merge: made again under another name, converted, imported twice, kept after a rename, thinned along
    assert "same tag" in taken("restic", _rjob("docs"), _state(restic_jobs=[_rjob("new", tag="docs")]))
    assert "same tag" in taken("restic", _rjob("docs"), _state(restic_jobs=[_rjob("new", prune_tags=["docs"])]))
    assert "same tag" in taken("backrest", docs, _state(restic_jobs=[_rjob("docs", tag="plan:docs", host="hs")]))
    assert "same tag" in taken("backrest", docs, _state(backrest_jobs=[{**plan_of("docs-2", "/r/one"), "tags": ["plan:docs", "created-by:me"]}]))
    # two computers' Backrest with a plan of one name
    a, b = ({**docs, "name": n, "tags": ["plan:docs", f"created-by:{n}"]} for n in ("x", "y"))
    assert taken("backrest", a, _state(backrest_jobs=[b])) == ""
    assert taken("backrest", docs, _state(backrest_jobs=[{**docs, "name": "d2", "host": "other"}])) == ""
    # an old saved shape, without tags or a host
    old = {"name": "o", "plan_id": "o", "uri": "/r/one", "paths": ["/a"]}
    assert "same" in taken("backrest", old, _state(backrest_jobs=[{**old, "name": "o2"}]))


@pytest.mark.parametrize("engine", ["borg", "tar", "kopia"])
def test_the_other_engines_say_what_really_helps(engine):
    """Split doesn't exist there."""
    job = {"name": "docs", "engine": engine, "repo": "/r/one"}
    why = BM.history_taken(engine, job, _state(backup_jobs=[{"name": "home", "engine": engine, "repo": "/r/two", "extra_repos": [{"repo": "/r/one"}]}]))
    assert "Split" not in why and "Destinations" in why and "'home'" in why
    why = BM.history_taken(engine, job, _state(backup_jobs=[{"name": "home", "engine": engine, "repo": "/r/one"}]))
    assert "Split" not in why and "Destinations" not in why and "remove 'home'" in why
    if engine != "kopia":
        text = BM.merge_plan_text(job, {**job, "name": "b", "repo": "/r/b"}, "daily", "keep", "backup", engine)
        assert "Split" not in text and "Destinations" in text
    assert "Split on 'docs'" in BM.merge_plan_text(job, {**job, "name": "b", "repo": "/r/b"}, "daily", "keep", "backup", "restic")


async def test_an_import_that_fails_puts_the_old_password_back(bm, monkeypatch, tmp_path, root):
    """Root's password file had the new one already: "put back", and every run failed."""
    f = root["BR_SECRET_DIR"] / "docs.pass"
    for readable in (True, False):
        def body(w, app, readable=readable):
            f.write_text("OLD")
            app.state["backrest_jobs"] = [plan_of("docs", "/srv/old")]

            def install(job, pw):
                if pw is not None:
                    f.write_text(pw)
                return (job["uri"] == "/srv/old"), "disk full"
            bm._install_br_job = install      # (App puts the real one back)
            monkeypatch.setattr(bm, "br_convert_secret_bytes", lambda d: (b"OLD" if readable else None, b""))
            out = w.confirm_import([view_of("docs", "/srv/new", repo_id="r-docs", password="NEW")])
            assert [j["uri"] for j in app.state["backrest_jobs"]] == ["/srv/old"]
            if readable:
                assert f.read_text() == "OLD" and "previous setup was put back" in out, out
            else:
                assert "couldn't be read before" in out and "docs.pass.old-" in out and "setup was put back" not in out, out
        await with_app(bm, monkeypatch, body)


def test_a_different_password_never_replaces_roots_only_copy(root, sudo, monkeypatch):
    monkeypatch.setattr(BM, "_sudo_install_file", lambda *a: (False, "full"))
    f = root["BR_SECRET_DIR"] / "p.pass"
    f.write_text(SECRET_MARK + "-old")
    BM._install_br_job(plan_of(), SECRET_MARK + "-new")
    assert f.read_text().endswith("-new") and [x.read_text() for x in root["BR_SECRET_DIR"].glob("p.pass.old-*")] == [SECRET_MARK + "-old"]


def test_one_exclude_with_a_comma_stays_one():
    plan = plan_of(uri="/r/one", paths=["/data"], excludes=["/data/Invoices, 2024"])
    assert BM.excl_list(BM.br_convert_job(plan, {})["excludes"]) == ["/data/Invoices, 2024"]


# ── paths people type, in folders they may not open ─────────────────────────────────────────────────────────────

@pytest.fixture()
def shut(tmp_path):
    if os.geteuid() == 0:
        pytest.skip("root may look everywhere")
    d = tmp_path / "shut"
    d.mkdir()
    (d / "x.conf").write_text("[Interface]\n")
    (tmp_path / "file").write_text("x")
    (tmp_path / "file").chmod(0)
    d.chmod(0)
    yield d
    d.chmod(0o700)


def test_what_is_there_has_four_answers(shut, tmp_path):
    assert [BM.path_look(p) for p in (tmp_path, tmp_path / "file", tmp_path / "none", tmp_path / "file/x", "a\0b", shut / "x.conf", shut / "none")] == \
        ["dir", "file", "", "", "", "?", "?"]
    for p, word in ((shut / "x.conf", "another user"), (tmp_path / "file", "another user"), (tmp_path, "isn't a file"), (tmp_path / "none", "isn't a file")):
        assert word in BM.read_typed_file(str(p))[1]


async def test_no_form_ends_the_app_on_a_closed_folder(bm, monkeypatch, shut, tmp_path):
    def body(w, app):
        app.state.update(backrest_jobs=[], restic_jobs=[], wg_tunnels=[])
        # WireGuard's import, the folder and the file; go() too, when it was closed in between
        monkeypatch.setattr(app, "require_dep_ids", lambda *a, **k: True)      # (WireGuard isn't on every computer these run on)
        app._wg_import()
        form, go = w.cb[-1]
        v = {"file": "", "name": "wg9", "start": False, "boot": False}
        for p in (shut / "x.conf", tmp_path / "file"):
            assert "another user" in form.validate({**v, "file": str(p)})
            go({**v, "file": str(p)})
            assert "Nothing was imported" in str(w.shown[-1]) and not app.state["wg_tunnels"]
        # a new Btrfs snapshot schedule on a subvolume that's closed to you, with and without a folder of its own
        jobs = []
        monkeypatch.setattr(bm, "generate_snapshot_job", lambda j: jobs.append(j) or (False, "no"))
        monkeypatch.setattr(bm, "btrfs_nested_mounts", lambda t: [])
        answer = {"rc": 1}
        bm._run_quiet = lambda argv, **k: (answer["rc"], "")      # (App puts the real one back)
        app._btrfs_snapshot_sources = lambda: [str(shut)]
        app.btrfs_mounts = [str(shut)]
        app._sched_add("btrfs")
        handle = w.cb[-1][1]
        s = {"name": "n", "target": str(shut / "sub"), "sched-custom": "daily", "keep": "3", "dest": ""}
        handle(s)
        answer["rc"] = 0
        handle(s)
        handle({**s, "dest": "/srv/snaps"})
        assert [j["dest_dir"] for j in jobs] == [str(shut / "sub/.backupmanager-snapshots"), str(shut / "sub/.snapshots"), "/srv/snaps"]
    await with_app(bm, monkeypatch, body)


# ── found when this was checked again ───────────────────────────────────────────────────────────────────────────

def test_you_can_still_read_what_is_made_in_roots_log_folder(tmp_path):
    """The syncs' logs are two folders further down: made after a plan had closed the folder, they couldn't be opened by anyone but root."""
    me = os.getuid()
    # (in a container it can hang for good; no pipes: the one that hangs keeps them open)
    if not me or not shutil.which("setfacl") or subprocess.run(["timeout", "-k", "2", "20", "unshare", "--map-auto", "-rm", "setpriv", "--reuid", str(me), "true"],
                                                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
        pytest.skip("needs setfacl and spare user ids")
    (tmp_path / "fn.sh").write_text(BM.root_logs_bash())
    r = subprocess.run(["unshare", "--map-auto", "-rm", "bash", "-c", f"""mount -t tmpfs x /mnt || exit 9; . '{tmp_path}/fn.sh'; umask 022; mkdir /mnt/log
        echo old > /mnt/log/old.log; chmod 755 /mnt /mnt/log; bm_own_logs /mnt/log; umask 027
        mkdir -p /mnt/log/sync/1 /mnt/log/skipped; bm_own_logs /mnt/log/sync/1
        for f in new.log sync/1/a.log skipped/p.txt; do echo x > /mnt/log/$f; done
        for u in {me} {me + 1}; do for f in old.log new.log sync/1/a.log skipped/p.txt; do
            setpriv --reuid $u --regid $u --clear-groups cat /mnt/log/$f >/dev/null 2>&1 && echo $u $f; done; done; true"""],
                       capture_output=True, text=True, timeout=60)
    if r.returncode == 9 or "setfacl" in r.stderr:
        pytest.skip(f"not here: {r.stderr}")
    assert r.stdout.splitlines() == [f"{me} {x}" for x in ("old.log", "new.log", "sync/1/a.log", "skipped/p.txt")], r.stderr


def test_a_failed_step_is_named_by_its_number_in_your_list(tmp_path):
    """Containers are paused last, whatever the list says: the log counted in its own order, so it named another step than the window."""
    steps = [{"type": "quiesce", "containers": ["db"], "mode": "stop"}, {"type": "wake", "host": "nas", "mac": "00:11:22:33:44:55", "wait": 5,
             "sleep_after": "poweroff -p pw"}, {"type": "command", "command": "exit 4"}]
    hook, tools = tmp_path / "p.pre.sh", tmp_path / "bin"
    tools.mkdir()
    for name, text in (("docker", "exit 1"), ("sleep", "exit 0"), ("python3", "exit 0"),
                       # (asleep when it's first looked at, awake after)
                       ("timeout", f"[ -e '{tmp_path}/up' ] && exit 0; touch '{tmp_path}/up'; exit 1")):
        (tools / name).write_text(f"#!/bin/sh\n{text}\n")
        (tools / name).chmod(0o755)
    hook.write_text(BM.pre_hook_script(steps, "docker", True))
    r = subprocess.run(["bash", str(hook)], env={**os.environ, "PATH": f"{tools}:{os.environ['PATH']}"}, capture_output=True, text=True, timeout=60)
    assert "running step 3 of 3" in r.stdout and "FAILED (exit 4)" in r.stdout, r
    after = tmp_path / "p.after"      # (what it runs when the backup is over can hold a password too)
    assert after.read_text() == "poweroff -p pw\n" and not after.stat().st_mode & 0o077


async def test_agreeing_to_a_command_keeps_it_out_of_the_activity_log(bm, monkeypatch):
    def body(w, app):
        said = []
        monkeypatch.setattr(bm, "log_activity", lambda *a, **k: said.append(a))
        app._confirm = lambda *a, **k: a[3]()
        app._root_commands_ask([("backrest", plan_of("docs"), [f"mysqldump -p{SECRET_MARK}"])], lambda: None)
        assert said and "docs" in str(said) and SECRET_MARK not in str(said)
    await with_app(bm, monkeypatch, body)


@needs_restic
def test_links_count_also_where_not_everything_can_be_looked_at(tmp_path, root, monkeypatch):
    """One folder that find couldn't enter, and the links it had found weren't named any more; a link in a folder that's closed to you wasn't seen."""
    repo, data, away = tmp_path / "repo", tmp_path / "data", folder(tmp_path / "away")
    folder(data / "app")
    folder(data / "shut")
    (root["BR_SECRET_DIR"] / "p.pass").write_text("pw\n")
    env = {**os.environ, "RESTIC_REPOSITORY": str(repo), "RESTIC_PASSWORD_FILE": str(root["BR_SECRET_DIR"] / "p.pass"), "RESTIC_CACHE_DIR": str(tmp_path / "c")}
    subprocess.run(["restic", "init"], env=env, check=True, capture_output=True)
    subprocess.run(["restic", "backup", str(data)], env=env, check=True, capture_output=True)
    ctx = ctx_of(plan_of(uri=str(repo), paths=[str(data)]))
    unit = {"src": "latest", "inc": str(data), "to": "/", "cut": [], "look": "", "guard": str(data)}
    shutil.rmtree(data / "app")
    (data / "app").symlink_to(away)
    if os.geteuid():
        (data / "shut").chmod(0)
        try:
            got = BM.restore_links(ctx, "latest", [unit], {str(data): str(data)})
        finally:
            (data / "shut").chmod(0o700)
        assert len(got) == 2 and "completely" in got[0] and f"{data}/app is a link to {away}" in got[1], got
    (data / "app").unlink()
    assert BM.restore_links(ctx, "latest", [unit], {}) == []
    monkeypatch.setattr(BM, "root_realpath", lambda p: "/etc" if p == str(data) else os.path.realpath(p))      # (as only root sees it)
    assert BM.restore_links(ctx, "latest", [unit], {}) == [f"{data} leads to /etc"]


def test_path_1_in_a_folder_closed_to_you(shut):
    """The sync form ended the app. Root's own job may read it; yours can't."""
    assert "another user" in BM.sync_source_problem(str(shut / "x"), "oneway")
    assert BM.sync_source_problem(str(shut / "x"), "oneway", True) is None


async def test_restoring_an_engine_job_into_a_closed_folder(bm, monkeypatch, shut, tmp_path):
    """The folder typed as the target, and the app was gone."""
    script = tmp_path / "list.sh"
    script.write_text("#!/bin/sh\necho t-2026-12-01_10-00-00.tar.zst\n")
    script.chmod(0o755)
    monkeypatch.setattr(bm, "backup_script_path", lambda *a: script)
    (tmp_path / "full").mkdir()
    (tmp_path / "full/f").write_text("x")

    def body(w, app):
        import asyncio
        app.restore_flow_worker("tar", {"name": "t", "engine": "tar", "repo": str(tmp_path / "r"), "sources": [str(tmp_path / "src")]})

        async def wait():
            for _ in range(100):
                await asyncio.sleep(0.05)
                if w.cb:
                    break
            check = lambda p: w.cb[-1][0].validate({"rid": "x", "target": str(p)})  # noqa: E731
            assert "another user" in check(shut / "back") and "is a file" in check(tmp_path / "full/f") and "isn't empty" in check(tmp_path / "full")
            assert check(tmp_path / "new") is None
        return wait()
    await with_app(bm, monkeypatch, body)


def _ssh(a):
    return {"uri": "sftp:h:/x", "repo_flags": [f"-o 'sftp.args={a}'"]}


# (ssh options an old imported plan may need for its login: harmless ones open it, anything that can run a program doesn't)
SSH_FINE = [_ssh(a) for a in ("-i /root/.ssh/key", "-p 2222 -i /etc/bm/key", "-o ServerAliveInterval=30 -o ServerAliveCountMax=6", "-o IdentitiesOnly=yes")]
SSH_BAD = [_ssh(a) for a in ("-o ProxyCommand=/x", "-i /home/alex/.ssh/key", "-i /root/../home/alex/key", "-F /root/x", "-i /root/k -oProxyCommand=x",
                             "-I /root/lib.so", "-p 22;x", "-o LocalCommand=x", "-o Port=22\\nProxyCommand=x", "-i /root/k\n-o ProxyCommand=x")]


def test_harmless_ssh_options_open_an_old_plan():
    for kw in SSH_FINE:
        assert not BM.root_restic_problem(BM.br_split_flags(kw["repo_flags"]), kw["uri"]), kw
        assert BM.br_flags_problem([kw]), kw      # (root's own timed job: as before)
    for kw in SSH_BAD:
        assert BM.root_restic_problem(BM.br_split_flags(kw["repo_flags"]), kw["uri"]), kw


def test_the_restore_script_refuses_what_the_app_refuses(tmp_path):
    """Its own short copy of the gate; and root's old login file doesn't choose rclone's settings there either."""
    import re
    import shlex
    kit = BM.RESTORE_KIT_SH
    part = kit[kit.index("class Restic"):kit.index("class Borg")]

    class No(Exception):
        pass
    ns = {"re": re, "shlex": shlex, "os": os, "json": json, "No": No, "call": lambda *a, **k: b"", "uri_file": lambda u, n: str(tmp_path / n),
          "slugged": lambda x: x}
    exec(part, ns)

    def opens(**kw) -> bool:
        try:
            ns["kit"] = ns["Backrest"](plan_of(**kw), 1)
            return True
        except No:
            return False
    for kw in ({"uri": "sftp:h:/x", "repo_flags": ["-o sftp.command=/x"]}, {"uri": "sftp:h:/x", "repo_flags": ["-o", "rclone.program=/x"]},
               {"repo_flags": ["--password-command=/x"]}, {"uri": "rclone::sftp,ssh=/x:y"}, {"uri": "rclone:nas,ssh=/x:y"}, {"uri": "sftp:-oProxyCommand=x:/y"},
               {"uri": "/srv/a,b"}, {"uri": "rclone:nas:a,b/c:d"}, {"uri": "sftp:me@h:/x-y"}, {"uri": "rest:https://u:p@h:8000/a,b"}, {"uri": "s3:s3.example.com/b"},
               {"repo_flags": ["--compression max", "--limit-upload=5"]}, *SSH_FINE, *SSH_BAD):
        p = plan_of(**kw)
        assert opens(**kw) == (not BM.root_restic_problem(BM.br_split_flags(p["repo_flags"]), p["uri"])), kw
    assert opens()
    (tmp_path / "p.env").write_text("RCLONE_CONFIG=/home/alex/rclone.conf\nB2_ACCOUNT_ID=me\n")
    pre = ns["kit"].pre.replace("/etc/backupmanager/backrest", str(tmp_path))
    r = subprocess.run(["bash", "-c", pre + 'echo "${RCLONE_CONFIG:-none} $B2_ACCOUNT_ID"'], capture_output=True, text=True)
    assert r.stdout == "none me\n", r


assert OPTS and App
