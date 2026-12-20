"""The walk, part 1 (2026-12-20): a computer with every kind of job, all healthy. The Doctor says nothing red about it: not when the jobs were just
saved, and not after "Rewrite Them Now" of an update. (The owner's server got two red rows for every healthy sync after updating.)"""
import itertools
from pathlib import Path

import pytest
from conftest import load_bm
from test_round9_power_install import world  # noqa: F401 — a home, units and root folders of its own

BM = load_bm()


def _quiet(cmd, **_k):
    """systemctl on a computer where everything is switched on; nothing else answers."""
    words = [str(c) for c in cmd]
    if words[0] == "bash" and words[-1] == "--check":      # (the script itself: tests/test_check_mode.py; which programs are here isn't this test's)
        return 0, ""
    if "is-enabled" in words:
        return 0, "enabled"
    if "is-active" in words:
        return 0, "active"
    return (0, "") if "systemctl" in words else (1, "")


@pytest.fixture(autouse=True)
def _systemd(monkeypatch):
    """The made-up computer runs systemd, whatever this one does (a container has none, and the Doctor says so in red)."""
    monkeypatch.setattr(BM, "platform_issue", lambda: None)


def _jobs(w) -> dict:
    """Every engine with and without a list of what to leave out; every sync by mode, start and tool, with and without "Skip these"."""
    src, dst = w.top / "data", w.top / "copy"
    for d in (src, dst):
        d.mkdir()
        (d / "file.txt").write_text("x\n")
    st = {"restic_jobs": [], "backup_jobs": [], "backrest_jobs": [], "syncs": [], "mounts": [], "settings_format": BM.SETTINGS_FORMAT,
          "scripts_dir": str(w.scripts)}
    for e, excl in itertools.product(("restic", "borg", "kopia", "tar"), ("", "*.tmp\ncache")):
        name = f"{e}-{'excl' if excl else 'plain'}"
        repo = w.top / "repos" / name
        repo.mkdir(parents=True)
        pw = w.sec / f"{name}.pass"
        pw.write_text("a password\n")
        pw.chmod(0o600)
        job = w.job(name, source=str(src), sources=[str(src)], repo=str(repo), excludes=excl, password_file=str(pw), keep_daily=7)
        if e != "restic":
            job["engine"] = e
        st["restic_jobs" if e == "restic" else "backup_jobs"].append(job)
    for mode, trig, tool, skip in itertools.product(("oneway", "copy", "bisync"), ("manual", "cron-user", "realtime"), ("rclone", "rsync"), ([], ["*.tmp"])):
        if tool == "rsync" and mode == "bisync":
            continue
        i = f"{mode}-{trig}-{tool}-{'skip' if skip else 'all'}"
        st["syncs"].append({"id": i, "label": i, "source": str(src), "dest": str(dst / i), "mode": mode, "tool": tool, "trigger": trig,
                            "schedule": "0 3 * * *", "scheduler": "timer", "skip": skip})
        (dst / i).mkdir()
    return st


def _save(st) -> None:
    for j in st["restic_jobs"]:
        ok, why = BM.generate_restic_backup_files(j, st)
        assert ok, why
    for j in st["backup_jobs"]:
        ok, why = BM.generate_engine_backup_files(j, st)
        assert ok, why
    for j in st["syncs"]:
        for side in (j["source"], j["dest"]):
            BM.ensure_sync_marker(side)
        ok, why = BM.apply_sync_job(st, j)
        assert ok, (j["id"], why)


def _red(st) -> list[str]:
    return [f"{r['job']}: {r['problem']}" for r in BM.doctor_checks(st) if r["sev"] == "❌"]


def test_the_doctor_has_nothing_red_on_a_healthy_computer(world, monkeypatch):      # noqa: F811
    monkeypatch.setattr(BM, "_run_quiet", _quiet)
    st = _jobs(world)
    _save(st)
    assert _red(st) == []
    notes = BM.rewrite_all_job_files(st, False)
    assert not [n for n in notes if n.startswith(("❌", "⚠️"))], notes
    assert _red(st) == []


@pytest.mark.parametrize("gone", ["empty", "missing"])
def test_the_doctor_sees_each_file_a_job_cant_do_without(world, monkeypatch, gone):      # noqa: F811
    """The other way round: take any one file of those jobs away, or empty it when it ought to hold something, and it's said."""
    monkeypatch.setattr(BM, "_run_quiet", _quiet)
    st = _jobs(world)
    st["syncs"] = [j for j in st["syncs"] if j["id"] in ("oneway-cron-user-rclone-skip", "bisync-realtime-rclone-all")]
    _save(st)
    unseen = []
    for f in sorted(p for d in (world.scripts, world.user) for p in d.rglob("*") if p.is_file() and not p.is_symlink()):
        data = f.read_bytes()
        if f.suffix in (".log",) or f.parent.name.endswith(".wants") or gone == "empty" and not data:
            continue
        f.unlink() if gone == "missing" else f.write_bytes(b"")
        if not any(f.name in r for r in _red(st)):
            unseen.append(f.name)
        f.write_bytes(data)
    assert unseen == []


def _says(st, kind, job) -> set[str]:
    """A job's own pieces in short: "file name · whose · unit", and what to type and where to look."""
    a = BM.job_artifacts(st, kind, job)
    out = {f"{Path(f['path']).name} · {'root' if f['root'] else 'you'} · {f['scope'] or '-'}:{f['unit'] or '-'}{' · password' if f['secret'] else ''}"
           for f in a["files"] if f["main"] or f["secret"]}
    return out | {"cron " + c for c in a["cron"]} | {"run " + r.split("  ")[0] for r in a["run"]} | {"logs " + a["logs"].split("   ·   ")[-1]}


def test_what_a_job_is_made_of_is_said_right(world, monkeypatch):      # noqa: F811
    """The list behind the Doctor, "what is this job made of" and uninstalling: which files, whose they are, the unit, the cron line, what to
    type. (Breaking those lines on purpose went unnoticed, 2026-12-20.)"""
    st = {"restic_jobs": [], "backup_jobs": [], "backrest_jobs": [], "syncs": [], "mounts": [], "scripts_dir": str(world.scripts)}
    monkeypatch.setattr(BM, "crontab_read", lambda root: (True, f"0 1 * * * {'root' if root else 'mine'} {BM.CRON_MARK}s\n5 5 * * * other\n"))
    monkeypatch.setattr(BM, "system_mount_unit", lambda m: "")
    snap = {"name": "hourly", "unit_base": "backupmanager-snap-hourly"}
    assert _says(st, "snapshot", snap) == {
        "backupmanager-snap-hourly.sh · root · -:-", "backupmanager-snap-hourly.service · root · system:backupmanager-snap-hourly.service",
        "backupmanager-snap-hourly.timer · root · system:backupmanager-snap-hourly.timer",
        "run sudo systemctl start backupmanager-snap-hourly.service", "logs sudo journalctl -u backupmanager-snap-hourly.service"}
    assert _says(st, "mount", {"name": "m"}) == {"rclone-mount-m.service · you · user:rclone-mount-m.service",
                                                 "run systemctl --user start rclone-mount-m.service", "run systemctl --user status rclone-mount-m.service",
                                                 "logs journalctl --user -u rclone-mount-m.service"}
    assert _says(st, "mount", {"name": "m", "scope": "system"}) == {
        "rclone-mount-m.service · root · system:rclone-mount-m.service", "run sudo systemctl start rclone-mount-m.service",
        "run sudo systemctl status rclone-mount-m.service", "logs sudo journalctl -u rclone-mount-m.service"}
    sync = {"id": "s", "source": "/a", "dest": "/b", "mode": "oneway", "schedule": "0 1 * * *"}

    def of_sync(**kw):
        said = _says(st, "sync", {**sync, **kw})
        own = {Path(p).name for p in map(str, [BM.sync_script_path(st, {**sync, **kw})])}
        assert all((" · root · " in s) == kw["trigger"].endswith("root") for s in said if " · " in s), said
        assert any(s.split(" · ")[0] in own for s in said)
        return {s for s in said if s.startswith(("cron", "run", "logs")) or ".service" in s or ".timer" in s}
    script = BM.sync_script_path(st, {**sync, "trigger": "cron-user"})
    root_script = BM.sync_script_path(st, {**sync, "trigger": "cron-root"})
    log = f"logs {BM.sync_run_dirs({**sync, 'trigger': 'cron-user'})['log']}"
    rlog = f"logs {BM.sync_run_dirs({**sync, 'trigger': 'cron-root'})['log']}"
    assert of_sync(trigger="cron-user", scheduler="cron") == {f"cron 0 1 * * * mine {BM.CRON_MARK}s", f"run bash {script}", log}
    assert of_sync(trigger="cron-root", scheduler="cron") == {f"cron root: 0 1 * * * root {BM.CRON_MARK}s", f"run sudo bash {root_script}", rlog}
    t = "backupmanager-sync-s"
    assert of_sync(trigger="cron-user", scheduler="timer") == {
        f"{t}.service · you · user:{t}.service", f"{t}.timer · you · user:{t}.timer", f"run bash {script}", log,
        f"run systemctl --user start {t}.service", f"run systemctl --user list-timers {t}.timer"}
    assert of_sync(trigger="cron-root", scheduler="timer") == {
        f"{t}.service · root · system:{t}.service", f"{t}.timer · root · system:{t}.timer", f"run sudo bash {root_script}", rlog,
        f"run sudo systemctl start {t}.service", f"run sudo systemctl list-timers {t}.timer"}
    unit = BM.sync_unit_name({**sync, "trigger": "realtime"})
    rt = of_sync(trigger="realtime")
    assert f"{unit} · you · user:{unit}" in rt and f"logs journalctl --user -u {unit}" in rt and not any(s.startswith("cron") for s in rt)
    paused = of_sync(trigger="cron-user", scheduler="timer", paused=True)
    assert not any(s.startswith(f"{t}.") for s in paused), "a paused sync isn't missing its timer"
    br = _says(st, "backrest", {"name": "p", "plan_id": "p", "uri": "/r"})
    base = BM.br_unit_base({"name": "p", "plan_id": "p", "uri": "/r"})
    assert br == {f"{base}.sh · root · -:-", f"{base}.service · root · system:{base}.service", f"{base}.timer · root · system:{base}.timer",
                  "p.pass · root · -:- · password", f"run sudo systemctl start {base}.service", f"run sudo bash {BM.ROOT_LIB_DIR / (base + '.sh')}",
                  f"logs sudo journalctl -u {base}.service"}
    tar = {"name": "a", "repo": "/r", "source": "/x", "engine": "tar"}
    assert "a.pass · you · -:- · password" in _says(st, "tar", {**tar, "encrypt": True})
    assert not any(s.startswith("a.pass") for s in _says(st, "tar", tar)), "not encrypted: no password to miss"
    for e, logs in (("restic", BM.RESTIC_LOGS_DIR), ("borg", BM.SCRIPTS_DIR / "logs"), ("kopia", BM.SCRIPTS_DIR / "logs")):
        said, script = _says(st, e, {**tar, "engine": e}), BM.backup_script_path(e, "a")
        base = "restic-backup-a" if e == "restic" else BM.backup_unit_base(e, "a")
        assert {"a.pass · you · -:- · password", f"{script.name} · you · -:-", f"{base}.service · you · user:{base}.service",
                f"{base}.timer · you · user:{base}.timer", f"run bash {script}", f"run systemctl --user start {base}.service", f"logs {logs}"} <= said
        helpers = [p.name for p in BM.restic_helper_paths("a")] if e == "restic" else [BM.helper_path(script, k).name for k in BM.ENGINE_HELPERS[e]]
        assert {f"{h} · you · -:-" for h in helpers} <= said
    cfg = {"name": "c", "id": "c"}
    base = BM.cfgbak_unit_base(cfg)
    assert {f"{base}.service · you · user:{base}.service", f"{base}.timer · you · user:{base}.timer"} < _says(st, "cfgbak", cfg)
    # what comes beside a job's own pieces (its check and drill, the copy of the program) is listed, not counted as one of them
    assert not any(f["main"] for f in BM.job_artifacts(st, "cfgbak", cfg)["files"] if "systemd" not in f["what"])
    chk, job = BM.check_unit_base("restic", {"name": "a"}), {**tar, "engine": "restic"}
    (world.user / f"{chk}.timer").write_text("x")
    extra = [f for f in BM.job_artifacts(st, "restic", job)["files"] if f["path"].endswith(f"{chk}.timer")]
    assert [(f["root"], f["scope"], f["main"]) for f in extra] == [(False, "user", False)]
    assert BM.job_artifacts(st, "restic", job)["cron_unread"] is False
