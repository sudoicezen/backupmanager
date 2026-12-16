# =========================================================================================
# --- SELF-UPDATE FROM GITHUB ---
# =========================================================================================
UPDATE_REPO = "sudoicezen/backupmanager"
UPDATE_BRANCH = "main"
UPDATE_SCRIPT_NAME = "backupmanager.py"
# Signed releases: SHA256SUMS lists the script's checksum and SHA256SUMS.sig is an SSH signature of it
# (tools/sign-release.sh). Public keys listed here — or trusted on the Updates page — are required to have signed
# an update before it's installed. Public keys only (never a private key).
RELEASE_SIGNERS: list[str] = []
RELEASE_NAMESPACE = "backupmanager-release"
SUMS_NAME = "SHA256SUMS"
_SSH_PUBKEY_RE = re.compile(r"^(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp\d+|sk-ssh-ed25519@openssh\.com|"
                            r"sk-ecdsa-sha2-nistp256@openssh\.com) [A-Za-z0-9+/]+={0,3}( .*)?$")
UPDATE_CHECK_INTERVAL = 20 * 3600  # automatic checks at most about once a day


_UPDATE_REF: dict = {"sha": "", "at": 0.0}


def _update_ref() -> str:
    """The branch's newest commit id. raw.githubusercontent.com caches a branch name for ~5 minutes, so a
    check right after a push saw the old version; a commit id is never stale. Falls back to the branch."""
    if time.time() - _UPDATE_REF["at"] < 60 and _UPDATE_REF["sha"]:
        return _UPDATE_REF["sha"]
    try:
        req = urllib.request.Request(f"https://api.github.com/repos/{UPDATE_REPO}/commits/{UPDATE_BRANCH}",
                                     headers={"Accept": "application/vnd.github.sha",
                                              "User-Agent": f"backupmanager/{APP_VERSION}"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            sha = resp.read(100).decode().strip()
        if re.fullmatch(r"[0-9a-f]{40}", sha):
            _UPDATE_REF.update(sha=sha, at=time.time())
            return sha
    except Exception:
        debug_swallowed("_update_ref")
    return UPDATE_BRANCH


# --- OPTIONAL MODULES: downloaded on request, verified against this version's fingerprints ---
MODULES_DIR = CONFIG_DIR / "modules"
# id: (title, file in the repo's modules/ folder, sha256 of that file for THIS version, required modules, view)
MODULE_INDEX: dict[str, dict] = {
    "container_common": {"title": "Containers — shared screens", "file": "container_common.py",
                         "sha256": "4c4ac616c5662152539df65eceecda88ec9a3ac985087acf181fd0e4fe6f04e8", "requires": [], "view": "",
                         "about": "Used by the Docker and Podman modules; installed with them."},
    "docker": {"title": "Docker", "file": "docker.py", "sha256": "8ad13ec31cab29bd39b36f8efd549ae1a0896e94ad7fede61532b7397cc36465", "requires": ["container_common"],
               "view": "view-docker", "about": "Containers, compose stacks, images, volumes, networks, clean-up."},
    "podman": {"title": "Podman", "file": "podman.py", "sha256": "a3f89eb17970047f120fa16b94689a2dd60035baf576927dafd9c24b05283e72", "requires": ["container_common"],
               "view": "view-podman", "about": "The same as Docker, for Podman (rootless or rootful)."},
    # A built module (tools/build.py writes it from src/ and keeps this fingerprint right): it runs inside this
    # script's own namespace and adds its page methods to the app. Its pages' layout stays here, so they show an
    # "install the module" button until it's loaded.
    "vmlab": {"title": "Recovery rehearsal", "file": "vmlab.py",
              "sha256": "07eec4d534667cec0c6d02f3b86a3c46b9dbdc529a016d73bd89debd72591284", "requires": [], "view": "",
              "kind": "namespace", "plugins": ["rehearsal"],
              "about": "The disaster-recovery rehearsal: your setup rebuilt from your backups in a throw-away virtual "
                       "machine, to prove they really restore."},
    "wireguard": {"title": "WireGuard VPN", "file": "wireguard.py",
                  "sha256": "25e10706e00733e3bb47e13c2534a5d9ec6e6164c05a77144292f3c9be302a3c", "requires": [],
                  "view": "", "kind": "namespace", "plugins": ["wireguard"],
                  "about": "Run a WireGuard server or connect to one, add devices (with QR codes), deploy configs to "
                           "your SSH hosts and choose which traffic uses the tunnel. Tunnels you've already set up "
                           "keep running without it — they're plain wg-quick configs."},
    "firewall": {"title": "Firewall", "file": "firewall.py",
                 "sha256": "563e94f144e65adb3cfbdb7ce01f347eb2186c29350f68339b97df092beaeb77", "requires": [],
                 "view": "", "kind": "namespace", "plugins": ["firewall"],
                 "about": "See which firewall is active and its rules, turn ufw on or off, allow or close ports — "
                          "every change saves the current rules first, and over SSH undoes itself after "
                          "3 minutes unless you keep it. Rules you've already set keep working without it."},
    "sharing": {"title": "Sharing", "file": "sharing.py",
                "sha256": "d11b23500a4bb8fb7bb6197ae81224d6348a77f803807c4d912fad31f281cacb", "requires": [],
                "view": "", "kind": "namespace", "plugins": ["shares"],
                "about": "Share folders from this computer with Windows, macOS and Linux (Samba) or other Linux "
                         "machines (NFS) — with the firewall and SELinux steps shown first. Shares you've already "
                         "set up keep working without it; mounting a share from another computer is built in."},
    "backrestimport": {"title": "Backrest importer", "file": "backrestimport.py",
                       "sha256": "212e49ecb15bdb88b6e41b3d86a8d17b0f86f25a2c46decbf9872f16843926fa", "requires": [], "view": "", "kind": "namespace", "plugins": ["backrestimport"],
                       "about": "Move your Backrest plans here: finds Backrest's container or reads its config.json, maps "
                                "its folders and continues the same repositories and snapshot history — nothing is "
                                "uploaded again. Plans you've already moved keep running without it."},
    "disktools": {"title": "Disk tools", "file": "disktools.py",
                  "sha256": "bdbf702f779cc9c778c207d14cef0d8ac785b50c738507d644399926da4cbaf3", "requires": [],
                  "view": "", "kind": "namespace", "plugins": ["disktools"],
                  "about": "Partitioning (guided layouts, partition tables, adding and deleting partitions), Wipe and "
                           "NUKE (zero a whole drive). Format, the terminal partition editor and the bootable USB stay "
                           "in backupmanager itself, so a new disk can be prepared offline during a recovery."},
    "remotehealth": {"title": "Remote health monitor", "file": "remotehealth.py",
                     "sha256": "b4636326e792e6a55e97789a9bdab0631f47d3d9f6365a2cac7ec5baab53768c", "requires": [],
                     "view": "", "kind": "namespace", "plugins": ["health"],
                     "about": "Live CPU, memory, disk, network and GPU use of your other computers over SSH, while its "
                              "page is open. Nothing is installed on them; nothing runs in the background."},
    "uptime": {"title": "Uptime monitor", "file": "uptime.py",
               "sha256": "cf0c59cb91853c279b8be96a8f6ffa08e75c40457438daaff60d33c6f56f897c", "requires": [], "view": "",
               "kind": "namespace", "plugins": ["uptime"],
               "about": "Checks containers, VMs, services, hosts and web pages every minute and alerts you when one "
                        "stays down; an optional status web page. Its timer runs this file from your computer — "
                        "never a download while it runs."},
}
NS_LOADED: set[str] = set()      # namespace modules that are loaded (their functions and page methods exist)
# Add-ons have their own versions (the owner, 2026-12-14): a fix to an add-on ships as that add-on's new version, not
# a new backupmanager. The fingerprints above are this version's BASELINE (what it was released with — trusted like
# the script itself, used offline and on first install); tools/build.py refreshes them only when APP_VERSION changes.
# A newer add-on is accepted when it's listed in a checkout's own modules/index.json next to the script, or when you
# took it from ⬆ Check for Updates (its fingerprint then recorded in your settings: ADDON_ACCEPTED).
MODULE_BASE_VERSIONS: dict[str, int] = {"container_common": 10, "docker": 1, "podman": 1, "vmlab": 4, "wireguard": 7, "firewall": 2, "sharing": 4, "backrestimport": 8, "disktools": 5, "remotehealth": 1, "uptime": 2}
ADDON_ACCEPTED: dict[str, dict] = {}     # id → {"version", "sha256"}: add-on updates you took (from the settings)
ADDON_INDEX_NAME = "modules/index.json"


def set_addon_accepted(state: dict) -> None:
    """The add-on updates you took, from the settings — any older than this version's own are dropped (a newer
    backupmanager brings them itself)."""
    ADDON_ACCEPTED.clear()
    for mid, a in (state.get("addon_updates") or {}).items():
        try:
            ver = int(a.get("version") or 0) if isinstance(a, dict) else 0
        except (TypeError, ValueError):
            ver = 0
        if mid in MODULE_INDEX and ver > MODULE_BASE_VERSIONS.get(mid, 0):
            ADDON_ACCEPTED[mid] = {"version": ver, "sha256": str(a.get("sha256") or "")}


def _yours_alone(p: Path) -> bool:
    """Owned by you (or root) and writable by nobody else — what a file others could change can never be. Writable by
    its group only when that's your own private group with nobody else in it (Ubuntu's default for your files)."""
    try:
        st = p.stat()
    except OSError:
        return False
    if st.st_uid not in (os.getuid(), 0) or st.st_mode & 0o002:
        return False
    if st.st_mode & 0o020:
        try:
            import grp
            g = grp.getgrgid(st.st_gid)
            import pwd
            me = pwd.getpwuid(os.getuid()).pw_name
        except (KeyError, ImportError):
            return False
        # (gr_mem lists only extra members: on openSUSE everyone's MAIN group is "users" — nobody else may have this
        # group as theirs either)
        others_main = any(u.pw_gid == st.st_gid and u.pw_uid != os.getuid() for u in pwd.getpwall())
        return st.st_gid == os.getgid() and set(g.gr_mem) <= {me} and not others_main
    return True


def _local_addon_index(folder: Path) -> dict:
    """modules/index.json next to the script — only in a real git checkout (a .git beside its modules/), and only
    when the folder and the list are yours alone (the review of .254: a script downloaded into /tmp must never let
    another account plant /tmp/modules/index.json and choose which add-on code runs). Never the downloaded modules
    folder's."""
    try:
        folder = folder.resolve()
        if folder == MODULES_DIR.resolve() or not (folder.parent / ".git").exists():
            return {}
        if not (_yours_alone(folder) and _yours_alone(folder / "index.json")):
            return {}
        d = json.loads((folder / "index.json").read_text())
        mods = d.get("modules") if isinstance(d, dict) else None
        return {k: v for k, v in mods.items() if isinstance(v, dict)} if isinstance(mods, dict) else {}
    except (OSError, ValueError):
        return {}


def module_accepts(mid: str, sha: str, folder: Path | None = None) -> int | None:
    """The add-on version this file is (its SHA-256) if it may be loaded here, else None."""
    if sha == MODULE_INDEX[mid]["sha256"]:
        return MODULE_BASE_VERSIONS.get(mid, 1)
    a = ADDON_ACCEPTED.get(mid)
    if a and a["sha256"] == sha:
        return a["version"]
    if folder is not None:
        e = _local_addon_index(folder).get(MODULE_INDEX[mid]["file"]) or {}
        try:
            ver = int(e.get("version") or 0)
        except (TypeError, ValueError):
            ver = 0
        if e.get("sha256") == sha and ver >= MODULE_BASE_VERSIONS.get(mid, 1) and \
                _yours_alone(folder / MODULE_INDEX[mid]["file"]):
            return ver
    return None


def _sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def module_candidates(mid: str) -> list[Path]:
    """Where a module file may be: downloaded (~/.config/backupmanager/modules), or a modules/ folder next to
    the script (a git checkout; a practice-lab VM, where 🖥 Open lab-main copies it)."""
    f = MODULE_INDEX[mid]["file"]
    out = [MODULES_DIR / f, Path(os.path.abspath(sys.argv[0] or __file__)).parent / "modules" / f,
           Path(os.path.abspath(__file__)).parent / "modules" / f]
    return list(dict.fromkeys(out))


def module_file(mid: str) -> tuple[Path | None, str]:
    """(verified file, problem). Only a file whose SHA-256 is one this version accepts counts (module_accepts)."""
    seen_bad = ""
    for c in module_candidates(mid):
        try:
            if c.is_file():
                if module_accepts(mid, _sha256_bytes(c.read_bytes()), c.parent) is not None:
                    return c, ""
                seen_bad = f"{c} doesn't match this version of backupmanager (update both together)"
        except OSError:
            continue
    return None, seen_bad


def module_keep_copy(mid: str) -> None:
    """A verified module found next to the script (a git checkout's modules/) is also copied into MODULES_DIR —
    the scheduled jobs run ~/.config/backupmanager/bin/backupmanager.py, which only looks there. Never raises."""
    f, _bad = module_file(mid)
    dest = MODULES_DIR / MODULE_INDEX[mid]["file"]
    if not f or f == dest or running_is_older():   # (an older copy never replaces the timers' newer modules)
        return
    try:
        MODULES_DIR.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".part")
        tmp.write_bytes(f.read_bytes())
        if _sha256_bytes(tmp.read_bytes()) != MODULE_INDEX[mid]["sha256"]:
            tmp.unlink()        # (the copy the timers run: only this version's own — an add-on update is taken
            return              # into ~/.config/backupmanager/modules by ⬆ Check for Updates itself)
        os.replace(tmp, dest)
    except OSError:
        pass


def module_state(state: dict, mid: str) -> str:
    """enabled · installed (present & verified, off) · mismatch · available."""
    set_addon_accepted(state)
    f, bad = module_file(mid)
    if f and mid in state.get("modules_enabled", []):
        return "enabled"
    if f:
        return "installed"
    return "mismatch" if bad else "available"


def _fetch_raw(ref: str, path: str) -> bytes:
    req = urllib.request.Request(f"https://raw.githubusercontent.com/{UPDATE_REPO}/{ref}/{path}",
                                 headers={"User-Agent": f"backupmanager/{APP_VERSION}"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read(20 * 2 ** 20)


def fetch_module_bytes(file: str, want_sha: str) -> tuple[bytes | None, str]:
    """A plugin file whose SHA-256 is want_sha: the newest copy if it matches, otherwise the copy from an earlier
    commit (so a version that's behind the newest still gets exactly the plugin files it was released with)."""
    try:
        data = _fetch_raw(_update_ref(), f"modules/{file}")
    except Exception as e:  # noqa: BLE001
        return None, f"couldn't download modules/{file}: {e}"
    if _sha256_bytes(data) == want_sha:
        return data, ""
    try:
        req = urllib.request.Request(
            f"https://api.github.com/repos/{UPDATE_REPO}/commits?sha={UPDATE_BRANCH}&path=modules/{file}&per_page=40",
            headers={"Accept": "application/vnd.github+json", "User-Agent": f"backupmanager/{APP_VERSION}"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            shas = [c["sha"] for c in json.loads(resp.read(2 ** 21))]
        for sha in shas[1:]:
            old = _fetch_raw(sha, f"modules/{file}")
            if _sha256_bytes(old) == want_sha:
                return old, ""
    except Exception:  # noqa: BLE001
        debug_swallowed("fetch_module_bytes")
    return None, (f"no copy of {file} on GitHub matches the fingerprint this version expects "
                  f"({want_sha[:16]}…). Nothing was installed.")


def download_module(mid: str) -> tuple[bool, str]:
    """Fetch modules/<file> from the repository, verify it, save it under MODULES_DIR."""
    info = MODULE_INDEX[mid]
    data, err = fetch_module_bytes(info["file"], info["sha256"])
    if data is None:
        return False, err
    MODULES_DIR.mkdir(parents=True, exist_ok=True)
    tmp = MODULES_DIR / (info["file"] + ".part")
    tmp.write_bytes(data)
    tmp.chmod(0o644)
    os.replace(tmp, MODULES_DIR / info["file"])
    return True, f"{info['file']} ({human_size(len(data))}, sha256 {_sha256_bytes(data)[:16]}…)"


def _version_tuple(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", str(v or "")))


def addon_updates(state: dict, signers: list[str]) -> tuple[list[dict], str]:
    """Newer versions of the add-ons you have, from the repository's modules/index.json: [{id, title, file, version,
    have, sha256, notes}], and a problem ("" = none). Only ones this backupmanager is new enough for."""
    set_addon_accepted(state)
    ref = _update_ref()
    try:
        raw = _fetch_raw(ref, ADDON_INDEX_NAME)
        idx = json.loads(raw)
    except Exception as e:  # noqa: BLE001
        return [], f"couldn't read the add-on list: {e}"
    if signers:   # (with 🔏 signed updates: the list itself must be in the signed checksums of the same commit)
        verdict, why = verify_release(raw, ADDON_INDEX_NAME, signers, ref)
        if verdict != "signed":
            return [], f"the add-on list isn't signed by a key you trust — no add-on updates offered ({why})"
    out = []
    for mid, info in MODULE_INDEX.items():
        e = (idx.get("modules") or {}).get(info["file"]) or {}
        f, _bad = module_file(mid)
        if not f or not e.get("sha256") or not re.fullmatch(r"[0-9a-f]{64}", str(e["sha256"])):
            continue
        have = module_accepts(mid, _sha256_bytes(f.read_bytes()), f.parent) or 0
        if int(e.get("version") or 0) <= have:
            continue
        if _version_tuple(e.get("core_min", "")) > _version_tuple(APP_VERSION):
            continue        # (needs a newer backupmanager: it comes with that update)
        out.append({"id": mid, "title": info["title"], "file": info["file"], "version": int(e["version"]),
                    "have": have, "sha256": e["sha256"], "notes": str(e.get("notes") or "")[:400], "ref": ref})
    return out, ""


def install_addon_update(state: dict, u: dict, signers: list[str]) -> tuple[bool, str]:
    """Download one add-on update, check it against the list's fingerprint (and the signed checksums when you trust
    a key), keep it in ~/.config/backupmanager/modules and remember you took it. Loaded at the next start."""
    data, err = fetch_module_bytes(u["file"], u["sha256"])
    if data is None:
        return False, err
    if signers:
        verdict, why = verify_release(data, f"modules/{u['file']}", signers, u.get("ref"))
        if verdict != "signed":
            return False, why
    MODULES_DIR.mkdir(parents=True, exist_ok=True)
    tmp = MODULES_DIR / (u["file"] + ".part")
    tmp.write_bytes(data)
    tmp.chmod(0o644)
    os.replace(tmp, MODULES_DIR / u["file"])
    state.setdefault("addon_updates", {})[u["id"]] = {"version": u["version"], "sha256": u["sha256"]}
    ADDON_ACCEPTED[u["id"]] = {"version": int(u["version"]), "sha256": u["sha256"]}   # (only this one: never resets the rest)
    return True, f"{u['title']} {u['have']} → {u['version']}"


def update_installed_modules(new_script: str, script_dir: Path) -> list[str]:
    """After a self-update: bring every plugin file that's installed (in MODULES_DIR, or a modules/ folder next to
    the script) up to the fingerprints the NEW version expects. Returns notes for the update report. Beside the
    script only files known to be add-ons of this version: a docker.py in a modules/ folder of yours stays."""
    want = dict(re.findall(r'"file": "([A-Za-z0-9_.-]+\.py)",\s*"sha256": "([0-9a-f]{64})"', new_script))
    ours = {i["sha256"] for i in (*MODULE_INDEX.values(), *OFFICIAL_PLUGINS.values())}
    notes = []
    for folder in (MODULES_DIR, script_dir / "modules"):
        for file, sha in want.items():
            f = folder / file
            if not f.is_file():
                continue
            now = _sha256_bytes(f.read_bytes())
            if now == sha or (folder != MODULES_DIR and now not in ours and not any(
                    i["file"] == file and module_accepts(m, now, folder) for m, i in MODULE_INDEX.items())):
                continue
            data, err = fetch_module_bytes(file, sha)
            if data is None:
                notes.append(f"⚠️ plugin {file}: {err} (the new version fetches it again when it starts)")
                continue
            try:
                tmp = f.with_name(f".{file}.part")
                tmp.write_bytes(data)
                tmp.chmod(0o644)
                os.replace(tmp, f)
                notes.append(f"✅ plugin {file} updated")
            except OSError as e:
                notes.append(f"⚠️ plugin {file}: couldn't write {f} ({e.strerror}) — the new version fetches it "
                             "again when it starts")
    return notes


def load_module(mid: str):
    """Import a verified module file (checked again right before running it)."""
    f, bad = module_file(mid)
    if not f:
        raise RuntimeError(bad or f"module {mid} isn't installed")
    data = f.read_bytes()
    if module_accepts(mid, _sha256_bytes(data), f.parent) is None:
        raise RuntimeError(f"{f} changed since it was checked")
    import types
    mod = types.ModuleType(f"backupmanager_module_{mid}")
    mod.__file__ = str(f)
    mod.bm = sys.modules[__name__]            # the module uses the app's building blocks through `bm`
    exec(compile(data, str(f), "exec"), mod.__dict__)
    return mod



def _attach_app_methods(cls) -> None:
    """A namespace module's page methods become BackupManagerApp's own."""
    for k, v in vars(cls).items():
        if not (k.startswith("__") and k.endswith("__")):
            setattr(BackupManagerApp, k, v)


def load_namespace_module(mid: str) -> tuple[bool, str]:
    """Run a verified namespace module inside this script's namespace (once). (ok, problem)"""
    if mid in NS_LOADED:
        return True, ""
    f, bad = module_file(mid)
    if not f:
        return False, bad or f"the {MODULE_INDEX[mid]['title']} module isn't installed"
    data = f.read_bytes()
    if module_accepts(mid, _sha256_bytes(data), f.parent) is None:
        return False, f"{f} changed since it was checked"
    try:
        exec(compile(data, str(f), "exec"), globals())
    except Exception as e:  # noqa: BLE001
        return False, f"{f.name} didn't load: {e}"
    NS_LOADED.add(mid)
    return True, ""


def ns_module_of_plugin(pid: str) -> str:
    return next((m for m, i in MODULE_INDEX.items() if pid in i.get("plugins", [])), "")


def load_namespace_modules(state: dict, also: tuple[str, ...] = ()) -> list[str]:
    """At start-up: load the namespace modules that are turned on (or asked for). Returns problems."""
    set_addon_accepted(state)      # (add-on updates you took: accepted before anything is loaded)
    probs = []
    for mid, info in MODULE_INDEX.items():
        if info.get("kind") != "namespace" or mid in NS_LOADED:
            continue
        if mid in state.get("modules_enabled", []) or mid in also:
            ok, why = load_namespace_module(mid)
            if not ok and module_state(state, mid) != "available":
                probs.append(why)
    return probs


def _update_url(path: str, ref: str | None = None) -> str:
    return f"https://raw.githubusercontent.com/{UPDATE_REPO}/{ref or _update_ref()}/{path}"


def version_tuple(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", v or ""))


def _http_get(url: str, timeout: float = 15, max_bytes: int | None = None) -> bytes:
    headers = {"User-Agent": f"backupmanager/{APP_VERSION}", "Cache-Control": "no-cache"}
    if max_bytes:
        headers["Range"] = f"bytes=0-{max_bytes - 1}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(max_bytes) if max_bytes else resp.read()


def _version_in(text: str) -> str:
    m = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', text, re.MULTILINE)
    return m.group(1) if m else ""


def changelog_since(readme: str, current: str) -> str:
    """The changelog entries for versions newer than `current` — from CHANGELOG.md (the whole file) or a README's
    "## Changelog" section (older layout; the README still carries the newest releases)."""
    m = re.search(r"^## Changelog\s*$(.*?)(?=^## |\Z)", readme, re.MULTILINE | re.DOTALL)
    if not m and re.match(r"\s*# Changelog", readme):
        m = re.match(r"(.*)", readme, re.DOTALL)
    if not m:
        return ""
    cur = version_tuple(current)
    out: list[str] = []
    for block in re.split(r"(?=^### )", m.group(1), flags=re.MULTILINE):
        head = block.strip().splitlines()[0] if block.strip() else ""
        if not head.startswith("### "):
            continue
        versions = [version_tuple(v) for v in re.findall(r"\d{4}\.\d{2}\.\d{2}\.\d+", head)]
        if versions and max(versions) > cur:
            out.append(block.strip())
    return "\n\n".join(out)


def check_for_update() -> dict:
    """{'latest', 'newer', 'changelog', 'error'} — never raises."""
    result = {"latest": "", "newer": False, "changelog": "", "error": "", "unversioned": False}
    try:
        # The version line is near the top, so the first 16 KB is enough (no 600 KB download).
        head = _http_get(_update_url(UPDATE_SCRIPT_NAME), timeout=10, max_bytes=16384).decode("utf-8", "replace")
        latest = _version_in(head)
        if not latest:
            # Files from before version numbers existed: whatever is there is older than this copy.
            result["unversioned"] = True
            return result
        result["latest"] = latest
        result["newer"] = version_tuple(latest) > version_tuple(APP_VERSION)
        if result["newer"]:
            for name in ("CHANGELOG.md", "README.md"):   # (the full history, else the README's newest releases)
                try:
                    result["changelog"] = changelog_since(_http_get(_update_url(name)).decode("utf-8", "replace"),
                                                          APP_VERSION)
                except Exception:
                    continue
                if result["changelog"]:
                    break
    except Exception as e:
        result["error"] = getattr(e, "reason", None) and str(e.reason) or str(e)
    return result


def release_signers(state: dict) -> list[str]:
    return [k.strip() for k in RELEASE_SIGNERS + [state.get("update_signer") or ""] if k.strip()]


def verify_release(data: bytes, name: str, signers: list[str], ref: str | None = None) -> tuple[str, str]:
    """Is the downloaded file the one the maintainer signed? ('signed' | 'unsigned' | 'bad', why).
    Without a trusted key nothing is enforced ('unsigned'). ref: the commit the file came from — the checksums and
    signature must come from that same one (a push in between would otherwise look like a bad signature)."""
    try:
        sums = _http_get(_update_url(SUMS_NAME, ref), timeout=20, max_bytes=65536)
    except Exception as e:  # noqa: BLE001
        sums = None
        # (only "there is none" — a server in trouble isn't that: its checksums couldn't be looked at)
        if getattr(e, "code", None) != 404 and not isinstance(getattr(e, "reason", e), FileNotFoundError):
            return "bad", (f"The published checksums couldn't be read ({getattr(e, 'code', None) or type(e).__name__}) — try again in a few "
                           "minutes.")
    if sums is None:
        # (a connection that ended early gives a shorter program, which may even start: the whole file ends as it was written)
        # (its start-up lines are the last thing in it; test_the_program_ends_with_its_start_up_lines keeps them there)
        if name == "backupmanager.py" and b"app = BackupManagerApp()" not in data[-3000:]:
            return "bad", "The download is incomplete — not installed. Try again."
        return ("bad" if signers else "unsigned"), "No signed checksums (SHA256SUMS) are published for this version."
    want = next((ln.split()[0] for ln in sums.decode("utf-8", "replace").splitlines()
                 if len(ln.split()) == 2 and ln.split()[1].lstrip("*") == name), "")
    if want and want != _sha256_bytes(data):
        # (a published checksum that doesn't match is a damaged or changed download — refused whatever else is set:
        # it used to be installed when no signing key was trusted)
        return "bad", f"The download doesn't match the published SHA256SUMS for {name} — not installed."
    if want != _sha256_bytes(data):
        return ("bad" if signers else "unsigned"), (
            f"The download doesn't match the published SHA256SUMS for {name}" +
            (" (not signed for this version yet)." if want else " (it isn't listed)."))
    if not signers:
        return "unsigned", ("Matches SHA256SUMS, but no signing key is trusted here, so the signature wasn't "
                            "checked (🔏 Signed Updates…).")
    if not shutil.which("ssh-keygen"):
        return "bad", "ssh-keygen (openssh-client) isn't installed, so the signature can't be checked."
    try:
        sig = _http_get(_update_url(SUMS_NAME + ".sig", ref), timeout=20, max_bytes=65536)
    except Exception:  # noqa: BLE001
        return "bad", "SHA256SUMS isn't signed (no SHA256SUMS.sig)."
    with tempfile.TemporaryDirectory(prefix="bm-verify-") as td:
        allowed = Path(td) / "allowed_signers"
        allowed.write_text("".join(f'{RELEASE_NAMESPACE} namespaces="{RELEASE_NAMESPACE}" {k}\n' for k in signers))
        sigf = Path(td) / "SHA256SUMS.sig"
        sigf.write_bytes(sig)
        try:
            r = subprocess.run(["ssh-keygen", "-Y", "verify", "-f", str(allowed), "-I", RELEASE_NAMESPACE,
                                "-n", RELEASE_NAMESPACE, "-s", str(sigf)], input=sums, capture_output=True,
                               timeout=30)
        except (OSError, subprocess.TimeoutExpired) as e:
            return "bad", f"Couldn't run ssh-keygen: {e}"
    if r.returncode == 0:
        return "signed", "🔏 Signature checked: signed by a key you trust."
    err = (r.stderr or r.stdout).decode("utf-8", "replace").strip().splitlines()
    return "bad", "The signature isn't from a key you trust" + (f" ({err[-1][:120]})" if err else "") + "."


# --- 🚀 Open backupmanager when a terminal starts or someone logs in over SSH (opt-in) ---
AUTOSTART_BEGIN = "# >>> backupmanager autostart >>>"
AUTOSTART_END = "# <<< backupmanager autostart <<<"
AUTOSTART_MODES = {"all": "every new terminal and every SSH login", "ssh": "SSH logins only",
                   "local": "terminals on this computer only (not SSH)"}


AUTOSTART_WAIT = 30   # seconds the "Open backupmanager? [Y/n]" question waits before it opens by itself


def autostart_rc_files() -> list[Path]:
    """The shell start-up files of the shells this user has (bash always; zsh if it's used)."""
    out = [HOME / ".bashrc"]
    if (HOME / ".zshrc").exists() or os.path.basename(os.environ.get("SHELL", "")) == "zsh":
        out.append(HOME / ".zshrc")
    return out


def autostart_block(mode: str, ask: bool, script: str) -> str:
    q = shlex.quote
    where = {"all": "true", "ssh": '[ -n "${SSH_CONNECTION:-}" ]', "local": '[ -z "${SSH_CONNECTION:-}" ]'}[mode]
    run = f"python3 {q(script)}"
    launch = (f'printf "Open backupmanager? [Y/n] ({AUTOSTART_WAIT} s) "; _bm_a=""; read -t {AUTOSTART_WAIT} _bm_a; echo\n'
              f'        case "$_bm_a" in [Nn]*) ;; *) {run} ;; esac; unset _bm_a') if ask else run
    return (f"{AUTOSTART_BEGIN}  ({AUTOSTART_MODES[mode]}; turn off in backupmanager › Check for Updates, or delete "
            "this block. Skip once with: BM_NOAUTO=1)\n"
            '# Only for a person at an interactive shell: never for scripts, scp / rsync / sftp, tmux / screen panes,\n'
            '# or shells started from inside backupmanager itself.\n'
            'if [[ $- == *i* ]] && [ -t 0 ] && [ -t 1 ] && [ -z "${BM_AUTOSTARTED:-}${BM_NOAUTO:-}${BM_INSIDE:-}${BACKUPMANAGER_RUNNING:-}" ] \\\n'
            f'        && [ -z "${{TMUX:-}}${{STY:-}}" ] && {where} && [ -f {q(script)} ]; then\n'
            "    export BM_AUTOSTARTED=1 BACKUPMANAGER_RUNNING=1   # the SSH-login block won't open it a second time\n"
            f"    {launch}\n"
            "fi\n"
            f"{AUTOSTART_END}\n")


def autostart_status() -> dict:
    """{'mode': off|all|ssh|local, 'ask': bool, 'files': [...]} from the start-up files."""
    found = {"mode": "off", "ask": False, "files": []}
    for f in autostart_rc_files():
        try:
            t = f.read_text(errors="surrogateescape")      # (one odd letter in there ended the app at every start)
        except OSError:
            continue
        if AUTOSTART_BEGIN in t:
            blk = t[t.index(AUTOSTART_BEGIN):]
            found["files"].append(str(f))
            found["ask"] = "Open backupmanager?" in blk
            found["mode"] = next((m for m, d in AUTOSTART_MODES.items() if f"({d};" in blk), "all")
    return found


def write_rc(f: Path, text: str) -> None:
    """Your shell's start file, swapped in whole (on a full disk it was cut off half-way), as it was: its link, its mode."""
    real = Path(os.path.realpath(f))
    fd, tmp = tempfile.mkstemp(dir=str(real.parent), prefix=f".{real.name}-bm-")
    try:
        with os.fdopen(fd, "w", errors="surrogateescape") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, real.stat().st_mode & 0o7777 if real.exists() else 0o644)
        os.replace(tmp, real)
    except OSError:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def autostart_apply(mode: str, ask: bool, script: str) -> tuple[bool, str]:
    """Write (or remove, mode='off') the block in ~/.bashrc / ~/.zshrc. The old file is kept as *.bak-backupmanager."""
    done = []
    for f in autostart_rc_files():
        try:
            t = f.read_text(errors="surrogateescape") if f.exists() else ""
        except OSError as e:
            return False, f"Couldn't read {f}: {e.strerror}"
        if AUTOSTART_BEGIN in t:
            i = t.index(AUTOSTART_BEGIN)
            j = t.find(AUTOSTART_END, i)
            if j < 0:   # its end line was edited away: changing it would cut off everything after it
                return False, (f"The backupmanager block in {f} has lost its last line ({AUTOSTART_END}), so it "
                               "wasn't changed. Put that line back at the end of the block, or delete the block, "
                               "then try again.")
            j += len(AUTOSTART_END)
            t = (t[:i].rstrip("\n") + "\n" + t[j:].lstrip("\n")) if t[:i].strip() else t[j:].lstrip("\n")
        elif mode == "off":
            continue
        if mode != "off":
            t = t.rstrip("\n") + ("\n\n" if t.strip() else "") + autostart_block(mode, ask, script)
        try:
            fh_keep(f, "before changing what opens at log-in", t)
            bak = f.with_name(f.name + ".bak-backupmanager")
            if f.exists() and not bak.exists():   # your file from before backupmanager first changed it
                shutil.copy2(f, bak)
            write_rc(f, t)
        except OSError as e:
            return False, f"Couldn't write {f}: {e.strerror}"
        done.append(str(f))
    if mode == "off":
        return True, "Turned off" + (f" (removed from {', '.join(done)})." if done else ".")
    return True, f"backupmanager now opens for {AUTOSTART_MODES[mode]}" + (", after asking" if ask else "") + \
        f". Added to {', '.join(done)}."


def running_script_path() -> Path:
    """The real file that is running — through the `backupmanager` command (a link) too, so an update replaces
    the program and not the link."""
    return Path(os.path.realpath(sys.argv[0] if sys.argv and sys.argv[0].endswith(".py") else __file__))


def autostart_refresh(script: str, keep_script: bool = False) -> bool:
    """Keeps a switched-on autostart block current: when it differs from what this version writes (a new wait time
    once, a new path or option later — or it opens another copy), it's rewritten with the same choices. Kept on
    purpose: not an old-version patch, every future change to the block relies on it (owner, 2026-12-14). True if it
    changed something. keep_script: keep opening the copy the block already names while it's still there (a copy
    started once from a USB stick mustn't take autostart over)."""
    st = autostart_status()
    if st["mode"] == "off":
        return False
    if keep_script:   # the copy named in our own block (only there: the rest of the file is yours)
        for f in st["files"]:
            try:
                t = Path(f).read_text(errors="surrogateescape")
                block = t[t.index(AUTOSTART_BEGIN):t.find(AUTOSTART_END, t.index(AUTOSTART_BEGIN))]
            except (OSError, ValueError):
                continue
            m = re.search(r"python3 ('[^']*'|\S+)", block)
            if m:
                try:
                    old = shlex.split(m.group(1))[0]
                except ValueError:
                    old = ""
                if old.endswith(".py") and os.path.isfile(old):
                    script = old
                break
    want = autostart_block(st["mode"], st["ask"], script)
    for f in st["files"]:
        try:
            t = Path(f).read_text(errors="surrogateescape")
        except OSError:
            continue
        i = t.index(AUTOSTART_BEGIN)
        j = t.find(AUTOSTART_END, i)
        if j < 0:
            return False   # damaged block: left for you to fix (see Open Automatically)
        if t[i:j + len(AUTOSTART_END)] + "\n" != want:
            return autostart_apply(st["mode"], st["ask"], script)[0]
    return False


# --- 📌 one place for the program, and a `backupmanager` command (the same place 🛰️ Manage Remote System uses) ---
CENTRAL_DIR = HOME / ".local" / "bin"
CENTRAL_SCRIPT = CENTRAL_DIR / "backupmanager.py"
CENTRAL_CMD = CENTRAL_DIR / "backupmanager"
PATH_BEGIN = "# >>> backupmanager command >>>"
PATH_END = "# <<< backupmanager command <<<"


def _script_version(p: Path) -> str:
    try:
        with open(p, "r", errors="replace") as fh:
            return _version_in(fh.read(4000))
    except OSError:
        return ""


def central_status() -> dict:
    """Is backupmanager installed in the central place, which version, is this it, and does `backupmanager` work?"""
    me = running_script_path()
    path_dirs = [os.path.realpath(os.path.expanduser(d)) for d in os.environ.get("PATH", "").split(":") if d]
    rc_path = any(PATH_BEGIN in (f.read_text(errors="replace") if f.exists() else "") for f in autostart_rc_files())
    return {"installed": CENTRAL_SCRIPT.is_file(), "version": _script_version(CENTRAL_SCRIPT),
            "is_me": me == Path(os.path.realpath(CENTRAL_SCRIPT)), "me": str(me),
            "cmd": _is_our_command(),
            "cmd_taken": (CENTRAL_CMD.exists() or CENTRAL_CMD.is_symlink()) and not _is_our_command(),
            "on_path": os.path.realpath(CENTRAL_DIR) in path_dirs or rc_path}


def _ensure_path_line() -> list[str]:
    """~/.local/bin on PATH for new terminals (most distros do it at login, but only if the folder existed then)."""
    done = []
    for f in autostart_rc_files():
        try:
            t = f.read_text(errors="surrogateescape") if f.exists() else ""
        except OSError:
            continue
        if PATH_BEGIN in t:
            continue
        block = (f"{PATH_BEGIN}  (so you can type `backupmanager`; delete this block to undo)\n"
                 'case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) PATH="$HOME/.local/bin:$PATH"; export PATH ;; esac\n'
                 f"{PATH_END}\n")
        try:
            fh_keep(f, "before adding the backupmanager command to PATH", t)
            write_rc(f, t.rstrip("\n") + ("\n\n" if t.strip() else "") + block)
            done.append(str(f))
        except OSError:
            pass
    return done


LAUNCHER_MARK = "# backupmanager's launcher"


def central_launcher_text() -> str:
    """The `backupmanager` command: backupmanager.py started with its own Python, loaded so the compiled copy is kept
    (a link to the script made Python compile all 3 MB of it again at every start — about a second and a half, and
    ~275 MB of memory for a moment: a lot on a Raspberry Pi). The first time, before its Python exists: python3."""
    # (sys.path set before ANY import: under -c it starts as the folder you're in — an importlib.py there would run)
    loader = ("import sys; p = sys.argv[1]; sys.path[0] = p.rsplit('/', 1)[0] or '/'; import importlib.util as u; "
              "sys.argv = sys.argv[1:]; s = u.spec_from_file_location('__main__', p); m = u.module_from_spec(s); "
              "sys.modules['__main__'] = m; s.loader.exec_module(m)")
    return (f"#!/bin/sh\n{LAUNCHER_MARK} (written by it — it may write this file again). It starts backupmanager.py,\n"
            "# next to this file, with backupmanager's own Python (quicker), or python3 before that's set up.\n"
            'S="$(dirname "$(readlink -f "$0")")/backupmanager.py"\n'
            f"V={shlex.quote(str(VENV_PYTHON))}\n"
            f'[ -x "$V" ] && exec "$V" -c {shlex.quote(loader)} "$S" "$@"\n'
            'exec python3 "$S" "$@"\n')


def _is_our_command() -> bool:
    """The `backupmanager` command is ours: the launcher, or (an older install) the link to the script."""
    try:
        if CENTRAL_CMD.is_symlink():
            return os.path.realpath(CENTRAL_CMD) == os.path.realpath(CENTRAL_SCRIPT)
        return CENTRAL_CMD.is_file() and LAUNCHER_MARK in CENTRAL_CMD.read_text(errors="replace")
    except OSError:
        return False


def write_central_launcher() -> str:
    """The command as the launcher — in place of the old link to the script, or an older launcher; never a file of
    yours. "" = it's the launcher now; "other" = a file / link of yours (left alone); else what went wrong."""
    try:
        if CENTRAL_CMD.is_symlink():
            if os.path.realpath(CENTRAL_CMD) != os.path.realpath(CENTRAL_SCRIPT):
                return "other"       # (a link somewhere else: yours)
        elif CENTRAL_CMD.exists():
            if not CENTRAL_CMD.is_file():
                return "other"       # (a folder, a pipe…: never read — a pipe would wait forever)
            text = CENTRAL_CMD.read_text(errors="replace")
            if LAUNCHER_MARK not in text:
                return "other"       # (a different file: yours)
            if text == central_launcher_text():
                return ""
        fd, tmp = tempfile.mkstemp(dir=CENTRAL_DIR, prefix=".backupmanager.launcher.")   # (its own: two at once never mix)
        try:
            with os.fdopen(fd, "w") as fh:
                fh.write(central_launcher_text())
            os.chmod(tmp, 0o755)
            os.replace(tmp, CENTRAL_CMD)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
        return ""
    except OSError as e:
        return e.strerror or str(e)


def install_central() -> tuple[bool, str]:
    """Copy the running program to ~/.local/bin/backupmanager.py and make the `backupmanager` command. Never
    replaces a newer version there; the version it replaces is kept as backupmanager.py.bak."""
    me = running_script_path()
    notes = []
    try:
        CENTRAL_DIR.mkdir(parents=True, exist_ok=True)
        if me != Path(os.path.realpath(CENTRAL_SCRIPT)):
            there = _script_version(CENTRAL_SCRIPT)
            if there and version_tuple(there) > version_tuple(APP_VERSION):
                notes.append(f"{CENTRAL_SCRIPT} already has a newer version ({there}) — kept.")
            else:
                data = me.read_bytes()
                tmp = CENTRAL_DIR / ".backupmanager.py.tmp"
                tmp.write_bytes(data)
                tmp.chmod(0o755)
                if CENTRAL_SCRIPT.exists():
                    shutil.copy2(CENTRAL_SCRIPT, CENTRAL_DIR / "backupmanager.py.bak")
                os.replace(tmp, CENTRAL_SCRIPT)
                notes.append(f"Copied version {APP_VERSION} to {CENTRAL_SCRIPT}" +
                             (f" (replacing {there}; that one is kept as backupmanager.py.bak)." if there else "."))
        had = CENTRAL_CMD.exists() or CENTRAL_CMD.is_symlink()
        why = write_central_launcher()
        if not why:
            notes.append("Made the `backupmanager` command." if not had else "The `backupmanager` command is ready.")
        elif why == "other":
            notes.append(f"{CENTRAL_CMD} is a different file, so it was left alone — run {CENTRAL_SCRIPT} instead.")
        else:
            notes.append(f"Couldn't write the `backupmanager` command ({why}) — run {CENTRAL_SCRIPT} instead.")
    except OSError as e:
        return False, f"Couldn't install to {CENTRAL_DIR}: {e.strerror or e}"
    added = _ensure_path_line()
    if added:
        notes.append(f"Added ~/.local/bin to PATH in {', '.join(added)} — new terminals know `backupmanager`.")
    return True, "\n".join(notes)


def refresh_central() -> str:
    """Started from another copy (e.g. ~/Downloads) that's newer than the installed one: bring the installed one
    up to date, so `backupmanager` and autostart never open an old version. '' if nothing was done."""
    st = central_status()
    if st["is_me"] or not st["installed"] or (st["version"] and
                                               version_tuple(st["version"]) >= version_tuple(APP_VERSION)):
        return ""
    ok, msg = install_central()
    return msg if ok else ""


def install_update(expected_version: str, signers: list[str] | None = None) -> tuple[bool, str, str]:
    """Download the newest script and swap it in. Returns (ok, message, backup path).

    The download must carry the expected version and compile as Python before anything on disk
    changes; the old script is kept next to it as <name>.bak-<old version>.
    """
    target = running_script_path()
    ref = _update_ref()   # one commit for the file, its checksums and their signature
    try:
        data = _http_get(_update_url(UPDATE_SCRIPT_NAME, ref), timeout=60)
    except Exception as e:
        return False, f"Download failed: {getattr(e, 'reason', None) or e}", ""
    text = data.decode("utf-8", "replace")
    got = _version_in(text)
    def vt(v: str) -> tuple:
        return tuple(int(x) for x in re.findall(r"\d+", v))
    # (a newer one than the check saw — a release in between — is fine; an older or unreadable one isn't)
    if not got or (expected_version and vt(got) < vt(expected_version)):
        return False, f"The downloaded file reports version '{got or '?'}', expected {expected_version}.", ""
    try:
        compile(text, str(target), "exec")
    except SyntaxError as e:
        return False, f"The downloaded file isn't valid Python (line {e.lineno}); nothing was changed.", ""
    sig_state, sig_msg = verify_release(data, UPDATE_SCRIPT_NAME, list(signers or []), ref)
    if sig_state == "bad" and not signers:      # (a download that doesn't match its published checksum: never)
        return False, f"⚠️ Not installed — {sig_msg}\nNothing was changed. Try again later.", ""
    if signers and sig_state != "signed":
        return False, ("🔏 Not installed — this computer only accepts updates signed by a key it trusts.\n"
                       f"{sig_msg}\nNothing was changed. (Updates page › 🔏 Signed Updates… to change this.)"), ""
    have = _script_version(target)
    try:
        there = target.read_bytes() == data
    except OSError:
        there = False
    if there or (have and vt(have) > vt(got)):
        # (installed already, and this window still runs the older one: a second go would write the new program over
        # the copy of the old one)
        return True, f"{target.name} is already {have or got} — this window still runs {APP_VERSION}.", ""
    backup = target.with_name(f"{target.name}.bak-{have or APP_VERSION}")
    try:
        if not os.access(target.parent, os.W_OK) or not os.access(target, os.W_OK):
            fallback = HOME / "Downloads" / f"backupmanager-{got}.py"
            fallback.parent.mkdir(parents=True, exist_ok=True)
            fallback.write_bytes(data)
            fallback.chmod(0o755)
            return False, (f"{target} isn't writable by you, so the new version was saved to {fallback} — "
                           f"copy it over the old one (e.g. with sudo)."), ""
        shutil.copy2(target, backup)
        tmp = target.with_name(f".{target.name}.update-tmp")
        tmp.write_bytes(data)
        tmp.chmod(target.stat().st_mode & 0o777 or 0o755)
        os.replace(tmp, target)
    except OSError as e:
        return False, f"Couldn't replace {target}: {e.strerror or e}", ""
    notes = update_installed_modules(text, target.parent)
    if CFGBAK_JOB_BIN.exists():   # the copy the timers run: the new version too (its modules were just updated)
        ok, err = install_job_script_copy(data)
        if not ok:
            notes.append(err)
    return True, (f"Updated {target.name} to {got}. {sig_msg}" + ("\n" + "\n".join(notes) if notes else "")), \
        str(backup)


