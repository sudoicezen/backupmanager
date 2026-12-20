"""An alert says what to do next, not only what went wrong (2026-12-20): bm_why's reasons, and the step for each."""
import json
import os
import re
import subprocess
from pathlib import Path

import pytest
from conftest import load_bm
from test_real_runs import _job, home, needs  # noqa: F401 — home: a fixture
from test_round9_sync_run import Sync, _stand_in

BM = load_bm()


def _next(text: str) -> str:
    r = subprocess.run(["bash", "-c", BM.NEXT_BASH + '\nbm_next "$1"', "x", text], capture_output=True, text=True)
    assert r.returncode == 0 and not r.stderr, r.stderr
    return r.stdout


def test_every_reason_has_a_step_or_needs_none():
    said = re.findall(r'^ +echo "([^"$]+)\$?', BM.WHY_BASH, re.M)
    said = [s for s in said if s.strip() and "file(s)" not in s and not s.startswith(("see the log", "a source folder"))]
    assert len(said) >= 9, said
    for s in said:
        assert any(w in s for w, _ in BM.NEXT_STEPS), f"no step for: {s}"
    for w, _ in BM.NEXT_STEPS[2:]:
        assert any(w in s for s in said), f"bm_why never says: {w}"


def test_two_steps_at_most_and_none_for_nothing():
    assert _next("Backed up to 1 of 1 repositories.\n✓ /mnt/disk") == ""
    assert _next("✗ /r - locked by another run - it goes ahead next time (x)") == ""
    many = _next("✗ /a - wrong password (x)\n✗ /b - wrong password (y)\n✗ c - no space left there (z)\n✗ d - can't reach it - network (q)")
    assert many.count("👉") == 2 and "Password & keys" in many and "Make room" in many
    alone = _next("can't reach it - network, server or drive not available (Host key verification failed.)")
    assert alone.count("👉") == 1 and "reinstall" in alone


def _listen(tmp_path, script=None) -> None:
    """Alerts go to a made-up address; a stand-in for curl writes down what it was given."""
    BM.DEFAULT_CHANNEL_FILE.parent.mkdir(parents=True, exist_ok=True)
    BM.DEFAULT_CHANNEL_FILE.write_text("https://example.invalid/hook")
    _stand_in(tmp_path, script, "curl", f"printf '%s\\n' \"$@\" >> {tmp_path}/sent; printf 200; exit 0")


def _sent(tmp) -> str:
    f = tmp / "sent"
    t = f.read_text() if f.exists() else ""
    return re.sub(r"(?:\\u[0-9a-f]{4})+", lambda m: json.loads(f'"{m.group(0)}"'), t)      # (the JSON's own way of writing emoji)


def test_a_backup_job_says_it(home, monkeypatch):  # noqa: F811
    needs("restic", "curl")
    tmp, src, pw = home
    job = {**_job(tmp, src, pw, repo=str(tmp / "repo")), "name": "nextstep"}
    BM.generate_restic_backup_files(job, {"restic_jobs": [job], "backup_jobs": [], "backrest_jobs": [], "syncs": []})
    script = BM.backup_script_path("restic", "nextstep")
    _listen(tmp)
    monkeypatch.setenv("PATH", f"{tmp / 'bin'}:{os.environ['PATH']}")
    assert subprocess.run(["bash", str(script)], capture_output=True, timeout=300).returncode == 0
    assert "👉" not in ((tmp / "sent").read_text() if (tmp / "sent").exists() else "")
    pw.write_text("another one\n")
    r = subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=300)
    sent = _sent(tmp)
    assert r.returncode != 0 and "👉" in sent and "Password & keys" in sent, r.stdout[-1500:] + sent[-1500:]


def test_a_sync_says_it(tmp_path, monkeypatch):
    needs("curl")
    if os.geteuid() == 0:
        pytest.skip("root writes in a folder with no permissions")
    BM.DEFAULT_CHANNEL_FILE.parent.mkdir(parents=True, exist_ok=True)
    s = Sync(tmp_path, monkeypatch, "oneway", files=5)
    _listen(tmp_path, s.script)
    s.b.chmod(0o500)
    try:
        assert s.run() != 0
    finally:
        s.b.chmod(0o755)
    sent = (tmp_path / "sent").read_text()
    body = json.JSONDecoder().raw_decode(sent[sent.index('{"username"'):])[0]
    fields = {f["name"]: f["value"] for e in body["embeds"] for f in e.get("fields", [])}
    assert "👉" in fields["What to do"] and "Ownership & Permissions" in fields["What to do"], fields


@pytest.mark.parametrize("engine", ["borg", "kopia"])
def test_the_other_engines_say_it(home, engine, monkeypatch):  # noqa: F811
    tmp, src, _pw = home
    job = {**_job(tmp, src, _pw, repo=str(tmp / "repo")), "name": "nextstep", "engine": engine}
    BM.generate_engine_backup_files(job, {"restic_jobs": [], "backup_jobs": [job], "backrest_jobs": [], "syncs": []})
    script = BM.backup_script_path(engine, "nextstep")
    text = script.read_text()
    assert text.index("bm_next()") < text.index('NEXT=$(bm_next "$SUMMARY")') < text.index('Backup Partly Failed" 15158332 "$SUMMARY"')
    # (and for real: the wrong password)
    needs(engine, "curl")
    if engine == "kopia":
        (tmp / "repo").mkdir()      # (saving the job in the app makes it)
    _listen(tmp)
    monkeypatch.setenv("PATH", f"{tmp / 'bin'}:{os.environ['PATH']}")
    r = subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout[-1500:] + r.stderr[-1500:]
    _pw.write_text("another one\n")
    for p in Path(os.environ["HOME"]).rglob("*.config"):      # (Kopia remembers that it's connected)
        if engine == "kopia" and "nextstep" in str(p):
            p.unlink()
    r = subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=300)
    assert r.returncode != 0 and "Password & keys" in _sent(tmp), r.stdout[-1500:] + _sent(tmp)[-1500:]
