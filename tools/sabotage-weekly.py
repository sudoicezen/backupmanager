#!/usr/bin/env python3
# sabotage-weekly.py TREE PYTHON: breaks the weekly GitHub check (.github/workflows/tests.yml, tools/upstream-check.sh) one way
# at a time on a copy and says whether tests/test_weekly_check.py noticed. Run behind the wall: ./wall.sh TREE PYTHON ../tools/sabotage-weekly.py .. PYTHON
# (the unbroken copy must pass first). Last run 2026-12-20: 22 of 22 caught.
import subprocess, sys
from pathlib import Path
import shutil, tempfile
T = Path(tempfile.mkdtemp()) / "t"
shutil.copytree(sys.argv[1], T, ignore=shutil.ignore_patterns("sab.py"))
WF, SH = T/".github/workflows/tests.yml", T/"tools/upstream-check.sh"
M = [
 (WF, "needs: [screens, real-tools, python-versions", "needs: [screens, python-versions"),
 (WF, "  python-versions:\n", "  python-versions:\n    if: github.event_name != 'schedule'\n"),
 (WF, '[ "$R_TX" = success ] ||', 'true ||'),
 (WF, 'case "$SAID" in *🆕*)', 'case "$SAID" in *NEW*)'),
 (WF, '[ -z "$BAD" ] && { echo "all well"; exit 0; }', '[ -z "$BAD" ] && echo "all well"'),
 (WF, 'if [ -n "$OPEN" ]; then', 'if [ -z "$OPEN" ]; then'),
 (WF, 'printf "@%s the weekly', 'printf "%s the weekly'),
 (WF, "if: github.ref == 'refs/heads/main' && github.event_name == 'push'", "if: github.ref == 'refs/heads/main'"),
 (WF, "      issues: write\n    steps:\n      - env:", "      issues: write\n      contents: write\n    steps:\n      - env:"),
 (WF, 'case "$SAID" in *❔*)', 'case "$SAID" in *XX*)'),
 (SH, '[[ "$NEW" == "$VER" ]]', '[[ "$NEW" != "$VER" ]]'),
 (SH, 'if [[ -z "${REPO[$NAME]:-}" ]]; then', 'if false; then'),
 (SH, 'elif [[ "${TX%%.*}" != "${PIN%%.*}" ]]', 'elif [[ "${TX%%.*}" == "${PIN%%.*}" ]]'),
 (SH, '|| [[ -z "$NEW" ]]; then', '; then'),
 (SH, 'exit $NEWER', 'exit 0'),
 (SH, '[[ $ASK == 1 ]] && exit 2', ':'),
 (SH, '["tag_name"].lstrip("v")', '["tag_name"]'),
 (WF, "OUT=$(bash tools/upstream-check.sh) || true;", "OUT=$(bash tools/upstream-check.sh);"),
 (WF, '[ "$R_KEEP" = success ] ||', 'true ||'),
 (WF, '[ "$PRACTICE" = true ] && BAD=', '[ "$PRACTICE" = yes ] && BAD='),
 (WF, "upstream, keep-the-weekly-run-on]", "upstream]"),
 (WF, "(github.event_name == 'schedule' || inputs.practice)", "github.event_name == 'schedule'"),
]
missed = 0
r0 = subprocess.run([sys.argv[2], '-m', 'pytest', '-q', '-p', 'no:cacheprovider', 'test_weekly_check.py'], cwd=T/'tests', capture_output=True, text=True)
assert r0.returncode == 0, 'the unbroken copy fails: ' + r0.stdout[-800:]
print('unbroken copy: passes')
for i, (f, a, b) in enumerate(M, 1):
    orig = f.read_text()
    assert orig.count(a) == 1, (i, a)
    f.write_text(orig.replace(a, b))
    r = subprocess.run([sys.argv[2], "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", "test_weekly_check.py"],
                       cwd=T/"tests", capture_output=True, text=True)
    f.write_text(orig)
    ok = r.returncode != 0
    missed += not ok
    print(("caught " if ok else "MISSED ") + f"{i:2} {f.name}: {a[:60]!r}")
print(f"{len(M)-missed} of {len(M)} caught")
