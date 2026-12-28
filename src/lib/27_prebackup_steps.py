# =========================================================================================
# --- PRE-BACKUP STEPS (database dumps…) and REPOSITORY CHECKS ---
# =========================================================================================
HOOKS_DIR = CONFIG_DIR / "hooks"


def job_stem(kind: str, job: dict) -> str:
    """Base name shared by a job's script, hook and check units."""
    if kind == "sync":
        return f"sync-{job['id']}"
    if kind == "restic":
        return f"restic-backup-{job['name']}"
    if kind == "backrest":
        return br_unit_base(job)
    return backup_unit_base(kind, job["name"])


def _root_hook(kind: str, job: dict) -> bool:
    """Steps that root runs must live in a root-owned file: a file your user can change would let anything running
    as you become root at the next run."""
    return kind == "backrest" or (kind == "sync" and job.get("trigger") == "cron-root")


def pre_hook_path(kind: str, job: dict) -> Path:
    if kind == "backrest":
        return BR_SECRET_DIR / f"{job['name']}.pre.sh"
    if _root_hook(kind, job):
        return ROOT_LIB_DIR / f"{job_stem(kind, job)}.pre.sh"
    return HOOKS_DIR / f"{job_stem(kind, job)}.pre.sh"


# Containers the steps stop. A job notes what to start again in NAME.resume (beside its steps), and while it runs, in
# NAME.held: "PID STARTED" of its run, then a line per container, the last one counts: stopping (asked to), held (it did
# stop), no (it didn't), off (it wasn't running, and no job's note says why). Two jobs may stop the same container: the one that ends first leaves it to the other. Root's jobs
# and your own never look at each other's notes (docs/DECISIONS.md: their locks stay apart) - there, a container that runs
# again too early is said.
RESUME_BASH = r"""bm_ct_notes() {   # bm_ct_notes FILE.resume resume|held → the other jobs' notes of that kind
    local d x
    for d in "${1%/*}" @@BR_DIR@@ @@NOTES_DIR@@ @@LIB_DIR@@; do
        [[ "$d" == "${1%/*}" || $EUID -eq 0 ]] || continue
        for x in "$d"/*."$2"; do [[ -f "$x" && "$x" != "${1%.resume}.$2" ]] && printf '%s\n' "$x"; done
    done
}
bm_ct_lock() {   # FILE.resume: one job at a time looks at a container and decides (2 minutes at most, then without it)
    local d="${1%/*}"
    [[ $EUID -eq 0 && -d @@BR_DIR@@ ]] && d=@@BR_DIR@@
    [[ -O "$d" ]] && command -v flock >/dev/null 2>&1 && ( umask 077; : >> "$d/.containers.lock" ) 2>/dev/null || return 0
    exec 206>>"$d/.containers.lock" && flock -w 120 206
    return 0
}
bm_ct_unlock() { exec 206>&-; }
bm_ct_since() { awk '{ sub(/.*\) /, ""); print $20 }' "/proc/$1/stat" 2>/dev/null; }   # when that process started
bm_ct_wanted() {   # FILE.resume CLI NAME → another job that's running needs it stopped still: its name
    local x p s how cli c on
    while IFS= LC_ALL=C read -r x; do
        on=""
        { read -r p s; while LC_ALL=C read -r how cli c; do [[ "$cli $c" == "$2 $3" ]] && on="$how"; done; } < "$x"
        [[ "$on" == held || "$on" == stopping ]] && [[ -n "$s" && "$(bm_ct_since "$p")" == "$s" ]] || continue
        x="${x##*/}"; printf '%s' "${x%.held}"; return 0
    done < <(bm_ct_notes "$1" held)
    return 1
}
bm_resume_containers() {   # start / unpause the containers the pre-steps stopped — also after a failure
    local f="$1" how cli c out st on by bad="" keep="" later="" seen=$'\n' held=""
    [[ -n "$f" ]] || return 0
    # (what this very run held, not what a run that was killed left behind)
    [[ "$(head -n 1 -- "${f%.resume}.held" 2>/dev/null)" == "$$ $(bm_ct_since $$)" ]] && held=$(tail -n +2 -- "${f%.resume}.held")
    rm -f -- "${f%.resume}.held"
    [[ -s "$f" || -n "$held" ]] || return 0
    while LC_ALL=C read -r how cli c; do
        # (a container once, however often it's noted: "unpause" from a run that was cut off, "start" from this one)
        out="$cli $c"; [[ "$how" == -c ]] && out="-c $out"
        [[ -n "$c" && "$seen" != *$'\n'"$out"$'\n'* ]] || continue
        seen+="$out"$'\n'
        if [[ "$how" == -c ]]; then   # (an undo step: what it says goes to the log — a failure must be seen)
            echo "$(date): undoing: $c"
            out=$("$cli" "$how" "$c" 2>&1) || { echo "$(date): WARNING: undoing failed: $c"; bad+="undoing a step failed: ${out:-$c}"$'\n'; }
            [[ -n "$out" ]] && echo "$out"
            continue
        fi
        bm_ct_lock "$f"
        on=$(awk -v w="$cli $c" '$2 " " $3 == w { o = $1 } END { print o }' <<<"$held")
        st=$("$cli" inspect -f '{{.State.Running}} {{.State.Paused}}' "$c" 2>/dev/null)
        # (cut off while "stop" waited: it finishes the stop all the same, a moment later — and then nobody started it)
        if [[ "$on" == stopping ]]; then
            for out in $(seq 1 "${BM_STOP_WAIT:-65}"); do
                [[ "$st" == "true false" ]] || break
                sleep 1; st=$("$cli" inspect -f '{{.State.Running}} {{.State.Paused}}' "$c" 2>/dev/null)
            done
        fi
        if [[ "$st" == "true false" ]]; then      # (nothing to do — a stop that failed was noted too)
            if [[ "$on" == held ]]; then
                echo "$(date): WARNING: container $c was running again before this ended (another job, an update tool, or by hand?)"
                bad+="container $c was running again before this ended (another job, an update tool, or by hand?): its files may have been copied while it wrote them"$'\n'
            fi
            bm_ct_unlock; continue
        fi
        if by=$(bm_ct_wanted "$f" "$cli" "$c"); then
            echo "$(date): container $c stays as it is: $by still needs it so, and starts it again when it ends"
            bm_ct_unlock; continue
        fi
        # (by how it is now: one that was paused is simply off after a restart. Podman calls a paused one "not running")
        case "$st" in *" true") how=unpause ;; "false false") how=start ;; esac
        echo "$(date): ${how/unpause/resum}ing container $c again"
        for out in 2 5 10 0; do "$cli" "$how" "$c" >/dev/null 2>&1 200>&- 204>&- 206>&- && { out=ok; break; }; [[ "$out" == 0 ]] || sleep "${BM_RESUME_WAIT:-$out}"; done
        bm_ct_unlock
        [[ "$out" == ok ]] && continue
        if "$cli" ps -q >/dev/null 2>&1 && ! "$cli" inspect "$c" >/dev/null 2>&1; then      # (trying again would say so for ever)
            echo "$(date): WARNING: container $c isn't there any more — not started again"; bad+="container $c was stopped for this, and isn't there any more: start its app by hand"$'\n'
            continue
        fi
        later+="$how $cli $c"$'\n'      # (tried once more after the others: one may need another one up first)
    done < <(tac -- "$f" 2>/dev/null)   # (the last one stopped first: one that runs inside another's network — traefik in gerbil's
                                        # — was stopped before it, and can only start after it, 2026-12-21)
    while LC_ALL=C read -r how cli c; do
        [[ -n "$c" ]] || continue
        bm_ct_lock "$f"
        st=$("$cli" inspect -f '{{.State.Running}} {{.State.Paused}}' "$c" 2>/dev/null)
        if [[ "$st" != "true false" ]]; then
            for out in 2 5 0; do "$cli" "$how" "$c" >/dev/null 2>&1 200>&- 204>&- 206>&- && { out=ok; break; }; [[ "$out" == 0 ]] || sleep "${BM_RESUME_WAIT:-$out}"; done
        else out=ok; fi
        bm_ct_unlock
        if [[ "$out" == ok ]]; then echo "$(date): ${how/unpause/resum}ed container $c again (after the others)"; continue; fi
        echo "$(date): WARNING: couldn't $how container $c — start it by hand"; bad+="container $c is still down: $cli $how $c (the next run tries again)"$'\n'
        keep="$how $cli $c"$'\n'"$keep"      # (kept in the order they were stopped: the next run starts them from the end too)
    done <<<"$later"
    while LC_ALL=C read -r how cli c; do      # (found stopped, so nothing was noted: one of root's jobs may have stopped it, or one of yours)
        [[ "$how" == off && "$("$cli" inspect -f '{{.State.Running}} {{.State.Paused}}' "$c" 2>/dev/null)" == "true false" ]] || continue
        echo "$(date): WARNING: container $c wasn't running when this began, and was started before it ended"
        bad+="container $c wasn't running when this began, and was started before it ended: its files may have been copied while it wrote them"$'\n'
    done <<<"$held"
    # (what didn't start stays noted: the next run tries again, and the Setup Doctor and the daily health check say it)
    if [[ -n "$keep" ]]; then printf '%s' "$keep" > "$f.new" && mv -f -- "$f.new" "$f"; else rm -f -- "$f"; fi
    # (it runs as the job ends, after its result went out: an app that stayed down, or a virtual machine left on its backup
    # snapshot, was one line in a log)
    if [[ -n "$bad" ]]; then
        if declare -F notify_discord >/dev/null; then notify_discord "⚠️ Not back as it was after the backup" 15105570 "$bad" >/dev/null 2>&1
        elif declare -F send_sync_warning >/dev/null; then send_sync_warning "Not back as it was after the sync" "$bad" >/dev/null 2>&1; fi
    fi
    return 0
}
""".replace("@@BR_DIR@@", shlex.quote(str(BR_SECRET_DIR))).replace("@@LIB_DIR@@", shlex.quote(str(ROOT_LIB_DIR))) \
    .replace("@@NOTES_DIR@@", shlex.quote(str(BR_NOTES_DIR)))


HOLD_BASH = r"""bm_hold() {   # bm_hold CLI NAME stop|pause [OPTIONS of stop]: a container stands still until the job ends
    local cli="$1" c="$2" how="$3" st x h n d by="" back=start doing=stopping
    shift 3
    [[ "$how" == pause ]] && back=unpause doing=pausing
    bm_ct_lock "$RESUME"
    # (no answer isn't "not running": its files were copied while it wrote them, and the run said ✅)
    if ! st=$("$cli" inspect -f '{{.State.Running}} {{.State.Paused}}' "$c" 2>&1); then
        echo "    FAILED: couldn't ask $cli about $c: $st"; FAIL=1
    elif [[ "$st" == "true false" ]]; then
        echo "$(date): $doing container $c for a consistent copy"
        # (noted BEFORE: ended while "stop" waits, Docker finishes the stop all the same — and nobody knew to start it)
        echo "$back $cli $c" >> "$RESUME"; echo "stopping $cli $c" >> "$HELD"
        bm_ct_unlock
        if "$cli" "$how" "$@" "$c" >/dev/null; then echo "held $cli $c" >> "$HELD"
        else echo "    FAILED: couldn't $how $c"; echo "no $cli $c" >> "$HELD"; FAIL=1; fi
    else
        # (stopped by another job, or by a run of this one that was cut off: it's started again by the last one that needs it so)
        while IFS= LC_ALL=C read -r x; do
            while LC_ALL=C read -r h n d; do [[ "$h" != -c && "$n $d" == "$cli $c" ]] && by="$x" back="$h"; done < "$x"
        done < <(bm_ct_notes "$RESUME" resume; [[ -f "$RESUME" ]] && printf '%s\n' "$RESUME")
        if [[ -n "$by" ]]; then
            by="${by##*/}"
            echo "$(date): container $c was stopped for a backup already (${by%.resume}) — it stays so until this one is done too"
            echo "$back $cli $c" >> "$RESUME"; echo "held $cli $c" >> "$HELD"
        else echo "$(date): container $c isn't running — left as it is"; echo "off $cli $c" >> "$HELD"; fi
    fi
    bm_ct_unlock
}
"""


def _forget_note(f: Path, lines: list[str]) -> None:
    """Everything on this note runs again (started by hand): it goes. Kept, it would call a container you stop yourself months
    later "couldn't be started", for ever when its job was deleted or moved to root - and that job would start it."""
    import fcntl
    if any(x.startswith("-c ") for x in lines):
        return                                             # (undo steps of a virtual machine: its next run does them)
    with contextlib.suppress(OSError), open(f.parent / ".containers.lock", "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)     # (bm_hold writes its notes under this lock: never one of a run that began now)
        if not f.with_suffix(".held").exists() and f.read_text(errors="replace").splitlines() == lines:
            f.unlink()


def left_stopped() -> list[dict]:
    """Containers a job stopped for its backup and couldn't start again, that are still down while that job isn't running:
    [{"job", "name", "cmd", "asked": whether docker / podman could be asked}]. Your own jobs' notes, and those of root's syncs (its plans' folder is root's alone)."""
    out = []
    for f in [x for d in (HOOKS_DIR, ROOT_LIB_DIR) for x in sorted(Path(d).glob("*.resume"))]:
        try:
            lines = f.read_text(errors="replace").splitlines()
            hook = f.with_suffix(".pre.sh")
            if time.time() - f.stat().st_mtime < 86400 and hook.exists() and "bm_hold" not in hook.read_text(errors="replace"):
                continue                                   # (written by an older version, which doesn't say whether its run goes on)
        except OSError:
            continue
        with contextlib.suppress(OSError, ValueError, IndexError):
            pid, since = f.with_suffix(".held").read_text().splitlines()[0].split()
            if Path(f"/proc/{int(pid)}/stat").read_text().rsplit(") ", 1)[1].split()[19] == since:
                continue                                   # (its run is going on)
        still = False
        # (in the order to start them: the last one stopped first, as the job does — not by name)
        for how, cli, name in dict.fromkeys(tuple(x.split(None, 2)) for x in reversed(lines)
                                            if len(x.split(None, 2)) == 3 and x.split()[1] in ("docker", "podman")):
            pre = ["sudo", "-n"] if f.parent == Path(ROOT_LIB_DIR) else []
            rc, st = _run_quiet(pre + [cli, "inspect", "-f", "{{.State.Running}} {{.State.Paused}}", name], timeout=15)
            if (rc == 0 and st.strip() == "true false") or (rc != 0 and "no such" in st.lower()):
                continue                                   # (it runs again, or there's nothing left to start)
            still = True
            if rc == 0:                                    # (by how it is now, as the job does it: paused then, off since a restart)
                how = "unpause" if st.strip().endswith(" true") else "start"
            out.append({"job": f.stem, "name": name, "cmd": shlex.join((["sudo"] if pre else []) + [cli, how, name]), "asked": rc == 0})
        if not still and f.parent == HOOKS_DIR:
            _forget_note(f, lines)
    return sorted(out, key=lambda x: x["job"])     # (stable: each job's in the order to start them)


def pre_hook_bash(hook: str, notes_dir: str = "") -> str:
    """The lines a backup script runs before backing up (only does something if the hook file exists). NOTES_DIR: where
    the run's notes go (containers to start again, "after" actions) when not beside the steps; notes an older version left
    there are moved over first, so what a run that was cut off stopped is still started again."""
    limits = hook[:-len(".pre.sh")] + ".limits.sh" if hook.endswith(".pre.sh") else hook + ".limits.sh"
    resume = RESUME_BASH.replace('echo "', 'echo >>"${RUN_LOG:-/dev/stderr}" "')
    if notes_dir:
        stem = os.path.basename(hook)[:-len(".pre.sh")] if hook.endswith(".pre.sh") else os.path.basename(hook)
        notes = f"""RESUME_F={shlex.quote(notes_dir + "/" + stem + ".resume")}
if mkdir -p -m 700 -- "${{RESUME_F%/*}}" 2>/dev/null; then
    for _x in resume held after vm-commit.sh; do
        if [[ -e "${{PRE_HOOK%.pre.sh}}.$_x" && ! -e "${{RESUME_F%.resume}}.$_x" ]]; then mv -f -- "${{PRE_HOOK%.pre.sh}}.$_x" "${{RESUME_F%.resume}}.$_x"; fi
    done
else RESUME_F="${{PRE_HOOK%.pre.sh}}.resume"; fi     # (no folder for them: beside the steps, as before)
export BM_RESUME_FILE="$RESUME_F" BM_AFTER_FILE="${{RESUME_F%.resume}}.after\""""
    else:
        notes = 'RESUME_F="${PRE_HOOK%.pre.sh}.resume"; unset BM_RESUME_FILE BM_AFTER_FILE'
    return f"""# Steps that run before the backup (database dumps…) — backupmanager: ≡ Actions → Pre-backup Steps.
PRE_HOOK="{hook}"
{notes}
# Containers a step stopped for a consistent copy are started again when this script ends, however it ends.
{resume}_bm_prev_exit() {{ _BM_PREV_EXIT=$1; }}
_BM_PREV_EXIT=""; _BM_T="$(trap -p EXIT)"; [[ -n "$_BM_T" ]] && eval "_bm_prev_exit ${{_BM_T#trap -- }}"
trap 'bm_resume_containers "$RESUME_F"; if [[ -s "${{RESUME_F%.resume}}.after" ]]; then bash "${{RESUME_F%.resume}}.after" >>"${{RUN_LOG:-/dev/null}}" 2>&1; rm -f "${{RESUME_F%.resume}}.after"; fi; [[ -n "$_BM_PREV_EXIT" ]] && eval "$_BM_PREV_EXIT"' EXIT
[[ -z "$(trap -p TERM)" ]] && trap 'exit 143' TERM
[[ -z "$(trap -p INT)" ]] && trap 'exit 130' INT
# (after the lines above: a run these conditions skip still starts again what a killed one left stopped)
# Speed limits & run conditions — backupmanager: ≡ Actions → Limits & Conditions.
LIMITS="{limits}"
if [[ -f "$LIMITS" ]]; then . "$LIMITS"; fi
if [[ -x "$PRE_HOOK" ]]; then
    log_line "Running pre-backup steps…"
    if ! BM_JOB_PID=$$ "$PRE_HOOK" >>"$RUN_LOG" 2>&1 200>&-; then      # (200: this job's lock - a program a step leaves running kept it)
        if [[ -f "${{PRE_HOOK%.sh}}.strict" ]]; then
            log_line "ABORTED: a pre-backup step failed (see the log)."
            notify_discord "🛑 Backup Aborted (pre-backup step failed)" 15158332 "$(tail -n 8 "$RUN_LOG")"
            exit 1
        fi
        log_line "WARNING: a pre-backup step failed — backing up anyway."
        notify_discord "⚠️ Pre-backup step failed" 15105570 "$(tail -n 8 "$RUN_LOG")"
        BM_PRESTEP_WARN="a before-backup step failed (a database dump?) - this backup may not hold what it makes"
    fi
fi
"""


def container_cli_plain() -> str:
    """docker or podman, usable without sudo (what a user timer can run)."""
    for tool in ("docker", "podman"):
        if shutil.which(tool) and _run_quiet([tool, "ps", "-q"], timeout=15)[0] == 0:
            return tool
    return ""


def list_db_containers(cli: list[str]) -> list[dict] | None:
    """The database containers that run now. None: couldn't be asked (never "there are none")."""
    rc, out = _run_quiet(cli + ["ps", "--format", "{{.Names}}\t{{.Image}}"], timeout=20)
    if rc != 0:
        return None
    found = []
    for line in out.splitlines():
        f = line.split("\t")
        if len(f) < 2:
            continue
        img = f[1].lower()
        kind = "postgres" if any(k in img for k in ("postgres", "pgvecto", "postgis", "timescale")) else \
            "mysql" if any(k in img for k in ("mysql", "mariadb", "percona")) else ""
        if kind:
            found.append({"name": f[0], "image": f[1], "kind": kind})
    return found


# --- find the databases that belong to a job: running DB containers + compose / .env files in its folders ---
COMPOSE_NAMES = ("docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml")
DB_USER_KEYS = {"postgres": ("POSTGRES_USER", "DB_USERNAME", "DB_USER", "POSTGRES_USERNAME", "PGUSER"),
                "mysql": ("MYSQL_USER", "MARIADB_USER", "DB_USERNAME", "DB_USER")}


def _read_env_file(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        for line in path.read_text(errors="replace").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip().removeprefix("export ").strip()
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
                v = v[1:-1]
            else:
                v = v.split(" #")[0].strip()
            out[k] = v
    except OSError:
        pass
    return out


def _resolve_vars(val: str, env: dict[str, str]) -> str:
    def sub(m):
        name, default = m.group(1), m.group(3) or ""
        return env.get(name) or default
    return re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(:?-([^}]*))?\}", sub, val).strip("'\" ")


def compose_db_settings(folder: Path) -> dict:
    """A compose project folder: its .env plus the environment: lines in its compose file, with ${VARS}
    filled in from the .env. Returns {"env": {...}, "compose": path|None, "images": [...], "names": [...]}"""
    env = _read_env_file(folder / ".env")
    comp = next((folder / n for n in COMPOSE_NAMES if (folder / n).is_file()), None)
    merged = dict(env)
    images, names = [], []
    if comp:
        try:
            text = comp.read_text(errors="replace")
        except OSError:
            text = ""
        for m in re.finditer(r"^\s*-?\s*([A-Z][A-Z0-9_]*)\s*[:=]\s*(.+?)\s*$", text, re.M):
            merged.setdefault(m.group(1), _resolve_vars(m.group(2), env))
        images = [_resolve_vars(x, env) for x in re.findall(r"^\s*image:\s*(\S+)", text, re.M)]
        names = [_resolve_vars(x, env) for x in re.findall(r"^\s*container_name:\s*(\S+)", text, re.M)]
    return {"env": merged, "compose": str(comp) if comp else None, "images": images, "names": names}


def _find_compose_dirs(roots: list[str], depth: int = 3, max_dirs: int = 4000) -> list[Path]:
    found, seen = [], 0
    for root in roots:
        base = len(Path(root).parts)
        for dp, dns, fns in os.walk(root):
            seen += 1
            if seen > max_dirs:
                return found
            if any(n in fns for n in COMPOSE_NAMES) or ".env" in fns:
                found.append(Path(dp))
            if len(Path(dp).parts) - base >= depth:
                dns[:] = []
            else:
                dns[:] = [d for d in dns if not d.startswith(".") and d not in ("node_modules", "library", "upload",
                                                                                 "thumbs", "encoded-video")]
    return found


def _inside(path: str, folder: str) -> bool:
    """Is path the folder itself or inside it? Written-as paths (no links followed); a trailing / doesn't matter,
    "/" holds everything, an empty path or folder holds nothing. The one copy every page uses (the namespace is
    shared: a second def of the same name silently replaced this one everywhere until 2026-12-15)."""
    if not path or not folder:
        return False
    path, folder = path.rstrip("/") or "/", folder.rstrip("/") or "/"
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def job_excluded_dirs(kind: str, job: dict) -> list[str]:
    """A job's excludes that are plain folders (no wildcards), as paths on this computer."""
    ex = excl_list(job.get("excludes") or [])
    out = []
    for e in ex:
        if not e.startswith("/") or any(ch in e for ch in "*?["):
            continue
        if kind == "backrest":
            e = br_real_path(e, job.get("maps", [])) or e     # Backrest excludes use the container's paths
        out.append(e.rstrip("/"))
    return out


def _data_mounts(info: dict) -> list[str]:
    """The folders a container keeps data in (bind mounts and volumes that are directories, not single files)."""
    return [m["Source"] for m in info.get("Mounts") or []
            if m.get("Source") and not m["Source"].startswith(("/var/run", "/run", "/etc/localtime"))
            and os.path.isdir(m["Source"])]


def detect_databases(folders: list[str], excludes: list[str] | None = None) -> dict:
    """Database containers related to a job's folders, with the user name to dump as. Each one says how it's
    linked ("link"): "data" — its own database files are in the backup; "app" — other data of the same app
    (compose project) is; "config" — only its compose / .env files are; "" — not linked. Only "data" and "app"
    count as related: a backup of compose files alone doesn't hold the database, so it doesn't need a dump.
    Returns {"dbs": [...], "stopped": [...], "notes": [...], "silent": docker / podman didn't answer, so "dbs" may lack some}."""
    cli = _container_cli()
    res: dict = {"dbs": [], "stopped": [], "notes": [], "silent": not cli and bool(shutil.which("docker") or shutil.which("podman"))}
    folders = [f.rstrip("/") for f in folders if f]
    excludes = [e.rstrip("/") for e in excludes or [] if e]

    def in_backup(p: str) -> bool:
        return any(_inside(p, f) for f in folders) and not any(_inside(p, e) for e in excludes)
    compose_dirs = _find_compose_dirs(folders)
    by_dir = {str(d): compose_db_settings(d) for d in compose_dirs}
    if not cli:
        res["notes"].append("Docker / Podman isn't available (or not without a password), so running databases "
                            "can't be listed.")
    running = list_db_containers(cli) if cli else []
    if running is None:
        running, res["silent"] = [], True
        res["notes"].append(f"⚠️ {cli[-1]} didn't answer, so running databases can't be listed now. Try again in a moment.")
    infos: dict[str, dict] = {}
    if running:   # every running container: an app's other containers tell whether its data is backed up
        rc, allnames = _run_quiet(cli + ["ps", "--format", "{{.Names}}"], timeout=20)
        names_all = [n for n in allnames.split() if n] if rc == 0 else []
        rc, js = _run_quiet(cli + ["inspect"] + (names_all or [c["name"] for c in running]), timeout=30)
        try:      # (one that ended since: an error line along with the others' details)
            for i in json.JSONDecoder().raw_decode(js, js.index("["))[0]:
                infos[(i.get("Name") or "").lstrip("/")] = i
        except ValueError:
            pass
        if silent := [c["name"] for c in running if c["name"] not in infos]:
            res["silent"] = True
            res["notes"].append(f"⚠️ Couldn't ask {cli[-1]} where {', '.join(silent)} keeps its data: whether it belongs to this job isn't known.")
    app_data: dict[str, list[str]] = {}   # compose project → its data folders that are in this backup
    for i in infos.values():
        proj = ((i.get("Config") or {}).get("Labels") or {}).get("com.docker.compose.project", "")
        if proj:
            app_data.setdefault(proj, []).extend(m for m in _data_mounts(i) if in_backup(m))
    for c in running:
        info = infos.get(c["name"], {})
        labels = (info.get("Config") or {}).get("Labels") or {}
        cenv = dict(e.split("=", 1) for e in (info.get("Config") or {}).get("Env") or [] if "=" in e)
        wd = labels.get("com.docker.compose.project.working_dir", "")
        project = labels.get("com.docker.compose.project", "")
        cfg_why, cdir = "", ""
        if wd and any(_inside(wd, f) for f in folders):
            cfg_why, cdir = f"compose project in {wd}", wd
        for d in by_dir:   # a folder named after the container or its compose project
            if not cfg_why and Path(d).name.lower() in {c["name"].lower(), project.lower()} | \
                    {c["name"].lower().split("_")[0], c["name"].lower().split("-")[0]}:
                cfg_why, cdir = f"folder {d}", d
            if not cfg_why and c["name"] in by_dir[d]["names"]:
                cfg_why, cdir = f"container_name in {by_dir[d]['compose']}", d
        live = [m for m in _data_mounts(info) if in_backup(m)]
        others = [m for m in app_data.get(project, []) if m not in live] if project else []
        if live:
            link, why = "data", f"its database files are in this backup ({live[0]})"
        elif others:
            link, why = "app", f"the rest of {project}'s data is in this backup ({others[0]})"
        elif cfg_why:
            link, why = "config", f"only its compose / .env files are in this backup ({cfg_why}), not its data"
        else:
            link, why = "", ""
        # who to dump as: the container's own environment first, then the project's compose / .env files
        settings = by_dir.get(cdir or wd, {}).get("env", {}) if (cdir or wd) else {}
        if not settings and wd and Path(wd).is_dir():
            settings = compose_db_settings(Path(wd))["env"]
        user, src = "", ""
        for k in ("POSTGRES_USER",) if c["kind"] == "postgres" else ("MYSQL_USER", "MARIADB_USER"):
            if cenv.get(k):
                user, src = cenv[k], f"container setting {k}"
                break
        if c["kind"] == "mysql" and (cenv.get("MYSQL_ROOT_PASSWORD") or cenv.get("MARIADB_ROOT_PASSWORD")):
            user, src = "root", "root password is set in the container"
        if not user:
            for k in DB_USER_KEYS[c["kind"]]:
                if settings.get(k):
                    user, src = settings[k], f"{k} in the compose / .env files"
                    break
        if not user:
            user, src = ("postgres", "default") if c["kind"] == "postgres" else ("root", "default")
        res["dbs"].append({"name": c["name"], "image": c["image"], "kind": c["kind"], "user": user, "user_from": src,
                           "related": link in ("data", "app"), "link": link, "why": why, "compose_dir": cdir or wd,
                           "live_data": live})
    names = {c["name"] for c in running}
    for d, st in by_dir.items():
        for img in st["images"]:
            low = img.lower()
            if any(k in low for k in ("postgres", "pgvecto", "postgis", "timescale", "mysql", "mariadb")):
                cn = next((n for n in st["names"] if n not in names), "")
                if not any(_inside(r["compose_dir"], d) or r["compose_dir"] == d for r in res["dbs"]):
                    res["stopped"].append(f"{d}: {img}{(' (' + cn + ')') if cn else ''}")
    # (a stopped one only means its compose file is in the backup — it says nothing about its data)
    return res


def presteps_summary(steps: list[dict], strict: bool = False) -> str:
    if not steps:
        return "[dim]Nothing runs before the backup.[/dim]"
    dbs = [st["container"] for st in steps if st["type"] in ("postgres", "mysql")]
    held = [c for st in steps if st["type"] == "quiesce" for c in st.get("containers") or []]
    cmds = len([st for st in steps if st["type"] == "command"])
    dbs += [st.get("container") or Path(st.get("path", "")).name for st in steps
            if st["type"] in ("sqlite", "mongodb", "redis")]
    wake = [st["host"] for st in steps if st["type"] == "wake"]
    parts = ([f"wakes {', '.join(wake)}"] if wake else []) + \
        ([f"dumps {', '.join(dbs)}"] if dbs else []) + ([f"{cmds} command(s)"] if cmds else []) + \
        ([f"stops {', '.join(held)} until it's done"] if held else [])
    return "✅ Before each backup: " + "; ".join(parts) + (" (skips the backup if one fails)" if strict else "")


PRESTEP_WRITE_BASH = "BM_FLUSH_SH=" + shlex.quote(FLUSH_FILE_SH) + r"""
# Dump folders: when root runs these steps (Backrest plans, root-scheduled syncs), everything in a folder that isn't
# root's is done as that folder's owner — a link put there can never aim root's writes or deletes at another file.
bm_in() {   # bm_in DIR CMD…
    local D="$1" U R; shift
    U=$(stat -L -c %u:%g -- "$D" 2>/dev/null) || return 1
    R=$(realpath -e -- "$D" 2>/dev/null) || return 1
    local N; N=$(printf '%s' "$D" | tr -s /); [[ "$N" != / ]] && N="${N%/}"   # (/x/ or //x: the same folder)
    if [[ $EUID -eq 0 && "$R" != "$N" && "${U%%:*}" == 0 ]]; then
        # through a link into a folder root owns: whoever made the link could aim root's writes there
        echo "    $D leads (through a link) into $R, a folder root owns — not written as root; give the real path"
        return 1
    fi
    if [[ $EUID -ne 0 ]]; then "$@"
    elif [[ "${U%%:*}" != 0 ]]; then
        command -v setpriv >/dev/null 2>&1 || { echo "    setpriv is missing: not writing into $D"; return 1; }
        setpriv --reuid="${U%%:*}" --regid="${U##*:}" --clear-groups -- "$@"
    elif [[ -n "$(find -L "$D" -maxdepth 0 -perm /022 2>/dev/null)" ]]; then
        echo "    others may write in $D: root won't write there — make it root's alone, or use another folder"; return 1
    else "$@"; fi
}
# (written out, then renamed, and the name written out too, before an older dump goes: a power cut left the newest one empty)
bm_put() { bm_in "$1" sh -c 'umask 077; cat > "$1" || exit 1; '"$BM_FLUSH_SH" sh "$2"; }   # bm_put DIR FILE < data
bm_name() { bm_in "$1" sh -c 'mv -f -- "$1" "$2" || exit 1; set -- "${2%/*}/"; '"$BM_FLUSH_SH" sh "$2" "$3"; }   # bm_name DIR TEMP FILE
bm_mkdir() {   # made as the owner of the nearest folder above it that exists
    [[ -d "$1" ]] && return 0
    local P="${1%/*}"
    while [[ -n "$P" && ! -d "$P" ]]; do P="${P%/*}"; done
    bm_in "${P:-/}" mkdir -p -- "$1"
}
bm_keep() {   # bm_keep DIR PREFIX SUFFIX N: only the newest N dumps stay — this one's only (PREFIX<date>SUFFIX:
    # never another container's db-old-… for db-, never a before-restore safety copy)
    bm_in "$1" sh -c 'ls -1t -- "$1/$2"[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]_[0-9][0-9][0-9][0-9][0-9][0-9]"$3" 2>/dev/null | while IFS= LC_ALL=C read -r f; do n=${f##*/}; n=${n#"$2"}; n=${n%"$3"}; [ "$n" \> "$5" ] || printf "%s\n" "$f"; done | tail -n +"$4" | while IFS= LC_ALL=C read -r f; do rm -f -- "$f"; done' sh "$1" "$2" "$3" "$(( $4 + 1 ))" "$(date +%Y-%m-%d_%H%M%S)"     # (ones dated later than now, from a wrong clock, stay out of the count:
    # they took every place, and each new dump went in the run that made it)
}"""


def sqlite_dump_name(path: str) -> str:
    """The name a SQLite database's dumps start with: its file name plus a short fingerprint of where it is —
    two apps' db.sqlite3 never share one set of dumps (each one's "keep the newest N" would delete the other's)."""
    import hashlib
    p = os.path.abspath(os.path.expanduser(path or "db"))
    return f"{Path(p).stem}.{hashlib.sha256(p.encode()).hexdigest()[:6]}"


def pre_hook_script(steps: list[dict], cli: str, root: bool = False) -> str:
    """Bash for a job's pre-backup steps. Each dump goes to <name>-<date>.sql.gz in its folder (written to a
    .part file first), and only the newest N are kept. root: root will run it."""
    q = shlex.quote
    lines = ["#!/usr/bin/env bash", "# Pre-backup steps — generated by backupmanager; edit them there.",
             "set -o pipefail", "FAIL=0", PRESTEP_WRITE_BASH, ""]
    quiesce = [st for st in steps if st["type"] in ("quiesce", "vm")]
    if quiesce:   # the backup script starts them again when it ends (bm_resume_containers)
        # (▶ a test has notes of its own: run while the job itself runs, it started that job's containers)
        lines += ['RESUME="${BM_RESUME_FILE:-${0%.pre.sh}.resume}"; JOBPID="${BM_JOB_PID:-$PPID}"',
                  '[[ -n "${BM_PRESTEP_TEST:-}" ]] && { RESUME="${RESUME%.resume}.test.resume"; JOBPID=$$; }',
                  'HELD="${RESUME%.resume}.held"', RESUME_BASH + (HOLD_BASH if any(st["type"] == "quiesce" for st in quiesce) else "")]
        if any(st["type"] == "quiesce" for st in quiesce):
            lines += ['printf \'%s %s\\n\' "$JOBPID" "$(bm_ct_since "$JOBPID")" > "$HELD"', ""]
    # containers and VMs are stopped / frozen last, so database dumps still find them running
    ordered = [x for x in steps if x["type"] == "wake"] + \
        [x for x in steps if x["type"] not in ("quiesce", "wake", "vm")] + \
        [x for x in steps if x["type"] == "quiesce"] + [x for x in steps if x["type"] == "vm"]
    for st in ordered:
        i = next(n for n, x in enumerate(steps, 1) if x is st)      # (its number in the list you see: the order here is another)
        # (a step may say which runs its container — Immich under podman on a computer that has docker too)
        scli = st["cli"] if st.get("cli") in ("docker", "podman") else (cli or "docker")
        lines.append(f"# step {i}: " + re.sub(r"[\x00-\x1f\x7f]", " ", str(st.get('label', st['type']))))
        if st["type"] in ("postgres", "mysql"):
            c = st["container"]
            out = st["folder"]
            keep = max(1, int(st.get("keep", 3)))
            prefix = re.sub(r"[^A-Za-z0-9_.-]", "_", c)
            if st["type"] == "postgres":
                dump = f"{scli} exec {q(c)} pg_dumpall --clean --if-exists --username={q(st.get('user') or 'postgres')}"
            else:
                u = st.get("user") or "root"
                if u == "root":
                    inner = ('D=$(command -v mariadb-dump || command -v mysqldump); '
                             # (the password through MYSQL_PWD: never on the command line, where `ps` shows it)
                             'MYSQL_PWD="${MYSQL_ROOT_PASSWORD:-$MARIADB_ROOT_PASSWORD}" exec "$D" --no-tablespaces --all-databases '
                             '--single-transaction --routines --events -uroot')
                else:   # an app user can only dump its own database
                    inner = ('D=$(command -v mariadb-dump || command -v mysqldump); '
                             'MYSQL_PWD="${MYSQL_PASSWORD:-$MARIADB_PASSWORD}" '
                             f'exec "$D" --no-tablespaces --single-transaction --routines -u{shlex.quote(u)} '
                             '--databases "${MYSQL_DATABASE:-$MARIADB_DATABASE}"')
                dump = f"{scli} exec {q(c)} sh -c " + q(inner)
            lines += [
                f"OUT={q(out)}; bm_mkdir \"$OUT\"",
                # (a dump a killed run left half-written — it can be gigabytes, and its name never matches the
                # "keep the newest N" rule: gone after a day)
                f"bm_in \"$OUT\" find \"$OUT\" -maxdepth 1 -name {q(prefix + '-*.part')} -type f -mmin +1440 -delete 2>/dev/null",
                f"F=\"$OUT/{prefix}-$(date +%Y-%m-%d_%H%M%S).sql.gz\"",
                f"echo \"$(date): dumping {st['type']} in container {_bash_dq(c)} → $F\"",
                f"if {dump} | gzip | bm_put \"$OUT\" \"$F.part\" && [ -s \"$F.part\" ] && bm_name \"$OUT\" \"$F.part\" \"$F\"; then",
                "    echo \"    ok ($(du -h \"$F\" | cut -f1))\"",
                f"    bm_keep \"$OUT\" {q(prefix + '-')} .sql.gz {keep}",
                "else",
                f"    bm_in \"$OUT\" rm -f -- \"$F.part\"; echo \"    FAILED: database dump of {_bash_dq(c)}\"; FAIL=1",
                "fi", ""]
        elif st["type"] == "quiesce":
            how = "pause" if st.get("mode") == "pause" else "stop"
            for c in st.get("containers") or []:
                lines += [f"# {'pausing' if how == 'pause' else 'stopping'} container {re.sub(r'[^A-Za-z0-9_.-]', '_', c)}",
                          f"bm_hold {scli} {q(c)} {how}{' -t 60' if how == 'stop' else ''}"]
            lines.append("")
        elif st["type"] in ("sqlite", "mongodb", "redis"):
            keep = max(1, int(st.get("keep", 3)))
            out = st["folder"]
            name = re.sub(r"[^A-Za-z0-9_.-]", "_", st.get("container") or sqlite_dump_name(st.get("path", "db")))
            ext = {"sqlite": "sqlite.gz", "mongodb": "mongo.archive.gz", "redis": "rdb.gz"}[st["type"]]
            c_cli = scli
            # (working copies go to a private temporary folder; only the finished dump goes into the folder)
            if st["type"] == "sqlite":   # a consistent copy while the program keeps using the database
                # read as the owner of the database's folder (as root, its -wal / -shm side files can't be aimed
                # elsewhere by a link, and root never reads a file through a link someone put there)
                copy = ("T=$(mktemp -d) || exit 1; timeout 600 python3 -I -c 'import sqlite3,sys,urllib.parse as u; "
                        # (never made anew: a database that was gone became an empty one, dumped as \"ok\" — and those pushed the
                        # good dumps out. And ten minutes at most: one its program keeps locked was waited for for ever)
                        "s=sqlite3.connect(\"file:\"+u.quote(sys.argv[1])+\"?mode=rw\",uri=True); "
                        "n=s.execute(\"select count(*) from sqlite_master\").fetchone()[0]; "
                        "n or sys.exit(\"the database has nothing in it - not dumped\"); "
                        "d=sqlite3.connect(sys.argv[2]); s.backup(d); d.close()' \"$1\" \"$T/db\" && gzip -c \"$T/db\"; "
                        "R=$?; [ $R = 124 ] && echo \"    its program keeps it locked: given up after 10 minutes\" >&2;  rm -rf -- \"$T\"; exit $R")
                make = (f"bm_in {q(os.path.dirname(st['path']) or '/')} sh -c {q(copy)} sh {q(st['path'])} | "
                        f"bm_put \"$OUT\" \"$F.part\"")
            elif st["type"] == "mongodb":
                # the password through a file inside the container (newer tools: --config), so it isn't on the
                # dump's command line for the whole dump (`ps` on this computer shows a container's processes too)
                mongo = ('f=""; if [ -n "$MONGO_INITDB_ROOT_USERNAME" ] && mongodump --help 2>&1 | grep -q -e --config; then '
                         'f=$(mktemp) && chmod 600 "$f" && printf "password: \\"%s\\"\\n" '
                         '"$(printf %s "$MONGO_INITDB_ROOT_PASSWORD" | sed \'s/[\\\\"]/\\\\&/g\')" > "$f" || f=""; fi; '
                         'if [ -n "$f" ]; then mongodump --archive --gzip --username="$MONGO_INITDB_ROOT_USERNAME" '
                         '--config="$f" --authenticationDatabase=admin; r=$?; rm -f "$f"; exit $r; fi; '
                         'if [ -n "$MONGO_INITDB_ROOT_USERNAME" ]; then echo "This mongodump is too old to take its password '
                         'from a file (--config, tools 100.3+); it would have to be on the command line, where every '
                         'account on this computer can read it. Update the MongoDB tools in the image." >&2; exit 1; fi; '
                         'exec mongodump --archive --gzip')
                make = f"{c_cli} exec {q(st['container'])} sh -c {q(mongo)} | bm_put \"$OUT\" \"$F.part\""
            else:
                # (redis-cli ends "fine" also when Redis refuses — no password given: the old dump.rdb went in as today's)
                redis_save = (f"RA=$({c_cli} exec {q(st['container'])} sh -c " + q(
                    'export REDISCLI_AUTH="${REDISCLI_AUTH:-${REDIS_PASSWORD:-$REDIS_PASS}}"; [ -n "$REDISCLI_AUTH" ] || unset REDISCLI_AUTH; '
                    'exec redis-cli SAVE') + " 2>&1) && { [[ \"$RA\" == *OK ]] || { echo \"    Redis didn't save: $RA\"; false; }; }")
                make = (f"T=$(mktemp -d) && {redis_save} && "
                        f"{c_cli} cp {q(st['container'] + ':' + st.get('rdb', '/data/dump.rdb'))} \"$T/rdb\" && "
                        f"gzip -c \"$T/rdb\" | bm_put \"$OUT\" \"$F.part\"; R=$?; rm -rf -- \"${{T:?}}\"; [ $R = 0 ]")
            lines += [
                f"OUT={q(out)}; bm_mkdir \"$OUT\"",
                # (a dump a killed run left half-written — it can be gigabytes, and its name never matches the
                # "keep the newest N" rule: gone after a day)
                f"bm_in \"$OUT\" find \"$OUT\" -maxdepth 1 -name {q(name + '-*.part')} -type f -mmin +1440 -delete 2>/dev/null",
                f"F=\"$OUT/{name}-$(date +%Y-%m-%d_%H%M%S).{ext}\"",
                f"echo \"$(date): dumping {st['type']} {name} → $F\"",
                f"if {make} && [ -s \"$F.part\" ] && bm_name \"$OUT\" \"$F.part\" \"$F\"; then",
                "    echo \"    ok ($(du -h \"$F\" | cut -f1))\"",
                f"    bm_keep \"$OUT\" {q(name + '-')} {q('.' + ext)} {keep}",
                "else",
                f"    bm_in \"$OUT\" rm -f -- \"$F.part\"; echo \"    FAILED: {st['type']} dump of {name}\"; FAIL=1",
                "fi", ""]
        elif st["type"] == "wake" and not re.fullmatch(r"[A-Za-z0-9_.-]{1,253}", str(st.get("host") or "")):
            # (the editor's own rule, checked where the script is written too: a host is only ever a name — never shell)
            lines += ["echo \"    FAILED: a Wake-on-LAN step's computer name isn't a plain name - edit the step\"; FAIL=1", ""]
        elif st["type"] == "wake":
            host, port, wait = st["host"], int(st.get("port") or 22), int(st.get("wait") or 180)
            after = st.get("sleep_after") or ""
            lines += [
                f"if timeout 3 bash -c {q(f'</dev/tcp/{host}/{port}')} 2>/dev/null; then",
                f"    echo \"$(date): {_bash_dq(host)} is awake\"",
                "else",
                f"    echo \"$(date): waking {_bash_dq(host)} (Wake-on-LAN {_bash_dq(st['mac'])})\"",
                "    python3 -I -c 'import socket,sys; m=bytes.fromhex(sys.argv[1].replace(\":\",\"\").replace(\"-\",\"\")); "
                "s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.setsockopt(socket.SOL_SOCKET,socket.SO_BROADCAST,1); "
                f"[s.sendto(b\"\\xff\"*6+m*16,(sys.argv[2],9)) for _ in range(3)]' {q(st['mac'])} {q(st.get('broadcast') or '255.255.255.255')}",
                f"    for _i in $(seq 1 {max(1, wait // 5)}); do sleep 5; timeout 3 bash -c {q(f'</dev/tcp/{host}/{port}')} 2>/dev/null && break; done",
                f"    if timeout 3 bash -c {q(f'</dev/tcp/{host}/{port}')} 2>/dev/null; then",
                f"        echo \"    {_bash_dq(host)} is up\"; sleep 10"]
            if after:   # it was asleep: put it back to sleep when the backup is over (the backup script runs this)
                # (it can hold a password: yours / root's alone. The line itself stays as it is: root_commands_new reads it in older files)
                lines += ["        BM_MASK=$(umask); umask 077", f"        echo {q(after)} > \"${{BM_AFTER_FILE:-${{0%.pre.sh}}.after}}\"",
                          "        umask \"$BM_MASK\""]
            lines += [f"    else echo \"    FAILED: {_bash_dq(host)} didn't wake up within {wait}s\"; FAIL=1; fi", "fi", ""]
        elif st["type"] == "vm":
            lines += vm_step_bash(st, root) + [""]
        else:
            # (a command can hold a password: the log and the alert name its place in the list, never the command or the label made from
            # it, and it's handed over in the environment, which other accounts can't see — a command line they can, in `ps`)
            lines += [f"echo \"$(date): running step {i} of {len(steps)} (a command of yours)\"",
                      f"BM_STEP={q(st['command'])} bash -c 'S=$BM_STEP; unset BM_STEP; eval \"$S\"' || {{ echo \"    FAILED (exit $?)\"; FAIL=1; }}", ""]
    if quiesce:   # ▶ Test the steps: nothing backs up, so start them again straight away
        lines += ['if [[ -n "${BM_PRESTEP_TEST:-}" ]]; then sleep 2; bm_resume_containers "$RESUME"; fi', ""]
    lines.append("exit $FAIL")
    return "\n".join(lines) + "\n"


VM_COMMIT_SH = r"""#!/usr/bin/env bash
# backupmanager: merge a VM's live-backup snapshot back into its disks (blockcommit), then remove the overlay files.
# --shallow: only into the disk file right under the snapshot (the VM's own) — without it virsh merges all the way down
# the chain, into a shared base image if the VM's disk is built on one (linked clones, cloud images: every other VM
# on that base would be damaged). Says what failed, and exits 1 then (the backup's log shows it).
V="virsh -c $1"; vm=$2; rc=0
L=$($V domblklist "$vm" --details) || { echo "$(date): WARNING: couldn't ask for $vm's disks — it may still run on its backup snapshot (*.bm-backup): see the Virtual machines page"; exit 1; }
# (Type Device Target Source: the path is the rest of the line — it may have spaces)
while LC_ALL=C read -r ty dev t ov; do
    [[ "$ty" == file && "$dev" == disk ]] || continue
    case "$ov" in *.bm-backup) ;; *) continue ;; esac
    if out=$($V blockcommit "$vm" "$t" --active --shallow --pivot --wait 2>&1); then
        rm -f -- "$ov" 2>/dev/null || sudo -n rm -f -- "$ov" 2>/dev/null || { echo "$(date): WARNING: remove $ov by hand"; rc=1; }
    else
        echo "$(date): WARNING: couldn't merge $vm's disk $t back ($out) — it keeps running on $ov. Run: virsh -c $1 blockcommit $vm $t --active --shallow --pivot"
        rc=1
    fi
done < <(tail -n +3 <<< "$L")
exit $rc
"""


def vm_step_bash(st: dict, root: bool = False) -> list[str]:
    """A VM made consistent for the backup: its definition saved, then paused, shut down, or its disks frozen by a
    live disk-only snapshot (the backup reads the frozen disks while the VM keeps running on an overlay). The backup
    script undoes it when it ends — however it ends."""
    q = shlex.quote
    vm, uri, mode = st["vm"], st.get("uri") or "qemu:///system", st.get("mode", "snapshot")
    mode = mode if mode in ("pause", "shutdown") else "snapshot"      # (written into root's script: only ever one of these)
    if root and uri != "qemu:///system":
        # (an address can name a program to connect with - "qemu+ext:///system?command=..." - and root's virsh would start it)
        return ['echo "    FAILED: a virtual machine step asks another place than this computer\'s own libvirt (qemu:///system), which root '
                'never does - remove the step and add it again"; FAIL=1']
    V = f"env LC_ALL=C virsh -c {q(uri)}"   # (in English: "laufend" was taken for "not running", its disks copied live)
    out = st.get("folder") or ""
    L = [f'echo "$(date): VM {_bash_dq(vm)}: making a consistent copy ({mode})"']
    xml = f"{out}/{str(vm).replace('/', '_')}.xml"
    if out:   # (not while it runs on a backup snapshot: that definition points at the overlay, not its disks)
        L += [f"if {V} domblklist {q(vm)} --inactive 2>/dev/null | grep -q '\\.bm-backup$' || "
              f"{V} domblklist {q(vm)} 2>/dev/null | grep -q '\\.bm-backup$'; then",
              f"    echo \"    WARNING: {_bash_dq(vm)}'s definition not saved — it's on a backup snapshot (the last good copy is kept)\"",
              # (put in place only when it's whole: libvirt not answering emptied the good copy from the last run)
              f"else bm_mkdir {q(out)}; if {V} dumpxml --inactive {q(vm)} | bm_put {q(out)} {q(xml + '.part')} && [ -s {q(xml + '.part')} ] && "
              f"bm_name {q(out)} {q(xml + '.part')} {q(xml)}; then :; else",
              f"    bm_in {q(out)} rm -f -- {q(xml + '.part')}; echo \"    WARNING: couldn't save {_bash_dq(vm)}'s definition (a copy from an earlier run is kept)\"; fi; fi"]
    # (off, but still on the overlay of a backup that was cut off: its newest data is in that overlay, which the job leaves out)
    # (no answer isn't "off": a running machine's disks were copied live, and the job said all was well)
    L += [f"VMST=$({V} domstate {q(vm)} 2>&1)",
          'if [[ "$VMST" == "shut off" || "$VMST" == crashed || "$VMST" == paused || "$VMST" == pmsuspended ]]; then',
          f"    if {V} domblklist {q(vm)} 2>/dev/null | grep -q '\\.bm-backup$'; then",
          f'        echo "    FAILED: {_bash_dq(vm)} is off, but on the snapshot of a backup that was cut off: its newest data is in '
          f'the *.bm-backup file. Start it, then merge it back: virsh -c {_bash_dq(uri)} blockcommit {_bash_dq(vm)} DISK --active '
          '--shallow --pivot (the Virtual machines page shows its disks)"; FAIL=1',
          f'    else echo "    {_bash_dq(vm)} isn\'t running — its disks are already still"; fi',
          'elif [[ "$VMST" != running ]]; then',
          f'    echo "    FAILED: couldn\'t tell whether {_bash_dq(vm)} is running ($VMST) - its disks may be copied while they change"; FAIL=1']
    if mode == "pause":
        L += [f"elif {V} suspend {q(vm)} >/dev/null; then",
              f"    printf '%s\\n' {q('-c bash ' + V + ' resume ' + q(vm))} >> \"$RESUME\"; echo \"    paused\"",
              f'else echo "    FAILED: couldn\'t pause {_bash_dq(vm)}"; FAIL=1; fi']
    elif mode == "shutdown":
        # (built here, not inside the f-string below: Python before 3.12 allows no backslash there)
        restart_line = ('-c bash for _i in $(seq 1 60); do [ "$(' + V + ' domstate ' + q(vm) + ')" = "shut off" ] '
                        '&& break; sleep 5; done; ' + V + ' start ' + q(vm))
        L += [f"elif {V} shutdown {q(vm)} >/dev/null; then",
              # (started again when the backup ends, whatever happens here: a guest that acts on the shutdown late
              # mustn't stay off — "start" on a running VM does nothing)
              # (a guest still shutting down when the backup ends: "start" would do nothing and it'd then stay off —
              # so it waits (up to 5 minutes) until it's off, then starts it; one that never shut down keeps running)
              f"    printf '%s\\n' {q(restart_line)} >> \"$RESUME\"",
              f'    for _i in $(seq 1 60); do [[ "$({V} domstate {q(vm)})" == "shut off" ]] && break; sleep 3; done',
              f'    if [[ "$({V} domstate {q(vm)})" == "shut off" ]]; then',
              '        echo "    shut down"',
              f'    else echo "    FAILED: {_bash_dq(vm)} didn\'t shut down within 3 minutes"; FAIL=1; fi',
              f'else echo "    FAILED: couldn\'t shut {_bash_dq(vm)} down"; FAIL=1; fi']
    else:
        L += ["else",
              '    VMC="${RESUME%.resume}.vm-commit.sh"',
              f"    printf '%s' {q(VM_COMMIT_SH)} > \"$VMC\"",
              # a backup snapshot already in place: another backup of this VM still reading its disks — or one left
              # over from a run that was killed (the VM keeps writing to it). Never merged here: it may be another
              # job's, mid-read. Said loudly, with the fix.
              f"    if {V} domblklist {q(vm)} | grep -q '\\.bm-backup$'; then",
              f'        echo "    FAILED: {_bash_dq(vm)} is already running on a backup snapshot — another backup of it is going, '
              f'or one was cut off. If none is running, merge it back: virsh -c {_bash_dq(uri)} blockcommit {_bash_dq(vm)} '
              f'DISK --active --shallow --pivot (the Virtual machines page shows its disks)"; FAIL=1',
              "    else",
              # (asked through domfsinfo — it needs the guest agent; a raw agent command would mark the VM "tainted")
              f'    AG=""; timeout 30 {V} domfsinfo {q(vm)} >/dev/null 2>&1 && AG=--quiesce',
              # (a guest agent that answers a ping can still fail to freeze — then without it: crash-consistent,
              # said in the log; never left frozen, never hanging)
              f"    if timeout 300 {V} snapshot-create-as {q(vm)} bm-backup --disk-only --atomic --no-metadata $AG >/dev/null"
              f" || {{ [[ -n \"$AG\" ]] && {{ {V} domfsthaw {q(vm)} >/dev/null 2>&1; AG=\"\"; "
              f"echo \"    the guest agent couldn't freeze the file systems: snapshot without it (like a power cut)\"; "
              f"timeout 300 {V} snapshot-create-as {q(vm)} bm-backup --disk-only --atomic --no-metadata >/dev/null; }}; }}; then",
              f"        printf '%s\\n' \"-c bash bash $VMC \"{q(q(uri) + ' ' + q(vm))} >> \"$RESUME\"",
              '        echo "    disks frozen (live snapshot${AG:+, file systems quiesced by the guest agent})"',
              f'    else echo "    FAILED: couldn\'t snapshot {_bash_dq(vm)} (qcow2 / raw file disks only)"; FAIL=1',
              # (a snapshot file left from an earlier run whose clean-up failed: libvirt won't make one over it — named,
              # never deleted from here: the VM no longer uses it, but what's in it isn't known)
              f"        while LC_ALL=C read -r _ty _dev _t _p; do [[ $_p == *.bm-backup ]] && continue; _f=${{_p##*/}}; [[ $_f == *.* ]] && _f=${{_f%.*}}; _o=${{_p%/*}}/$_f.bm-backup; "
              f"[[ $_ty == file && $_dev == disk && -e \"$_o\" ]] && "
              f"echo \"    a leftover snapshot file is in the way: $_o — {_bash_dq(vm)} doesn't use it (it runs on "
              f"its own disks); move it away, then run again\"; done < <({V} domblklist {q(vm)} --details 2>/dev/null | tail -n +3)",
              # (a snapshot that finished after its timeout — libvirt carries on without virsh: merged back at the end too)
              # (libvirt may still be finishing one that virsh's timeout gave up on: looked for, for up to 30 s)
              f"        for _i in 1 2 3 4 5 6 7 8 9 10; do {V} domblklist {q(vm)} 2>/dev/null | grep -q '\\.bm-backup$' && break; sleep 3; done",
              f"        if {V} domblklist {q(vm)} 2>/dev/null | grep -q '\\.bm-backup$'; then",
              f"            printf '%s\\n' \"-c bash bash $VMC \"{q(q(uri) + ' ' + q(vm))} >> \"$RESUME\"",
              '            echo "    (its snapshot was made after all, late: merged back when this run ends)"',
              "        fi",
              "    fi",
              "    fi",
              "fi"]
    return L


def vm_disks(name: str, uri: str = "qemu:///system") -> list[str]:
    rc, out = _run_quiet(["virsh", "-c", uri, "domblklist", name, "--details"], timeout=20)
    # (the path is the rest of the line: it may have spaces)
    return [p.split(None, 3)[3] for p in out.splitlines()[2:] if rc == 0 and len(p.split(None, 3)) == 4
            and p.split()[1] == "disk" and p.split()[0] in ("file", "block")]


def vm_overlay_excluded(job: dict) -> bool:
    """A job that freezes a VM's disks with a live snapshot leaves out the overlay files (*.bm-backup) the VM writes
    to meanwhile. Only that job: in any other backup an overlay may be the only copy of a stuck VM's newest writes."""
    return any(st.get("type") == "vm" and st.get("mode", "snapshot") == "snapshot" for st in job.get("pre_steps") or [])


def root_steps_problem(steps: list) -> str | None:
    """A line break in a setting of root's steps. (A command may have several lines: it's shown and asked about; a label's are taken out.)"""
    return root_job_problem([{k: v for k, v in s.items() if k not in ("command", "sleep_after", "label")} for s in steps if isinstance(s, dict)])


def install_pre_hook(kind: str, job: dict) -> tuple[bool, str]:
    """Write (or remove) a job's pre-backup steps. Backrest jobs run as root, so theirs are root-owned."""
    steps = job.get("pre_steps") or []
    path = pre_hook_path(kind, job)
    strict = Path(str(path)[:-3] + ".strict")
    if kind == "sync":   # a sync that changed between root cron and running as you: its old hook goes
        user_hook, root_hook = HOOKS_DIR / f"{job_stem(kind, job)}.pre.sh", ROOT_LIB_DIR / f"{job_stem(kind, job)}.pre.sh"
        if _root_hook(kind, job):
            for f in (user_hook, Path(str(user_hook)[:-3] + ".strict")):
                f.unlink(missing_ok=True)
        elif root_hook.exists():
            subprocess.run(["sudo", "-n", "rm", "-f", str(root_hook), str(root_hook)[:-3] + ".strict"],
                           capture_output=True)
    if _root_hook(kind, job):
        if not steps:
            subprocess.run(["sudo", "-n", "rm", "-f", str(path), str(strict)], capture_output=True)
            return True, "No pre-backup steps."
        if kind == "backrest" and (bad := br_plan_problem(job)):
            return False, bad
        # (its lines are how root's file says what you agreed to: no other setting may add one)
        bad = root_steps_problem(steps)
        if bad:
            return False, f"The steps weren't written: {bad}."
        new = root_commands_new(kind, job)
        if new:
            # (never quietly: your settings file is yours, so anything running as you could have put it there)
            return False, (ROOT_CMDS_REFUSED + ":\n" + root_commands_text(new) +
                           "\nEnter on the job › 🗄️ its steps › 🔐 What root runs here: you're asked there.")
        agreed = "".join(f"\n{ROOT_CMD_MARK}{root_cmd_id(c)}" for c in root_commands(kind, job))
        ok, err = _sudo_install_file(pre_hook_script(steps, "docker" if shutil.which("docker") else "podman", True).rstrip("\n") + agreed + "\n",
                                     path, "0700")
        if ok:
            if job.get("pre_strict"):
                _sudo_install_file("", strict, "0600")
            else:
                subprocess.run(["sudo", "-n", "rm", "-f", str(strict)], capture_output=True)
        return ok, err or f"Saved {len(steps)} step(s)."
    if not steps:
        path.unlink(missing_ok=True)
        strict.unlink(missing_ok=True)
        return True, "No pre-backup steps."
    HOOKS_DIR.mkdir(parents=True, exist_ok=True)
    put_file(path, pre_hook_script(steps, container_cli_plain() or "docker"), 0o700)
    if job.get("pre_strict"):
        put_file(strict, "", None)
    else:
        strict.unlink(missing_ok=True)
    return True, f"Saved {len(steps)} step(s)."


# --- repository checks ---
CHECK_DEFAULT_SCHEDULE = "*-*-01 03:30:00"   # monthly, like Backrest's default


KOPIA_FRESH_PY = ("import json,sys,os; c=json.load(open(sys.argv[1])); k=c.setdefault('caching',{}); "
                  "k['cacheDirectory']=os.path.join(sys.argv[2],'cache'); json.dump(c,open(sys.argv[2]+'/c.config','w'))")


def kopia_fresh_bash(config: str) -> str:
    """Bash: $KF = a private folder with a copy of this Kopia connection that has an empty cache of its own (remove it
    afterwards): what's read then really comes from the repository."""
    return (f"KF=$(mktemp -d) && python3 -I -c {shlex.quote(KOPIA_FRESH_PY)} {shlex.quote(config)} \"$KF\" || "
            f"{{ KF=${{KF:-$(mktemp -d)}}; cp -- {shlex.quote(config)} \"$KF/c.config\"; }}")


def check_unit_base(kind: str, job: dict) -> str:
    return f"backupmanager-check-{job_stem(kind, job)}"


CHECK_NOTHING = "RESULT: nothing checked - every destination is switched off"
CHECK_BUSY = "RESULT: no problems found; in use, so not checked"


def check_outcome(text: str) -> str:
    """How a check that found no problem ended, in words — "" when every repository was read and is fine."""
    return "⏸ nothing checked: every destination is switched off" if CHECK_NOTHING in text else \
        "🔒 in use, so not (all) checked — next time" if CHECK_BUSY in text else ""


def check_script(kind: str, job: dict, state: dict) -> str:
    """A script that verifies a job's repositories and reports problems to Discord."""
    q = shlex.quote
    c = job.get("check") or {}
    pct = max(0, min(100, _int_or(c.get("percent"), 5)))      # (empty: the usual 5%, not none at all; text: never a crash)
    base = check_unit_base(kind, job)
    log_dir = BR_LOG_DIR if kind == "backrest" else RESTIC_LOGS_DIR if kind == "restic" else backup_logs_dir(kind)
    root = kind == "backrest"   # Backrest checks run as root: alerts go through the 📮 outbox, sent on as you
    alert = ([outbox_bash("check", job["name"], "Repository check"),
              'notify() { bm_outbox "$1" 15158332 "$2"; }'] if root else
             [f"WEBHOOK={job_webhook_bash(state, job)}",
              bm_tag_bash("Repository check", f"{kind} {job['name']}"),
              "notify() { local TITLE=\"$1\" COLOR=15158332 DETAIL=\"$2\"; " +
              notify_hook_line(job_extras(state, job), checkin=False) + "; "
              "[ -z \"$WEBHOOK\" ] && return 0; command -v curl >/dev/null || return 0;",
              # (made by a JSON writer: the detail holds the log's last lines — put in by hand, its line breaks made the
              # message invalid, and the alert of a damaged repository never arrived)
              "  DISCORD_WEBHOOK=\"$WEBHOOK\" bm_discord_post \"$(python3 -I -c 'import json,sys; "
              "print(json.dumps({\"embeds\": [{\"title\": sys.argv[1][:250], \"description\": sys.argv[2][-3500:], \"color\": 15158332}]}))' "
              "\"$TITLE\" \"$DETAIL\")\"; }"])
    head = [
        "#!/usr/bin/env bash",
        f"# backupmanager: repository check for {kind} job '{job['name']}'",
        "set -o pipefail",
        f"LOG_DIR={q(str(log_dir))}; mkdir -p \"$LOG_DIR\"",
        *([root_logs_bash(), 'bm_own_logs "$LOG_DIR"'] if kind == "backrest" else []),
        f"LOG=\"$LOG_DIR/check-{job_stem(kind, job)}-$(date +%Y-%m-%d_%H-%M-%S).log\"",
        "exec > >(tee -a \"$LOG\") 2>&1",
        *alert,
        rclone_pass_bash(root),      # (an encrypted rclone setup: without it, a check waited at a password question)
        "FAILED=(); BUSY=()",
        # (a backup or prune using the repository holds a lock: waited for, up to 30 minutes — restic 0.16+)
        "RL=(); restic --help 2>&1 | grep -q -- --retry-lock && RL=(--retry-lock 30m)",
        # (a check that failed only because the repository was in use: "busy", never "PROBLEMS FOUND")
        # (only this repository's lines — L0 is where they start — and only the final give-up messages: restic says
        # "waiting for the lock" before it goes on to check, and borg uses the same words for a full or read-only disk)
        "bm_locked() { sleep 1; tail -n +$((L0 + 1)) \"$LOG\" | grep -qE 'repository is already locked|"
        "already locked, timeout expired|Failed to create/acquire the lock .*\\(timeout\\)'; }",
        f"echo \"=== $(date) — checking {kind} job '{job['name']}' ===\"",
    ]
    body: list[str] = []
    if kind == "backrest":
        # every destination of a merged plan, each with its own password, login file, rclone config and flags;
        # each in its own subshell so one destination's settings never leak into the next
        flag = str(unlock_flag_path(kind, job))
        for d in br_dests(job):
            if d.get("disabled"):
                body.append(f"echo; echo {q('>>> ' + _no_login(d['uri']) + ': switched off — not checked')}")
                continue
            secret = BR_SECRET_DIR / d["name"]
            rflags = " ".join(q(f) for f in br_split_flags(d.get("repo_flags")))
            cmd = f"restic {rflags} check \"${{RL[@]}}\"".replace("  ", " ") + (f" --read-data-subset={pct}%" if pct else "")
            show = _no_login(d["uri"])
            body += [f"echo; echo {q('>>> ' + show)}", "sleep 1; L0=$(wc -l < \"$LOG\")",
                     "if (",
                     f"    export RESTIC_REPOSITORY={br_repo_bash(d)} RESTIC_PASSWORD_FILE={q(str(secret) + '.pass')} "
                     f"RESTIC_CACHE_DIR={q(BR_CACHE_DIR)}",
                     "    unset RCLONE_CONFIG",
                     f"    BM_ENV_SET=''; if [ -f {q(str(secret) + '.env')} ]; then BM_ENV_SET=$(sed -nE 's/^[[:space:]]*(export[[:space:]]+)?([A-Za-z_][A-Za-z0-9_]*)=.*/\\2/p' {q(str(secret) + '.env')} | tr '\\n' ' '); set -a; . {q(str(secret) + '.env')}; set +a; fi",
                     br_env_after_bash(d, "    "),
                     (f"    export RCLONE_CONFIG={q(br_rclone_conf(d))}" if d.get("rclone_conf") else "    :"),
                     stale_unlock_bash(flag, f"restic {rflags}".rstrip(), "    "),
                     f"    {cmd}",
                     f"); then echo {q('✅ ' + show + ': OK')}; elif bm_locked; then echo {q('🔒 ' + show + ': in use (locked) — not checked this time')}; "
                     f"BUSY+=({q(show)}); else echo {q('❌ ' + show + ': PROBLEMS FOUND')}; FAILED+=({q(show)}); fi"]
        repos = []
    else:
        repos = [(r["repo"], r.get("password_file")) for r in restic_repos(job) if not r.get("disabled")]
        body += [f"echo; echo {q('>>> ' + _no_login(r['repo']) + ': switched off — not checked')}"
                 for r in restic_repos(job) if r.get("disabled")]
    envf = {r["repo"]: r.get("env_file", "") for r in restic_repos(job)} if kind != "backrest" else {}
    for repo, pf in repos:
        show = _no_login(repo)
        # each repository in its own subshell: one's login file never carries over to the next
        body += [f"echo; echo {q('>>> ' + show)}", "sleep 1; L0=$(wc -l < \"$LOG\")", "if ("]
        if envf.get(repo):
            # (an address from the environment you started it in never counts — only the login file's, or the job's)
            body.append("unset RESTIC_REPOSITORY RESTIC_REPOSITORY_FILE")
            body.append(f"set -a; [ -f {q(envf[repo])} ] && . {q(envf[repo])}; set +a")
        if kind in ("restic", "backrest"):
            # (a login file may name the address itself — a rest-server's, with its login — or only hold cloud keys
            # (AWS_*, B2_*: a converted Backrest plan's): then it's the job's own address, never an empty one)
            if envf.get(repo):
                body.append(f'[ -n "${{RESTIC_REPOSITORY:-}}" ] || RESTIC_REPOSITORY={q(repo)}')
            env = (f"RESTIC_REPOSITORY={q(repo)}" if not envf.get(repo) else 'RESTIC_REPOSITORY="$RESTIC_REPOSITORY"') \
                + (f" RESTIC_PASSWORD_FILE={q(pf)}" if pf else "")
            rflags = " ".join(q(f) for f in br_split_flags(job.get("repo_flags"))) if kind == "backrest" else ""
            # exported in this repository's subshell (an `env NAME=…` command would show a login address in `ps`)
            body.append(f"export {env}")
            body.append(stale_unlock_bash(str(unlock_flag_path(kind, job)), f"restic {rflags}".rstrip()))
            cmd = f"restic {rflags} check \"${{RL[@]}}\"".replace("  ", " ") + (f" --read-data-subset={pct}%" if pct else "")
        elif kind == "borg":
            benv = (f"env BORG_REPO={q(repo)} BORG_PASSCOMMAND={q('cat ' + shlex.quote(pf or ''))} "
                    f"BORG_RSH='ssh -o BatchMode=yes -o ServerAliveInterval=30 -o ServerAliveCountMax=6' BORG_RELOCATED_REPO_ACCESS_IS_OK=yes")
            body.append(borg_unlock_bash(str(unlock_flag_path(kind, job)), f"{benv} borg", repo_expr=q(repo)))
            cmd = f"{benv} borg check --lock-wait 1800" + (" --verify-data" if c.get("thorough") else "")
        elif kind == "kopia":
            # (assignments in front of the command: the password never becomes a command-line argument)
            # (Kopia can end "fine" when it found errors (kopia #3605): its own words count too)
            # (with a cache of its own, empty: Kopia kept what it had read before, so a repository whose every file was damaged
            # afterwards still passed)
            cmd = (kopia_fresh_bash(str(kopia_config_path(job, repo))) +
                   f"; KO=$(KOPIA_CONFIG_PATH=\"$KF/c.config\" KOPIA_PASSWORD=\"$(cat {q(pf or '')})\" "
                   f"KOPIA_CHECK_FOR_UPDATES=false kopia snapshot verify --verify-files-percent={pct} 2>&1); KR=$?; rm -rf -- \"${{KF:?}}\"; "
                   "printf '%s\\n' \"$KO\"; [ $KR -eq 0 ] && ! printf '%s\\n' \"$KO\" | "
                   "grep -qiE '^ERROR|found [1-9][0-9]* errors'")
        else:  # tar: unpack the newest archive into a temporary folder and count what's in it
            script = backup_script_path("tar", job["name"])
            idx = [r["repo"] for r in restic_repos(job)].index(repo) + 1
            sq = shlex.quote(str(script))
            # (read whole — fetched, decrypted, unpacked to nowhere: nothing written; /tmp is memory on many
            # computers, and a big archive unpacked there filled it)
            inner = (f'N=$(REPO_INDEX={idx} {sq} --list | grep -E "[.]tar" | sort | tail -n 1); '
                     f'[ -n "$N" ] || {{ echo "no archives"; exit 1; }}; '
                     f'echo "reading $N whole to test it…"; C=$(REPO_INDEX={idx} {sq} --test "$N") && '
                     f'[ "${{C:-0}}" -gt 0 ] 2>/dev/null || {{ echo "!!! the newest archive ($N) is EMPTY: nothing is backed up in it"; exit 1; }}; '
                     f'echo "ok: $C entries readable"')
            cmd = f"bash -c {q(inner)}"   # (built in steps: Python before 3.12 allows no backslash inside {…})
        body += [cmd,
                 f"); then echo {q('✅ ' + show + ': OK')}; elif bm_locked; then echo {q('🔒 ' + show + ': in use (locked) — not checked this time')}; "
                 f"BUSY+=({q(show)}); else echo {q('❌ ' + show + ': PROBLEMS FOUND')}; FAILED+=({q(show)}); fi"]
    if not any(not d.get("disabled") for d in (br_dests(job) if kind == "backrest" else restic_repos(job))):
        # (it ended "all repositories OK" with nothing looked at)
        return "\n".join(head + body + ["echo", f"echo \"=== {CHECK_NOTHING} ===\""]) + "\n"
    tail = ["echo",
            "if [ ${#FAILED[@]} -gt 0 ]; then",
            f"  notify \"❌ Repository check failed — {kind} job {job['name']} on $(uname -n)\" \"${{FAILED[*]}}: the check stopped or found problems. If its server or drive was off, that is why - the last lines: $(tail -n 4 \"$LOG\" 2>/dev/null | cut -c1-500)\"",
            "  echo \"=== RESULT: problems in ${FAILED[*]} ===\"; exit 1",
            "fi",
            "if [ ${#BUSY[@]} -gt 0 ]; then",
            "  echo \"=== " + CHECK_BUSY + ": ${BUSY[*]} (checked next time) ===\"; exit 0",
            "fi",
            "echo \"=== RESULT: all repositories OK ===\""]
    if kind == "backrest":     # (or the repeat rule stays at "failed": with "alert once", no later damage was reported)
        tail.append("bm_outbox \"\" \"\" \"\" fine || true")
    return "\n".join(head + body + tail) + "\n"


def _no_login(uri: str) -> str:
    """A repository as it may be shown in logs and alerts: rest:https://user:pw@host/x → rest:https://host/x."""
    return re.sub(r"^((?:[a-z0-9+]+:)?[a-z0-9+]+://)(?:[^/\s]+|[^/@\s:]*:(?!\d{1,5}(?:[\s\x22\x27,;]|$))[^/@\n\x22]+)@", r"\1", uri or "", flags=re.I)


def check_script_again(kind: str, job: dict, state: dict) -> None:
    """The job was saved: the check script it has goes along (a destination switched on or added since was never checked)."""
    script = SCRIPTS_DIR / f"{check_unit_base(kind, job)}.sh"
    if script.is_file():
        put_file(script, check_script(kind, job, state), 0o700)


def install_check(kind: str, job: dict, state: dict) -> tuple[bool, str, Path]:
    """Write the check script and (when scheduled) its timer. Returns (ok, message, script path)."""
    base = check_unit_base(kind, job)
    c = job.get("check") or {}
    if kind == "backrest" and (bad := br_plan_problem(job)):
        return False, bad, ROOT_LIB_DIR / f"{base}.sh"
    text = check_script(kind, job, state)
    if kind == "backrest":
        script = ROOT_LIB_DIR / f"{base}.sh"
        br_ensure_root_files(job)   # the check uses root's own rclone copies: a plan from an older version gets them now
        install_outbox()            # its alerts are sent on by your backupmanager (📮 outbox)
        ok, err = _sudo_install_file(text, script, "0700")
        if not ok:
            return False, err, script
        svc = f"[Unit]\nDescription=backupmanager: repository check ({job['name']})\nAfter=network-online.target\n\n" \
              f"[Service]\nType=oneshot\nNice=15\nIOSchedulingClass=idle\nExecStart=/bin/bash {script}\n"
        tmr = f"[Unit]\nDescription=Schedule for {base}\n\n[Timer]\nOnCalendar={oncal_days_out(c.get('schedule') or CHECK_DEFAULT_SCHEDULE)}\n" \
              "Persistent=true\nRandomizedDelaySec=30m\n\n[Install]\nWantedBy=timers.target\n"
        _sudo_install_file(svc, Path(f"/etc/systemd/system/{base}.service"), "0644")
        if c.get("enabled"):
            _sudo_install_file(tmr, Path(f"/etc/systemd/system/{base}.timer"), "0644")
            subprocess.run(["sudo", "-n", "systemctl", "daemon-reload"], capture_output=True)
            r = root_systemctl("enable", "--now", f"{base}.timer")
            return r.returncode == 0, (r.stderr.strip() or f"Checks scheduled: {c.get('schedule')}."), script
        root_systemctl("disable", "--now", f"{base}.timer")
        subprocess.run(["sudo", "-n", "rm", "-f", f"/etc/systemd/system/{base}.timer"], capture_output=True)
        subprocess.run(["sudo", "-n", "systemctl", "daemon-reload"], capture_output=True)
        return True, "Scheduled checks are off.", script
    SCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
    script = SCRIPTS_DIR / f"{base}.sh"
    put_file(script, text, 0o700)
    SYSTEMD_USER_DIR.mkdir(parents=True, exist_ok=True)
    put_file(SYSTEMD_USER_DIR / f"{base}.service",
        f"[Unit]\nDescription=backupmanager: repository check ({job['name']})\nAfter=network-online.target\n\n"
        f"[Service]\nType=oneshot\nNice=15\nIOSchedulingClass=idle\nExecStart={script}\n", None)
    timer = SYSTEMD_USER_DIR / f"{base}.timer"
    if c.get("enabled"):
        put_file(timer, f"[Unit]\nDescription=Schedule for {base}\n\n[Timer]\nOnCalendar={oncal_days_out(c.get('schedule') or CHECK_DEFAULT_SCHEDULE)}\n"
                         "Persistent=true\nRandomizedDelaySec=30m\n\n[Install]\nWantedBy=timers.target\n", None)
        run_systemctl_user("daemon-reload")
        ok, out = run_systemctl_user("enable", "--now", f"{base}.timer")
        return ok, (f"Checks scheduled: {c.get('schedule')}." if ok else out), script
    run_systemctl_user("disable", "--now", f"{base}.timer")
    timer.unlink(missing_ok=True)
    run_systemctl_user("daemon-reload")
    return True, "Scheduled checks are off.", script


def newest_real_check(logs: list[Path]) -> int:
    """Where the newest of these logs (oldest first) is that tells something: one that found the repository in use and
    checked nothing doesn't undo what the check before it found. -1 = none."""
    for i in range(len(logs) - 1, -1, -1):
        try:
            t = logs[i].read_text(errors="replace")
        except OSError:
            return i
        if "RESULT: no problems found; in use, so not checked" not in t:
            return i
    return -1


def last_check_result(kind: str, job: dict) -> str:
    log_dir = BR_LOG_DIR if kind == "backrest" else (RESTIC_LOGS_DIR if kind == "restic" else backup_logs_dir(kind))
    try:
        stem = f"check-{job_stem(kind, job)}"   # never another job whose name starts the same
        logs = sorted((p for p in Path(log_dir).glob(f"{stem}-*.log") if job_log_name_ok(stem, p.name)),
                      key=lambda p: p.stat().st_mtime)
    except OSError:
        return ""
    if not logs:
        return "never checked"
    i = newest_real_check(logs)
    if i < 0:
        return "not checked yet (in use each time)"
    logs = logs[:i + 1]
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(logs[-1].stat().st_mtime))
    try:
        t = logs[-1].read_text(errors="replace")
    except OSError:
        return f"last check {when}"
    if "RESULT: all repositories OK" in t:
        return f"✅ OK on {when}"
    if "RESULT: problems" in t:
        return f"❌ problems found on {when}"
    if check_outcome(t):
        return f"{check_outcome(t)} ({when})"
    return f"⏳ unfinished check from {when}"


