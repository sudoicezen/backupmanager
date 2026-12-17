# --- 🚀 FIRST-BACKUP GUIDE: what → where → set that place up → which engine → how often → password → summary ---
# The steps follow the order most guided backup tools settled on: what to protect first (a sensible broad default),
# then where it goes — the destination decides which failures the backup survives, and branches into its own short
# setup — then the tool, then the schedule, then the password, and a summary before anything is made. Each choice
# has a ❓ explanation (FB_LEARN), in plain words.

# where a backup can go: (id, label shown, one-line hint)
FB_DESTS = [
    ("drive", "💾 A USB or external drive", "Quick to set up; survives this computer's disk dying. Keep it unplugged "
                                           "between backups when you can."),
    ("ssh", "🖥 Another computer or a NAS (over SSH)", "Your own server, a NAS, or a storage host (rsync.net, Hetzner "
                                                       "Storage Box, BorgBase)."),
    ("b2", "☁️ Backblaze B2", "Cloud storage paid by the gigabyte: survives fire and theft at home."),
    ("s3", "☁️ Amazon S3 or another S3-compatible service", "Wasabi, MinIO, Cloudflare R2, a NAS with S3…"),
    ("consumer", "☁️ Google Drive, OneDrive or Dropbox", "An account you already have — the backup is stored "
                                                        "encrypted in it."),
    ("remote", "☁️ A place I already set up (an rclone remote)", "Any remote from ☁️ Remotes."),
    ("folder", "📁 A folder on this computer", "Protects against mistakes only — not against this disk failing. "
                                              "Best as a second copy."),
]

# which tools work with which kind of place
FB_ENGINE_FOR = {
    "drive": ["restic", "borg", "kopia", "tar"],
    "folder": ["restic", "borg", "kopia", "tar"],
    "ssh": ["restic", "borg", "kopia", "tar"],          # (borg: only when the other computer has borg)
    "b2": ["restic", "kopia", "tar"],
    "s3": ["restic", "kopia", "tar"],
    "consumer": ["restic", "kopia", "tar"],
    "remote": ["restic", "kopia", "tar"],
}
FB_ENGINE_LABEL = {
    "restic": "restic — encrypted, only changes are stored, works everywhere (recommended)",
    "borg": "Borg — encrypted and compressed, very fast to a drive or a server with borg",
    "kopia": "Kopia — encrypted, only changes are stored, compressed",
    "tar": "Plain archives (tar) — a full copy each time; opened with tools every Linux has",
}


MORE_ENGINES = ("borg", "kopia", "tar")     # (the "More backup tools" plugins: new jobs use restic — 2026-12-14)


def fb_engines(dest_kind: str, ssh_has_borg: bool = True, more: set | None = None) -> list[str]:
    """The tools offered for a kind of place, the recommended one first. more: the other tools' plugins that are on
    (only those are offered next to restic; None = all, for the tests)."""
    out = list(FB_ENGINE_FOR.get(dest_kind, ["restic"]))
    if dest_kind == "ssh" and not ssh_has_borg:
        out.remove("borg")
    if more is not None:
        out = [e for e in out if e == "restic" or e in more]
    return out


def ssh_repo_address(engine: str, user: str, host: str, port: object, path: str) -> str:
    """A folder on an SSH server as restic or Borg wants it. port: '' = not named (your ssh settings decide). A path without
    a leading / (or with ~/) is in the user's home there."""
    path = path.strip()
    path = path[1:].lstrip("/") if path == "~" or path.startswith("~/") else path
    absolute, rel = path.startswith("/"), path.strip("/")
    rel = rel or ("" if absolute else ".")
    if engine == "restic":   # (restic's own SFTP: uses your ssh settings and keys)
        root = "/" if absolute else ""
        return f"sftp://{user}@{host}:{port}/{root}{rel}" if port else f"sftp:{user}@{host}:{root}{rel}"
    return f"ssh://{user}@{host}{f':{port}' if port else ''}{'/' if absolute else '/./'}{rel}"


def fb_repo(engine: str, dest: dict, host: str, name: str = "my-files") -> str:
    """Where this job's backup goes, as the job wants it: a folder of its own (<host>-<engine>, plus the job's name
    when it isn't the first one) inside the place picked — two jobs never share one (each would refuse the other's
    password). A folder on SSH is in the user's home there, or a full path (/volume1/backups)."""
    sub = f"{host}-{engine}" + ("" if name == "my-files" else f"-{name}")
    kind = dest["kind"]
    if kind in ("drive", "folder"):
        return f"{dest['path'].rstrip('/')}/{sub}"
    if kind == "ssh":
        raw = dest.get("path") or "backups"
        absolute = raw.startswith("/")
        path = raw.strip("/") or "backups"
        port = str(dest.get("port") or "22")
        if engine in ("restic", "borg"):
            return ssh_repo_address(engine, dest["user"], dest["host"], "" if engine == "restic" and port == "22" else port,
                                    f"{'/' if absolute else ''}{path}/{sub}")
        return f"{dest['remote']}:{'/' if absolute else ''}{path}/{sub}"   # (kopia / tar: an rclone SFTP remote)
    loc = f"{dest['remote']}:{remote_child(dest.get('path') or 'backups', sub)}"
    return f"rclone:{loc}" if engine == "restic" else loc


def fb_free_space(path: str) -> int | None:
    try:
        st = os.statvfs(path)
        return st.f_bavail * st.f_frsize
    except OSError:
        return None


FB_KEEP = {
    "standard": ("Standard — every day for a week, every week for a month, every month for a year", 7, 4, 12),
    "longer": ("Longer — two weeks of days, two months of weeks, two years of months", 14, 8, 24),
    "lean": ("Lean — a week of days, a month of weeks, six months (less space)", 7, 4, 6),
}

FB_LEARN = {
    "what": """What should I back up?

Your own files are what can't be got back: documents, photos, music, projects, your settings. Programs and the
system itself can be installed again, so most people back up their home folder (or the folders in it they care
about) and nothing else.

• Whole home folder — everything that's yours, including your programs' settings. Caches, the trash and other
  throw-away files are skipped.
• Chosen folders — smaller and faster, but anything you keep elsewhere isn't protected. Easy to forget a folder.

You can add or remove folders later (Backups › the job › Edit).""",

    "where": """Where should the backup go?

A backup protects you only from the failures it isn't exposed to:

• A USB or external drive survives this computer's disk dying, or a mistake. It doesn't survive fire, theft or
  ransomware while it's plugged in — unplug it between backups when you can.
• Another computer or a NAS at home is always there, and backups run without you.
• Cloud storage survives fire, theft and flood at home. The first backup takes a while (everything is uploaded
  once); after that only changes go up.
• A folder on this same computer only protects against mistakes (a deleted or overwritten file).

The usual advice is 3-2-1: three copies (your files and two backups), on two kinds of storage, one of them away
from home. Start with one; add a second destination later (Backups › the job › 🗂️ Destinations).""",

    "drive": """A USB or external drive

Plug it in before you start; it's listed with its free space. The backup gets its own folder on it.

• It should have more free space than the folders you back up — the first backup copies everything once;
  later ones add only what changed.
• Scheduled backups run only while the drive is plugged in; a missed one is said (🔔 Alerts).
• Keeping the drive unplugged between backups protects it from ransomware and power surges.""",

    "folder": """A folder on this computer

Good for undoing mistakes quickly, and as a staging copy. It is NOT a backup against the disk failing, theft or
fire — everything is on the same disk. Add a second destination elsewhere when you can.""",

    "ssh": """Another computer or a NAS (over SSH)

Any computer you can log in to with SSH works: a Linux box, most NAS boxes (turn SSH on in its settings), or a
storage host such as rsync.net, a Hetzner Storage Box or BorgBase.

• Backups log in with an SSH key (a password can't be typed at 2 in the morning). If key login isn't set up yet,
  this guide sets it up — it asks for the password there once.
• Borg needs borg installed on the other computer too; restic and Kopia need nothing there but SFTP.""",

    "b2": """Backblaze B2

Cloud storage you pay for by the gigabyte.

1. Make an account at backblaze.com and create a bucket (keep it Private).
2. Under App Keys, add an application key for that bucket only, with Read and Write access.
3. Paste its keyID and applicationKey here.

The key is stored in your rclone settings (readable only by you), never on a command line. The backup is
encrypted on this computer before it's uploaded: Backblaze only ever sees scrambled data.""",

    "s3": """Amazon S3 or another S3-compatible service

You need: the service's endpoint (not for Amazon itself), a bucket, and an access key with its secret key —
ideally a key that can reach that one bucket only. The backup is encrypted on this computer before upload.""",

    "consumer": """Google Drive, OneDrive or Dropbox

Uses space in an account you already have. rclone signs in through your web browser (a page opens; allow the
access). The backup is stored as encrypted chunks — you won't see your files there, and the provider can't read
them. These services limit how fast many small files can be uploaded, so the first backup can be slow.""",

    "gdrive_id": """Your own Google client ID (when Google says "rate limit", Error 403)

rclone signs in to Google Drive through one app that every rclone user shares — and Google limits how many new
sign-ins that app may get. When it's used up, Google says "This app has reached its sign-in rate limit". Your own
client ID is free, takes about 5 minutes, and is never shared:

1. Open console.cloud.google.com and sign in with the Google account the backup goes to.
2. Make a new project (any name, e.g. "my backups").
3. APIs & Services › Library: search "Google Drive API" and press Enable.
4. APIs & Services › OAuth consent screen (Google Auth Platform): User type "External", an app name, your e-mail
   address. Then under Audience press "Publish app" — IMPORTANT: an app left "in testing" loses its sign-in after
   7 days, and your backups would stop a week later. (Google then shows "unverified app" when you sign in: it's
   your own app — choose Advanced › continue.)
5. APIs & Services › Credentials › Create credentials › OAuth client ID: Application type "Desktop app".
6. Copy the Client ID and the Client secret into this step, and go on — rclone signs in with your own app.

The secret is written into your rclone settings (readable only by you), never on a command line.
(This is rclone's own advice: rclone.org/drive/#making-your-own-client-id)""",

    "remote": """A place I already set up

Any rclone remote from ☁️ Remotes: SFTP, WebDAV, a cloud account, an encrypted remote… The backup gets its own
folder inside the folder you pick.""",

    "engine": """Which tool should make the backup?

All of them keep several versions, run on a schedule and can be restored without this program.

• restic (recommended) — encrypted, stores only what changed, works with every kind of place. One program to
  restore with, on any computer.
• Borg — encrypted, compressed and very fast, to a drive or a server that has borg installed.
• Kopia — encrypted, stores only what changed, compressed; works with drives, servers and cloud storage.
• Plain archives (tar) — every run is a full copy in one file; the simplest to open (every Linux can), but it uses
  the most space and time. Good for small folders.

Not sure? Take the recommended one.""",

    "when": """How often, and how long to keep versions

A backup only has what was there when it last ran: every night suits most people; every few hours if your work
changes a lot.

"Keep" decides how far back you can go. Only what changed is stored (except plain archives), so many versions
cost little space. Old ones are thinned out on their own: daily ones for a while, then one a week, then one a
month.""",

    "password": """The backup's password

Your backup is encrypted with it: without the password nobody can read it — including you. There is no reset.

• Let it make one (recommended): a long random password, saved in a file only you can read
  (~/.config/backupmanager). Restores on this computer find it on their own.
• For a restore on ANOTHER computer (after this one is lost) you need it too: keep a copy somewhere else — a
  password manager, or the printed 🧾 Disaster-Recovery Sheet (Recovery page).""",
}


# whole-system places an app's container may mount (node-exporter, a file browser: `/:/host`) — never a backup's whole
# source from this guide: they'd turn "this app" into "the whole computer" (and every database on it)
APP_NEVER_WHOLE = ("/", "/usr", "/var", "/var/lib", "/opt", "/srv", "/mnt", "/media", "/root", "/home", "/boot", "/tmp",
                   "/run", "/etc", "/dev", "/proc", "/sys", "/var/lib/docker", "/var/lib/containers")


def _project_mounts(cli: list[str], project: str) -> tuple[list[str], list[str]] | None:
    """(data folders, named volumes) the containers of one compose app use. None: couldn't be asked."""
    rc, ids = _run_quiet(cli + ["ps", "-aq", "--filter", f"label=com.docker.compose.project={project}"], timeout=20)
    if rc != 0:
        return None
    if not ids.split():
        return [], []
    rc, out = _run_quiet(cli + ["inspect", *ids.split()], timeout=30)
    try:
        infos = json.loads(out[out.index("["):]) if rc == 0 and "[" in out else None
    except ValueError:
        infos = None
    if infos is None:
        return None
    folders, vols = [], []
    for info in infos:
        for m in info.get("Mounts") or []:
            if m.get("Type") == "volume":
                vols.append(str(m.get("Name") or ""))
        folders += [p for p in _data_mounts(info)
                    if not any(_inside(p, x) for x in ("/var/lib/docker", "/var/lib/containers", "/dev", "/proc",
                                                       "/sys", "/etc", "/run"))]
    return sorted(set(folders)), sorted(set(v for v in vols if v))


def app_folders(item: dict) -> dict:
    """What a compose app keeps where: {"cli": plain docker/podman (or ""), "dir", "extra": data folders outside its
    compose folder (offered, ticked by the user), "refused": whole-system ones (never offered), "vols", "silent": docker /
    podman couldn't be asked, so its other folders aren't known}."""
    sdir = item["dir"].rstrip("/")
    plain = container_cli_plain()
    cli = [plain] if plain else (_container_cli() or [])
    got = _project_mounts(cli, item["name"]) if cli else ([], [])
    data, vols = got or ([], [])
    home = str(HOME).rstrip("/")
    refused = [d for d in data if d.rstrip("/") in APP_NEVER_WHOLE or _inside(home, d)]
    extra = [d for d in data if d not in refused and not _inside(d, sdir)]
    extra = [d for d in extra if not any(_inside(d, o) and d != o for o in extra)]
    return {"cli": plain, "dir": sdir, "extra": extra, "refused": refused, "vols": vols, "silent": got is None}


def fb_kind_preset(kind: str, item: dict, mode: str = "snapshot", extra: list[str] | None = None,
                   info: dict | None = None) -> tuple[dict | None, str]:
    """The first-backup guide's preset for an app (compose stack), a database or a VM — like a plugin's (Immich):
    what's backed up, the steps before each backup, what's left out. (preset, "") or (None, why not).
    extra / info (an app): the data folders you ticked, and app_folders()."""
    if kind in ("app", "db") and not container_cli_plain():
        return None, ("Docker / Podman here only answers to root (sudo), so a backup running as you can't reach the "
                      "database to dump it. Use rootless Podman or Docker for the app — or back up its folders as "
                      "files (📁) and set up the dump where root can run it. (Joining the docker group isn't the "
                      "fix: that group can do anything root can.)")
    if kind == "db":
        dumps = str(HOME / "db-dumps" / sanitize_slug(item["name"]))
        os.makedirs(dumps, mode=0o700, exist_ok=True)
        label = "PostgreSQL" if item["kind"] == "postgres" else "MySQL/MariaDB"
        return {"title": f"Database {item['name']}", "name": f"db-{item['name']}", "sources": [dumps],
                "pre_strict": True,   # (no dump, no backup: an old dump would be backed up as if it were new)
                "excludes": [],
                "note": f"{label} in {item['name']}: dumped to {dumps} before every backup (the newest 7 kept), and "
                        "the dumps are backed up. A dump restores; the database's live files usually don't.",
                "pre_steps": [{"type": item["kind"], "container": item["name"], "user": item.get("user") or
                               ("postgres" if item["kind"] == "postgres" else "root"), "folder": dumps, "keep": 7,
                               "label": f"{label} dump of '{item['name']}' → {dumps} (keep 7)"}]}, ""
    if kind == "app":
        info = info or app_folders(item)
        if info.get("silent"):      # (its data would be left out of the backup, and nothing said so)
            return None, (f"Docker / Podman didn't answer when asked where {item['name']} keeps its data, so a backup made now could "
                          "leave it out. Try again in a moment.")
        sdir = info["dir"]
        sources = [sdir] + [d for d in (extra or []) if d in info["extra"]]
        res = detect_databases(sources)
        if res.get("silent"):      # (the backup was made without its database's dump, and nothing said so)
            return None, (f"Docker / Podman didn't answer when asked for the databases of {item['name']}, so a backup made now could "
                          "leave them out. Try again in a moment.\n\n" + "\n".join(res["notes"]))
        # (its databases by the app they belong to — a database in a named volume has no folder in the backup, and
        # it's still this app's)
        dbs = [d for d in res.get("dbs", []) if d.get("related") or
               (d.get("compose_dir") or "").rstrip("/") == sdir]
        # (dumps next to its compose file when you may write there; a root-owned /opt/<app>: in your home folder)
        dumps = sdir + "/db-dumps" if os.access(sdir, os.W_OK) else str(HOME / "db-dumps" / sanitize_slug(item["name"]))
        steps = [{"type": d["kind"], "container": d["name"], "user": d["user"], "folder": dumps, "keep": 7,
                  "label": f"{'PostgreSQL' if d['kind'] == 'postgres' else 'MySQL/MariaDB'} dump of '{d['name']}' "
                           f"→ {dumps} (keep 7)"} for d in dbs]
        if steps:
            os.makedirs(dumps, mode=0o700, exist_ok=True)
            if not any(_inside(dumps, x) for x in sources):
                sources.append(dumps)
        idle = [x for x in res.get("stopped", []) if x.split(": ", 1)[0].rstrip("/") == sdir or
                x.split(": ", 1)[0].startswith(sdir + "/") or any(_inside(x.split(": ", 1)[0], s) for s in sources)]
        live = sorted({m for d in dbs for m in d.get("live_data") or []})
        note = (f"{item['name']}: its compose folder ({sdir})" + (f", {len(sources) - 1 - (dumps in sources)} data "
                f"folder(s) you ticked" if len(sources) > 1 + (dumps in sources) else "") +
                (f", and its database(s) {', '.join(d['name'] for d in dbs)} dumped before every backup" if dbs else
                 "") + ".")
        if idle:
            note += (" ⚠️ A database of it isn't running now, so no dump of it is set up: " + "; ".join(idle[:3]) + ". Start the app, "
                     "then do this step again. (Its files alone often don't restore.)")
        if info["vols"]:
            note += (f" ⚠️ It also keeps data in named volume(s) ({', '.join(info['vols'])}) — in a folder only root "
                     "may open, so the files there aren't in this backup" + (" (its database is: dumped)" if dbs else
                                                                              "") + ". Back them up from the Docker "
                     "page (💾 Volumes) or move them to a folder.")
        if info["refused"]:
            note += (f" Left out: {', '.join(info['refused'])} — a whole-system folder a container mounts isn't backed "
                     "up as part of an app.")
        return {"title": f"App {item['name']}", "name": item["name"], "sources": sources, "pre_steps": steps,
                "pre_strict": bool(steps), "excludes": live, "note": note}, ""
    # a virtual machine
    if any(d.get("type") == "block" for d in item.get("disks") or []):
        return None, (f"A disk of {item['name']} is a block device (a ZFS zvol or an LVM volume), not a file — a file "
                      "backup can't read it. Use ZFS snapshots and replication, or back up from inside the VM.")
    disks = [d["path"] for d in item.get("disks") or []]
    if not disks:
        return None, f"{item['name']} has no disk files to back up."
    bases = [b for d in item.get("disks") or [] for b in d.get("backing") or []]
    mine = set(disks) | set(bases)
    unread = [d for d in sorted(mine) if not vm_can_read(d)]
    if unread:
        return None, (f"Only root can read {item['name']}'s disk files ({', '.join(unread[:3])}) or look into their folder, so a backup running as "
                      "you would save its definition and none of its disks. 💻 Virtual Machines › this VM › 🛡 "
                      "Protect offers to let your user read them (shown before it's done) — then come back here.")
    defs = str(HOME / "vm-definitions")
    os.makedirs(defs, exist_ok=True)
    dirs = sorted({os.path.dirname(d) for d in mine})
    # (only this VM: other VMs' disks in the same folder would be copied unfrozen — torn — and the snapshot's
    # overlay is being written while the backup runs)
    others = []
    for d in dirs:
        try:
            others += [os.path.join(d, f) for f in os.listdir(d)
                       if os.path.join(d, f) not in mine and os.path.isfile(os.path.join(d, f))]
        except OSError:
            pass
    step = {"type": "vm", "vm": item["name"], "mode": mode, "uri": item.get("uri") or VM_URI, "folder": defs,
            "label": f"VM {item['name']}: " + dict(snapshot="live snapshot", pause="paused",
                                                   shutdown="shut down")[mode] + " during the backup"}
    note = (f"{item['name']}: its disk(s)" + (" and the base image(s) they're layered on" if bases else "") +
            f", and its definition (saved to {defs}); the VM is " +
            dict(snapshot="snapshotted live", pause="paused", shutdown="shut down")[mode] + " while it's copied." +
            (f" Other files in its disk folder are left out ({len(others)})." if others else "") +
            (f" ⚠️ Not all of its disks are files, and these are NOT in this backup: {vm_unseen_text(item)}. Back them up from "
             "inside the VM." if item.get("unseen") else ""))
    return {"title": f"VM {item['name']}", "name": f"vm-{item['name']}", "sources": dirs + [defs],
            "pre_steps": [step], "pre_strict": False, "excludes": sorted(others) + ["*.bm-backup"], "note": note}, ""
