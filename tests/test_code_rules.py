"""Bug-finding rules from Ruff (pinned in tests/requirements.txt) over the code that ships — not style: each rule here
catches a kind of mistake that loses data, hides an error or opens a hole, and none of them is in the code today
(the research of 2026-12-15 on coding practices: keep what's clean, clean). pyflakes (tests/test_lint.py) still does
undefined names and the like; Ruff adds what pyflakes can't see."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RUFF = shutil.which("ruff") or str(Path(sys.executable).with_name("ruff"))

RULES = {
    "E722": "a bare except: — it also catches Ctrl+C and SystemExit",
    "B006": "a list / dict as a default argument — shared between calls",
    "B012": "return / break in finally — swallows the exception",
    "B018": "an expression that does nothing (a forgotten call or assert)",
    "B025": "the same exception caught twice",
    "B020": "a loop variable that overwrites the list it loops over",
    "B015": "a comparison whose result is thrown away (a forgotten assert)",
    "B033": "a duplicate item in a set",
    "PLE": "errors Python only finds when the line runs",
    "F632": "is / is not with a string or number literal",
    "PLW0711": "except (A or B): catches only A",
    "RUF006": "an asyncio task nobody keeps — it can be collected mid-run",
    "S307": "eval() on text",
    "S506": "yaml.load without a safe loader",
    "S113": "a web request without a timeout — hangs a timer forever",
    "S501": "TLS checks turned off",
    "S602": "subprocess with shell=True",
    "S604": "a call with shell=True",
    "S605": "os.system with a shell",
}


def test_code_has_none_of_the_bug_patterns():
    if not Path(RUFF).exists():
        pytest.skip("ruff isn't installed (pip install -r tests/requirements.txt)")
    files = [ROOT / "backupmanager.py", *sorted((ROOT / "modules").glob("*.py")), *sorted((ROOT / "tools").glob("*.py"))]
    r = subprocess.run([RUFF, "check", "--no-cache", "--isolated", "--select", ",".join(RULES),
                        "--output-format", "concise", *map(str, files)], capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, "\n".join(
        ln + ("  — " + RULES.get(next((k for k in RULES if f" {k}" in ln), ""), "") if ln else "")
        for ln in r.stdout.splitlines()[:60])
