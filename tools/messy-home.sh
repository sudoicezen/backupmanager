#!/bin/bash
# messy-home.sh FOLDER [pytest arguments]: the whole suite, every worker's home starting as a copy of what an earlier whole run
# left behind. A test that fails here and passes in a clean home only passed because nothing was there before it.
# Make FOLDER first with any whole run: BM_KEEP_HOME=FOLDER (each worker keeps its home there at the end), e.g.
#   ./wall.sh TREE env BM_KEEP_HOME=/keep/homes PY=… ../tools/shuffle-tests.sh 357 -n 3
#   ./wall.sh TREE env PY=… ../tools/messy-home.sh /keep/homes -n 3
# (the wall's /keep is ~/bm-work/wall-keep). Run from tests/. Prints "checked app <first 16 of its SHA-256>: messy" when all pass.
DIR="${1:?which folder holds the kept homes?}"; shift
if ! compgen -G "$DIR/*/" > /dev/null; then echo "messy-home: no kept home in $DIR" >&2; exit 2; fi
PY="${PY:-python3}"
. "$(dirname "$0")/whole-run.sh" || exit 2   # (whole: the arguments leave no test out)
APP=$(sha256sum ../backupmanager.py | cut -c1-16)
# a temp folder of its own: behind the wall /tmp starts empty, so the run's temp folders got the very names the earlier run's had, and
# the kept settings "knew" them (34 of 35 failures in three files, 2026-12-21). A normal run never meets a temp folder twice.
BASE=$(mktemp -u -d "${TMPDIR:-/tmp}/messy-XXXXXXXX")
BM_DIRTY_HOME="$DIR" "$PY" -m pytest -q -p no:cacheprovider --timeout=600 "$@" -rfE --basetemp="$BASE"
RC=$?
if [ "$RC" = 0 ] && whole "$@"; then echo "checked app $APP: messy"; fi
exit "$RC"
