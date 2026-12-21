#!/bin/bash
# shuffle-tests.sh [--alone] [NUMBER] [PYTEST ARGUMENTS]: the tests in another order (the same NUMBER gives the same order again).
# --alone: every test file by itself, in a process of its own. Run one of the two before a release; a test that fails only here depends on
# another one: put that right in the test. Uses the python in $PY (default: .venv-tests).
cd "$(dirname "$0")/../tests" || exit 2
PY="${PY:-$PWD/../.venv-tests/bin/python}"
ALONE=0; [ "${1:-}" = --alone ] && { ALONE=1; shift; }
N="$(date +%j)"; [[ "${1:-}" =~ ^[0-9]+$ ]] && { N="$1"; shift; }
# (tools/before-push.sh reads this line: only after all tests, not a choice of them. Only arguments known not to choose are
# allowed: a marker, -k, --ignore, a file or --lf would leave tests out, and listing those instead would miss the next one)
whole() {
    while [ $# -gt 0 ]; do
        case "$1" in
            -q|-v|-x|-r?|-r??|-r???|--timeout=*|-n[0-9]*|-nauto) ;;
            -n|-p) [ $# -ge 2 ] || return 1; [ "$1" != -p ] || [ "$2" = no:cacheprovider ] || return 1; shift ;;
            *) return 1 ;;
        esac
        shift
    done
}
said() { whole "$@" && echo "checked app $(sha256sum ../backupmanager.py | cut -c1-16): shuffle"; }
if [ "$ALONE" = 0 ]; then
    echo "order number $N"
    BM_SHUFFLE="$N" "$PY" -m pytest -q -p no:cacheprovider --timeout=600 "$@"; RC=$?
    if [ "$RC" = 0 ]; then said "$@"; fi
    exit "$RC"
fi
BAD=0
for F in test_*.py; do
    OUT=$("$PY" -m pytest -q -p no:cacheprovider --timeout=600 "$@" "$F" 2>&1); RC=$?
    # (5: no test in it was chosen)
    if [ "$RC" != 0 ] && [ "$RC" != 5 ]; then BAD=1; echo "❌ $F"; grep -aE "^(FAILED|ERROR)" <<<"$OUT"; else echo "✅ $F: $(tail -n 1 <<<"$OUT")"; fi
done
if [ "$BAD" = 0 ]; then said "$@"; fi
exit "$BAD"
