# --- ADVANCED CHOICES: the safe one is the default, the others behind ⚙️ Advanced… on the job's own form ---
# (the owner, 2026-12-15: "the recommended choice is the default, and the user can pick another", each with what it costs)
ADV_CHOICES: dict[str, tuple[str, str, list[tuple[str, object]]]] = {
    # key: (question, what it means, [(choice, value)] — the first is the default)
    "max_delete_pct": ("When a mirror would delete a lot at once",
                       "It stops and asks before deleting more than 1,000 files (or your own number below), or more than this share of them.",
                       [("also stop at more than half of the files (from 20 files on) — recommended", 50),
                        ("also stop at more than a quarter", 25), ("only count files, never the share", 0)]),
    "change_mode": ("When most files of a mirror changed at once",
                    "Ransomware looks like this — and so does re-tagging all your photos.",
                    [("copy them and tell me — recommended (the old versions are kept for the days you chose)", "warn"),
                     ("stop and ask me first (the mirror waits until you answer)", "hold"), ("copy them, say nothing", "off")]),
    "remind_days": ("When this sync waits for your answer",
                    "Until you answer, nothing is copied: the other side gets older every day.",
                    [("remind me every week — recommended", 7), ("remind me every day", 1), ("tell me once", 0)]),
    "keep_low": ("Kept copies when that disk is getting full",
                 "What a sync deletes or replaces is kept for some days. That takes room.",
                 [("make room, oldest first; the last 7 days always stay — recommended (under 10% and under 50 GB free)", "room"),
                  ("clear them all at once under 10% free", "clear"), ("never clear them early (the disk can fill up, then syncs stop)", "never")]),
    "slow_minutes": ("How long to wait for a slow server",
                     "After a big upload some servers need many minutes to answer. Too short: the file is sent again and again.",
                     [("30 minutes — recommended", 30), ("10 minutes", 10), ("1 hour", 60), ("3 hours", 180)]),
    "hold_days": ("When many files are suddenly gone (restic)",
                  "The backup from before they disappeared is set aside, so cleaning up can't remove it.",
                  [("keep it 30 days — recommended", 30), ("keep it until I release it (Enter on the job)", 0),
                   ("only skip the cleaning up of that one run", -1)]),
    "away_days": ("When one of its folders is away or suddenly empty",
                  "A drive that isn't plugged in, a share that's off, files deleted by mistake. The newest backups don't hold that folder then, so "
                  "cleaning up as usual removes, one by one, the old ones that do.",
                  [("clean nothing up until it's back, or taken out of the job — recommended (uses more space meanwhile)", 0),
                   ("clean up again after 7 days (the last good copy of that folder can be lost)", 7),
                   ("clean up again after 30 days (the last good copy of that folder can be lost)", 30),
                   ("clean up again after 90 days (the last good copy of that folder can be lost)", 90),
                   ("keep cleaning up (the last good copy of that folder can be lost)", -1)]),
}
# (two jobs become one: the more careful choice of the two. The most careful first)
ADV_CAREFUL = {"hold_days": [0, 30, -1], "away_days": [0, 90, 30, 7, -1]}
ADV_SYNC = ("max_delete_pct", "change_mode", "remind_days", "keep_low", "slow_minutes")


def adv_value(job: dict, key: str, state: dict | None = None):
    """A job's advanced choice — anything that isn't one of the choices (an imported config…) is the default."""
    vals = [v for _l, v in ADV_CHOICES[key][2]]
    v = job.get(key)
    if key == "max_delete_pct" and v is None and state is not None and _max_delete(job, state) == 0:
        return 0      # ("no limit" chosen for the number: no limit by share either, unless that's chosen too)
    return next((x for x in vals if type(x) is type(v) and x == v), vals[0])


def adv_keys(job: dict, kind: str) -> list[str]:
    """Which of them mean something for this job."""
    if kind != "sync":
        return ["hold_days", "away_days"] if kind == "restic" else ["away_days"]
    mode = job.get("mode", "oneway")
    return [k for k in ADV_SYNC if (mode == "oneway" or k not in ("max_delete_pct", "change_mode"))
            and (mode != "copy" or k != "remind_days") and (job.get("tool") != "rsync" or k != "slow_minutes")]


def adv_fields(job: dict, kind: str, state: dict) -> list[dict]:
    out: list[dict] = [{"kind": "note", "value": "The first choice of each is the recommended one. Nothing here needs changing for the job to be safe."}]
    for k in adv_keys(job, kind):
        q, why, opts = ADV_CHOICES[k]
        out += [{"kind": "select", "id": f"adv_{k}", "label": f"[bold]{q}[/bold]", "value": str(adv_value(job, k, state)),
                 "options": [(lbl, str(v)) for lbl, v in opts]}, {"kind": "note", "value": f"[dim]{why}[/dim]"}]
        if k == "max_delete_pct":
            out.append({"kind": "input", "id": "adv_max_delete", "label": "…and at more than this many files (empty = the number in Global Sync Settings, 0 = no limit):",
                        "value": "" if job.get("max_delete") in (None, "") else str(job["max_delete"])})
    if kind == "sync" and job.get("tool") == "rsync":
        out += [{"kind": "checkbox", "id": "adv_keep_extra", "value": bool(job.get("keep_extra")),
                 "label": "Keep hard links, ACLs and extended attributes (rsync -H -A -X)"},
                {"kind": "note", "value": "[dim]For two Linux disks (ext4, XFS, Btrfs, ZFS). A USB stick (FAT, exFAT) or a network share can't hold them: "
                                          "the sync would report errors there. Uses more memory on folders with millions of files.[/dim]"}]
    return out


def adv_problem(v: dict) -> str | None:
    n = str(v.get("adv_max_delete") or "").strip()
    return None if not n or (n.isdecimal() and len(n) < 10) else "The number of files: a whole number, or empty."


def adv_from(v: dict) -> dict:
    """The form's answers as the job keeps them."""
    out: dict = {}
    for k in ADV_CHOICES:
        if f"adv_{k}" in v:
            out[k] = next((x for _l, x in ADV_CHOICES[k][2] if str(x) == str(v[f"adv_{k}"])), ADV_CHOICES[k][2][0][1])
    if "adv_max_delete" in v:
        n = str(v["adv_max_delete"] or "").strip()
        out["max_delete"] = int(n) if n else ""
    if "adv_keep_extra" in v:
        out["keep_extra"] = bool(v["adv_keep_extra"])
    return out


def adv_summary(job: dict, kind: str, state: dict) -> str:
    """One line beside the button: that there's more, and whether anything was changed."""
    own = [ADV_CHOICES[k][0].lower() for k in adv_keys(job, kind) if adv_value(job, k, state) != ADV_CHOICES[k][2][0][1]]
    if kind == "sync" and job.get("tool") == "rsync" and job.get("keep_extra"):
        own.append("hard links and ACLs kept")
    return "Your own choice: " + "; ".join(own) if own else \
        ("All as recommended: when it stops and asks, reminders, kept copies on a full disk…" if kind == "sync" else
         "As recommended: what happens when a folder is away or empty" + (", or many files are suddenly gone" if kind == "restic" else ""))


def careful_merge(a: dict, b: dict, kind: str) -> list[str]:
    """Job b is folded into a: a gets the more careful of their two choices, where they differ. Returns which ones changed or differ."""
    differ = [k for k in adv_keys(a, kind) if adv_value(a, k) != adv_value(b, k)]
    for k in differ:
        a[k] = min((adv_value(a, k), adv_value(b, k)), key=ADV_CAREFUL[k].index)
    return differ


def syncs_waiting(state: dict) -> list[str]:
    """Syncs that stopped and ask: a held run, or everything deleted on one side."""
    out = []
    for j in state.get("syncs") or []:
        if not isinstance(j, dict) or j.get("paused"):
            continue
        h = sync_hold(j)
        if h:
            out.append(f"{sync_name(j)}: " + {"deletes": f"{h.get('n')} files would be deleted in {h.get('dest')}",
                                                "mirrorchanged": f"{h.get('changed')} files would be replaced in {h.get('dest')}"}.get(
                                                    h["kind"], "its two sides need a look"))
        elif j.get("mode") == "bisync" and sync_emptied(j):
            out.append(f"{sync_name(j)}: everything on one side was deleted")
    return out


def held_backups(job: dict, kind: str = "restic") -> bool:
    """Is a backup of this job set aside, because many files were suddenly gone (or missing from a folder that came back)?"""
    if kind != "restic":
        return bool(kept_notes(kind, job))
    return (RESTIC_LOGS_DIR / f".{job.get('name')}.held").exists()


def kept_notes(kind: str, job: dict) -> list[Path]:
    """Borg, Kopia, tar: one note per destination that keeps the backup from before files went missing (SOURCES_BASH)."""
    d = backup_logs_dir(kind)
    return sorted(d.glob(f".{glob_escape(str(job.get('name')))}.back-held.*")) if d.is_dir() else []


LINUX_FS = {"ext2", "ext3", "ext4", "xfs", "btrfs", "zfs", "f2fs"}


def keeps_extra(paths: list[str]) -> bool:
    """Are all of these folders on this computer, on a file system that holds hard links, ACLs and extended attributes?
    (A new rsync or tar job between such disks keeps them; an existing job only when you tick it.)"""
    for p in paths:
        if not p or is_remote_location(p) or p.startswith("rclone:"):
            return False
        d = Path(os.path.expanduser(p))
        while not d.is_dir() and d != d.parent:
            d = d.parent
        rc, out = _run_quiet(["findmnt", "-no", "FSTYPE", "--target", str(d)], timeout=10)
        if rc != 0 or out.strip().splitlines()[-1:] == [] or out.strip().splitlines()[-1].strip() not in LINUX_FS:
            return False
    return bool(paths)


# ----- a command of yours that ROOT will run: shown, and asked about, before it's installed -----
STEP_KINDS = ("postgres", "mysql", "sqlite", "mongodb", "redis", "quiesce", "wake", "vm")   # (any other step: a command)
ROOT_CMDS_OK: set[tuple[str, str]] = set()   # (job, command) you just said yes to


def root_commands(kind: str, job: dict) -> list[str]:
    """Your own commands among a root job's steps, as they'll run: a command step's (a step of a kind this version doesn't know is written
    as one too), and what a Wake-on-LAN step runs afterwards."""
    if not _root_hook(kind, job):
        return []
    cmds = [str((s.get("sleep_after") if s.get("type") == "wake" else "" if s.get("type") in STEP_KINDS else s.get("command")) or "").strip()
            for s in job.get("pre_steps") or [] if isinstance(s, dict)]
    return [c for c in cmds if c]


def root_commands_new(kind: str, job: dict) -> list[str]:
    """Those root doesn't run yet: not in root's own installed file (which only root can change — your settings, anything
    running as you could), and not just agreed to."""
    cmds = root_commands(kind, job)
    if not cmds:
        return []
    have = (read_bytes_maybe_root(str(pre_hook_path(kind, job))) or b"").decode(errors="replace")
    known = {ln[len(ROOT_CMD_MARK):] for ln in have.splitlines() if ln.startswith(ROOT_CMD_MARK)}
    # (a file from before this was asked: what it runs already, as whole lines)
    runs = [] if known else [c for c in cmds if f"\nbash -c {shlex.quote(c)} || {{ echo" in have or
                             f"\n        echo {shlex.quote(c)} > \"${{BM_AFTER_FILE:-" in have]
    return [c for c in dict.fromkeys(cmds) if root_cmd_id(c) not in known and c not in runs and (job_stem(kind, job), c) not in ROOT_CMDS_OK]


ROOT_CMD_MARK = "# agreed: "


def root_cmd_id(c: str) -> str:
    return hashlib.sha256(c.encode("utf-8", "surrogateescape")).hexdigest()


def root_commands_all_new(state: dict) -> list[tuple[str, dict, list[str]]]:
    """Every root job with commands root doesn't run yet (a restored or copied setup, say)."""
    out = []
    for kind, jobs in (("backrest", state.get("backrest_jobs") or []), ("sync", state.get("syncs") or [])):
        for j in jobs:
            with contextlib.suppress(Exception):
                new = root_commands_new(kind, j)
                if new:
                    out.append((kind, j, new))
    return out


def shown_exactly(text: str, markup: bool = True) -> str:
    """Your own words in a window, exactly as they are: nothing in them can style or hide a part, and what can't be seen (a line break,
    a control or text-direction character) is written out."""
    out = "".join("⏎\n      " if c == "\n" else c if c.isprintable() else f"‹U+{ord(c):04X}›" for c in str(text))
    # (a backslash right before a bracket would undo the escape: the two are kept apart by a character of no width)
    return out.replace("\\[", "\\\u2060[").replace("[", "\\[") if markup else out


def root_commands_text(cmds: list[str], markup: bool = False) -> str:
    return "\n\n".join("    " + shown_exactly(c, markup) for c in cmds)


ROOT_CMDS_REFUSED = "root would run a command you haven't agreed to yet"


def sync_reminders(state: dict, tell=None) -> list[str]:
    """A real-time sync that waits for your answer runs again only when something changes: its reminder comes from the daily check.
    (Scheduled ones say it themselves.) The syncs to name now; counted as said once tell(them) got it to somebody (a
    reminder that was due while the network was away came a whole period later)."""
    out, asked = [], []
    for j in state.get("syncs") or []:
        if not isinstance(j, dict) or j.get("trigger") != "realtime" or j.get("paused") or not adv_value(j, "remind_days"):
            continue
        wait = syncs_waiting({"syncs": [j]})
        for f in sorted(Path(sync_run_dirs(j)["status"]).glob(f"{j['id']}.asked.*")) if wait else []:
            with contextlib.suppress(OSError):
                if time.time() - f.stat().st_mtime > adv_value(j, "remind_days") * 86400 - 3600:
                    asked.append(f)
                    out += [w for w in wait if w not in out]
    if out and (tell is None or tell(out)):
        for f in asked:
            with contextlib.suppress(OSError):
                os.utime(f)
    return out
