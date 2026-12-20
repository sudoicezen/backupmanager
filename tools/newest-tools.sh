#!/bin/bash
# newest-tools.sh FOLDER [NAME…]: the programs in tests/newest-tools.txt (or only those named), checked against their sums, into
# FOLDER. For the tests only: run them with FOLDER first in PATH. x86-64; nothing is installed. One that's there already stays.
LIST="$(cd "$(dirname "$0")/.." && pwd)/tests/newest-tools.txt"
TO="${1:?which folder?}"; shift
mkdir -p "$TO" || exit 1
T=$(mktemp -d) || exit 1; trap 'rm -rf -- "$T"' EXIT
BAD=0
while read -r NAME VER SUM URL; do
    [[ -z "$NAME" || "$NAME" == \#* ]] && continue
    [[ $# -gt 0 && " $* " != *" $NAME "* ]] && continue
    [[ -x "$TO/$NAME" && "$(cat "$TO/.$NAME.sum" 2>/dev/null)" == "$SUM" ]] && { echo "✅ $NAME $VER (already there)"; continue; }
    if ! curl -fsSL --retry 3 --max-time 600 -o "$T/file" "$URL" || ! echo "$SUM  $T/file" | sha256sum -c --quiet -; then
        echo "❌ $NAME $VER: couldn't be fetched, or isn't what the list says" >&2; BAD=1; continue
    fi
    rm -rf -- "$T/out"; mkdir "$T/out"
    case "$URL" in
        *.zip)    python3 -I -m zipfile -e "$T/file" "$T/out" ;;
        *.tar.gz) tar -xzf "$T/file" -C "$T/out" ;;
        *.bz2)    bunzip2 -c "$T/file" > "$T/out/$NAME" ;;
        *)        mv -- "$T/file" "$T/out/$NAME" ;;
    esac
    F=$(find "$T/out" -type f -name "$NAME" | head -n 1)
    if [[ -n "$F" ]] && install -m 755 -- "$F" "$TO/$NAME"; then echo "$SUM" > "$TO/.$NAME.sum"; echo "✅ $NAME $VER"
    else echo "❌ $NAME $VER: not found in what was fetched" >&2; BAD=1; fi
done < "$LIST"
exit $BAD
