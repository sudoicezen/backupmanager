#!/usr/bin/env python3
"""sabotage.py FILE[:FIRST-LAST] -k TESTS [--max N] [--seed N]: do the tests notice when the code is broken?

Breaks one line of FILE (under src/) at a time in a copy of the project, builds it, runs the chosen tests and says which breaks nobody noticed.
Each of those is a missing test, or a line that does nothing. Nothing in your own copy is changed.

    tools/sabotage.py src/lib/41_job_files_merge_rename.py:60-190 -k "round9_power or helper_files" --max 30

-k takes what pytest's -k takes; --files narrows it to test files (faster). Exit 1 when something went unnoticed."""
import argparse
import hashlib
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
# (what a slip of the pen looks like, in Python and in the bash inside it: the first that fits a line, each kind on its own)
BREAKS = [("not dropped", r"\bnot (?!in\b)", ""), ("== and != swapped", r" == ", " != "), ("!= and == swapped", r" != ", " == "),
          ("and for or", r" and ", " or "), ("or for and", r" or ", " and "), ("True for False", r"\bTrue\b", "False"),
          ("False for True", r"\bFalse\b", "True"), ("in for not in", r" not in ", " in "), ("&& for ||", r" \|\| ", " && "),
          ("|| for &&", r" && ", " || "), ("< for >", r" > (?=[\w(])", " < "), ("-z for -n", r"\[\[ -n ", "[[ -z "), ("-n for -z", r"\[\[ -z ", "[[ -n "),
          ("return 0 for 1", r"\breturn 1\b", "return 0"), ("return 1 for 0", r"\breturn 0\b", "return 1")]


def breaks_of(lines: list[str], first: int, last: int) -> list[tuple[int, str, str]]:
    out, doc = [], False
    for n in range(first - 1, min(last, len(lines))):
        line = lines[n]
        was = doc
        if line.count('"""') % 2:
            doc = not doc
        if was or doc or line.lstrip().startswith(("#", '"""')) or not line.strip():
            continue        # (texts and remarks; scripts in triple quotes too: the real runs are for those)
        out += [(n, what, re.sub(a, b, line, count=1)) for what, a, b in BREAKS if re.search(a, line.split("  # ")[0])]
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("where")
    ap.add_argument("-k", default="")
    ap.add_argument("--files", nargs="*", default=[])
    ap.add_argument("--max", type=int, default=25)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--timeout", type=int, default=600)
    a = ap.parse_args()
    name, _, span = a.where.partition(":")
    first, _, last = span.partition("-")
    src = REPO / name
    lines = src.read_text().splitlines(keepends=True)
    app = hashlib.sha256((REPO / "backupmanager.py").read_bytes()).hexdigest()[:16]
    todo = breaks_of(lines, int(first or 1), int(last or len(lines)))
    random.Random(a.seed).shuffle(todo)
    if not todo[:a.max]:        # (a run that breaks nothing proves nothing: no line for before-push.sh then)
        print("nothing in those lines could be broken: choose others")
        return 2
    py = os.environ.get("PY") or sys.executable
    with tempfile.TemporaryDirectory(prefix="bm-sabotage-") as t:
        tree = Path(t) / "tree"
        shutil.copytree(REPO, tree, ignore=shutil.ignore_patterns(".git", ".venv-tests", "__pycache__", "screenshots"), symlinks=True)
        (tree / ".git").mkdir()     # (add-ons of a newer version than the app's are taken from modules/index.json only in a checkout)

        def run() -> tuple[int, str]:
            b = subprocess.run([py, "tools/build.py"], cwd=tree, capture_output=True, text=True)
            if b.returncode:
                return 1, "doesn't build"
            cmd = [py, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", f"--timeout={a.timeout}", *(["-k", a.k] if a.k else []),
                   *[f.removeprefix("tests/") for f in a.files]]
            r = subprocess.run(cmd, cwd=tree / "tests", capture_output=True, text=True)
            run.why = "\n".join([x for x in r.stdout.splitlines() if x.startswith(("E ", "ERROR"))][-12:])
            return r.returncode, (r.stdout.strip().splitlines() or [""])[-1]
        rc, said = run()
        if rc:
            print(f"The chosen tests don't pass on the code as it is, so nothing can be learned: {said}")
            print(getattr(run, "why", ""))
            return 2
        print(f"unbroken: {said}\n{len(todo)} breaks possible, trying {min(a.max, len(todo))}")
        missed = 0
        for n, what, line in todo[:a.max]:
            (tree / name).write_text("".join([*lines[:n], line, *lines[n + 1:]]))
            rc, said = run()
            if rc == 0:
                missed += 1
                print(f"❌ nobody noticed: {name}:{n + 1} ({what})\n     {line.strip()[:170]}", flush=True)
            else:
                print(f"✅ {n + 1} ({what})", flush=True)
        print(f"{missed} of {min(a.max, len(todo))} breaks went unnoticed")
        if not missed:                  # (tools/before-push.sh reads it: only a run where every break was noticed counts)
            print(f"checked app {app}: sabotage")
        return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
