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
