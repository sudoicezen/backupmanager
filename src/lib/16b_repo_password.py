# --- A REPOSITORY'S PASSWORD: CHANGED IN ONE PLACE, FOR EVERY WINDOW ---
# The order is the safety (the owner, 2026-12-16): who else uses the repository or the password file is looked up and the old
# password copied beside its file BEFORE the repository changes; the new one is on the disk before that too; a file that also
# opens another backup is never written over (this repository gets a file of its own); and restic's old key goes last, only
# when every job has the new password. Cut off anywhere in between, the password that opens each repository is on the disk.

def password_path(path) -> str:
    return os.path.realpath(os.path.expanduser(str(path))) if path else ""


def stored_passwords(state: dict) -> list[dict]:
    """Every job destination that has a password file: {kind, job, at (the settings entry that names the file, None for root's),
    path, root, repo, title}."""
    out = []

    def row(kind, job, at, path, repo, title, root=False) -> None:
        out.append({"kind": kind, "job": job, "at": at, "path": password_path(path), "repo": repo or "", "title": title, "root": root})
    for kind, job in all_jobs(state):
        if kind in ("restic", "borg", "kopia"):
            for i, r in enumerate(restic_repos(job)):
                # (an old setting without its file: the place it's made in, when there's one)
                pf = r.get("password_file") or RESTIC_SECRETS_DIR / (("" if kind == "restic" else f"{kind}-") + f"{job['name']}.pass")
                if r.get("password_file") or os.path.isfile(pf):
                    row(kind, job, r if i else job, pf, r["repo"], job_title(kind, job))
        elif kind == "tar" and job.get("password_file"):      # (one for all its archives, kept when encryption is switched off)
            row(kind, job, job, job["password_file"], "", job_title(kind, job))
        elif kind == "backrest":
            for d in br_dests(job):
                row(kind, job, None, f"{BR_SECRET_DIR / d['name']}.pass", d.get("uri"), job_title(kind, d), True)
    for job in state.get("pbs_jobs") or []:
        if job.get("password_file"):
            row("pbs", job, job, job["password_file"], "", f"Proxmox backup '{job.get('name')}'")
    return out


def password_groups(state: dict, kind: str, repo: str, pass_file: str = "", root: bool = False) -> list[dict]:
    """The password files that open this repository, each once: {path, root, mine: what uses it for this repository, others: the
    jobs whose OTHER backups it opens too}. The same repository written another way is the same one (repo_key)."""
    kinds = ("restic", "backrest") if kind in ("restic", "backrest") else (kind,)
    rows, key = stored_passwords(state), repo_key(repo)
    mine = [r for r in rows if r["kind"] in kinds and repo_key(r["repo"]) == key]
    groups = {}
    if pass_file:
        groups[password_path(pass_file)] = {"path": password_path(pass_file), "root": root, "mine": [], "others": []}
    for r in mine:
        groups.setdefault(r["path"], {"path": r["path"], "root": r["root"], "mine": [], "others": []})["mine"].append(r)
    for r in rows:
        if r["path"] in groups and not any(r is m for m in mine) and r["title"] not in groups[r["path"]]["others"]:
            groups[r["path"]]["others"].append(r["title"])
    return list(groups.values())


def fsync_folder(path) -> None:
    """A new or renamed file's name, on the disk too."""
    with contextlib.suppress(OSError):
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


NO_PASSWORD_COPY = "no copy of the old password could be made"
# (root's side: the new password comes on stdin, only to see whether it's another one)
ROOT_KEEP_PASSWORD_SH = ('umask 077; N=$(cat); [ -s "$1" ] || { echo none; exit 0; }; '
                         '[ "$(cat -- "$1")" = "$N" ] && { echo none; exit 0; }; C="$1.old-$2"; i=1; '
                         'while [ -e "$C" ]; do i=$((i+1)); C="$1.old-$2-$i"; done; '
                         'if cp -p -- "$1" "$C" && cmp -s -- "$1" "$C"; then sync -- "$C" "$(dirname -- "$1")" 2>/dev/null || sync; echo "kept $C"; '
                         'else rm -f -- "$C"; echo failed; fi')


def keep_password_copy(path: str, new: str, root: bool = False) -> tuple[str, str]:
    """Before a password file gets a DIFFERENT password: the old one copied beside it, dated, private, and kept for good — backups
    made with it need it. Returns (the copy, "" when there's none to keep; why it couldn't be made)."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    if root:
        rc, out = _run_quiet(["sudo", "-n", "sh", "-c", ROOT_KEEP_PASSWORD_SH, "keep", str(path), stamp], timeout=60, input=new)
        last = (out.strip().splitlines() or [""])[-1]
        if rc == 0 and (last == "none" or last.startswith("kept ")):
            return last[5:] if last != "none" else "", ""
        return "", NO_PASSWORD_COPY if rc == 0 and last == "failed" else out.strip()[-200:] or "root didn't answer"
    copy = ""
    try:
        if not os.path.lexists(path):
            return "", ""
        data = Path(path).read_bytes()
        if not data.strip() or data.rstrip(b"\r\n") == new.encode().rstrip(b"\r\n"):      # (a space at an end counts: Borg reads it)
            return "", ""
        for n in range(1, 1000):
            try:
                fd = os.open(f"{path}.old-{stamp}" + (f"-{n}" if n > 1 else ""), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                copy = f"{path}.old-{stamp}" + (f"-{n}" if n > 1 else "")
                break
            except FileExistsError:
                continue
        else:
            return "", NO_PASSWORD_COPY
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        fsync_folder(os.path.dirname(path))
        return copy, ""
    except OSError as e:
        if copy:
            with contextlib.suppress(OSError):
                os.unlink(copy)
        return "", f"{NO_PASSWORD_COPY} ({e.strerror or e})"


# (whole and on the disk before it takes the old one's place: never an empty or half-written password file)
ROOT_WRITE_PASSWORD_SH = ('umask 077; D=$(dirname -- "$1"); [ -d "$D" ] || install -d -m 700 -- "$D" || exit 1; T=$(mktemp "$1.new-XXXXXX") || exit 1; '
                          'if cat > "$T" && chmod 600 -- "$T" && { sync -- "$T" 2>/dev/null || sync; } && mv -fT -- "$T" "$1"; then '
                          'sync -- "$D" 2>/dev/null || sync; else rm -f -- "$T"; exit 1; fi')


def write_secret_file(path: str, secret: str, sudo: bool = False) -> tuple[bool, str]:
    if sudo:
        rc, out = _run_quiet(["sudo", "-n", "sh", "-c", ROOT_WRITE_PASSWORD_SH, "write", str(path)], timeout=60, input=secret)
        if rc == 0:
            selinux_relabel(path)
        return rc == 0, "" if rc == 0 else out.strip()[-200:] or "root couldn't write it"
    tmp = ""
    try:
        path = password_path(path)      # (a link to it stays one: the file others use is the one that changes)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=os.path.basename(path)[:80] + ".tmp-", dir=os.path.dirname(path))      # (0600)
        with os.fdopen(fd, "w") as fh:
            fh.write(secret)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
        fsync_folder(os.path.dirname(path))
        return True, ""
    except OSError as e:
        if tmp:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
        return False, str(e.strerror or e)


def kopia_forget_format(config: Path) -> None:
    """Kopia keeps the piece of the repository that the password opens in its cache for a quarter of an hour: after a change, another
    job's connection still took the old password, and refused the new one."""
    with contextlib.suppress(OSError, ValueError, AttributeError, TypeError):
        cache = (json.loads(Path(config).read_text()).get("caching") or {}).get("cacheDirectory")
        for name in ("kopia.repository", "kopia.blobcfg") if cache else ():
            with contextlib.suppress(OSError):
                (Path(config).parent / cache / name).unlink()


# Kopia writes two small files at a password change, one after the other. Stopped between them (seen with Kopia 0.23, 2026-12-16) NEITHER
# password opens the repository any more. So both are set aside first, beside the new password's own copy: what was begun can be put back.
KOPIA_FORMAT = ("kopia.repository.f", "kopia.blobcfg.f")


def _kopia_format_copy(repo: str, name: str, local: Path, put: bool = False) -> str:
    """One of those files, copied from the repository to a file here, or back. "" = done, "none" = the repository has none, else why not."""
    try:
        if not repo.startswith("rclone:"):
            there = Path(os.path.expanduser(repo)) / name
            if not put:
                if not there.parent.is_dir():
                    return f"{there.parent} isn't there"
                if not there.exists():
                    return "none"
            a, b = (local, there) if put else (there, local)
            mode = there.stat().st_mode & 0o777 if put and there.exists() else 0o600
            fd, tmp = tempfile.mkstemp(prefix=b.name + ".tmp.", dir=b.parent)
            try:
                with os.fdopen(fd, "wb") as fh:
                    fh.write(a.read_bytes())
                    fh.flush()
                    os.fsync(fh.fileno())
                os.chmod(tmp, mode)
                os.replace(tmp, b)
            except BaseException:
                with contextlib.suppress(OSError):
                    os.unlink(tmp)
                raise
            fsync_folder(b.parent)
            return ""
        where = repo[len("rclone:"):].rstrip("/")
        there = where + ("" if where.endswith(":") else "/") + name
        if put:
            rc, out = _run_quiet(["rclone", "copyto", "--ignore-times", str(local), there], timeout=300, input="")
            return "" if rc == 0 else out.strip()[-200:] or "rclone couldn't copy it"
        rc, out = _run_quiet(["rclone", "lsf", "--files-only", "--max-depth", "1", "--include", f"/{name}", where], timeout=300, input="")
        if rc != 0:
            return out.strip()[-200:] or "rclone couldn't list it"
        if name not in out.split():
            return "none"
        rc, out = _run_quiet(["rclone", "copyto", there, str(local)], timeout=300, input="")
        if rc != 0 or not local.is_file():
            return out.strip()[-200:] or "rclone couldn't copy it"
        local.chmod(0o600)
        with open(local, "rb") as fh:
            os.fsync(fh.fileno())
        fsync_folder(local.parent)
        return ""
    except OSError as e:
        return str(e.strerror or e)


def kopia_set_aside(repo: str, kept: str) -> str:
    """Both files, beside the new password's own copy (KEPT.kopia.….key: filed with the passwords in a config backup; an old
    repository without the second: an empty one). "" = done, else why not."""
    for name in KOPIA_FORMAT:
        to = Path(f"{kept}.{name}.key")
        why = _kopia_format_copy(repo, name, to)
        if why == "none" and name != KOPIA_FORMAT[0]:
            try:
                to.touch(mode=0o600)
                continue
            except OSError as e:
                return str(e.strerror or e)
        if why:
            return f"{name} isn't in the repository" if why == "none" else why
    return ""


def _kopia_format_take_out(repo: str, name: str) -> bool:
    """A file that wasn't there before the change: out of Kopia's sight, not deleted."""
    if repo.startswith("rclone:"):
        there = repo[len("rclone:"):].rstrip("/")
        there += ("" if there.endswith(":") else "/") + name
        return _run_quiet(["rclone", "moveto", there, f"{there}.cut-off"], timeout=300, input="")[0] == 0
    try:
        there = Path(os.path.expanduser(repo)) / name
        os.replace(there, f"{there}.cut-off")
        return True
    except OSError:
        return False


def kopia_drop_aside(kept: str) -> None:
    for name in KOPIA_FORMAT:
        with contextlib.suppress(OSError):
            os.unlink(f"{kept}.{name}.key")


def kopia_put_back(repo: str) -> str:
    """A password change that was stopped between Kopia's two files: the one it had written is put back, and the old password opens the
    repository again. Only for exactly that: the other file is still, byte for byte, the one set aside. Returns the copy it was told by."""
    with tempfile.TemporaryDirectory(prefix="bm-kopia-") as td:
        now = {}
        for name in KOPIA_FORMAT:
            if _kopia_format_copy(repo, name, Path(td) / name):
                return ""      # (can't look, or not there: nothing is touched)
            now[name] = (Path(td) / name).read_bytes()
    main, cfg = KOPIA_FORMAT
    for f in sorted(RESTIC_SECRETS_DIR.glob(f"new-password-*.{main}.key")):
        kept = str(f)[:-len(f".{main}.key")]
        try:
            was, same = Path(f"{kept}.{cfg}.key").read_bytes(), f.read_bytes() == now[main]
        except OSError:
            continue
        if same and was != now[cfg] and (not _kopia_format_copy(repo, cfg, Path(f"{kept}.{cfg}.key"), put=True) if was else
                                         _kopia_format_take_out(repo, cfg)):
            return kept
    return ""


def _engine_password_env(kind: str, pl: dict, password: str | None = None) -> dict:
    """How this engine is given the password: the stored one (None), or this one. Never on a command line."""
    if kind == "borg":
        return {**(pl.get("envd") or {}), **({} if password is None else {"BORG_PASSPHRASE": password})}
    if kind == "kopia":
        return {**(pl.get("envd") or {}), **({} if password is None else {"KOPIA_PASSWORD": password})}
    return {"RESTIC_REPOSITORY": pl["repo"], **(pl.get("env") or {}), "RESTIC_PASSWORD_COMMAND": "",
            **({"RESTIC_PASSWORD_FILE": pl["pass_file"]} if password is None else {"RESTIC_PASSWORD": password, "RESTIC_PASSWORD_FILE": ""})}


def repo_password_opens(kind: str, pl: dict, password: str | None = None) -> bool:
    """Does the stored password (None) or this one open the repository?"""
    env = _engine_password_env(kind, pl, password)
    if kind == "borg":      # (only a look: never kept out by a lock)
        return _run_quiet(["borg", "info", "--bypass-lock", pl["repo"]], timeout=300, env=env, input="")[0] == 0
    if kind == "kopia":
        kopia_forget_format(Path(env.get("KOPIA_CONFIG_PATH") or "/nonexistent"))
        return _run_quiet(["kopia", "repository", "status"], timeout=300, env=env, input="")[0] == 0
    return restic_env_run(env, [*(pl.get("flags") or []), "cat", "config"], sudo=bool(pl.get("sudo")))[0] == 0


def _engine_password_set(kind: str, pl: dict, new: str, before) -> tuple[bool, list[str]]:
    """Borg and Kopia know one password: it's replaced in one go."""
    log = []
    if not repo_password_opens(kind, pl):
        kept = kopia_put_back(pl["repo"]) if kind == "kopia" else ""      # (an earlier change, cut off half-way)
        if not kept or not repo_password_opens(kind, pl):
            return False, ["The stored password doesn't open this repository, or it can't be reached right now."]
        log.append("An earlier password change was cut off half-way. What it had written was put back first: the stored password opens the "
                   f"repository again, and {kept} (that change's new password) isn't needed any more.")
        kopia_drop_aside(kept)
    why = before()
    if why:
        return False, [*log, why]
    var, cmd = ("BORG_NEW_PASSPHRASE", ["borg", "key", "change-passphrase", pl["repo"]]) if kind == "borg" else \
        ("KOPIA_NEW_PASSWORD", ["kopia", "repository", "change-password"])
    rc, out = _run_quiet(cmd, timeout=600, env={**_engine_password_env(kind, pl), var: new}, input="")
    if rc != 0:
        return False, [*log, f"{kind} couldn't change it: {out.strip()[-400:]}"]
    ok = repo_password_opens(kind, pl, new)
    return ok, [*log, "Password changed, and checked: the new one opens the repository." if ok else
                "The password was changed, but the new one doesn't open the repository yet."]


def repo_password_change(state: dict, kind: str, pl: dict, action: str, new: str, name: str) -> dict:
    """Change a repository's password, for every job and plan that uses it. pl: {repo, pass_file, sudo, env, flags} (restic) or
    {repo, pass_file, envd} (borg, kopia). action: list · passwd / rotate (the old password stops working) · add (restic: both work).
    Returns {ok, log, keys, kept (the new password's own copy: "" once every file has it), copies (file → the old password's copy),
    updated, failed, …}; with root's files left in "failed", call store_repo_password again once sudo has its password."""
    pl = {**pl, "pass_file": os.path.expanduser(pl["pass_file"])}
    res: dict = {"ok": False, "log": [], "keys": [], "kept": "", "copies": {}, "updated": [], "failed": [], "done": set(), "left": set(), "scripts": [],
                 "kind": kind, "pl": pl, "action": action, "name": name, "old_key": ""}
    kind, ready, unsure = "restic" if kind == "backrest" else kind, False, False
    if action == "list":
        res["ok"], res["log"], res["keys"] = restic_key_op(pl["repo"], pl["pass_file"], "list", "", bool(pl.get("sudo")), pl.get("env"),
                                                           flags=pl.get("flags"))
        return res

    copies, root_copies = [], []

    def before() -> str:
        nonlocal ready
        take_in_settings(state)      # (a job another window added meanwhile counts too)
        for g in password_groups(state, kind, pl["repo"], pl["pass_file"], bool(pl.get("sudo"))):
            if g["others"]:      # (never written over: the old password stays where it is)
                continue
            copy, why = keep_password_copy(g["path"], new, g["root"])
            if why:
                return f"The old password couldn't be put aside first ({g['path']}: {why}), so nothing was changed."
            if copy:
                res["copies"][g["path"]] = copy
                (root_copies if g["root"] else copies).append(copy)
        try:
            RESTIC_SECRETS_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
            fd, res["kept"] = tempfile.mkstemp(prefix=f"new-password-{sanitize_slug(name or 'job')[:60]}-", suffix=".pass", dir=RESTIC_SECRETS_DIR)
            with os.fdopen(fd, "w") as fh:
                fh.write(new + "\n")
                fh.flush()
                os.fsync(fh.fileno())
            fsync_folder(RESTIC_SECRETS_DIR)
            why = kopia_set_aside(pl["repo"], res["kept"]) if kind == "kopia" else ""
            if why:
                return f"Kopia's own files that the password opens couldn't be copied first ({why}), so nothing was changed."
        except OSError as e:
            return f"The new password couldn't be put on this disk first ({e.strerror or e}), so nothing was changed."
        ready = True
        return ""

    if kind == "restic":
        res["ok"], res["log"], res["keys"] = restic_key_op(pl["repo"], pl["pass_file"], "add", new, bool(pl.get("sudo")), pl.get("env"),
                                                           before, pl.get("flags"))
        if action != "add":
            res["old_key"] = next((str(k.get("id") or "") for k in res["keys"] if k.get("current")), "")
    else:
        res["ok"], res["log"] = _engine_password_set(kind, pl, new, before)
    if not res["ok"] and ready:
        # (cut off in the middle — a lost connection, a time limit — it may have changed all the same)
        if repo_password_opens(kind, pl, new):
            res["ok"] = True
            res["log"].append("The repository takes the new password all the same.")
        elif repo_password_opens(kind, pl):
            if kind != "restic" and any("timed out after" in x for x in res["log"]):      # (the far side may still finish it)
                unsure = True
                res["log"].append("It took too long and was stopped. The old password still opens the repository. In case the change goes "
                                  f"through after all, the new one is kept in {res['kept']}.")
        elif kind == "kopia" and kopia_put_back(pl["repo"]) and repo_password_opens(kind, pl):
            res["log"].append("Kopia was stopped half-way. What it had written was put back: the old password opens the repository as before.")
        else:
            unsure = True
            res["log"].append("⚠️ Neither password opens the repository right now, so it isn't known which one counts. The new one is kept in "
                              f"{res['kept']} — try again when the repository can be reached.")
    if not res["ok"] and not unsure:      # (nothing changed: nothing is left behind)
        if root_copies:
            _run_quiet(["sudo", "-n", "rm", "-f", "--", *root_copies])
        for p in [*copies, *([res["kept"]] if res["kept"] else [])]:
            with contextlib.suppress(OSError):
                os.unlink(p)
        if kind == "kopia" and res["kept"]:
            kopia_drop_aside(res["kept"])
        res["kept"], res["copies"] = "", {}
    if res["ok"]:
        if kind == "kopia":      # (changed as a whole: nothing to put back)
            kopia_drop_aside(res["kept"])
        log_activity("Security", f"Password changed for {_no_login(pl['repo'])} ({name})")
        store_repo_password(state, res, new)
    return res


def store_repo_password(state: dict, res: dict, new: str) -> None:
    """The repository takes the new password: put it in every file that opens it. A file that opens other backups too stays as it is, and
    this repository's jobs get their own. May be called again for what failed (res["failed"]: (what, path, root, why))."""
    kind, pl, done = "restic" if res["kind"] == "backrest" else res["kind"], res["pl"], res["done"]
    res["updated"], res["failed"] = [u for u in res["updated"] if u[1] in done], []
    moved: list[tuple[dict, dict, str]] = []      # (what's named in the settings, the file's row, the new file)
    if kind == "kopia":
        for r in stored_passwords(state):
            if r["kind"] == "kopia" and repo_key(r["repo"]) == repo_key(pl["repo"]):
                kopia_forget_format(kopia_config_path(r["job"], r["repo"]))
    for g in password_groups(state, kind, pl["repo"], pl["pass_file"], bool(pl.get("sudo"))):
        path, root = g["path"], g["root"]
        what = ", ".join(dict.fromkeys(r["title"] for r in g["mine"])) or res["name"]
        if path in done or path in res["left"]:
            continue
        if g["others"]:
            if root or not g["mine"]:      # (root's are named after their plan; or no job of this repository names the file)
                res["failed"].append((what, path, root, f"it also opens {', '.join(g['others'])}, so it was left as it is"))
                continue
            try:
                fd, own = new_secret_file(RESTIC_SECRETS_DIR, ("" if kind == "restic" else f"{kind}-") + g["mine"][0]["job"]["name"], ".pass")
                with os.fdopen(fd, "w") as fh:
                    fh.write(new)
                    fh.flush()
                    os.fsync(fh.fileno())
                fsync_folder(RESTIC_SECRETS_DIR)
            except OSError as e:
                res["failed"].append((what, path, root, f"a file of its own couldn't be made ({e.strerror or e})"))
                continue
            moved += [(r["at"], r, own) for r in g["mine"]]
            res["left"].add(path)
            res["log"].append(f"{what}: has a password file of its own now, {own}. {path} stays as it is: it also opens {', '.join(g['others'])}.")
            continue
        if path not in res["copies"]:      # (came to use this repository while its password was being changed)
            copy, why = keep_password_copy(path, new, root)
            if why:
                res["failed"].append((what, path, root, why))
                continue
            if copy:
                res["copies"][path] = copy
        good, err = write_secret_file(path, new, root)
        if good:
            done.add(path)
            res["updated"].append((what, path, root))
        else:
            res["failed"].append((what, path, root, err))
    _store_own_password_files(state, res, moved)
    if res["failed"]:
        if res["old_key"]:      # (one of them has only the old password: taking it away would lock that job out)
            res["log"].append("The old password still opens this repository too, because not every job has the new one yet.")
        return
    if res["old_key"]:
        env = _engine_password_env("restic", pl, new)
        rc, out = restic_env_run(env, [*(pl.get("flags") or []), "key", "remove", res["old_key"]], sudo=bool(pl.get("sudo")))
        res["log"].append(f"Removed the old key {res['old_key'][:8]}: the old password no longer opens it." if rc == 0 else
                          f"⚠️ Couldn't remove the old key {res['old_key'][:8]} ({out.strip()[-200:]}): the old password still works too.")
        res["old_key"] = ""
    if res["kept"]:
        with contextlib.suppress(OSError):
            os.unlink(res["kept"])
        res["kept"] = ""


def _store_own_password_files(state: dict, res: dict, moved: list) -> None:
    """The settings name the new files, and the jobs' scripts are written with them."""
    before = [(at, at.get("password_file")) for at, _r, _own in moved]
    marks = False
    for kind, job in all_jobs(state):      # (an exported Borg key opens with the password it was exported under)
        if kind == "borg" and isinstance(job.get("key_exported"), dict):
            for k, v in list(job["key_exported"].items()):
                if res["kind"] == "borg" and isinstance(v, dict) and repo_key(v.get("repo") or "") == repo_key(res["pl"]["repo"]):
                    marks = bool(job["key_exported"].pop(k)) or marks
    for at, _r, own in moved:
        at["password_file"] = own
    if moved or marks:
        try:
            save_state(state)
        except Exception as e:  # noqa: BLE001 — (a full disk: the jobs go on with the file they have)
            for at, old in before:
                at["password_file"] = old
            was = {own: r["path"] for _a, r, own in moved}      # (taken in from another window meanwhile: they're other objects now)
            for r in stored_passwords(state):
                if r["at"] is not None and r["path"] in was:
                    r["at"]["password_file"] = was[r["path"]]
            for own in {o for _a, _r, o in moved}:
                with contextlib.suppress(OSError):
                    os.unlink(own)
            res["left"] -= {r["path"] for _a, r, _o in moved}
            res["failed"] += [(r["title"], r["path"], False, f"the settings couldn't be saved ({getattr(e, 'strerror', None) or e})") for _a, r, _o in moved]
            return
    for _at, r, own in moved:
        res["done"].add(own)
        if (r["title"], own, False) not in res["updated"]:
            res["updated"].append((r["title"], own, False))
        if (r["kind"], r["job"]["name"], own) not in res["scripts"]:
            res["scripts"].append((r["kind"], r["job"]["name"], own))
    for item in list(res["scripts"]):
        kind, name, own = item
        job = next((j for k, j in all_jobs(state) if k == kind and j.get("name") == name), None)
        try:
            ok, msg = (True, "") if job is None else generate_restic_backup_files(job, state) if kind == "restic" else \
                generate_engine_backup_files(job, state)
        except Exception as e:  # noqa: BLE001
            ok, msg = False, str(e)
        if ok:
            res["scripts"].remove(item)
        else:
            res["failed"].append((job_title(kind, job), own, False, f"its script couldn't be written again ({msg}): open ✏️ Edit and save it once"))


def own_password_file(state: dict, kind: str, name: str, repo: str, slug: str, custom: str, typed: str) -> tuple[str, str, str]:
    """A password typed for a job, while its file also opens ANOTHER backup: that file is never written over. Returns
    (the name to use, the chosen file — "" when the job gets one of its own instead —, the file left alone or "")."""
    path = password_path(custom or RESTIC_SECRETS_DIR / f"{slug}.pass")
    have = read_password_file(path)
    if not typed or not have or have == typed:
        return slug, custom, ""
    rows = [r for r in stored_passwords(state) if not (r["kind"] == kind and r["job"].get("name") == name and r["at"] is r["job"])]
    if not any(r["path"] == path and (kind == "tar" or r["kind"] != kind or repo_key(r["repo"]) != repo_key(repo)) for r in rows):
        return slug, custom, ""
    used, out, n = {r["path"] for r in rows}, slug, 1
    while password_path(RESTIC_SECRETS_DIR / f"{out}.pass") in used | {path}:
        n += 1
        out = f"{slug}-{n}"
    return out, "", path
