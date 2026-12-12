#!/usr/bin/env bash
# backupmanager: the Immich plugin's database dump and restore, for real (CI's real-tools job; or by hand where docker
# runs). Uses Immich's own Postgres image: puts rows in it, runs the plugin's GENERATED pre-backup step (the dump),
# then restores that dump into a fresh, empty database the way the plugin's restore steps say — and compares.
set -uo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
PY="$REPO/.venv-tests/bin/python"
# Immich's database image — as its latest release's compose file names it (a fallback if that can't be read)
IMG=$(curl -fsSL https://github.com/immich-app/immich/releases/latest/download/docker-compose.yml 2>/dev/null \
      | sed -n 's/^[[:space:]]*image:[[:space:]]*\(ghcr.io\/immich-app\/postgres[^[:space:]#]*\).*/\1/p' | head -n 1)
IMG=${IMG:-ghcr.io/immich-app/postgres:14-vectorchord0.4.3-pgvectors0.2.0}
command -v docker >/dev/null && docker info >/dev/null 2>&1 || { echo "docker isn't usable here — skipped"; exit 0; }
W=$(mktemp -d); PASS=0; FAIL=0
ok() { echo "PASS  $*"; PASS=$((PASS + 1)); }
bad() { echo "FAIL  $*"; FAIL=$((FAIL + 1)); }
cleanup() { docker rm -f bmchk_immich_pg bmchk_immich_pg2 bmchk_immich_pg3 >/dev/null 2>&1; rm -rf "$W"; }
trap cleanup EXIT
start_pg() {   # start_pg NAME
    docker run -d --name "$1" -e POSTGRES_PASSWORD=pw -e POSTGRES_USER=postgres -e POSTGRES_DB=immich \
        -e POSTGRES_INITDB_ARGS=--data-checksums "$IMG" >/dev/null || return 1
    # (over TCP: while the image sets itself up it runs a temporary server on the socket only, then restarts —
    # a socket check could pass in between and the next command find no server)
    for _ in $(seq 1 180); do docker exec "$1" pg_isready -h 127.0.0.1 -U postgres >/dev/null 2>&1 && return 0; sleep 1; done   # (a slow runner: up to 3 minutes)
    return 1
}
echo "=== Immich plugin: database dump + restore with $IMG ==="
start_pg bmchk_immich_pg && ok "Immich's Postgres runs" || { bad "Immich's Postgres didn't start"; exit 1; }
docker exec bmchk_immich_pg psql -U postgres -d immich -qc \
    "CREATE TABLE assets(id int primary key, path text); INSERT INTO assets SELECT g, '/photos/'||g||'.jpg' FROM generate_series(1,500) g;" \
    && ok "500 rows in the immich database" || bad "making test rows"
# the plugin's own generated step (as the job runs it)
HOME="$W/home" "$PY" - "$REPO" "$W" <<'PYEOF'
import importlib.util, os, sys, types
repo, work = sys.argv[1], sys.argv[2]
os.makedirs(os.environ["HOME"], exist_ok=True)
spec = importlib.util.spec_from_file_location("bm", f"{repo}/backupmanager.py"); bm = importlib.util.module_from_spec(spec)
sys.argv = ["x", "--bootstrapped"]; spec.loader.exec_module(bm)
mod = types.ModuleType("plugin_immich"); mod.bm = bm
exec(open(f"{repo}/modules/plugin_immich.py").read(), mod.__dict__)
im = {"cli": "docker", "server": "bmchk_immich_pg", "db": "bmchk_immich_pg", "upload": work, "dir": work,
      "files": [], "db_user": "postgres", "db_data": ""}
pre = mod.backup_preset(bm, im)
dumps = pre["pre_steps"][0]["folder"]
open(f"{work}/hook.sh", "w").write(bm.pre_hook_script(pre["pre_steps"][:1], "docker"))
open(f"{work}/dumps", "w").write(dumps)
open(f"{work}/restore.txt", "w").write(mod.restore_text(im))
PYEOF
D=$(cat "$W/dumps")
cat > "$W/run.sh" <<EOF
bm_mkdir() { mkdir -p "\$1"; }
bm_put() { cat > "\$2"; }
bm_in() { shift; "\$@"; }
bm_keep() { :; }
RESUME=$W/resume; FAIL=0
. $W/hook.sh
EOF
HOME="$W/home" bash "$W/run.sh" > "$W/hook.log" 2>&1
F=$(ls -t "$D"/bmchk_immich_pg-*.sql.gz 2>/dev/null | head -n 1)
[[ -n "$F" && -s "$F" ]] && ok "the plugin's dump step made $(basename "$F") ($(du -h "$F" | cut -f1))" \
    || { bad "no dump"; tail -n 5 "$W/hook.log"; }
# restore into a FRESH database, the way the plugin's restore steps say (sed + psql ON_ERROR_STOP)
start_pg bmchk_immich_pg2 && ok "a fresh, empty Immich Postgres" || bad "second Postgres"
SEDX="s/SELECT pg_catalog.set_config('search_path', '', false);/SELECT pg_catalog.set_config('search_path', 'public, pg_catalog', true);/g"
grep -qF "$SEDX" "$W/restore.txt" && ok "the restore steps carry the search_path fix" || bad "restore steps changed"
gunzip --stdout "$F" | sed "$SEDX" | docker exec -i bmchk_immich_pg2 psql --dbname=postgres --username=postgres \
    -q > "$W/restore.log" 2>&1 && ok "the dump restored (the plugin's restore steps)" \
    || { bad "restore"; tail -n 5 "$W/restore.log"; }
N=$(docker exec bmchk_immich_pg2 psql -U postgres -d immich -tAc "SELECT count(*) FROM assets" 2>/dev/null)
[[ "$N" == 500 ]] && ok "all 500 rows are back" || bad "rows after restore: ${N:-none}"
# the app's OWN database restore (🗄 database restore, a stack's restore, the recovery kit): the same dump into a third
# fresh Postgres — it must finish clean (its error count proven against a real pg_dumpall dump) and bring the rows back
start_pg bmchk_immich_pg3 && ok "a third, empty Postgres" || bad "third Postgres"
HOME="$W/home" "$PY" - "$REPO" "$F" > "$W/appload.sh" <<'PYEOF'
import importlib.util, os, sys
repo, dump = sys.argv[1], sys.argv[2]
os.makedirs(os.environ["HOME"], exist_ok=True)
spec = importlib.util.spec_from_file_location("bm", f"{repo}/backupmanager.py"); bm = importlib.util.module_from_spec(spec)
sys.argv = ["x", "--bootstrapped"]; spec.loader.exec_module(bm)
print(bm.db_load_bash(["docker"], "bmchk_immich_pg3", "postgres", "postgres", dump))
PYEOF
bash "$W/appload.sh" > "$W/appload.log" 2>&1 && ok "the app's own database restore finished clean" \
    || { bad "the app's own database restore"; tail -n 8 "$W/appload.log"; }
N3=$(docker exec bmchk_immich_pg3 psql -U postgres -d immich -tAc "SELECT count(*) FROM assets" 2>/dev/null)
[[ "$N3" == 500 ]] && ok "all 500 rows are back (the app's restore)" || bad "rows after the app's restore: ${N3:-none}"
echo "=== $PASS passed, $FAIL failed ==="
exit $(( FAIL > 0 ))
