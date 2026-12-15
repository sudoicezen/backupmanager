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
        if engine == "restic":   # (restic's own SFTP: uses your ssh settings and keys)
            port = str(dest.get("port") or "22")
            if port == "22":
                return f"sftp:{dest['user']}@{dest['host']}:{'/' if absolute else ''}{path}/{sub}"
            return f"sftp://{dest['user']}@{dest['host']}:{port}/{'/' if absolute else ''}{path}/{sub}"
        if engine == "borg":
            return f"ssh://{dest['user']}@{dest['host']}:{dest.get('port') or 22}{'/' if absolute else '/./'}{path}/{sub}"
        return f"{dest['remote']}:{'/' if absolute else ''}{path}/{sub}"   # (kopia / tar: an rclone SFTP remote)
    path = (dest.get("path") or "backups").strip("/")
    loc = f"{dest['remote']}:{path}/{sub}"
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
