"""The walk, part 2 (tools/walk.py): the made-up home server walked window after window. All pages take about an hour, so that's done before a
release (tools/before-push.sh asks for it); here one page, and the proof that a button that ends the app is found."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _walk(*args) -> str:
    r = subprocess.run([sys.executable, str(ROOT / "tools/walk.py"), "--budget", "400", *map(str, args)], capture_output=True, text=True,
                       timeout=580, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    assert "problem(s)" in r.stdout, r.stdout[-1500:] + r.stderr[-3000:]
    return r.stdout


def test_the_walk_finds_the_button_that_ended_the_app(tmp_path):
    """2026.12.07.56 to 2026.12.20.3: a form's own button with the id "browse" was taken for a text box's, and the app closed."""
    good = (ROOT / "backupmanager.py").read_text()
    cut = good.index("        # (the form's own buttons first: one with the id")
    bad = good[:cut] + good[good.index('        if bid.startswith("f-") and bid.endswith("-add"):', cut):]
    (tmp_path / "backupmanager.py").write_text(bad)
    shutil.copytree(ROOT / "modules", tmp_path / "modules", ignore=shutil.ignore_patterns("__pycache__"))
    (tmp_path / ".git").mkdir()       # (modules/index.json is trusted only in a git checkout; an add-on newer than the app needs it)
    out = _walk("--app", tmp_path / "backupmanager.py", "view-cfgbak")
    assert "NoMatches" in out and "Back Up Config Now" in out and "Browse" in out, out
    assert "\n0 problem(s)" in "\n" + _walk("view-cfgbak")
