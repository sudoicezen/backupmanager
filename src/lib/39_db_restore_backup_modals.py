# --- 🗄 Put a database dump back (the other half of the pre-backup dump steps) ---
def db_dump_steps(state: dict) -> list[tuple[str, dict, dict]]:
    """(kind, job, step) for every database dump step of every job."""
    out = []
    for kind, job in all_jobs(state):
        for st in job.get("pre_steps") or []:
            if st.get("type") in ("postgres", "mysql"):
                out.append((kind, job, st))
    return out


def dump_prefix(container: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", container)


def is_dump_of(name: str, container: str, safety: bool = True) -> bool:
    """Is this file one of this container's dumps: <prefix>-<date>.sql.gz (safety: also the <prefix>-before-restore-
    <date> copies)? Exactly — a container called db-old must never count as db's (db-old-2026… starts with db-)."""
    pre = re.escape(dump_prefix(container))
    return bool(re.fullmatch(pre + (r"-(?:before-restore-)?" if safety else "-") + r"\d{4}-\d\d-\d\d_\d{6}\.sql\.gz",
                             os.path.basename(name)))


def dumps_on_disk(step: dict) -> list[Path]:
    d = Path(os.path.expanduser(step.get("folder", "")))
    try:
        return sorted((p for p in d.glob(f"{dump_prefix(step['container'])}-*.sql.gz")
                       if is_dump_of(p.name, step["container"])), key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return []


# pg_dump(all) empties search_path in the dump; Postgres extensions some apps use (Immich's earthdistance) then can't
# be found while loading it — Immich's own restore steps put it back like this (docs.immich.app › Backup and Restore)
PG_SEARCH_PATH_FIX = ("s/SELECT pg_catalog.set_config('search_path', '', false);/"
                      "SELECT pg_catalog.set_config('search_path', 'public, pg_catalog', true);/g")


def compose_layout(compose: list[str]) -> tuple[dict, list[str]]:
    """What a compose project's files say, running or not: {container name: service} and the bind-mounted folders.
    ({}, []) when it can't be read (podman-compose has no JSON output: only what's running is known then)."""
    if not compose:
        return {}, []
    rc, out = _run_quiet(list(compose) + ["config", "--format", "json"], timeout=30)
    try:
        data = json.loads(out) if rc == 0 else {}
    except ValueError:
        return {}, []
    project = str(data.get("name") or "")
    names: dict = {}
    binds: list[str] = []
    for svc, d in (data.get("services") or {}).items():
        if not isinstance(d, dict):
            continue
        names[str(d.get("container_name") or f"{project}-{svc}-1")] = str(svc)
        for v in d.get("volumes") or []:
            if isinstance(v, dict) and v.get("type") == "bind" and str(v.get("source") or "").startswith("/") \
                    and not v.get("read_only"):          # (read-only: the container's input, not its data)
                binds.append(str(v["source"]))
    return names, binds


STACK_RESTORE_NEVER = ("/usr", "/bin", "/sbin", "/lib", "/lib32", "/lib64", "/boot", "/etc", "/run", "/var/run",
                       "/sys", "/proc", "/dev", "/root", "/var/lib/docker", "/var/lib/containers", "/snap", "/tmp")


def stack_restore_folder_ok(path: str, stack_dir: str) -> bool:
    """May a stack restore put this bind-mounted folder back? Restoring overwrites what's there: never "/", your home
    folder or a folder holding it, a folder above the stack's own (all the other stacks), system trees or the
    container engines' own storage — a container that mounts those (a file browser, a monitor) only borrows them."""
    p = os.path.realpath(os.path.expanduser(path)).rstrip("/") or "/"
    home = os.path.realpath(str(Path.home())).rstrip("/")
    sd = os.path.realpath(os.path.expanduser(stack_dir)).rstrip("/")
    if p == "/" or p == home or home.startswith(p + "/") or (sd and sd.startswith(p + "/")):
        return False
    return not any(p == x or p.startswith(x + "/") for x in STACK_RESTORE_NEVER)


def db_restore_script(st: dict, cli: list[str], dump: str, safety: bool, stop: list[str], fetched: bool) -> str:
    """Load a dump into a database container: checked first, the database saved as it is now, its apps stopped meanwhile and
    started again whatever happens. (Built here, where a test reads every form of it with bash: built in the page, one brace
    too many made it a syntax error for a week — no dump could be restored.)"""
    q = shlex.quote
    c, cl = st["container"], " ".join(q(x) for x in cli)
    folder = os.path.expanduser(st.get("folder") or "~")
    # a dump cut short (the connection dropped) would drop the databases and then load only part of them
    lines = ["set -o pipefail",
             f"gzip -t {q(dump)} 2>/dev/null || {{ echo '!!! The dump is damaged or incomplete — nothing was changed.'; exit 1; }}"]
    if safety:
        user = st.get("user") or ("postgres" if st["type"] == "postgres" else "root")
        if st["type"] == "postgres":
            dump_cmd = f"{cl} exec {q(c)} pg_dumpall --clean --if-exists --username={q(user)}"
        else:
            # (as the step itself logs in: a database with only an app user refused root, and no dump could be restored with the safety copy)
            who = ('MYSQL_PWD="${MYSQL_ROOT_PASSWORD:-$MARIADB_ROOT_PASSWORD}" exec "$D" --no-tablespaces --all-databases '
                   '--single-transaction --routines --events -uroot') if user == "root" else (
                'MYSQL_PWD="${MYSQL_PASSWORD:-$MARIADB_PASSWORD}" exec "$D" --no-tablespaces --single-transaction --routines '
                f'-u{shlex.quote(user)} --databases "${{MYSQL_DATABASE:-$MARIADB_DATABASE}}"')
            dump_cmd = f"{cl} exec {q(c)} sh -c " + q('D=$(command -v mariadb-dump || command -v mysqldump); ' + who)
        lines += [f"mkdir -p {q(folder)}", f"S={q(folder + '/' + dump_prefix(c) + '-before-restore-')}$(date +%Y-%m-%d_%H%M%S).sql.gz",
                  'echo "Saving the current database to $S"',
                  f'( umask 077; {dump_cmd} | gzip > "$S.part" ) && mv -- "$S.part" "$S" || {{ rm -f -- "$S.part"; echo "!!! The safety dump failed — stopping here."; exit 1; }}']
    if stop:
        names = " ".join(q(x) for x in stop)
        # (started again also when this is stopped half-way: Ctrl-C, the terminal closed)
        lines += [f"trap {q('echo Starting the app again; ' + cl + ' start ' + names)} EXIT", "trap 'exit 130' INT TERM HUP",
                  f"echo {q('Stopping ' + ', '.join(stop))}",
                  f"{cl} stop {names} || {{ echo '!!! The app could not be stopped — nothing was changed.'; exit 1; }}"]
    lines += [f"echo {q('Loading the dump into ' + c + '…')}", db_load_bash(cli, c, st["type"], st.get("user") or "", dump) + " || RC=$?"]
    if fetched:
        lines.append(f"rm -f {q(dump)}")
    lines.append('exit "${RC:-0}"')
    return "\n".join(lines)


def db_load_bash(cli: list[str], container: str, dbtype: str, user: str, dump: str) -> str:
    """Bash that loads a .sql.gz dump into a running database container. Postgres: the search_path fix first; it
    runs on past errors (a whole-server dump re-creates roles that exist — those are fine) but every OTHER error is
    counted, and any makes it fail: a partly loaded database is never reported as restored."""
    q = shlex.quote
    c = " ".join(q(x) for x in cli)
    if dbtype == "postgres":
        # (in a subshell of its own: its names never touch the caller's — a stack restore collects failures in RC;
        # psql's lines are shown as they come (a big load never looks hung) and kept, to count the errors after)
        return ("( L=$(mktemp) || exit 1; "
                f"{{ gunzip -c {q(dump)} | sed {q(PG_SEARCH_PATH_FIX)} | {c} exec -i {q(container)} psql "
                f"--username={q(user or 'postgres')} --dbname=postgres --quiet --set ON_ERROR_STOP=0 2>&1; "
                'echo "$?" > "$L.rc"; } | tee "$L"; '
                'R=$(cat "$L.rc" 2>/dev/null || echo 1); '
                "E=$(grep 'ERROR:' \"$L\" | grep -vE 'role .* already exists|current user cannot be dropped'); "
                'rm -f "$L" "$L.rc"; '
                'if [ "$R" != 0 ] || [ -n "$E" ]; then '
                'echo "!!! the database was not loaded cleanly:"; printf "%s\\n" "$E" | head -n 20; exit 1; fi )')
    if (user or "root") == "root":
        inner = 'M=$(command -v mariadb || command -v mysql); MYSQL_PWD="${MYSQL_ROOT_PASSWORD:-$MARIADB_ROOT_PASSWORD}" exec "$M" -uroot'
    else:
        inner = ('M=$(command -v mariadb || command -v mysql); MYSQL_PWD="${MYSQL_PASSWORD:-$MARIADB_PASSWORD}" '
                 f'exec "$M" -u{shlex.quote(user)}')
    return f"gunzip -c {q(dump)} | {c} exec -i {q(container)} sh -c {q(inner)}"


# "Is the database there to be used?", asked inside its container: over TCP. A first start on an empty folder runs a server of its
# own for a moment, only on the socket: asked there it said yes, and the dump met a wrong password, or was cut off
DB_READY_SH = {
    "postgres": "pg_isready -q -h 127.0.0.1",
    "mysql": ("A=$(command -v mariadb-admin || command -v mysqladmin); export MYSQL_PWD=\"${MYSQL_ROOT_PASSWORD:-$MARIADB_ROOT_PASSWORD}\"; "
              "\"$A\" -h 127.0.0.1 --protocol=tcp -uroot --silent ping || "
              # (a newer MariaDB client refuses a certificate it can't check, before it's told anything)
              "\"$A\" --skip-ssl -h 127.0.0.1 --protocol=tcp -uroot --silent ping"),
}


def compose_siblings(cli: list[str], container: str) -> list[str] | None:
    """The other running containers of the same compose project (the app that uses the database). None: couldn't be asked."""
    rc, proj = _run_quiet(cli + ["inspect", "-f", '{{index .Config.Labels "com.docker.compose.project"}}', container],
                          timeout=20)
    proj = proj.strip()
    if rc != 0:
        return None
    if not proj or proj == "<no value>":
        return []
    rc, out = _run_quiet(cli + ["ps", "--filter", f"label=com.docker.compose.project={proj}", "--format",
                                "{{.Names}}"], timeout=20)
    return [n for n in out.split() if n and n != container] if rc == 0 else None


def snap_restore_cmd(ctx: dict, snap: dict, path: str | None, target: str, original: bool,
                     overwrite: str = "") -> tuple[list[str], dict]:
    """Command (and environment) to restore a whole restore point or one path from it."""
    kind = ctx.get("kind")
    q = shlex.quote
    env = _ctx_env(ctx)
    if kind == "borg":
        rel = path.lstrip("/") if path else ""
        dest = "/" if original else target
        os.makedirs(dest, exist_ok=True) if not original else None
        return ["sh", "-c", f"cd {q(dest)} && borg extract --list ::{q(snap['id'])}" + (f" {q(rel)}" if rel else "")], env
    if kind == "kopia":
        src = (snap.get("paths") or ["/"])[0].rstrip("/") or "/"
        p = path or src
        rel = kopia_rel(snap, p)
        if rel is None:
            raise ValueError(f"{p} isn't in this backup — it holds {src}. Open that folder and restore from there.")
        dest = p if original else os.path.join(target, p.lstrip("/"))
        if overwrite == "never":
            # (Kopia stops at the first file that's there already: the missing ones after it never came back. It goes on with
            # --ignore-errors — and then always ends "fine", so its own words decide: anything but "already exists" is a failure)
            return ["bash", "-c", 'mkdir -p -- "$1" || exit 1; shift; O=$(mktemp) || exit 1; "$@" 2>&1 | tee "$O"; R=${PIPESTATUS[0]}; '
                    'if tr "\\r" "\\n" < "$O" | grep -iE "error|fail|denied" | grep -vE "^(Restored|Restoring|Processed) " | '
                    'grep -viqE "already exist|not overwrite existing"; then R=1; fi; rm -f "$O"; exit $R', "bash",
                    os.path.dirname(dest) or "/", "kopia", "snapshot", "restore", "--no-overwrite-files",
                    "--no-overwrite-symlinks", "--ignore-errors",
                    snap["root"] + rel, dest], env
        flags: list[str] = []
        # (Kopia makes no folders for a single file: without them it failed, and every restore drill with it)
        return ["sh", "-c", 'mkdir -p -- "$1" && shift && exec "$@"', "sh", os.path.dirname(dest) or "/",
                "kopia", "snapshot", "restore", *flags, snap["root"] + rel, dest], env
    if kind == "tar":
        # the base this archive was made with (worked out when it was listed), else the job's current one
        base = tar_snap_base(ctx, snap["id"])
        member = os.path.relpath(path, base) if path else ""
        dest = base if original else os.path.join(target, base.lstrip("/"))
        # (what the job keeps comes back too: without it the next backup held no ACLs and attributes either)
        keep = (" --acls --xattrs" if ctx.get("keep_extra") else "") + (" --skip-old-files" if overwrite == "never" else "")   # (--keep-old-files would count each one as an error)
        # (pipefail: a damaged archive — gzip's checksum, gpg's "manipulated" — is a failure, never "done")
        return ["bash", "-c", f"set -o pipefail; mkdir -p {q(dest)} && " + _tar_pipeline(ctx, snap["id"]) +
                # (--no-unquote: the name is the real one, as listed and decoded — tar would decode a \\n in it again;
                # -- : a name starting with - is never read as an option)
                f" | tar -x{keep} --no-unquote -C {q(dest)} -f -" + (f" -- {q(member)}" if member else "")], env
    raise ValueError(kind)


def restic_file_meta(ctx: dict, sid: str, path: str) -> tuple[str, str] | None:
    """(permissions as chmod wants them, date) of one file in a snapshot — a dump carries only its contents, and a
    private key came back readable by others. Never a set-uid bit. None when it can't be told."""
    rc, out = _run_quiet(restic_ctx_cmd(ctx, "ls", "--json", sid, path), timeout=600)
    n = next((x for x in restic_json_lines(out) if x.get("path") == path), None) if rc == 0 else None
    try:
        return f"{int(n['mode']) & 0o777:04o}", str(n["mtime"])
    except (TypeError, KeyError, ValueError):
        return None


def mine_restore_cmd(ctx: dict, sid: str, path: str | None, is_dir: bool, t: str, ovw: str = "always") -> list[str]:
    """A root-run restore whose files become yours: root only READS the backup (restic dump); the files are written
    by you — root never writes into your folder (a link put there mid-restore could aim its writes elsewhere), and
    nothing already in the folder changes owner. ovw: never / if-newer / always (if-changed counts as always)."""
    q = shlex.quote
    keep = {"never": " --skip-old-files", "if-newer": " --keep-newer-files"}.get(ovw, "")
    if path and not is_dir:
        # one item: its parent folder's dump, only this member (keeps a link a link, its mode and
        # date). A plain file is dumped by itself when it may simply be replaced (no need to stream
        # the whole folder) — into a .part file first: a failed restore never empties the old one
        dst = os.path.join(t, path.lstrip("/"))
        member = path.lstrip("/")
        parent = os.path.dirname(path.rstrip("/")) or "/"
        from_parent = (shlex.join(restic_ctx_cmd(ctx, "dump", "--archive", "tar", sid, parent)) +
                       # (--no-unquote: the name is the real one — tar would read a \\t or \\n in it as a tab or a line break)
                       f" | tar -x{keep} --no-unquote -C {q(t)} -f - -- {q(member)}")
        meta = restic_file_meta(ctx, sid, path) if ovw != "if-newer" else None
        script = ["set -o pipefail", f"D={q(dst)}", 'mkdir -p -- "$(dirname -- "$D")" || exit 1']
        if ovw == "never":
            script.append('{ [ -e "$D" ] || [ -L "$D" ]; } && exit 0')
        if ovw == "if-newer":
            script.append(from_parent)
        else:
            script += ['E=$(mktemp) || exit 1',
                       # (only yours while it's written; its own permissions come after)
                       'rm -f -- "$D.part"',
                       f'if ( umask 077; {shlex.join(restic_ctx_cmd(ctx, "dump", sid, path))} > "$D.part" ) 2>"$E"; then',
                       f'    chmod {meta[0]} "$D.part" && touch -d {q(meta[1])} "$D.part"' if meta else
                       '    echo "ℹ️ Its permissions and date could not be read from the backup: only you can open this file '
                       '(chmod changes that)."',
                       '    mv -f -- "$D.part" "$D"; R=$?',
                       'elif grep -qi "symlink" "$E"; then   # a link: from its folder',
                       f'    rm -f -- "$D.part"; {from_parent}; R=$?',
                       'else', '    R=1; rm -f -- "$D.part"; cat "$E" >&2', 'fi',
                       'rm -f -- "$E"', 'exit $R']
        return (["bash", "-c", "\n".join(script)])
    else:
        return (["bash", "-c", "set -o pipefail; " +
                     shlex.join(restic_ctx_cmd(ctx, "dump", "--archive", "tar", sid, path or "/")) +
                     f" | tar -x{keep} -C {q(t)} -f -" +
                     # (an empty folder has no entry of its own in the dump: made here)
                     (f" && mkdir -p -- {q(os.path.join(t, path.lstrip('/')))}" if path else "")])

RESTIC_CTX_PLAIN_ENV = ("RCLONE_CONFIG", "RESTIC_CACHE_DIR", "RESTIC_PROGRESS_FPS")


def _has_login(addr: str) -> bool:
    """rest:https://user:pw@host/…, s3:https://key:secret@… — an address with a login in it."""
    return bool(re.search(r"://[^/@\s]*:[^/@\s]*@", addr or ""))


def _private_env_file(values: dict) -> str:
    """A file only you can read (in your runtime folder: memory, gone at log-out) holding these settings for a
    command to read when it runs. The same settings always give the same file. "" if it couldn't be written."""
    body = "".join(f"{k}={shlex.quote(str(v))}\n" for k, v in sorted(values.items())
                   if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k))
    name = hashlib.sha256(body.encode()).hexdigest()[:20] + ".env"
    rt = os.environ.get("XDG_RUNTIME_DIR")
    # (no runtime folder — cron, some SSH logins — or one that can't be written: memory (/dev/shm) in a folder of
    # yours, else — someone else made that folder first — your private settings folder; never in config backups,
    # files older than a day removed. Each place is tried in turn until the file is written)
    bases = ([Path(rt)] if rt and os.path.isdir(rt) else []) + \
        [Path("/dev/shm") / f"backupmanager-{os.getuid()}", CONFIG_DIR / "run"]
    for base in bases:
        try:
            if base != Path(rt or "/nonexistent"):
                base.mkdir(mode=0o700, parents=base.parent == CONFIG_DIR, exist_ok=True)
                if base.is_symlink() or base.stat().st_uid != os.getuid():
                    continue
                os.chmod(base, 0o700)
                for old in (base / "backupmanager-env").glob("*.env"):
                    # (only tidying: another command removing the same old file at once is no reason to put this one on disk)
                    with contextlib.suppress(OSError):
                        if time.time() - old.stat().st_mtime > 86400:
                            old.unlink()
            d = base / "backupmanager-env"
            d.mkdir(mode=0o700, exist_ok=True)
            if d.is_symlink() or d.stat().st_uid != os.getuid():
                continue
            os.chmod(d, 0o700)
            f = d / name
            if not f.exists():
                # (a name of its own: two commands writing the same settings at once never share a half-written file)
                fd, part = tempfile.mkstemp(dir=d, prefix=".part-")
                try:
                    with os.fdopen(fd, "w") as fh:
                        fh.write(body)
                    os.replace(part, f)
                except OSError:
                    with contextlib.suppress(OSError):
                        os.unlink(part)
                    raise
            return str(f)
        except OSError:
            continue
    return ""


def restic_ctx_cmd(ctx: dict, *args: str) -> list[str]:
    """A restic command for a repository context (user job or root-run migrated plan). Login settings (cloud keys,
    a rest-server address with its password) are read from the context's login file when the command runs — never
    put on the command line, where `ps`, sudo's log, the screen and the activity log would show them."""
    if ctx.get("sudo") or ctx.get("br_job"):      # (a plan's: the repair and the drill run as root already, without sudo in front)
        why = root_restic_problem(ctx.get("flags"), ctx.get("repo_id") or ctx.get("repo") or "")
        if why:      # (a command that only says so, and fails: whoever runs it shows it like any other error of restic's)
            return ["sh", "-c", 'printf "%s\\n" "$1" >&2; exit 1', "refused", why]
    # a repository address with a login in it (rest:https://user:pw@…) is read from root's private copy of it
    env = [f"RESTIC_REPOSITORY_FILE={ctx['repo_file']}" if ctx.get("repo_file") else f"RESTIC_REPOSITORY={ctx['repo']}",
           f"RESTIC_PASSWORD_FILE={ctx['pass_file']}"]
    pre = ["sudo", "-n", "env"] if ctx.get("sudo") else ["env"]
    secret = {k: v for k, v in (ctx.get("env") or {}).items() if k not in RESTIC_CTX_PLAIN_ENV}
    if not ctx.get("sudo") and not ctx.get("repo_file") and (_has_login(ctx.get("repo") or "") or
                                                             (secret and not ctx.get("env_file"))):
        # yours, with a login in the address or keys and no login file: they go in a private file of yours that the
        # command reads when it runs (never on its command line)
        f = _private_env_file({**({} if ctx.get("env_file") else secret), "RESTIC_REPOSITORY": ctx.get("repo") or ""})
        if f:
            plain = [f"{k}={v}" for k, v in (ctx.get("env") or {}).items() if k in RESTIC_CTX_PLAIN_ENV]
            files = [f] + ([ctx["env_file"]] if ctx.get("env_file") else [])
            return (pre + [f"RESTIC_PASSWORD_FILE={ctx['pass_file']}"] + plain +
                    ["sh", "-c", 'n=$1; shift; while [ "$n" -gt 0 ]; do if [ -r "$1" ]; then set -a; . "$1"; set +a; '
                     'fi; shift; n=$((n-1)); done; exec restic "$@"', "restic-ctx", str(len(files)), *files,
                     *ctx.get("flags", []), *args])
        # (never on to the plain command below: that would put the login where `ps` and the logs show it)
        return ["sh", "-c", 'printf "%s\\n" "$1" >&2; exit 1', "refused",
                "Not run: this repository's login couldn't be put in a private file (your runtime folder, /dev/shm "
                "and the settings folder couldn't be written), and it never goes on a command line, where others "
                "could see it. Free some space or check those folders' permissions, then try again."]
    if ctx.get("env_file"):
        env += [f"{k}={v}" for k, v in (ctx.get("env") or {}).items() if k in RESTIC_CTX_PLAIN_ENV]
        # (root's commands: the login file never decides the password, the repository or the cache — what was set
        # here stays. Yours: as written — a rest-server login file sets the address WITH its login on purpose)
        load = ('f=$1; shift; if [ -r "$f" ]; then set -a; . "$f"; set +a; fi; exec restic "$@"' if not ctx.get("sudo") else
                'P=$RESTIC_PASSWORD_FILE; R=${RESTIC_REPOSITORY:-}; RF=${RESTIC_REPOSITORY_FILE:-}; C=${RESTIC_CACHE_DIR:-}; X=${RCLONE_CONFIG:-}; '
                'f=$1; shift; if [ -r "$f" ]; then set -a; . "$f"; set +a; fi; '
                # (nor rclone's settings: an old login file can still name a config of yours)
                'if [ -n "$X" ]; then export RCLONE_CONFIG="$X"; else unset RCLONE_CONFIG; fi; '
                'unset RESTIC_PASSWORD RESTIC_PASSWORD_COMMAND RESTIC_CACHE_DIR; export RESTIC_PASSWORD_FILE="$P"; '
                'if [ -n "$RF" ]; then export RESTIC_REPOSITORY_FILE="$RF"; unset RESTIC_REPOSITORY; '
                'else export RESTIC_REPOSITORY="$R"; unset RESTIC_REPOSITORY_FILE; fi; '
                '[ -n "$C" ] && export RESTIC_CACHE_DIR="$C"; exec restic "$@"')
        return pre + env + ["sh", "-c", load, "restic-ctx", ctx["env_file"], *ctx.get("flags", []), *args]
    env += [f"{k}={v}" for k, v in (ctx.get("env") or {}).items()]
    return pre + env + ["restic", *ctx.get("flags", []), *args]


def restic_env_run(env: dict, args: list[str], sudo: bool, timeout: float = 300, flags: list[str] | None = None) -> tuple[int, str]:
    """restic with settings that may hold secrets (a repository address with its login, cloud keys): given to it
    through its environment — as root, on stdin — never on the command line, where `ps` and sudo's log show them.
    flags: the plan's own options (root's are looked at first, like its environment)."""
    if sudo:
        why = root_restic_problem(flags, env.get("RESTIC_REPOSITORY") or "", env)
        if not why and env.get("RCLONE_CONFIG") and not root_may_read(env["RCLONE_CONFIG"]):
            why = f"not run as root: the rclone config {env['RCLONE_CONFIG']} isn't root's alone"
        if why:
            return 1, why
    args = [*(flags or []), *args]
    env = {k: str(v) for k, v in env.items() if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k)}
    if not sudo or os.geteuid() == 0:
        return _run_quiet(["restic", *args], timeout=timeout, env=env)
    text = "".join(f"export {k}={shlex.quote(v)}\n" for k, v in env.items())
    return _run_quiet(["sudo", "-n", "sh", "-c", 'eval "$(cat)"; exec restic "$@"', "restic", *args],
                      timeout=timeout, input=text)


_RESTIC_VER: tuple | None = None


_TOOL_VER: dict[str, tuple] = {}


def tool_version(tool: str) -> tuple:
    """(major, minor, patch) of an installed tool, () when it isn't installed or can't say (cached)."""
    if tool not in _TOOL_VER:
        rc, out = _run_quiet([tool, "version"] if tool in ("rclone", "restic") else [tool, "--version"], timeout=15) \
            if shutil.which(tool) else (1, "")
        m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", out or "")
        _TOOL_VER[tool] = tuple(int(x or 0) for x in m.groups()) if rc == 0 and m else ()
    return _TOOL_VER[tool]


# what a job needs from the tool it runs (checked when the job is saved — not found out by a failing run)
TOOL_MINIMUMS = [
    ("sync", lambda j: j.get("mode") == "bisync" and j.get("tool", "rclone") == "rclone", "rclone", (1, 66),
     "two-way sync (bisync's --resync-mode, --conflict-resolve and --recover)"),
    # (Ubuntu 22.04 ships restic 0.12: no copy --from-repo, and it can't open repositories newer restic makes)
    ("restic", lambda j: any(r.get("mode") == "copy" for r in restic_repos(j)), "restic", (0, 14),
     "copying snapshots to a second repository"),
]


def job_tool_problem(kind: str, job: dict) -> str | None:
    """⚠️ text when the installed tool is too old for what this job does (None = fine, or not installed / unknown)."""
    for k, applies, tool, need, what in TOOL_MINIMUMS:
        if k == kind and applies(job):
            have = tool_version(tool)
            if have and have < need:
                return (f"{tool} {'.'.join(map(str, have))} is older than {'.'.join(map(str, need))}, which {what} "
                        f"needs — this job would fail at every run. Update {tool} (⚙️ System › Programs This App Uses), then "
                        "run it.")
    if kind == "borg" and (tool_version("borg") or (0,)) >= (2,):
        # (Borg 2 changed its commands and repository format: these scripts are written for Borg 1.x)
        return ("the borg command here is Borg 2 — its commands and repositories differ from Borg 1.x, which this "
                "job's script is written for: it would fail at every run. Install Borg 1.4 as 'borg' (Borg 2 can "
                "live next to it as 'borg2').")
    return None


def restic_version() -> tuple:
    global _RESTIC_VER
    if _RESTIC_VER is None:
        rc, out = _run_quiet(["restic", "version"], timeout=15)
        m = re.search(r"restic (\d+)\.(\d+)\.(\d+)", out)
        _RESTIC_VER = tuple(int(x) for x in m.groups()) if m else (0, 0, 0)
    return _RESTIC_VER


def restic_json_lines(out: str) -> list[dict]:
    rows = []
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
    return rows


class SnapshotBrowserModal(ModalScreen[None]):
    """Browse a restic repository's snapshots and their files; restore a whole snapshot, a folder or a file."""

    BINDINGS = [Binding("escape", "close", "Close"), Binding("backspace", "up", "Up a folder", show=False)]

    def __init__(self, ctx: dict):
        super().__init__()
        self.ctx = ctx
        self.snaps: list[dict] = []
        self.snap: dict | None = None
        self.cwd = "/"
        self.entries: list[dict] = []
        self.loading = False

    def compose(self) -> ComposeResult:
        with Container(id="snap-box"):
            yield Label(f"📜 Snapshots — {self.ctx['label']}", classes="modal-title")
            with Horizontal(id="snap-panes"):
                with Vertical(id="snap-left"):
                    yield Label("1. Pick a snapshot (newest first):", classes="section-header")
                    yield DataTable(id="snap-list")
                with Vertical(id="snap-right"):
                    yield Label("", id="snap-path", classes="section-header")
                    yield DataTable(id="snap-files")
            yield Label("⏳ Reading the snapshots…", id="snap-status")
            with Horizontal(classes="modal-buttons"):
                yield Button("📂 Open Folder", variant="primary", id="snap-open")
                yield Button("⬆ Up", id="snap-up")
                yield Button("♻️ Restore Selected…", variant="warning", id="snap-restore-sel")
                yield Button("♻️ Restore Whole Snapshot…", variant="warning", id="snap-restore-all")
                yield Button("🔎 Find a File…", id="snap-find")
                yield Button("⚖️ Compare…", id="snap-compare")
                yield Button("🔄 Refresh", id="snap-refresh")
                yield Button("Close", variant="primary", id="snap-close")

    def on_mount(self) -> None:
        sl = self.query_one("#snap-list", DataTable)
        sl.add_columns("ID", "Date", "Host", "Paths", "Tags", "Size")
        sl.cursor_type = "row"
        sf = self.query_one("#snap-files", DataTable)
        sf.add_columns("Name", "Type", "Size", "Modified")
        sf.cursor_type = "row"
        self.load_snapshots()

    def status(self, text: str) -> None:
        try:
            self.query_one("#snap-status", Label).update(text)
        except Exception:
            pass

    def load_snapshots(self) -> None:
        self.status("⏳ Reading the snapshots…")

        def work_() -> None:
            try:
                snaps, err = snap_list(self.ctx)
            except Exception as e:  # missing tool, timeout…
                snaps, err = None, str(e)
            self.app.call_from_thread(self._snaps_loaded, snaps, err)

        self.run_worker(work_, thread=True, group="snap-list", exclusive=True)

    def _snaps_loaded(self, snaps: list | None, err: str) -> None:
        if snaps is None:
            # (the plain reason and what to do first — the tool's own last line after it, for the details)
            last = (err.strip().splitlines() or ["restic failed"])[-1][:200]
            self.status("❌ " + (failure_hint(err) or "Couldn't open this backup.") + f"  [dim]({escape_markup(last)})[/dim]")
            return
        self.snaps = sorted(snaps, key=lambda x: x.get("time", ""), reverse=True)
        sl = self.query_one("#snap-list", DataTable)
        sl.clear()
        for sn in self.snaps:
            size = sn.get("size")
            sl.add_row(sn.get("short_id", sn.get("id", "")[:8]), sn.get("time", "")[:16].replace("T", " "),
                       sn.get("hostname", ""), ", ".join(sn.get("paths", []))[:50], ", ".join(sn.get("tags") or [])[:30],
                       human_size(size) if size else "")
        if not self.snaps:
            self.status("This repository has no snapshots yet.")
            return
        self.status(f"⚠️ {len(self.snaps)} snapshot(s). {escape_markup(err)}" if err else
                    f"{len(self.snaps)} snapshot(s). Open one to see its files.")
        self.open_snapshot(self.snaps[0])

    def open_snapshot(self, sn: dict) -> None:
        self.snap = sn
        paths = sn.get("paths") or ["/"]
        start = paths[0] if len(paths) == 1 else os.path.commonpath(paths) or "/"
        self.list_dir(start)

    def list_dir(self, path: str) -> None:
        if not self.snap:
            return
        self.cwd = path
        self.query_one("#snap-path", Label).update(
            f"2. Files in {self.snap.get('short_id', '')} ({self.snap.get('time', '')[:16].replace('T', ' ')}): {path}")
        slow = self.ctx.get("kind") in ("borg", "tar") and \
            f"{self.ctx.get('kind')}|{self.ctx.get('repo')}|{self.snap['id']}" not in _SNAP_TREE_CACHE and self.snap["id"] not in (self.ctx.get("partial") or {})
        self.status(f"⏳ Listing {path}…" + (" (reading the whole archive once — this can take a while)" if slow else ""))
        self.loading = True
        snap = self.snap

        def work_() -> None:
            try:
                nodes, err = snap_ls(self.ctx, snap, path)
            except Exception as e:
                nodes, err = [], str(e)
            self.app.call_from_thread(self._dir_loaded, path, nodes, err)

        self.run_worker(work_, thread=True, group="snap-ls", exclusive=True)

    def _dir_loaded(self, path: str, nodes: list[dict], err: str) -> None:
        self.loading = False
        if path != self.cwd:
            return
        base = path.rstrip("/") or "/"
        kids = [n for n in nodes if (n["path"].rstrip("/") or "/") != base and
                os.path.dirname(n["path"].rstrip("/")) == base]
        kids.sort(key=lambda n: (n.get("type") != "dir", n.get("name", "").lower()))
        self.entries = kids
        sf = self.query_one("#snap-files", DataTable)
        sf.clear()
        for n in kids:
            t = n.get("type", "")
            sf.add_row(("📁 " if t == "dir" else "📄 " if t == "file" else "🔗 ") + n.get("name", ""), t,
                       human_size(n.get("size", 0)) if t == "file" else "", str(n.get("mtime", ""))[:16].replace("T", " "))
        if err and kids:      # (half a list is never shown as all there is)
            self.status(f"⚠️ This list may not be complete: the backup couldn't be read to its end ([dim]"
                        f"{escape_markup((err.strip().splitlines() or ['no reason given'])[-1][:200])}[/dim]). What's listed "
                        "can be restored as far as it's readable.")
        elif err:
            self.status("❌ " + (err.strip().splitlines() or ["restic ls failed"])[-1][:200])
        else:
            want = getattr(self, "_select_after_load", None)
            if want:
                self._select_after_load = None
                idx = next((i for i, n in enumerate(kids) if n.get("name") == want), None)
                if idx is not None:
                    sf.move_cursor(row=idx)
                    sf.focus()
            nd = sum(1 for n in kids if n.get("type") == "dir")
            self.status(f"{nd} folder(s), {len(kids) - nd} file(s). Click a 📁 folder twice (or Enter / 📂 Open Folder) "
                        "to go in, ⬆ Up to go back. Select any file or folder and press ♻️ Restore Selected.")

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        # Moving through the snapshot list opens the highlighted snapshot after a short pause.
        if event.data_table.id != "snap-list":
            return
        i = event.cursor_row
        if not (0 <= i < len(self.snaps)) or (self.snap is not None and self.snaps[i] is self.snap):
            return
        if getattr(self, "_hl_timer", None):
            self._hl_timer.stop()
        self._hl_timer = self.set_timer(0.5, lambda: self.open_snapshot(self.snaps[i]))

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        if event.data_table.id == "snap-list":
            i = event.cursor_row
            if 0 <= i < len(self.snaps):
                self.open_snapshot(self.snaps[i])
        elif event.data_table.id == "snap-files":
            i = event.cursor_row
            if 0 <= i < len(self.entries) and self.entries[i].get("type") == "dir":
                self.list_dir(self.entries[i]["path"])

    # --- find a file across all snapshots (restic) ---
    def find_dialog(self) -> None:
        if self.ctx.get("kind", "restic") != "restic":
            self.status("Searching across snapshots is available for restic; browse the folders instead.")
            return
        fields = [{"kind": "input", "id": "pat", "label": "File or folder name (wildcards allowed, e.g. *.jpg, "
                                                        "invoice-2024*, config.xml):", "value": ""},
                  {"kind": "checkbox", "id": "icase", "value": True, "label": "Ignore upper / lower case"}]

        def go(v: dict | None) -> None:
            if not v or not v["pat"].strip():
                return
            self.status(f"🔎 Searching every snapshot for {v['pat'].strip()}…")
            args = ["find", "--json", *self.ctx.get("filter", [])] + (["--ignore-case"] if v["icase"] else []) + \
                ["--", find_pattern(v["pat"], restic=True, part=False)]

            def work_() -> None:
                rc, out = _run_quiet(restic_ctx_cmd(self.ctx, *args), timeout=3600)
                try:
                    res = json.loads(out[out.index("["):]) if "[" in out else []
                except ValueError:
                    res = []
                self.app.call_from_thread(self._find_done, res, out if rc != 0 else "")

            self.run_worker(work_, thread=True, group="snap-find", exclusive=True)

        self.app.push_screen(FormModal("🔎 Find in all snapshots", fields, "Search", "primary"), go)

    def _find_done(self, res: list, err: str) -> None:
        by_id = {sn["id"]: sn for sn in self.snaps}
        items = []
        for block in res if isinstance(res, list) else []:
            sid = block.get("snapshot", "")
            sn = by_id.get(sid) or next((x for x in self.snaps if x["id"].startswith(sid)), None)
            when = (sn or {}).get("time", "")[:16].replace("T", " ")
            for m in block.get("matches", [])[:200]:
                items.append((f"{when}  {sid[:8]}  {m.get('path', '')}"[:150], f"{sid}|{m.get('path', '')}"))
        if not items:
            self.status("Nothing found." if not err else "❌ " + (err.strip().splitlines() or ["search failed"])[-1][:160])
            return
        why = escape_markup((err.strip().splitlines() or [""])[-1][:160])
        self.status(f"Found {len(items)} match(es)." + (f"  ⚠️ Not everything could be searched: [dim]{why}[/dim]" if err else ""))

        def chosen(v: str | None) -> None:
            if not v:
                return
            sid, path = v.split("|", 1)
            sn = by_id.get(sid) or next((x for x in self.snaps if x["id"].startswith(sid)), None)
            if not sn:
                return
            self.snap = sn
            self._select_after_load = os.path.basename(path.rstrip("/"))
            self.list_dir(os.path.dirname(path.rstrip("/")) or "/")

        self.app.push_screen(ActionMenuModal(items[:300], None, "🔎 Matches — pick one to open its folder"), chosen)

    # --- compare two snapshots ---
    def compare_dialog(self) -> None:
        kind = self.ctx.get("kind", "restic")
        if kind not in ("restic", "borg"):
            self.status("Comparing is available for restic and borg.")
            return
        if not self.snap:
            self.status("Open a snapshot first.")
            return
        others = [(f"{x.get('time', '')[:16].replace('T', ' ')}  {x.get('short_id', '')}", x["id"])
                  for x in self.snaps if x is not self.snap]
        if not others:
            self.status("There's only one snapshot.")
            return

        def chosen(other: str | None) -> None:
            if not other:
                return
            a = next(x for x in self.snaps if x["id"] == other)
            older, newer = sorted([a, self.snap], key=lambda x: x.get("time", ""))
            self.status("⚖️ Comparing…")

            def work_() -> None:
                if kind == "restic":
                    rc, out = _run_quiet(restic_ctx_cmd(self.ctx, "diff", older["id"], newer["id"]), timeout=3600)
                else:
                    rc, out = _run_quiet(["borg", "diff", f"::{older['id']}", newer["id"]], env=_ctx_env(self.ctx), timeout=3600)
                title = f"⚖️ {older.get('short_id', '')} ({older.get('time', '')[:16]}) → {newer.get('short_id', '')} ({newer.get('time', '')[:16]})"
                self.app.call_from_thread(self.app._show_text, title, out.strip() or "No differences.")
                self.app.call_from_thread(self.status, "" if rc == 0 else "⚠️ The comparison reported a problem.")

            self.run_worker(work_, thread=True, group="snap-diff", exclusive=True)

        self.app.push_screen(ActionMenuModal(others, None, f"⚖️ Compare {self.snap.get('short_id', '')} with…"), chosen)

    def action_up(self) -> None:
        if self.cwd != "/":
            self.list_dir(os.path.dirname(self.cwd.rstrip("/")) or "/")

    def action_close(self) -> None:
        self.dismiss(None)

    def selected_entry(self) -> dict | None:
        sf = self.query_one("#snap-files", DataTable)
        if sf.cursor_row is not None and 0 <= sf.cursor_row < len(self.entries):
            return self.entries[sf.cursor_row]
        return None

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        bid = event.button.id
        if bid == "snap-close":
            self.dismiss(None)
        elif bid == "snap-up":
            self.action_up()
        elif bid == "snap-open":
            e = self.selected_entry()
            if e and e.get("type") == "dir":
                self.list_dir(e["path"])
            else:
                self.status("Select a folder (📁) in the right-hand list first.")
        elif bid == "snap-refresh":
            self.ctx.pop("partial", None)      # (an archive that couldn't be read to its end: read again)
            self.load_snapshots()
        elif bid == "snap-find":
            self.find_dialog()
        elif bid == "snap-compare":
            self.compare_dialog()
        elif bid in ("snap-restore-sel", "snap-restore-all"):
            if not self.snap:
                self.status("Open a snapshot first.")
                return
            if bid == "snap-restore-all":
                if self.ctx.get("kind") == "tar" and not tar_base_known(self.ctx, self.snap["id"]):
                    # (an archive made when the job had other folders would be put in the wrong place)
                    self.status("⏳ This archive is still being read — where its files belong isn't known yet. Press it again when "
                                "the list is here." if self.loading else "❌ This archive couldn't be read, so where its files "
                                "belong isn't known. Pick another one, or 🔄 Refresh to try again.")
                    return
                self.app._snapshot_restore(self.ctx, self.snap, None, True)
                return
            e = self.selected_entry()
            if not e:
                self.status("Select a file or folder in the right-hand list first.")
                return
            self.app._snapshot_restore(self.ctx, self.snap, e["path"], e.get("type") == "dir")


class JobChecklistModal(ModalScreen[list[str] | None]):
    """Tick the jobs to run (or run them all). Returns the chosen keys."""

    BINDINGS = [Binding("escape", "close", "Close")]

    def __init__(self, title: str, items: list[tuple[str, str]], preselected: set[str] | None = None,
                 hint: str = "Tick the jobs to run — they run one after another, each in the progress window.",
                 ok_label: str = "▶ Run Selected", all_label: str | None = "▶▶ Run All"):
        super().__init__()
        self.title_text = title
        self.items = items
        self.pre = preselected or set()
        self.hint, self.ok_label, self.all_label = hint, ok_label, all_label

    def compose(self) -> ComposeResult:
        with Container(id="modal-box-wide"):
            yield Label(self.title_text, classes="modal-title")
            yield Label(f"[dim]{self.hint}[/dim]")
            with VerticalScroll(id="jobcheck-list"):
                for i, (lbl, key) in enumerate(self.items):
                    yield Checkbox(lbl, value=key in self.pre, id=f"jc-{i}")
            with Horizontal(classes="modal-buttons"):
                yield Button(self.ok_label, variant="success", id="jc-run")
                if self.all_label:
                    yield Button(self.all_label, variant="primary", id="jc-all")
                yield Button("Cancel", id="jc-cancel")

    def on_mount(self) -> None:
        boxes = list(self.query(Checkbox))
        if boxes:
            boxes[0].focus()

    def action_close(self) -> None:
        self.dismiss(None)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "jc-cancel":
            self.dismiss(None)
        elif event.button.id == "jc-all":
            self.dismiss([k for _l, k in self.items])
        else:
            chosen = [self.items[i][1] for i, cb in enumerate(self.query(Checkbox)) if cb.value]
            if not chosen:
                self.app.notify("Tick at least one.", severity="warning")
                return
            self.dismiss(chosen)


# restic messages that mean the index (the repository's table of contents) needs repairing
RESTIC_REPAIR_RE = re.compile(
    r"repair index|rebuild-index|not referenced in any index|(unable to|error:?|failed to) load(ing)? index|"
    r"error loading index|index .{0,40}(damaged|invalid|corrupt|broken)|not found in (the )?index|"
    r"blob .{0,80}not found|missing pack|incomplete pack|pack .{0,80}(missing|not found)|"
    r"repair snapshots", re.I)


def task_word(title: str) -> str:
    """What a progress window is running, for its Cancel button: 'Check', 'Restore', 'Backup'…"""
    t = title.lower()
    for keys, word in ((("check",), "Check"), (("drill",), "Drill"), (("restor",), "Restore"), (("unlock",), "Unlock"),
                       (("testing", "test "), "Test"), (("prune",), "Prune"), (("repair",), "Repair"), (("sync",), "Sync"),
                       (("backup", "backing up", "back up"), "Backup"),
                       (("uploading", "downloading", "copying"), "Transfer")):
        if any(k in t for k in keys):
            return word
    return ""


# a failed run's last lines → what it means and where to fix it (the commonest causes; checked in this order)
FAILURE_HINTS = [
    (r"SKIPPED: Another|already (running|in progress)",
     "An earlier run of this job is still going — wait for it to finish (or stop it under Active / Running jobs), "
     "then run it again."),
    (r"would be deleted|deletions held|too many deletes|everything in path \d was deleted",
     "Deletions are held for you — Enter on the job → 🗑 Approve (or bring the files back)."),
    (r"no \.sync marker|\.sync marker (LOST|REPLACED)|marker (is )?(missing|gone|lost)",
     "A .sync safety marker is missing or different — a drive not plugged in, or a new folder. If the folder is "
     "right: Enter on the job → 🧷 .sync Markers → create it."),
    (r"is a link \(to", "A source folder is a link — open the job (✏️ Edit) and Save: it switches to the real folder."),
    (r"set RCLONE_CONFIG_PASS|unable to decrypt configuration|couldn.t decrypt configuration",
     "The rclone settings are encrypted and a run on its own can't type the password — store it for those jobs "
     "(🩺 Doctor → rclone settings), or again if it was changed."),
    (r"wrong password|no key found|incorrect passphrase|invalid (repository )?password|password is incorrect",
     "The password doesn't open this repository — Enter on the job → 🔑 Password & keys."),
    (r"already locked|repository is locked",
     "Another run (or one that was cut off) holds a lock — wait a minute and run it again, or Enter on the job → "
     "🛠 Upkeep → 🔓 Unlock."),
    (r"the repository there is damaged|Data integrity error",
     "Something in this Borg repository is broken (a drive that was full or is failing). Check the drive's health and free some "
     "space. Then, in a terminal: borg check --repair REPOSITORY — it takes out what's broken and keeps the rest. Copy the "
     "repository's folder first if you can."),
    (r"no progress for \d+ minutes in|it got stuck and was stopped",
     "It did nothing for a long time and was stopped — is this computer's own disk full, or does the drive, server or network not "
     "answer? Put that right, then run it again."),
    (r"no space left|quota exceeded|disk full|insufficient free space", "The destination is full — free space there, or keep fewer snapshots."),
    (r"invalid_grant|refresh token.*(expired|invalid)|AADSTS70008|AADSTS700082",
     "The cloud login ran out (unused for a long time, or the app's access was withdrawn) — reconnect it in a terminal: "
     "rclone config reconnect REMOTE: (a Google app in 'testing' mode needs that every 7 days: publish it)."),
    (r"allow-https-downgrade",
     "The server redirects from https to plain http, which rclone 1.76+ refuses — fix the server's address (use its "
     "https address) or its proxy settings."),
    (r"login rejected|" + LOGIN_REFUSED,
     "The cloud login was refused — reconnect the remote: ☁️ Sync & Cloud › Rclone: Remotes → Enter on it."),
    (r"Is there a repository at the following location|unable to open config file|repository .* does not exist|"
     r"Repository .* does not exist|not a valid repository|unable to open repository",
     "The backup can't be found where it should be — is its drive plugged in (and mounted), the server on, the "
     "network up? Then try again."),
    (r"no route to host|connection refused|timed out|could not resolve|network is unreachable|can.t reach",
     "The destination can't be reached — is the drive plugged in, the server on, the network up?"),
    (r"does not exist|directory not found|no such file", "A folder isn't there — a drive not mounted, or a moved "
     "folder. Check the job's folders (✏️ Edit)."),
    (r"permission denied|not allowed to write", "Not allowed to read or write there — the folder's owner or a "
     "read-only drive. 🔐 Ownership & Permissions can help."),
]


def failure_hint(text: str) -> str | None:
    """What a failed run's output most likely means, said in one line with where to fix it (None = not known)."""
    for pat, hint in FAILURE_HINTS:
        # (a folder called "room-403" doesn't mean that the login was refused)
        login = LOGIN_REFUSED in pat
        if re.search(pat, names_taken_out(text) if login else text or "", re.I | (re.M if login else 0)):
            return hint
    return None


class BackupProgressModal(ModalScreen[None]):
    """Live progress of a backup started from the app. Hiding it doesn't stop the backup.

    Whoever tells it something needn't know whether it's there: before it's drawn that's kept and shown once it is, after it was hidden
    it goes nowhere. (Either ended the app: a file copy that finished after its window was hidden, Hide in the moment an update came.)"""

    BINDINGS = [Binding("escape", "hide", "Hide")]

    def __init__(self, title: str, on_cancel=None):
        super().__init__()
        self.title_text = title
        self.done = False
        self.on_cancel = on_cancel
        self._told: tuple | None = None      # (the last progress, and how it ended)
        self._ended: tuple | None = None

    def compose(self) -> ComposeResult:
        with Container(id="modal-box-wide"):
            yield Label(self.title_text, classes="modal-title")
            yield ProgressBar(total=None, show_eta=True, show_percentage=True, id="bp-bar")
            yield Label("Starting…", id="bp-status")
            yield TextArea("", read_only=True, show_line_numbers=False, soft_wrap=True, id="bp-tail")
            yield Label("", id="bp-fix")
            with Horizontal(classes="modal-buttons"):
                yield Button("🔧 Show Me the Job", variant="primary", id="bp-gofix")
                yield Button("Hide (keeps running — press p to reopen)", id="bp-hide")
                yield Button(f"⏹ Cancel {task_word(self.title_text)}".rstrip(), variant="error", id="bp-cancel")

    def set_progress(self, percent: float | None, status: str, tail: list[str]) -> None:
        self._told = (percent, status, tail)
        with contextlib.suppress(NoMatches):
            self._draw_progress(percent, status, tail)

    def _draw_progress(self, percent: float | None, status: str, tail: list[str]) -> None:
        bar = self.query_one("#bp-bar", ProgressBar)
        if percent is not None:
            bar.update(total=100, progress=max(0.0, min(100.0, percent)))
        self.query_one("#bp-status", Label).update(status)
        ta = self.query_one("#bp-tail", TextArea)
        text = "\n".join(tail[-14:])
        if ta.text != text:
            ta.load_text(text)
            ta.scroll_end(animate=False)

    def on_mount(self) -> None:
        with contextlib.suppress(NoMatches):     # (closed again before it was drawn)
            self.query_one("#bp-gofix", Button).display = False
            self.query_one("#bp-fix", Label).display = False
            if self._told:
                self._draw_progress(*self._told)
            if self._ended:
                self._draw_end(*self._ended)

    def finish(self, ok: bool, message: str, fix=None) -> None:
        """fix: a function that opens the job (its page, the row picked) — offered with a hint when the run failed."""
        self.done = True
        self._ended = (ok, message, fix)
        with contextlib.suppress(NoMatches):
            self._draw_end(ok, message, fix)

    def _draw_end(self, ok: bool, message: str, fix) -> None:
        if not ok and not message.startswith("⏹"):
            hint = failure_hint(self.query_one("#bp-tail", TextArea).text + "\n" + message)
            lab = self.query_one("#bp-fix", Label)
            lab.update(f"[bold]How to fix:[/bold] {hint}" if hint else
                       "[bold]How to fix:[/bold] the last lines above say why — 🩺 Setup Doctor checks the whole setup.")
            lab.display = True
            if fix:
                self._fix = fix
                self.query_one("#bp-gofix", Button).display = True
        bar = self.query_one("#bp-bar", ProgressBar)
        if ok:
            bar.update(total=100, progress=100)
        self.query_one("#bp-status", Label).update(message)
        btn = self.query_one("#bp-hide", Button)
        btn.label = "Close"
        btn.variant = "success" if ok else "error"
        try:
            self.query_one("#bp-cancel", Button).display = False
        except Exception:
            pass

    def action_hide(self) -> None:
        self.dismiss(None)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "bp-gofix":
            self.dismiss(None)
            self._fix()
            return
        if event.button.id == "bp-cancel":
            if self.done or not self.on_cancel:
                return
            btn = event.button
            if str(btn.label).startswith("⏹ Cancel"):
                btn.label = "Click again to stop it"
                self.query_one("#bp-status", Label).update("Stop the running job? Click the red button again.")
                return
            btn.label = "Stopping…"
            btn.disabled = True
            self.on_cancel()
            return
        self.dismiss(None)


class ResticSnapshotsModal(ModalScreen[None]):
    # (priority: the text box inside would otherwise take the first Esc for itself — Esc closes at once)
    BINDINGS = [Binding("escape", "close_text", "Close", show=False, priority=True)]

    def action_close_text(self) -> None:
        self.dismiss(None)

    def __init__(self, job_name: str, output_text: str):
        super().__init__()
        self.job_name = job_name
        self.output_text = output_text

    def compose(self) -> ComposeResult:
        with Container(id="modal-box-wide"):
            yield Label(self.job_name, classes="modal-title")     # (the caller's title has its own icon)
            yield TextArea(self.output_text, read_only=True, id="snap-text")
            with Horizontal(classes="modal-buttons"):
                yield Button("Close", variant="primary", id="close")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(None)


class MountCrashDiagnosisModal(EscModal):   # → None
    def __init__(self, diag: dict):
        super().__init__()
        self.diag = diag
        self.causes = diag.get("causes", [])
        self.evidence = diag.get("evidence", [])

    def compose(self) -> ComposeResult:
        with Container(id="modal-box-wide"):
            yield Label("🔬 Mount Crash & Stale Endpoint Root-Cause Analysis", classes="modal-title")

            if self.causes:
                for c in self.causes:
                    yield Label(f"[bold yellow]• {c['title']}[/bold yellow]")
                    yield Label(f"  [white]Why it happened:[/white] {c['detail']}")
                    yield Label(f"  [green]How it's prevented:[/green] {c['prevention']}\n")
            else:
                yield Label(
                    "[bold green]No recent crash signatures found in journald or dmesg.[/bold green]\n"
                    "[dim]Common causes of stale FUSE mounts include ungraceful restarts while files are open, "
                    "duplicate system vs. user mount units, or network drops during active transfers.[/dim]\n"
                )

            if self.evidence:
                yield Label("[bold cyan]Recent Error / Kernel Evidence:[/bold cyan]")
                for line in self.evidence:
                    safe = line.replace("[", "\\[")
                    yield Label(f"  [dim]{safe}[/dim]")

            with Horizontal(classes="modal-buttons"):
                yield Button("Close", variant="primary", id="close")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(None)


class StaleMountsModal(EscModal):   # → str | None
    def __init__(self, report: dict):
        super().__init__()
        self.report = report
        self.issues = report.get("issues", [])
        self.sys_units = report.get("conflicting_system_units", [])
        self.active_fuse = report.get("active_fuse", [])

    def compose(self) -> ComposeResult:
        with Container(id="modal-box-wide"):
            yield Label("🩺 Stale & Conflicting Mount Diagnostics", classes="modal-title")

            if self.active_fuse:
                yield Label(f"[bold]Active /proc/mounts Rclone Entries ({len(self.active_fuse)}):[/bold]")
                for item in self.active_fuse:
                    health, detail = check_mount_point_health(item["mount_point"])
                    badge = "[green]OK[/green]" if health == "healthy" else f"[bold red]{detail}[/bold red]"
                    yield Label(f"  • {item['source']} → {item['mount_point']} ({badge})")
            else:
                yield Label("[dim]No active fuse.rclone entries found in /proc/mounts.[/dim]")

            yield Label("")
            if self.sys_units:
                yield Label(
                    f"[bold yellow]⚠️ Conflicting System-Level Units ({len(self.sys_units)}):[/bold yellow]"
                )
                for su in self.sys_units:
                    yield Label(f"  • /etc/systemd/system/{su} (active — blocks user mount services)")

            if self.issues:
                yield Label(
                    f"\n[bold red]🔍 Found {len(self.issues)} Stale / Blocking Mount Issue(s):[/bold red]"
                )
                for iss in self.issues:
                    yield Label(
                        f"  • [bold]{iss['mount_point']}[/bold] [{iss['category']}]: {iss['detail']}"
                    )
            elif not self.sys_units:
                yield Label(
                    "[bold green]✅ All mount endpoints are healthy with zero stale or duplicate mounts.[/bold green]"
                )

            with Horizontal(classes="modal-buttons"):
                if self.issues or self.sys_units:
                    yield Button(
                        "✨ Clean Stale Mounts & Restart Services",
                        variant="success",
                        id="fix-mounts",
                    )
                yield Button("Close", id="close")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "fix-mounts":
            self.dismiss("fix")
        else:
            self.dismiss(None)


class DependencyModal(ModalScreen[list[list[str]] | None]):
    BINDINGS = [Binding("escape", "skip_deps", "Not now", show=False)]

    def action_skip_deps(self) -> None:
        self.dismiss(None)

    def __init__(
        self,
        missing: list[dict],
        pm_name: str | None,
        install_prefix: list[str],
        context_label: str = "",
        outdated: list[dict] | None = None,
        env_problems: list[str] | None = None,
    ):
        super().__init__()
        self.missing = missing
        self.pm_name = pm_name
        self.install_prefix = install_prefix
        self.context_label = context_label
        self.outdated = outdated or []
        self.env_problems = env_problems or []
        self.packages = list(dict.fromkeys(m["package"] for m in missing))
        self.steps, self.plan_notes = install_plan(missing) if (missing and pm_name) else ([], [])

    def compose(self) -> ComposeResult:
        title = (
            f"⚠️ Dependency Check: {self.context_label}"
            if self.context_label
            else "⚠️ Missing System Dependencies Detected"
        )
        with Container(id="modal-box-wide"):
            yield Label(title, classes="modal-title")

            if not (self.missing or self.outdated or self.env_problems):
                yield Label("[bold green]✅ Everything this page needs is installed.[/bold green]")

            if self.missing:
                yield Label("[bold]Missing tools:[/bold]")
                for item in self.missing:
                    bins = ", ".join(item.get("missing_bins") or []) or item["id"]
                    yield Label(
                        f"  • [bold]{item['id']}[/bold] (missing: {bins}; pkg: [cyan]{item['package']}[/cyan]) — {item['purpose']}"
                    )
                    if item.get("pm_note"):
                        yield Label(f"      [yellow]Note:[/yellow] {item['pm_note']}")

            if self.outdated:
                yield Label("\n[bold]Installed, but an unsupported version:[/bold]")
                for item in self.outdated:
                    yield Label(
                        f"  • [bold]{item['id']}[/bold] {item['version']} (need {item['min_version']}) — {item['purpose']}"
                    )
                    if item.get("upgrade_hint"):
                        yield Label(f"      Distro packages are often older. Upgrade it in: [yellow]{item['upgrade_hint']}[/yellow]")

            if self.env_problems:
                yield Label("\n[bold]System checks:[/bold]")
                for prob in self.env_problems:
                    yield Label(f"  • {prob}")

            if self.missing and self.pm_name:
                yield Label(f"\nDetected: [bold green]{distro_name()}[/bold green] "
                            f"({DISTRO_FAMILY_LABELS[distro_family()]}, {self.pm_name})")
                for note in self.plan_notes:
                    yield Label(f"  [yellow]•[/yellow] {note}", classes="check-hint")
                if self.steps:
                    yield Label("Commands that 'Install Missing Packages' will run, in order:")
                    # A wrapping, selectable box: long commands were clipped when shown in a Label.
                    yield TextArea(self._command_text(), read_only=True, soft_wrap=True,
                                   show_line_numbers=False, id="dep-cmd")
            elif self.missing:
                yield Label(
                    "\n[bold red]No supported package manager detected (apt/dnf/pacman/zypper/apk).[/bold red]\n"
                    "Please install the packages above manually."
                )

            with Horizontal(classes="modal-buttons"):
                if self.missing and self.pm_name and self.steps:
                    yield Button("Install Missing Packages", variant="success", id="install")
                if self._copyable_text():
                    yield Button("📋 Copy Command(s)", id="copy-cmd")
                    yield Button("🖥️ Show in Terminal", id="show-cmd")
                yield Button("Skip for Now" if self.missing else "OK", id="skip")

    def _command_text(self) -> str:
        return describe_install_plan(self.steps)

    def _copyable_text(self) -> str:
        lines = []
        if self.missing and self.pm_name and self.steps:
            lines.append(self._command_text())
        # (a hint that names a page, not a command, isn't something to paste into a terminal)
        lines += [o["upgrade_hint"] for o in self.outdated if str(o.get("upgrade_hint", "")).startswith("sudo ")]
        return "\n".join(lines)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "copy-cmd":
            text = self._copyable_text()
            self.app.copy_to_clipboard(text)  # OSC 52 as well, for terminals that support it
            backend, verified = write_system_clipboard(text)
            msg, severity = clipboard_result_message("the command", backend, verified)
            self.app.notify(msg, severity=severity, timeout=6 if verified else 15)
        elif event.button.id == "show-cmd":
            # Leave the TUI so the terminal's own mouse selection / Ctrl+Shift+C works everywhere.
            with self.app.suspend():
                print("\033[2J\033[H", end="")
                print("Select the command below with your mouse and copy it (usually Ctrl+Shift+C),")
                print("or just run it in another terminal:\n")
                print(self._copyable_text())
                try:
                    input("\nPress Enter to return to backupmanager… ")
                except EOFError:
                    pass
        elif event.button.id == "install":
            self.dismiss(self.steps)
        else:
            self.dismiss(None)


class LostMarkersModal(EscModal):   # → list[tuple[str, bool]] | None
    """Lost / replaced .sync markers: what was recorded, what's there now, and an explicit choice."""

    def __init__(self, items: list[dict], overview: list[dict] | None = None, intro: str = "",
                 title: str = "🛟 Lost or Replaced .sync Markers"):
        """items may also hold folders that never had a marker (state "missing"): they get one made."""
        super().__init__()
        self.items = items
        self.overview = overview or []
        self.intro = intro
        self.title_text = title

    def compose(self) -> ComposeResult:
        if not self.items:
            with Container(id="modal-box-wide"):
                yield Label("🛟 .sync Markers: nothing lost", classes="modal-title")
                yield Label("Every recorded marker is where it was. Status of each location:", classes="check-hint")
                with VerticalScroll(id="lost-markers-list"):
                    for o in self.overview:
                        word = MARKER_WORDS.get(o["state"], o["state"])
                        yield Label(f"{MARKER_ICONS.get(o['state'], '?')} {word:<14} [cyan]{o['location']}[/cyan]")
                        yield Label(f"      {', '.join(o['uses'])}" + (f" — {o['note']}" if o["note"] else ""),
                                    classes="check-hint")
                yield Label("❌ = never set up (use 🧷 Create Missing .sync Markers). ⚠️ = couldn't be reached, "
                            "so its jobs are skipped until it can.", classes="check-hint")
                with Horizontal(classes="modal-buttons"):
                    yield Button("Close", variant="primary", id="lm-cancel")
            return
        with Container(id="modal-box-wide"):
            yield Label(self.title_text, classes="modal-title")
            if self.intro:
                yield Label(self.intro)
            yield Label("A .sync marker is how backupmanager knows a folder is the real one: jobs don't run while "
                        "it's missing (❌ never made, 🚫 LOST) or swapped for another (⛔ REPLACED). A lost one usually "
                        "means an unplugged drive or a dropped rclone mount — reconnect it and check again instead.",
                        classes="check-hint")
            yield Label("[bold]Before you tick a folder, look at it:[/bold] does it hold the files you want backed "
                        "up or synced? An empty or wrong folder with a new marker would be backed up — or mirrored "
                        "— as it is.", classes="check-hint")
            with VerticalScroll(id="lost-markers-list"):
                for i, it in enumerate(self.items):
                    badge = {"lost": "🚫 LOST", "missing": "❌ NO MARKER YET"}.get(it["state"], "⛔ REPLACED")
                    yield Label(f"\n[bold]{badge}[/bold]  [cyan]{it['location']}[/cyan]")
                    yield Label(f"  Used by: {', '.join(it['uses'])}", classes="check-hint")
                    yield Label(f"  {it['why']}.", classes="check-hint")
                    for line in it["diag"]:
                        yield Label(f"  • {line}", classes="check-hint")
                    if it["problem"]:
                        yield Label(f"  [bold red]Blocked:[/bold red] {it['problem']}", classes="check-hint")
                        yield Checkbox("I moved this folder to another drive or mount on purpose",
                                       value=False, id=f"lm-moved-{i}")
                    if it["oneway"]:
                        yield Label(f"  [bold yellow]Careful:[/bold yellow] one-way job(s) {', '.join(it['oneway'])} "
                                    "mirror this folder: whatever isn't in it will be DELETED from their Path 2 "
                                    "on the next run.", classes="check-hint")
                    yield Checkbox("Create it: I've checked this is the right folder, with its files"
                                   if it["state"] == "missing" else
                                   "Re-establish: I've checked this is the real folder, with its files", value=False,
                                   id=f"lm-ok-{i}")
            yield Label("Two-way jobs using a re-established folder rebuild their baseline on the next run, which "
                        "copies in both directions and deletes nothing.", classes="check-hint")
            with Horizontal(classes="modal-buttons"):
                yield Button("Make / Re-establish Ticked Markers", variant="error", id="lm-apply")
                yield Button("Cancel", id="lm-cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id != "lm-apply":
            self.dismiss(None)
            return
        chosen = []
        for i, it in enumerate(self.items):
            if not self.query_one(f"#lm-ok-{i}", Checkbox).value:
                continue
            moved = False
            if it["problem"]:
                moved = self.query_one(f"#lm-moved-{i}", Checkbox).value
                if not moved:
                    self.app.notify(f"{it['location']}: its drive or mount looks offline. Reconnect it, or tick "
                                    "'I moved this folder…' if that's intended.", severity="error", timeout=12)
                    return
            chosen.append((it["location"], moved))
        if not chosen:
            self.app.notify("Tick at least one folder (or Cancel).", severity="warning")
            return
        self.dismiss(chosen)


class MountEditorModal(EscModal):   # → dict | None
    FIELD_IDS = {  # mount dict key -> Input id
        "cache_size": "m-cache", "cache_age": "m-cacheage", "dir_cache_time": "m-dircache",
        "poll_interval": "m-poll", "buffer_size": "m-buffer", "read_ahead": "m-readahead",
        "read_chunk_size": "m-chunk", "read_chunk_limit": "m-chunklimit", "transfers": "m-transfers",
        "attr_timeout": "m-attr",
    }
    DEFAULTS = {**MOUNT_PRESETS["general"]["values"], "cache_size": "10G"}

    def __init__(self, existing: dict | None = None, remotes: list[dict] | None = None,
                 preset_remote: str = "", validate=None):
        super().__init__()
        self.existing = existing
        self.preset_remote = preset_remote
        self.validate = validate
        self.findings = audit_mount_config(existing) if existing else []
        self.remotes = remotes if remotes is not None else get_rclone_remotes_detailed()
        self._auto_name = ""
        self._auto_path = ""
        self._preset_cache = ""

    def _remote_options(self, current: str) -> list[tuple[str, str]]:
        opts = [(f"☁️ {r['name']}  ({r['type']})", r["name"]) for r in self.remotes]
        if current and current not in [v for _, v in opts]:
            opts.insert(0, (f"⚠️ {current}  (not in your rclone config)", current))
        return opts

    def compose(self) -> ComposeResult:
        m = self.existing or {}
        title = (
            f"Edit & Optimize Mount: {m.get('unit_name', m.get('name'))}"
            if self.existing
            else "Create Rclone Mount Service"
        )
        cur_remote, cur_sub = split_remote_spec(m.get("remote", "") or self.preset_remote)
        # An existing unit without a flag runs on rclone's own default for it — show that, not a preset value.
        base = {**self.DEFAULTS, **RCLONE_MOUNT_FLAG_DEFAULTS} if self.existing else self.DEFAULTS
        vals = {**base, **{k: str(v) for k, v in m.items() if k in MOUNT_TUNABLES and v not in ("", None)}}
        preset = detect_mount_preset(vals) if self.existing else "general"
        if not self.existing:
            self._preset_cache = vals["cache_size"] = suggest_cache_size(MOUNT_PRESETS["general"]["cache_gb"])

        with Container(id="modal-box-wide"):
            yield Label(title, classes="modal-title")

            if self.existing:
                if self.findings:
                    yield Label(
                        f"[bold yellow]🔍 Audit Found {len(self.findings)} Suggested Fix(es) / Enhancement(s):[/bold yellow]"
                    )
                    for f in self.findings:
                        color = {"HIGH": "red", "MED": "yellow", "LOW": "cyan"}.get(f["severity"], "white")
                        yield Label(f"  [{color}][{f['severity']}][/{color}] {f['issue']}")
                        yield Label(f"      [green]→ Suggestion:[/green] {f['fix']}")
                    yield Button(
                        "✨ Apply All Recommended Fixes & Enhancements",
                        variant="success",
                        id="apply-fixes",
                    )
                else:
                    yield Label("[bold green]✅ Health Check Passed: All recommended VFS & systemd flags are active.[/bold green]")

                own = mount_with_own_flags(m).get("extra_args") or []
                if own:
                    yield Label(f"Kept as they are (no box for them here): {' '.join(x.split('=')[0] + '=…' if rclone_flag_secret(x) else x for x in own)}", markup=False, id="m-own-flags")
                if mount_unit_ours(m) is False:
                    lost = mount_unit_left_out(m)
                    yield Label(f"⚠️ {mount_unit_path(m)} isn't a service backupmanager made. Saving makes a new one in its place"
                                + ("; the old one stays" if m.get("scope") == "system" else ", and keeps a copy of yours") +
                                (". Not in the new one: " + "; ".join(lost) if lost else "."), markup=False, id="m-not-ours")

            yield Label("\nRclone remote to mount:")
            opts = self._remote_options(cur_remote)
            if opts:
                yield Select(opts, value=cur_remote if cur_remote else opts[0][1], allow_blank=False, id="m-remote")
            else:
                yield Select([], prompt="No rclone remotes configured", allow_blank=True, id="m-remote")
                yield Label("[yellow]No rclone remotes found. Create one on Rclone: Remotes & Discovery "
                            "(➕ / rclone config), then come back.[/yellow]")
            yield Label("Full path inside the remote to mount (blank = the whole remote):")
            with Horizontal(classes="form-row"):
                yield Input(value=cur_sub, placeholder="e.g. Media/Movies", id="m-subpath")
                yield Button("📂 Browse…", id="m-browse")
            with Horizontal(classes="form-row"):
                with Vertical(classes="form-col"):
                    yield Label("Service name — unique; letters, digits, - _ (unit: rclone-mount-<name>.service):")
                    yield Input(value=m.get("name", ""), placeholder="myremote", id="m-name",
                                disabled=bool(self.existing))
                with Vertical(classes="form-col"):
                    yield Label("Local mount point:")
                    yield Input(value=m.get("mount_point", str(HOME / "mounts" / "remote")), id="m-path")

            yield Label("\n[bold]Performance preset[/bold] — what kind of files does this remote hold?")
            yield Select([(p["label"], pid) for pid, p in MOUNT_PRESETS.items()]
                         + [("✏️ Custom — keep the values below as I set them", MOUNT_CUSTOM)],
                         value=preset, allow_blank=False, id="m-preset")
            yield Label(self._preset_desc(preset), id="m-preset-desc", classes="hint")

            yield Label("VFS cache mode:")
            yield Select(VFS_CACHE_MODES, value=vals["vfs_cache_mode"] if vals["vfs_cache_mode"] in
                         [v for _, v in VFS_CACHE_MODES] else "full", allow_blank=False, id="m-vfsmode")
            rows = [
                (("cache_size", "Max cache size on disk (e.g. 10G):"), ("cache_age", "Keep cached files for (e.g. 48h):")),
                (("dir_cache_time", "Folder listing cache (e.g. 5m):"), ("poll_interval", "Check remote for changes every:")),
                (("buffer_size", "Memory buffer per open file (e.g. 32M):"), ("read_ahead", "Read ahead on disk (e.g. 64M):")),
                (("read_chunk_size", "First read chunk (e.g. 16M):"), ("read_chunk_limit", "Chunk grows up to (e.g. 256M, off):")),
                (("transfers", "Parallel uploads:"), ("attr_timeout", "File info cache (e.g. 1s):")),
            ]
            for row in rows:
                with Horizontal(classes="form-row"):
                    for key, label in row:
                        with Vertical(classes="form-col"):
                            yield Label(label)
                            yield Input(value=vals.get(key, ""), id=self.FIELD_IDS[key])

            yield Checkbox("Enable & Start/Restart systemd user service immediately", value=True, id="m-enable")

            with Horizontal(classes="modal-buttons"):
                yield Button("Save Mount Service", variant="primary", id="save")
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        if not self.existing:
            self._autofill_from_remote()

    @staticmethod
    def _preset_desc(pid: str) -> str:
        if pid == MOUNT_CUSTOM:
            return "Your own values. Pick a preset above to load recommended settings."
        p = MOUNT_PRESETS[pid]
        return f"{p['desc']} Cache size is capped at a quarter of your free disk space."

    def _remote_value(self) -> str:
        v = self.query_one("#m-remote", Select).value
        return "" if sel_empty(v) else str(v)

    def _autofill_from_remote(self) -> None:
        """New mounts: name the service and mount point after the remote until the user types their own."""
        remote = self._remote_value()
        if not remote:
            return
        sub = self.query_one("#m-subpath", Input).value.strip().strip("/")
        base = default_mount_name(remote + sub)
        name_in = self.query_one("#m-name", Input)
        path_in = self.query_one("#m-path", Input)
        if name_in.value.strip() in ("", self._auto_name):
            name_in.value = self._auto_name = base
        default_path = str(HOME / "mounts" / "remote")
        if path_in.value.strip() in ("", default_path, self._auto_path):
            path_in.value = self._auto_path = str(HOME / "mounts" / base)

    def _apply_preset(self, pid: str) -> None:
        p = MOUNT_PRESETS[pid]
        for key, val in p["values"].items():
            if key == "vfs_cache_mode":
                self.query_one("#m-vfsmode", Select).value = val
            else:
                self.query_one(f"#{self.FIELD_IDS[key]}", Input).value = val
        self._preset_cache = suggest_cache_size(p["cache_gb"])
        self.query_one("#m-cache", Input).value = self._preset_cache

    def _matches_preset(self, pid: str) -> bool:
        p = MOUNT_PRESETS[pid]
        for key, val in p["values"].items():
            if key == "vfs_cache_mode":
                if str(self.query_one("#m-vfsmode", Select).value) != val:
                    return False
            elif self.query_one(f"#{self.FIELD_IDS[key]}", Input).value.strip() != val:
                return False
        return True

    def on_select_changed(self, event: Select.Changed) -> None:
        event.stop()
        sid = event.select.id
        if sid == "m-preset" and not sel_empty(event.value):
            pid = str(event.value)
            self.query_one("#m-preset-desc", Label).update(self._preset_desc(pid))
            if pid != MOUNT_CUSTOM and not self._matches_preset(pid):
                self._apply_preset(pid)
        elif sid == "m-remote":
            if not self.existing:
                self._autofill_from_remote()
        elif sid == "m-vfsmode":
            self._maybe_mark_custom()

    def on_input_changed(self, event: Input.Changed) -> None:
        event.stop()
        if event.input.id == "m-subpath" and not self.existing:
            self._autofill_from_remote()
        elif event.input.id in self.FIELD_IDS.values() and event.input.id != "m-cache":
            self._maybe_mark_custom()

    def _maybe_mark_custom(self) -> None:
        """Typing your own value switches the preset dropdown to Custom so it never lies."""
        sel = self.query_one("#m-preset", Select)
        pid = "" if sel_empty(sel.value) else str(sel.value)
        if pid in MOUNT_PRESETS and not self._matches_preset(pid):
            with self.prevent(Select.Changed):
                sel.value = MOUNT_CUSTOM
            self.query_one("#m-preset-desc", Label).update(self._preset_desc(MOUNT_CUSTOM))

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "cancel":
            self.dismiss(None)
            return

        if event.button.id == "m-browse":
            remote = self._remote_value()
            if not remote:
                self.app.notify("Pick a remote first.", severity="warning")
                return
            sub_in = self.query_one("#m-subpath", Input)

            def chosen(path: str | None) -> None:
                if path is not None:
                    sub_in.value = path

            self.app.push_screen(FolderBrowserModal(remote, remote, sub_in.value.strip(),
                                                    title="📂 Choose the Folder to Mount"), chosen)
            return

        if event.button.id == "apply-fixes":
            self.query_one("#m-vfsmode", Select).value = "full"
            for key, default in (("cache_size", "10G"), ("dir_cache_time", "60s"), ("poll_interval", "30s")):
                inp = self.query_one(f"#{self.FIELD_IDS[key]}", Input)
                if not inp.value.strip():
                    inp.value = default
            if (self.existing or {}).get("preset") != "small" and \
                    self.query_one("#m-buffer", Input).value.strip() in ("", "16M", "0"):
                self.query_one("#m-buffer", Input).value = "64M"
            if self.query_one("#m-readahead", Input).value.strip() in ("", "0"):
                self.query_one("#m-readahead", Input).value = "128M"
            self.query_one("#m-enable", Checkbox).value = True
            event.button.label = "✔ Fixes Populated — Click 'Save Mount Service'"
            event.button.disabled = True
            return

        if event.button.id != "save":
            return
        typed = self.query_one("#m-name", Input).value.strip()
        name = re.sub(r"[^A-Za-z0-9_-]+", "-", typed).strip("-")
        if self.existing and typed == self.existing.get("name"):
            name = typed      # (as it is: "my.mount" became a second mount, "my-mount", on the same folder)
        remote_name = self._remote_value()
        sub = remote_path(self.query_one("#m-subpath", Input).value)
        if is_rclone_remote(sub):  # a full remote:path was typed into the folder box
            remote_name, sub = split_remote_spec(sub)
        path = os.path.expanduser(self.query_one("#m-path", Input).value.strip())
        if not remote_name:
            self.app.notify("Choose an rclone remote to mount.", severity="error")
            return
        if not name or not path:
            self.app.notify("Fill in the service name and mount point.", severity="error")
            return
        vals = {k: self.query_one(f"#{fid}", Input).value.strip() or self.DEFAULTS.get(k, "")
                for k, fid in self.FIELD_IDS.items()}
        vals["cache_size"] = vals["cache_size"] or "10G"
        vfs = self.query_one("#m-vfsmode", Select).value
        vals["vfs_cache_mode"] = "full" if sel_empty(vfs) else str(vfs)
        if not vals["transfers"].isdecimal():
            self.app.notify("Parallel uploads must be a number.", severity="error")
            return
        preset_sel = self.query_one("#m-preset", Select).value
        result = {
            "name": name,
            "remote": remote_name + sub,
            "mount_point": path,
            **vals,
            "preset": MOUNT_CUSTOM if sel_empty(preset_sel) else str(preset_sel),
            "fast_list": False,
            "unit_type": "notify",
            "has_lazy_unmount": True,
            "has_pre_unmount": True,
            "has_mkdir_pre": True,
            "restart_policy": "on-failure",
            "scope": "user",
            "enable": self.query_one("#m-enable", Checkbox).value,
        }
        if self.validate:
            err = self.validate(result)
            if err:
                self.app.notify(err, severity="error", timeout=15)
                return
        self.dismiss(result)


class SyncAuditModal(EscModal):   # → str | None
    def __init__(self, state: dict):
        super().__init__()
        self.state = state
        self.findings = audit_sync_setup(state)

    def compose(self) -> ComposeResult:
        with Container(id="modal-box-wide"):
            yield Label("🔍 Sync Services & Script Health Audit", classes="modal-title")

            units = self.state.get("discovered_sync_units", [])
            if units:
                yield Label("[bold]Detected Sync Systemd Units:[/bold]")
                for u in units:
                    yield Label(f"  • {u['unit_name']} ({u['scope']}) → {u['exec_start']}")
            else:
                yield Label("[yellow]No active sync systemd units detected yet.[/yellow]")

            yield Label("")
            if self.findings:
                yield Label(f"[bold yellow]Found {len(self.findings)} Suggested Fix(es) / Enhancement(s):[/bold yellow]")
                for f in self.findings:
                    color = {"HIGH": "red", "MED": "yellow", "LOW": "cyan"}.get(f["severity"], "white")
                    yield Label(f"  [{color}][{f['severity']}][/{color}] {f['issue']}")
                    yield Label(f"      [green]→ Suggestion:[/green] {f['fix']}")
            else:
                yield Label("[bold green]✅ All sync services, scripts, and .sync markers are healthy and optimized![/bold green]")

            with Horizontal(classes="modal-buttons"):
                if self.findings:
                    yield Button("✨ Apply Recommended Fixes & Regenerate", variant="success", id="fix-all")
                yield Button("Create Missing .sync Markers Only", variant="warning", id="fix-markers")
                yield Button("Close", id="close")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "fix-all":
            self.dismiss("fix_all")
        elif event.button.id == "fix-markers":
            self.dismiss("fix_markers")
        else:
            self.dismiss(None)


SSH_KIND = "__ssh__"
SYNC_TOOLS = [("rclone — cloud remotes, two-way sync", "rclone"),
              ("rsync — local disks & SSH hosts (user@host:/path)", "rsync")]




RESTORE_NOTES_DIR = CONFIG_DIR / "restoring" / "app"       # (never in a config backup)
RESTORE_SLUG = "no-log-for-restores"


def restore_note_id(cmd: list[str]) -> str:
    """The same restore, started again, has the same note."""
    return hashlib.sha256("\0".join(cmd).encode(errors="surrogateescape")).hexdigest()[:16]


def restore_note(cmd: list[str], places: list[str], replaces: bool) -> None:
    """Before a restore starts: where it writes. The note goes when it ended well — until then files there may be half
    written, and "only restore missing files" goes by their names alone (restic, Kopia and tar all do)."""
    f = RESTORE_NOTES_DIR / f"{restore_note_id(cmd)}.json"
    try:
        mounts = sorted({mountpoint_of(p) for p in places})
    except OSError:      # (a folder only root may look into)
        mounts = []
    try:
        RESTORE_NOTES_DIR.mkdir(parents=True, mode=0o700, exist_ok=True)
        put_file(f, json.dumps({"places": places, "replaces": replaces, "when": time.time(), "again": f.exists(),
                                   "mounts": mounts}))
    except OSError:
        debug_swallowed("restore note")
    if replaces:
        restored_for_syncs(places)


def restored_for_syncs(places: list[str]) -> None:
    """A restore puts files back where they were, with the dates they had then: a two-way sync's next run took that for an older
    copy of the drive, and stopped to ask. A note beside each of your two-way syncs it writes into says it was this app's restore.
    (Root's syncs: their folders are root's alone - this app never writes there as you; their warning names a restore first.)"""
    try:
        syncs = load_state().get("syncs") or []
    except (OSError, ValueError, AttributeError):
        return
    for j in syncs:
        if not isinstance(j, dict) or j.get("mode") != "bisync" or j.get("trigger") == "cron-root" or not j.get("id"):
            continue
        sides = [str(x) for x in (j.get("source"), j.get("dest")) if str(x or "").startswith("/")]
        if not restore_overlap(places, sides):
            continue
        try:
            d = sync_run_dirs(j)["status"]
            d.mkdir(parents=True, exist_ok=True)
            put_file(d / f"{j['id']}.restored", f"{int(time.time())}\n")
        except OSError:
            debug_swallowed("restored note for a sync")


def restore_note_done(cmd: list[str], ok: bool, started: bool = True) -> None:
    """The restore ended. Well: its note goes. It never started (the repository was busy): as it was before."""
    f = RESTORE_NOTES_DIR / f"{restore_note_id(cmd)}.json"
    try:
        n = json.loads(f.read_text())
        if ok or (not started and not n.get("again")):
            f.unlink(missing_ok=True)
        if ok and n.get("replaces"):
            restore_replaced(n["places"])
    except (OSError, ValueError, KeyError, TypeError):
        pass


def restore_places(where: str, target: str, paths: list[str]) -> list[str]:
    """The folders or files a restore writes: paths as they were backed up, in a separate folder or where they were."""
    return [os.path.normpath(os.path.join(target, p.lstrip("/")) if where == "folder" else p) for p in paths or ["/"]]


def restore_overlap(a: list[str], b: list[str]) -> bool:
    return any(x == y or x.startswith(y.rstrip("/") + "/") or y.startswith(x.rstrip("/") + "/") for x in a for y in b)


def restore_unfinished(places: list[str]) -> float:
    """When a restore into one of these places was started that never ended well — 0: there's none."""
    last, done = max([0.0, *(n["when"] for n in kit_restore_left() if restore_overlap(n["places"], places))]), {}
    if not RESTORE_NOTES_DIR.is_dir():
        return last
    for d in TASKS_DIR.glob("*/rc"):      # (one that went on by itself after backupmanager was closed, and ended well)
        m = task_meta(d.parent)
        try:
            if str(m.get("slug", "")).startswith(RESTORE_SLUG + "-") and d.read_text().strip() == "0":
                done[str(m["slug"])[len(RESTORE_SLUG) + 1:]] = d.stat().st_mtime
        except OSError:
            continue
    replaced: list[str] = []
    for f in list(RESTORE_NOTES_DIR.glob("*.json")):
        try:
            n = json.loads(f.read_text())
            when, its = float(n["when"]), [str(p) for p in n["places"]]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if done.get(f.stem, 0.0) >= when:
            f.unlink(missing_ok=True)
            replaced += its if n.get("replaces") else []
        elif not any(os.path.lexists(p) for p in its) and all(os.path.ismount(m) for m in n.get("mounts") or ["/"]):
            # (what it wrote is gone - not only its drive, unplugged: that's often what cut it off - or it has only just started)
            if time.time() - when > 600 and f.stem not in restores_running():
                f.unlink(missing_ok=True)
        elif restore_overlap(its, places):
            last = max(last, when)
    if replaced:
        restore_replaced(replaced)
        return restore_unfinished(places)
    return last


def kit_restore_left() -> list[dict]:
    """What the restore script was bringing back and never finished: [{places, when, key}]. (Its own notes: CONFIG_DIR/restoring/*.json. They go
    when all of it is on the disk. After a power cut a file there can have the right size and date, and hold nothing but zeros.)"""
    out = []
    for f in sorted(RESTORE_NOTES_DIR.parent.glob("*.json")):
        try:
            n = json.loads(f.read_text())
            where = [str(n["dir"])] if n["names"] is None else [os.path.join(str(n["dir"]), x) for x in n["names"]]
            key = str(n["key"])
        except (OSError, ValueError, KeyError, TypeError):      # (can't be read: never as if there was none)
            where, key = ["/"], ""
        with contextlib.suppress(OSError):
            try:        # (by what it runs: after a restart another program has its number)
                on = b"/d.py\0" in Path(f"/proc/{f.stem.split('-')[-1]}/cmdline").read_bytes()
            except OSError:
                on = False
            out.append({"places": where, "when": f.stat().st_mtime, "key": key, "running": on})
    return out


KIT_LEFT_TEXT = ("The restore script (backupmanager-restore.sh) was bringing files back and never finished: the power went, or it was stopped. "
                 "Some files may be there only half, or hold nothing but zeros.\n\nRun it again first, with the same backup: it goes on where it "
                 "stopped, and turns the jobs on when everything is whole. Until then don't run these jobs, and don't make new .sync markers for "
                 "their folders: a backup or a sync would carry the damaged files over the good copies. (If you can't run it any more: look through "
                 f"those folders yourself, then delete the .json files in {RESTORE_NOTES_DIR.parent}. 🧷 .sync Markers makes the markers again.)")


def restores_running() -> set[str]:
    return {str(m.get("slug", ""))[len(RESTORE_SLUG) + 1:] for _d, m in tasks_running()}


def restore_looked(places: list[str]) -> None:
    """You looked: no file there is half. Not asked again — but for a restore that's still running."""
    restore_replaced(places, restores_running())


def restore_replaced(places: list[str], but: set[str] | None = None) -> None:
    """A restore that replaces what's there ended well: what earlier ones left half in these places is whole."""
    for f in RESTORE_NOTES_DIR.glob("*.json") if RESTORE_NOTES_DIR.is_dir() else []:
        if f.stem in (but or ()):
            continue
        try:
            if all(any(p == x or p.startswith(x.rstrip("/") + "/") for x in places) for p in json.loads(f.read_text())["places"]):
                f.unlink(missing_ok=True)
        except (OSError, ValueError, KeyError, TypeError):
            continue


def restore_links(ctx: dict, sid: str, units: list[dict], recorded: dict[str, str]) -> list[str]:
    """Before root puts a plan's files back where they were: the links that stand where the backup has a folder or a file. restic writes
    through them, so one put there by anything running as you aims root's writes elsewhere — or it's a folder you moved on purpose.
    units: {"to", "inc", "src"} as put_back_units gives them; recorded: where the plan's folders led when it was saved. Needs cached sudo."""
    out: list[str] = []
    for u in units:
        place = os.path.normpath(u["to"].rstrip("/") + "/" + u["inc"].lstrip("/"))
        top = os.path.normpath(u["src"].partition(":")[2].rstrip("/") + "/" + u["inc"].lstrip("/"))      # (the same place, as the backup calls it)
        h = max((x for x in recorded if place == x or place.startswith(x.rstrip("/") + "/")), key=len, default="")
        if h and root_realpath(h) != recorded[h]:
            out.append(f"{h} leads to {root_realpath(h)} now (when the plan was last saved: {recorded[h]})")
        else:
            out += links_on_the_way(place, h)
            there = root_realpath(place)
            if there != place and there not in (os.path.realpath(place), os.path.realpath(place).strip()):      # (a link in a folder that's closed to you: only root sees it)
                out.append(f"{place} leads to {there}")
        # (3: a folder it couldn't look into, or no sudo. Nothing there at all: nothing in the way)
        rc, found = _run_quiet(["sudo", "-n", "sh", "-c", '[ -e "$1" ] || exit 0; [ -d "$1" ] || exit 0; find "$1/" -mindepth 1 -type l -print0 || exit 3',
                                "links", place], timeout=1800)
        if rc != 0:
            # (one folder it couldn't look into, say someone's own cloud mount: the links it did find still count)
            out.append(f"{place}: couldn't be looked through completely for links")
        base = place.rstrip("/") + "/"
        links = {top.rstrip("/") + "/" + x[len(base):].lstrip("/"): x for x in found.split("\0") if x.startswith(base)}
        if not links:
            continue
        try:
            p = subprocess.Popen(restic_ctx_cmd(ctx, "ls", "--json", "--recursive", sid, top), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                 text=True, errors="surrogateescape")
            with p:
                for ln in p.stdout:      # (line by line: a big backup's list doesn't fit in memory)
                    if '"path"' not in ln:
                        continue
                    n = json.loads(ln)
                    at = links.get(n.get("path"))
                    if at and n.get("type") != "symlink" and not any(br_under(n["path"], top.rstrip("/") + c) for c in u["cut"]):
                        out.append(f"{at.replace('//', '/')} is a link to {root_realpath(at)}, and a {'folder' if n.get('type') == 'dir' else 'file'} in the backup")
            if p.returncode:
                out.append(f"{place}: {len(links)} link(s) in it couldn't be compared with the backup")
        except (OSError, ValueError):
            out.append(f"{place}: {len(links)} link(s) in it couldn't be compared with the backup")
    return list(dict.fromkeys(out))


def restore_needs_agree(v: dict) -> bool:
    """A typed "I agree" before a restore only where something of yours can be overwritten: the original location,
    or a "separate" folder that already has files in it (a new or empty one touches nothing)."""
    if v.get("where") != "folder":
        return True
    t = os.path.expanduser(str(v.get("target", "")).strip())
    try:
        return bool(os.path.isdir(t) and os.listdir(t)) or (os.path.lexists(t) and not os.path.isdir(t))
    except OSError:
        return True
