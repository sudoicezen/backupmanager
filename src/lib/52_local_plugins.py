# --- 🧩 YOUR OWN PLUGINS: .py files in ~/.config/backupmanager/plugins — loaded only once you approved that exact
# file (its SHA-256: a changed file asks again); official ones are pinned here like the modules. See PLUGINS.md ---
# The owner's choice (2026-12-11): anyone may write (or have their LLM write) plugins for their own computer. A plugin
# is Python that runs with your rights inside this app — so it never loads by itself: you approve each file once,
# after seeing what it says it is and where it is, with a typed "I agree"; a file anyone but you could change is
# refused. A plugin gets the app's building blocks as `bm` (the same handle the Docker module uses).

LOCAL_PLUGINS_DIR = CONFIG_DIR / "plugins"
LOCAL_PLUGINS: dict[str, object] = {}      # file name → the loaded plugin (its module)

# official plugins: shipped in modules/ and pinned like the modules (tools/build.py keeps the fingerprints right);
# installing one needs no approval — this version of backupmanager vouches for exactly that file
OFFICIAL_PLUGINS: dict[str, dict] = {
    "immich": {"title": "Immich (photos)", "file": "plugin_immich.py",
               "sha256": "ce9c47d72ebdbd18ecfdc0d1774926f81b987f697685411fa3d0b1dcb85a8f5a",
               "about": "Back up your Immich photo library the way Immich's own docs say: its database dump and "
                        "the right folders, together — and how to put it back."},
}


def escape_markup(text: str) -> str:
    """Text shown exactly as written — every [ escaped (a plugin's words can't style anything, e.g. hide itself)."""
    return str(text).replace("[", "\\[")   # (Textual: \\[ is a plain [; a backslash elsewhere stays as it is)


def plugin_meta(text: str) -> dict:
    """The PLUGIN = {...} a plugin file declares — read WITHOUT running it (shown before you approve it)."""
    import ast
    try:
        tree = ast.parse(text)
    except SyntaxError as e:
        return {"error": f"it isn't valid Python (line {e.lineno})"}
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
    except ValueError:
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


def official_sha(name: str) -> str:
    """The pinned fingerprint when <name> is an official plugin's file ('' otherwise)."""
    return next((i["sha256"] for k, i in OFFICIAL_PLUGINS.items() if f"{k}.py" == name), "")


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
    if (sha == official_sha(p.name) and not ok) or (ok and ok == sha):
        return "approved", ""
    if official_sha(p.name) and not ok:   # (an official plugin from an older version: an update is offered)
        return "outdated", "an older copy of the official plugin — update it"
    return ("changed", "it changed since you approved it") if ok else ("new", "not approved yet")


def load_local_plugin(state: dict, p: Path) -> tuple[bool, str]:
    """Run an approved plugin file (checked again right before): it gets `bm`. (ok, problem)"""
    st, why = local_plugin_status(state, p)
    if st == "loaded":
        return True, ""
    if st != "approved":
        return False, why
    data = p.read_bytes()
    if _sha256_bytes(data) not in {(state.get("local_plugins") or {}).get(p.name), official_sha(p.name)}:
        return False, "it changed while being checked"
    import types
    mod = types.ModuleType(f"backupmanager_plugin_{p.stem}")
    mod.__file__ = str(p)
    mod.bm = sys.modules[__name__]
    try:
        exec(compile(data, str(p), "exec"), mod.__dict__)
    except Exception as e:  # noqa: BLE001 — a plugin's mistake never stops the app
        return False, f"it didn't load: {type(e).__name__}: {e}"
    if not isinstance(getattr(mod, "PLUGIN", None), dict):
        return False, "it has no PLUGIN = {...}"
    LOCAL_PLUGINS[p.name] = mod
    return True, ""


def load_local_plugins(state: dict) -> list[str]:
    """At start-up: every approved plugin whose file is still exactly the one approved. Returns problems."""
    probs = []
    for p in local_plugin_files():
        st, why = local_plugin_status(state, p)
        if st == "approved":
            ok, why = load_local_plugin(state, p)
            if not ok:
                probs.append(f"🧩 {p.name}: {why}")
        elif st in ("changed", "refused", "outdated"):
            probs.append(f"🧩 {p.name}: {why} — not loaded")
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
    except Exception as e:  # noqa: BLE001
        log_activity("Plugin", f"{getattr(mod, '__file__', '?')}: {fn} failed: {type(e).__name__}: {e}")
        return default


def install_official_plugin(pid: str) -> tuple[bool, str]:
    """An official plugin: the exact file this version pins (a git checkout's copy, or downloaded), into your
    plugins folder."""
    info = OFFICIAL_PLUGINS[pid]
    data = None
    for c in (Path(os.path.abspath(sys.argv[0] or __file__)).parent / "modules" / info["file"],
              Path(os.path.abspath(__file__)).parent / "modules" / info["file"]):
        try:
            b = c.read_bytes() if c.is_file() else b""
        except OSError:
            continue
        if b and _sha256_bytes(b) == info["sha256"]:   # (the very bytes checked are the ones written)
            data = b
            break
    if data is None:
        data, err = fetch_module_bytes(info["file"], info["sha256"])
        if data is None:
            return False, err
    LOCAL_PLUGINS_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(LOCAL_PLUGINS_DIR, 0o700)
    dest = LOCAL_PLUGINS_DIR / f"{pid}.py"
    tmp = dest.with_suffix(".part")
    tmp.write_bytes(data)
    tmp.chmod(0o600)
    os.replace(tmp, dest)
    return True, str(dest)
