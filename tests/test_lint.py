"""The code mistakes a test of the screens may never reach: a name that doesn't exist, a variable read before it's
set (2026.12.10.247 found 🧩 Turn a container into a compose stack crashing every time on one), a missing format
argument. pyflakes reads the files without running them.

The built add-ons (kind "namespace" in MODULE_INDEX) run inside the main script's names, so they're checked joined to
it, all together, the way they run. The hand-written ones get the main script as `bm`."""
import re
from pathlib import Path

import pytest

pyflakes_api = pytest.importorskip("pyflakes.api")
import pyflakes.messages as M  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
# mistakes, not style: an unused import or variable is left to taste
ERRORS = tuple(getattr(M, n) for n in (   # (by name: one an older pyflakes doesn't have is left out, not an error)
    "UndefinedName", "UndefinedLocal", "UndefinedExport", "DuplicateArgument", "ReturnOutsideFunction",
    "YieldOutsideFunction", "ContinueOutsideLoop", "BreakOutsideLoop", "DefaultExceptNotLast",
    "TwoStarredExpressions", "ForwardAnnotationSyntaxError", "StringDotFormatMissingArgument",
    "StringDotFormatExtraPositionalArguments", "StringDotFormatExtraNamedArguments",
    "PercentFormatMissingArgument", "PercentFormatExtraNamedArguments", "IsLiteral",
    "MultiValueRepeatedKeyLiteral") if hasattr(M, n))


class _Collect:
    def __init__(self):
        self.found = []

    def flake(self, m):
        if isinstance(m, ERRORS):
            self.found.append(m)

    def syntaxError(self, filename, msg, lineno, offset, text):
        self.found.append(f"{filename}:{lineno}: syntax error: {msg}")

    def unexpectedError(self, filename, msg):
        self.found.append(f"{filename}: {msg}")


def _check(text: str, name: str) -> list:
    r = _Collect()
    pyflakes_api.check(text, name, r)
    return r.found


def _namespace_files() -> list[str]:
    idx = (ROOT / "src" / "lib" / "23_self_update_modules_autostart.py").read_text()
    return re.findall(r'"file": "(\w+\.py)"[^}]*?"kind": "namespace"', idx, re.S)


def test_no_undefined_names_or_broken_code_in_what_ships():
    ns = _namespace_files()
    assert "uptime.py" in ns and "vmlab.py" in ns, "MODULE_INDEX's shape changed: update _namespace_files"
    main = (ROOT / "backupmanager.py").read_text()
    cut = main.rindex('\nif __name__ == "__main__":') + 1    # (they're loaded before the start-up code runs)
    parts = [("backupmanager.py", main[:cut])] + \
        [(f"modules/{f}", (ROOT / "modules" / f).read_text()) for f in ns] + [("backupmanager.py", main[cut:])]
    joined, starts, line = "", [], 1
    for name, text in parts:
        starts.append((line, name))
        text = text if text.endswith("\n") else text + "\n"
        joined += text
        line += text.count("\n")

    def where(n: int) -> str:
        first, name = max((s for s in starts if s[0] <= n), key=lambda s: s[0])
        if starts[-1][0] == first:                       # (the main script's start-up code: its own line numbers)
            return f"{name}:{n - first + 1 + main[:cut].count(chr(10))}"
        return f"{name}:{n - first + 1}"
    bad = [f"{where(m.lineno)}: {m.message % m.message_args}" if not isinstance(m, str) else m
           for m in _check(joined, "joined")]
    hand = sorted(p.name for p in (ROOT / "modules").glob("*.py") if p.name not in ns)
    for f in hand:      # (`bm`: the main script, given to them when loaded)
        bad += [f"modules/{f}:{m.lineno}: {m.message % m.message_args}" if not isinstance(m, str) else m
                for m in _check((ROOT / "modules" / f).read_text(), f)
                if isinstance(m, str) or not (isinstance(m, M.UndefinedName) and m.message_args == ("bm",))]
    assert not bad, "\n".join(bad)


def test_the_lint_test_catches_a_variable_read_before_it_is_set():
    """The .247 crash, as it was: a callback that assigns to a name it reads first."""
    code = "def f(c):\n    name = c\n    def go(v):\n        if v:\n            name = make(name)\n    return go\n" \
           "def make(x):\n    return x\n"
    assert any(isinstance(m, M.UndefinedLocal) for m in _check(code, "x.py"))


def test_no_invalid_escapes():
    """A "\\1" or "\\(" in a Python string that isn't raw never reaches the script it's written for: Python makes a control character
    of it, or only warns (a sed line in the rest-server setup could never match)."""
    import ast
    import warnings
    root = Path(__file__).resolve().parents[1]
    for f in [root / "backupmanager.py", *sorted((root / "modules").glob("*.py"))]:
        src = f.read_text()
        with warnings.catch_warnings():
            warnings.simplefilter("error", SyntaxWarning)
            warnings.simplefilter("error", DeprecationWarning)
            tree = ast.parse(src, str(f))
        for n in ast.walk(tree):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and len(n.value) > 200:
                bad = [c for c in n.value if ord(c) < 32 and c not in "\n\t\r\x1b"]
                assert not bad, f"{f.name}:{n.lineno}: control character {bad[:3]!r} in a long text — a backslash that needs doubling?"
