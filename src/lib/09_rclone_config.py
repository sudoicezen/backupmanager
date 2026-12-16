# =========================================================================================
# --- RCLONE CONFIG SCREENS (built from `rclone config providers`) ---
# =========================================================================================
_RCLONE_PROVIDERS: list[dict] | None = None
RCLONE_COMMON_BACKENDS = ["drive", "onedrive", "dropbox", "s3", "b2", "sftp", "smb", "webdav", "ftp", "pcloud",
                          "box", "mega", "protondrive", "crypt", "alias", "union", "local"]


def rclone_providers() -> list[dict]:
    global _RCLONE_PROVIDERS
    if _RCLONE_PROVIDERS is None:
        rc, out = _run_quiet(["rclone", "config", "providers"], timeout=30)
        try:
            _RCLONE_PROVIDERS = json.loads(out) if rc == 0 else []
        except ValueError:
            _RCLONE_PROVIDERS = []
    return _RCLONE_PROVIDERS


def rclone_config_dump() -> dict:
    rc, out = _run_quiet(["rclone", "config", "dump"], timeout=30)
    try:
        return json.loads(out) if rc == 0 else {}
    except ValueError:
        return {}


def rclone_option_applies(opt: dict, provider: str) -> bool:
    p = (opt.get("Provider") or "").strip()
    if not p or not provider:
        return True
    neg = p.startswith("!")
    items = [x.strip() for x in p.lstrip("!").split(",")]
    return (provider not in items) if neg else (provider in items)


def rclone_option_fields(backend: dict, provider: str, advanced: bool, current: dict | None = None) -> list[dict]:
    """FormModal fields for a backend's options (main or advanced ones), prefilled with current values."""
    fields: list[dict] = []
    current = current or {}
    for o in backend.get("Options", []):
        name = o.get("Name", "")
        if not name or name == "provider" or o.get("Hide", 0) or bool(o.get("Advanced")) != advanced:
            continue
        if name in ("token", "config_is_local") or not rclone_option_applies(o, provider):
            continue
        help1 = (o.get("Help") or "").strip().splitlines()[0][:110] if o.get("Help") else ""
        label = f"{name}{' (required)' if o.get('Required') else ''}: {help1}"
        default = o.get("DefaultStr")
        if default is None:
            default = "" if o.get("Default") in (None, "") else str(o.get("Default"))
        cur = current.get(name)
        exs = [e for e in (o.get("Examples") or []) if rclone_option_applies(e, provider)]
        fid = f"o-{name}"
        if o.get("Type") == "bool":
            val = (str(cur).lower() == "true") if cur is not None else (str(default).lower() == "true")
            fields.append({"kind": "checkbox", "id": fid, "label": f"{name} — {help1}" if help1 else name, "value": val,
                           "_opt": o, "_default": default})
        elif exs and o.get("Exclusive"):
            opts = [(f"{e.get('Value', '')}" + (f" — {(e.get('Help') or '').splitlines()[0][:70]}" if e.get("Help") else ""),
                     str(e.get("Value", ""))) for e in exs]
            vals = [v for _, v in opts]
            val = str(cur) if cur is not None and str(cur) in vals else (default if default in vals else vals[0])
            fields.append({"kind": "select", "id": fid, "label": label, "options": opts, "value": val, "_opt": o,
                           "_default": default})
        else:
            hint = ", ".join(str(e.get("Value", "")) for e in exs[:5] if e.get("Value") not in (None, ""))
            ph = (f"e.g. {hint}" if hint else "") + (f"  (default: {default})" if default not in ("", None) else "")
            if o.get("IsPassword"):
                ph = "leave blank to keep the current one" if cur is not None else ph
            f = {"kind": "input", "id": fid, "label": label, "password": bool(o.get("IsPassword")),
                 "value": "" if o.get("IsPassword") else ("" if cur is None else str(cur)),
                 "placeholder": ph.strip(), "_opt": o, "_default": default}
            if rclone_is_key_file_option(backend, name):
                # a file on this computer (an SSH key, known_hosts…): 📂 Browse… from ~/.ssh, and a new SFTP remote
                # starts with the usual key filled in
                f.update({"browse": "file", "browse_start": str(SSH_DIR) if SSH_DIR.is_dir() else str(HOME),
                          "_expand": True})
                if cur is None and name == "key_file" and not current and backend.get("Name") == "sftp":
                    f["value"] = default_ssh_key_file()
            fields.append(f)
    return fields


def rclone_is_key_file_option(backend: dict, name: str) -> bool:
    """Options that name a file on this computer — they get a 📂 Browse… button."""
    if backend.get("Name") == "sftp":
        return name in ("key_file", "pubkey_file", "known_hosts_file")
    return name == "service_account_file"


def default_ssh_key_file() -> str:
    """The private key a new SFTP remote should use: ~/.ssh/id_ed25519, else the first key there is."""
    for n in ("id_ed25519", "id_ecdsa", "id_rsa"):
        if (SSH_DIR / n).is_file():
            return f"~/.ssh/{n}"
    keys = list_local_ssh_pubkeys()
    if keys:
        priv = Path(keys[0].get("pub_path", "")).with_suffix("")
        if priv.is_file():
            return "~/" + str(priv.relative_to(HOME)) if str(priv).startswith(str(HOME) + "/") else str(priv)
    return "~/.ssh/id_ed25519"


def rclone_collect(fields: list[dict], values: dict, current: dict | None = None) -> list[str]:
    """key=value arguments for `rclone config create/update` — only what differs from the default / current."""
    args: list[str] = []
    current = current or {}
    for f in fields:
        if "_opt" not in f:
            continue
        name = f["_opt"]["Name"]
        v = values.get(f["id"])
        if f["kind"] == "checkbox":
            sv = "true" if v else "false"
            if (name in current and str(current[name]).lower() != sv) or \
                    (name not in current and sv != str(f["_default"]).lower()):
                args.append(f"{name}={sv}")
        else:
            sv = (v or "").strip() if isinstance(v, str) else str(v or "")
            if f["kind"] == "input" and not sv:
                if current.get(name) not in (None, "") and not f["_opt"].get("IsPassword") and not f["_opt"].get("Sensitive"):
                    args.append(f"{name}=")      # (emptied on purpose: it stayed as it was, and "nothing changed" was said)
                continue
            if f.get("_expand") and sv.startswith("~"):
                sv = os.path.expanduser(sv)      # a full path: jobs that run as root must find the same file
            if name in current and str(current[name]) == sv:
                continue
            if name not in current and sv == str(f["_default"]) and f["kind"] == "select":
                continue
            args.append(f"{name}={sv}")
    return args


def zpool_protection(pool: str) -> tuple[str | None, str | None]:
    """(hard block, overridable warning) for exporting a pool: the pool holding / can't be removed; one holding
    /boot, /home or your home folder needs an override."""
    targets = dict(CRITICAL_MOUNTS)
    targets[str(HOME)] = f"your home folder ({HOME})"
    for mp, why in targets.items():
        args = ["findmnt", "-n", "-o", "SOURCE,FSTYPE"] + (["-T", mp] if mp == str(HOME) else ["--mountpoint", mp])
        rc, out = _run_quiet(args, timeout=10)
        f = (out.strip().splitlines() or [""])[-1].split()      # (the top mount: "on first access" has systemd's own line before it)
        if rc == 0 and len(f) >= 2 and f[1] == "zfs" and f[0].split("/")[0] == pool:
            if mp == "/":
                return f"{pool} holds the running system (/) — it can't be removed while the computer runs from it.", None
            return None, f"{pool} holds {why}"
    return None, None


def zpool_status_text(pool: str) -> str:
    rc, out = _run_quiet(["zpool", "status", "-v", pool], timeout=20)
    if rc != 0 and shutil.which("sudo"):
        rc, out = _run_quiet(["sudo", "-n", "zpool", "status", "-v", pool], timeout=20)
    return out.strip() or f"zpool status {pool} gave no output."


def zpool_users(state: dict, pool: str) -> dict:
    """What on this computer refers to the pool: fstab lines (its zvols / mount points), snapshot schedules."""
    out = {"fstab": [], "snapshots": []}
    try:
        for e in parse_fstab(FSTAB_PATH.read_text()):
            if e["disabled"]:
                continue
            if e["spec"].startswith(f"/dev/zvol/{pool}/") or (e["type"] == "zfs" and e["spec"].split("/")[0] == pool):
                out["fstab"].append(e)
    except OSError:
        pass
    for j in state.get("snapshot_jobs", []):
        if j.get("fs") == "zfs" and (j.get("target") == pool or str(j.get("target", "")).startswith(pool + "/")):
            out["snapshots"].append(j)
    return out


def zpool_importable() -> tuple[list[dict], str]:
    """Pools that could be imported (exported or from another system), from `zpool import`."""
    rc, out = _run_quiet(["sudo", "-n", "zpool", "import"], timeout=120)
    pools, cur = [], None
    for line in out.splitlines():
        t = line.strip()
        if t.startswith("pool:"):
            cur = {"name": t.split(":", 1)[1].strip(), "id": "", "state": "", "detail": []}
            pools.append(cur)
        elif cur is not None:
            if t.startswith("id:"):
                cur["id"] = t.split(":", 1)[1].strip()
            elif t.startswith("state:"):
                cur["state"] = t.split(":", 1)[1].strip()
            cur["detail"].append(line)
    if not pools and rc != 0 and "no pools available" not in out.lower():
        return [], out.strip()
    return pools, ""


