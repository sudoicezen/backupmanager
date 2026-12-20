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


REASSIGNED = {"VIEW_TO_CATEGORY", "SUB_VIEW_LABELS", "_DEBUG_HOOK"}   # (filled in again on purpose, right after)


def _defs(tree) -> tuple[dict, dict]:
    """Top-level names a file defines (functions, classes) and the app methods it brings."""
    import ast
    top, meths = {}, {}
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            top.setdefault(n.name, []).append(n.lineno)
        # (constants too — a second SSH_KEY_RE, bytes instead of text, broke every SSH key page for an hour; a plain
        # "x = something" at the top level only: wrappers like f = keep(f) re-use their own name on purpose)
        if isinstance(n, (ast.Assign, ast.AnnAssign)) and n.value is not None:
            used = {x.id for x in ast.walk(n.value) if isinstance(x, ast.Name)}
            for tg in n.targets if isinstance(n, ast.Assign) else [n.target]:
                if isinstance(tg, ast.Name) and tg.id.isupper() and tg.id not in used and tg.id not in REASSIGNED:
                    top.setdefault(tg.id, []).append(n.lineno)
        if isinstance(n, ast.ClassDef) and n.name in ("BackupManagerApp", "_ModuleAppMethods"):
            for x in n.body:
                if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    meths.setdefault(x.name, []).append(x.lineno)
    return top, meths


def test_no_name_is_defined_twice():
    """The app and its built add-ons share ONE namespace: a second def of a name silently replaces the first for
    every caller (two different _inside() did, until 2026-12-15 — one read "/a/b/" as outside "/a/b"). Each name once."""
    import ast
    import re
    core_top, core_meths = _defs(ast.parse((ROOT / "backupmanager.py").read_text()))
    bad = [f"backupmanager.py: {k} at lines {v}" for k, v in {**core_top, **core_meths}.items() if len(v) > 1]
    for mod in re.findall(r"^@module (\S+)", (ROOT / "src" / "PARTS").read_text(), re.M):
        top, meths = _defs(ast.parse((ROOT / "modules" / f"{mod}.py").read_text()))
        bad += [f"modules/{mod}.py: {k} (line {v[0]}) is already the core's" for k, v in top.items()
                if k in core_top and k != "_ModuleAppMethods"]
        bad += [f"modules/{mod}.py: app method {k} is already the core's" for k in meths if k in core_meths]
        bad += [f"modules/{mod}.py: {k} at lines {v}" for k, v in {**top, **meths}.items() if len(v) > 1]
    assert not bad, "\n".join(bad)


def test_app_methods_stay_readable():
    """A page's button handler had grown to 886 lines (split by page 2026-12-15). App methods stay under 300 lines;
    compose() is the page layout (a list of widgets, not logic) and is left out."""
    import ast
    tree = ast.parse((ROOT / "backupmanager.py").read_text())
    app = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "BackupManagerApp")
    long_ = [f"{x.name}: {x.end_lineno - x.lineno + 1} lines" for x in app.body
             if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef)) and x.name != "compose"
             and x.end_lineno - x.lineno + 1 > 300]
    assert not long_, "\n".join(long_)


def test_nothing_reaches_the_real_desktop_session_or_root():
    """Also from inside a script: each of these is the tests' own stand-in (conftest.py)."""
    import os
    for n in ("notify-send", "xdg-open", "sudo", "pkexec", "systemctl", "systemd-run", "crontab"):
        r = subprocess.run(["bash", "-c", f"command -v {n}"], capture_output=True, text=True, timeout=30)
        assert r.stdout.startswith(os.environ["HOME"]), (n, r.stdout)
    assert "DISPLAY" not in os.environ and "WAYLAND_DISPLAY" not in os.environ


def test_loops_read_names_as_bytes():
    """bash 5.2 in a UTF-8 language: a name that ends in a broken letter (an old-style e-acute) swallows the line after it, in lists
    ended by NUL too. LC_ALL=C for the `read` alone cures it (docs/DECISIONS.md)."""
    import re
    root = Path(__file__).resolve().parents[1]
    bad = [f"{f.name}:{n}" for f in [*sorted((root / "src" / "lib").glob("*.py")), root / "tools" / "backupmanager-restore.sh"]
           if f.name != "46_rehearsal.py"      # (its own lists, of names it made itself)
           for n, line in enumerate(f.read_text().splitlines(), 1)
           if re.search(r"\bwhile (IFS=\S* ?(?:'\\t'\)\")? ?)?read -r", line) and "read -r -p" not in line]
    assert not bad, f"write `while IFS= LC_ALL=C read -r …`: {bad}"
