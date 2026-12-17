"""Round 9: a sync goes back to how it was (undo, a merge that failed, a restored config) and ▶ / ⏹ of a sync root runs.
Each test runs the thing itself; root, systemd and cron are stand-ins that remember what would be running."""
import json
import os
import pty
import shutil
import subprocess
import sys
import textwrap
import time
import types
from pathlib import Path

import pytest
from conftest import load_bm

BM = load_bm()
TESTS = Path(__file__).resolve().parent

KINDS = {"manual": {"trigger": "manual"}, "realtime": {"trigger": "realtime"},
         "your cron": {"trigger": "cron-user", "schedule": "5 2 * * *"},
         "your timer": {"trigger": "cron-user", "schedule": "5 2 * * *", "scheduler": "timer"},
         "root cron": {"trigger": "cron-root", "schedule": "5 2 * * *"},
         "root timer": {"trigger": "cron-root", "schedule": "5 2 * * *", "scheduler": "timer"}}


@pytest.fixture()
def world(monkeypatch, tmp_path):
    """What would run a sync: units switched on (yours and root's) and cron lines. w.sudo = False: root says no."""
    w = types.SimpleNamespace(on=set(), cron=set(), sudo=True, tmp=tmp_path)
    for name in ("SYSTEMD_USER_DIR", "SYSTEM_UNIT_DIR", "ROOT_LIB_DIR", "HOOKS_DIR"):
        (tmp_path / name).mkdir()
        monkeypatch.setattr(BM, name, tmp_path / name)
    monkeypatch.setattr(BM, "sync_scripts_dir", lambda st: tmp_path / "scripts")
    (tmp_path / "scripts").mkdir()

    def switch(who, args):
        for u in [a for a in args[1:] if not a.startswith("-")]:
            if args[0] in ("enable", "restart"):
                w.on.add((who, u))
            elif args[0] == "disable":
                w.on.discard((who, u))
    real = subprocess.run

    def run(cmd, *a, **k):
        if isinstance(cmd, (list, tuple)) and cmd and cmd[0] == "sudo":
            c = [x for x in cmd[1:] if x != "-n"]
            if w.sudo and c[0] == "systemctl":
                switch("root", c[1:])
            elif w.sudo and c[0] == "rm":
                for f in c[1:]:
                    if f.startswith(str(tmp_path)):
                        Path(f).unlink(missing_ok=True)
            out = "" if k.get("text") else b""
            return subprocess.CompletedProcess(cmd, 0 if w.sudo else 1, out, out)
        return real(cmd, *a, **k)
    monkeypatch.setattr(BM.subprocess, "run", run)
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a: (switch("you", a), (True, ""))[1])

    def install(data, dest, mode, *a):
        if not w.sudo:
            return False, "sudo: a password is required"
        Path(dest).write_bytes(data if isinstance(data, bytes) else data.encode())
        return True, ""
    monkeypatch.setattr(BM, "_sudo_install_file", install)
    monkeypatch.setattr(BM, "_sudo_install_bytes", install)
    monkeypatch.setattr(BM, "install_outbox", lambda *a, **k: (True, ""))
    monkeypatch.setattr(BM, "install_alert_helper", lambda *a, **k: None)
    monkeypatch.setattr(BM, "install_job_script_copy", lambda *a, **k: None)
    monkeypatch.setattr(BM, "trash_save", lambda *a, **k: None)
    monkeypatch.setattr(BM, "save_state", lambda st: None)

    def crontab(jid, line, root=False):
        if root and not w.sudo:
            return False, "sudo: a password is required"
        (w.cron.add if line else w.cron.discard)(("root" if root else "you", jid))
        return True, ""
    monkeypatch.setattr(BM, "crontab_set_entry", crontab)
    monkeypatch.setattr(BM, "cron_entry_present", lambda jid, root=False: ("root" if root else "you", jid) in w.cron)
    return w


def job_of(w, kind, jid="s1", dest="b", **extra):
    for d in ("a", dest):
        (w.tmp / d).mkdir(exist_ok=True)
    return {"id": jid, "label": jid, "source": str(w.tmp / "a"), "dest": str(w.tmp / dest), "mode": "oneway", "tool": "rsync",
            **KINDS[kind], **extra}


def running(w, jid="s1") -> set:
    """Everything that starts this sync by itself now."""
    return {(who, "cron") for who, j in w.cron if j == jid} | {
        (who, "timer" if u.endswith(".timer") else "service") for who, u in w.on if u.rsplit(".", 1)[0].endswith(f"sync-{jid}")}


def should_run(kind) -> set:
    return {"manual": set(), "realtime": {("you", "service")}, "your cron": {("you", "cron")}, "your timer": {("you", "timer")},
            "root cron": {("root", "cron")}, "root timer": {("root", "timer")}}[kind]


def app_like(w, *jobs):
    """The app's own methods without a screen: windows are answered with yes, what was said is kept."""
    a = types.SimpleNamespace(state={**json.loads(json.dumps(BM.DEFAULT_STATE)), "syncs": list(jobs)}, said=[], primed=0, answer={})
    a._result = lambda title, ok, text: a.said.append((ok, text))
    a._show_text = lambda title, text, *x, **k: a.said.append((True, text))
    a.set_status = lambda text: None
    a.refresh_all = a._act_refresh = a.refresh_cfgbak_page = a._settings_format_check = lambda *x, **k: None
    a.set_timer = lambda *x, **k: None
    a._deps_missing_for_state = lambda: []

    def prime():
        a.primed += 1
        return w.sudo
    a._prime_sudo = prime
    a._confirm = lambda title, body, label, yes, *x, **k: yes()
    a.push_screen = lambda modal, then=None: then(a.answer) if then and isinstance(modal, BM.FormModal) else a.said.append((True, str(vars(modal))))
    for n in ("_act_undo", "_undo_sync_change", "_merge_sync_dialog", "_merge_all", "_merge_root_commands", "_cfgbak_restored", "_sync_pause_toggle"):
        if hasattr(BM.BackupManagerApp, n):
            setattr(a, n, types.MethodType(getattr(BM.BackupManagerApp, n), a))
    return a


def undo(a, w, before, change="changed", jid="s1"):
    old = w.tmp / "before.json"
    old.write_text(json.dumps({"syncs": before}))
    a._act_undo({"what": "x", "t": time.time()}, {"key": "syncs", "id": jid, "change": change, "path": str(old)})


# ---------- undo ----------
@pytest.mark.parametrize("now", list(KINDS))
def test_undo_leaves_only_what_the_old_settings_run(world, now):
    """Every way a sync can be started, undone to every other: root's timer (or yours) went on running next to the other."""
    for then in KINDS:
        jid = f"s-{list(KINDS).index(then)}"
        job, st = job_of(world, then, jid), {"syncs": []}
        st["syncs"].append(job)
        assert BM.apply_sync_job(st, job)[0]
        before = json.loads(json.dumps(job))
        job.update(KINDS[now])
        for k in set(before) - {"script_path"}:
            if k in ("schedule", "scheduler") and k not in KINDS[now]:
                job.pop(k)
        assert BM.apply_sync_job(st, job, before)[0] and running(world, jid) == should_run(now)
        a = app_like(world, job)
        undo(a, world, [before], jid=jid)
        assert a.said[-1][0], a.said
        assert running(world, jid) == should_run(then), f"{now} undone to {then}"
        assert a.state["syncs"][0]["trigger"] == KINDS[then]["trigger"] and Path(a.state["syncs"][0]["script_path"]).exists()
        assert a.primed == (1 if "cron-root" in (KINDS[now]["trigger"], KINDS[then]["trigger"]) else 0)


@pytest.mark.parametrize("now,then", [("your timer", "root timer"), ("root timer", "your timer"), ("root cron", "realtime")])
def test_undo_without_sudo_changes_nothing(world, now, then):
    job = job_of(world, now)
    assert BM.apply_sync_job({"syncs": [job]}, job)[0]
    old, was, a = job_of(world, then), json.loads(json.dumps(job)), app_like(world, job)
    world.sudo = False
    undo(a, world, [old])
    assert a.state["syncs"] == [was] and running(world) == should_run(now)
    assert not a.said[-1][0] and "Nothing was changed" in a.said[-1][1]


def test_undo_that_is_refused_puts_the_settings_back(world):
    """The page said "every night" for a sync whose old settings couldn't be installed, while the other one still ran."""
    job = job_of(world, "your timer")
    assert BM.apply_sync_job({"syncs": [job]}, job)[0]
    was, a = json.loads(json.dumps(job)), app_like(world, job)
    undo(a, world, [job_of(world, "root cron", schedule="not a schedule")])
    assert a.state["syncs"] == [was] and running(world) == {("you", "timer")} and not a.said[-1][0]


def test_undo_of_a_removed_root_sync_asks_for_sudo_and_brings_its_steps_back(world):
    steps = [{"type": "command", "command": "true", "label": "x"}]
    a = app_like(world)
    undo(a, world, [job_of(world, "root timer")], "removed")
    assert a.primed == 1 and running(world) == {("root", "timer")}
    a = app_like(world)
    undo(a, world, [job_of(world, "your timer", "s2", pre_steps=steps)], "removed", "s2")
    assert a.primed == 0 and running(world, "s2") == {("you", "timer")} and BM.pre_hook_path("sync", a.state["syncs"][0]).exists()


# ---------- a merge, a pause, a restore ----------
@pytest.mark.parametrize("all_at_once", [False, True])
@pytest.mark.parametrize("why", ["taking the other down fails", "writing it fails half-way"])
@pytest.mark.parametrize("keep,other", [("your timer", "realtime"), ("realtime", "your cron"), ("manual", "your timer"),
                                        ("root cron", "root timer"), ("root timer", "root cron")])
def test_a_merge_that_fails_leaves_both_as_they_were(world, monkeypatch, keep, other, why, all_at_once):
    a, b = job_of(world, keep, "m1", "b"), job_of(world, other, "m2", "c", schedule="*/10 * * * *")
    st = {"syncs": [a, b]}
    assert BM.apply_sync_job(st, a)[0] and BM.apply_sync_job(st, b)[0]
    was, app = json.loads(json.dumps(a)), app_like(world, a, b)
    if why.startswith("taking"):
        monkeypatch.setattr(BM, "take_down_sync_job", lambda st, j: (False, ["❌ couldn't edit root's crontab"]))
    else:
        real, calls = BM.apply_sync_job, []

        def half(state, job, old=None):
            calls.append(1)
            ok, msg = real(state, job, old)
            return (ok, msg) if len(calls) > 1 else (False, "Saved, but its schedule couldn't be set up")
        monkeypatch.setattr(BM, "apply_sync_job", half)
    monkeypatch.setattr(BM, "sync_most_often", lambda js: b)
    if all_at_once:
        monkeypatch.setattr(BM, "merge_groups", lambda st: [{"kind": "sync", "jobs": [a, b]}])
        monkeypatch.setattr(BM, "merge_group_plan", lambda g, s, e: (a, [b], "", []))
        app._merge_all()
    else:
        app.answer = {"keep": "m1", "when": "m2"}
        app._merge_sync_dialog(a, b)
    assert a == was and running(world, "m1") == should_run(keep) and running(world, "m2") == should_run(other)
    assert not app.said[-1][0]


def test_a_restored_config_takes_roots_schedule_away_or_says_it_stays(world):
    """Root runs it here, you did in the backup: root's timer stayed next to yours, on no page."""
    for sudo in (True, False):
        world.sudo = True
        job = job_of(world, "root timer")
        assert BM.apply_sync_job({"syncs": [job]}, job)[0]
        before, a = {"syncs": [json.loads(json.dumps(job))]}, app_like(world)
        world.sudo = sudo
        load, BM.load_state = BM.load_state, lambda: {**json.loads(json.dumps(BM.DEFAULT_STATE)), "syncs": [job_of(world, "your timer")]}
        try:
            a._cfgbak_restored({"written": [BM._portable_path(BM.STATE_FILE)], "same": 0, "baks": 0, "failed": [], "refused": [], "reference": [],
                                "enabled": [], "skipped_enable": [], "enable_failed": []}, {"app"}, "", before)
        finally:
            BM.load_state = load
        kind = "your timer" if sudo else "root timer"
        assert running(world) == should_run(kind) and a.state["syncs"][0]["trigger"] == KINDS[kind]["trigger"]
        assert sudo or any("stays as it was here" in t for _ok, t in a.said)


def test_a_timer_left_by_an_earlier_undo_is_taken_away_or_said(world):
    """What older versions left behind: yours goes with the next save of a root sync; root's is named, with how to remove it."""
    job = job_of(world, "your timer")
    assert BM.apply_sync_job({"syncs": [job]}, job)[0]
    mine = job_of(world, "root timer")
    assert BM.apply_sync_job({"syncs": [mine]}, mine, dict(mine))[0] and running(world) == {("root", "timer")}
    yours = job_of(world, "your cron")
    ok, msg = BM.apply_sync_job({"syncs": [yours]}, yours, dict(yours))
    assert ok and "sudo systemctl disable --now backupmanager-sync-s1.timer" in msg


# ---------- ▶ and ⏹ of a root sync ----------
SUDO = """#!/usr/bin/env bash
# as sudo does by default: the password is remembered per terminal and session, and without a terminal there is none
read -r _ _ _ _ _ sid tty _ < /proc/$$/stat
echo "$tty $*" >> "$SI/log"
[[ "$1" == -v && $tty != 0 ]] && { touch "$SI/ticket-$tty-$sid"; exit 0; }
[[ "$1" == -n ]] || exit 9
[[ $tty != 0 && -e "$SI/ticket-$tty-$sid" ]] || { echo "sudo: a password is required" >&2; exit 1; }
shift; exec "$@"
"""
SYSTEMD_RUN = """#!%s
import os, signal, subprocess, sys
a, unit = sys.argv[1:], ""
while a[0].startswith("-"):
    o = a.pop(0)
    unit = o[7:] if o.startswith("--unit=") else unit
    if o == "-p":
        k, v = a.pop(0).split("=", 1)
        if k == "Environment":
            os.environ.update([v.split("=", 1)])
p = subprocess.Popen([x.replace("$$", "\\0").replace("$HOME", "EXPANDED").replace("\\0", "$") for x in a], start_new_session=True)
open(os.environ["SI"] + "/" + unit, "w").write(str(p.pid))
rc = p.wait()
try:      # (its main process ended: systemd ends the rest of the unit)
    os.killpg(p.pid, signal.SIGTERM)
except ProcessLookupError:
    pass
os.unlink(os.environ["SI"] + "/" + unit)
sys.exit(rc)
""" % sys.executable
SYSTEMCTL = """#!/usr/bin/env bash
[[ "$1" == kill && "$2" == --signal=SIG* && -s "$SI/$3" ]] || exit 1
kill -"${2#--signal=SIG}" -- -"$(cat "$SI/$3")"
"""
SCRIPT = """#!/usr/bin/env bash
trap 'echo stopped > "$SI/stopped"; exit 130' INT TERM
printf '%s\\n' "$HOME" "$@" > "$SI/args"
[[ "$(cat "$SI/code")" == 203 ]] || echo "why it ended" >&2
[[ -s "$SI/code" ]] && exit "$(cat "$SI/code")"
sleep 60 &
echo $! > "$SI/child"
wait
"""
DRIVER = """
import asyncio, contextlib, json, os, shutil, subprocess, sys
sys.path.insert(0, sys.argv[1])
from conftest import load_bm, write_state
from pathlib import Path
BM = load_bm()
SI = Path(os.environ["SI"])
os.environ["PATH"] = f"{SI}:{os.environ['PATH']}"
assert all(shutil.which(x) == str(SI / x) for x in ("sudo", "systemd-run", "systemctl"))
write_state(BM)
BM.ROOT_LIB_DIR = SI
out = {"codes": {}}
job = {"id": "r1", "label": "r1", "source": "/srv/a", "dest": "/srv/b", "mode": "oneway", "tool": "rsync", "trigger": "cron-root",
       "schedule": "5 2 * * *", "scheduler": "timer"}

async def until(what, secs=40):
    for _ in range(secs * 10):
        if what():
            return True
        await asyncio.sleep(0.1)
    return False

async def main():
    app = BM.BackupManagerApp()
    app.suspend = contextlib.nullcontext
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause(0.3)
        assert app._prime_sudo()
        for code in (0, 1, 3, 4, 7, 12):
            (SI / "code").write_text(str(code))
            got = []
            app.trigger_manual_sync(job, allow_deletes=5, allow_dest="gd:a $HOME b", after=got.append)
            await until(lambda: got)
            out["codes"][code] = got
        (SI / "code").write_text("203")
        told, app.set_status = [], lambda text: told.append(text)
        app.trigger_manual_sync(job)
        await until(lambda: any("203" in t for t in told))
        out["no script"], app.set_status = told, type(app).set_status.__get__(app)
        (SI / "code").write_text("3")
        app.trigger_manual_sync(job, allow_deletes=5, allow_dest="gd:a $HOME b", after=told.append)
        await until(lambda: told[-1] == 3)
        out["args"] = (SI / "args").read_text().splitlines() if (SI / "args").exists() else []
        (SI / "code").write_text("")
        got = []
        app.trigger_manual_sync(job, after=got.append)
        out["started"] = await until(lambda: (SI / "child").exists() or got) and not got
        out["ended"] = []
        if out["started"]:
            for t in SI.glob("ticket-*"):      # (a long run: sudo has forgotten the password, so Stop asks again)
                t.unlink()
            app._stop_unit(app._manual_sync_units()[0])
            await until(lambda: got)
            child = int((SI / "child").read_text())
            out["child gone"] = await until(lambda: not Path(f"/proc/{child}").exists(), 10)
            out["ended"], out["listed"] = got, app._manual_sync_units()
asyncio.run(main())
(SI / "out.json").write_text(json.dumps(out))
"""


def test_sync_now_and_stop_of_a_root_sync_where_sudo_asks_for_a_password(tmp_path):
    """sudo was started in a session of its own, where it doesn't find the password you just typed: no root sync could be
    started by hand, and one held for your approval stayed held. In a real (pseudo) terminal, with a sudo that does the same."""
    if not shutil.which("setsid"):
        pytest.skip("needs setsid")
    si = tmp_path / "si"
    si.mkdir()
    for name, text in {"sudo": SUDO, "systemd-run": SYSTEMD_RUN, "systemctl": SYSTEMCTL, "rclone-sync-r1.sh": SCRIPT}.items():
        (si / name).write_text(text)
        (si / name).chmod(0o755)
    (tmp_path / "driver.py").write_text(textwrap.dedent(DRIVER))
    master, slave = pty.openpty()
    try:
        with open(tmp_path / "said", "w+") as said:
            p = subprocess.Popen(["setsid", "--ctty", "--wait", sys.executable, str(tmp_path / "driver.py"), str(TESTS)], stdin=slave, stdout=said,
                                 stderr=said, env={**os.environ, "SI": str(si), "PYTHONDONTWRITEBYTECODE": "1"})
            p.wait(timeout=240)
            said.seek(0)
            assert p.returncode == 0, said.read()[-3000:]
    finally:
        os.close(master)
        os.close(slave)
    out = json.loads((si / "out.json").read_text())
    assert out["codes"] == {str(c): [c] for c in (0, 1, 3, 4, 7, 12)}, "the script's own exit codes"
    assert out["args"][1:] == ["--allow-deletes", "5", "gd:a $HOME b", "0"]
    assert out["args"][0] == str(BM.ROOT_SYNC_STATE_DIR), "the same HOME as its timer's run"
    assert any("press Save" in t for t in out["no script"])
    assert out["started"] and out["ended"] == [130] and out["child gone"] and out["listed"] == []
    assert (si / "stopped").exists()
    assert not [ln for ln in (si / "log").read_text().splitlines() if ln.startswith("0 ")], "sudo without a terminal"


def test_manual_run_gets_what_the_timers_service_gives(world):
    """One source for root's HOME and the wall before the home folders; a job on cron has no wall."""
    for job in (job_of(world, "root timer"), {**job_of(world, "root timer"), "source": "/srv/x", "dest": "/mnt/y"},
                {**job_of(world, "root timer"), "source": "/home/alex/x", "dest": "/mnt/y"},
                {**job_of(world, "root timer"), "mode": "bisync", "tool": "rclone"}):
        unit, cmd = BM.root_sync_now_cmd(job, ["/x/y.sh"])
        props = [cmd[i + 1] for i, x in enumerate(cmd) if x == "-p"]
        service = BM.sync_timer_units(job, "/x/y.sh", "daily")[0].splitlines()
        assert props == [ln for ln in service if ln.startswith(("Environment=", "ProtectHome="))] and props
        assert unit.endswith(".service") and f"--unit={unit}" in cmd
    assert "-p" in cmd and not any("ProtectHome" in x for x in BM.root_sync_now_cmd({**job_of(world, "root cron"), "dest": "/mnt/y"}, ["/x"])[1])
