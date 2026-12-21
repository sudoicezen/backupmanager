# shellcheck shell=bash
# whole-run.sh: sourced by tools/shuffle-tests.sh and tools/messy-home.sh. whole ARGS… is true only when the pytest arguments run
# every test (tools/before-push.sh trusts their "checked app" line only for that). Only arguments known not to choose are allowed:
# a marker, -k, --ignore, a file or --lf would leave tests out, and listing those instead would miss the next one.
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
