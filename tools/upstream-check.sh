#!/bin/bash
# upstream-check.sh: is a newer rclone, restic, Borg, Kopia or Textual out than the ones the tests use?
# Only looks (nothing is fetched but the version numbers). Prints one line per program; exit 0 = all current,
# 1 = something newer is out, 2 = couldn't ask. Run weekly on GitHub (.github/workflows/tests.yml, job "upstream").
LIST="$(cd "$(dirname "$0")/.." && pwd)/tests/newest-tools.txt"
REQ="$(cd "$(dirname "$0")/.." && pwd)/tests/requirements.txt"
NEWER=0; ASK=0
latest_github() {      # owner/repo → its newest release's tag, without a leading v
    local auth=()
    [[ -n "${GITHUB_TOKEN:-}" ]] && auth=(-H "Authorization: Bearer $GITHUB_TOKEN")
    # download-ok: only a version number is read from the answer, nothing is saved or run
    curl -fsSL --retry 3 --max-time 30 "${auth[@]}" "https://api.github.com/repos/$1/releases/latest" |
        python3 -I -c 'import json,sys; print(json.load(sys.stdin)["tag_name"].lstrip("v"))'
}
declare -A REPO=([rclone]=rclone/rclone [restic]=restic/restic [borg]=borgbackup/borg [kopia]=kopia/kopia)
while read -r NAME VER _; do
    [[ -z "$NAME" || "$NAME" == \#* ]] && continue
    if [[ -z "${REPO[$NAME]:-}" ]]; then
        echo "❔ $NAME: this check doesn't know where its releases are (add it to REPO in tools/upstream-check.sh)"; ASK=1; continue
    fi
    if ! NEW=$(set -o pipefail; latest_github "${REPO[$NAME]}") || [[ -z "$NEW" ]]; then
        echo "❔ $NAME: couldn't ask GitHub"; ASK=1; continue
    fi
    if [[ "$NEW" == "$VER" ]]; then echo "✅ $NAME $VER is the newest"
    else echo "🆕 $NAME $NEW is out (the tests use $VER)"; NEWER=1; fi
done < "$LIST"
PIN=$(grep -oE '^textual==[0-9.]+' "$REQ" | cut -d= -f3)
# download-ok: only a version number is read from the answer, nothing is saved or run
if ! TX=$(set -o pipefail; curl -fsSL --retry 3 --max-time 30 https://pypi.org/pypi/textual/json |
          python3 -I -c 'import json,sys; print(json.load(sys.stdin)["info"]["version"])') || [[ -z "$TX" ]]; then
    echo "❔ textual: couldn't ask PyPI"; ASK=1
elif [[ "$TX" == "$PIN" ]]; then echo "✅ textual $PIN is the newest"
elif [[ "${TX%%.*}" != "${PIN%%.*}" ]]; then
    echo "🆕 textual $TX is out: a new major. Users keep getting ${PIN%%.*}.x until a release is tested with it"; NEWER=1
else echo "🆕 textual $TX is out (the tests use $PIN; users get it already)"; NEWER=1; fi
[[ $ASK == 1 ]] && exit 2
exit $NEWER
