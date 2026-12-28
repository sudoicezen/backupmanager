# =========================================================================================
# --- BACKREST → RESTIC MIGRATION ---
# Backrest repositories are ordinary restic repositories, so migrating is mostly about running restic
# the way Backrest did: same repository, same password, same host name and tags and — when Backrest ran
# in Docker — the same *paths*. The container paths (/sonarr, /immich/core…) are recreated for the backup
# only, inside a private mount namespace, so restic finds Backrest's last snapshot as the parent and
# carries on incrementally: nothing is uploaded twice and the history stays in one line.
# =========================================================================================
BR_SECRET_DIR = Path("/etc/backupmanager/backrest")
# what a plan's run notes while it runs (containers its steps stopped, its "after" actions): never beside its passwords, whose
# folder's change time says when the config backup's copy of them is out of date (2026-12-28)
BR_NOTES_DIR = Path("/var/lib/backupmanager/plan-notes")
BR_CACHE_DIR = "/var/cache/backupmanager/restic"
BR_LOG_DIR = Path("/var/log/backupmanager")
BR_SKIPPED_DIR = BR_LOG_DIR / "skipped"   # 📄 what a plan's run didn't back up (root's copy; yours comes with the alert)



def br_rel_abs(p: str) -> str:
    """A relative path in a Backrest plan ("dockhand/", "./x") as restic stores it: from / (its container runs there).
    Only a leading "./" goes — never the dot of a hidden folder (".cache" is "/.cache", not "/cache")."""
    p = re.sub(r"^(?:\./)+", "", p)
    return "/" if p in ("", ".") else "/" + p


def br_unit_base(job: dict) -> str:
    return f"backupmanager-backrest-{job['name']}"


def _container_cli() -> list[str]:
    """['docker'] / ['sudo', '-n', 'docker'] / podman equivalents — whichever can list containers."""
    for tool in ("docker", "podman"):
        if not shutil.which(tool):
            continue
        for pre in ([], ["sudo", "-n"]):
            rc, _ = _run_quiet(pre + [tool, "ps", "-q"], timeout=20)
            if rc == 0:
                return pre + [tool]
    return []


def parse_mappings(text: str) -> tuple[list[dict], str]:
    """'host:container' lines (as in docker-compose) → mounts."""
    out = []
    for raw in (text or "").splitlines():
        line = re.sub(r"^-\s+", "", raw.strip()).strip().strip('"').strip("'")     # (a "- " from a compose file)
        if not line or line.startswith("#"):
            continue
        parts = line.split(":")
        if len(parts) < 2 or not parts[0].startswith("/") or not parts[1].startswith("/"):
            return [], f"'{raw.strip()}' should look like /host/folder:/container/folder"
        out.append({"host": parts[0].rstrip("/") or "/", "container": parts[1].rstrip("/") or "/",
                    "rw": not (len(parts) > 2 and "ro" in parts[2].split(","))})
    return out, ""


def read_root_file(path: str) -> tuple[str, str]:
    try:
        return Path(path).read_text(), ""
    except PermissionError:
        rc, out = _run_quiet(["sudo", "-n", "cat", path], timeout=20)
        return (out, "") if rc == 0 else ("", out.strip() or f"Can't read {path}")
    except OSError as e:
        return "", f"{path}: {e.strerror or e}"


def oncal_days_out(cal: str) -> str:
    """"Every N days" written as the days themselves (01,22): for "1/22" systemd finds no next run after some dates in time zones
    with summer time (seen with 255: none after February 2027), and the timer would stop for good."""
    return re.sub(r"(?<=-)0?1/(\d+)(?= |$)", lambda m: ",".join(f"{d:02d}" for d in range(1, 32, max(1, int(m.group(1))))), cal or "")


def cron_to_oncalendar(cron: str) -> str | None:
    """Standard 5-field cron → systemd OnCalendar (numbers, *, lists, ranges, */n). None if unsupported."""
    short = {"@hourly": "hourly", "@daily": "daily", "@midnight": "daily", "@weekly": "weekly", "@monthly": "monthly",
             "@yearly": "yearly", "@annually": "yearly"}   # (the same times as cron's)
    if (cron or "").strip() in short:
        return short[cron.strip()]
    f = (cron or "").split()
    if len(f) != 5:
        return None
    mi, hr, dom, mon, dow = f

    def conv(x: str, width: int = 2) -> str | None:
        if x == "*":
            return "*"
        if re.fullmatch(r"\*/\d+", x):
            return f"0/{x[2:]}" if width else x
        if re.fullmatch(r"\d+(-\d+)?(,\d+(-\d+)?)*", x):
            parts = []
            for p in x.split(","):
                if "-" in p:
                    a, b = p.split("-")
                    parts.append(f"{int(a):02d}..{int(b):02d}")
                else:
                    parts.append(f"{int(p):02d}")
            return ",".join(parts)
        return None

    days = {"0": "Sun", "1": "Mon", "2": "Tue", "3": "Wed", "4": "Thu", "5": "Fri", "6": "Sat", "7": "Sun"}
    if dow == "*":
        dpart = ""
    elif re.fullmatch(r"[0-7](-[0-7])?(,[0-7](-[0-7])?)*", dow):
        names = []
        for p in dow.split(","):
            if "-" in p:
                a, b = p.split("-")
                if a == "0" and b != "0":   # (systemd's week starts on Monday: Sun..Wed is refused — Sun,Mon..Wed)
                    names.append("Mon..Sun" if b == "7" else ("Sun,Mon" if b == "1" else f"Sun,Mon..{days[b]}"))
                    continue
                names.append(f"{days[a]}..{days[b]}")
            else:
                names.append(days[p])
        dpart = ",".join(names) + " "
    else:
        return None
    if dom != "*" and dow != "*":
        return None      # (cron runs when EITHER matches — "the 1st or Mondays"; one OnCalendar line means both)
    m, h = conv(mi), conv(hr)
    d = "*" if dom == "*" else conv(dom)
    mo = "*" if mon == "*" else conv(mon)
    if None in (m, h, d, mo):
        return None
    # (days and months count from 1: systemd refuses "0/2" there — it's "1/2", as cron means it)
    d = "1/" + d[2:] if d.startswith("0/") else d
    mo = "1/" + mo[2:] if mo.startswith("0/") else mo
    if m.startswith("0/"):
        m = f"00/{m[2:]}"
    return oncal_days_out(f"{dpart}*-{mo}-{d} {h}:{m}:00")


def oncalendar_ok(cal: str) -> bool | None:
    """Does systemd accept this OnCalendar? None: can't tell here (no systemd-analyze)."""
    if not cal or cal in ("daily", "hourly", "weekly", "monthly"):
        return True
    if not shutil.which("systemd-analyze"):
        return None
    try:
        return subprocess.run(["systemd-analyze", "calendar", cal], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return None


def backrest_running() -> bool:
    """Is Backrest running on this computer (on its own or in a container — its process is seen from here either way)?"""
    try:
        return subprocess.run(["pgrep", "-x", "backrest"], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def br_plan_key(job: dict) -> str:
    """A moved plan as Backrest knows it (its name here may change)."""
    return str(job.get("plan_id") or job.get("name") or "")


def map_to_host(path: str, mounts: list[dict]) -> str | None:
    """Container path → host path through the longest matching mount (None = not on any mount)."""
    p = path.rstrip("/") or "/"
    best = None
    for m in mounts:
        c = m["container"].rstrip("/") or "/"
        if p == c or p.startswith(c + "/") or c == "/":
            if best is None or len(c) > len(best["container"].rstrip("/")):
                best = m
    if not best:
        return None
    c = best["container"].rstrip("/")
    # (a mount of the whole computer — /hostfs from / — maps /hostfs to "/", never "": an empty path read as "this
    # folder" or nothing at all)
    out = best["host"].rstrip("/") + (p[len(c):] if c else p)
    return out or "/"


def br_real_path(path: str, maps: list[dict]) -> str | None:
    """A Backrest (container) path → the folder on this computer (None = not on any mapped folder)."""
    return map_to_host(path, [{"container": m["snap"], "host": m["host"]} for m in maps or []])


def br_under(p: str, top: str) -> bool:
    """Is p this folder, or inside it?"""
    return p == top or p.startswith(top.rstrip("/") + "/")


def br_map_order(maps: list[dict]) -> list[dict]:
    """A destination's mappings in the order they're mounted: a folder before the ones mounted inside it (the other
    way round the outer one covers the inner, which was then backed up as an empty folder) — else as saved."""
    out: list[dict] = []
    for m in maps or []:
        snap = m["snap"].rstrip("/") or "/"
        outer = [x for x in maps if br_under(snap, x["snap"].rstrip("/") or "/")]
        for x in sorted(outer, key=lambda x: len(x["snap"].rstrip("/"))):
            if x not in out:
                out.append(x)
    return out


def br_left_out(snap: str, p: str, excludes: list[str] | None) -> bool:
    """Does the plan itself leave out this folder, mounted inside its folder p? (Or all that's in it: cache/*.)"""
    names = snap.strip("/").split("/")
    below = len([x for x in p.split("/") if x])
    return any(br_under(snap, (e if e.startswith("/") else br_rel_abs(e)).rstrip("/") or "/") if "/" in e and not re.search(r"[*?\[]", e) else
               any(br_glob_parts(pat, names[:k]) for pat in br_glob_split(e) for k in range(below + 1, len(names) + 1))
               for e in excludes or [] if e)


def br_glob_split(e: str) -> list[list[str]]:
    """An exclude as restic reads it, part by part ("**" first when it may match anywhere); one that means everything in a
    folder (cache/*, cache/**) as that folder too."""
    parts = ([] if e.startswith("/") else ["**"]) + [x for x in e.split("/") if x]
    return [parts] + ([parts[:-1]] if parts[-1:] in (["*"], ["**"]) and [x for x in parts[:-1] if x != "**"] else [])


def br_glob_parts(pat: list[str], names: list[str]) -> bool:
    """Does the pattern mean exactly this folder?"""
    if not pat:
        return not names
    if pat[0] == "**":
        return any(br_glob_parts(pat[1:], names[i:]) for i in range(len(names) + 1))
    return bool(names) and fnmatch.fnmatchcase(names[0], pat[0]) and br_glob_parts(pat[1:], names[1:])


def br_only_inside(e: str, given: list[str], any_case: bool = False) -> list[str]:
    """An exclude by name ("cache") for folders that are read at another place than the plan calls them: restic looks for
    the name in the WHOLE path, so one on the way to the folder (/mnt/cache/photos) left out the folder itself, without a
    word. Then it's asked for inside the folders only; else it stays as it is."""
    name = e[4:] if e.startswith("/**/") else e
    if name.startswith(("/", "!")) or not name:
        return [e]
    low = (lambda x: x.lower()) if any_case else (lambda x: x)
    for g in given:
        names = [low(x) for x in g.split("/") if x]
        if any(br_glob_parts(["**", *[low(x) for x in name.split("/") if x]], names[:k]) for k in range(1, len(names) + 1)):
            return [f"{restic_literal(x.rstrip('/'))}/**/{name}" for x in given]
    return [e]


def br_mapped_inside(job: dict) -> list[dict]:
    """The mappings that put a folder INSIDE one of the plan's folders (and that it doesn't leave out): folders the plan
    names itself, whatever kind of disk or share they are on."""
    tops = [p.rstrip("/") or "/" for p in job.get("paths") or []]
    return [m for m in job.get("maps") or [] for s in [m["snap"].rstrip("/") or "/"] if any(
        s != p and br_under(s, p) and not br_left_out(s, p, job.get("excludes")) for p in tops)]


def br_expand(path: str, maps: list[dict], excludes: list[str] | None = None) -> list[str]:
    """A plan folder → the folders on this computer it really is. A folder that is itself only a parent of mapped
    folders (plan backs up /immich, the container has /immich/core and /immich/upload mounted from two different
    places) becomes those mapped folders; one with another folder mounted inside it (/userdata from one disk,
    /userdata/photos from another) is both. No mappings at all: Backrest ran on this computer, the path is the real
    one. [] = known only inside the container. excludes: a folder mounted inside that the plan leaves out isn't added."""
    if not maps:
        return [path]
    p = path.rstrip("/") or "/"
    r = br_real_path(path, maps)
    inner = [(m["snap"].rstrip("/") or "/", m["host"].rstrip("/") or "/") for m in maps
             if (m["snap"].rstrip("/") or "/") != p and br_under(m["snap"].rstrip("/"), p)]
    inner.sort(key=lambda x: (x[0].count("/"), x[0]))
    out = [r] if r else []
    for snap, host in inner:
        top = not r and not any(o != snap and br_under(snap, o) for o, _h in inner)
        if any(br_under(host, o) for o in out) or (br_left_out(snap, p, excludes) and not top):
            continue      # (read along with a folder already listed — root never reads one folder inside another)
        out = [o for o in out if not br_under(o, host)] + [host]
    return out


def br_live_paths(job: dict) -> list[str]:
    """The folders a migrated plan really backs up, as paths on this computer."""
    out: list[str] = []
    for p in job.get("paths") or []:
        for r in br_expand(p, job.get("maps", []), job.get("excludes")) or [p]:
            if r not in out:
                out.append(r)
    return out


def br_given(h: str, real: str = "") -> str:
    """What restic is given for a folder: the folder itself — and for a link, the one it leads to (restic saves a link as
    a link: the snapshot held no files, the run said ✅ and the older snapshots that had them were thinned). A link higher
    up in the path is fine. real: where it leads, when that's known already."""
    r = real or root_realpath(h)
    p = h.rstrip("/") or "/"
    if r == p or r == root_realpath(os.path.dirname(p)).rstrip("/") + "/" + os.path.basename(p):
        return h
    return r


def br_reads(job: dict) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    """One destination's folders at their real places, as root reads them: (the ones restic is given → their recorded
    place, the ones that come along inside one of those → their place, the plan's own names that read differently → what
    they're called in the first two: a link, say). Every folder the plan names is in the first or the second — also one
    mapped inside another folder, which br_live_paths doesn't list."""
    given: dict[str, str] = {}
    named: dict[str, str] = {}
    for h in br_live_paths(job):
        r = root_realpath(h)
        named[h] = br_given(h, r) if h.startswith("/") else h
        given.setdefault(named[h], r)
    for h in [br_real_path(p, job.get("maps") or []) for p in job.get("paths") or []] + [
            m["host"].rstrip("/") or "/" for m in br_mapped_inside(job)]:
        if h and h not in named:
            named[h] = r = root_realpath(h)
            given.setdefault(r, r)
    # (one inside another comes along with it, and isn't given to restic by itself: nothing pins it, so a folder on the way
    # to it swapped for a link would lead root elsewhere — and root's layer refuses a folder inside another)
    saved = {x: r for x, r in given.items() if not any(r != o and br_under(r, o) for o in given.values())}
    inside, seen_as = {}, {}
    for x, r in given.items():
        if x not in saved:
            o, o_r = next((o, o_r) for o, o_r in saved.items() if br_under(r, o_r))
            seen_as[x] = o.rstrip("/") + r[len(o_r.rstrip("/")):]      # (its name under the folder it comes along with)
            inside[seen_as[x]] = r
    return saved, inside, {h: seen_as.get(t, t) for h, t in named.items() if seen_as.get(t, t) != h}


def br_follow(e: str, links: dict[str, str]) -> str:
    """An exclude written under a link's path, as it reads on the folder the link leads to."""
    a = e if e.startswith("/") else br_rel_abs(e) if "/" in e else ""
    for h in sorted(links, key=len, reverse=True):
        if a and br_under(a, h.rstrip("/")):
            return links[h].rstrip("/") + a[len(h.rstrip("/")):]
    return e


def br_added_problem(job: dict, added: list[str], snaps: list[str] | None = None) -> str | None:
    """Folders added to a plan (the editor's ➕): real folders, readable names, never over a Backrest container path or a
    mapped folder of ANY destination, and only where the destination reads the real folders — that's where each folder
    is pinned and read behind root's own layer (a destination showing container paths would read an added folder of
    yours unguarded, as root). snaps: destination 1's container paths as being edited (else its saved ones)."""
    if not added:
        return None
    if any(a.rstrip("/") not in (job.get("added_paths") or []) for a in added) and \
            not all(d.get("real_paths") for d in br_dests(job)):
        return ("➕ Added folders need every destination to read the real folders first: 🔁 Switch to Real Paths "
                "(nothing is uploaded again), then add them.")
    dests = br_dests(job)
    maps = [(m.rstrip("/"), "") for m in (snaps if snaps is not None else [x["snap"] for x in job.get("maps") or []])]
    maps += [(x["snap"].rstrip("/"), x["host"].rstrip("/")) for d in dests[1:] for x in d.get("maps") or []]
    maps += [("", x["host"].rstrip("/")) for x in job.get("maps") or []]
    own = {(x.rstrip("/") or "/") for d in dests for x in d.get("paths") or [] if x not in (job.get("added_paths") or [])}
    seen: set[str] = set()

    def over(p: str, q: str) -> bool:
        return bool(q) and (p == q or p.startswith(q + "/") or q.startswith(p + "/"))
    for a in added:
        p = a.rstrip("/") or "/"
        if not p.startswith("/"):
            return f"{a}: use the full path (starting with /)."
        if p == "/":
            return "Not the whole computer: pick the folders to back up."
        bad = root_text_problem(folder=p)
        if bad:
            return f"{a}: {bad}."
        for snap, host in maps:
            if over(p, snap):
                return f"{a} overlaps the container path {snap} of one of the plan's destinations - pick a folder outside it."
            if over(p, host):
                return f"{a} overlaps {host}, which the plan already backs up - it would be read twice."
        if p in own or any(over(p, o) for o in own):
            return f"{a} is (or overlaps) one of the plan's own folders."
        if p in seen:
            return f"{a} is listed twice."
        seen.add(p)
        there = folder_or_file(p)
        if there == "":
            return f"{a} isn't there (moved, renamed, or a drive that isn't plugged in?)."
        if there == "file":
            return f"{a} is a file: add the folder it's in ({os.path.dirname(p)})."
        if root_realpath(p) == "/":
            return f"{a} is a link to the whole computer: pick the folders to back up."
    return None


def folder_or_file(p: str) -> str:
    """What's there: "folder", "file" or "". As you first; a place only root may open (Docker's own, say) through sudo."""
    if os.path.isdir(p):
        return "folder"
    for t, what in (("-d", "folder"), ("-e", "file")):
        if (t == "-e" and os.path.exists(p)) or _run_quiet(["sudo", "-n", "test", t, p], timeout=10)[0] == 0:
            return what
    return ""


def br_set_added(job: dict, added: list[str]) -> None:
    """Put the ➕ added folders in every destination's folder list (the plan's own folders stay first, untouched — so
    their history continues; the old shape of a plan simply has none)."""
    new = list(dict.fromkeys(a.rstrip("/") or "/" for a in added))
    old = set(job.get("added_paths") or [])
    for d in br_dests(job):
        d["paths"] = [x for x in d.get("paths") or [] if x not in old]
        if d.get("real_paths"):   # (a destination still on container paths gets none: never read unguarded)
            d["paths"] += [x for x in new if x not in d["paths"]]
    if new:
        job["added_paths"] = new
    else:
        job.pop("added_paths", None)


def br_dests(job: dict) -> list[dict]:
    """A migrated plan's destinations: itself, plus the plans merged into it (each keeps its own repository,
    password, host name, tags, excludes and retention, so every repository's history continues unchanged)."""
    return [job] + list(job.get("merged_plans") or [])


BR_LEFT_OUT_BASH = r"""
bm_left_out() {   # bm_left_out [inner] → NETX: what's mounted inside the plan's folders and isn't this computer's files
    local M
    NETX=()
    while IFS= LC_ALL=C read -r M; do bm_leave_out "$M" "a network / cloud mount, not this computer's files"; done < <(bm_net_mounts "${PATHS[@]}")
    [ "$1" = inner ] || return 0
    while IFS= LC_ALL=C read -r M; do bm_leave_out "$M" "a system / temporary filesystem, an automount point or someone's own FUSE mount"; done < <(bm_inner_skip "${PATHS[@]}")
}
bm_leave_out() {   # MOUNT WHY → into NETX. Never a folder the plan names itself (NAMED): that one was chosen, whatever it is on
    local M="$1" N D E KEEP=() TODO=() NAMES
    for N in "${NAMED[@]}"; do
        N="${N%/}"
        [ "$N" = "$M" ] && return 0
        [[ "$N" == "$M"/* ]] && KEEP+=("$N")
    done
    if [ ${#KEEP[@]} = 0 ]; then
        echo "    left out ($2): $M"; NETX+=(--exclude "$(bm_literal "$M")"); return 0
    fi
    # (restic leaves out everything in a folder that's left out, one named by itself too. So: every other name in it, by patterns —
    # never a list of what's in it: a share can hold 100000 files, or not let itself be listed)
    echo "    left out ($2), but not the plan's own folder(s) in it (${KEEP[*]}): $M"
    TODO=("$M")
    while [ ${#TODO[@]} -gt 0 ]; do
        D="${TODO[0]}"; TODO=("${TODO[@]:1}"); NAMES=()
        for N in "${KEEP[@]}"; do
            [[ "$N" == "$D"/* ]] || continue
            E="${N#"$D"/}"; NAMES+=("${E%%/*}")
            [ "$E" = "${E%%/*}" ] && continue
            E="$D/${E%%/*}"      # (a folder on the way — unless it's named itself: then all of it is wanted)
            bm_one_of "$E" "${KEEP[@]}" "${TODO[@]}" || TODO+=("$E")
        done
        while IFS= LC_ALL=C read -r E; do NETX+=(--exclude "$(bm_literal "$D")/$E"); done < <(bm_all_but "${NAMES[@]}")
    done
}
bm_one_of() { local N="$1" X; shift; for X in "$@"; do [ "$X" = "$N" ] && return 0; done; return 1; }   # ITEM LIST…
bm_all_but() {   # NAME… → patterns that match every name but these: for "ab" those are  a  [^a]*  a[^b]*  ab?*
    local LC_ALL=C.UTF-8 N P C X I SET DONE=$'\n' TWO
    TWO="é"
    for N in "$@"; do
        for (( I = 0; I <= ${#N}; I++ )); do
            P="${N:0:I}"
            [[ "$DONE" == *$'\n'"$P"$'\n'* ]] && continue
            DONE+="$P"$'\n'; SET=""; C=0
            for X in "$@"; do
                [ "$X" = "$P" ] && { C=1; continue; }
                [[ "${X:0:I}" == "$P" ]] && SET+="\\${X:I:1}"
            done
            [ -z "$P" ] || [ $C = 1 ] || bm_literal "$P"$'\n'
            # (no UTF-8 here: a letter of two bytes can't be told from its half. What begins the same is then kept: more, never less)
            [[ "$SET" == *[!\ -~]* && ${#TWO} != 1 ]] && break
            if [ -n "$SET" ]; then printf '%s[^%s]*\n' "$(bm_literal "$P")" "$SET"; else printf '%s?*\n' "$(bm_literal "$P")"; fi
        done
    done
}
"""


def br_script(job: dict) -> str:
    """The root backup script for a migrated plan (and the plans merged into it). It re-runs itself inside a
    private mount namespace (--inner) where the real folders appear at Backrest's container paths."""
    q = shlex.quote
    base = br_unit_base(job)
    real = bool(job.get("real_paths"))   # 🔁 switched to the real folders: no private mount namespace any more
    dests = br_dests(job)
    # every destination reads the folders its own way: its container paths and mappings (or the real folders)
    inner_cases, snapdirs = [], []
    for i, d in enumerate(dests):
        if not d.get("real_paths"):
            # (--rbind: the folder WITH what's mounted inside it — a nested ZFS dataset, or a Btrfs subvolume or another
            # disk MOUNTED inside, is its own filesystem, and a plain bind showed it as an empty folder: backed up
            # empty, without a word. Docker's own mounts are recursive, so Backrest itself saw them. What isn't your
            # files — network / cloud mounts, system and temporary filesystems, automount points, someone's own FUSE
            # mounts (a locked vault) — is left out below. Read-only on top: restic only reads.)
            # (and only the folder it was when the plan was saved: root opens that exact place, checks what it really
            # opened — a folder of yours swapped for a link to /root or /etc shows up here — and mounts THAT, so nothing
            # can be swapped between the check and the mount)
            places = br_places({"maps": d.get("maps") or []}, single=True)
            # (every folder is opened before the first one is mounted: a mount can cover the place another one is read from
            # — /srv/pool shown at /data, and this computer's own /data/photos at /data/photos)
            order = [(7 + n if n < 3 else 17 + n, m) for n, m in enumerate(br_map_order(d.get("maps") or []))]
            inner_cases.append(f"      {i})\n" + "\n".join([
                # (REAL/. — a directory and nothing else: a planted pipe or device can't hang or poke the root job)
                # (a mapping of one file: nothing can be shown there that way. Left out and said — it stopped the whole destination)
                f"        if [ -f {q(places[m['host']])} ]; then echo \"    a single file, left out: {_bash_dq(m['host'])}\"; else\n"
                f"        exec {fd}<{q(places[m['host']] + '/.')} || {{ echo \"REFUSED: {_bash_dq(m['host'])} isn't a folder there now - not backed up\"; exit 22; }}\n"
                f"        [ \"$(readlink /proc/self/fd/{fd})\" = {q(places[m['host']])} ] || {{ echo \"REFUSED: "
                f"{_bash_dq(m['host'])} now leads to $(readlink /proc/self/fd/{fd}), not where it did when the plan was saved "
                f"({_bash_dq(places[m['host']])}) - a folder swapped for a link? Not backed up.\"; exit 22; }}; fi"
                for fd, m in order] + [
                # (-c: the opened folder itself is mounted — without it, mount turns it back into a path, looked up again)
                f"        if [ -e /proc/self/fd/{fd} ]; then\n"
                f"        mount -c --rbind /proc/self/fd/{fd} {q(m['snap'])} || exit 21\n"
                f"        exec {fd}<&-\n"
                f"        mount -o remount,bind,ro {q(m['snap'])} 2>/dev/null || true; fi" for fd, m in order]) +
                " ;;")
            snapdirs += [m["snap"] for m in d.get("maps") or [] if m["snap"] not in snapdirs]
    mounts = ("    case \"${3:-0}\" in\n" + "\n".join(inner_cases) + "\n    esac") if inner_cases else ""
    mkdirs = " ".join(q(x) for x in snapdirs)
    cases = []
    for i, d in enumerate(dests):
        d_real = bool(d.get("real_paths"))
        d_maps = d.get("maps") or []
        # (a link named as a folder: restic is given what it leads to. On container paths the mapping does that already)
        saved, inside, links = br_reads(d) if d_real else ({}, {}, {})
        if not d_real and not d_maps:
            links = {p: br_given(p) for p in d.get("paths") or [] if p.startswith("/") and br_given(p) != p}

        def ex(e: str, d_real=d_real, d_maps=d_maps, links=links) -> str:   # excludes follow the folders
            if not d_real:
                return br_follow(e, links)
            if e.startswith("/"):
                return br_follow(br_real_path(e, d_maps) or e, links)
            # 'immich/core/database' (matches anywhere) named a container folder: on the real folders it's the
            # real one — left as it was, it would match nothing and the folder would be backed up after all
            return br_follow(br_real_path(br_rel_abs(e), d_maps) or e, links)

        def exs(es, flag: str, d_real=d_real, links=links, ex=ex) -> list[str]:
            return [f"--{flag} {q(x)}" for e in es or [] for x in (
                br_only_inside(ex(e), paths_d, flag == "iexclude") if d_real or links else [ex(e)])]
        # (the folders the "emptied" check looks at, on this computer: a plan still on container paths too (round 7 —
        # imported plans had no check), but only when EVERY one of its folders maps to a real one — one known only
        # inside the container: no check (never a guess that holds thinning))
        # (a plan without mappings — Backrest ran on this computer — names the real folders themselves)
        parts = [br_live_paths(d)] if d_real else [br_expand(p, d_maps, d.get("excludes")) for p in d.get("paths") or []]
        # (each where its files really are: a look at the link itself finds none, ever)
        parts = [[links.get(x) or (x if d_real or not x.startswith("/") else br_given(x)) for x in part] for part in parts]
        known = [x for part in parts for x in part if x.startswith("/")]   # each is looked at by itself: away, or
        #   empty now with files at an earlier run — whatever the plan's other folders are
        chk = known if all(part and all(x.startswith("/") for x in part) for part in parts) else []
        # (one mapped inside another of its folders too: a share that isn't mounted is just an empty folder there)
        known = known + ([*saved, *inside] if d_real else [br_given(m["host"]) for m in br_mapped_inside(d)])
        if d_real:
            paths_d, named = list(saved), [*saved, *inside]
        else:
            paths_d = list(dict.fromkeys(links.get(p, p) for p in d.get("paths") or []))
            named = paths_d + [m["snap"].rstrip("/") for m in br_mapped_inside(d)]
        d_paths = " ".join(q(x) for x in paths_d)
        link_tip = ("🔁 Switch to Real Paths backs up what it leads to" if d_maps and not d_real else
                    "open the plan (✏️ Edit) and save it: what it leads to is backed up then")
        secret = BR_SECRET_DIR / d["name"]
        keep = " ".join(f"--{k} {int(v)}" for k, v in (d.get("retention") or {}).items())
        if any(int(v) for v in (d.get("retention") or {}).values()):
            keep += " --keep-tag bm-held"      # (never as the only rule: restic then removes every snapshot without it)
        cases.append(f"""    {i}) export RESTIC_REPOSITORY={br_repo_bash(d)}
       unset RCLONE_CONFIG
       [ -n "${{BM_ENV_SET:-}}" ] && unset $BM_ENV_SET   # the last destination's login settings don't carry over
       BM_ENV_SET=""
       if [ -f {q(str(secret) + '.env')} ]; then
           BM_ENV_SET=$(sed -nE 's/^[[:space:]]*(export[[:space:]]+)?([A-Za-z_][A-Za-z0-9_]*)=.*/\\2/p' {q(str(secret) + '.env')} | grep -vxE 'RESTIC_REPOSITORY|RESTIC_PASSWORD_FILE|PATH|HOME' | tr '\\n' ' ')
           set -a; . {q(str(secret) + '.env')}; set +a
       fi
{br_env_after_bash(d, '       ')}
       {('export RCLONE_CONFIG=' + q(br_rclone_conf(d))) if d.get('rclone_conf') else ':'}
       PLAN={q(d['plan_id'])}; HOST={q(d['host'])}
       FLAGS=({' '.join(q(f) for f in br_split_flags(d.get('repo_flags')))})
{('       bm_sftp_ka && FLAGS+=(-o ' + q(SFTP_KEEPALIVE_OPT) + ')   # ssh keepalive: a dropped network noticed in ~3 minutes' + chr(10)) if sftp_keepalive_wanted(d.get('uri', ''), br_split_flags(d.get('repo_flags'))) else ''}       TAGS=({' '.join('--tag ' + q(t) for t in d.get('tags') or [])})
       FIRST_TAG={q(br_forget_tag(d)) if d.get('tags') else '""'}
       EXCL=({' '.join(exs(d.get('excludes'), "exclude") + exs(d.get('iexcludes'), "iexclude") + (["--exclude '*.bm-backup'"] if vm_overlay_excluded(job) else []))})
       BFLAGS=({' '.join(q(f) for f in br_split_flags(d.get('flags')))})
       KEEP=({keep})
       PATHS=({d_paths}); REAL={1 if d_real else 0}; ON={0 if d.get('disabled') else 1}
       EMPTYCHK=({' '.join(q(x) for x in dict.fromkeys(chk))})
       KNOWN=({' '.join(q(x) for x in dict.fromkeys(known))})
       NAMED=({' '.join(q(x) for x in dict.fromkeys(named))})
       SAVED=({' '.join(q(x + '::' + r) for x, r in saved.items()) if d_real else ''})
       INSIDE=({' '.join(q(x + '::' + r) for x, r in inside.items()) if d_real else ''})
       LINKS=({' '.join(q(x + '::' + root_realpath(x)) for x in links)}); LINKTIP={q(link_tip)}
       MAXUNUSED={int(d.get('max_unused', 10))}; PRUNE_WEEKLY={1 if d.get('prune_weekly', True) else 0} ;;""")
    backup_cmd = ('if [ "$REAL" = 1 ]; then\n'
                  # (the real folders: each still where it was when the plan was saved — not a link to /root or /etc)
                  # (one that leads elsewhere stops it; one that isn't there was left out above)
                  '        bm_same_place "${SAVED[@]}" || exit 22\n'
                  # (network / cloud mounts inside the real folders are left out — as in the namespace)
                  '        bm_left_out\n'
                  # (behind root's own layer: nothing of yours on the way to the folders while restic reads them)
                  '        BM_SHIELD_PAIRS=$(printf "%s\\n" "${SAVED[@]}") BM_SHIELD_EXTRA="$RESTIC_REPOSITORY" '
                  'bm_shielded restic "${FLAGS[@]}" $BM_RESTIC_FLAGS backup $DRY --host "$HOST" ${BM_PARENT:+--parent "$BM_PARENT"} "${TAGS[@]}" "${EXCL[@]}" '
                  '"${NETX[@]}" "${BFLAGS[@]}" "${PATHS[@]}"   # real folders (bm-realpaths)\n'
                  '    else\n'
                  '        ' + ('${BM_VIEW_NS:+nsenter -t "$BM_VIEW_NS" -m --} ' if job.get("snap_view") else '') +
                  'unshare --mount --propagation private "$(readlink -f "$0")" --inner "$DRY" "$BM_D"\n'
                  '    fi')
    where = ", ".join(br_live_paths(job) if real else (job.get("paths") or []))
    view_start = view_end = ""
    if job.get("snap_view"):
        # (📸 from a snapshot: after the pre-backup steps — a database dump is IN the snapshot — every folder of every
        # destination frozen at one moment; when it can't be, the live files are backed up and the alert says why)
        # (every folder that's read, one mapped inside another too: a share there is hidden by the outer one's snapshot)
        pins: dict[str, str] = {}
        for d in dests:
            sv, ins, ln = br_reads(d)
            pins.update({**sv, **ins, **{h: root_realpath(h) for h in ln}})
        live = list(pins)
        view_start = ('\nVIEWRUN=""\nif [ -z "$DRY" ]; then\n'
                      '    if BM_VIEW_WHY=$(bm_same_place ' + " ".join(q(x + "::" + r) for x, r in pins.items()) +
                      ') && bm_view_start ' + q(snapview_tag("backrest", job["name"])) + ' ' + " ".join(q(x) for x in live) + '; then\n'
                      # (chained: the pre-backup steps' own EXIT trap — what starts paused containers again — still runs)
                      '        _bm_view_prev() { _BM_VIEW_PREV=$1; }; _BM_VIEW_PREV=""; _BM_T="$(trap -p EXIT)"\n'
                      '        [[ -n "$_BM_T" ]] && eval "_bm_view_prev ${_BM_T#trap -- }"\n'
                      '        trap \'bm_view_end; [[ -n "$_BM_VIEW_PREV" ]] && eval "$_BM_VIEW_PREV"\' EXIT; VIEWRUN=bm_view_run\n'
                      '        echo "📸 Backing up from a snapshot taken at $(date +%H:%M:%S) (its folders on ZFS from that moment)$BM_VIEW_NOTE"\n'
                      # (what a pre-backup step paused for a consistent copy is started again NOW: the snapshot holds it —
                      # seconds of downtime instead of the whole backup)
                      # (only containers / VMs: the steps' "after" actions — like sending a woken NAS back to sleep —
                      # wait for the end of the backup, as always)
                      # (.held: one that was off is looked at now too - started while the snapshot is copied, it does no harm)
                      '        if declare -F bm_resume_containers >/dev/null && [[ -s "$RESUME_F" || -s "${RESUME_F%.resume}.held" ]]; then\n'
                      '            [[ -s "$RESUME_F" ]] && echo "    (what the pre-backup steps paused is started again now - the snapshot holds it)"\n'
                      '            bm_resume_containers "$RESUME_F"\n'
                      '        fi\n'
                      '    else\n'
                      '        echo "⚠️ No snapshot this time ($BM_VIEW_WHY) - the live files are backed up instead"\n'
                      '        echo "⚠️ not from a snapshot this time: $BM_VIEW_WHY (the live files were backed up)" >> "$RES"\n'
                      '        WARNED=1\n'
                      '    fi\n'
                      'fi')
        view_end = ('\nif [[ -n "${BM_VIEW_TAG:-}" ]]; then bm_view_end\n'
                    '    if [[ -n "${_BM_VIEW_PREV:-}" ]]; then trap -- "$_BM_VIEW_PREV" EXIT; else trap - EXIT; fi\nfi')
    jobhash = hashlib.sha256(str(job['name']).encode()).hexdigest()[:12]
    view_inner = ""   # (from a snapshot: --inner starts inside the run's one view — its mounts come along)
    return f"""#!/usr/bin/env bash
# backupmanager: migrated Backrest plan '{job['plan_id']}' -> plain restic (runs as root).
# Same repository, password, host name and tags as Backrest, and the same snapshot paths: the real
# folders are shown at Backrest's container paths in a private mount namespace that exists only for
# the backup, so restic continues Backrest's history incrementally (nothing is uploaded twice).
# Destinations: {len(dests)} — {'; '.join(_no_login(d['uri']) for d in dests)}
{br_places_comment(job)}
# Usage: {base}.sh [--dry-run | --snapshots | --prune | --restore SNAPSHOT TARGET [INCLUDE]]
#        (BM_DEST=N picks destination N, counted from 0, for --snapshots / --prune / --restore)
set -o pipefail
{NET_MOUNTS_BASH}
{WHY_BASH}
{SKIP_REPORT_BASH}{(chr(10) + SNAPVIEW_BASH) if job.get("snap_view") else ""}{(chr(10) + SHIELD_BASH) if any(d.get("real_paths") for d in dests) else ""}
# a login in a repository address (rest:https://user:PASSWORD@host/…) never goes into a result line or an alert
bm_hide_pw() {{ sed -E 's#(://[^/:@ ]+):([^/ ]+|([^/@ 0-9]|[0-9]+[^/@ 0-9])[^/@"]*)@#\\1:***@#g'; }}
export RESTIC_CACHE_DIR={q(BR_CACHE_DIR)}
export RESTIC_PROGRESS_FPS="${{RESTIC_PROGRESS_FPS:-0.1}}"   # progress lines in the log for the app
NDEST={len(dests)}
AWAY_DAYS={adv_value(job, "away_days")}   # a folder is away or empty: old snapshots stay until it's back (0), for this many days, or are cleaned up all the same (-1)
{SFTP_KEEPALIVE_BASH}
{RESTIC_CACHE_ROOM_BASH}
{DEST_THERE_BASH}use_dest() {{   # the repository, password and settings of destination N
  case "$1" in
{chr(10).join(cases)}
  esac
  if [[ " ${{FLAGS[*]}} " != *" --cache-dir"* ]] && bm_cache_full; then FLAGS+=(--no-cache); fi
}}
:   # (rclone configs in your home folder are used through root's own copies — nothing of yours is changed)
{outbox_bash("backrest", job['name'], "Backrest plan")}
notify() {{   # notify TITLE COLOR [DETAIL] [REPORT]: your backupmanager sends it on (📮 outbox — nothing of yours runs as root)
    local C=""
    case "$2" in 3066993) C=ok ;; 15158332) C=fail ;; esac
    [[ "$1" == *"finished with warnings"* ]] && C=ok      # (it ran: an outside monitor called it "missing" for as long as a folder was away)
    bm_outbox "$1 - restic plan {_bash_dq(job['name'])} on $(uname -n)" "$2" "${{3:-}}" "$C" "${{4:-}}"
}}
notify_discord() {{ notify "$@"; }}   # used by the pre-backup steps
bm_last_snap() {{   # the newest snapshot of this destination's plan (its host and tags), or nothing
    command -v python3 >/dev/null 2>&1 || return 0
    restic "${{FLAGS[@]}}" snapshots --no-lock --host "$HOST" ${{FIRST_TAG:+--tag "$FIRST_TAG"}} --json 2>/dev/null |
        python3 -I -c 'import json,sys
import re, datetime
def t(x):
    m = re.match(r"(.*?)(\\.\\d+)?(Z|[+-]\\d\\d:\\d\\d)$", x.get("time", ""))
    try:
        return datetime.datetime.fromisoformat(m.group(1) + ((m.group(2) or "") + "000000")[:7] * bool(m.group(2)) + m.group(3).replace("Z", "+00:00"))
    except Exception:
        return datetime.datetime.min.replace(tzinfo=datetime.timezone.utc)
s = json.load(sys.stdin) or []
s.sort(key=t)   # (by the moment itself: Backrest wrote UTC times, this computer its own offset)
print(s[-1]["id"] if s else "")' 2>/dev/null
}}
repo_show() {{   # the repository without a password in it (rest:https://user:pw@host/x → rest:https://host/x). Up to the LAST @
    # before the host: a password may hold one (p@ss showed "ss@host")
    local R="$RESTIC_REPOSITORY" A H
    case "$R" in
        *://*@*) A="${{R#*://}}"; H="${{A%%/*}}"; echo "${{R%%://*}}://${{H##*@}}${{A#"$H"}}" ;;
        *) echo "$R" ;;
    esac
}}

bm_inner_skip() {{   # mounts inside FOLDER… that aren't your files: system / temporary filesystems, automount points, and
    # FUSE mounts someone mounted as themselves (root can't read a locked vault either). Real disks stay in.
    command -v findmnt >/dev/null 2>&1 || return 0
    findmnt -rn -o TARGET,FSTYPE,OPTIONS 2>/dev/null | while LC_ALL=C read -r M T O; do
        M=$(printf '%b' "$M")
        case "$T" in
            proc|sysfs|devtmpfs|devpts|cgroup|cgroup2|debugfs|tracefs|bpf|nsfs|binfmt_misc|securityfs|pstore|\
            efivarfs|configfs|fusectl|mqueue|hugetlbfs|autofs|tmpfs|ramfs|overlay|squashfs) ;;
            fuse|fuse.*|fuseblk) [[ ",$O," == *,user_id=0,* ]] && continue ;;
            *) continue ;;
        esac
        local S
        for S in "$@"; do S="${{S%/}}"; [[ "$M" == "$S"/* ]] && printf '%s\n' "$M"; done
    done | sort -u
}}
{restic_lock_wait_bash('restic "${FLAGS[@]}"', "echo")}
{BR_LEFT_OUT_BASH}
bm_same_place() {{   # PATH::REAL… — each folder still resolves to where it did when the plan was saved
    local P R
    for P in "$@"; do
        R=$(realpath -e -- "${{P%%::*}}" 2>/dev/null)
        [ "$R" = "${{P#*::}}" ] && continue
        echo "REFUSED: ${{P%%::*}} now leads to ${{R:-nothing}}, not where it did when the plan was saved (${{P#*::}}) - a folder swapped for a link? Not backed up."
        return 1
    done
}}
if [ "$1" = "--inner" ]; then
    # Inside the private namespace: nothing here is visible to the rest of the system.
{view_inner}{mounts}
    use_dest "${{3:-0}}"
    for P in "${{NAMED[@]}}"; do [ -L "${{P%/}}" ] && echo "    only the link itself is saved, not its files: $P leads to $(readlink -- "${{P%/}}")"; done
    bm_left_out inner
    exec restic "${{FLAGS[@]}}" $BM_RESTIC_FLAGS backup $2 --host "$HOST" ${{BM_PARENT:+--parent "$BM_PARENT"}} "${{TAGS[@]}}" "${{EXCL[@]}}" "${{NETX[@]}}" "${{BFLAGS[@]}}" "${{PATHS[@]}}"
fi

use_dest "${{BM_DEST:-0}}"
case "$1" in
  --snapshots) exec restic "${{FLAGS[@]}}" snapshots --host "$HOST" ${{FIRST_TAG:+--tag "$FIRST_TAG"}} ;;
  --prune)   # every destination (BM_DEST=N: only that one); switched-off ones are left alone
    if [ -n "${{BM_DEST:-}}" ]; then DS="$BM_DEST"; else DS=$(seq 0 $((NDEST - 1))); fi
    PRC=0
    for BM_D in $DS; do
      (
        use_dest "$BM_D"
        [ "$ON" = 1 ] || {{ echo "--- destination $((BM_D + 1)): switched off - not pruned"; exit 0; }}
        [ "$NDEST" -gt 1 ] && echo "--- destination $((BM_D + 1))/$NDEST: $(repo_show)"
{stale_unlock_bash(str(unlock_flag_path("backrest", job)), 'restic "${FLAGS[@]}"', "        ")}
        restic "${{FLAGS[@]}}" prune --max-unused "$MAXUNUSED%"
      ) || PRC=$?
    done
    exit $PRC ;;
  --restore)   # (back into place: each folder still leads where it did when the plan was saved; one that's gone is fine)
    if [ "$3" = / ] && [ "${{BM_PLACES_OK:-0}}" != 1 ]; then
        for P in "${{SAVED[@]}}"; do
            R=$(realpath -m -- "${{P%%::*}}"); [ "$R" = "${{P#*::}}" ] && continue
            echo "Nothing restored: ${{P%%::*}} leads to $R now, not to ${{P#*::}} as when the plan was saved. You moved it? Then run this again with BM_PLACES_OK=1 in front." >&2
            exit 22
        done
    fi
    exec restic "${{FLAGS[@]}}" restore "$2" --target "$3" ${{4:+--include "$4"}} ;;
esac

mkdir -p {q(str(BR_LOG_DIR))} {q(BR_CACHE_DIR)}
{root_logs_bash()}
bm_own_logs {q(str(BR_LOG_DIR))}
{LOG_TIDY_BASH}
# (root's logs in /var/log never fill it: this plan's own, its checks' and drills' — 60 days, the newest 200 at most)
bm_log_tidy {q(str(BR_LOG_DIR))} "{base}-{LOG_DATE_GLOB}.log"
bm_log_tidy {q(str(BR_LOG_DIR))} "check-{job_stem("backrest", job)}-{LOG_DATE_GLOB}.log" 400
bm_log_tidy {q(str(BR_LOG_DIR))} "drill-{job_stem("backrest", job)}-{LOG_DATE_GLOB}.log" 400
# (one run of this plan at a time: started by hand while its timer's run is going, the second one gave back the containers the
# first had stopped — and both read the same folders)
LOCK="{BR_CACHE_DIR}/.run-{jobhash}.lock"
( umask 077; : >> "$LOCK" ) 2>/dev/null
if ! exec 200>>"$LOCK"; then echo "WARNING: couldn't open the lock file $LOCK - going on without it"
elif ! flock -n 200; then
    echo "SKIPPED: Another run of this plan is already in progress."
    SK=$(( $(cat "$LOCK.skips" 2>/dev/null || echo 0) + 1 )); echo "$SK" > "$LOCK.skips"
    [ "$SK" = 3 ] && notify "⚠️ Backup Skipped 3 Times in a Row" 15105570 "Each run found an earlier one still going - it may be stuck. Look at Active / Running jobs (or stop it there)."
    [ -n "${{BM_MANUAL:-}}" ] || [ -z "${{INVOCATION_ID:-}}" ] && exit 4   # (started by you: say it didn't run)
    exit 0
else rm -f -- "$LOCK.skips"; fi
LOG={q(str(BR_LOG_DIR))}/{base}-$(date +%Y-%m-%d_%H-%M-%S).log
RUN_LOG="$LOG"
exec > >(tee -a "$LOG" 200>&-) 2>&1
{WATCHDOG_BASH}
bm_wd_log() {{ echo "$(date): $*" >> "$LOG"; }}
bm_watchdog bm_wd_log   # ⏱ a step where nothing moves for 30 minutes is stopped (never a long backup that's moving)
DRY=""; [ "$1" = "--dry-run" ] && DRY="--dry-run"
echo "=== $(date) - backing up {_bash_dq(where)} (Backrest plan {_bash_dq(job['plan_id'])}) ==="
{pre_hook_bash(str(BR_SECRET_DIR / (job['name'] + '.pre.sh')), str(BR_NOTES_DIR)).replace('log_line "', 'echo "$(date): ')}
{('mkdir -p ' + mkdirs + '   # empty mount points; they stay empty outside the backup') if mkdirs else ':'}
FAILED=0; WARNED=0; OFF=0
RESD=$(mktemp -d) || {{ echo "ERROR: couldn't make a temporary folder"; bm_outbox "❌ Backup failed on $(uname -n)" 15158332 "{_bash_dq(job['plan_id'])}: couldn't make a temporary folder (is the disk full?) - nothing was backed up." fail; exit 1; }}; RES="$RESD/results"; : > "$RES"   # one line per destination for the alert{view_start}
bm_had() {{ echo "{BR_CACHE_DIR}/.had-files-{jobhash}-$(printf '%s' "$1" | md5sum | cut -c1-12)"; }}   # FOLDER → its note: it had files (its date: the last run)
bm_had_time() {{ local N T; N=$(bm_had "$1"); T=$(stat -c %Y -- "$N" 2>/dev/null) || return 0; [ -s "$N" ] || T="e$T"; echo "$T"; }}   # ("e": see bm_before)
bm_files_in() {{ [ -n "$(find "${{1%/}}/" -mindepth 1 ! -type d ! -name .sync ! -name {q(CRUMB_NAME)} -print -quit 2>/dev/null)" ]; }}
since_file() {{ echo "{BR_CACHE_DIR}/.hold-since-{jobhash}-$(repo_show | md5sum | cut -c1-12)"; }}
# (a note of an older version — 2026.12.16.1: an empty file, made at a run's end — says nothing about runs that skipped the folder
# since: each destination is asked once, after its backup, whether there were any)
if [ -z "$DRY" ] && [ -n "$(find {q(BR_CACHE_DIR)}/ -maxdepth 1 -name '.had-files-{jobhash}-*' -empty -print -quit 2>/dev/null)" ]; then
    for BM_D in $(seq 0 $((NDEST - 1))); do
      ( use_dest "$BM_D"
        for S in "${{KNOWN[@]}}"; do
            [ -e "$(bm_had "$S")" ] && [ ! -s "$(bm_had "$S")" ] && bm_files_in "$S" && bm_since_maybe "$(since_file)" "$(bm_had_time "$S")" "$S"
        done )
    done
fi
for BM_D in $(seq 0 $((NDEST - 1))); do
  (   # each destination in its own subshell: one repository's settings never leak into the next
    use_dest "$BM_D"; GONE=(); LINKAWAY=(); LINKSAY=()
    WHERE="$PLAN → $(repo_show)"
    [[ " ${{FLAGS[*]}} " == *" --no-cache "* ]] && echo "{RESTIC_NO_CACHE_SAY}"
    [ "$NDEST" -gt 1 ] && echo "--- destination $((BM_D + 1))/$NDEST: $WHERE"
    if [ "$ON" != 1 ]; then
        echo "    switched off in backupmanager (✏️ Edit) — skipped"
        echo "⏸ $WHERE: switched off, skipped" >> "$RES"; exit 4
    fi
{stale_unlock_bash(str(unlock_flag_path("backrest", job)), 'restic "${FLAGS[@]}"', "    ")}
    bm_lock_wait
    DLOG="$RES.d$BM_D"
    # (continue from the plan's newest snapshot: with a folder added, restic's own pick — same folders — finds none
    # and would read everything again; this way only the new folder is read)
    export BM_PARENT; BM_PARENT=$(bm_last_snap)
    # (a folder that isn't there is skipped, the others are backed up. Worked out HERE, never inside the block below: what is set on
    # the left of a pipe is lost — the skip was then said as "✅", and the old snapshots holding that folder were removed)
    if [ "$REAL" = 1 ]; then
        GOP=(); GOS=(); for P in "${{PATHS[@]}}"; do
            if [ -f "$P" ] && bm_one_of "$P" "${{LINKS[@]#*::}}"; then LINKAWAY+=("$P"); LINKSAY+=("$P (a link leads to this file: name a folder instead)")
            elif [ -f "$P" ]; then LINKAWAY+=("$P"); LINKSAY+=("$P (a single file: root backs up folders here, so it was left out. Back to the plan's own paths, where it was backed up: Enter on the plan › 🔁)")
            elif [ -d "$P" ]; then GOP+=("$P")
            else GONE+=("$P"); fi
        done
        for P in "${{INSIDE[@]}}"; do
            R=$(realpath -e -- "${{P%%::*}}" 2>/dev/null)
            if [ -z "$R" ]; then GONE+=("${{P%%::*}}")
            elif [ "$R" != "${{P#*::}}" ]; then LINKAWAY+=("${{P%%::*}}"); LINKSAY+=("${{P%%::*}} (leads to $R now, not where it did when the plan was saved. Moved it? $LINKTIP)"); fi
        done
        for P in "${{SAVED[@]}}"; do bm_one_of "${{P%%::*}}" "${{GOP[@]}}" && GOS+=("$P"); done
        [ ${{#GOP[@]}} -gt 0 ] && {{ PATHS=("${{GOP[@]}}"); SAVED=("${{GOS[@]}}"); }}
    fi
    # (a link named as a folder: the place it led to when the plan was saved is read, whatever it leads to now)
    for P in "${{LINKS[@]}}"; do
        R=$(realpath -e -- "${{P%%::*}}" 2>/dev/null)
        [ "$R" = "${{P#*::}}" ] || [ ! -e "${{P#*::}}" ] || {{ LINKAWAY+=("${{P%%::*}}"); LINKSAY+=("${{P%%::*}} (a link that leads to ${{R:-nothing}} now; ${{P#*::}} was backed up, where it led when the plan was saved. Changed it? Open the plan (✏️ Edit) and save it)"); }}
    done
    bm_dest_note "$RESTIC_REPOSITORY"
    # (a folder that's away or empty now, and had files: noted before the snapshot is made without it, so a run cut off after that counts too)
    if [ -z "$DRY" ] && [ ${{#KEEP[@]}} -gt 0 ] && [ -n "$FIRST_TAG" ]; then
        for S in "${{KNOWN[@]}}"; do [ ! -e "$(bm_had "$S")" ] || bm_files_in "$S" || bm_since_add "$(since_file)" "$(bm_had_time "$S")" "$S"; done
    fi
    {{ {backup_cmd}
    }} 2>&1 | tee "$DLOG"
    RC=${{PIPESTATUS[0]}}
    while IFS= LC_ALL=C read -r P; do
        P="${{P#*not its files: }}"; LINKAWAY+=("${{P%% leads to *}}"); LINKSAY+=("$P (a link: only the link was saved, not the files. $LINKTIP)")
    done < <(grep "^    only the link itself is saved, not its files: /" "$DLOG")
    while IFS= LC_ALL=C read -r P; do
        P="${{P#*left out: }}"; LINKAWAY+=("$P"); LINKSAY+=("$P (a single file: it can't be shown at the plan's path, so it was left out. Map the folder it's in instead, or take that mapping out: ✏️ Edit)")
    done < <(grep "^    a single file, left out: /" "$DLOG")
    SNAP=$(grep -oE "^snapshot [0-9a-f]+ saved" "$DLOG" | tail -n 1 | awk '{{print $2}}')
    ADDED=$(grep -E "^Added to the repository" "$DLOG" | tail -n 1 | sed 's/^Added to the repository: //')
    DONE="${{SNAP:+snapshot $SNAP}}${{ADDED:+, added $ADDED}}"
    if [ -z "$DRY" ] && {{ [ $RC -eq 0 ] || [ $RC -eq 3 ]; }} && ! bm_dest_there restic "${{FLAGS[@]}}" --no-lock cat config; then
        # (restic makes its folders again where a drive was, writes the rest there and says it went fine)
        echo "!!! this backup doesn't count: $BM_GONE"
        echo "❌ $WHERE: FAILED - $BM_GONE" >> "$RES"
        exit 1
    fi
    if [ $RC -eq 3 ]; then
        echo "Some files couldn't be read - the snapshot was still saved."
        UNREAD=$(bm_unreadable "$DLOG")
        [ -n "$UNREAD" ] || UNREAD="some files couldn't be read"
        cat "$DLOG" >> "$RESD/skipped.log" 2>/dev/null   # (what it couldn't read: the 📄 report below)
        echo "⚠️ $WHERE: $UNREAD${{DONE:+ ($DONE)}}" >> "$RES"
        RES_RC=3   # the snapshot was saved: old ones are still cleaned up below (else the repository only grows)
    elif [ $RC -ne 0 ]; then
        echo "!!! backup failed (exit $RC): $(bm_why "$DLOG")"
        {{ echo "❌ $WHERE: FAILED (exit $RC) - $(bm_why "$DLOG")"; grep -v '^\\[' "$DLOG" | tail -n 3 | bm_hide_pw | sed 's/^/      /'; }} >> "$RES"
        exit 1
    else
        echo "✅ $WHERE${{DONE:+: $DONE}}" >> "$RES"
        RES_RC=0
    fi
    [ -n "$DRY" ] && exit 0
    # (every folder empty but its .sync marker and breadcrumb — deleted by mistake, or ransomware: the snapshot is made,
    # but old ones are NOT thinned this run — the same check every other engine has; a folder only known inside the
    # container, or one that isn't there, counts as not empty: never held on a guess)
    SRC_EMPTY=0
    if [ ${{#EMPTYCHK[@]}} -gt 0 ]; then
        SRC_EMPTY=1
        for S in "${{EMPTYCHK[@]}}"; do
            [ -d "$S" ] && [ ! -L "${{S%/}}" ] || {{ SRC_EMPTY=0; break; }}
            [ -n "$(find "${{S%/}}/" -mindepth 1 ! -type d ! -name .sync ! -name {q(CRUMB_NAME)} ! -name '~$*' ! -name '.~lock.*#' ! -name '*.tmp' ! -name '*.part' -print -quit 2>/dev/null)" ] && SRC_EMPTY=0
        done
    fi
    # (skipped, or not there at the place its container path stands for: the snapshot is made without it, and the old ones hold
    # its last good copy)
    if [ "$REAL" != 1 ]; then for S in "${{KNOWN[@]}}"; do [ -e "$S" ] || GONE+=("$S"); done; fi
    AWAY=("${{GONE[@]}}"); MEANT=()
    # (empty now, with files at an earlier run, while others still have theirs: a drive that isn't mounted looks just like that)
    HADNOTE=""
    if [ "$SRC_EMPTY" != 1 ]; then for S in "${{KNOWN[@]}}"; do
        [ -d "$S" ] && [ ! -L "${{S%/}}" ] || continue      # (a link by now: said above)
        HN=$(bm_had "$S")
        if bm_files_in "$S"; then {{ echo "$BM_T0" > "$HN" && touch -d "@$BM_T0" "$HN"; }} 2>/dev/null
        elif [ -e "$HN" ]; then GONE+=("$S (empty now, it had files before)"); AWAY+=("$S"); HADNOTE="$HADNOTE $HN"
        else MEANT+=("$S"); fi      # (its note was taken away: meant to be empty)
    done; fi
    # (away or empty: since when is noted, for this destination. Back: is a file missing that the snapshot from before holds? Then
    # that one is marked to be kept for 30 days — the newest ones are all without it, and this very clean-up would remove it)
    BM_CLOCK=0; bm_clock_steady "{BR_CACHE_DIR}/.clock-{jobhash}" || BM_CLOCK=$?
    BACK_HOLD=0; BM_RF=("${{FLAGS[@]}}"); BM_HOSTF=(--host "$HOST")
    SINCE_F=$(since_file); HELD_F="${{SINCE_F/hold-since/held}}"; AWAY_HOLD=0
    [ "$SRC_EMPTY" = 1 ] && AWAY+=("${{EMPTYCHK[@]}}")
    # (the plan's own choice, in ⚙️ Advanced, is about folders that are away or empty. One that leads elsewhere, or a single file: always held)
    [ $(( ${{#AWAY[@]}} + ${{#LINKAWAY[@]}} )) -gt 0 ] && AWAY_HOLD=1
    if [ ${{#KEEP[@]}} -eq 0 ] || [ -z "$FIRST_TAG" ]; then rm -f -- "$SINCE_F"      # (nothing is ever thinned)
    else
        for S in "${{AWAY[@]}}" "${{LINKAWAY[@]}}"; do bm_since_add "$SINCE_F" "$(bm_had_time "$S")" "$S"; done
        [ ${{#LINKAWAY[@]}} -eq 0 ] && bm_away_over "$SINCE_F" "${{AWAY[@]}}" && AWAY_HOLD=0
    fi
    if [ $AWAY_HOLD = 0 ] && [ -f "$SINCE_F" ]; then
        BACKF=(); for S in "${{KNOWN[@]}}" "${{PATHS[@]}}"; do bm_one_of "$S" "${{MEANT[@]}}" "${{AWAY[@]}}" || BACKF+=("$S"); done
        BLINES=$(bm_since_lines "$SINCE_F" "${{BACKF[@]}}")
        if [ -n "$BLINES" ]; then
            BM_BACK_ALL=""; [ "$REAL" = 1 ] || BM_BACK_ALL=1
            bm_back_hold "$FIRST_TAG" 30 <<<"$BLINES"; BACK_HOLD=$?
        fi
        if [ $BACK_HOLD = 2 ]; then
            echo "      ⚠️ a folder that was away or empty is back, and the snapshot from before couldn't be looked at or marked to keep: old snapshots were NOT thinned, the next run tries again" | tee -a "$RES"; RES_RC=3
        else      # (compared: forgotten, but not a folder that's still away)
            BLINES=""; [ ${{#AWAY[@]}} -gt 0 ] && BLINES=$(bm_since_lines "$SINCE_F" "${{AWAY[@]}}")
            if [ -n "$BLINES" ]; then printf '%s\n' "$BLINES" > "$SINCE_F"; else rm -f -- "$SINCE_F"; fi
        fi
        if [ $BACK_HOLD = 1 ]; then
            : > "$HELD_F"
            echo "      ⚠️ a folder that was away or empty is back, but $([ "$BACK_N" -gt 0 ] && echo "$BACK_N file(s) from before are missing" || echo "it couldn't be compared with the snapshot from before"). That snapshot ($BACK_IDS) is kept for 30 days; get files back from it while it's there" | tee -a "$RES"; RES_RC=3
        fi
    fi
    if [ -f "$HELD_F" ]; then      # (kept long enough: cleaned up like the others again)
        read -r HN HL <<<"$(bm_release_held "$FIRST_TAG" due)"
        [ "${{HL:-1}}" = 0 ] && rm -f -- "$HELD_F"
        [ "${{HN:-0}}" -gt 0 ] && echo "    $HN snapshot(s) kept since files went missing are cleaned up like the others again"
    fi
    if [ ${{#LINKSAY[@]}} -gt 0 ]; then
        {{ printf '      🔗 %s\\n' "${{LINKSAY[@]}}"; echo "      Old snapshots were NOT thinned: they may hold files that aren't backed up now"; }} | tee -a "$RES"; RES_RC=3
    fi
    THIN="Old snapshots were NOT thinned: they hold its last good copy"
    [ $AWAY_HOLD = 1 ] || THIN="Old snapshots are cleaned up all the same (this plan's own choice, in ⚙️ Advanced), so after a while none holds its files"
    if [ ${{#GONE[@]}} -gt 0 ]; then
        echo "      📂 not there, so skipped: ${{GONE[*]}} - the rest was backed up. $THIN${{HADNOTE:+. Meant to be empty? Then run: sudo rm$HADNOTE}}" | tee -a "$RES"; RES_RC=3
    elif [ "$SRC_EMPTY" = 1 ] && [ $AWAY_HOLD = 0 ]; then
        echo "      ⚠️ its folders hold no files (deleted by mistake?). $THIN" >> "$RES"; RES_RC=3
    elif [ "$SRC_EMPTY" = 1 ]; then
        echo "      ⚠️ its folders hold no files - old snapshots were NOT thinned this run (deleted by mistake?)" >> "$RES"; RES_RC=3
    fi
    if [ $AWAY_HOLD = 1 ]; then
        echo "Retention: not this run (see above)."
    elif [ "$BACK_HOLD" != 0 ]; then
        echo "Retention: not this run (see above)."
    elif [ ${{#KEEP[@]}} -gt 0 ] && [ -n "$FIRST_TAG" ]; then
        echo "--- retention: ${{KEEP[*]}} ---"
        ODD=$(restic "${{FLAGS[@]}}" --no-lock snapshots --json --host "$HOST" --tag "$FIRST_TAG" 2>/dev/null | bm_clock_odd)
        if [ -n "$ODD" ]; then
            echo "      🕰 snapshot ${{ODD%% *}} is dated ${{ODD#* }}, later than now ($(date '+%Y-%m-%d %H:%M')): old snapshots were NOT thinned (cleaning up by date would delete the wrong ones). Is this computer's clock right? If it is, remove just that one: restic forget ${{ODD%% *}} - or wait until that date has passed" >> "$RES"; RES_RC=3
        elif ! restic "${{FLAGS[@]}}" forget --host "$HOST" --tag "$FIRST_TAG" --group-by '' "${{KEEP[@]}}"; then
            echo "      ⚠️ retention (removing old snapshots) failed" >> "$RES"; RES_RC=3
        fi
    else
        echo "Retention: keep everything (as in Backrest)."
    fi
    # (once a week per destination, whenever the plan runs — not only on Sundays: a plan that never runs on a
    # Sunday would never free space, and its repository would grow until the disk is full)
    # (the job's own marker — two jobs of one plan id (two Backrest configs) never share it: each prunes its own)
    PRUNED="{BR_CACHE_DIR}/.pruned-{hashlib.sha256((str(job['name']) + '|' + str(job.get('plan_id') or '')).encode()).hexdigest()[:12]}-$BM_D"
    if [ "$PRUNE_WEEKLY" = 1 ] && [ -z "$(find "$PRUNED" -mmin -10080 2>/dev/null)" ]; then
        echo "--- weekly prune ---"
        if restic "${{FLAGS[@]}}" prune --max-unused "$MAXUNUSED%"; then
            mkdir -p "{BR_CACHE_DIR}" && touch "$PRUNED"
        else
            echo "      ⚠️ weekly prune failed" >> "$RES"; RES_RC=3
        fi
    fi
    exit $RES_RC
  )
  DRC=$?
  # (any other ending is a failure too: a destination stopped part-way — the stuck-job watchdog, a refused folder —
  # must never pass for a success)
  case $DRC in 0) ;; 3) WARNED=1 ;; 4) OFF=$((OFF + 1)) ;; 1) FAILED=$((FAILED + 1)) ;;
      *) FAILED=$((FAILED + 1)); echo "❌ destination $((BM_D + 1)): stopped before it finished (exit $DRC)" >> "$RES" ;; esac
done{view_end}
[ -n "${{BM_PRESTEP_WARN:-}}" ] && {{ echo "⚠️ $BM_PRESTEP_WARN" >> "$RES"; WARNED=1; }}   # (the end isn't ✅)
ALL=$(cat "$RES")
SKIPF=""
if [ -z "$DRY" ] && [ $FAILED -lt $NDEST ]; then   # 📄 what wasn't backed up, and why (paths as the plan sees them)
    if [ -s "$RESD/skipped.log" ] && bm_skip_report {q(str(BR_SKIPPED_DIR))} {q("backrest-" + job["name"])} \
            {q("Backrest plan '" + str(job.get("plan_id") or job["name"]) + "' (paths as the plan sees them)")} "$RESD/skipped.log"; then
        SKIPF="$BM_SKIP_FILE"
        echo "$BM_SKIP_N item(s) were not backed up - the list, and why: $SKIPF"
        ALL="$ALL"$'\n'"📄 $BM_SKIP_N item(s) not backed up - the full list and why is attached"
    elif [ $WARNED = 0 ]; then
        bm_skip_clear {q(str(BR_SKIPPED_DIR))} {q("backrest-" + job["name"])}
        rm -f -- "$BM_OUTBOX"/{q("backrest-" + job["name"])}--20[0-9][0-9]-*.txt 2>/dev/null
    fi
fi
rm -rf -- "$RESD"
if [ -n "$DRY" ]; then   # (a dry run sends no alert, but never ends well when a repository couldn't be opened)
    [ $FAILED -gt 0 ] && {{ echo "!!! $FAILED of $NDEST destination(s) failed the dry run"; exit 1; }}
    exit 0
fi
NEXT=$(bm_next "$ALL"); [ -z "$NEXT" ] || ALL="$ALL"$'\n\n'"$NEXT"
if [ $FAILED -gt 0 ]; then
    echo "!!! $FAILED of $NDEST destination(s) failed"
    if [ "$NDEST" -gt 1 ]; then T="❌ Backup failed for $FAILED of $NDEST destinations"; else T="❌ Backup failed"; fi
    notify "$T" 15158332 "$ALL"
    exit 1
fi
if [ "$OFF" -ge "$NDEST" ]; then   # (nothing was backed up: never a ✅ — nor a check-in that says it worked)
    echo "!!! every destination is switched off - nothing was backed up"
    notify "❌ Nothing backed up - every destination is switched off" 15158332 "$ALL"
    exit 1
fi
if [ "$NDEST" -gt 1 ]; then N=" ($NDEST destinations)"; else N=""; fi
if [ $WARNED = 1 ]; then
    notify "⚠️ Backup finished with warnings$N" 15105570 "$ALL" "$SKIPF"
else
    notify "✅ Backup completed$N" 3066993 "$ALL"
fi
echo "=== done $(date) ==="
"""


def br_remove_side_units(plan: dict) -> None:
    """A plan merged into another one: its own check and drill timers go (the merged plan's check and drill cover
    every destination now; its drill would only fail — that name isn't a plan of its own any more)."""
    for b in (check_unit_base("backrest", plan), drill_unit_base("backrest", plan)):
        if not any(Path(f"/etc/systemd/system/{b}.{x}").exists() for x in ("timer", "service")):
            continue
        root_systemctl("disable", "--now", f"{b}.timer")
        subprocess.run(["sudo", "-n", "rm", "-f", f"/etc/systemd/system/{b}.timer", f"/etc/systemd/system/{b}.service",
                        str(ROOT_LIB_DIR / f"{b}.sh"), str(ROOT_LIB_DIR / f"{b}.py")], capture_output=True)


def root_may_read(path: str) -> bool:
    """May root use this file directly (at every run), not a copy of its own made when the job is saved? The owner's
    strict rule (round 6): only a file that IS there, reached through no link at all, in folders that are root's alone
    all the way up to / — as ROOT sees it (what your user can't look into is asked of root). Anything else — a link on
    the way, a missing file, no sudo at hand — means root's own copy."""
    p = os.path.abspath(str(path))
    if p.startswith(str(BR_SECRET_DIR).rstrip("/") + "/"):
        return True                                   # (root's own copies)
    homes = {str(HOME).rstrip("/"), "/home", "/var/home"}
    if any(p == h or p.startswith(h + "/") for h in homes):
        return False
    try:
        st = os.lstat(path)
        return os.path.realpath(p) == p and stat.S_ISREG(st.st_mode) and st.st_uid == 0 and \
            not st.st_mode & 0o022 and root_safe_dir(str(Path(p).parent))
    except PermissionError:
        pass
    except OSError:   # not there: root would read whatever appears there later — a copy (or none) instead
        return False
    r = subprocess.run(["sudo", "-n", "realpath", "-e", "--", p], capture_output=True, text=True)
    if r.returncode != 0 or r.stdout.strip() != p:   # (not there, a link on the way, or no sudo: a copy)
        return False
    s = subprocess.run(["sudo", "-n", "stat", "-c", "%u %a %F", "--", p], capture_output=True, text=True).stdout.split(None, 2)
    return len(s) == 3 and s[0] == "0" and not int(s[1], 8) & 0o022 and s[2].strip() == "regular file" and \
        root_safe_dir_as_root(str(Path(p).parent))


def br_rclone_conf(d: dict) -> str:
    """The rclone config a root-run plan destination uses: a file your user (or anyone but root) can change is used
    through root's own copy, made when the plan is installed — never directly (an sftp remote's `ssh =` line in a file
    you can edit would run as root)."""
    rc = d.get("rclone_conf", "")
    if rc and not root_may_read(rc):
        return str(BR_SECRET_DIR / f"{d['name']}.rclone.conf")
    return rc


def br_repo_file(d: dict) -> str:
    """Root's private copy of a repository address that has a login in it (rest:https://user:pw@host/…), so commands
    can name the file (RESTIC_REPOSITORY_FILE) instead of putting the password on their command line. "" = none."""
    uri = d.get("uri", "")
    return str(BR_SECRET_DIR / f"{d['name']}.repo") if _no_login(uri) != uri else ""


def br_repo_bash(d: dict) -> str:
    """A destination's address for a root script: one with a login in it is read from root's private copy when the
    script runs (the script itself never holds the password — copies of it end up in places like file history)."""
    return f'"$(cat {shlex.quote(br_repo_file(d))})"' if br_repo_file(d) else shlex.quote(d["uri"])


def read_bytes_maybe_root(path: str) -> bytes | None:
    """A file's bytes — through sudo when your user can't read it (root's own, /root/…). None = couldn't. Every read of
    a file root keeps goes through here (review of 2026-12-15: reads as your user failed quietly)."""
    try:
        return Path(path).read_bytes()
    except PermissionError:
        r = subprocess.run(["sudo", "-n", "cat", "--", path], capture_output=True)
        return r.stdout if r.returncode == 0 else None
    except OSError:
        return None


def br_root_copies(job: dict) -> tuple[list[tuple[bytes | None, Path]], str]:
    """(the files root keeps for a plan's destinations: its copies of rclone configs and login addresses; why they can't go to root, or
    ""). A source that couldn't be read comes back as (None, root's copy) — never quietly left out (br_ensure_root_files keeps a copy
    root already has, or says so). Each config is read ONCE: looked at in one read and copied in another, it could be swapped in between."""
    out: list[tuple[bytes | None, Path]] = []
    for d in br_dests(job):
        rc = d.get("rclone_conf", "")
        if rc and br_rclone_conf(d) != rc:
            data = read_bytes_maybe_root(rc)
            if data is None:
                out.append((None, Path(br_rclone_conf(d))))
            else:
                why = root_conf_problem(data, str((d.get("env") or {}).get("RCLONE_CONFIG_PASS", ""))) if data else None
                if why:      # (a config that would make root run a program: never installed — an old copy neither)
                    return [], f"{rc} can't go to root as it is: {why}"
                conf, extra = root_rclone_conf_copy(data, BR_SECRET_DIR, f"{d['name']}.rclone")
                out += extra + [(conf, Path(br_rclone_conf(d)))]   # (key files first, then the config naming them)
        if br_repo_file(d):
            out.append((d["uri"].encode() + b"\n", Path(br_repo_file(d))))
    return out, ""


def br_ensure_root_files(job: dict, refresh: bool = False) -> tuple[bool, str]:
    """Make root's copies (all of them with refresh, else the missing ones: a plan installed by an older version).
    Needs cached sudo."""
    copies, why = br_root_copies(job)      # (all of them looked at before the first one is written)
    if why:
        return False, why
    ok, err = rclone_agreed_save()
    if not ok:
        return False, f"couldn't note which rclone settings you allowed: {err}"
    for data, dest in copies:
        have = subprocess.run(["sudo", "-n", "test", "-f", str(dest)], capture_output=True).returncode == 0
        if data is None:   # (its source is gone or can't be read: the copy root has stays; none at all → said)
            if have:
                continue
            return False, f"Couldn't make root's own copy {dest.name}: the file it's copied from can't be read"
        if not refresh and have:
            continue
        subprocess.run(["sudo", "-n", "install", "-d", "-m", "700", str(dest.parent)], capture_output=True)
        ok, err = _sudo_install_bytes(data, dest, 0o600)
        if not ok:
            return False, f"Couldn't give root its own copy ({dest.name}): {err}"
    return True, ""


def root_realpath(p: str) -> str:
    """Where a path really leads — as ROOT sees it (root checks it at every run: a folder under one you can't enter
    resolves differently for you); your own view when sudo isn't at hand right now."""
    rc, out = _run_quiet(["sudo", "-n", "realpath", "-m", "--", p], timeout=10)
    out = (out or "").strip().splitlines()
    return out[-1] if rc == 0 and out and out[-1].startswith("/") else os.path.realpath(p)


def br_places(job: dict, single: bool = False) -> dict[str, str]:
    """Each folder the plan reads → where it really is now (what root checks at every run). single: just this
    destination, not the plans merged into it."""
    out = {}
    for d in ([job] if single else br_dests(job)):
        for h in [m["host"] for m in d.get("maps") or []] + (br_live_paths(d) if d.get("real_paths") else []):
            out[h] = root_realpath(h)
        if not d.get("maps") and not d.get("real_paths"):   # (Backrest ran here: only a link is read somewhere else)
            out.update({p: root_realpath(p) for p in d.get("paths") or [] if p.startswith("/") and br_given(p) != p})
    return out


def br_places_comment(job: dict) -> str:
    return "\n".join(f"# bm-place: {h} -> {r}" for h, r in sorted(br_places(job).items())) or "# bm-place: (none)"


def br_links_seen(d: dict) -> dict[str, dict]:
    """One destination's folders that are reached through a link: where each leads, for the restore script on a computer where
    the link isn't there. name: what the folder is called in the snapshots (at Backrest's container paths: the mapping says it).
    mount: the disk it's on ("": not known). links: the links on the way, each with where it leads, in the order to make them.
    was: what it was called before it led here (the snapshots made until then hold it under that name)."""
    real, maps = bool(d.get("real_paths")), d.get("maps") or []
    names = {h.rstrip("/") or "/": x for h, x in br_reads(d)[2].items()} if real else {}
    if real:
        folders = br_live_paths(d) + [m["host"] for m in br_mapped_inside(d)]
    else:
        folders = [m["host"] for m in maps] or list(d.get("paths") or [])
    old, out = d.get("links_seen") or {}, {}
    for h in dict.fromkeys(x.rstrip("/") or "/" for x in folders if x.startswith("/")):
        r, before = root_realpath(h), old.get(h) or {}
        if r == "/" or (r == h and not before):
            continue
        if r == h and not os.path.lexists(h):      # (the link isn't there right now - gone, or on a disk that's away: what was seen holds)
            out[h] = before
            continue
        links, at = [], ""
        for part in h.strip("/").split("/"):
            to = root_realpath(f"{at}/{part}")
            if to != f"{at}/{part}":
                links.append([f"{at}/{part}", to])
            at = to.rstrip("/")
        mount = _mount_of(r)[1]
        if mount == "/":      # (an empty folder: the bare place of a disk that isn't connected now looks just like that)
            try:
                mount = "/" if os.listdir(r) else ""
            except PermissionError:
                pass
            except OSError:
                mount = ""
        if before.get("real") == r and before.get("mount") and len(before["mount"]) > len(mount):
            mount = before["mount"]      # (its disk is away: what was seen when it was there holds)
        out[h] = {"real": r, "mount": mount, "links": links}
        if not maps or real:
            out[h]["name"] = now = names.get(h) or (h if real else br_given(h, r))
            past = [x for x in dict.fromkeys([before.get("name"), *(before.get("was") or [])]) if x and x != now]
            if past:
                out[h]["was"] = past[:5]
    return out


def br_note_links(job: dict) -> None:
    """Written down in the plan's settings (so in every config backup) whenever its script is written. The name's ending keeps
    it out of the Activity Log: nobody changed a setting."""
    for d in br_dests(job):
        d["links_seen"] = br_links_seen(d)
        if not d["links_seen"]:
            del d["links_seen"]


def br_recorded_places(job: dict) -> dict[str, str]:
    """Where each folder of a plan led when it was last saved, from root's own script ({} when it can't be read or recorded none)."""
    rc, old = _run_quiet(["sudo", "-n", "cat", str(ROOT_LIB_DIR / f"{br_unit_base(job)}.sh")], timeout=15)
    return dict(re.findall(r"^# bm-place: (.+?) -> (.+)$", old, re.M)) if rc == 0 else {}


def links_on_the_way(path: str, top: str = "") -> list[str]:
    """Links in this path (below top, when given) that stand where others than root could have put them."""
    out, p = [], os.path.normpath("/" + str(path).lstrip("/"))      # (normpath leaves two slashes in front as they are)
    while p != "/" and p != top.rstrip("/"):
        if os.path.islink(p) and not root_safe_dir(os.path.dirname(p)):
            out.append(f"{p} is a link to {os.path.realpath(p)}")
        p = os.path.dirname(p)
    return out[::-1]


def br_place_changes(job: dict) -> list[str]:
    """Folders whose real place differs from what the plan's installed script recorded (a folder you moved — or one
    swapped for a link by something running as you). Read from root's copy; [] when it can't be read or recorded none."""
    was = br_recorded_places(job)
    now = br_places(job)
    out = [f"{h}: was {was[h]}, now {r}" for h, r in sorted(now.items()) if h in was and was[h] != r]
    # (nothing recorded yet — a script from before 2026.12.10.220: the place found now becomes the record; one leading
    # into the system's folders, another person's home, or that root sees elsewhere than you, is shown first)
    for h, r in sorted(now.items()):
        if h not in was and place_first_record_problem(h, r):
            out.append(place_first_record_problem(h, r))
    return out


def install_br_job(job: dict, password: str | None) -> tuple[bool, str]:
    """Root files: secrets (0600), script, service, timer — and the drill script, which has the plan's destinations
    written into it. Needs cached sudo."""
    BR_WROTE.discard(job["name"])
    changed = br_place_changes(job)
    if changed and not job.pop("_places_ok", False):
        # (root would back up whatever is there now: never recorded without you looking first)
        return False, ("Not rewritten: these folders now lead somewhere else than when the plan was last saved —\n  "
                       + "\n  ".join(changed) + "\nIf you moved them, open the plan (✏️ Edit) and save it: you'll be "
                       "asked to confirm. If you didn't, something may have swapped them for links: look before saving.")
    job.pop("_places_ok", None)
    ok, msg = _install_br_job(job, password)
    if ok:
        oko, err = install_outbox()   # its messages are sent on by your backupmanager (📮 outbox)
        if not oko:
            msg += f"\n⚠️ Alerts from it can't be sent on yet: {err}"
    if ok and job.get("drill"):
        install_drill_timer("backrest", job)
    return ok, msg


# what a Backrest plan's flags / environment may not carry into a root job: options that run a program or read a file
# of yours (your settings file is yours — anything running as you could put them there, and root would follow)
BR_FLAG_DENY_RE = re.compile(r"(\.(program|command|args)\b|--password-command|--stdin-from-command)", re.I)
# options that read a file: fine from a place of root's (/etc, /srv…), not from a home folder
BR_FILE_FLAG_RE = re.compile(r"^--?(files-from[a-z-]*|exclude-file|iexclude-file|password-file|repository-file|"
                             r"tls-client-cert|cacert)(=|$)|^-(p)(=|$)", re.I)
BR_ENV_DENY_RE = re.compile(r"^(PATH|IFS|HOME|ENV|BASH_ENV|BASH_FUNC_.*|SHELLOPTS|BASHOPTS|PS4|PROMPT_COMMAND|"
                            r"LD_[A-Z_]*|PYTHON[A-Z_]*|GCONV_PATH|SSH_ASKPASS|SSH_SK_HELPER|SSH_SK_PROVIDER|GIT_[A-Z_]*|RCLONE_CONFIG|RCLONE_METADATA_MAPPER|"
                            r"RCLONE_PLUGIN_PATH|GOOGLE_EXTERNAL_ACCOUNT_ALLOW_EXECUTABLES|"
                            r"RCLONE_[A-Z0-9_]*SSH[A-Z0-9_]*|RCLONE_[A-Z0-9_]*ARGS|"
                            r"[A-Z0-9_]*_(COMMAND|PROGRAM|CMD))$")
# (settings files ssh's libraries read, which can name code to load: only ones root alone can change)
BR_ENV_LIB_RE = re.compile(r"^(OPENSSL_CONF|OPENSSL_CONF_INCLUDE|OPENSSL_MODULES|OPENSSL_ENGINES|KRB5_CONFIG)$")
# The plan script's own variables (its restic options, where it appends its report…): a plan's saved settings never
# set them — left out of root's copy of those settings, with a note. Never a refusal: a plan imported by an old
# release with such a name must keep being written (review of 2026-12-15).
BR_ENV_SKIP_RE = re.compile(r"^(BM_[A-Z0-9_]*|ADDED|BFLAGS|BUSY|D|DLOG|DONE|DRY|DS|EXCL|FAILED|FIRST_TAG|FLAGS|HOST|INSIDE|KEEP|KNOWN|LINKAWAY|LINKS|LINKSAY|LINKTIP|NAMED|"
                            r"L0|LOG|LOG_DIR|MAXUNUSED|NDEST|NETX|OFF|ON|PATHS|PLAN|PRC|PRUNE_WEEKLY|RC|REAL|RES|RESD|RES_RC|RL|RUN_LOG|"
                            r"SAVED|SNAP|TAGS|UNREAD|VIEWRUN|WARNED|WHERE)$")


# ssh options that can't start a program or read a file of yours: a key in root's own places, a port, keep-alive. Only for what's
# started here by hand (browse, restore): refusing them left an old imported plan without its login (the restore script has the same line)
SFTP_ARGS_OK_RE = re.compile(r"^(-o|--option=)?sftp\.args=(\s*(-i\s*/(root|etc)/(?!\S*\.\.)[\w./-]+|-p\s*\d+|-[46Cq]|-o\s*(ServerAlive(Interval|CountMax)|ConnectTimeout|Port)[ =]\d+|-o\s*(IdentitiesOnly|BatchMode)[ =]yes)(?=\s|$))*\s*$")


def br_flags_problem(plans: list[dict], by_hand: bool = False) -> str | None:
    home_re = re.compile(r"^(~|/home/|/root/|" + re.escape(str(Path.home()).rstrip("/")) + "/)")
    for d in plans:
        fls = list(d.get("repo_flags") or []) + list(d.get("flags") or [])
        fls = fls if by_hand else br_split_flags(fls)      # (word by word, as run: by hand they come split already)
        for i, fl in enumerate(fls):
            if by_hand and SFTP_ARGS_OK_RE.match(fl):
                continue
            if BR_FLAG_DENY_RE.search(fl):
                return f"the option {fl[:60]!r} would make root run a program"
            fl = "-p=" + fl[2:] if re.match(r"-p[^=]", fl) else fl        # (-p/a/file)
            m = BR_FILE_FLAG_RE.match(fl)
            if m:
                path = fl.split("=", 1)[1] if "=" in fl else (fls[i + 1] if i + 1 < len(fls) else "")
                if not path.startswith("/") or home_re.match(path):
                    return f"the option {fl[:60]!r} would make root read a file in a home folder"
        why, asks = root_env_check(d.get("env") or {})
        if why or asks:
            return why or root_asks_text(asks)
        for k, v in (d.get("env") or {}).items():
            if str(k).startswith("RCLONE_CONFIG_"):      # (looked at just above)
                continue
            if BR_ENV_DENY_RE.match(str(k)):
                return f"the environment setting {k!r} would change what root runs or reads"
            if BR_ENV_LIB_RE.match(str(k)) and v and not all(
                    x.startswith("/") and (root_may_read(x) or os.path.isdir(x) and root_safe_dir(x)) for x in str(v).split(":")):
                return f"the environment setting {k!r} points to {v}, which isn't root's alone and can name code for root to load"
            # (a file of settings can name a program to run — AWS's credential_process: only one root alone can change. A path without
            # its first / is found all the same: root's jobs start in /)
            if re.fullmatch(r"(AWS|RCLONE|B2|AZURE|GOOGLE|OS)_[A-Z0-9_]*(FILE|CREDENTIALS)", str(k)) and \
                    ("/" in str(v) or str(v).startswith("~")) and not str(v).lstrip().startswith("{") and not root_may_read(os.path.expanduser(str(v))):
                return f"the environment setting {k!r} points to {v}, a file that isn't root's alone"
    return None


def root_restic_problem(flags: list | None, repo: str = "", env: dict | None = None) -> str | None:
    """THE gate for a restic command root runs outside a plan's own files (browse, restore, repair, unlock, key change, sizes, drills
    started here…): why its options, address or environment (env: only where root is given it straight from your settings) may not go to
    root. None: they may. Asked in restic_ctx_cmd and restic_env_run, so no page can go round it. Only what can make root run or read
    something of yours — a plan's odd name or folder names never stop anyone from getting files back."""
    env = {k: v for k, v in (env or {}).items() if k != "RCLONE_CONFIG" and not (k == "RESTIC_PASSWORD_COMMAND" and not v)}
    bad = br_flags_problem([{"repo_flags": list(flags or []), "env": env}], by_hand=True) or root_address_problem(repo)
    return bad and (f"not run as root: {bad}. It's in the plan's saved settings ({STATE_FILE}): take it out there, or import the plan "
                    "again (🔁 Migrate from Backrest)")


def br_env_after_bash(d: dict, indent: str = "    ") -> str:
    """Bash for right after a migrated plan's saved settings (.env) were loaded: they never decide the password, the
    repository or root's cache, and nothing in them may point into a person's home folder (root never reads there).
    Shared by the backup script and the scheduled check. "Home folders": /home, /root, and every real account's
    (uid 1000 and up — /var/home on some systems); system accounts' folders (/var/backups, /var/www…) are not."""
    q = shlex.quote
    secret = BR_SECRET_DIR / d["name"]
    lines = [
        "unset RESTIC_PASSWORD RESTIC_PASSWORD_COMMAND RESTIC_PASSWORD_FILE RESTIC_REPOSITORY_FILE RESTIC_CACHE_DIR",
        # (rclone's settings are root's own: a folder named here could hold one of yours, which names a program to run)
        "unset XDG_CONFIG_HOME XDG_CACHE_HOME",
        'BM_HOMES=$(command -v getent >/dev/null 2>&1 && getent passwd | awk -F: \'$3 >= 1000 && $3 < 65534 {print $6}\')',
        "for BM_V in ${BM_ENV_SET:-}; do",
        '    BM_X="${!BM_V:-}"; BM_DROP=""',
        '    case "$BM_X" in "~"*|/home/*|/root/*) BM_DROP=1 ;; esac',
        '    for BM_H in $BM_HOMES; do [[ "$BM_H" == /* && ( "$BM_X" == "$BM_H" || "$BM_X" == "$BM_H"/* ) ]] && BM_DROP=1; done',
        '    [ -n "$BM_DROP" ] && { echo "(left out: $BM_V points into a home folder)"; unset "$BM_V"; }',
        "done",
        f"export RESTIC_REPOSITORY={br_repo_bash(d)}",
        f"export RESTIC_PASSWORD_FILE={q(str(secret) + '.pass')}",
        f"export RESTIC_CACHE_DIR={q(BR_CACHE_DIR)}",
    ]
    return "\n".join(indent + x for x in lines)


def br_split_flags(flags) -> list[str]:
    """Backrest reads each flag entry the way a shell would ("--compression max" is two words) — passed as one word,
    restic refused it and every run failed. An entry that can't be split (a stray quote) stays as it was."""
    out: list[str] = []
    for f in flags or []:
        try:
            out += shlex.split(str(f))
        except ValueError:
            out.append(str(f))
    return out


def br_forget_tag(d: dict) -> str:
    """What this plan's retention (and listing) selects: its plan:<id> tag AND its created-by:<instance> one — the
    way Backrest itself does. Several computers' Backrest share the hostname "backrest" (its own example setup) and
    can share a repository: by plan tag and host alone, one computer's retention deleted the others' snapshots.
    restic reads "a,b" in one --tag as both."""
    plan = br_plan_tag(d)
    by = next((t for t in d.get("tags") or [] if str(t).startswith("created-by:")), "")
    return f"{plan},{by}" if plan and by and "," not in plan + by else plan


def br_plan_tag(d: dict) -> str:
    """The tag that marks a migrated Backrest plan's own snapshots: its "plan:<id>" one (Backrest also tags them
    "created-by:<instance>", shared by all its plans — filtering by that one would thin every plan as one)."""
    tags = list(d.get("tags") or [])
    return next((t for t in tags if t.startswith("plan:")), tags[0] if tags else "")


def br_plan_problem(job: dict) -> str | None:
    """Why root's files for this plan may not be written (None: they may). ONE check for everything root gets from a
    plan — its script, its check, its restore drill and its steps: a plan refused for an option that runs a program
    still got its check and drill with that same option."""
    # (root's files are named after it, and its script is written from it: a name with ../ or a line break would
    # write elsewhere or add lines — your settings file is yours, anything running as you could change it)
    plans = [job] + list(job.get("merged_plans") or [])
    for d in plans:
        if not SAFE_ID_RE.fullmatch(str(d.get("name") or d.get("plan_id") or "")) or \
                not SAFE_ID_RE.fullmatch(str(d.get("plan_id", ""))):
            return (f"Backrest plan {d.get('name')!r} not written: its name / plan id can only have letters, "
                    "digits and . _ -")
    bad = root_job_problem(job) or br_flags_problem(plans) or next((f"the environment name {k!r} isn't a plain variable name"
                                         for d in plans for k in (d.get("env") or {})
                                         if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", str(k))), None) \
        or next((x for x in (root_address_problem(d.get("uri", "")) for d in plans) if x), None) \
        or root_text_problem(**{f"folder {i + 1}": p for d in plans for i, p in enumerate(d.get("paths") or [])})
    return f"Backrest plan {job.get('name')!r} not written: {bad}." if bad else None


def br_put_back(job: dict, prev: dict | None = None, steps: bool = False, password: str | None = None) -> str:
    """A change to a plan that didn't go through: its settings as they were, and root's files written from them again (steps: its steps
    too; password: the one it had, where the change had brought another). "" when that worked — else what to tell: "nothing was changed" was said while the plan didn't run any more."""
    if prev is not None:
        job.clear()
        job.update(prev)
    wrote = prev is None or job["name"] in BR_WROTE      # (refused before anything was written: the plan runs on as it did, whatever comes now)
    try:
        ok, msg = install_br_job(job, password)
        if ok and steps:
            ok, msg = install_pre_hook("backrest", job)
    except Exception as e:  # noqa: BLE001 — (a full disk, say: whoever puts a plan back has to hear it)
        ok, msg = False, str(e)
    return "" if ok or not wrote else (f"⚠️ '{job.get('plan_id') or job.get('name')}' couldn't be put back as it was ({msg}), so it may not run now. "
                          "Open it with ✏️ Edit and save it.")


def br_runs_again(job: dict, state: dict) -> None:
    """The plan's timer is on again: a convert of it that was cut off is over. What it had written of the new job goes, its timer may be on
    while the job isn't in the list (both backed up), and so does the note (switched off on purpose later, the Doctor said "cut off" again)."""
    name = job.pop("converting", None)
    if not name or name in {str(j.get("name")) for j in state.get("restic_jobs", []) + [x.get("job") or {} for x in state.get("set_aside") or []]}:
        return
    try:
        remove_restic_job_files(name)      # (its password copies stay: what else may use them can't be told from here)
    except Exception:  # noqa: BLE001
        debug_swallowed("br_runs_again")


BR_WROTE: set[str] = set()      # plans whose last install wrote something of root's (it may have failed after that)


def _install_br_job(job: dict, password: str | None) -> tuple[bool, str]:
    bad = br_plan_problem(job)
    return (False, bad) if bad else __install_br_job(job, password)


def __install_br_job(job: dict, password: str | None) -> tuple[bool, str]:
    base = br_unit_base(job)
    secret = BR_SECRET_DIR / job["name"]
    subprocess.run(["sudo", "-n", "install", "-d", "-m", "700", str(BR_SECRET_DIR)], capture_output=True)
    # root's own copies of rclone configs your user can change, and of login addresses (re-copied on every install). First of all:
    # they can be refused, and then nothing of what root runs now may have changed (its settings, a merged plan's own check)
    ok, err = br_ensure_root_files(job, refresh=True)
    if not ok:
        return False, err
    BR_WROTE.add(job["name"])      # (from here on something of root's has changed: a failure is put back)
    close_root_logs()
    for d in job.get("merged_plans") or []:
        br_remove_side_units(d)
    if password is not None:
        _copy, err = keep_password_copy(str(secret) + ".pass", password, True)      # (another repository's, until now: its backups need it)
        if err:
            return False, f"Couldn't store the password: {err}"
        ok, err = _sudo_install_bytes(password.encode(), Path(str(secret) + ".pass"), 0o600)
        if not ok:
            return False, f"Couldn't store the password: {err}"
        BR_WROTE.add(job["name"])
    env_text = "".join(f"{k}={shlex.quote(v)}\n" for k, v in job.get("env", {}).items()
                       if not BR_ENV_SKIP_RE.match(str(k)))
    ok, err = _sudo_install_bytes(env_text.encode(), Path(str(secret) + ".env"), 0o600)
    if not ok:
        return False, f"Couldn't store the environment: {err}"
    script_dest = ROOT_LIB_DIR / f"{base}.sh"
    timer = job.get("schedule", "")
    steps = [(br_script(job), script_dest, "0700"),
             (f"""[Unit]
Description=backupmanager: restic backup of Backrest plan '{job['plan_id']}'
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
Nice=10
IOSchedulingClass=idle
ExecStart=/bin/bash {script_dest}
""", Path(f"/etc/systemd/system/{base}.service"), "0644")]
    if timer:
        steps.append((f"""[Unit]
Description=Schedule for backupmanager Backrest plan '{job['plan_id']}'

[Timer]
OnCalendar={oncal_days_out(timer)}
Persistent=true
RandomizedDelaySec=2m

[Install]
WantedBy=timers.target
""", Path(f"/etc/systemd/system/{base}.timer"), "0644"))
    for content, dest, mode in steps:
        ok, err = _sudo_install_file(content, dest, mode)
        if not ok:
            return False, f"Could not install {dest}: {err}"
    br_note_links(job)
    if not timer:   # (stopped before its file goes: systemd keeps a running timer in memory, on its old schedule)
        root_systemctl("disable", "--now", f"{base}.timer")
        subprocess.run(["sudo", "-n", "rm", "-f", f"/etc/systemd/system/{base}.timer"], capture_output=True)
    subprocess.run(["sudo", "-n", "systemctl", "daemon-reload"], capture_output=True)
    if timer and job.get("timer_enabled", True):
        res = root_systemctl("enable", "--now", f"{base}.timer")
        if res.returncode != 0:
            return False, f"Installed, but the timer didn't start: {(res.stderr or res.stdout).strip()}"
        return True, f"Installed {base} (schedule {timer})."
    if timer:   # timer switched off on purpose: make sure it really is
        res = root_systemctl("disable", "--now", f"{base}.timer")
        if res.returncode != 0:      # (a convert went on, and the plan and the new job both ran)
            return False, f"Installed, but its timer couldn't be switched off: {(res.stderr or res.stdout or '').strip()}"
    return True, f"Installed {base}" + (" (manual runs only)." if not timer else " (timer off).")


# --- DELETED-JOB SAFETY NET: what a removal deletes is copied here first, so it can be put back ---
TRASH_DIR = CONFIG_DIR / "deleted"
TRASH_KINDS = {   # kind → (state list, label, page)
    "mount": ("mounts", "rclone mount", "view-mounts"),
    "sync": ("syncs", "sync job", "view-syncs"),
    "restic": ("restic_jobs", "Restic job", "view-restic"),
    "borg": ("backup_jobs", "Borg job", "view-borg"),
    "kopia": ("backup_jobs", "Kopia job", "view-kopia"),
    "tar": ("backup_jobs", "Tar job", "view-tar"),
    "br": ("backrest_jobs", "Backrest plan", "view-restic"),
    "snapshot": ("snapshot_jobs", "snapshot schedule", "view-zfs-snap"),
    "stack": ("compose_stacks", "compose stack", "view-docker"),
}
_TRASH_STATE: dict = {}     # the app's state, so helpers deep inside removals can read the settings


def _trash_key(kind: str, e: dict) -> str:
    return str(e.get("id") if kind == "sync" else e.get("name"))


def _trash_label(kind: str, e: dict) -> str:
    if kind == "mount":
        return f"{e.get('name')}  ({e.get('remote', '')} → {e.get('mount_point', '')})"
    if kind == "sync":
        return f"{e.get('label') or e.get('id')}  ({e.get('source', '')} → {', '.join(sync_dests(e))[:60]})"
    if kind == "snapshot":
        return f"{e.get('name')}  ({e.get('dataset') or e.get('target') or e.get('path') or ''})"
    if kind == "stack":
        return f"{e.get('name')}  ({e.get('engine', 'docker')}: {e.get('dir', '')})"
    return f"{e.get('name')}  (→ {e.get('repo', '')})"


def _unit_enabled(unit: str, scope: str) -> bool:
    cmd = ["systemctl"] + (["--user"] if scope == "user" else []) + ["is-enabled", unit]
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout.strip() in ("enabled", "linked")
    except Exception:  # noqa: BLE001
        return False


def trash_save(kind: str, entry: dict, files: list, units: list[tuple[str, str]] = ()) -> str:
    """Copy a job's settings and files before they're deleted. Returns a note for the report ('' when off)."""
    def as_root(f: str) -> bool:     # (the copy is yours to read: root never fetches another file for it, nor through a link)
        return roots_place(f, BR_SECRET_DIR, ROOT_LIB_DIR, _LEGACY_ROOT_LIB_DIR, SYSTEMD_SYSTEM_DIR, read=True)
    if not _TRASH_STATE.get("trash_enabled", True):
        return ""
    try:
        TRASH_DIR.mkdir(parents=True, exist_ok=True)
        os.chmod(TRASH_DIR, 0o700)
        d = TRASH_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}-{kind}-{sanitize_slug(_trash_key(kind, entry))[:40]}"
        n = 0
        while d.exists():
            n += 1
            d = d.with_name(d.name.split("~")[0] + f"~{n}")
        (d / "files").mkdir(parents=True)
        saved, missed = [], []
        for i, f in enumerate(dict.fromkeys(str(x) for x in files if x)):
            fp = Path(f)
            try:
                st = fp.stat()
            except PermissionError:   # in a root-only folder (Backrest plans): ask root (cached sudo)
                if not as_root(f):
                    missed.append(f)
                    continue
                r = subprocess.run(["sudo", "-n", "stat", "-c", "%a %u", f], capture_output=True, text=True)
                if r.returncode != 0:
                    continue
                mode, uid = r.stdout.split()
                st = types.SimpleNamespace(st_mode=int(mode, 8), st_uid=int(uid))
            except OSError:
                continue
            try:
                data = fp.read_bytes()
            except PermissionError:
                r = subprocess.run(["sudo", "-n", "cat", f], capture_output=True) if as_root(f) else None
                if not r or r.returncode != 0:
                    missed.append(f)
                    continue
                data = r.stdout
            except OSError:
                missed.append(f)
                continue
            stored = d / "files" / f"{i}-{fp.name}"
            fd = os.open(stored, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            saved.append({"path": f, "stored": stored.name, "mode": st.st_mode & 0o7777, "root": st.st_uid == 0})
        manifest = {"kind": kind, "when": time.time(), "boot_id": _boot_id(), "label": _trash_label(kind, entry),
                    "entry": entry,
                    "files": saved, "missed": missed, "version": APP_VERSION,
                    "units": [{"name": u, "scope": sc, "enabled": _unit_enabled(u, sc)} for u, sc in units]}
        fd = os.open(d / "manifest.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as fh:
            json.dump(manifest, fh, indent=2, default=str)
        # (on the disk before the job's own files go: they hold the only copy of its repository's password)
        fsync_folder(*(d / "files").iterdir(), d / "manifest.json", d / "files", d, TRASH_DIR)
        return "💾 A copy was kept — ↩ Bring Back a Removed Job brings it back." + (
            f" (Couldn't copy {len(missed)} root-only file(s).)" if missed else "")
    except OSError as e:
        return f"⚠️ Couldn't keep a copy: {e.strerror or e}"


def trash_items() -> list[dict]:
    out = []
    if not TRASH_DIR.is_dir():
        return out
    for d in sorted(TRASH_DIR.iterdir(), reverse=True):
        try:
            m = json.loads((d / "manifest.json").read_text())
        except (OSError, ValueError):
            continue
        if not isinstance(m, dict):   # (a damaged entry is skipped — never the whole list and its cleanup)
            continue
        m["dir"] = str(d)
        out.append(m)
    return out


def _boot_id() -> str:
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except OSError:
        return ""


def trash_keep_setting(state: dict) -> str:
    """'30' (days), '0' (until I delete them) or 'N' (until the computer restarts)."""
    k = str(state.get("trash_keep", state.get("trash_days", 30))).strip().upper()
    return k if k == "N" or k.isdecimal() else "30"


ACTIVITY_LOG = CONFIG_DIR / "activity.log"                 # one JSON line per change made with this tool
ACTIVITY_SNAP_DIR = CONFIG_DIR / "activity-snapshots"     # the settings file as it was before each change
ACTIVITY_MAX = 2000
_ACT_SKIP_KEYS = {"repo_sizes", "last_update_check", "last_tool_check", "discovered_sync_units", "plugins_known",
                  "update_skip", "theme"}
_ACT_NOISE = re.compile(r"^(last_|_)|(_at|_ts|_time|_seen|_cache|cache|status|_ok|_checked|_size|_sizes|_count)$")
_ACT_SECRET = re.compile(r"webhook|pass|token|secret|apikey|api_key|private|credential", re.I)
_ACT_AREAS = {"mounts": "Mount", "syncs": "Sync job", "restic_jobs": "Restic job", "backup_jobs": "Backup job",
              "snapshot_jobs": "Snapshot schedule", "cfgbak_jobs": "Config backup", "wg_tunnels": "WireGuard tunnel",
              "backrest_jobs": "Backrest job", "ssh_hosts": "SSH host", "clonezilla_locations": "Clonezilla location"}


URL_SECRET_KEYS = r"(?:token|access_token|api_?key|apikey|key|secret|password|passwd|pass|pwd|auth|sig|signature)"


def _strip_logins(text: str) -> str:
    """scheme://user:password@host → scheme://host, anywhere in a text (also inside rest:https://…); and an address's
    ?token=… (key, secret, password…) → ?token=***."""
    t = re.sub(r"(?i)\b([a-z][a-z0-9+.-]{0,20}://)(?:[^/\s]{1,200}|[^/@\s:]{0,100}:(?!\d{1,5}(?:[\s\x22\x27,;]|$))[^/@\n\x22]{1,200})@", r"\1",
               text or "")   # (a password may hold spaces)
    return re.sub(r"(?i)([?&;]" + URL_SECRET_KEYS + r"=)[^&;#\s]+", r"\1***", t)


def log_activity(area: str, what: str, detail: str = "", links: list[dict] | None = None,
                 merge_secs: int = 0) -> None:
    """Add one line to the activity log. links: [{"type": "trash"|"fw"|"file"|"state", "path": ..., ...}].
    merge_secs: replace the newest line instead of adding one when it says the same thing and is that recent."""
    if SELF_TEST:       # (nothing happened: the self-test only looks)
        return
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        # (one writer at a time — the app and a timer (alerts, outbox) at once lost each other's lines)
        lockf = open(CONFIG_DIR / ".activity.lock", "a")
    except OSError:
        return
    try:
        import fcntl
        fcntl.flock(lockf, fcntl.LOCK_EX)
        lines = ACTIVITY_LOG.read_text().splitlines() if ACTIVITY_LOG.exists() else []
        # a repository address with its login (rest:https://user:pw@…) never goes into the log
        what, detail = _strip_logins(what), _strip_logins(detail)
        rec = {"t": time.time(), "area": area, "what": what, "detail": detail[:4000], "links": links or []}
        if merge_secs and lines:
            try:
                last = json.loads(lines[-1])
                if isinstance(last, dict) and last.get("what") == what and rec["t"] - last.get("t", 0) < merge_secs:
                    rec["links"] = last.get("links") or rec["links"]   # keep the copy from BEFORE the first change
                    lines.pop()
            except ValueError:
                pass
        lines.append(json.dumps(rec, default=str))
        fd, tmp = tempfile.mkstemp(prefix=".activity-", dir=str(CONFIG_DIR))
        with os.fdopen(fd, "w") as fh:
            fh.write("\n".join(lines[-ACTIVITY_MAX:]) + "\n")
        os.replace(tmp, ACTIVITY_LOG)
    except OSError:
        pass
    finally:
        lockf.close()


def activity_items() -> list[dict]:
    out = []
    try:
        for line in ACTIVITY_LOG.read_text().splitlines():
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if isinstance(rec, dict):   # (a damaged line is skipped, never a crash of the Activity page)
                out.append(rec)
    except (OSError, UnicodeDecodeError):
        pass
    return out[::-1]


def _act_ident(e: dict) -> str:
    for k in ("name", "label", "id", "host", "mount_point", "path", "remote", "iface"):
        if e.get(k):
            return str(e[k])
    return json.dumps(e, sort_keys=True, default=str)[:60]


def _act_clean(v):
    if isinstance(v, dict):
        return {k: _act_clean(x) for k, x in v.items() if not _ACT_NOISE.search(str(k))}
    if isinstance(v, list):
        return [_act_clean(x) for x in v]
    return v


_ACT_LOGIN_NAME = re.compile(r"(?:^|_)(?:ID|ACCOUNT|USER|USERNAME|LOGIN|KEY)$", re.I)   # half a login: hidden too


def _act_hide_name(k: str) -> bool:
    """A setting whose value the Activity Log never shows: secrets, and the ID / account / user half of a login
    (AWS_ACCESS_KEY_ID, B2_ACCOUNT_ID…). The region, endpoint and the like stay visible."""
    k = str(k)
    return bool(_ACT_SECRET.search(k) or Redactor.secret_name(k) or
                (k.isupper() and _ACT_LOGIN_NAME.search(k)))


def _act_mask(v):
    """A value with secrets inside it hidden: lists of settings (a plan's cloud login 'env'), logins in addresses."""
    if isinstance(v, dict):
        return {k: ("(hidden)" if _act_hide_name(k) and x not in (None, "") and
                    not (isinstance(x, str) and x.startswith(("/", "~"))) else _act_mask(x)) for k, x in v.items()}
    if isinstance(v, list):
        return [_act_mask(x) for x in v]
    if isinstance(v, str):
        return _strip_logins(v)
    return v


def _act_show(k: str, v) -> str:
    if _ACT_SECRET.search(k) and v and not (isinstance(v, str) and v.startswith(("/", "~"))):
        return "(hidden)"
    v = _act_mask(v)
    s = json.dumps(v, default=str) if not isinstance(v, str) else v
    return s if len(s) <= 160 else s[:157] + "…"


def scrub_activity_log() -> None:
    """Once: hide secrets older versions wrote into the Activity Log's change lines (a plan's cloud keys, logins in
    addresses). Written to a new file and swapped in; lines it can't read are kept as they are. Never raises."""
    done = CONFIG_DIR / "activity.scrubbed-1"
    if done.exists() or not ACTIVITY_LOG.exists():
        return
    pair = re.compile(r'"([A-Za-z0-9_.-]+)": "((?:[^"\\\n]|\\.)*?)(?="|…|$)', re.M)   # (cut off: no closing quote)

    def fix(text: str) -> str:
        text = pair.sub(lambda m: f'"{m.group(1)}": "(hidden)' if _act_hide_name(m.group(1)) and m.group(2)
                        and not m.group(2).startswith(("/", "~")) else m.group(0), text)
        return _strip_logins(text)
    try:
        out = []
        for line in ACTIVITY_LOG.read_text(errors="replace").splitlines():
            try:
                e = json.loads(line)
                e["detail"] = fix(e.get("detail") or "")
                e["what"] = _strip_logins(e.get("what") or "")
                out.append(json.dumps(e))
            except (ValueError, AttributeError, TypeError):
                out.append(line)
        tmp = ACTIVITY_LOG.with_name(ACTIVITY_LOG.name + ".scrub")
        with contextlib.suppress(FileNotFoundError):
            tmp.unlink()
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write("\n".join(out) + ("\n" if out else ""))
        os.replace(tmp, ACTIVITY_LOG)
        done.write_text("1\n")
    except OSError:
        pass


def state_changes(old: dict, new: dict) -> list[dict]:
    """What a settings save changed, in words: one item per job / host / setting added, removed or edited."""
    out = []
    for key in sorted(set(old) | set(new)):
        if key in _ACT_SKIP_KEYS or _ACT_NOISE.search(key):
            continue
        a, b = _act_clean(old.get(key)), _act_clean(new.get(key))
        if a == b:
            continue
        lists = [x for x in (a, b) if x is not None]
        if lists and all(isinstance(x, list) and all(isinstance(e, dict) for e in x) for x in lists):
            area = _ACT_AREAS.get(key, key.replace("_", " "))
            am = {_act_ident(e): e for e in (a or [])}
            bm = {_act_ident(e): e for e in (b or [])}
            for ident in sorted(set(am) | set(bm)):
                ea, eb = am.get(ident), bm.get(ident)
                if ea == eb:
                    continue
                kind = (eb or ea).get("engine")
                label = f"{area} ({kind})" if kind and key == "backup_jobs" else area
                if ea is None:
                    out.append({"area": label, "what": f"{label} '{ident}' added", "key": key, "id": ident,
                                "change": "added", "detail": ""})
                elif eb is None:
                    out.append({"area": label, "what": f"{label} '{ident}' removed", "key": key, "id": ident,
                                "change": "removed", "detail": ""})
                else:
                    fields = sorted(k for k in set(ea) | set(eb) if ea.get(k) != eb.get(k))
                    detail = "\n".join(f"{k}: {_act_show(k, ea.get(k))}  →  {_act_show(k, eb.get(k))}" for k in fields)
                    out.append({"area": label, "what": f"{label} '{ident}' changed ({', '.join(fields)[:80]})",
                                "key": key, "id": ident, "change": "changed", "detail": detail})
        elif isinstance(a, dict) and isinstance(b, dict):
            fields = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))
            detail = "\n".join(f"{k}: {_act_show(k, a.get(k))}  →  {_act_show(k, b.get(k))}" for k in fields)
            name = "Notifications" if key == "notify" else key.replace("_", " ").capitalize()
            out.append({"area": "Settings", "what": f"{name} changed ({', '.join(fields)[:80]})", "key": key,
                        "id": "", "change": "changed", "detail": detail})
        else:
            out.append({"area": "Settings", "what": f"Setting '{key.replace('_', ' ')}' changed", "key": key,
                        "id": "", "change": "changed", "detail": f"{key}: {_act_show(key, a)}  →  {_act_show(key, b)}"})
    return out


def _act_snapshot(old_text: str) -> str:
    try:
        ACTIVITY_SNAP_DIR.mkdir(parents=True, exist_ok=True)
        os.chmod(ACTIVITY_SNAP_DIR, 0o700)
        p = ACTIVITY_SNAP_DIR / f"{time.strftime('%Y-%m-%d_%H%M%S')}-{os.getpid()}-{int(time.time() * 1000) % 1000:03d}.json"
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(old_text)
        olds = sorted(ACTIVITY_SNAP_DIR.glob("*.json"))
        for o in olds[:-200]:
            o.unlink(missing_ok=True)
        return str(p)
    except OSError:
        return ""


def _log_state_changes(old_text: str, new: dict) -> None:
    try:
        old = json.loads(old_text)
    except ValueError:
        return
    changes = state_changes(old, new)
    if not changes:
        return
    snap = _act_snapshot(old_text)
    recent_trash = [m for m in trash_items() if time.time() - m.get("when", 0) < 600]
    for c in changes:
        links = []
        if c["change"] == "removed":
            t = next((m for m in recent_trash if m.get("entry") and _act_ident(_act_clean(m["entry"])) == c["id"]), None)
            if t:
                links.append({"type": "trash", "path": t["dir"]})
        if snap:
            links.append({"type": "state", "path": snap, "key": c["key"], "id": c["id"], "change": c["change"]})
        log_activity(c["area"], c["what"], c["detail"], links, merge_secs=120 if c["change"] == "changed" else 0)


def activity_undo_entry(state: dict, link: dict) -> tuple[bool, str]:
    """Put one job / setting back the way it was in the saved copy (only the settings — the caller rewrites files)."""
    try:
        old = json.loads(Path(link["path"]).read_text())
    except (OSError, ValueError) as e:
        return False, f"The saved copy can't be read: {e}"
    key, ident = link.get("key"), link.get("id")
    if not key:
        return False, "Nothing to put back."
    if not ident:
        if key in old:
            state[key] = old[key]
        else:
            state.pop(key, None)
        return True, f"'{key}' is back to how it was."
    before = next((e for e in old.get(key, []) if isinstance(e, dict) and _act_ident(_act_clean(e)) == ident), None)
    lst = state.setdefault(key, [])
    idx = next((i for i, e in enumerate(lst) if isinstance(e, dict) and _act_ident(_act_clean(e)) == ident), None)
    if before is None:          # it was added by that change: take it out again
        if idx is None:
            return False, f"'{ident}' isn't there any more."
        lst.pop(idx)
        return True, f"'{ident}' removed again (it didn't exist before that change)."
    if idx is None:      # (a removed job: what Removed Jobs would refuse, Undo refuses too)
        kind = {"backrest_jobs": "br", "restic_jobs": "restic"}.get(key) or (before.get("engine") if key == "backup_jobs" else "")
        why = job_back_blocked(kind, before, state) if kind else ""
        if why:
            return False, why
        lst.append(before)
    else:
        lst[idx] = before
    return True, f"'{ident}' is back to how it was before that change."


def undo_take_down(state: dict, key: str, job: dict) -> tuple[bool, str]:
    """↩ Undo of "added": stop what that job runs and take its files away, as its own page does (root's need sudo to be ready).
    (False, why) when it still runs: then its settings must stay too, or it would go on running on no page."""
    root_base = ""
    if key == "restic_jobs":
        remove_restic_job_files(job["name"], job)
    elif key == "backup_jobs":
        remove_backup_job_files(job["engine"], job["name"], job)
    elif key == "syncs":
        ok, left = take_down_sync_job(state, job)
        if not ok:
            return False, "; ".join(left)
    elif key == "pbs_jobs":
        remove_pbs_job(job)
    elif key == "cfgbak_jobs":
        remove_cfgbak_job_units(job)
        left = [x.get("label") or x["id"] for x in cfgbak_linked_syncs(state, job)]
        if left:
            return True, f"Its timer and stored passphrase are removed. The sync made for its archives stays: {', '.join(left)}."
        return True, "Its timer and stored passphrase are removed too. The archives it made stay."
    elif key == "snapshot_jobs":
        root_base = snapshot_unit_base(job)
        ok, msg = remove_snapshot_job(job)
        if not ok:
            return False, msg
    elif key == "backrest_jobs":
        root_base = br_unit_base(job)
        remove_br_job(job)
    elif key == "replications":
        root_base = rep_unit_base(job)
        remove_replication(job)
    else:
        return True, "Only the settings entry is gone: what it set up on this computer, if anything, is still there."
    if root_base and os.path.lexists(SYSTEM_UNIT_DIR / f"{root_base}.timer"):
        return False, f"{root_base}.timer is still there. To stop it: sudo systemctl disable --now {root_base}.timer"
    return True, "Its script and timer are removed too. The backups, snapshots or copies it made stay."


UNDO_ROOT_KEYS = ("snapshot_jobs", "backrest_jobs", "replications")     # (run by root: taking them away needs sudo)


def recovery_sheet(state: dict) -> list[tuple[str, list]]:
    """A disaster-recovery sheet: everything needed to get the data back on a new computer — never any secret."""
    host = socket.gethostname()
    sec: list[tuple[str, list]] = []
    sec.append(("This computer", [
        ("Host name", host), ("System", distro_name()), ("Made", time.strftime("%Y-%m-%d %H:%M")),
        ("backupmanager version", APP_VERSION), ("User", getpass_user()),
        ("Settings folder", str(CONFIG_DIR))]))
    sec.append(("1. Get backupmanager back", [
        "Install git and python3, then:",
        ("cmd", f"git clone https://github.com/{UPDATE_REPO}.git ~/backupmanager && cd ~/backupmanager && "
                "python3 backupmanager.py"),
        "On first start it offers to install the tools it needs (rclone, restic, borg …).",
        "If you made a config backup (🛟 Backups › Config Backup & Restore), restore it first — that brings back "
        "every job, remote and setting in one go. Config backups:"] +
        [f"  • '{j.get('name', '?')}' → " + (", ".join(cfgbak_dest_label(d) for d in j.get("dests") or [] if isinstance(d, dict))
                                           or "(no destination — edit it)") + (" — encrypted: its passphrase isn't on this sheet"
                                                                               if j.get("encrypt") else "")
         for j in state.get("cfgbak_jobs", [])] +
        ([] if state.get("cfgbak_jobs") else ["  • none scheduled — add one, this sheet is the fallback"])))
    remotes = get_rclone_remotes_detailed()
    try:
        wraps = crypt_wrappers()
    except Exception:  # noqa: BLE001
        wraps = {}
    sec.append(("2. Cloud / network remotes (rclone)", [
        "Recreate these with `rclone config` (the passwords / tokens are NOT on this sheet — keep them in your "
        "password manager):"] + [f"  • {r['name']}  ({r['type']}" + (
            f" — encrypts into {wraps[r['name'].rstrip(':')]}; WITHOUT ITS PASSWORD (and salt) THAT DATA IS GONE"
            if r['name'].rstrip(':') in wraps else "") + ")" for r in remotes] +
        ([] if remotes else ["  • none"])))
    pw_note = ("The PASSWORD itself is never printed here. Without it the repository can't be opened — keep a copy "
               "in a password manager or on paper, away from this computer.")
    rows = []
    # (an address with a login in it: shown without — this sheet holds no passwords)
    login = lambda u: " (add your login to the address: user:password@ after the //)" if _no_login(u) != u else ""  # noqa: E731
    for j in state.get("restic_jobs", []):
        reps = restic_repos(j)
        for i, r in enumerate(reps):
            src = reps[0] if i and r.get("mode") == "copy" else r      # (a copy holds repository 1's snapshots)
            rows.append(("restic", j["name"], _no_login(r["repo"]), ", ".join(job_sources(j)),
                         r.get("password_file") or str(RESTIC_SECRETS_DIR / f"{j['name']}.pass"),
                         f"restic -r {shlex.quote(_no_login(r['repo']))} --password-file <file> restore latest --tag "
                         f"{shlex.quote(src.get('tag') or j['name'])} --host {shlex.quote(src.get('host') or host)} "
                         "--target /restore" + login(r["repo"])))
    pairs = [(x, y) for x in state.get("backup_jobs", []) for y in (restic_repos(x) if x.get("repo") else [{}])]
    for j, r in pairs:
        eng = j.get("engine", "borg")
        full = r.get("repo") or j.get("repo") or j.get("dest") or ""
        repo = _no_login(full)
        pf = r.get("password_file") or next((v for k, v in j.items() if "pass" in k and isinstance(v, str) and v.startswith(("/", "~"))), "") \
            or str(RESTIC_SECRETS_DIR / f"{j['name']}.pass")
        cmd = {"borg": f"BORG_PASSCOMMAND='cat <file>' borg extract {shlex.quote(repo)}::<archive>  (borg list first)",
               "kopia": f"kopia repository connect … then: kopia snapshot restore <id> /restore",
               "tar": f"tar -xpf <newest file in {repo}> -C /restore  (decrypt first if it ends in .gpg / .age)"}.get(
                   eng, "")
        rows.append((eng, j["name"], repo, ", ".join(job_sources(j)), pf, cmd + login(full)))
    for j in state.get("backrest_jobs", []):
        for d in br_dests(j):      # a merged plan: every destination
            rows.append(("restic (Backrest, runs as root)", d.get("plan_id") or j.get("plan_id") or j.get("name", "?"),
                         _no_login(d.get("uri") or j.get("uri", "")), ", ".join(br_live_paths(j)),
                         f"{BR_SECRET_DIR / d['name']}.pass",
                         f"sudo restic -r {shlex.quote(_no_login(d.get('uri') or ''))} --password-file <file> restore latest"
                         + (f" --tag {shlex.quote(br_forget_tag(d))}" if d.get("tags") else "")
                         + (f" --host {shlex.quote(d['host'])}" if d.get("host") else "") + " --target /restore"
                         + login(d.get("uri") or "")))
    sec.append(("3. Backups — where every copy lives", [pw_note, ("table", ("Tool", "Job", "Repository", "Backs up",
                                                                            "Password file (path only)",
                                                                            "Restore example"), rows)]
                if rows else ["No backup jobs yet."]))
    srows = [(j.get("label") or j.get("id", "?"), j.get("mode", ""), j.get("source", ""), ", ".join(sync_dests(j)))
             for j in state.get("syncs", [])]
    sec.append(("4. Sync & copy jobs (mirrors — no history)", [("table", ("Job", "Mode", "From", "To"), srows)]
                if srows else ["None."]))
    mrows = [(m.get("name", ""), m.get("remote", ""), m.get("mount_point", "")) for m in state.get("mounts", [])]
    sec.append(("5. Mounts", [("table", ("Name", "Remote", "Mounted at"), mrows)] if mrows else ["None."]))
    snaps = [(j.get("name", ""), j.get("kind", j.get("fs", "")), j.get("target") or j.get("dataset") or j.get("path", ""))
             for j in state.get("snapshot_jobs", [])]
    if snaps:
        sec.append(("6. Snapshot schedules (same disk — not a backup on their own)",
                    [("table", ("Name", "Kind", "Of"), snaps)]))
    hosts = [(h.get("name") or h.get("host", ""), f"{h.get('user', '')}@{h.get('host', '')}:{h.get('port', 22)}",
              h.get("key_file", "")) for h in state.get("ssh_hosts", [])]
    if hosts:
        sec.append(("7. SSH hosts (key logins — the private keys are NOT on this sheet)",
                    [("table", ("Name", "Login", "Key file"), hosts)]))
    wgs = [(t.get("name") or t.get("iface", ""), t.get("endpoint", ""), "/etc/wireguard/") for t in state.get("wg_tunnels", [])]
    if wgs:
        sec.append(("8. WireGuard tunnels (keys live in /etc/wireguard — back that folder up separately)",
                    [("table", ("Tunnel", "Endpoint", "Config folder"), wgs)]))
    stacks = dr_host_stacks()
    dumps = db_dump_steps(state)
    if stacks or dumps or stacks is None:
        items = []
        if stacks is None:
            items.append("The compose stacks couldn't be listed when this sheet was made (Docker / Podman didn't answer, or not "
                         "without a password): write down where their compose files are.")
        if stacks:
            items.append(("table", ("Stack", "Compose file"), [(x["name"], x["file"]) for x in stacks]))
            items.append("After their folders are restored: cd into each folder, then  docker compose up -d")
        for _k, j, st in dumps:
            items.append(f"Database {st['container']} ({st['type']}): dumps in {st['folder']} — load the newest:")
            items.append(("cmd", "docker compose up -d <its database service>; sleep 15\n" + db_load_bash(
                ["docker"], st["container"], st["type"], st.get("user") or "", f"{st['folder']}/<newest>.sql.gz")))
        sec.append(("Containers & databases", items))
    vms = [(j.get("plan_id") or j.get("name") or j.get("label") or j.get("id"), st) for _k, j in all_jobs(state) for st in j.get("pre_steps") or []
           if st.get("type") == "vm"]
    if vms:
        sec.append(("Virtual machines", [
            "Restore their disk files to the same place, then re-create each VM from its saved definition:",
            ("table", ("VM", "Backed up by", "Definition"), [(st["vm"], jn, f"{st.get('folder')}/{st['vm']}.xml")
                                                            for jn, st in vms]),
            ("cmd", "virsh -c qemu:///system define <folder>/<vm>.xml && virsh -c qemu:///system start <vm>"),
            "Or let backupmanager write the steps as a script: 🖥 Virtual Machines › Enter on the VM › ♻️ Restore it. "
            "It restores the disks and definition into a folder, keeps the current disks as .before-restore, puts "
            "the restored ones in place and re-creates the VM, asking before each step."]))
    rh = [r for r in state.get("rehearsals") or [] if r.get("last_run")]
    if rh:
        sec.append(("Last recovery rehearsals", [(r["name"], time.strftime("%Y-%m-%d", time.localtime(r["last_run"])) +
                                                  (" — everything came back" if r.get("last_ok") else
                                                   " — came back with problems (see its report)")) for r in rh]))
    try:
        sec.append(("How long a full restore takes (estimates)", [restore_times_text(state)]))
    except Exception:  # noqa: BLE001
        debug_swallowed("recovery_sheet: restore times")
    if (state.get("runbook_note") or "").strip():
        sec.append(("Notes", [state["runbook_note"].strip()]))
    sec.append(("If this computer is gone — in order", [
        "1. Install Linux, then backupmanager (section 1).",
        "2. Put the password files back (from your password manager) at the paths in section 3.",
        "3. Recreate the rclone remotes (section 2) and test: rclone lsd <remote>:",
        "4. Restore the config backup if you have one — otherwise re-add each job with ‘Import Existing’, "
        "pointing at the repositories in section 3.",
        "5. Restore your data (examples in section 3), newest first: documents, then photos, then the rest.",
        "6. Containers: their folders come back with step 5 — start each stack, then load its newest database dump "
        "(section 'Containers & databases'). VMs: define them from their saved XML.",
        "7. Run a 🧪 Restore Drill on each job, then let the timers run again."]))
    return sec


def recovery_sheet_markdown(sec: list[tuple[str, list]]) -> str:
    out = [f"# 🛟 Recovery runbook — {socket.gethostname()}", "",
           "_Print this and keep it away from the computer. It holds no passwords._", ""]
    for title, items in sec:
        out += [f"## {title}", ""]
        for it in items:
            if isinstance(it, tuple) and it and it[0] == "cmd":
                out += ["```", it[1], "```"]
            elif isinstance(it, tuple) and it and it[0] == "table":
                head, rows = it[1], it[2]
                out.append("| " + " | ".join(head) + " |")
                out.append("|" + "---|" * len(head))
                for r in rows:
                    out.append("| " + " | ".join(str(c).replace("|", "\\|") for c in r) + " |")
            elif isinstance(it, tuple):
                out.append(f"- **{it[0]}:** {it[1]}")
            else:
                out.append(it)
        out.append("")
    return "\n".join(out)


def recovery_sheet_html(sec: list[tuple[str, list]]) -> str:
    esc = html.escape
    body = []
    for title, items in sec:
        body.append(f"<h2>{esc(title)}</h2>")
        plain = []
        for it in items:
            if isinstance(it, tuple) and it and it[0] in ("cmd", "table"):
                if plain:
                    body.append("<p>" + "<br>".join(plain) + "</p>")
                    plain = []
                if it[0] == "cmd":
                    body.append(f"<pre>{esc(it[1])}</pre>")
                else:
                    body.append("<table><tr>" + "".join(f"<th>{esc(h)}</th>" for h in it[1]) + "</tr>" +
                                "".join("<tr>" + "".join(f"<td>{esc(str(c))}</td>" for c in r) + "</tr>"
                                        for r in it[2]) + "</table>")
            elif isinstance(it, tuple):
                plain.append(f"<b>{esc(it[0])}:</b> {esc(str(it[1]))}")
            else:
                plain.append(esc(it))
        if plain:
            body.append("<p>" + "<br>".join(plain) + "</p>")
    return ("<!DOCTYPE html><html><head><meta charset='utf-8'><title>Disaster-recovery sheet — "
            f"{esc(socket.gethostname())}</title><style>"
            "body{font-family:system-ui,sans-serif;max-width:60rem;margin:2rem auto;padding:0 1rem;color:#111}"
            "h1{font-size:1.6rem}h2{font-size:1.15rem;border-bottom:1px solid #999;margin-top:1.6rem}"
            "table{border-collapse:collapse;width:100%;font-size:.85rem}td,th{border:1px solid #bbb;padding:.3rem;"
            "text-align:left;vertical-align:top;word-break:break-all}th{background:#eee}"
            "pre{background:#f4f4f4;padding:.5rem;white-space:pre-wrap}@media print{body{margin:0}}"
            f"</style></head><body><h1>🛟 Recovery runbook — {esc(socket.gethostname())}</h1>"
            "<p><i>Print this and keep it away from the computer. It holds no passwords.</i></p>"
            + "\n".join(body) + "</body></html>")


COMPOSE_HISTORY_DIR = CONFIG_DIR / "compose-history"     # earlier versions of edited compose / .env files


def _boot_time() -> float:
    try:
        return float(next(l.split()[1] for l in Path("/proc/stat").read_text().splitlines() if l.startswith("btime")))
    except (OSError, StopIteration, ValueError, IndexError):
        return 0.0


def trash_purge(keep: str, asked: bool = False) -> int:
    """Clear copies of deleted jobs — and earlier compose / .env versions — past the 'keep' setting. Not asked (it runs by itself):
    for their age only when the date can be trusted."""
    if not asked and keep != "N" and not clock_steady():
        return 0
    n, boot, btime = 0, _boot_id(), _boot_time()
    for m in trash_items():
        old = (keep == "N" and m.get("boot_id") != boot) or \
              (keep.isdecimal() and int(keep) > 0 and time.time() - m.get("when", 0) > int(keep) * 86400)
        if old:
            shutil.rmtree(m["dir"], ignore_errors=True)
            n += 1
    if COMPOSE_HISTORY_DIR.is_dir() and keep != "0":
        limit = btime if keep == "N" else time.time() - int(keep) * 86400
        for f in COMPOSE_HISTORY_DIR.rglob("*"):
            try:
                if f.is_file() and f.stat().st_mtime < limit:
                    f.unlink()
                    n += 1
            except OSError:
                pass
    return n


def _drop_all_but_newest(paths: list[Path], keep: int) -> int:
    n = 0
    for p in sorted(paths, key=lambda x: x.stat().st_mtime if x.exists() else 0, reverse=True)[keep:]:
        with contextlib.suppress(OSError):
            shutil.rmtree(p) if p.is_dir() and not p.is_symlink() else p.unlink()
            n += 1
    return n


def tidy_leftovers() -> int:
    """What no job's own script clears (owner, 2026-12-15: logs and leftovers must never fill a disk) — run in the
    background when the app starts: one-off copy logs (30 days, newest 20), logs of jobs that are gone (90 days — a
    job's own run keeps its logs to 60 days and 200), the copies a self-update keeps of the app (newest 3). Returns how
    many went."""
    n, now = 0, time.time()
    with contextlib.suppress(OSError):
        if COPY_LOGS_DIR.is_dir():
            logs = [p for p in COPY_LOGS_DIR.glob("copy-*.log") if p.is_file()]
            for p in logs:
                if now - p.stat().st_mtime > 30 * 86400:
                    p.unlink()
                    n += 1
            n += _drop_all_but_newest([p for p in logs if p.exists()], 20)
    # (only the app's own log folders, and only run logs by their name — <name>-YYYY-MM-DD_HH-MM-SS.log: a log of
    # your own that happens to sit in ~/scripts/logs is never touched)
    own = [SYNC_LOGS_DIR, RESTIC_LOGS_DIR, *(backup_logs_dir(e) for e in ("borg", "kopia", "tar"))]
    name_ok = re.compile(r".+-\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d\.log$|sync-\d{4}-\d\d-\d\d\.log$")
    for d in own:
        with contextlib.suppress(OSError):
            if d.is_dir() and not d.is_symlink():
                for p in d.glob("*.log"):
                    if name_ok.match(p.name) and p.is_file() and now - p.stat().st_mtime > 90 * 86400:
                        p.unlink()
                        n += 1
    with contextlib.suppress(OSError, NameError):
        me = running_script_path()
        n += _drop_all_but_newest([p for p in me.parent.glob(me.name + ".bak-*") if p.is_file()], 3)
    return n   # (firewall rule backups: the firewall add-on keeps its newest 30 itself)


TRASH_TIMER = "backupmanager-deleted-cleanup"


def trash_install_timer(keep: str) -> tuple[bool, str]:
    """A small user timer clears old copies even when backupmanager isn't opened (daily, and after each start-up)."""
    svc, tmr = SYSTEMD_USER_DIR / f"{TRASH_TIMER}.service", SYSTEMD_USER_DIR / f"{TRASH_TIMER}.timer"
    if keep == "0":
        run_systemctl_user("disable", "--now", f"{TRASH_TIMER}.timer")
        svc.unlink(missing_ok=True)
        tmr.unlink(missing_ok=True)
        (SCRIPTS_DIR / f"{TRASH_TIMER}.sh").unlink(missing_ok=True)
        run_systemctl_user("daemon-reload")
        return True, "No automatic clean-up (copies are kept until you delete them)."
    d = shlex.quote(str(TRASH_DIR))
    if keep == "N":
        rule = f"""b=$(cat /proc/sys/kernel/random/boot_id)
for x in {d}/*/; do
  [ -d "$x" ] || continue
  grep -qF "\\"boot_id\\": \\"$b\\"" "$x/manifest.json" 2>/dev/null || rm -rf "$x"
done
"""
    else:
        rule = CLOCK_BASH + f"bm_clock_steady {shlex.quote(str(CLOCK_NOTE))} || exit 0   # (the date jumped: nothing goes for its age)\n"
        rule += f"[ -d {d} ] && find {d} -mindepth 1 -maxdepth 1 -type d -mtime +{int(keep) - 1} -exec rm -rf {{}} +\n"
    h = shlex.quote(str(COMPOSE_HISTORY_DIR))
    rule += (f'[ -d {h} ] && find {h} -type f ! -newermt "@$(awk \'/^btime/{{print $2}}\' /proc/stat)" -delete\n'
             if keep == "N" else f"[ -d {h} ] && find {h} -type f -mtime +{int(keep) - 1} -delete\n")
    script = SCRIPTS_DIR / f"{TRASH_TIMER}.sh"
    try:
        SYSTEMD_USER_DIR.mkdir(parents=True, exist_ok=True)
        script.parent.mkdir(parents=True, exist_ok=True)
        put_file(script, "#!/bin/bash\n# Auto-generated by backupmanager: clears old copies of deleted jobs.\n"
                 + rule + "exit 0\n", 0o700)
        put_file(svc, f"""[Unit]
Description=backupmanager: clear old copies of deleted jobs ({'after a restart' if keep == 'N' else f'older than {keep} days'})

[Service]
Type=oneshot
ExecStart=/bin/bash {script}
""", None)
        put_file(tmr, f"""[Unit]
Description=backupmanager: clear old copies of deleted jobs

[Timer]
OnStartupSec=2min
OnCalendar=daily
Persistent=true

[Install]
WantedBy=timers.target
""", None)
    except OSError as e:
        return False, f"Couldn't write the clean-up timer: {e.strerror}"
    run_systemctl_user("daemon-reload")
    ok, out = run_systemctl_user("enable", "--now", f"{TRASH_TIMER}.timer")
    return ok, ("Clean-up timer on: " + ("copies from before the last restart are cleared." if keep == "N"
                                         else f"copies older than {keep} days are cleared daily.")) if ok else out


def _trash_restore_stack(m: dict, state: dict) -> tuple[bool, list[str]]:
    """A deleted compose stack: its compose file(s) and .env go back, and it's listed again (start it with ▶ Up)."""
    e = m["entry"]
    def same(f) -> bool:   # (put back already — by hand, as asked below)
        try:
            return Path(f["path"]).read_bytes() == (Path(m["dir"]) / "files" / f["stored"]).read_bytes()
        except OSError:
            return False
    for f in m.get("files", []):
        if Path(f["path"]).exists() and not same(f):
            return False, [f"{f['path']} exists again — move it away first, so it isn't overwritten."]
    notes, hand = [], []
    for f in m.get("files", []):
        src, dst = Path(m["dir"]) / "files" / f["stored"], Path(f["path"])
        if dst.exists():
            notes.append(f"✅ {dst} is in place")
            continue
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            put_file(dst, src.read_bytes(), f["mode"])
        except PermissionError:
            # (never with sudo from here: the deleted copy is in your folder — anything running as you could have
            # changed it, its mode or where it goes. Look at it, then copy it yourself.)
            # (its own mode, without setuid / run bits; a .env holds passwords: only its owner reads it)
            mode = 0o600 if dst.name.endswith(".env") else ((f.get("mode") or 0o644) & 0o666 or 0o600)
            hand.append(f"sudo install -D -m {mode:o} {shlex.quote(str(src))} {shlex.quote(str(dst))}")
            continue
        except OSError as err:
            return False, notes + [f"❌ couldn't put back {dst}: {err.strerror}"]
        notes.append(f"✅ put back {dst}")
    if hand:   # (kept in the deleted copy until then: it isn't removed)
        return False, notes + ["⚠️ These need root to put back — this tool doesn't do that from a deleted copy. Look "
                               "at each file first, then copy it yourself and restore again:"] + hand
    state.setdefault("compose_stacks", {}).setdefault(e.get("engine", "docker"), {})[e["name"]] = \
        {"dir": e.get("dir", ""), "files": e.get("files", "")}
    notes.append(f"It's listed again on the {e.get('engine', 'docker').capitalize()} page — ▶ Up starts it."
                 + (" Its data folders and volumes were deleted with it, so it starts empty unless you restore "
                    "them from a backup." if e.get("data_deleted") else ""))
    save_state(state)
    shutil.rmtree(m["dir"], ignore_errors=True)
    return True, notes


def job_histories(kind: str, job: dict) -> list[dict]:
    """The histories a restic job or a Backrest plan keeps, one per destination: {repo, tags: [each set it thins by],
    host ("" = this computer's own), names: what that destination was called as a job of its own, extra: not its first destination}."""
    if kind == "backrest":
        return [{"repo": repo_key(d.get("uri") or ""), "tags": [set(br_forget_tag(d).split(",")) - {""}], "host": d.get("host") or "",
                 "names": {d.get("name"), d.get("plan_id")} - {None, ""}, "extra": i > 0} for i, d in enumerate(br_dests(job))]
    first = job_tag(job)
    return [{"repo": repo_key(r["repo"]), "tags": [set(t.split(",")) for t in [
                 first if not i or r.get("mode") == "copy" else r.get("tag") or job["name"], *(r.get("prune_tags") or [])]],
             "host": (job.get("host") if not i or r.get("mode") == "copy" else r.get("host")) or "",
             "names": {r.get("merged_from") if i else job["name"]} - {None, ""}, "extra": i > 0} for i, r in enumerate(restic_repos(job))]


def job_back_blocked(kind: str, entry: dict, state: dict) -> str:
    """Why a removed job can't simply be added again ("" = it can) — from Removed Jobs and from the activity log's Undo alike.
    Its repository now belongs to another job (it was merged into it): bringing it back would back up and prune the same
    repository twice. A plan's root files go by name, also those of a plan merged into another one."""
    if kind in ("restic", "borg", "kopia", "tar", "br"):
        why = history_taken("backrest" if kind == "br" else kind, entry, state)
        if why:
            return why
    if kind == "br":
        both = {d.get("name") for d in br_dests(entry)} & {d.get("name") for j in state.get("backrest_jobs", []) for d in br_dests(j)}
        if both:
            return (f"The name '{sorted(map(str, both))[0]}' is used by a plan that's merged into another one now, and "
                    "both would use the same password file. ✂️ Split that one off and remove it first, or "
                    "import this plan again (🔁 Migrate from Backrest).")
    return ""


def history_taken(kind: str, entry: dict, state: dict) -> str:
    """Why a deleted job can't come back as it was ("" = it can): another job goes on with its backups, and both would add to them and
    thin them. Several restic jobs and plans in one repository are normal, each with its own tag; a Borg, Kopia or tar job has it alone."""
    tagged = ("restic", "backrest")
    for k2, j2 in all_jobs(state):
        if k2 not in (*tagged, "borg", "kopia", "tar"):
            continue
        other = j2.get("plan_id") or j2["name"]
        if kind in tagged and k2 in tagged:
            for a in job_histories(kind, entry):
                for b in job_histories(k2, j2):
                    if a["repo"] != b["repo"] or not a["repo"]:
                        continue
                    # (restic finds snapshots that have ALL the tags asked for: the shorter list finds the other one's too)
                    if b["extra"] and a["names"] & b["names"]:
                        return (f"'{other}' goes on with its backups in {a['repo']} (it was merged into it). To make it a job of its own "
                                f"again, use ✂️ Split on '{other}' instead.")
                    if any(x <= y or y <= x for x in a["tags"] for y in b["tags"]) and (not a["host"] or not b["host"] or a["host"] == b["host"]):
                        return (f"'{other}' already keeps the same backups in {a['repo']} (same repository, same tag): both would thin "
                                "them by their own rules. " + (f"Use ✂️ Split on '{other}' to make that destination a job of its own."
                                if b["extra"] else f"Remove '{other}' first if you want this one instead."))
            continue
        both = {repo_key(d) for d in job_dest_uris(kind, entry) if d} & {repo_key(d) for d in job_dest_uris(k2, j2) if d}
        if both:
            extra = both <= {repo_key(d) for d in job_dest_uris(k2, j2)[1:]}
            return (f"'{other}' already backs up to {sorted(both)[0]}" + (" (it was probably merged into it). Take that destination out of "
                    f"'{other}' first (🗂️ Destinations… — its backups stay), then bring this one back." if extra else
                    f". Change or remove '{other}' first, then bring this one back."))
    return ""


def trash_restore(m: dict, state: dict, places_ok: bool = False) -> tuple[bool, list[str]]:
    """Put a deleted job back: its files (with sudo for root-owned ones), its settings, and its timers / services
    as they were (enabled ones are enabled again). Sync jobs are re-installed from their settings. places_ok: you were
    shown where a plan's folders lead and said yes (never taken from the deleted copy itself)."""
    kind, entry = m["kind"], m["entry"]
    if kind == "br":
        entry.pop("_places_ok", None)
        if places_ok:
            entry["_places_ok"] = True
    lst_key = TRASH_KINDS[kind][0]
    key = _trash_key(kind, entry)
    if kind == "stack":
        return _trash_restore_stack(m, state)
    for j in state.get(lst_key, []):
        if _trash_key(kind, j) == key and (kind not in ("borg", "kopia", "tar") or j.get("engine") == kind):
            return False, [f"There's already a {TRASH_KINDS[kind][1]} called '{key}' — remove or rename it first."]
    why = job_back_blocked(kind, entry, state)
    if why:
        return False, [why]
    notes = []
    # root's files are never copied back: the deleted job's folder is yours (anything running as you could change a
    # stored script, its mode or where it goes — a Backrest plan's .env is even read by root's script), so they're
    # written again from the job's settings, through the same checks as saving it (_trash_rebuild_root, below)
    for f in m.get("files", []):
        src, dst = Path(m["dir"]) / "files" / f["stored"], Path(f["path"])
        if f.get("root"):
            if kind not in ("br", "snapshot", "mount"):   # (rebuilt below for those)
                notes.append(f"⚠️ {dst} belonged to root — not put back from the deleted copy (saving the job "
                             "writes what it needs)")
            continue
        else:
            try:
                dst.parent.mkdir(parents=True, exist_ok=True)
                put_file(dst, src.read_bytes(), f["mode"])
            except OSError as e:
                return False, notes + [f"❌ couldn't put back {dst}: {e.strerror}"]
        notes.append(f"✅ put back {dst}")
    state.setdefault(lst_key, []).append(entry)
    if kind == "sync":
        entry.pop("script_path", None)      # (like a new one: a two-way sync starts afresh, never from what was true back then)
        ok, msg = apply_sync_job(state, entry)
        notes.append(("✅ " if ok else "⚠️ ") + (msg or "re-installed"))
    if any(f.get("root") for f in m.get("files", [])):
        ok, more = _trash_rebuild_root(kind, entry, state, m)
        if not ok:
            state[lst_key].remove(entry)      # (not listed as restored: the deleted copy stays, to try again)
            return False, notes + more
        notes += more
    # (its script written again by this version: the old one lacks every fix since — one of them deleted every backup of a job with all
    # its keep numbers at 0)
    fresh = True
    if kind in ("restic", "borg", "kopia", "tar"):
        try:
            fresh, msg = (generate_restic_backup_files if kind == "restic" else generate_engine_backup_files)(entry, state)
        except OSError as e:
            fresh, msg = False, e.strerror or str(e)
        notes.append("✅ its script was written again by this version" if fresh else
                     f"⚠️ its script couldn't be written again ({msg}): its timer stays off. Open ✏️ Edit and save it once.")
    units = m.get("units", []) if fresh else []
    if any(u["scope"] == "user" for u in units):
        run_systemctl_user("daemon-reload")
    for u in units:
        # (system timers: started by the rebuild above, never by a name from the deleted job's folder)
        if not u.get("enabled") or u["scope"] != "user":
            continue
        ok, out = run_systemctl_user("enable", "--now", u["name"])
        notes.append(f"✅ {u['name']} enabled and started" if ok else f"⚠️ {u['name']}: {out[:200]}")
    save_state(state)
    shutil.rmtree(m["dir"], ignore_errors=True)
    return True, notes


def _trash_rebuild_root(kind: str, entry: dict, state: dict, m: dict) -> tuple[bool, list[str]]:
    """A restored job's root files, written again from its settings (never copied from the deleted job's folder).
    Only the Backrest plan's repository password is taken from there: it's data, written to a fixed path, 0600."""
    if kind == "br":
        pw_path = str(BR_SECRET_DIR / str(entry.get("name"))) + ".pass"
        stored = next((Path(m["dir"]) / "files" / f["stored"] for f in m.get("files", [])
                       if f.get("root") and f.get("path") == pw_path), None)
        try:
            pw = stored.read_text().rstrip("\n") if stored and stored.is_file() else None
        except (OSError, ValueError):
            pw = None
        if not pw:   # (removing the plan deleted root's copy: without it every run would fail)
            return False, ["❌ its repository password isn't in the deleted copy — set the plan up again instead "
                           "(🔁 Migrate from Backrest)."]
        ok, msg = install_br_job(entry, pw)
        if not ok:   # (whatever it got to write is taken away again: no timer for a plan that isn't listed —
            # only with a safe name: one that was refused for its name must not aim removals elsewhere either)
            names = [str(d.get(k) or "") for d in [entry, *(entry.get("merged_plans") or [])] for k in ("name", "plan_id")]
            try:
                names += [str(d.get("name") or "") for d in br_dests(entry)]
            except (KeyError, TypeError, AttributeError):
                names.append("")
            if "not written" not in msg and all(SAFE_ID_RE.fullmatch(n) for n in names):   # (a refusal wrote nothing)
                _br_remove_root_files(entry)
            return False, [f"❌ {msg}"]
        notes = ["✅ root's script, service and timer written again from its settings"]
        if entry.get("check"):
            okc, mc, _p = install_check("backrest", entry, state)
            notes.append("✅ its check written again" if okc else f"⚠️ {mc}")
        if entry.get("limits"):
            okl, ml = install_limits("backrest", entry)
            notes.append("✅ its limits written again" if okl else f"⚠️ {ml}")
        if entry.get("pre_steps"):
            okp, mp = install_pre_hook("backrest", entry)
            notes.append("✅ its pre-backup steps written again" if okp else f"⚠️ {mp}")
        return True, notes
    if kind == "snapshot":
        ok, msg = generate_snapshot_job(entry)
        if not ok and "not written" not in msg and SAFE_ID_RE.fullmatch(snapshot_unit_base(entry)):   # (what it wrote goes again)
            _snapshot_remove_root_files(entry)
        return (True, [f"✅ written again from its settings: {msg}"]) if ok else (False, [f"❌ {msg}"])
    if kind == "mount":   # (a mount run by a system service: nothing here writes that service from settings)
        return False, ["❌ it ran as a system service, which isn't put back from a deleted copy (root's files never "
                       "are) — set the mount up again on the Mounts page."]
    return True, []   # (sync jobs: written again from their settings above; nothing of root's comes from the copy)


def br_secret_files(job: dict) -> list[str]:
    """Root's password and cloud-key files of a plan: every destination's (a merged plan has one pair per destination)."""
    names = dict.fromkeys([str(job["name"]), *(str(d.get("name")) for d in br_dests(job) if d.get("name"))])
    return [f"{BR_SECRET_DIR / n}{x}" for n in names for x in (".pass", ".env")]


def remove_br_job(job: dict) -> None:
    base = br_unit_base(job)
    side, side_units = job_side_paths("backrest", job)
    trash_save("br", job, [f"/etc/systemd/system/{base}.timer", f"/etc/systemd/system/{base}.service",
                           ROOT_LIB_DIR / f"{base}.sh", *br_secret_files(job), *side],
               [(f"{base}.timer", "system"), *side_units])
    _br_remove_root_files(job, side)


def _br_remove_root_files(job: dict, side: list | None = None) -> None:
    """Take a Backrest plan's root files away (its timer stopped first)."""
    if not all(SAFE_ID_RE.fullmatch(str(d.get("name") or "")) for d in br_dests(job)):
        return      # (root's files go by name: with ../ in it, others would go. One like that was never written)
    base = br_unit_base(job)
    if side is None:
        side, _u = job_side_paths("backrest", job)
    remove_job_side_files("backrest", job, side)
    root_systemctl("disable", "--now", f"{base}.timer")
    subprocess.run(["sudo", "-n", "rm", "-f", f"/etc/systemd/system/{base}.timer", f"/etc/systemd/system/{base}.service",
                    str(ROOT_LIB_DIR / f"{base}.sh"), *br_secret_files(job),
                    # root's copies (rclone configs, login addresses): made again whenever the plan is installed
                    *[str(BR_SECRET_DIR / f"{d['name']}{x}") for d in br_dests(job) for x in (".rclone.conf", ".repo")]],
                   capture_output=True)
    for d in br_dests(job):   # root's copies of the key files those rclone configs named
        subprocess.run(["sudo", "-n", "find", str(BR_SECRET_DIR), "-maxdepth", "1", "-name", f"{d['name']}.rclone-*",
                        "-delete"], capture_output=True)
    subprocess.run(["sudo", "-n", "systemctl", "daemon-reload"], capture_output=True)


def restic_key_op(repo: str, pass_file: str, action: str, new_password: str = "", sudo: bool = False,
                  env: dict | None = None, before=None, flags: list[str] | None = None) -> tuple[bool, list[str], list[dict]]:
    """List a restic repository's keys, or add one with a new password and check that it opens the repository. The old key is never
    touched here: repo_password_change removes it, last. before: called right before the repository is changed; what it returns
    ("" = go on) stops it. Returns (ok, log lines, the keys there were)."""
    log: list[str] = []
    base = {"RESTIC_REPOSITORY": repo, **(env or {}), "RESTIC_PASSWORD_COMMAND": ""}   # logins and keys: never on the command line

    def run(pw_file: str, *args: str, timeout: int = 300) -> tuple[int, str]:
        return restic_env_run({**base, "RESTIC_PASSWORD_FILE": pw_file}, list(args), sudo=sudo, timeout=timeout, flags=flags)

    rc, out = run(pass_file, "key", "list", "--json")
    keys: list[dict] = []
    try:
        keys = json.loads(out[out.index("["):]) if "[" in out else []
    except ValueError:
        keys = []
    if rc != 0:
        return False, [("The current password doesn't open this repository." if "wrong password" in out.lower()
                        else out.strip()[-300:] or f"restic exited {rc}")], []
    if action == "list":
        return True, [], keys
    why = before() if before else ""
    if why:
        return False, [why], keys
    with tempfile.TemporaryDirectory(prefix="bm-key-") as td:
        nf = Path(td) / "new"
        fd = os.open(nf, os.O_WRONLY | os.O_CREAT, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(new_password)
        if sudo:
            os.chmod(td, 0o711)   # root reads it; nobody else can list the folder
        rc, out = run(pass_file, "key", "add", "--new-password-file", str(nf))
        if rc != 0:
            return False, [f"Adding the new password failed: {out.strip()[-300:]}"], keys
        log.append("Added the new password.")
        rc, out = run(str(nf), "cat", "config")
        if rc != 0:
            return False, log + ["!!! The new password doesn't open the repository — the old one still works; "
                                 "nothing was removed."], keys
        log.append("Checked: the new password opens the repository.")
    return True, log, keys


def local_users() -> list[tuple[str, int, int]]:
    """(name, uid, gid) of regular login users."""
    users = []
    try:
        for line in Path("/etc/passwd").read_text().splitlines():
            f = line.split(":")
            if len(f) >= 7 and f[2].isdecimal() and 1000 <= int(f[2]) < 60000 and not f[6].endswith(("nologin", "false")):
                users.append((f[0], int(f[2]), int(f[3])))
    except OSError:
        pass
    me = os.environ.get("USER") or ""
    users.sort(key=lambda u: (u[0] != me, u[0]))
    return users


def default_subnet() -> str:
    """The LAN this machine is on (e.g. 192.168.1.0/24), from the routing table."""
    rc, out = _run_quiet(["ip", "-4", "route", "show"], timeout=10)
    dev = ""
    for line in out.splitlines():
        if line.startswith("default ") and " dev " in line:
            dev = line.split(" dev ")[1].split()[0]
            break
    for line in out.splitlines():
        f = line.split()
        if f and "/" in f[0] and " proto kernel " in f" {line} " and (not dev or f" dev {dev} " in f" {line} "):
            return f[0]
    return ""


def cifs_options(v: dict, cred_file: str) -> str:
    uid, gid = v.get("uid", os.getuid()), v.get("gid", os.getgid())
    opts = [f"credentials={cred_file}" if not v.get("guest") else "guest",
            f"uid={uid}", f"gid={gid}", "file_mode=0664", "dir_mode=0775", "iocharset=utf8"]
    if v.get("vers") and v["vers"] != "auto":
        opts.append(f"vers={v['vers']}")
    opts.append("ro" if v.get("readonly") else "rw")
    opts += mount_when_options(v.get("when", "automount"))
    return ",".join(opts)


def nfs_options(v: dict) -> str:
    opts = []
    if v.get("vers") and v["vers"] != "auto":
        opts.append(f"vers={v['vers']}")
    opts.append("ro" if v.get("readonly") else "rw")
    if v.get("soft"):
        opts += ["soft", "timeo=150", "retrans=3"]
    opts += mount_when_options(v.get("when", "automount"))
    return ",".join(opts)


def mount_when_options(when: str) -> list[str]:
    # _netdev waits for the network; nofail + a timeout mean an offline server never blocks booting.
    base = ["_netdev", "nofail", "x-systemd.mount-timeout=30"]
    if when == "automount":
        return base + ["x-systemd.automount"]
    if when == "manual":
        return base + ["noauto"]
    return base


def cifs_credentials_text(user: str, password: str, domain: str = "") -> str:
    return f"username={user}\npassword={password}\n" + (f"domain={domain}\n" if domain else "")


def cred_file_for(server: str, share: str) -> Path:
    return CRED_DIR / (re.sub(r"[^A-Za-z0-9._-]+", "_", f"{server}-{share}").strip("_") + ".cred")


def list_smb_shares(server: str, user: str = "", password: str = "", domain: str = "",
                    guest: bool = False) -> tuple[list[str], str]:
    if not shutil.which("smbclient"):
        return [], "smbclient isn't installed, so shares can't be listed — type the share name."
    env = {}
    cmd = ["smbclient", "-g", "-L", f"//{server}"]
    if guest or not user:
        cmd.append("-N")
    else:
        cmd += ["-U", f"{domain + '/' if domain else ''}{user}"]
        env["PASSWD"] = password
    rc, out = _run_quiet(cmd, timeout=20, env=env)
    shares = [ln.split("|")[1] for ln in out.splitlines() if ln.startswith("Disk|") and not ln.split("|")[1].endswith("$")]
    if not shares:
        return [], (mount_hint("cifs", out) or out.strip().splitlines()[-1:][0] if out.strip() else "no shares found")
    return shares, ""


def list_nfs_exports(server: str) -> tuple[list[str], str]:
    if not shutil.which("showmount"):
        return [], "showmount isn't installed — type the export path."
    rc, out = _run_quiet(["showmount", "--no-headers", "-e", server], timeout=15)
    if rc != 0:
        return [], ("the server didn't list its exports (NFSv4-only servers often don't) — type the path. "
                    + (out.strip().splitlines()[-1:] or [""])[0])
    return [ln.split()[0] for ln in out.splitlines() if ln.strip()], ""


# ---- server side ----
def smb_service() -> str:
    return "smbd" if distro_family() == "debian" else "smb"


def nfs_server_service() -> str:
    return "nfs-kernel-server" if distro_family() == "debian" else "nfs-server"


def firewall_kind() -> str:
    for svc, kind in (("firewalld", "firewalld"), ("ufw", "ufw")):
        if shutil.which("systemctl") and run_systemctl_system_active(svc):
            return kind
    return ""


def dr_host_stacks() -> list[dict] | None:
    """Compose stacks this computer runs now (for the ones whose compose file isn't in any backup). None: couldn't be asked."""
    silent = False
    for cli in ("docker", "podman"):
        if not shutil.which(cli):
            continue
        rc, out = _run_quiet([cli, "compose", "ls", "-a", "--format", "json"], timeout=30)
        try:
            rows = json.loads(out[out.index("["):]) if rc == 0 and "[" in out else [] if rc == 0 else None
        except ValueError:
            rows = None
        if rows is None:
            # (it answers, but has no compose to ask - Podman as most systems bring it: then there are no stacks to name)
            silent = silent or rc == 0 or _run_quiet([cli, "ps", "-q"], timeout=15)[0] != 0
            continue
        res = []
        for r in rows:
            f = (r.get("ConfigFiles") or "").split(",")[0].strip()
            if f:
                res.append({"name": r.get("Name", ""), "file": f, "dir": os.path.dirname(f)})
        if res:
            return res
    return None if silent else []


