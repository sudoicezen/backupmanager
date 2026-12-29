"""`script --check` of the backup jobs: says whether it can run, and only looks. The Doctor asks the script itself that way."""
import subprocess
from pathlib import Path

import pytest
from conftest import load_bm
from test_round9_power_install import world  # noqa: F401 — a home, units and root folders of its own

BM = load_bm()
ENGINES = ["restic", "borg", "kopia", "tar"]


def _job(w, e, **kw):
    src, repo, pw = w.top / "my data", w.top / "repo", w.sec / "j.pass"
    src.mkdir(exist_ok=True)
    repo.mkdir(exist_ok=True)
    BM.ensure_sync_marker(str(src))
    pw.write_text("a password\n")
    pw.chmod(0o600)
    job = w.job("j", source=str(src), sources=[str(src)], repo=str(repo), password_file=str(pw), excludes="*.tmp", engine=e,
                **({"encrypt": True, "compression": "gzip"} if e == "tar" else {}), **kw)
    st = {"restic_jobs": [job] if e == "restic" else [], "backup_jobs": [] if e == "restic" else [job], "backrest_jobs": [], "syncs": [], "mounts": [],
          "settings_format": BM.SETTINGS_FORMAT}
    ok, why = (BM.generate_restic_backup_files if e == "restic" else BM.generate_engine_backup_files)(job, st)
    assert ok, why
    return job, st, BM.backup_script_path(e, "j"), src, repo, pw


def _bin(w, *names) -> str:
    """Only what a script needs anyway, and these programs (each writes down that it was started)."""
    d = w.top / "bin"
    d.mkdir(exist_ok=True)
    for n in ("bash", "sed", "id", "cat", "env", "dirname"):
        if not (d / n).exists():
            (d / n).symlink_to(BM.shutil.which(n))
    for n in names:
        (d / n).write_text(f"#!/bin/sh\necho started >> {w.top}/started\n")
        (d / n).chmod(0o755)
    return str(d)


def _check(w, script, path, **env):
    r = subprocess.run([f"{path}/bash", str(script), "--check"], capture_output=True, text=True, timeout=30, env={"PATH": path, "HOME": str(w.top), **env})
    return r.returncode, r.stdout, r.stderr


def _tree(top) -> dict:
    return {str(p): p.stat().st_mtime_ns for p in sorted(top.rglob("*"))}


@pytest.mark.parametrize("e", ENGINES)
def test_it_says_yes_or_what_is_missing_and_only_looks(world, e):      # noqa: F811
    job, _st, script, src, repo, pw = _job(world, e)
    path = _bin(world, *(["gzip", "gpg", "tar"] if e == "tar" else [e]))
    for d in (BM.RESTIC_LOGS_DIR, BM.backup_logs_dir(e)):
        Path(d).mkdir(parents=True, exist_ok=True)
    before, logs = _tree(world.top), _tree(Path(BM.RESTIC_LOGS_DIR)) | _tree(Path(BM.backup_logs_dir(e)))
    rc, out, err = _check(world, script, path)
    assert rc == 0 and not err and "MISSING" not in out, (out, err)
    assert f"folder {src}" in out and f"destination {repo}" in out and "password for" in out
    assert _tree(world.top) == before and _tree(Path(BM.RESTIC_LOGS_DIR)) | _tree(Path(BM.backup_logs_dir(e))) == logs, "it only looks"
    assert "a password" not in out
    # one thing gone at a time: that's said, and nothing else
    for what, away in (("my data", src), ("repo", repo), ("password", pw)):
        aside = away.rename(away.with_name(away.name + ".aside"))
        rc, out, _err = _check(world, script, path)
        bad = [x for x in out.splitlines() if x.startswith("MISSING")]
        assert rc == 3 and len(bad) == 1 and what in bad[0], out
        rc, out, _err = _check(world, script, path, BM_CHECK_FILES="1")
        assert (rc == 3) == (what == "password"), "the Doctor's way doesn't look at folders"
        aside.rename(away)
    (src / ".sync").rename(src / "x")
    rc, out, _err = _check(world, script, path)
    assert rc == 3 and "has no .sync marker" in out, out
    (src / "x").rename(src / ".sync")
    away = src.rename(src.with_name("elsewhere"))
    src.symlink_to(away)
    rc, out, _err = _check(world, script, path)
    assert rc == 3 and "is a link" in out, out
    src.unlink()
    away.rename(src)
    prog = Path(path) / ("gzip" if e == "tar" else e)
    prog.unlink()
    rc, out, _err = _check(world, script, path)
    assert rc == 3 and f"the program {prog.name} isn't installed" in out
    lst = (BM.restic_helper_paths("j") if e == "restic" else BM.backup_helper_paths(e, "j"))[0]
    lst.unlink()
    rc, out, _err = _check(world, script, path)
    assert rc == 3 and "a list file beside this script" in out
    assert not (world.top / "started").exists(), "no program was started"


def test_a_password_in_an_address_is_not_shown(world):      # noqa: F811
    job, st, script, *_ = _job(world, "restic")
    job["repo"] = "rest:http://me:geheim@nas.local/r"
    BM.generate_restic_backup_files(job, st)
    _rc, out, _err = _check(world, script, _bin(world, "restic"))
    assert "geheim" not in out and "not asked" in out


@pytest.mark.parametrize("e", ENGINES)
def test_the_doctor_asks_the_script(world, monkeypatch, e):      # noqa: F811
    job, st, script, *_ = _job(world, e)
    path = _bin(world, *(["gzip", "gpg", "tar"] if e == "tar" else [e]))
    real, asked = BM.subprocess.run, []

    def quiet(cmd, **k):
        if cmd[0] != "bash":
            return (0, "enabled" if "is-enabled" in cmd else "active") if "systemctl" in cmd else (1, "")
        asked.append(cmd)
        r = real([f"{path}/bash", *cmd[1:]], capture_output=True, text=True, env={"PATH": path, "HOME": str(world.top), **(k.get("env") or {})})
        return r.returncode, r.stdout + r.stderr
    monkeypatch.setattr(BM, "_run_quiet", quiet)

    def red():
        return [r["problem"] for r in BM.doctor_checks(st) if r["sev"] == "❌" and r["job"] == BM.job_title(e, job)]
    assert red() == [] and asked
    (Path(path) / ("gpg" if e == "tar" else e)).unlink()
    assert any("it can't run: the program" in p for p in red())
    # a script broken in the middle (its sum is the one written down: not edited by a person)
    text = script.read_text()
    script.write_text(text.replace(BM.CHECK_MODE_MARK, "if [[ broken\n" + BM.CHECK_MODE_MARK))
    monkeypatch.setattr(BM, "_hand_edited", lambda *_a: False)
    said = [p for p in red() if "its script doesn't start" in p]
    assert said and "it said nothing" not in said[0], said      # (bash's own words about the broken line are shown)
    # a check that only ran out of time (a slow or busy disk) is no ❌ (review, 2026-12-28)
    monkeypatch.setattr(BM, "_run_quiet", lambda cmd, **k: (127, f"Command {cmd!r} timed out after 20 seconds")
                        if cmd[0] == "bash" else quiet(cmd, **k))
    assert not [p for p in red() if "its script doesn't start" in p]
    # …but only that: a 127 of its own (a program not found) or a script that prints those words and fails still says so
    for rc, says in ((127, "line 9: restic: command not found"), (1, "the copy timed out after 20 seconds")):
        monkeypatch.setattr(BM, "_run_quiet", lambda cmd, rc=rc, says=says, **k: (rc, says)
                            if cmd[0] == "bash" else quiet(cmd, **k))
        assert [p for p in red() if "its script doesn't start" in p and says in p], (rc, says)
    monkeypatch.setattr(BM, "_run_quiet", quiet)
    # one that doesn't have it, or was edited by hand, is never run
    asked.clear()
    script.write_text(text.replace(BM.CHECK_MODE_MARK, "if false; then"))
    red()
    script.write_text(text)
    monkeypatch.setattr(BM, "_hand_edited", lambda p, _d: str(p) == str(script))
    red()
    assert not asked
