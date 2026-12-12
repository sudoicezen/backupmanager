# --- 🧩 YOUR OWN PLUGINS: .py files in ~/.config/backupmanager/plugins — loaded only once you approved that exact
# file (its SHA-256: a changed file asks again); official ones are pinned here like the modules. See PLUGINS.md ---
# The owner's choice (2026-12-11): anyone may write (or have their LLM write) plugins for their own computer. A plugin
# is Python that runs with your rights inside this app — so it never loads by itself: you approve each file once,
# after seeing what it says it is and where it is, with a typed "I agree"; a file anyone but you could change is
# refused. A plugin gets the app's building blocks as `bm` (the same handle the Docker module uses).

LOCAL_PLUGINS_DIR = CONFIG_DIR / "plugins"
OFFICIAL_PLUGINS_DIR = CONFIG_DIR / "official-plugins"   # (apart from yours: never mistaken for one of them)
LOCAL_PLUGINS: dict[str, object] = {}      # file name → the loaded plugin (its module)

# official plugins: shipped in modules/ and pinned like the modules (tools/build.py keeps the fingerprints right);
# installing one needs no approval — this version of backupmanager vouches for exactly that file
OFFICIAL_PLUGINS: dict[str, dict] = {
    "immich": {"title": "Immich (photos)", "file": "plugin_immich.py",
               "sha256": "10258ee45221e9b0130ba264a5c107db840bdcfbd6a3509d3ed89d694965ae6b",
               "about": "Back up your Immich photo library the way Immich's own docs say: its database dump and "
                        "the right folders, together — and how to put it back.",
               # (🧩 Plugins table + 🚀 Guided Setup: its line, and how a running one is recognised)
               "group": "📸 Photos", "goal": "back up my Immich photo library (database + photos together)",
               "tools": ["docker", "docker-compose"], "detect_image": "immich-app/immich-server"},
}


def escape_markup(text: str) -> str:
    """Text shown exactly as written — every [ escaped (a plugin's words can't style anything, e.g. hide itself)."""
    return str(text).replace("[", "\\[")   # (Textual: \\[ is a plain [; a backslash elsewhere stays as it is)


def plugin_meta(text: str) -> dict:
    """The PLUGIN = {...} a plugin file declares — read WITHOUT running it (shown before you approve it)."""
    import ast
    if len(text) > 1_000_000:      # (a plugin is a small file: a huge one would freeze the app being shown)
        return {"error": "it's over 1 MB — far bigger than a plugin is"}
    try:
        tree = ast.parse(text)
    except SyntaxError as e:
        return {"error": f"it isn't valid Python (line {e.lineno})"}
    except (MemoryError, RecursionError, ValueError):
        return {"error": "it can't be read as Python (too deeply nested)"}
    # (PLUGIN must be set exactly once, at the top level, to plain values — otherwise what's shown here could differ
    # from what runs: a second PLUGIN later in the file would be the one that counts)
    sets = [n for n in ast.walk(tree) if (isinstance(n, ast.Assign) and any(
        isinstance(t, ast.Name) and t.id == "PLUGIN" for t in n.targets)) or
        (isinstance(n, (ast.AnnAssign, ast.AugAssign)) and isinstance(n.target, ast.Name) and n.target.id == "PLUGIN")]
    if not sets:
        return {"error": "it has no PLUGIN = {...} (see PLUGINS.md)"}
    if len(sets) > 1 or sets[0] not in tree.body or isinstance(sets[0], ast.AugAssign):
        return {"error": "it sets PLUGIN more than once (or not at the top) — what it says it is can't be trusted"}
    try:
        meta = ast.literal_eval(sets[0].value)
    except (ValueError, TypeError, MemoryError, RecursionError, SyntaxError):
        return {"error": "its PLUGIN = {...} isn't plain values"}
    return meta if isinstance(meta, dict) else {"error": "PLUGIN isn't a {...}"}


def plugin_file_problem(p: Path) -> str | None:
    """A plugin file anyone but you could change is never loaded (it would run as you)."""
    try:
        st = os.lstat(p)
        dst = os.stat(p.parent)
    except OSError as e:
        return f"can't be read ({e.strerror})"
    if os.path.islink(p) or not stat.S_ISREG(st.st_mode):
        return "isn't a plain file (a link?)"
    if st.st_uid != os.getuid() or dst.st_uid != os.getuid():
        return "isn't yours (the file or its folder belongs to someone else)"
    if st.st_mode & 0o022 or dst.st_mode & 0o022:
        return "others could change it (the file or its folder is writable by others: chmod go-w)"
    return None


def local_plugin_files() -> list[Path]:
    return sorted(p for p in LOCAL_PLUGINS_DIR.glob("*.py")) if LOCAL_PLUGINS_DIR.is_dir() else []


def local_plugin_status(state: dict, p: Path) -> tuple[str, str]:
    """(status, why): 'loaded', 'approved' (not loaded yet), 'new', 'changed', 'refused', 'broken'."""
    bad = plugin_file_problem(p)
    if bad:
        return "refused", bad
    try:
        sha = _sha256_bytes(p.read_bytes())
    except OSError as e:
        return "refused", str(e)
    ok = (state.get("local_plugins") or {}).get(p.name)
    if p.name in LOCAL_PLUGINS:
        return "loaded", ""
    if p.name in (state.get("plugins_distrusted") or []):
        return "new", "you stopped trusting it"
    if ok and ok == sha:
        return "approved", ""
    return ("changed", "it changed since you approved it") if ok else ("new", "not approved yet")


def load_local_plugin(state: dict, p: Path) -> tuple[bool, str]:
    """Run an approved plugin file (checked again right before): it gets `bm`. (ok, problem)"""
    st, why = local_plugin_status(state, p)
    if st == "loaded":
        return True, ""
    if st != "approved":
        return False, why
    data = p.read_bytes()
    if _sha256_bytes(data) != (state.get("local_plugins") or {}).get(p.name):
        return False, "it changed while being checked"
    import types
    mod = types.ModuleType(f"backupmanager_plugin_{p.stem}")
    mod.__file__ = str(p)
    mod.bm = sys.modules[__name__]
    try:
        exec(compile(data, str(p), "exec"), mod.__dict__)
    except (Exception, SystemExit) as e:  # noqa: BLE001 — a plugin's mistake never stops the app
        return False, f"it didn't load: {type(e).__name__}: {e}"
    if not isinstance(getattr(mod, "PLUGIN", None), dict):
        return False, "it has no PLUGIN = {...}"
    LOCAL_PLUGINS[p.name] = mod
    return True, ""


# The exact files 2026.12.10.177 put into YOUR plugins folder (the only version that did)
_OFFICIAL_177 = {"immich": "ce9c47d72ebdbd18ecfdc0d1774926f81b987f697685411fa3d0b1dcb85a8f5a"}


def _move_official_copies() -> None:
    """2026.12.10.177 installed official plugins into YOUR plugins folder: such a copy moves to their own folder (it
    loads there only if it's the exact pinned file — otherwise it's offered as an update). Only the exact file .177
    put there: a copy you edited (PLUGINS.md says to start from it) stays yours, where it is."""
    for pid in OFFICIAL_PLUGINS:
        old, new = LOCAL_PLUGINS_DIR / f"{pid}.py", official_path(pid)
        try:
            if old.is_file() and not old.is_symlink() and not new.exists():
                if hashlib.sha256(old.read_bytes()).hexdigest() == _OFFICIAL_177.get(pid):
                    OFFICIAL_PLUGINS_DIR.mkdir(parents=True, exist_ok=True)
                    os.chmod(OFFICIAL_PLUGINS_DIR, 0o700)
                    os.replace(old, new)
        except OSError:
            pass


def load_local_plugins(state: dict) -> list[str]:
    """At start-up: every approved plugin whose file is still exactly the one approved. Returns problems.
    BM_NO_PLUGINS=1 (or --no-plugins): none at all — a way in when one of them goes wrong at start-up."""
    if os.environ.get("BM_NO_PLUGINS") == "1" or "--no-plugins" in sys.argv:
        return ["Add-ons are off for this start (--no-plugins / BM_NO_PLUGINS=1)."]
    _move_official_copies()
    probs = []
    for p in local_plugin_files():
        st, why = local_plugin_status(state, p)
        if st == "approved":
            ok, why = load_local_plugin(state, p)
            if not ok:
                probs.append(f"🧩 {p.name}: {why}")
        elif st in ("changed", "refused"):
            probs.append(f"🧩 {p.name}: {why} — not loaded")
    for pid in OFFICIAL_PLUGINS:   # (official ones: their own folder, loaded only as the exact pinned file)
        st = official_plugin_state(state, pid)
        if st == "ready":
            ok, why = load_official_plugin(state, pid)
            if not ok:
                probs.append(f"🧩 {OFFICIAL_PLUGINS[pid]['title']}: {why}")
        elif st == "outdated":
            probs.append(f"🧩 {OFFICIAL_PLUGINS[pid]['title']}: an update is ready — 🧩 Plugins › it › ✅ Install / Turn On")
    return probs


def plugin_doctor_rows(mod, state: dict) -> list[dict]:
    """A plugin's Setup Doctor rows — only well-formed ones, with the fields the Doctor's table needs."""
    rows = plugin_call(mod, "doctor_rows", state, default=[])
    out = []
    for r in rows if isinstance(rows, (list, tuple)) else []:
        if isinstance(r, dict) and all(isinstance(r.get(k), str) for k in ("sev", "job", "problem", "fix")):
            out.append({"sev": r["sev"][:4], "job": r["job"][:80], "problem": r["problem"][:500],
                        "fix": r["fix"][:300], "kind": "all", "ref": {}, "action": ""})
    return out


def plugin_call(mod, fn: str, *args, default=None):
    """A plugin's function, its mistakes caught (said, never crashing the app)."""
    f = getattr(mod, fn, None)
    if not callable(f):
        return default
    try:
        return f(*args)
    except (Exception, SystemExit) as e:  # noqa: BLE001 — sys.exit() in a plugin never closes the app either
        log_activity("Plugin", f"{getattr(mod, '__file__', '?')}: {fn} failed: {type(e).__name__}: {e}")
        return default


def official_local_copy(pid: str) -> bytes | None:
    """The pinned file from a git checkout next to the app (no download needed), or None."""
    info = OFFICIAL_PLUGINS[pid]
    for c in (Path(os.path.abspath(sys.argv[0] or __file__)).parent / "modules" / info["file"],
              Path(os.path.abspath(__file__)).parent / "modules" / info["file"]):
        try:
            b = c.read_bytes() if c.is_file() else b""
        except OSError:
            continue
        if b and _sha256_bytes(b) == info["sha256"]:   # (the very bytes checked are the ones written)
            return b
    return None


def install_official_plugin(pid: str) -> tuple[bool, str]:
    """An official plugin: the exact file this version pins (a git checkout's copy, or downloaded), into your
    plugins folder."""
    info = OFFICIAL_PLUGINS[pid]
    data = official_local_copy(pid)
    if data is None:
        data, err = fetch_module_bytes(info["file"], info["sha256"])
        if data is None:
            return False, err
    OFFICIAL_PLUGINS_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(OFFICIAL_PLUGINS_DIR, 0o700)
    dest = official_path(pid)
    tmp = dest.with_suffix(".part")
    tmp.write_bytes(data)
    tmp.chmod(0o600)
    os.replace(tmp, dest)
    return True, str(dest)


def official_path(pid: str) -> Path:
    return OFFICIAL_PLUGINS_DIR / f"{pid}.py"


def official_plugin_state(state: dict, pid: str) -> str:
    """'on' (loaded), 'ready' (the exact pinned file, not loaded yet), 'off' (you turned it off), 'outdated' (another
    version's copy: an update is offered), 'missing'."""
    if f"official:{pid}" in LOCAL_PLUGINS:
        return "on"
    p = official_path(pid)
    try:
        data = p.read_bytes() if p.is_file() and not p.is_symlink() else None
    except OSError:
        data = None
    if data is None:
        return "missing"
    if _sha256_bytes(data) != OFFICIAL_PLUGINS[pid]["sha256"]:
        return "outdated"
    return "off" if pid in (state.get("official_off") or []) else "ready"


def load_official_plugin(state: dict, pid: str) -> tuple[bool, str]:
    """Run an official plugin — only the exact file this version pins (read once: what's checked is what runs)."""
    if f"official:{pid}" in LOCAL_PLUGINS:
        return True, ""
    p = official_path(pid)
    try:
        data = p.read_bytes()
    except OSError as e:
        return False, f"it isn't installed ({e.strerror})"
    if _sha256_bytes(data) != OFFICIAL_PLUGINS[pid]["sha256"]:
        return False, "its file isn't the one this version of backupmanager pins — ✅ Install / Turn On updates it"
    import types
    mod = types.ModuleType(f"backupmanager_official_{pid}")
    mod.__file__ = str(p)
    mod.bm = sys.modules[__name__]
    try:
        exec(compile(data, str(p), "exec"), mod.__dict__)
    except (Exception, SystemExit) as e:  # noqa: BLE001
        return False, f"it didn't load: {type(e).__name__}: {e}"
    LOCAL_PLUGINS[f"official:{pid}"] = mod
    return True, ""


def official_detect() -> dict[str, str]:
    """Official plugins whose program runs here (for 🚀 Guided Setup's ✔): {pid: what was found}."""
    found = {}
    for cli in ("docker", "podman"):
        if not shutil.which(cli):
            continue
        rc, out = _run_quiet([cli, "ps", "--format", "{{.Image}}"], timeout=10)
        for pid, info in OFFICIAL_PLUGINS.items():
            if rc == 0 and info.get("detect_image") and info["detect_image"] in out:
                found[pid] = f"{info['title']} runs here ({cli})"
    return found


def addon_page_spec(spec) -> dict:
    """An add-on's page(app) answer, made safe to draw: plain text everywhere (shown as written), a table of
    strings, functions only where functions belong. A broken answer becomes an empty page that says so."""
    out = {"title": "", "intro": "", "columns": ["—"], "rows": [], "row_actions": None, "actions": [], "error": ""}
    if not isinstance(spec, dict):
        out["error"] = "⚠️ This add-on's page didn't answer (see 📜 Activity)."
        return out
    out["title"] = str(spec.get("title") or "")[:120]
    out["intro"] = str(spec.get("intro") or "")[:2000]
    cols = spec.get("columns") if isinstance(spec.get("columns"), (list, tuple)) else []
    out["columns"] = [str(c)[:60] for c in cols][:12] or ["—"]
    rows = spec.get("rows") if isinstance(spec.get("rows"), (list, tuple)) else []
    n = len(out["columns"])
    for r in list(rows)[:2000]:
        cells = [str(x)[:300] for x in (r if isinstance(r, (list, tuple)) else [r])][:n]
        out["rows"].append(cells + [""] * (n - len(cells)))
    out["row_actions"] = spec.get("row_actions") if callable(spec.get("row_actions")) else None
    acts = spec.get("actions") if isinstance(spec.get("actions"), (list, tuple)) else []
    out["actions"] = [(str(a[0]), a[1]) for a in acts if isinstance(a, (list, tuple)) and len(a) == 2 and callable(a[1])]
    return out
