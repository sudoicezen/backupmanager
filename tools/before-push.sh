#!/bin/bash
# before-push.sh [--red-explained "WHY"]: run before every push of main. It refuses when something was forgotten (docs/MISTAKES.md:
# a red run on GitHub went unnoticed for a whole release, and its time limits were shorter than the local ones).
cd "$(dirname "$0")/.." || exit 2
WHY=""; [ "${1:-}" = --red-explained ] && WHY="${2:-}"
LEAST=600      # (seconds for one test: what the local runs use)
BAD=0; no() { echo "❌ $1"; BAD=1; }; ok() { echo "✅ $1"; }

if [ -z "$(git status --porcelain)" ]; then ok "everything is committed"; else no "not everything is committed"; fi
if python3 tools/build.py --check >/dev/null 2>&1; then ok "the built files match src/"; else no "the built files don't match src/: python3 tools/build.py"; fi

SHORT=$(grep -oE -- '--timeout=[0-9]+' .github/workflows/tests.yml | cut -d= -f2 | awk -v m=$LEAST '$1 < m' | sort -nu | paste -sd ' ')
if ! grep -q -- '--timeout=' .github/workflows/tests.yml; then no "no time limit found in .github/workflows/tests.yml: was it moved?"
elif [ -n "$SHORT" ]; then no "GitHub gives a test less time than the local runs do: $SHORT seconds, here $LEAST (.github/workflows/tests.yml)"
else ok "GitHub's time limits are the local ones"; fi

# The four checks on the work itself were run on this very app file (their logs end with a line that names it): $BM_CHECKS holds the logs.
# (A push that leaves the app as GitHub has it, tests only, needs none.)
APP=$(sha256sum backupmanager.py | cut -c1-16)
if [ "$(git show origin/main:backupmanager.py 2>/dev/null | sha256sum | cut -c1-16)" = "$APP" ]; then ok "the app itself is what GitHub has: tests or texts only"
else
    for C in walk sabotage shuffle messy; do
        if grep -rqsx "checked app $APP: $C" "${BM_CHECKS:-/nonexistent}"; then ok "$C: done on this app file"
        else no "$C: not run (or not finished clean) on this app file; keep its output in the folder \$BM_CHECKS names"; fi
    done
fi

LAST=$(gh run list --branch main --workflow tests.yml --limit 1 --json status,conclusion,databaseId -q '.[0] | "\(.status) \(.conclusion) \(.databaseId)"' 2>/dev/null)
case "$LAST" in
    "completed success "*) ok "GitHub's last run on main was green" ;;
    "") no "couldn't ask GitHub about its last run (gh auth status)" ;;
    *)  if [ -n "$WHY" ]; then ok "GitHub's last run wasn't green ($LAST), explained: $WHY"
        else no "GitHub's last run on main isn't green: $LAST. Read it (gh run view ${LAST##* } --log-failed), then --red-explained \"WHY\""; fi ;;
esac
if [ "$BAD" = 0 ]; then echo "Ready to push."; else echo "Not ready: don't push."; exit 1; fi
