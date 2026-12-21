# --- RESTIC BACKUP SCRIPT & SYSTEMD TIMER GENERATORS ---

def new_secret_file(folder, base: str, ext: str) -> tuple[int, str]:
    """A NEW private file for a secret: <base><ext>, or <base>-2<ext>… — never one that exists (another job's password
    file overwritten locks that job out of its backups). Returns (an open fd, its path); the caller writes and closes."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    stem = sanitize_slug(base) or "secret"
    for n in range(1, 1000):
        p = folder / (f"{stem}{ext}" if n == 1 else f"{stem}-{n}{ext}")
        try:
            return os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), str(p)
        except FileExistsError:
            continue
    raise OSError(f"no free file name for {stem}{ext} in {folder}")

# 📂 The job's folders, each looked at like a destination (the owner, 2026-12-15): one that isn't there — its drive
# unplugged, a share away, its .sync marker gone, suddenly empty — is skipped, and the others are backed up; one missing
# folder used to stop the whole job. Written once, for restic, Borg, Kopia and tar. While one is skipped nothing old is
# removed (a backup without it would push out its last good copies), and it's said once, then weekly, then when it's back.
SOURCES_BASH = r"""
bm_src_empty() {   # bm_src_empty FOLDER → true when it holds nothing but its .sync marker, breadcrumb and what the job leaves out
    # (what isn't backed up isn't a file of yours here: the job's own repository in that folder, a network drive)
    if [[ -z "${SRC_NOT[*]:-}" ]]; then
        local M
        SRC_NOT=("${SRC_EMPTY_PRUNE[@]:--false}")
        while IFS= LC_ALL=C read -r M; do [[ -n "$M" ]] && SRC_NOT+=(-o -path "$(bm_literal "$M")"); done \
            < <(bm_dests_inside "${SOURCE_DIRS[@]%/}"; bm_net_mounts "${SOURCE_DIRS[@]%/}")
    fi
    [[ -z "$(find "${1%/}/" -mindepth 1 \( -type d \( "${SRC_NOT[@]}" \) -prune \) -o \( "${SRC_EMPTY_SKIP[@]}" ! -type d -print -quit \) 2>/dev/null)" ]]
}
bm_src_hash() { printf '%s' "$1" | md5sum | cut -c1-12; }
bm_src_note() { echo "$LOG_DIR/.$SRC_JOB.had-files.$(bm_src_hash "$1")"; }   # it had files at an earlier run (its date: the last one)
bm_src_had() {   # FOLDER has files now: noted. A note of an older version (2026.12.16.1: empty) says nothing about runs that skipped the
    # folder since: each destination is asked once, after this run's backup, whether there were any (bm_before, "maybe")
    local N R; N=$(bm_src_note "$1")
    if [[ -e "$N" && ! -s "$N" ]]; then
        for R in "${REPOS[@]}" "${DESTS[@]}"; do bm_since_maybe "$(bm_since_file "$R")" "$(stat -c %Y -- "$N")" "$1"; done
    fi
    echo "$BM_T0" > "$N"; touch -d "@$BM_T0" "$N"
}
bm_src_meant() { echo "$LOG_DIR/.$SRC_JOB.meant-empty.$(bm_src_hash "$1")"; }   # you said it's meant to be empty
bm_since_file() { echo "$LOG_DIR/.$SRC_JOB.hold-since.$(bm_src_hash "$1")"; }   # (per destination: see bm_since_add)
bm_sources() {   # bm_sources ENGINE JOB → SOURCE_DIRS / CRUMB_SRC_IDS: the folders to back up now; SRC_SKIPPED: the others
    local ENGINE="$1" k S WHY BACK="" SAY="" OLD="" OUT=""
    local -a GO=() IDS=() WHYS=() EMPTY=() BAD=() NOW=()
    SRC_JOB="$2"; SRC_SKIPPED=(); SRC_EMPTY=0; SRC_EMPTIED=(); SRC_FULL=(); SRC_LATE=(); SRC_STATE="$LOG_DIR/.$SRC_JOB.skipped-folders"
    for k in "${!SOURCE_DIRS[@]}"; do
        S="${SOURCE_DIRS[$k]}"; WHY=""
        if [[ ! -d "$S" ]]; then WHY="Source directory $S does not exist - is its drive or share away?"
        elif [[ -L "${S%/}" ]]; then   # (a link is saved as a link: the backup would be empty, and marked ✅)
            WHY="$S is a link to $(readlink -f -- "$S") - edit the job to use that folder (backing up the link saves no files)"
        elif ! check_marker "$S"; then WHY="$S: $MARKER_INFO"
        elif ! crumb_guard source "$S" "${CRUMB_SRC_IDS[$k]:-}"; then WHY="$CRUMB_INFO"
        fi
        if [[ -n "$WHY" ]]; then BAD+=("$S"); WHYS+=("$WHY"); continue; fi
        if bm_src_empty "$S"; then EMPTY+=("$k")
        else bm_src_had "$S"; SRC_FULL+=("$S"); rm -f -- "$(bm_src_meant "$S")"; fi
        GO+=("$k")
    done
    if (( ${#GO[@]} == 0 )); then
        for WHY in "${WHYS[@]}"; do log_line "ERROR: $WHY"; done
        log_line "ABORTED: nothing backed up - none of this job's folders can be backed up"
        notify_discord "🛑 $ENGINE Backup Aborted (no folder to back up)" 15158332 "$(printf '%s\n' "${WHYS[@]}")"
        exit 1
    fi
    # (empty now, files at an earlier run, and the others still have theirs: an unmounted drive often looks just like this)
    if (( ${#EMPTY[@]} == ${#GO[@]} )); then
        # (every one is empty — deleted by mistake, or by ransomware: the backup is still made, but old ones are NOT thinned:
        # keeping only the last few would push out every good copy — unless you said each is meant to be empty)
        for k in "${EMPTY[@]}"; do
            [[ -e "$(bm_src_meant "${SOURCE_DIRS[$k]}")" ]] || { SRC_EMPTY=1; SRC_EMPTIED+=("${SOURCE_DIRS[$k]}"); }
        done
    else
        for k in "${EMPTY[@]}"; do
            S="${SOURCE_DIRS[$k]}"
            [[ -e "$(bm_src_note "$S")" ]] || continue
            BAD+=("$S"); WHYS+=("$S is empty, and had files at an earlier run - a drive that isn't mounted, or deleted by mistake?")
            OUT+=" $k "
        done
    fi
    for k in "${GO[@]}"; do
        [[ "$OUT" == *" $k "* ]] || { NOW+=("${SOURCE_DIRS[$k]}"); IDS+=("${CRUMB_SRC_IDS[$k]:-}"); }
    done
    SOURCE_DIRS=("${NOW[@]}"); CRUMB_SRC_IDS=("${IDS[@]}"); SRC_SKIPPED=("${BAD[@]}")
    bm_away_set
    # (Prune Now, and 📂 Skipped folders in the app, look at this)
    rm -f -- "$LOG_DIR/.$SRC_JOB.emptied"
    (( SRC_EMPTY )) && printf '%s\n' "${SRC_EMPTIED[@]}" > "$LOG_DIR/.$SRC_JOB.emptied"
    for WHY in "${WHYS[@]}"; do log_line "SKIPPED this folder: $WHY"; done
    [[ -f "$SRC_STATE" ]] && OLD=$(cat -- "$SRC_STATE")
    SRC_SAME=0; [[ "$OLD" == "$(printf '%s\n' "${BAD[@]}")" ]] && SRC_SAME=1     # (the same folders as last time: the two backups compare)
    while IFS= LC_ALL=C read -r S; do
        # (one taken out of the job meanwhile isn't "back")
        [[ -n "$S" ]] && ! printf '%s\n' "${BAD[@]}" | grep -qxF -- "$S" && printf '%s\n' "${SOURCE_DIRS[@]}" | grep -qxF -- "$S" && BACK+="$S"$'\n'
    done <<< "$OLD"
    while IFS= LC_ALL=C read -r S; do
        [[ -n "$S" ]] && ! grep -qxF -- "$S" <<< "$OLD" && SAY=1
    done < <(printf '%s\n' "${BAD[@]}")
    if (( ${#BAD[@]} )); then
        # (one path per line; written when the list changes and when it's said again: its date is when it was last said)
        [[ -z "$SAY" && -n "$(find "$SRC_STATE" -mmin +10080 2>/dev/null)" ]] && SAY=1
        if [[ -n "$SAY" || -n "$BACK" ]]; then printf '%s\n' "${BAD[@]}" > "$SRC_STATE"
        elif [[ "$SRC_SAME" != 1 ]]; then      # (one taken out of the job: the list changes, the day it was said doesn't)
            printf '%s\n' "${BAD[@]}" > "$SRC_STATE.new" && touch -r "$SRC_STATE" "$SRC_STATE.new" && mv -f "$SRC_STATE.new" "$SRC_STATE"
        fi
        BM_GOT=""
        [[ -n "$SAY" ]] && notify_discord "📂 $ENGINE: ${#BAD[@]} folder(s) skipped" 15105570 "$(printf '%s\n' "${WHYS[@]}")"$'\n\n'"The other ${#NOW[@]} folder(s) of this job are backed up as usual. $(bm_away_rule) Not coming back, or meant to be empty? Enter on the job › 📂 Skipped folders."
        # (nobody got it: said again at the next run, not in a week)
        [[ -n "$SAY" && "$BM_GOT" == 0 ]] && touch -d '8 days ago' "$SRC_STATE" 2>/dev/null
    else
        rm -f -- "$SRC_STATE"
    fi
    if [[ -n "$BACK" ]]; then
        log_line "Back again: $(paste -sd ',' <<< "${BACK%$'\n'}")"
        BM_FORCE=1 notify_discord "✅ $ENGINE: folder(s) back" 15105570 "${BACK}Backed up again with the others from this run on.$( (( ${#BAD[@]} )) || echo " Old backups are cleaned up again too; if files that were there before are missing now, the backup from before is set aside first, and that's said.")"
    fi
    return 0
}
bm_in() { local X="$1" Y; shift; for Y; do [[ "$X" == "$Y" ]] && return 0; done; return 1; }   # WORD LIST…
bm_sources_again() {   # bm_sources_again ENGINE DESTINATION, right after a backup: is each folder it read still there? A drive can go after
    # bm_sources looked: the backup then holds none of its files, or a part, and the clean-up that follows would remove the last whole
    # one. Such a folder counts as skipped from here on. False: none of the job's folders is left
    local k S WHY; local -a NOW=() IDS=() WHYS=()
    for k in "${!SOURCE_DIRS[@]}"; do
        S="${SOURCE_DIRS[$k]}"; WHY=""
        if [[ ! -d "$S" ]]; then WHY="$S isn't there any more"
        elif ! check_marker "$S"; then WHY="$S: $MARKER_INFO"
        elif ! crumb_guard source "$S" "${CRUMB_SRC_IDS[$k]:-}"; then WHY="$CRUMB_INFO"
        elif bm_in "$S" "${SRC_FULL[@]}" && bm_src_empty "$S"; then WHY="$S holds no files any more"
        fi
        if [[ -n "$WHY" ]]; then
            WHYS+=("$WHY"); SRC_LATE+=("$S"); SRC_SKIPPED+=("$S")
            bm_since_add "$(bm_since_file "$2")" "" "$S"
        else NOW+=("$S"); IDS+=("${CRUMB_SRC_IDS[$k]:-}"); fi
    done
    (( ${#WHYS[@]} )) || return 0
    SOURCE_DIRS=("${NOW[@]}"); CRUMB_SRC_IDS=("${IDS[@]}"); bm_away_set
    printf '%s\n' "${SRC_SKIPPED[@]}" > "$SRC_STATE"
    for WHY in "${WHYS[@]}"; do log_line "WENT AWAY while it was backed up: $WHY"; done
    notify_discord "📂 $1: a folder went away during the backup" 15105570 "$(printf '%s\n' "${WHYS[@]}")"$'\n\n'"The backup just made in $(bm_hide_login "$2") doesn't hold all of its files: use an older one to get them back. $(bm_away_rule)"
    (( ${#SOURCE_DIRS[@]} ))
}
bm_away_set() {   # SRC_AWAY: the folders that are away or empty now; SRC_HERE: the job's others
    local S A
    SRC_AWAY=("${SRC_SKIPPED[@]}" "${SRC_EMPTIED[@]}"); SRC_HERE=()
    for S in "${SOURCE_DIRS[@]}"; do
        for A in "${SRC_AWAY[@]}"; do [[ "$S" == "$A" ]] && continue 2; done
        SRC_HERE+=("$S")
    done
}
bm_away_rule() {   # what happens to old backups meanwhile (⚙️ Advanced of the job)
    if (( ${AWAY_DAYS:-0} < 0 )); then echo "Old backups are cleaned up all the same (this job's own choice), so after a while none holds its files any more."
    elif (( ${AWAY_DAYS:-0} > 0 )); then echo "For $AWAY_DAYS days no old backup is removed, so its last good copies stay; then they're cleaned up again (this job's own choice), and after a while none holds its files any more."
    else echo "Until it's back, no old backup is removed, so its last good copies stay (that uses more space)."; fi
}
bm_prune_refused() {   # JOB → true (and said) while a folder of the job is skipped, or all were empty: the last good copies are in the old ones
    # (a job that cleans up again after so many days: looked at for each destination, in bm_since_refused)
    SRC_JOB="$1"; SRC_SKIPPED=(); SRC_EMPTIED=()
    [[ -s "$LOG_DIR/.$1.emptied" ]] && mapfile -t SRC_EMPTIED < "$LOG_DIR/.$1.emptied"
    [[ -s "$LOG_DIR/.$1.skipped-folders" ]] && mapfile -t SRC_SKIPPED < "$LOG_DIR/.$1.skipped-folders"
    bm_away_set
    (( ${#SRC_AWAY[@]} && ${AWAY_DAYS:-0} == 0 )) || return 1
    if (( ${#SRC_EMPTIED[@]} )); then
        log_line "NOT thinned: at the last run $(bm_list "${SRC_EMPTIED[@]}") held no files - the old backups hold the last good copies. Files back in place? Run a backup first. Meant to be empty? Enter on the job › 📂 Skipped folders, and say so there."
    else
        log_line "NOT thinned: this job skips $(bm_list "${SRC_SKIPPED[@]}") for now - the old backups hold its last good copies. Enter on the job › 📂 Skipped folders to decide."
    fi
    return 0
}
bm_list() { local IFS=,; echo "$*"; }
bm_since_skips() {   # bm_since_skips DESTINATION [all-only]: a folder is skipped, or all are empty → since when, for that destination
    local S; local -a W=("${SRC_AWAY[@]}")
    [[ "${2:-}" == all-only ]] && W=("${SRC_EMPTIED[@]}")
    for S in "${W[@]}"; do
        # (one that went during this run: its note says "had files" now, and this run's own backup is the one without them)
        if bm_in "$S" "${SRC_LATE[@]}"; then bm_since_add "$(bm_since_file "$1")" "" "$S"
        else bm_since_add "$(bm_since_file "$1")" "$(stat -c %Y -- "$(bm_src_note "$S")" 2>/dev/null)" "$S"; fi
    done
}
bm_away_hold() {   # bm_away_hold DESTINATION [all-only] → true: a folder is away or empty, so nothing old is removed there (said by the caller)
    local -a W=("${SRC_AWAY[@]}")
    [[ "${2:-}" == all-only ]] && W=("${SRC_EMPTIED[@]}")
    (( ${#W[@]} )) || return 1
    bm_away_over "$(bm_since_file "$1")" "${W[@]}" || return 0
    log_line "Old backups in $(bm_hide_login "$1") are cleaned up although $(bm_list "${W[@]}") is away or empty (this job's own choice, in ⚙️ Advanced)"
    return 1
}
bm_since_back() { bm_since_lines "$(bm_since_file "$1")" "${SRC_HERE[@]}"; }   # DESTINATION → the folders that are back, not compared yet
bm_since_done() {   # DESTINATION: those are compared: forgotten — but not a folder that's still away
    local F L=""; F=$(bm_since_file "$1"); [[ -f "$F" ]] || return 0
    (( ${#SRC_AWAY[@]} )) && L=$(bm_since_lines "$F" "${SRC_AWAY[@]}")
    if [[ -n "$L" ]]; then printf '%s\n' "$L" > "$F"; else rm -f -- "$F"; fi
}
bm_since_refused() {   # DESTINATION → true (and said): a folder is still away, or one is back and no run looked yet what's missing from it
    if (( ${#SRC_AWAY[@]} )) && ! bm_away_over "$(bm_since_file "$1")" "${SRC_AWAY[@]}"; then
        log_line "NOT thinned: $(bm_list "${SRC_AWAY[@]}") is away or empty, and its $AWAY_DAYS days aren't over for $(bm_hide_login "$1")"
        return 0
    fi
    [[ -n "$(bm_since_back "$1")" ]] || return 1
    log_line "NOT thinned: a folder of this job was away or empty, and no backup to $(bm_hide_login "$1") has compared it with the one from before yet. Run a backup first."
    return 0
}
bm_hide_login() { sed -E 's#(://)([^/[:space:]]*|[^/@[:space:]:]*:[^/@"]+)@#\1***@#' <<<"$1"; }   # (as _strip_logins: up to the LAST @ before the host - a password may hold one - or user:password with spaces)
# Borg, Kopia and tar (they have no "keep this one" mark): the backup from before is kept by a note here — for 30 days
# Borg and Kopia thin nothing, tar leaves that one archive out of its count.
bm_kept_file() { echo "$LOG_DIR/.$SRC_JOB.back-held.$(bm_src_hash "$1")"; }
bm_kept_ids() {   # DESTINATION → the backups still kept that way (the note goes when its days are over)
    local F IDS; F=$(bm_kept_file "$1"); [[ -s "$F" ]] || return 0
    IDS=$(awk -F'\t' -v n="$(date +%s)" '$1 > n { print $2 }' "$F")
    if [[ -n "$IDS" ]]; then printf '%s\n' "$IDS"; else rm -f -- "$F"; fi
}
bm_back_engine() {   # DESTINATION tar|… → true: nothing is thinned now. After a skip or "all empty" ended: is anything missing
    # that the backup from before holds? Then that one is kept. (The engine gives back_times and back_same)
    local KF L T S F ID NEW LIST KEPT UNTIL
    local -a LN=() GOT=()
    KF=$(bm_kept_file "$1")
    mapfile -t LN < <(bm_since_back "$1")
    for L in "${LN[@]}"; do
        IFS=$'\t' read -r T S F <<<"$L"
        LIST=$(back_times "$F" </dev/null)
        if [[ -z "$LIST" ]]; then
            log_line "WARNING: couldn't list the backups in $1, to compare $F with the one from before it was away or empty - nothing old is removed this run"
            NOTES+=$'\n'"⚠️ $1: couldn't look whether files are missing from $F since it was away or empty, so no old backup was removed. The next run tries again."
            return 0
        fi
        NEW=$(sort -n <<<"$LIST" | tail -n 1 | cut -f2)
        ID=$(bm_before "$T" "$S" <<<"$LIST")
        [[ -n "$ID" && "$ID" != "$NEW" ]] || continue
        [[ " ${GOT[*]} " == *" $ID "* ]] || back_same "$ID" "$NEW" "$F" </dev/null || GOT+=("$ID")
    done
    if (( ${#GOT[@]} )); then
        UNTIL=$(date -d '30 days' +%s)
        if ! printf "$UNTIL\t%s\n" "${GOT[@]}" >> "$KF"; then
            log_line "WARNING: couldn't note which backup to keep in $1 (is the disk full?) - nothing old is removed this run"
            NOTES+=$'\n'"⚠️ $1: couldn't note which backup to keep (is the disk full?), so no old one was removed. The next run tries again."
            return 0
        fi
        log_line "WARNING: a folder that was away or empty is back, but $([[ "$2" == tar ]] && echo "it may miss files" || echo "files are missing") from it - the backup from before (${GOT[*]}) is kept for 30 days"
        NOTES+=$'\n'"⚠️ $1: a folder that was away or empty is back. $([[ "$2" == tar ]] && echo "In case files are missing from it, the" || echo "Files that were in it before are missing now, so the") backup from before (${GOT[*]}) is kept for 30 days$([[ "$2" == tar ]] || echo ", and no old one is removed until then"). Get files back: ♻️ Get a File Back. All as it should be? Enter on the job › 🔓 Release."
    fi
    bm_since_done "$1"
    KEPT=$(bm_kept_ids "$1")
    [[ "$2" != tar && -n "$KEPT" ]] || return 1
    log_line "Old backups are kept, not thinned: $(paste -sd ' ' <<<"$KEPT") is from before files went missing (until 30 days after that, or until you release it: Enter on the job › 🔓 Release)"
    return 0
}
"""


def src_empty_skip_bash(job: dict, engine: str = "restic") -> str:
    """SRC_EMPTY_SKIP / SRC_EMPTY_PRUNE quoted into a script (src_empty_skip_args says what they hold)."""
    args, prune = src_empty_skip_args(job, engine)
    return ("SRC_EMPTY_SKIP=(" + " ".join(shlex.quote(a) for a in args) + ")\n"
            "SRC_EMPTY_PRUNE=(" + " ".join(shlex.quote(a) for a in prune) + ")")


def src_empty_skip_args(job: dict, engine: str = "restic") -> tuple[list[str], list[str]]:
    """What the "source emptied" check doesn't count as a file (round 6: an editor lock or a temp file left in an
    emptied folder made it "not empty", and old backups were thinned): the same leftovers a sync leaves alone, the
    marker and breadcrumb, and the job's own excludes that are a plain name or a full path. Counting too little only
    means one run keeps every old backup — the safe side.
    A plain name: restic, Borg and tar match it anywhere in the path — a folder ABOVE the source too, and then back up
    nothing, so the check agrees. Kopia's rules start at each source: there it only counts below it (SRC_EMPTY_PRUNE,
    folders of that name skipped) — "*/name/*" matched the source's own parent and held thinning for ever (round 7)."""
    args, prune = [], ["-false"]
    for pat in [".sync", CRUMB_NAME, *RCLONE_BUILTIN_EXCLUDES]:
        if "/" not in pat:
            args += ["!", "-name", pat]
    for ex in excl_list(job.get("excludes", "")):
        ex = ex.strip().rstrip("/")
        if ex.startswith("/") and ex not in ("", "/") and any(ex.startswith(s.rstrip("/") + "/") for s in job_sources(job)):
            args += ["!", "-path", ex, "!", "-path", ex + "/*"]
        elif ex and "/" not in ex:
            if engine == "kopia":
                args += ["!", "-name", ex]
                prune += ["-o", "-name", ex]
            else:
                args += ["!", "-name", ex, "!", "-path", f"*/{ex}/*"]
    return args, prune



def src_empty_skip_list_bash(engine: str = "restic", excl_var: str = "EXCLUDES") -> str:
    """src_empty_skip_bash, built by the script itself from the excludes it read from its helper file (the same list the
    backup leaves out — never a second copy quoted into the script). Run before bm_sources: SOURCE_DIRS is the whole list."""
    args = []
    for pat in [".sync", CRUMB_NAME, *RCLONE_BUILTIN_EXCLUDES]:
        if "/" not in pat:
            args += ["!", "-name", pat]
    kopia = engine == "kopia"
    return ("SRC_EMPTY_SKIP=(" + " ".join(shlex.quote(a) for a in args) + ")\nSRC_EMPTY_PRUNE=(-false)\n"
            f'for _x in "${{{excl_var}[@]}}"; do\n'
            '    while [[ "$_x" == */ ]]; do _x="${_x%/}"; done\n'
            '    if [[ "$_x" == /* ]]; then      # (a full path: only when it\'s inside one of the job\'s folders)\n'
            '        for _s in "${SOURCE_DIRS[@]}"; do\n'
            '            while [[ "$_s" == */ ]]; do _s="${_s%/}"; done\n'
            '            [[ "$_x" == "$_s"/* ]] && { SRC_EMPTY_SKIP+=(! -path "$_x" ! -path "$_x/*"); break; }\n'
            '        done\n'
            '    elif [[ -n "$_x" && "$_x" != */* ]]; then      # (a plain name)\n'
            + ('        SRC_EMPTY_SKIP+=(! -name "$_x"); SRC_EMPTY_PRUNE+=(-o -name "$_x")\n' if kopia else
               '        SRC_EMPTY_SKIP+=(! -name "$_x" ! -path "*/$_x/*")\n') +
            '    fi\n'
            'done')


# 📄 A restic job's helper files (2026-12-18), beside its script: restic-backup-NAME.sources / .excludes, one per line.
RESTIC_HELPER_KINDS = ("sources", "excludes")


def restic_helpers(job: dict) -> dict:
    """What goes into them: the folders (in the job's order — CRUMB_SRC_IDS is index-parallel) and the exclude patterns."""
    return {"sources": helper_text(job_sources(job)), "excludes": helper_text(excl_list(job.get("excludes", "")))}


def restic_helper_paths(slug: str) -> list[Path]:
    return [helper_path(SCRIPTS_DIR / f"restic-backup-{slug}.sh", k) for k in RESTIC_HELPER_KINDS]


# Before a backup: both lists were read, there's at least one folder, and as many as the script has breadcrumb ids for
# (a list changed by hand would pair each folder with another's id). Anything else: nothing is backed up, and it's said.
RESTIC_LISTS_CHECK_BASH = r"""
if [[ -n "$BM_LIST_BAD" ]] || (( ${#SOURCE_DIRS[@]} == 0 || ${#SOURCE_DIRS[@]} != ${#CRUMB_SRC_IDS[@]} )); then
    if [[ -n "$BM_LIST_BAD" ]]; then WHY="a list beside its script is missing or can't be read:$BM_LIST_BAD"
    elif (( ${#SOURCE_DIRS[@]} == 0 )); then WHY="its list of folders ($SOURCES_FILE) is empty"
    else WHY="its list of folders ($SOURCES_FILE) doesn't match its script (changed by hand?)"; fi
    log_line "ABORTED: nothing backed up - $WHY. Save the job again in backupmanager (✏️ Edit, then Save) to write it again."
    notify_discord "🛑 Restic Backup Aborted (its list of folders)" 15158332 "Nothing was backed up: $WHY. Save the job again in backupmanager (✏️ Edit, then Save) to write it again."
    exit 1
fi"""

def keep_old_password(p: Path, new: str) -> None:
    """A password file about to get a DIFFERENT password: the old one is kept beside it (keep_password_copy; OSError when it can't
    be: then the file isn't written either). A ".changed" flag tells an encrypted tar job the change was on purpose (its next run
    takes the new password for its check file)."""
    copy, why = keep_password_copy(str(p), new) if new else ("", "")
    if why:
        raise OSError(why)
    if copy:
        put_file(p.with_name(p.name + ".changed"), copy + "\n", None)
        log_activity("Passwords", f"Password for {p.name} changed — the old one kept as {os.path.basename(copy)} (backups made "
                     "before still need it)")


# What a job's script notes beside its logs, as .JOB.<this>: one list for a rename (they go along), a new job (it never inherits a removed
# one's), a merge and a split (held_hand_over). By destination or by folder: the start of its md5.
JOB_NOTES_BY_DEST = ("hold-since", "back-held", "compared")
JOB_NOTE_RE = re.compile(r"(files|copied|pruned|skips|skipped-folders|emptied|held|holds|"
                         r"(copied|pruned|kopia-ignores|opened|had-files|meant-empty|" + "|".join(JOB_NOTES_BY_DEST) + r")\.[0-9a-f]{12})")


def job_notes(logs: Path, name: str) -> list[Path]:
    """That job's own notes ("web" never gets "web.x"'s)."""
    have = list(Path(logs).glob(f".{glob_escape(name)}.*")) if Path(logs).is_dir() else []
    return [p for p in have if JOB_NOTE_RE.fullmatch(p.name[len(name) + 2:])]


def forget_job_notes(logs: Path, name: str) -> None:
    """A NEW job never inherits what a removed one of that name remembered: "this repository opened before" refused it at every run."""
    for f in job_notes(logs, name):
        if not f.name[len(name) + 2:].startswith("kopia-ignores"):      # (they say which rules in a Kopia repository are ours)
            with contextlib.suppress(OSError):
                f.unlink()


def free_secret_slug(state: dict, slug: str, kind: str, name: str) -> str:
    """The name for a job's password file — never one another job's password is in (a renamed job may still use the old name's: a new
    password written there locked it out of its backups)."""
    used = {os.path.expanduser(str(r.get("password_file") or "")) for k in ("restic_jobs", "backup_jobs") for j in state.get(k) or []
            if not (j.get("name") == name and (j.get("engine") or "restic") == kind) for r in [j, *(j.get("extra_repos") or [])]}
    out, n = slug, 2
    while str(RESTIC_SECRETS_DIR / f"{out}.pass") in used:
        out, n = f"{slug}-{n}", n + 1
    return out


def glob_escape(s: str) -> str:
    return re.sub(r"([*?[])", r"[\1]", s)


def typed_password_problem(pw: str, exists: bool = False) -> str | None:
    """A password typed for a backup. restic (and Kopia here) leaves out spaces at the ends of what's in a password file,
    so the backup's real password wasn't the one you chose — and on a rescue computer yours "was wrong"."""
    if pw == pw.strip():
        return None
    if exists:
        return ("That password starts or ends with a space, and a password file can't hold one there. If the space isn't really part "
                "of it, leave it out. If it is, add a password without it first (restic key add).")
    return "The password can't start or end with a space: it would be left out, and what you typed wouldn't open the backup later."


PASSWORD_AGAIN_LABEL = "The same password again (if you typed a new one):"


def password_again_problem(pw: str, again: str, exists: bool = False) -> str | None:
    """A new password is typed twice: you can't see what you type, and a typing mistake becomes the backup's real password -
    found out on the day it's needed. An existing repository (exists) says so itself when the password is wrong."""
    if exists or pw == again:
        return None
    if not pw:
        return "You only filled in the second password box. Type the password in both, or leave both empty to have one made for you."
    if not again:
        return "Type the new password a second time, in the box under it. (For a repository that already exists, tick 'Existing repository'.)"
    return "The two passwords aren't the same. Type them again."


def password_file_problem(path: str) -> str | None:
    """Can this be a job's password file? (Only root may open it, or it's a folder: the app ended, or every run failed.)"""
    p = Path(os.path.expanduser((path or "").strip()))
    if not (path or "").strip():
        return None
    if not p.is_absolute():
        return "Password file: type a full path (starting with /)."
    try:
        if p.is_dir():
            return f"{p} is a folder — name the password file in it."
        if p.exists():
            return None if os.access(p, os.R_OK) else f"You can't read {p}: only another user (root?) may. Choose a file of yours."
        up = next((x for x in p.parents if x.exists()), Path("/"))
        return None if os.access(up, os.W_OK | os.X_OK) else f"{p} doesn't exist, and you can't write in {up}."
    except OSError as e:
        return f"You can't use {p}: {e.strerror or e}."


def ensure_restic_password_file(
    slug: str, custom_pass_file: str = "", raw_password: str = "", generate_if_missing: bool = True
) -> Path:
    """Shared by Restic, Borg, Kopia and encrypted tar jobs.

    generate_if_missing=False is used when importing an existing repository: inventing a
    random password there would just lock the job out of its own backups.
    """
    RESTIC_SECRETS_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    if custom_pass_file:
        p = Path(os.path.expanduser(custom_pass_file))
        if raw_password or (not p.exists() and generate_if_missing):
            # A custom path that doesn't exist yet would make every restic call fail.
            p.parent.mkdir(parents=True, exist_ok=True)
            keep_old_password(p, raw_password)
            # (private from the start: a custom path may be in a folder others can read; and written whole, or not at all)
            ok, why = write_secret_file(str(p), (raw_password or secrets.token_urlsafe(32)) + "\n")
            if not ok:
                raise OSError(why)
        return p

    pass_path = RESTIC_SECRETS_DIR / f"{slug}.pass"
    if raw_password or (not pass_path.exists() and generate_if_missing):
        keep_old_password(pass_path, raw_password)
        ok, why = write_secret_file(str(pass_path), (raw_password or secrets.token_urlsafe(32)) + "\n")
        if not ok:
            raise OSError(why)
    return pass_path


def read_env_file(path: str) -> dict:
    """KEY=value lines of a private per-destination env file (e.g. your rest-server's login)."""
    out: dict[str, str] = {}
    try:
        for line in Path(os.path.expanduser(path)).read_text().splitlines() if path else []:
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                out[k.strip()] = shlex.split(v)[0] if v.strip() else ""
    except (OSError, ValueError):
        pass
    return out


def restic_literal(path: str) -> str:
    """A real file / folder name for restic's --include (a pattern there): [ ] * ? and \\ match themselves.
    Without this, restoring '/media/Movie (2020) [1080p]' matched nothing — and restic still said OK."""
    return re.sub(r"([\[\]*?\\])", r"\\\1", path)


def borg_fm_literal(path: str) -> str:
    """A real name in Borg's usual (fm:) pattern: [ * ? match themselves."""
    return re.sub(r"([\[*?])", r"[\1]", path)


# (a name Borg's usual exclude can't say exactly: one ending in a space — an exclude line is stripped — or with a line break)
BORG_INEXACT_RE = r"[\r\n\v\f\x1c-\x1e\x85\u2028\u2029]|\s$"


def borg_exact_exclude(path: str) -> str:
    """That one path and what's in it, nothing else, as a Borg regex (checked with borg 1.2.8: "trail " left out, "trail" and
    "trailX" kept). Borg matches paths without their first /; control characters are written as \\xHH, so the line stays one."""
    body = "".join(f"\\x{ord(c):02x}" if ord(c) < 0x20 else f"\\u{ord(c):04x}" if c in "\x85\u2028\u2029" else re.escape(c)
                   for c in path.lstrip("/"))
    return f"re:^{body}$"


def path_as_exclude(kind: str, path: str, source: str = "") -> str:
    """A real file or folder as an exclude: [ ] * ? and \\ in its name match themselves, in each tool's own way. ('Film [2020]'
    left out 'Film 2' instead, and itself stayed in every backup.) source: the job's folder it's in."""
    if kind == "borg" and path.startswith("/") and re.search(BORG_INEXACT_RE, path):
        return borg_exact_exclude(path)
    head = source.rstrip("/") if kind in ("kopia", "tar") and source and path.startswith(source.rstrip("/") + "/") else ""
    rest = path[len(head):]      # (Kopia's and tar's rules are made by looking for the job's folder at the start, as it is)
    rest = borg_fm_literal(rest) if kind == "borg" else restic_literal(rest)
    # (excludes are kept one per line, without spaces around them: such a character matches as "any one")
    return head + re.sub(r"[\r\n\v\f\x1c-\x1e\x85\u2028\u2029]|\s$", "?", rest)


def restic_not_read(stderr: str) -> str:
    """The line in which restic says it left a snapshot out because it couldn't read it ("" = none): it skips such a snapshot, and still ends
    with 0. (A cache folder it can't make isn't that.)"""
    for ln in (stderr or "").splitlines():
        low = ln.lower()
        if low.startswith("ignoring ") or ("permission denied" in low and re.search(r"<?(snapshot|index|key|data|lock|config)s?[/>]", low)
                                           and "cache" not in low):
            return ln.strip()[:200]
    return ""


def restic_repo_not_yours(repo: str) -> str:
    """Why a repository on this computer can't be used as you, with the fix ("" = it can, or it isn't on this computer): files of it
    root wrote. restic tries such a file for a minute, skips it and ends well."""
    top = repo[6:] if repo.startswith("local:") else repo
    if not top.startswith("/"):
        return ""
    # (only the repository's own parts: a disk's lost+found beside them is always root's)
    parts = [p for p in (os.path.join(top, x) for x in ("config", "keys", "snapshots", "index", "data", "locks")) if os.path.lexists(p)]
    if not parts:
        return ""
    _rc, out = _run_quiet(["find", *parts, "(", "!", "-readable", "-o", "-type", "d", "!", "-writable", ")", "-print", "-quit"], timeout=300)
    bad = (out.splitlines() or [""])[0]
    if not bad.startswith("/"):
        return ""
    what = "can read it but not write to it" if os.access(bad, os.R_OK) else "can't read all of it"
    return (f"you {what} ({bad} belongs to root?). Make it all "
            f"yours, right before you try again: sudo chown -R \"$USER\": {shlex.quote(top)}")


def restic_repos(job: dict) -> list[dict]:
    """The job's repositories: the main one first, then any extra destinations."""
    main = {"repo": job["repo"], "password_file": job.get("password_file", ""),
            "import_existing": bool(job.get("import_existing")), "append_only": bool(job.get("append_only")),
            "disabled": bool(job.get("disabled")), "tag": job.get("tag", ""), "env_file": job.get("env_file", ""),
            "prune_tags": list(job.get("prune_tags") or [])}
    # (a converted Backrest plan: its snapshots' host name, and its hourly / "last N" rules — only when the job has
    # them: tar jobs read the same list, and a "keep_last" of 0 there would mean "keep 1" instead of their default)
    for k in ("host", "keep_hourly", "keep_last"):
        if job.get(k):
            main[k] = job[k]
    return [main] + [r for r in job.get("extra_repos", []) if r.get("repo")]


# Network and cloud mounts inside the folders being backed up are left out at run time: an rclone / sshfs / NFS /
# SMB mount under ~/ would otherwise make every backup download (and store) that whole remote drive. Local disks
# mounted there are kept. A folder that IS such a mount (you chose to back it up) is backed up as asked.
# One rule for a folder that's away or empty, for restic, Borg, Kopia, tar, Backrest plans and Proxmox Backup jobs (the owner,
# 2026-12-16): nothing old is removed until it's back or taken out, unless the job chose otherwise (AWAY_DAYS: ⚙️ Advanced).
AWAY_BASH = r"""
# A folder that was away (or all of them empty) is back: the newest backups don't hold its files, so cleaning up at once
# could remove the last one that does. So: since when, per destination, and then compared with the backup from before.
bm_since_add() {   # FILE LAST_SEEN FOLDER → notes it once: "last run it had files <tab> this run's start <tab> folder"
    local L TAB=$'\t'; L=$(bm_since_lines "$1" "$3")
    if [[ -n "$L" ]]; then
        [[ "$L" == *"$TAB?"* ]] || return 0
        bm_since_drop "$1" "$3"      # (only a "maybe": it's away for certain now)
    fi
    printf '%s\t%s\t%s\n' "${2:-0}" "$BM_T0" "$3" >> "$1"
}
bm_since_maybe() {   # FILE LAST_SEEN FOLDER → it's there now; was it away in between? (a note of an older version: see bm_before)
    [[ -n "$(bm_since_lines "$1" "$3")" ]] || printf '%s\t?%s\t%s\n' "$2" "$BM_T0" "$3" >> "$1"
}
bm_since_lines() {   # FILE FOLDER… → its lines about those folders (one taken out of the job isn't compared)
    local F="$1" L S TAB=$'\t'; shift
    [[ -s "$F" ]] || return 0
    while IFS= LC_ALL=C read -r L; do
        for S; do [[ "${L#*"$TAB"*"$TAB"}" == "$S" ]] && { printf '%s\n' "$L"; break; }; done
    done < "$F"
    return 0      # (else a last line about another folder made the answer look like a failure)
}
bm_since_drop() {   # FILE FOLDER: without its line
    local L OUT="" TAB=$'\t'
    while IFS= LC_ALL=C read -r L; do [[ "${L#*"$TAB"*"$TAB"}" == "$2" ]] || OUT+="$L"$'\n'; done < "$1"
    printf '%s' "$OUT" > "$1"
}
bm_away_over() {   # FILE FOLDER… → true: clean up although these are away or empty (AWAY_DAYS: 0 = never, -1 = always, else after that many days)
    local F="$1" S W; shift
    (( ${AWAY_DAYS:-0} < 0 )) && return 0
    (( ${AWAY_DAYS:-0} > 0 && $# )) || return 1
    for S; do
        W=$(bm_since_lines "$F" "$S" | head -n 1 | cut -f2)
        [[ "$W" =~ ^[0-9]+$ ]] && (( W <= BM_T0 - AWAY_DAYS * 86400 )) || return 1
    done
}
bm_before() {   # LAST_SEEN SINCE, "time <tab> id" lines on stdin → the backup of the last run that saw the files: the first one
    # since LAST_SEEN, else (that run failed here, or it's not known) the newest from before SINCE
    # ("?SINCE": only when a run in between made one without the folder. "eLAST_SEEN": noted at that run's end, not at its start)
    # (two runs within one second: neither finds one, so the first from that very second is taken)
    awk -F'\t' -v t="$1" -v s="$2" 'BEGIN { maybe = sub(/^[?]/, "", s); e = sub(/^e/, "", t); t += 0; s += 0 }
        $1 < s { if (t > 0 && $1 >= t + e) { n++; if (a == "" || $1 < at) { a = $2; at = $1 } } else if (b == "" || $1 >= bt) { b = $2; bt = $1 } }
        $1 == s && t > 0 && !e && !maybe && c == "" { c = $2 }
        END { if (maybe && n < 2 - e) exit; if (e && b != "") a = b; print (a != "" ? a : b != "" ? b : c) }'
}
"""
NET_MOUNTS_BASH = "\n" + CLOCK_BASH + r"""
BM_T0=$(date +%s)   # (when this run began)
bm_dests_inside() {   # bm_dests_inside FOLDER… → this job's own repositories inside them, one per line
    # (saved into itself, a repository grows by the whole of itself at every run)
    local S R RS RR
    for S; do
        RS=$(realpath -m -- "$S" 2>/dev/null) || continue
        for R in "${REPOS[@]}" "${DESTS[@]}"; do      # (tar calls them DESTS)
            R="${R#local:}"
            [[ "$R" == /* ]] || continue
            RR=$(realpath -m -- "$R" 2>/dev/null) || continue
            [[ "$RR" == "${RS%/}"/* ]] && printf '%s\n' "${S%/}/${RR#"${RS%/}"/}"
        done
    done
    return 0
}
bm_net_mounts() {   # bm_net_mounts FOLDER… → network / cloud mounts inside them, one per line
    local S M T
    command -v findmnt >/dev/null 2>&1 || return 0
    findmnt -rn -o TARGET,FSTYPE 2>/dev/null | while LC_ALL=C read -r M T; do
        M=$(printf '%b' "$M")   # (findmnt -r writes a space as \x20)
        case "$T" in
            fuse.rclone|fuse.sshfs|fuse.s3fs|fuse.gcsfuse|fuse.goofys|fuse.davfs|davfs|nfs|nfs4|cifs|smb3|\
            fuse.glusterfs|glusterfs|ceph|fuse.ceph|9p|fuse.onedriver|fuse.mega*|fuse.google-drive-ocamlfuse|\
            vboxsf|fuse.vmhgfs-fuse|virtiofs|smbfs|fuse.gvfsd-fuse|fuse.kio-fuse|fuse.blobfuse2|\
            fuse.mountpoint-s3|fuse.juicefs|afs|lustre) ;;
            *) continue ;;
        esac
        for S in "$@"; do
            local G="${S%/}"
            S=$(realpath -m -- "$S" 2>/dev/null || printf '%s' "$S"); S="${S%/}"   # (findmnt names real paths)
            # …but the backup walks the folder as you gave it (a symlinked source): name it that way
            [[ "$M" == "$S"/* ]] && printf '%s\n' "$G${M#"$S"}"
        done
    done | sort -u
}
bm_literal() { printf '%s' "$1" | sed 's/[][*?\\]/\\&/g'; }   # a path as a restic pattern that means only itself
bm_release_held() {   # bm_release_held "TAGS" due|all → "RELEASED LEFT"; due: only those whose day has passed (or whose hold was taken off by hand)
    local T L ID U W N=0 LEFT=0 BAD=0 RM X
    for T in $1; do
        L=$(restic "${BM_RF[@]}" --no-lock snapshots --tag "$T" "${BM_HOSTF[@]}" --json 2>>"${RUN_LOG:-/dev/null}") || { BAD=1; LEFT=$((LEFT + 1)); continue; }
        while LC_ALL=C read -r W ID U; do
            [[ "$W" == keep ]] && { LEFT=$((LEFT + 1)); continue; }
            [[ -n "$ID" ]] || continue
            RM=(); for X in $U; do RM+=(--remove "$X"); done
            if restic "${BM_RF[@]}" "${RL[@]}" tag "${RM[@]}" "$ID" >>"${RUN_LOG:-/dev/null}" 2>&1; then N=$((N + 1)); else BAD=1; LEFT=$((LEFT + 1)); fi
        done < <(python3 -I -c 'import json, re, sys
for x in json.load(sys.stdin) or []:
    u = sorted(t for t in x.get("tags") or [] if re.fullmatch(r"bm-until-[0-9]{8}", t))
    h = "bm-held" in (x.get("tags") or [])
    if u or h:
        go = sys.argv[1] == "all" or not h or (u and u[-1][9:] < sys.argv[2])
        print("go" if go else "keep", x["id"], *(u + ["bm-held"] * h))' "$2" "$( (( ${BM_CLOCK:-0} )) && echo 00000000 || date +%Y%m%d)" <<<"$L")      # (a date that just jumped: no day has passed yet)
    done
    echo "$N $LEFT"
    return $BAD
}
bm_last2() {   # bm_last2 TAG [COMPARED] → this computer's two newest snapshots of the tag (older first), whatever folders each had
    # (COMPARED: the one the last comparison was made with. Then that one instead of the second newest: a run cut off before it compared,
    # or whose comparison failed, left one in between that lacks the files too. Marking one to keep gives it a new id: "original" knows it)
    # (by the moment each was made — compared as times, not text: an autumn clock change would misorder text)
    restic --no-lock snapshots --tag "$1" "${BM_HOSTF[@]}" --json 2>/dev/null | python3 -I -c 'import json, re, sys
from datetime import datetime
def when(x):
    try:
        return datetime.strptime(re.sub(r"\.\d+", "", x.get("time", "")), "%Y-%m-%dT%H:%M:%S%z").timestamp()
    except ValueError:
        return 0
s = sorted(json.load(sys.stdin) or [], key=when)
c = sys.argv[1]
was = [x for x in s[:-1] if c and (x["id"].startswith(c) or str(x.get("original") or "").startswith(c))]
print("\n".join((x.get("short_id") or x["id"][:8]) for x in (was[-1:] + s[-1:] if was else s[-2:])))' "${2:-}" 2>/dev/null
}
""" + AWAY_BASH + r"""bm_snap_times() {   # TAG → this computer's snapshots of it, "time <tab> id" lines; false when it couldn't be asked
    local J; J=$(restic "${BM_RF[@]}" --no-lock snapshots --tag "$1" "${BM_HOSTF[@]}" --json 2>/dev/null) || return 1
    python3 -I -c 'import json, re, sys
from datetime import datetime
for x in json.load(sys.stdin) or []:
    t = re.sub(r"[.][0-9]+", "", x.get("time", "")).replace("Z", "+00:00")
    print(int(datetime.fromisoformat(t).timestamp()), x["id"], sep="\t")' <<<"$J" 2>/dev/null
}
bm_back_hold() {   # TAG DAYS, the lines (bm_since_lines) on stdin → 0: no file of those folders is missing; 1: some are, and the
    # snapshot from before is marked to be kept (DAYS below 0: only not thinned now); 2: couldn't look or mark. BACK_N, BACK_IDS
    local LIST NEW L T S F ID N OUT RC=1
    local -a LN=() HT=(--add bm-held); local -A HOLD=()
    BACK_N=0; BACK_IDS=""
    mapfile -t LN
    LIST=$(bm_snap_times "$1" </dev/null) || return 2
    NEW=$(sort -n <<<"$LIST" | tail -n 1 | cut -f2)
    OUT=$(mktemp) || return 2
    for L in "${LN[@]}"; do
        IFS=$'\t' read -r T S F <<<"$L"
        ID=$(bm_before "$T" "$S" <<<"$LIST")
        [[ -n "$ID" && "$ID" != "$NEW" ]] || continue
        F="${F%/}/"; [[ -n "${BM_BACK_ALL:-}" ]] && F=""       # (a plan on container paths: its names aren't these)
        if restic "${BM_RF[@]}" --no-lock diff "$ID" "$NEW" </dev/null >"$OUT" 2>/dev/null; then
            N=$(F="$F" LC_ALL=C awk 'BEGIN { p = ENVIRON["F"] } /^-/ { x = $0; sub(/^-[ ]+/, "", x); if (x !~ /[/]$/ && (p == "" || index(x, p) == 1)) n++ } END { print n + 0 }' "$OUT")
            (( N )) || continue
            BACK_N=$((BACK_N + N))
        fi      # (couldn't be compared: kept, to be safe)
        HOLD[$ID]=1
    done
    rm -f -- "$OUT"
    (( ${#HOLD[@]} )) || return 0
    for ID in "${!HOLD[@]}"; do BACK_IDS+="${BACK_IDS:+ }${ID:0:8}"; done
    (( $2 < 0 )) && return 1
    (( $2 > 0 )) && HT+=(--add "bm-until-$(date -d "$2 days" +%Y%m%d)")
    for ID in "${!HOLD[@]}"; do restic "${BM_RF[@]}" "${RL[@]}" tag "${HT[@]}" "$ID" </dev/null >>"${RUN_LOG:-/dev/null}" 2>&1 || RC=2; done
    # (restic gives a snapshot a new id when its tags change: the alert names the ids that are there now — found again by their time.
    # It named the old ones, which no list showed any more)
    local AFTER NID
    if AFTER=$(bm_snap_times "$1" </dev/null); then
        BACK_IDS=""
        for ID in "${!HOLD[@]}"; do
            T=$(awk -F'\t' -v id="$ID" '$2 == id { print $1; exit }' <<<"$LIST")
            NID=$(awk -F'\t' -v t="$T" '$1 == t { print $2; exit }' <<<"$AFTER")
            NID="${NID:-$ID}"; BACK_IDS+="${BACK_IDS:+ }${NID:0:8}"
        done
    fi
    return $RC
}
bm_clock_odd() {   # stdin: the tool's own JSON list → the newest one dated after now (10 minutes' grace), as "id date"; else nothing
    # (a clock that was ahead for a while, or is behind now: "keep the newest" then keeps the wrong ones, and each new backup was
    # deleted in the run that made it, with a tick)
    python3 -I -c 'import json, re, sys, time
from datetime import datetime
best = (0, "", "")
def walk(v):
    global best
    if isinstance(v, list):
        for x in v: walk(x)
    elif isinstance(v, dict):
        t = str(v.get("time") or v.get("startTime") or v.get("start") or "")
        m = re.match(r"(\d{4}-\d\d-\d\d)[T ](\d\d:\d\d:\d\d)(?:[.]\d+)?(Z|[+-]\d\d:\d\d)?", t)
        if m:
            z = (m.group(3) or "").replace("Z", "+00:00")
            e = datetime.fromisoformat(m.group(1) + "T" + m.group(2) + z).timestamp()
            if e > best[0]: best = (e, str(v.get("short_id") or v.get("archive") or v.get("id") or "")[:60], m.group(1) + " " + m.group(2))
        for k in ("archives", "snapshots"): walk(v.get(k))
try: walk(json.load(sys.stdin))
except ValueError: pass
if best[0] > time.time() + 600: print(best[1], best[2])' 2>/dev/null
}
bm_keep_none() {   # true when every "keep" number is 0 (or empty): that's no rule at all — everything is kept. restic itself
    # says so only without --keep-tag; with it, it removed EVERY snapshot that isn't held (pass 3 of 2026-12-15)
    local n
    for n in "$@"; do [[ "${n:-0}" =~ ^0+$ ]] || return 1; done
    return 0
}
bm_k() {   # a "keep" number for restic: -1 (keep all) is 'unlimited' to restic 0.16+; older restic took -1 but then
    # forgot snapshots it should have kept (restic #2565) — so there a number no schedule reaches
    # (the keep options' own wording: other help lines say 'unlimited' too — --max-unused, --limit-download — and
    # are in older restic, which refuses '--keep-daily unlimited')
    if [[ "$1" == -1 ]]; then restic forget --help 2>&1 | grep -q "keep-last.*unlimited" && echo unlimited || echo 999999
    else echo "${1:-0}"; fi
}
# (old snapshots: only this computer's — another computer backing up into the same repository with the same job name
# keeps its own; snapshots from this computer under an earlier name are left alone, never thinned by mistake)
BM_HOST=$(hostname 2>/dev/null || uname -n)
BM_HOSTF=(); [[ -n "$BM_HOST" ]] && BM_HOSTF=(--host "$BM_HOST")   # (no name found: no filter — rather than thinning nothing)
"""


# "Login refused", as the tools write it, and never read out of a file's or folder's name ("room-403", "forbidden plants"): names are taken out of a
# line first, then it's matched. One list for the scripts (sed -E, grep -iE) and the app's own hints (Python): only syntax all three know.
NAMES_OUT = [
    (r'HTTP/[0-9.]+', 'HTTP'), (r'\((401|403)/', r'(status \1 '),      # ("HTTP/1.1 403", Dropbox's "(401/expired_access_token)": no paths)
    (r'((expired|invalid)_access_token)/', r'\1 '),                    # (Dropbox again: "invalid_access_token/..")
    (r"""(\[Errno [0-9]+\] [^:]*): ['"].*""", r'\1'),                  # (Borg: "[Errno 13] Permission denied: 'a name'")
    (r'https?://[^ "]*', ''),
    (r"^tar: .*: ", "tar: "),                                          # ("tar: name: Cannot open: why")
    (r": (Failed|failed|Couldn't|couldn't|Can't|can't|error reading|Not) ", r": |\1 "),
    (r'(ERROR|NOTICE) *: [^|]*[|]', r'\1 : '),                         # (rclone: "ERROR : name: Failed to copy: why")
    (r'"[^" ][^"]*/[^"]*"', '""'),                                     # (a quoted path; a quoted reason stays)
    (r"""(^|[ '"=(])/[^:]*""", r'\1'),                                 # (a full path, spaces and all, ends at the ":" before the reason)
    (r'[^ :"(]*/[^ :"]*', ''),                                         # (the rest: one word with a / in it)
]
LOGIN_REFUSED = (r'(status|code|error|response|http|returned)[ :="(]*(401|403)([^a-z0-9_/-]|$)|b2_[a-z_]+: (401|403)|unauthori[sz]ed|'
                 r'([:(] *| is )forbidden|(401|403)[ :]+forbidden|access ?denied|invalid_grant|: (401|403)$|InvalidAuthenticationToken|: unauthenticated|'
                 r'tokens? (has |is |was )?(been )?(expired|revoked)|authentication failed|InvalidAccessKeyId|SignatureDoesNotMatch|bad_auth_token|'
                 r'expired_((access|auth)_)?token|invalid_access_token')


def names_taken_out(text: str) -> str:
    """Each line of a tool's output without the file names and paths in it (NAMES_OUT)."""
    out = []
    for ln in (text or "").splitlines():
        for pat, rep in NAMES_OUT:
            ln = re.sub(pat, rep, ln, count=1 if "|" in rep else 0)
        out.append(ln)
    return "\n".join(out)


# bm_why's reasons → what to do now, said at the end of the alert (read on a phone, away from the app: where to go, not only what's wrong).
# The words on the left are bm_why's own; "" = nothing to do. tests/test_next_steps.py checks that each reason is here. First match first, two at most
NEXT_STEPS = [
    ("ost key verification failed", "The server isn't the one this computer knows. Did you reinstall it? Then connect once in a terminal (ssh USER@SERVER) "
                                    "and read what it says. If you didn't, find out why first."),
    ("(wrong or missing drive)", "Plug in the right drive, then run the job again."),
    ("wrong password (", "The backups in there aren't touched. Enter on the job › 🔑 Password & keys, and give it the right one."),
    ("no space left there (", "Make room there, or keep fewer old versions (✏️ Edit on the job)."),
    ("not allowed to write or read there (", "Look at who owns that folder (🔐 Ownership & Permissions), and if the drive has become read-only: "
                                             "that can mean that it's failing."),
    ("locked by another run - ", ""),
    ("login rejected - ", "Reconnect it: ☁️ Sync & Cloud › Rclone: Remotes › Enter on it. Then run the job once by hand."),
    ("can't reach it - ", "Is the drive plugged in, the server on, the network up? A job on a schedule tries again by itself."),
    ("no repository there - ", "Is the right drive plugged in, or the server's drive mounted? Don't make a new repository: the old one is most likely still there."),
    ("the repository there is damaged (", "Delete nothing. Look at that drive's health first (🩺 Disk Health)."),
    ("it got stuck and was stopped (", "Does this computer have free space, and do that drive, server and network answer? Then run the job again."),
    ("a folder or file isn't there (", "Is a drive not mounted, or was a folder moved? Look at the job's folders (✏️ Edit)."),
]
NEXT_BASH = (r"""
bm_next() {   # bm_next TEXT → what to do about the reasons in it: "👉 …" lines, two at most
    local I N=0
    local -a WORDS=(@@WORDS@@) STEPS=(@@STEPS@@)
    for I in "${!WORDS[@]}"; do
        [[ "$1" == *"${WORDS[I]}"* ]] || continue
        printf '👉 %s\n' "${STEPS[I]}"; N=$((N + 1)); (( N < 2 && I > 0 )) || return 0      # (a server that isn't itself: that alone)
    done
    return 0
}
bm_step() {   # → the same for what this run's log says last, with an empty line before it (an alert sent before the run's own summary:
    # the summary is held back then, as a repeat)
    local S; S=$(bm_next "$(bm_why "$RUN_LOG" "${RUN_SEG:-1}")"); [[ -z "$S" ]] || printf '\n\n%s' "$S"
}
""".replace("@@WORDS@@", " ".join(shlex.quote(w) for w, s in NEXT_STEPS if s))
             .replace("@@STEPS@@", " ".join(shlex.quote(s) for _w, s in NEXT_STEPS if s)))


# why a run failed, in plain words — read from the tool's own output for that one destination (the matched line is
# kept in brackets, so nothing is hidden); and which files couldn't be read
WHY_BASH = r"""
bm_why() {   # bm_why LOGFILE [FIRST_LINE] → why it failed, in plain words
    local T L
    T=$(tail -n +"${2:-1}" "$1" 2>/dev/null | tail -n 400)
    declare -F bm_hide_pw >/dev/null && T=$(bm_hide_pw <<<"$T")
    # only lines that report a problem (never progress, statistics or "copied x" lines: a file called "forbidden"
    # or "401 files" mustn't decide the reason); the LAST one wins: after retries, that's the final cause
    local E
    E=$(grep -vE '^\[|^ *[0-9.]+ *(B|KiB|MiB|GiB|TiB)|INFO *:|NOTICE *: ([^F]|F[^a]|Fa[^i]|Fai[^l]|Fail[^e]|Faile[^d]|Failed[^ ]|Failed [^t])|Transferred:|Checks:|Elapsed time|^[<>.ch*][fdLDS]' <<<"$T" |
        grep -iE 'error|fatal|fail|denied|refused|unable|cannot|can.t|couldn.t|invalid|expired|forbidden|unauthori[sz]ed|no space|quota|timed out|timeout|no such|not found|does not exist|lock|not (been )?initiali[sz]ed|(status|code|response|http)[ :="(/0-9.]*[ (:"=](401|403)([^a-z0-9_/-]|$)|unreachable|reset by peer')
    E=$(grep -vE '^(sys\.argv|Platform|SSH_ORIGINAL_COMMAND|Borg|PID|Linux): ' <<<"$E")     # (what Borg prints about itself)
    # (the watchdog's own words, last of all: its "is the disk full?" was taken for what restic said)
    local STUCK; STUCK=$(grep -oE 'ERROR: no progress for [0-9]+ minutes in .*' <<<"$E" | grep -v 'Not stopped: ' | tail -n 1 | cut -c8-400)
    E=$(grep -v 'ERROR: no progress for [0-9]* minutes in ' <<<"$E")
    _bm_pick() { grep -iE -- "$1" <<<"$E" | tail -n 1 | sed -E 's/^[^A-Za-z]*(ERROR|NOTICE|INFO|Fatal)? *:? *//' | cut -c1-160; }
    _bm_login() {   # the last line that says the login was refused (looked for with the names of files and folders taken out of it)
        local N; N=$(sed -E @@NAMES_OUT@@ <<<"$E" | grep -niE -- @@LOGIN_REFUSED@@ | tail -n 1 | cut -d: -f1)
        [[ -n "$N" ]] && E=$(sed -n "${N}p" <<<"$E") _bm_pick ''
    }
    if L=$(grep -E '^ERROR: Path [12] \(.*(went away while it ran|looked at after the run)' <<<"$E" | tail -n 1 | cut -c8-400); [[ -n "$L" ]]; then
        echo "$L"     # (a sync's own words: what the tool said about it are only the consequences)
    elif L=$(_bm_pick 'wrong password|no key found|incorrect passphrase|passphrase.*(incorrect|wrong)|invalid (repository )?password|password is incorrect'); [[ -n "$L" ]]; then
        echo "wrong password ($L)"
    elif L=$(_bm_pick 'no space left|quota exceeded|insufficient (free )?(storage|space)|storage quota|disk full|ENOSPC|not enough (free )?space'); [[ -n "$L" ]]; then
        echo "no space left there ($L)"
    elif L=$(_bm_pick '(unable to create lock|Failed to create/acquire the lock).*(permission denied|read-only|operation not permitted|Errno 13|Errno 30)'); [[ -n "$L" ]]; then
        # (a read-only drive fails at "unable to create lock … permission denied" — that's not "locked")
        echo "not allowed to write or read there ($L)"
    elif L=$(_bm_pick 'already locked|repository is locked|lock.*(held|timeout)|Failed to create/acquire the lock'); [[ -n "$L" ]]; then
        echo "locked by another run - it goes ahead next time; a lock left by a stopped run is removed on its own ($L)"
    elif L=$(_bm_login); [[ -n "$L" ]]; then
        echo "login rejected - it may have expired: reconnect the remote ($L)"
    elif L=$(_bm_pick 'connection refused|no route to host|timed out|could not resolve|no such host|network is unreachable|connection reset|i/o timeout|temporary failure in name resolution|host key verification failed'); [[ -n "$L" ]]; then
        echo "can't reach it - network, server or drive not available ($L)"
    elif L=$(_bm_pick 'repository does not exist|unable to open config file|Is there a repository at|not a valid repository|Repository .* does not exist|repository not initiali[sz]ed|not (been )?initiali[sz]ed|not a borg repository'); [[ -n "$L" ]]; then
        echo "no repository there - wrong address, or not the right drive ($L)"
    elif L=$(_bm_pick 'permission denied|operation not permitted|read-only file system'); [[ -n "$L" ]]; then
        echo "not allowed to write or read there ($L)"
    elif L=$(_bm_pick 'Data integrity error'); [[ -n "$L" ]]; then
        echo "the repository there is damaged ($L)"
    elif L=$(_bm_pick 'no such file or directory|does not exist|directory not found'); [[ -n "$L" ]]; then
        echo "a folder or file isn't there ($L)"
    elif [[ -n "$STUCK" ]]; then
        echo "it got stuck and was stopped ($STUCK)"
    elif L=$(tail -n 1 <<<"$E" | cut -c1-200); [[ -n "$L" ]]; then
        echo "$L"
    else
        echo "see the log for details"
    fi
}
bm_unreadable() {   # bm_unreadable LOGFILE [FIRST_LINE] → "N file(s) couldn't be read - e.g. …" (or nothing)
    local E
    mapfile -t E < <(tail -n +"${2:-1}" "$1" 2>/dev/null |
        grep -E '^error: (open|lstat|read|readdir|opendir|Readdirnames)|\[Errno [0-9]+\]|^E [^ ]+: .*(denied|error)|^tar: .*: (Warning: )?Cannot (open|stat|read|opendir|savedir)|does not exist, skipping|cannot be accessed, skipping|Error when processing "' | head -n 200)
    (( ${#E[@]} == 0 )) && return 0
    local M; M=$(printf '%s\n' "${E[@]}" | grep -m1 -E 'does not exist, skipping|cannot be accessed, skipping')
    # (restic skips a source folder that's gone and backs up the rest — said first: a whole folder missing)
    [[ -n "$M" ]] && { echo "a source folder is missing or can't be opened - $(printf '%s' "$M" | cut -c1-150)"; return 0; }
    echo "${#E[@]} file(s) couldn't be read - e.g. $(printf '%s' "${E[0]}" | sed -E 's/^error: //' | cut -c1-150)"
}
"""
WHY_BASH = WHY_BASH.replace("@@LOGIN_REFUSED@@", shlex.quote(LOGIN_REFUSED)).replace("@@NAMES_OUT@@", " ".join(
    "-e " + shlex.quote(f"s~{p}~{r}~" + ("" if "|" in r else "g")) for p, r in NAMES_OUT))
WHY_BASH += NEXT_BASH


# what a run did NOT back up, and why: a report file per run that skipped something (attached to its ⚠️ alert), read
# from the tool's own messages (restic, Borg, tar, Kopia). A job keeps its newest SKIPPED_KEEP reports, none older than
# SKIPPED_DAYS days; a run that skips nothing removes all of that job's reports (the problem is gone).
SKIP_REPORT_BASH = r"""
bm_skip_items() {   # stdin: a run's log → "kind<TAB>path<TAB>message" per item the tool left out
    # (BM_SKIP_BASE: the folder tar's relative names start from; a source folder itself gone = "missing", not "harmless")
    local SRCS=""; [[ -n "${SOURCE_DIRS[*]:-}" ]] && SRCS=$(printf '%s\n' "${SOURCE_DIRS[@]}")
    awk -v OFS='\t' -v base="${BM_SKIP_BASE:-}" -v srcs="$SRCS" -v under="${BM_SKIP_UNDER:-}" '
    BEGIN { n = split(srcs, a, "\n"); for (k = 1; k <= n; k++) if (a[k] != "") { q = a[k]; sub(/\/+$/, "", q); SRC[q] = 1 }
            nu = split(under, u, "\n"); for (k = 1; k <= nu; k++) { q = u[k]; sub(/\/+$/, "", q); if (q != "") UND[++nund] = q } }
    function inside(p,  k) { if (!nund) return 1; for (k = 1; k <= nund; k++) if (p == UND[k] || index(p, UND[k] "/") == 1) return 1; return 0 }
    function cls(m,  l) { l = tolower(m)
        if (l ~ /does not exist, skipping|cannot be accessed, skipping/) return "missing"
        if (l ~ /permission denied|operation not permitted|errno 13\]|errno 1\]/) return "denied"
        if (l ~ /input\/output error|errno 5\]|bad message|structure needs cleaning/) return "ioerr"
        if (l ~ /file changed as we read it|changed while/) return "changed"
        if (l ~ /no such file|errno 2\]|vanished|file removed before we read it/) return "gone"
        return "other" }
    function out(p, m,  c) { gsub(/\t/, " ", p); gsub(/\t/, " ", m); if (p != "" && p !~ /^\//) p = base "/" p
        if (p == "") return
        if (!inside(p)) return     # (a sync: only its source side — a write error at the destination is no unreadable source file)
        c = cls(m); if (c == "gone" && (p in SRC)) c = "missing"
        print c, p, m }
    # restic: "error: <what it did> /path: <why>" — the wording of <what> changes between versions ("open", "lstat",
    # "openfile for readdirnames failed: open", "readdirnames /x failed: …"): the first full path is the item
    /^error: .*\/[^:]*: / { r = $0; sub(/^error: /, "", r); j = match(r, /\/[^:]*: /)
        q = substr(r, RSTART, RLENGTH - 2); sub(/ failed$/, "", q); out(q, substr(r, RSTART + RLENGTH)); next }
    # (anchored at the start: the log lines of the job itself quote these messages, and must never count as items)
    /^\/.* (does not exist|cannot be accessed), skipping$/ { p = $0; sub(/ (does not exist|cannot be accessed), skipping$/, "", p)
        out(p, $0); next }
    /^\/[^\t]*: .*\[Errno [0-9]+\]/ { j = index($0, ": "); if (j > 1) out(substr($0, 1, j - 1), substr($0, j + 2)); next }
    /^tar: .*: (Warning: )?Cannot (open|stat|read|opendir|savedir|readlink): / { r = $0; sub(/^tar: /, "", r)
        j = match(r, /: (Warning: )?Cannot [a-z]+: /); out(substr(r, 1, j - 1), substr(r, j + 2)); next }
    /^tar: .*: file (changed|removed before we read it)/ { r = $0; sub(/^tar: /, "", r); j = match(r, /: file /)
        out(substr(r, 1, j - 1), substr(r, j + 2)); next }
    # rclone: "ERROR : name: Failed to copy: failed to open source object: open /full/path: permission denied"
    # (and a folder it cannot open: "ERROR : dir: failed to open directory "dir": open /full/dir: permission denied";
    # the path runs to the LAST ": " — a name may hold one)
    / ERROR : .*(: Failed to (copy|move|sync|read)|failed to open directory|error reading source directory).* open \/.*: / {
        r = $0; sub(/^.* open \//, "/", r); i = 0; t = r
        while ((j = index(t, ": ")) > 0) { i += j; t = substr(t, j + 1) }
        out(substr(r, 1, i - 1), substr(r, i + 2)); next }
    # rsync: send_files failed to open "/full/path": Permission denied (13) / opendir "/x" failed: …
    /^rsync: .*(failed to open|opendir|readlink|readdir|link_stat) "\/[^"]*"/ { j = match($0, /"\/[^"]*"/)
        q = substr($0, RSTART + 1, RLENGTH - 2); r = substr($0, RSTART + RLENGTH); sub(/^( failed)?: */, "", r)
        out(q, r); next }
    # (Kopia 0.2x: which folder it is at, then "Error when processing "name": why" — the name from that folder)
    /Snapshotting [^ ]+@[^ ]+:\// { KB = $0; sub(/^.*Snapshotting [^ ]+@[^: ]+:/, "", KB); sub(/ \.\.\.$/, "", KB); next }
    /Error when processing "/ { r = $0; sub(/^.*Error when processing "/, "", r); j = index(r, "\": ")
        if (j > 1) { q = substr(r, 1, j - 1); if (KB != "" && q !~ /^\//) q = KB "/" q; out(q, substr(r, j + 3)) }; next }
    /^E [^ ]+: .*(denied|error)/ { r = $0; sub(/^E /, "", r); j = index(r, ": "); out(substr(r, 1, j - 1), substr(r, j + 2)); next }
    '
}
bm_skip_report() {   # bm_skip_report DIR KEY "WHAT" LOGFILE [FIRST_LINE] → a report (BM_SKIP_FILE, BM_SKIP_N); 1 = nothing skipped
    local D="$1" K="$2" W="$3" L="$4" F="${5:-1}" ITEMS R C P M S I O N=0
    BM_SKIP_FILE=""; BM_SKIP_N=0
    ITEMS=$(tail -n +"$F" "$L" 2>/dev/null | bm_skip_items | sort -t "$(printf '\t')" -k2,2 -u | head -n 100000)
    [[ -n "$ITEMS" ]] || return 1
    mkdir -p -- "$D" && chmod 700 -- "$D" 2>/dev/null   # (file names can be private: only you read this folder)
    R="$D/$K--$(date +%Y-%m-%d_%H-%M-%S).txt"
    BM_SKIP_N=$(printf '%s\n' "$ITEMS" | wc -l)
    {
        echo "backupmanager - what was NOT backed up, and why"
        echo "Job:      $W"
        echo "Computer: $(uname -n) - $(date '+%Y-%m-%d %H:%M')"
        echo "The backup itself was made: everything else is in it. $BM_SKIP_N item(s) are not:"
        for C in denied ioerr missing changed gone other; do
            S=$(printf '%s\n' "$ITEMS" | awk -F '\t' -v c="$C" '$1 == c')
            [[ -n "$S" ]] || continue
            echo
            case $C in
              denied)  if [[ $(id -u) == 0 ]]; then
                       echo "== Even root couldn't read these ($(wc -l <<<"$S")) =="
                       echo "Usually a network share that treats root as nobody (NFS root_squash) or a FUSE mount. Fix: back"
                       echo "them up on the computer that holds them, or allow this computer's root there."
                       else
                       echo "== You aren't allowed to read these ($(wc -l <<<"$S")) =="
                       echo "They belong to another user - usually root, often a Docker container running as root. A folder"
                       echo "here was left out with everything in it. Fix: run the container as you (user: / PUID), or back"
                       echo "these folders up with a job that runs as root. Then the next run takes them and this report goes."
                       fi ;;
              ioerr)   echo "== The disk couldn't read these ($(wc -l <<<"$S")) =="
                       echo "A read error usually means a failing disk or a damaged file system: look at Disks (health) soon."
                       echo "Keep the backups you have - an older one may still hold a good copy of these files." ;;
              missing) echo "== A folder you picked isn't there ($(wc -l <<<"$S")) =="
                       echo "Moved, renamed, or on a drive that isn't plugged in. Fix: plug it in, or edit the job's folders." ;;
              changed) echo "== Changed while being read ($(wc -l <<<"$S")) =="
                       echo "Saved as it was at that moment - it may be half-written (a database, a download). Pause what"
                       echo "writes it during the backup, or back it up from a snapshot (📸)." ;;
              gone)    echo "== Deleted or renamed while the backup ran ($(wc -l <<<"$S")) =="
                       echo "Mostly temporary files. If one you care about is listed, check it's still there - an earlier"
                       echo "backup may hold it." ;;
              other)   echo "== Other problems ($(wc -l <<<"$S")) ==" ;;
            esac
            printf '%s\n' "$S" | while IFS="$(printf '\t')" LC_ALL=C read -r _ P M; do
                N=$((N + 1))
                if [[ $C == denied && $N -le 5000 ]] && I=$(stat -c '%F|%U|%A' -- "$P" 2>/dev/null); then
                    I="${I/regular file/file}"; I="${I/directory/folder}"; O=$(cut -d'|' -f2 <<<"$I")
                    printf '  %s\n      %s, owner %s, permissions %s%s\n' "$P" "${I%%|*}" "$O" "${I##*|}" \
                        "$([[ $O == "$(id -un)" && $(id -u) != 0 ]] && echo " - yours, but locked: chmod u+r (folders: u+rx) fixes it")"
                else
                    printf '  %s\n      (%s)\n' "$P" "$M"
                fi
            done
        done
        echo
        echo "This report is in $D (kept: the newest @@KEEP@@ per job, at most @@DAYS@@ days)."
        echo "It's deleted on its own once a run of this job skips nothing."
    } > "$R" 2>/dev/null || { R=""; BM_SKIP_N=0; return 1; }
    chmod 600 -- "$R" 2>/dev/null
    BM_SKIP_FILE="$R"
    # rotation: this job's newest @@KEEP@@; anything in the folder older than @@DAYS@@ days (a removed job's too)
    ls -1t -- "$D/$K"--20[0-9][0-9]-*.txt 2>/dev/null | tail -n +$((@@KEEP@@ + 1)) | while IFS= LC_ALL=C read -r M; do rm -f -- "$M"; done
    find "$D" -maxdepth 1 -type f -name '*--20[0-9][0-9]-*.txt' -mtime +@@DAYS@@ -delete 2>/dev/null
    return 0
}
bm_skip_clear() {   # bm_skip_clear DIR KEY — a run that skipped nothing: this job's reports go (the problem is fixed)
    rm -f -- "$1/$2"--20[0-9][0-9]-*.txt 2>/dev/null; return 0
}
""".replace("@@KEEP@@", str(SKIPPED_KEEP)).replace("@@DAYS@@", str(SKIPPED_DAYS))


def generate_restic_backup_files(job: dict, state: dict) -> tuple[bool, str]:
    """Every file the job needs, written. A file that can't be written (a full disk, a folder that isn't writable) is (False, why) — never an
    error that ends whatever called it (a queue of runs, a timer switched on: r2-app-b-8)."""
    try:
        return _write_restic_backup_files(job, state)
    except OSError as e:
        return False, f"its files couldn't be written: {e.strerror or e}" + (f" ({e.filename})" if getattr(e, "filename", None) else "")


def _write_restic_backup_files(job: dict, state: dict) -> tuple[bool, str]:
    if all(r.get("disabled") for r in restic_repos(job)):
        # every destination switched off (left over from removing / splitting off the last one that was on): nothing
        # would ever run, and a single destination has no switch in the editor — the main one is on again
        job.pop("disabled", None)
    SCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
    RESTIC_LOGS_DIR.mkdir(parents=True, exist_ok=True)
    SYSTEMD_USER_DIR.mkdir(parents=True, exist_ok=True)

    slug = job["name"]
    script_path = SCRIPTS_DIR / f"restic-backup-{slug}.sh"
    service_path = SYSTEMD_USER_DIR / f"restic-backup-{slug}.service"
    timer_path = SYSTEMD_USER_DIR / f"restic-backup-{slug}.timer"

    pass_file = job["password_file"]
    sources = job_sources(job)
    repo = job["repo"]
    excludes = excl_list(job.get("excludes", ""))
    keep_daily = int(job.get("keep_daily", 7))
    keep_weekly = int(job.get("keep_weekly", 4))
    keep_monthly = int(job.get("keep_monthly", 6))
    keep_yearly = int(job.get("keep_yearly", 0) or 0)      # (0 = none — older jobs: as before)
    schedule = job.get("schedule", "daily").strip()
    discord_webhook = job_webhook_bash(state, job)   # read from the channel's private file at run time
    bm_tag_src = bm_tag_bash("Restic backup", slug)

    # (the folders and the excludes go into helper files beside the script, read by it as written: never quoted into it.
    # A name with a line break can't be one line of such a file — refused here, before anything is written)
    problem = line_break_problem([*sources, *excludes])
    if problem:
        return False, problem
    helpers = restic_helpers(job)
    timer_wanted = bool(job.get("timer_enabled", True))
    allow_init = "0" if job.get("import_existing") else "1"

    repos = restic_repos(job)
    repo_list = _bash_array([r["repo"] for r in repos])
    pass_list = _bash_array([r["password_file"] for r in repos])
    init_list = " ".join("0" if r.get("import_existing") else "1" for r in repos)
    env_list = _bash_array([r.get("env_file", "") for r in repos])
    # Per repository (merged jobs keep each repository's own history and retention):
    #   tag   — what new snapshots are tagged with (a merged-in repository keeps its old job's name)
    #   mode  — backup (read the folders) or copy (restic copy the new snapshots from repository 1)
    #   prune — the tags retention runs for there; keep — its own daily / weekly / monthly
    modes = ["backup"] + [("copy" if r.get("mode") == "copy" and not repos[0].get("disabled") else "backup")
                          for r in repos[1:]]   # the first one switched off: nothing to copy from — back up instead
    rtags = [r.get("tag") or slug for r in repos]
    ptags = [" ".join(dict.fromkeys(([rtags[0]] if m == "copy" else [t]) + list(r.get("prune_tags") or [])))
             for r, m, t in zip(repos, modes, rtags)]
    keeps = [" ".join(str(int(r.get(k, d) or 0)) for k, d in (("keep_daily", keep_daily), ("keep_weekly", keep_weekly),
                                                            ("keep_monthly", keep_monthly),
                                                            ("keep_yearly", keep_yearly), ("keep_hourly", 0),
                                                            ("keep_last", 0)))
             for r in repos]
    # (a copy holds repository 1's snapshots, with ITS host name — a converted plan's is Backrest's: thinned by that)
    hosts = [str((repos[0] if m == "copy" else r).get("host") or "") for r, m in zip(repos, modes)]

    script_content = f"""#!/usr/bin/env bash
set -o pipefail

# --- RESTIC BACKUP JOB: {slug} (Auto-generated by backupmanager) ---
# Backs the same folders up to every repository below, one after another. A repository that
# fails doesn't stop the others. --snapshots / --restore use repository 1 unless REPO_INDEX=N
# (1-based) is set; --prune-only prunes all of them. --check only looks whether it can run.
# Reads two files beside it (one per line, taken exactly as written — never run as code):
#   {helper_path(script_path, "sources").name}  — the folders to back up (a backup stops when it's missing)
#   {helper_path(script_path, "excludes").name} — what's left out (restic's own patterns, e.g. *.tmp)
REPOS=({repo_list})
PASS_FILES=({pass_list})
ALLOW_INITS=({init_list})   # 0 = imported existing repository: never initialise it
ENV_FILES=({env_list})   # per repository: a private file with its login (e.g. your own rest-server), or ""
MODES=({_bash_array(modes)})   # backup = read the folders; copy = restic copy from repository 1
ENABLED=({" ".join("0" if r.get("disabled") else "1" for r in repos)})   # 0 = switched off in backupmanager (✏️ Edit)
REPO_TAGS=({_bash_array(rtags)})
HELD_DAYS={adv_value(job, "hold_days")}   # the backup from before many files vanished is kept this many days (0 = until you release it, -1 = only that run's clean-up is skipped)
AWAY_DAYS={adv_value(job, "away_days")}   # a folder is away or empty: old snapshots stay until it's back (0), for this many days, or are cleaned up all the same (-1)
DELETE_ALERT={int(job.get("delete_alert", 500))}   # warn when this many files vanished since the previous backup (0 = off)
PRUNE_TAGS=({_bash_array(ptags)})
KEEPS=({_bash_array(keeps)})   # daily weekly monthly yearly hourly last, per repository
HOSTS=({_bash_array(hosts)})   # the host name its snapshots carry ("" = this computer's; a converted Backrest plan: Backrest's)
APPEND_ONLY=({" ".join("1" if r.get("append_only") else "0" for r in repos)})   # 1 = can't delete there: no prune

SOURCES_FILE={shlex.quote(str(helper_path(script_path, "sources")))}
EXCLUDES_FILE={shlex.quote(str(helper_path(script_path, "excludes")))}
{BM_READ_LIST_BASH.strip()}
BM_LIST_BAD=""      # (checked before a backup: --snapshots and --restore don't need them)
bm_read_list SOURCE_DIRS "$SOURCES_FILE" 2>/dev/null || BM_LIST_BAD+=" $SOURCES_FILE"
bm_read_list EXCLUDES "$EXCLUDES_FILE" 2>/dev/null || BM_LIST_BAD+=" $EXCLUDES_FILE"
{check_mode_bash("restic", *(["rclone"] if any(str(r["repo"]).startswith("rclone:") for r in repos) else []))}SOURCE_DIR="${{SOURCE_DIRS[*]}}"   # for messages
LOG_DIR="{RESTIC_LOGS_DIR}"
LOCK_FILE="$LOG_DIR/.restic-backup-{slug}.lock"   # in your folder: one in /tmp could be made by anyone to block backups
export RESTIC_PROGRESS_FPS="${{RESTIC_PROGRESS_FPS:-0.1}}"   # progress lines in the log (every 10 s) for the app
DISCORD_WEBHOOK={discord_webhook}
KEEP_DAILY={keep_daily}
KEEP_WEEKLY={keep_weekly}
KEEP_MONTHLY={keep_monthly}
KEEP_YEARLY={keep_yearly}

mkdir -p "$LOG_DIR"
RUN_LOG="$LOG_DIR/{slug}-$(date +%Y-%m-%d_%H-%M-%S).log"
RUN_SEG=$(( $( {{ wc -l < "$RUN_LOG"; }} 2>/dev/null || echo 0) + 1 ))   # (this run's first line: two runs in one second share a log)

# A rest-server login (rest:http://user:PASSWORD@host/…) never goes into a log or an alert.
bm_hide_pw() {{ sed -E 's#(://[^/:@ ]+):([^/ ]+|([^/@ 0-9]|[0-9]+[^/@ 0-9])[^/@"]*)@#\\1:***@#g'; }}

log_line() {{
    echo "$(date): $1" | bm_hide_pw | tee -a "$RUN_LOG"
}}
{WATCHDOG_BASH}
{FLUSH_BASH}
SKIP_DIR={shlex.quote(str(SKIPPED_DIR))}   # what a run didn't back up, and why (📄 a report per run)
{SKIP_REPORT_BASH}
{NET_MOUNTS_BASH}
{WHY_BASH}

json_escape() {{
    if command -v python3 >/dev/null 2>&1; then
        printf '%s' "$1" | tail -c 6000 | python3 -I -c 'import json,sys; print(json.dumps(sys.stdin.buffer.read().decode("utf-8","replace"))[1:-1])'
    else
        printf '%s' "$1" | tail -c 6000 | sed 's/\\\\/\\\\\\\\/g; s/"/\\\\"/g' | awk '{{printf "%s\\\\n", $0}}' | sed 's/\\\\n$//'
    fi
}}

{bm_tag_src}
{alert_gate_bash("restic-" + slug, job.get("alert_repeat", "hourly"))}
notify_discord() {{
    local TITLE="$1" COLOR="$2" DETAIL="$3"
    bm_gate "$TITLE" "$COLOR" || return 0     # (repeats: the job's "when it keeps failing" setting)
    TITLE="$BM_GATE_TITLE"
    DETAIL=$(printf '%s' "$DETAIL" | bm_hide_pw)
    {notify_hook_line(job_extras(state, job))}
    [[ -z "$DISCORD_WEBHOOK" ]] && {{ bm_gate_sent none; return; }}
    {discord_levels_bash("$COLOR")}
    local SAFE_DETAIL=$(json_escape "$DETAIL")
    local SAFE_SRC=$(json_escape "$SOURCE_DIR")
    local SAFE_REPO=$(json_escape "$(printf '%s' "${{RESTIC_REPOSITORY:-${{REPOS[*]}}}}" | bm_hide_pw)")
    local HOST=$(uname -n)
    local PAYLOAD
    PAYLOAD=$(cat <<EOF
{{
  "username": "Restic Backup Bot",
  "embeds": [{{
    "title": "$TITLE on $HOST",
    "color": $COLOR,
    "fields": [
      {{ "name": "Job", "value": "\\`{slug}\\`", "inline": true }},
      {{ "name": "Source", "value": "\\`$SAFE_SRC\\`", "inline": false }},
      {{ "name": "Repository", "value": "\\`$SAFE_REPO\\`", "inline": false }},
      {{ "name": "Details", "value": "\\`\\`\\`$SAFE_DETAIL\\`\\`\\`", "inline": false }}
    ],
    "timestamp": "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  }}]
}}
EOF
)
    bm_discord_post "$PAYLOAD"   # (the address: not on curl's command line; a report attached when there is one)
    bm_gate_sent $(( $? != 0 ))
}}
bm_watchdog log_line   # ⏱ a step where nothing moves for 30 minutes is stopped (never a long backup that's moving). Started here: it knows only the functions defined above, and it has to be able to tell you

BM_ENV_SET=""
use_repo() {{
    # the previous destination's login settings (AWS_*, RESTIC_REST_*…) mustn't carry over to this one
    [[ -n "$BM_ENV_SET" ]] && unset $BM_ENV_SET
    BM_ENV_SET=""
    export RESTIC_REPOSITORY="${{REPOS[$1]}}"
    export RESTIC_PASSWORD_FILE="${{PASS_FILES[$1]}}"
    if [[ -n "${{ENV_FILES[$1]:-}}" && -f "${{ENV_FILES[$1]}}" ]]; then
        BM_ENV_SET=$(sed -nE 's/^[[:space:]]*(export[[:space:]]+)?([A-Za-z_][A-Za-z0-9_]*)=.*/\\2/p' "${{ENV_FILES[$1]}}" |
                     grep -vxE 'RESTIC_REPOSITORY|RESTIC_PASSWORD_FILE|PATH|HOME' | tr '\\n' ' ')
        set -a; . "${{ENV_FILES[$1]}}"; set +a
    fi
    ALLOW_INIT="${{ALLOW_INITS[$1]}}"
    if [[ -n "${{HOSTS[$1]:-}}" ]]; then BM_HOSTF=(--host "${{HOSTS[$1]}}"); BM_BKHOST=(--host "${{HOSTS[$1]}}")
    else BM_HOSTF=(); [[ -n "$BM_HOST" ]] && BM_HOSTF=(--host "$BM_HOST"); BM_BKHOST=(); fi
    # restic over SFTP: ssh keepalive, so a dropped network is noticed in about 3 minutes, not ~15
    BM_KA=()
    if [[ "$RESTIC_REPOSITORY" == sftp:* ]] && bm_sftp_ka; then BM_KA=(-o {shlex.quote(SFTP_KEEPALIVE_OPT)}); fi
    if bm_cache_full; then BM_KA+=(--no-cache); fi
}}
{SFTP_KEEPALIVE_BASH}
{RESTIC_CACHE_ROOM_BASH}
BM_KA=(); BM_BKHOST=()
restic() {{ command restic "${{BM_KA[@]}}" "$@"; }}   # (every restic call of this run: what use_repo chose above)

# Only initialise when restic says the repository doesn't exist (exit 10 on restic >= 0.17,
# or the "does not exist" message on older versions). Any other failure (wrong password,
# network down) must surface as an error instead of attempting 'restic init'.
bm_locks_ours_and_old() {{   # every lock there is a leftover made on this computer (RESTIC_LOCK_LEFT_PY)
    {restic_locks_left_bash('restic')}
}}
{restic_lock_wait_bash()}


bm_repo_id() {{   # the repository's own id (restic cat config): the same however its address is written
    restic --no-lock cat config 2>/dev/null | grep -oE '"id": *"[0-9a-f]+"' | head -n 1 | grep -oE '[0-9a-f]{{16,}}'
}}


ensure_repo() {{
    local MODE="$1" CHECK RC
    CHECK=$(restic --no-lock cat config 2>&1 >/dev/null)   # (only looking: a leftover lock never says "can't open")
    RC=$?
    local SEEN_OK="$LOG_DIR/.{slug}.opened.$(printf '%s' "$RESTIC_REPOSITORY" | md5sum | cut -c1-12)"
    (( RC == 0 )) && {{ : > "$SEEN_OK"; return 0; }}
    # (restic adds "Is there a repository at the following location" to every failure: a server that's off, a password
    # file that's gone — never "Initializing new repository" then, as if the backups had vanished)
    if grep -qiE "dial tcp|connection (refused|reset|timed out)|no such host|network is unreachable|i/o timeout|context deadline|no route to host|x509|unauthorized|access ?denied|permission denied|Resolving password|wrong password|could not resolve|connection closed|kex_exchange|host key verification failed|not found in known_hosts|unexpected eof|unable to start the sftp" <<< "$CHECK"; then
        log_line "ERROR: can't open $(bm_hide_pw <<< "$RESTIC_REPOSITORY"): $(bm_hide_pw <<< "$CHECK" | grep -v '^$' | grep -viE 'Is there a repository|^/|following location' | tail -n 2 | tr '\n' ' ' | cut -c1-300)"
        [[ -n "$MODE" ]] && return 1
        notify_discord "❌ Restic: the repository can't be opened" 15158332 "Nothing was backed up there: $(bm_hide_pw <<< "$CHECK" | grep -v '^$' | grep -viE 'Is there a repository|^/|following location' | tail -n 2 | cut -c1-400). The backups in it aren't touched.$(bm_step)"
        return 1
    fi
    if [[ $RC -eq 10 ]] || grep -qiE "does not exist|Is there a repository at the following location" <<< "$CHECK"; then
        if [[ -n "$MODE" || "$ALLOW_INIT" != "1" ]]; then
            log_line "Repository $RESTIC_REPOSITORY has not been initialised yet (run a backup first)."
            return 1
        fi
        # (it opened at an earlier run: a disk that isn't mounted on the server, not a reason for a new, empty one)
        if [[ -e "$SEEN_OK" ]]; then
            local WHERE; WHERE=$(bm_hide_pw <<< "$RESTIC_REPOSITORY")
            log_line "ERROR: the repository at $WHERE is gone: it was there at an earlier run. Not making a new one - not backed up. Is its disk mounted (on the server too)? If you removed it on purpose: rm '$SEEN_OK'"
            notify_discord "🛑 Restic repository gone" 15158332 "$WHERE opened at an earlier run and now holds no repository - nothing was backed up there, and no new one was made. Is its disk mounted (on the server too)? If you removed it on purpose: rm '$SEEN_OK'"
            return 1
        fi
        log_line "Initializing new Restic repository at $RESTIC_REPOSITORY..."
        if ! restic init >>"$RUN_LOG" 2>&1; then
            log_line "ERROR: restic init failed for $RESTIC_REPOSITORY."
            notify_discord "⚠️ Restic Init Failed" 15158332 "$(tail -n 5 "$RUN_LOG")"
            return 1
        fi
        : > "$SEEN_OK"
        return 0
    fi
    log_line "ERROR: cannot open repository $RESTIC_REPOSITORY (exit $RC): $CHECK"
    notify_discord "⚠️ Restic Repository Unreachable" 15158332 "$CHECK$(bm_step)"
    return 1
}}

{rclone_pass_bash()}
if ! exec 200>"$LOCK_FILE"; then
    log_line "ERROR: couldn't open the lock file $LOCK_FILE - not backing up."
    notify_discord "⚠️ Backup Didn't Run" 15158332 "Couldn't open its lock file $LOCK_FILE."
    exit 1
fi
# (listing, testing or restoring backups never takes the backup's lock — a long restore no longer makes the
# scheduled backups skip, and a check isn't turned away by a backup that's running; the tool's own locks protect it)
NOLOCK=0; [[ "${{1:-}}" == --restore || "${{1:-}}" == --snapshots ]] && NOLOCK=1
if [[ $NOLOCK == 0 ]] && ! flock -n 200; then
    log_line "SKIPPED: Another backup for '{slug}' is already running."
    # (once is normal — a run that's still going; several in a row means one is stuck, and nothing is backed up)
    SK=$(( $(cat "$LOG_DIR/.{slug}.skips" 2>/dev/null || echo 0) + 1 ))
    echo "$SK" > "$LOG_DIR/.{slug}.skips"
    (( SK == 3 )) && notify_discord "⚠️ Backup Skipped 3 Times in a Row" 15105570 "Each run found an earlier one still going - it may be stuck. Look at Active / Running jobs (or stop it there)."
    [[ -n "${{BM_MANUAL:-}}" || -z "${{INVOCATION_ID:-}}" || "${{1:-}}" == --prune-only ]] && exit 4   # (started by you: say it didn't run)
    exit 0
fi
[[ $NOLOCK == 1 ]] || rm -f "$LOG_DIR/.{slug}.skips"
# a timer run just after start-up (a missed run caught up): a schedule that runs as you can't wait for the network,
# so this waits a little for it (2 minutes at most; a computer without a network just carries on)
if [[ -z "${{BM_MANUAL:-}}" && -n "${{INVOCATION_ID:-}}" ]] && command -v ip >/dev/null 2>&1 && \
        (( $(cut -d. -f1 /proc/uptime 2>/dev/null || echo 9999) < 900 )); then
    for _w in $(seq 1 40); do
        {{ ip route show default; ip -6 route show default; }} 2>/dev/null | grep -q . && break; sleep 3
    done
fi

{LOG_TIDY_BASH}
bm_log_tidy "$LOG_DIR" "{slug}-{LOG_DATE_GLOB}.log"   # (its logs: 60 days, and the newest 200 at most)
bm_log_tidy "$LOG_DIR" "check-{job_stem("restic", job)}-{LOG_DATE_GLOB}.log" 400   # (its checks and restore drills too)
bm_log_tidy "$LOG_DIR" "drill-{job_stem("restic", job)}-{LOG_DATE_GLOB}.log" 400

IDX=$(( ${{REPO_INDEX:-1}} - 1 ))
if (( IDX < 0 || IDX >= ${{#REPOS[@]}} )); then
    echo "REPO_INDEX must be between 1 and ${{#REPOS[@]}}"
    exit 2
fi

if [[ "$1" == "--snapshots" ]]; then
    use_repo "$IDX"
    ensure_repo list || exit 1
    # All snapshots, not just this job's tag, so imported repositories show their history.
    restic snapshots
    exit $?
fi

if [[ "$1" == "--restore" ]]; then
    if [[ -z "$2" || -z "$3" ]]; then
        echo "usage: [REPO_INDEX=N] $0 --restore SNAPSHOT_ID TARGET_DIR"
        exit 2
    fi
    use_repo "$IDX"
    ensure_repo restore || exit 1
    mkdir -p "$3" || exit 1
    # "latest" is this job's latest: several jobs can share a repository, and its newest was then another job's
    # (none of this job's in it — an imported one: the newest of all)
    MINE=()
    if [[ "$2" == latest ]]; then
        MINE=(--tag "${{REPO_TAGS[$IDX]}}" --host "${{HOSTS[$IDX]:-$(uname -n)}}")
        restic snapshots --json "${{MINE[@]}}" 2>/dev/null | grep -q '"id"' || MINE=()
    fi
    restic restore "$2" "${{MINE[@]}}" --target "$3" || exit
    bm_flush "$3" || {{ echo "ERROR: the files were put back, but $BM_FLUSH_WHY. They may not survive a power cut: check that disk, then restore again."; exit 1; }}
    exit 0
fi

BM_CLOCK=0; bm_clock_steady "$LOG_DIR/.{slug}.clock" || BM_CLOCK=$?
HELD_F="$LOG_DIR/.{slug}.held" HOLDS_F="$LOG_DIR/.{slug}.holds"   # (which destinations hold a backup set aside; how many runs in a row)
held_note() {{   # held_note REPO LEFT — 0: none there any more. The file goes with the last one (the app's menu looks at it)
    local H; H=$(printf '%s' "$1" | md5sum | cut -c1-12)
    {{ grep -vxF -- "$H" "$HELD_F" 2>/dev/null; (( $2 > 0 )) && echo "$H"; }} > "$HELD_F.new"
    if [[ -s "$HELD_F.new" ]]; then mv -f -- "$HELD_F.new" "$HELD_F"; else rm -f -- "$HELD_F.new" "$HELD_F"; fi
}}
{crumb_bash("restic", job)}
{SOURCES_BASH}
if [[ "$1" == "--release-held" ]]; then   # the backups set aside when many files disappeared: thinned like the others again
    RC_ALL=0
    RL=(); restic --help 2>&1 | grep -q -- --retry-lock && RL=(--retry-lock 10m)
    if [[ -s "$HELD_F" ]]; then      # (a destination the job no longer has: nothing here can look at it any more)
        for R in "${{REPOS[@]}}"; do printf '%s' "$R" | md5sum | cut -c1-12; done > "$HELD_F.have"
        grep -xF -f "$HELD_F.have" -- "$HELD_F" > "$HELD_F.new"; rm -f -- "$HELD_F.have"
        if [[ -s "$HELD_F.new" ]]; then mv -f -- "$HELD_F.new" "$HELD_F"; else rm -f -- "$HELD_F.new" "$HELD_F"; fi
    fi
    for (( i = 0; i < ${{#REPOS[@]}}; i++ )); do
        if [[ "${{APPEND_ONLY[$i]:-0}}" == 1 ]]; then
            log_line "Nothing to release in ${{REPOS[$i]}}: it's append-only, no snapshot is ever removed from there by this job"
            held_note "${{REPOS[$i]}}" 0
            continue
        elif [[ "${{ENABLED[$i]:-1}}" != 1 ]]; then
            grep -qxF -- "$(printf '%s' "${{REPOS[$i]}}" | md5sum | cut -c1-12)" "$HELD_F" 2>/dev/null && {{ RC_ALL=1
                log_line "Still set aside in ${{REPOS[$i]}}: that destination is switched off"; }}
            continue
        fi
        use_repo "$i"
        if HN=$(bm_release_held "${{PRUNE_TAGS[$i]:-{slug}}}" all); then log_line "Released in ${{REPOS[$i]}}: ${{HN%% *}} snapshot(s) that had been set aside"; held_note "${{REPOS[$i]}}" 0
        else log_line "ERROR: couldn't release the snapshots set aside in ${{REPOS[$i]}} ($(tail -n 1 "$RUN_LOG" | cut -c1-200))"; RC_ALL=1; fi
    done
    (( RC_ALL )) || rm -f -- "$HOLDS_F"
    exit $RC_ALL
fi
if [[ "$1" == "--prune-only" ]]; then
    bm_prune_refused "{slug}" && exit 1
    RC_ALL=0
    for (( i = 0; i < ${{#REPOS[@]}}; i++ )); do
        if [[ "${{ENABLED[$i]:-1}}" != 1 || "${{APPEND_ONLY[$i]:-0}}" == 1 ]]; then
            log_line "Skipping ${{REPOS[$i]}} — $( [[ "${{APPEND_ONLY[$i]:-0}}" == 1 ]] && echo "append-only: nothing can be deleted there" || echo "switched off")"
            continue
        fi
        use_repo "$i"
        if ! crumb_guard destination "${{CRUMB_DST_PATHS[$i]:-}}" "${{CRUMB_DST_IDS[$i]:-}}"; then
            log_line "SKIPPED $RESTIC_REPOSITORY: $CRUMB_INFO"
            RC_ALL=1
            continue
        fi
        bm_since_refused "${{REPOS[$i]}}" && {{ RC_ALL=1; continue; }}
        ensure_repo prune || {{ RC_ALL=1; continue; }}
{stale_unlock_bash(str(HOOKS_DIR / f"restic-backup-{slug}.unlock"), "restic", "        ")}
        log_line "Running manual forget & prune for '{slug}' on $RESTIC_REPOSITORY..."
        read -r KD KW KM KY KH KL <<<"${{KEEPS[$i]:-$KEEP_DAILY $KEEP_WEEKLY $KEEP_MONTHLY $KEEP_YEARLY}}"
        KEEPX=(); [[ "${{KH:-0}}" != 0 ]] && KEEPX+=(--keep-hourly "$(bm_k "$KH")"); [[ "${{KL:-0}}" != 0 ]] && KEEPX+=(--keep-last "$(bm_k "$KL")")
        if bm_keep_none "$KD" "$KW" "$KM" "$KY" "$KH" "$KL"; then
            log_line "Every keep number is 0 for $RESTIC_REPOSITORY: no rule, so every snapshot is kept (set how many to keep in ✏️ Edit)."
            continue
        fi
        RL=(); restic --help 2>&1 | grep -q -- --retry-lock && RL=(--retry-lock 10m)
        PF="$LOG_DIR/.{slug}.pruned.$(printf '%s' "${{REPOS[$i]}}" | md5sum | cut -c1-12)"
        PRC=0
        # (of the very tags that are thinned: a copy holds the first destination's snapshots, under that one's tag)
        ODT=(); for T in ${{PRUNE_TAGS[$i]:-{slug}}}; do ODT+=(--tag "$T"); done
        ODD=$(restic --no-lock snapshots "${{ODT[@]}}" "${{BM_HOSTF[@]}}" --json 2>/dev/null | bm_clock_odd)
        if [[ -n "$ODD" ]]; then
            log_line "NOT thinned: snapshot ${{ODD%% *}} on $RESTIC_REPOSITORY is dated ${{ODD#* }}, later than now - check this computer's clock; if it's right, remove that one first: restic forget ${{ODD%% *}}"
            RC_ALL=1
            continue
        fi
        for T in ${{PRUNE_TAGS[$i]:-{slug}}}; do
            restic "${{RL[@]}}" forget --tag "$T" "${{BM_HOSTF[@]}}" --group-by host,tags --keep-tag bm-held --keep-daily "$(bm_k "$KD")" --keep-weekly "$(bm_k "$KW")" --keep-monthly "$(bm_k "$KM")" --keep-yearly "$(bm_k "${{KY:-0}}")" "${{KEEPX[@]}}" >>"$RUN_LOG" 2>&1 || PRC=1
        done
        # (its own step: "forget --prune" frees space only when that very call removed a snapshot — after the daily runs had
        # removed them all, it freed nothing and said done)
        (( PRC )) || restic "${{RL[@]}}" prune >>"$RUN_LOG" 2>&1 || PRC=1
        (( PRC )) && RC_ALL=1 || touch "$PF"     # (pruned now: the weekly one starts counting from here)
    done
    exit $RC_ALL
fi

{RESTIC_LISTS_CHECK_BASH}
{marker_check_bash()}
{src_empty_skip_list_bash()}
{pre_hook_bash(str(HOOKS_DIR / f"restic-backup-{slug}.pre.sh"))}
# (after the steps: one may wake or mount what holds a folder, or fill it with a dump)
bm_sources Restic "{slug}"

OK_REPOS=()
FAILED_REPOS=()
WARN_NOTES=""
# another restic working on the same repository (a check, another job's prune): waited for, up to 10 minutes,
# instead of failing at once (restic 0.16+)
RL=(); restic --help 2>&1 | grep -q -- --retry-lock && RL=(--retry-lock 10m)
# a folder or repository on a Samba / Windows share: restic's own advice for its "interrupted system call" errors
for _p in "${{SOURCE_DIRS[@]}}" "${{REPOS[@]}}"; do
    [[ "$_p" == /* && "$(findmnt -n -o FSTYPE -T "$_p" 2>/dev/null | tail -n 1)" == cifs ]] && {{ export GODEBUG=asyncpreemptoff=1; break; }}
done
HOLD_PRUNE=0 HOLD_WHY="" COMPARED=0   # (many files gone: no destination removes anything this run — see below)
for (( i = 0; i < ${{#REPOS[@]}}; i++ )); do
    # (a copy destination: did the LAST copy to it go through? — read, then cleared at once: a run that skips it
    # (unplugged, can't open, switched off) leaves it cleared, so the next copy catches up on everything)
    CPOK="$LOG_DIR/.{slug}.copied.$(printf '%s>%s' "${{REPOS[0]}}" "${{REPOS[$i]}}" | md5sum | cut -c1-12)"
    CP_WAS=0; [[ -f "$CPOK" ]] && CP_WAS=1; rm -f "$CPOK"
    if [[ "${{ENABLED[$i]:-1}}" != 1 ]]; then
        log_line "Skipping ${{REPOS[$i]}} — switched off (backupmanager › ✏️ Edit)"
        continue
    fi
    if (( ${{#SOURCE_DIRS[@]}} == 0 )); then      # (they went away during an earlier destination's backup)
        FAILED_REPOS+=("${{REPOS[$i]}} - none of the folders is there any more")
        continue
    fi
    use_repo "$i"
    [[ " ${{BM_KA[*]}} " == *" --no-cache "* && -z "${{NC_SAID:-}}" ]] && {{ NC_SAID=1; log_line "{RESTIC_NO_CACHE_SAY}"; }}
    # the first repository's real address (a login file's can hold the login): copies read from it
    (( i == 0 )) && FROM_REPO="$RESTIC_REPOSITORY"
    if ! crumb_guard destination "${{CRUMB_DST_PATHS[$i]:-}}" "${{CRUMB_DST_IDS[$i]:-}}"; then
        log_line "SKIPPED $RESTIC_REPOSITORY: $CRUMB_INFO"
        notify_discord "🛑 Restic Backup: wrong or missing drive" 15105570 "$RESTIC_REPOSITORY: $CRUMB_INFO"
        FAILED_REPOS+=("${{REPOS[$i]}} (wrong or missing drive)")
        continue
    fi
    SEG=$(( $(wc -l 2>/dev/null < "$RUN_LOG" || echo 0) + 1 ))   # where this destination's output starts
    if ! ensure_repo; then
        FAILED_REPOS+=("${{REPOS[$i]}} - can't open it: $(bm_why "$RUN_LOG" "$SEG")")
        continue
    fi
    # a lock left by a run that was killed (power cut, reboot): older restic let it block every backup from then on.
    # Only when EVERY lock there was made by this computer and is left over: from before this boot, its process gone,
    # or over 30 minutes old (a run still going renews its lock every 5); never another computer's. (Checked per lock,
    # not "no restic runs here": after a boot every timer starts at once, and that check skipped the clean-up.)
    # (a clean-up cut off a moment ago: its lock is waited for, then removed)
    bm_lock_wait
    # (a copy into the SAME repository — one written two ways, /x and local:/x: its retention would then thin the first
    # one's own history with the copy's rules; restic's repository id tells, however the address is written)
    # (…or the same as another copy destination of this run: their rules would thin each other's copies)
    if [[ "${{MODES[$i]}}" == copy && -n "${{ID0:-}}" ]]; then
        IDI=$(bm_repo_id)
        if [[ -n "$IDI" && "${{SEEN_IDS:-}}" == *" $IDI "* ]]; then
            log_line "ERROR: ${{REPOS[$i]}} is the same repository as another destination of this job (written another way) - not copied, and nothing removed there. Remove this destination from the job."
            FAILED_REPOS+=("${{REPOS[$i]}} (it's the same repository as another destination - remove it)")
            continue
        fi
        SEEN_IDS+="$IDI "
    fi
    bm_dest_note "$RESTIC_REPOSITORY" "${{CRUMB_DST_PATHS[$i]:-}}" "${{CRUMB_DST_IDS[$i]:-}}"
    # (a folder that's away or empty is noted before the backup is made without it: a run cut off after that counts too)
    [[ "${{APPEND_ONLY[$i]:-0}}" == 1 ]] || bm_since_skips "${{REPOS[$i]}}"
    if [[ "${{MODES[$i]}}" == copy ]]; then
        if [[ "${{OK_REPOS[0]:-}}" != "${{REPOS[0]}}" ]]; then
            FAILED_REPOS+=("${{REPOS[$i]}} (nothing to copy: the backup to ${{REPOS[0]}} failed)")
            continue
        fi
        log_line "Copying the new snapshots ($((i + 1))/${{#REPOS[@]}}): ${{REPOS[0]}} -> $RESTIC_REPOSITORY"
        FROM="${{FROM_REPO:-${{REPOS[0]}}}}"
        # restic reads the FIRST repository's cloud login from the same settings as this one's (AWS_*, B2_*…):
        # loaded too, for the copy only — and refused when both need a login of the same kind (restic can't hold two)
        COPYENV=""
        if [[ -n "${{ENV_FILES[0]:-}}" && -f "${{ENV_FILES[0]}}" ]]; then
            N0=$(sed -nE 's/^[[:space:]]*(export[[:space:]]+)?([A-Za-z_][A-Za-z0-9_]*)=.*/\\2/p' "${{ENV_FILES[0]}}" |
                 grep -vxE 'RESTIC_REPOSITORY|RESTIC_PASSWORD_FILE|PATH|HOME' | sort -u)
            CLASH=$(comm -12 <(printf '%s\\n' $N0) <(printf '%s\\n' $BM_ENV_SET | sort -u) | tr '\\n' ' ')
            if [[ -n "${{CLASH// /}}" ]]; then
                log_line "ERROR: can't copy ${{REPOS[0]}} -> $RESTIC_REPOSITORY: both need a login of the same kind ($CLASH) - restic can only use one. Make this destination its own backup (not a copy) in ✏️ Edit."
                FAILED_REPOS+=("$RESTIC_REPOSITORY (a copy can't use two logins of the same kind: $CLASH- make it its own backup)")
                continue
            fi
            COPYENV="${{ENV_FILES[0]}}"
        fi
        # (only this run's snapshot once the last copy went through: a copy of everything brought back, every run, the
        # older snapshots this destination's own retention had just removed; after a failed copy, all — to catch up)
        # (the tag picks this job's snapshots only when no snapshot is named: restic 0.20 refuses both together —
        # "explicit snapshot ids are given" — after copying, so every copy but the first was a failure, and the next run
        # copied everything again, the snapshots retention had removed too)
        WHICH=(--tag "${{REPO_TAGS[0]}}")
        if [[ -n "${{SNAP0:-}}" ]] && (( CP_WAS )); then
            WHICH=("$SNAP0")
        else
            log_line "Copying every snapshot this destination doesn't have yet (the first copy, or the last one didn't happen)."
        fi
        (
            # (its login only: a login file may also name its repository — this one stays the copy's destination)
            if [[ -n "$COPYENV" ]]; then
                DEST_REPO="$RESTIC_REPOSITORY" DEST_PW="$RESTIC_PASSWORD_FILE"
                set -a; . "$COPYENV"; set +a
                export RESTIC_REPOSITORY="$DEST_REPO" RESTIC_PASSWORD_FILE="$DEST_PW"
            fi
            if [[ "$FROM" == *://*@* ]]; then
                # an address with a login in it goes in the environment, not on the command line (ps shows arguments)
                RESTIC_FROM_REPOSITORY="$FROM" restic "${{RL[@]}}" copy --from-password-file "${{PASS_FILES[0]}}" \
                    "${{WHICH[@]}}" >>"$RUN_LOG" 2>&1
            else
                restic "${{RL[@]}}" copy --from-repo "$FROM" --from-password-file "${{PASS_FILES[0]}}" "${{WHICH[@]}}" >>"$RUN_LOG" 2>&1
            fi
        )
        CRC=$?; (( CRC == 0 )) && touch "$CPOK"; ( exit "$CRC" )   # (its exit status goes on to BACKUP_RC below)
    else
        log_line "Starting Restic backup ($((i + 1))/${{#REPOS[@]}}): $SOURCE_DIR -> $RESTIC_REPOSITORY"
        NETX=()
        while IFS= LC_ALL=C read -r M; do
            [[ -n "$M" ]] || continue
            log_line "Left out (a network / cloud mount, not this computer's files): $M"
            NETX+=(--exclude "$(bm_literal "$M")")
        done < <(bm_net_mounts "${{SOURCE_DIRS[@]}}")
        while IFS= LC_ALL=C read -r M; do
            [[ -n "$M" ]] || continue
            log_line "Left out (this job's own repository): $M"
            NETX+=(--exclude "$(bm_literal "$M")")
        done < <(bm_dests_inside "${{SOURCE_DIRS[@]}}")
        # (restic says "does not exist, skipping" for a folder that's gone, and ends well: each is looked at first)
        GONE_NOW=(); for _s in "${{SOURCE_DIRS[@]}}"; do [[ -e "$_s" ]] || GONE_NOW+=("$_s"); done
        if (( ${{#GONE_NOW[@]}} )); then
            log_line "ERROR: not backed up to $RESTIC_REPOSITORY: $(printf '%s, ' "${{GONE_NOW[@]}}" | sed 's/, $//') went away just before the backup. Nothing old is removed."
            notify_discord "⚠️ Restic Backup Failed" 15158332 "${{REPOS[$i]}}: a folder went away just before the backup: $(printf '%s\\n' "${{GONE_NOW[@]}}"). Nothing old is removed; the next run skips it if it's still away."
            FAILED_REPOS+=("${{REPOS[$i]}} - a folder went away just before the backup")
            continue
        fi
        EXCL_ARGS=(); for _x in "${{EXCLUDES[@]}}"; do EXCL_ARGS+=(--exclude "$_x"); done   # (each one as restic's pattern, as typed)
        # (the folders: exact names, one per line — --files-from-verbatim; never --files-from, which trims spaces and globs)
        restic "${{RL[@]}}" backup --files-from-verbatim <(printf '%s\\n' "${{SOURCE_DIRS[@]}}") \\
            --exclude ".sync" --exclude "{CRUMB_NAME}"{' --exclude "*.bm-backup"' if vm_overlay_excluded(job) else ''} --exclude-caches "${{NETX[@]}}" \\
            "${{EXCL_ARGS[@]}}" --tag "backupmanager" \\
            --tag "${{REPO_TAGS[$i]:-{slug}}}" "${{BM_BKHOST[@]}}" >>"$RUN_LOG" 2>&1
    fi
    BACKUP_RC=$?
    # 3 = some files couldn't be read; the snapshot was still made.
    if [[ $BACKUP_RC -ne 0 && $BACKUP_RC -ne 3 ]]; then
        WHY=$(bm_why "$RUN_LOG" "$SEG")
        log_line "ERROR: Restic backup to $RESTIC_REPOSITORY failed (exit code $BACKUP_RC): $WHY"
        notify_discord "⚠️ Restic Backup Failed" 15158332 "${{REPOS[$i]}}: $WHY"$'\n\n'"$(tail -n 8 "$RUN_LOG" | bm_hide_pw)"
        FAILED_REPOS+=("${{REPOS[$i]}} - $WHY")
        continue
    fi
    # (restic makes its folders again where a drive was, writes the rest there and says it went fine)
    if ! bm_dest_there restic --no-lock cat config; then
        rm -f -- "$CPOK"
        BM_GONE=$(bm_hide_pw <<< "$BM_GONE")
        log_line "ERROR: the backup to ${{REPOS[$i]}} doesn't count: $BM_GONE"
        notify_discord "⚠️ Restic Backup Failed" 15158332 "${{REPOS[$i]}}: $BM_GONE"
        FAILED_REPOS+=("${{REPOS[$i]}} - $BM_GONE")
        continue
    fi
    if [[ "${{MODES[$i]}}" != copy ]] && ! bm_sources_again Restic "${{REPOS[$i]}}"; then
        log_line "ERROR: the backup to ${{REPOS[$i]}} doesn't count: its folders went away while they were read. Nothing old is removed."
        FAILED_REPOS+=("${{REPOS[$i]}} - the folders went away while they were read")
        continue
    fi
    UNREAD=$(bm_unreadable "$RUN_LOG" "$SEG")
    (( BACKUP_RC == 3 )) && [[ -z "$UNREAD" ]] && UNREAD="some files couldn't be read (restic exit code 3 - see the log)"
    if [[ -n "$UNREAD" ]]; then
        log_line "WARNING: backup to $RESTIC_REPOSITORY made, but $UNREAD"
        WARN_NOTES+=$'\n'"⚠️ ${{REPOS[$i]}}: $UNREAD"
    fi
    # (the first destination's new snapshot: what the copies take — see the copy step)
    (( i == 0 )) && SNAP0=$(tail -n +"$SEG" "$RUN_LOG" | grep -oE 'snapshot [0-9a-f]{{8,}} saved' | tail -n 1 | awk '{{print $2}}')
    if (( i == 0 )); then
        ID0=$(bm_repo_id); SEEN_IDS=" $ID0 "
        [[ -n "$ID0" ]] || log_line "(couldn't read the repository's id - a copy into the same repository written another way isn't caught this run)"
    fi
    # (the expected size: how many files it read, against the last runs — once per run, from the first destination)
    NF=$(tail -n +"$SEG" "$RUN_LOG" | grep -oE 'processed [0-9]+ files' | tail -n 1 | grep -oE '[0-9]+')
    (( ${{#SRC_SKIPPED[@]}} )) && NF=""     # (fewer on purpose: said already)
{size_band_bash(_bash_dq(str(RESTIC_LOGS_DIR / f".{slug}.files")), int(job.get("size_band", 50)), "$SOURCE_DIR")}
    if (( ${{#OK_REPOS[@]}} == 0 )) && [[ "${{MODES[$i]}}" != copy ]] && (( DELETE_ALERT > 0 )); then
        # Lots of files gone since the previous backup? (accidental rm, failing disk, ransomware) — looked at BEFORE
        # the retention below: it removed the earlier backup of the same day first, and with it, files made and
        # wiped since (the check then compared with yesterday's). When it fires, nothing is removed this time.
        CMP_F="$LOG_DIR/.{slug}.compared.$(printf '%s' "${{REPOS[$i]}}" | md5sum | cut -c1-12)"
        mapfile -t _S < <(bm_last2 "${{REPO_TAGS[$i]:-{slug}}}" "$(grep -xE '[0-9a-f]{{8,}}' "$CMP_F" 2>/dev/null)")
        # (one dated in the future is always "the newest": nothing to compare this run with)
        [[ -n "$(restic --no-lock snapshots --tag "${{REPO_TAGS[$i]:-{slug}}}" "${{BM_HOSTF[@]}}" --json 2>/dev/null | bm_clock_odd)" ]] && _S=()
        if (( ${{#_S[@]}} == 2 )); then
            # (files of a folder that's skipped aren't "gone": taken off. The list names links and the like too, "Files:" doesn't count
            # them: never less than what's listed outside those folders, at most all files. _RM empty: it couldn't be compared)
            _RM=$(restic diff "${{_S[0]}}" "${{_S[1]}}" 2>/dev/null | BM_SK=$(printf '%s\\n' "${{SRC_SKIPPED[@]%/}}") LC_ALL=C awk '
                BEGIN {{ n = split(ENVIRON["BM_SK"], s, "\\n") }}
                /^-/ {{ x = $0; sub(/^-[ ]+/, "", x); if (x !~ /[/]$/) {{ t++; for (i = 1; i <= n; i++) if (s[i] != "" && index(x, s[i] "/") == 1) {{ k++; break }} }} }}
                /Files: .*new, *[0-9]+ removed/ {{ x = $0; sub(/.*new, */, "", x); r = x + 0; got = 1 }}
                END {{ if (got) print (k == 0 || r < t - k ? r : t - k) }}')
            if [[ -z "$_RM" ]]; then
                HOLD_PRUNE=1 HOLD_WHY="this backup couldn't be compared with the one before (${{_S[0]}})"
                log_line "WARNING: couldn't compare this backup with the one before (${{_S[0]}}), to see whether many files are gone - nothing old is removed this run; the next one tries again"
                WARN_NOTES+=$'\n'"⚠️ ${{REPOS[$i]}}: this backup couldn't be compared with the one before, to see whether many files are gone. No old one was removed; the next run tries again. Every time? Check the repository: Enter on the job."
            elif (( _RM >= DELETE_ALERT )); then
                # (the backup from before it is kept — tagged bm-held, which every retention here keeps — for HELD_DAYS days or until you
                # release it: the next run would otherwise compare with today's (without the files), see nothing missing, and remove it)
                HOLDS=$(( $(cat "$HOLDS_F" 2>/dev/null || echo 0) + 1 )); echo "$HOLDS" > "$HOLDS_F"
                HELDSAY="Nothing is removed this run."
                if (( HOLDS > 3 )); then
                    # (a folder that always loses many files: held at every run, the repository would only ever grow)
                    HELDSAY="It's the ${{HOLDS}}th run in a row where that many are gone, so it looks like how this folder works: old backups are cleaned up again as usual. The ones set aside before stay."
                    log_line "WARNING: $_RM files that were in the previous backup are gone now, for the ${{HOLDS}}th run in a row - old backups are thinned again as usual"
                elif (( HELD_DAYS < 0 )); then
                    HOLD_PRUNE=1
                    log_line "WARNING: $_RM files that were in the previous backup are gone now - nothing is removed this run; later runs thin as usual (this job's own choice)"
                else
                    HOLD_PRUNE=1; HELD0="${{_S[0]}}"
                    # (a held snapshot that's itself a copy: its copies elsewhere carry ITS original)
                    HELD0_ORIG=$(restic --no-lock snapshots --json "$HELD0" 2>/dev/null | grep -oE '"original": *"[0-9a-f]+"' | head -n 1 | grep -oE '[0-9a-f]{{16,}}')
                    HTAG=(--add bm-held); HELDSAY="That snapshot is kept until you release it"
                    (( HELD_DAYS > 0 )) && {{ HTAG+=(--add "bm-until-$(date -d "$HELD_DAYS days" +%Y%m%d)"); HELDSAY="That snapshot is kept for $HELD_DAYS days"; }}
                    HELDSAY+=" (Enter on the job › 🔓 Release it, when you're sure)."
                    if [[ "${{APPEND_ONLY[$i]:-0}}" == 1 ]]; then      # (marking makes a new snapshot and removes the old one: not possible there, nor needed)
                        HELDSAY="It stays: nothing can be removed from this append-only destination."
                        log_line "WARNING: $_RM files that were in the previous backup are gone now - the snapshot from before them, ${{_S[0]}}, stays: the destination is append-only"
                    elif restic "${{RL[@]}}" tag "${{HTAG[@]}}" "${{_S[0]}}" >>"$RUN_LOG" 2>&1; then
                        held_note "${{REPOS[$i]}}" 1
                        log_line "WARNING: $_RM files that were in the previous backup are gone now - nothing is removed this run, and the snapshot from before them is set aside (marked bm-held; marking gives it a new id). $HELDSAY"
                    else
                        HELDSAY="It couldn't be marked to keep: restore what you need now."
                        log_line "WARNING: $_RM files that were in the previous backup are gone now - nothing is removed this run; snapshot ${{_S[0]}} (from before) couldn't be marked to keep, so later runs may thin it: restore what you need now, or run: restic tag --add bm-held ${{_S[0]}}"
                    fi
                fi
                notify_discord "🧭 $_RM files gone since the previous backup" 15105570 "Since the previous backup, $_RM files disappeared from ${{SOURCE_DIRS[*]}}. If you didn't delete them, restore them from snapshot ${{_S[0]}} (Find a File in Any Backup, or restic restore ${{_S[0]}}). $HELDSAY"
            else
                rm -f -- "$HOLDS_F"
            fi
            [[ -n "$_RM" ]] && {{ echo "${{_S[1]}}" > "$CMP_F"; COMPARED=1; }}      # (compared up to here)
        fi
    elif (( COMPARED || DELETE_ALERT <= 0 )); then
        # (this run's files were looked at in another destination, or never are: a note of months ago would call all that went since then "gone")
        rm -f -- "$LOG_DIR/.{slug}.compared.$(printf '%s' "${{REPOS[$i]}}" | md5sum | cut -c1-12)"
    fi
    # (the hold fired on the first destination: this one's backup from before the deletion is kept too — a merged-in
    # destination's own snapshot, or its copy of the held one — or its next runs would thin it away)
    if (( HOLD_PRUNE )) && [[ -n "${{HELD0:-}}" && "${{APPEND_ONLY[$i]:-0}}" != 1 ]] && (( ${{#OK_REPOS[@]}} > 0 )); then
        if [[ "${{MODES[$i]}}" == copy ]]; then
            HID=$(restic --no-lock snapshots --json 2>/dev/null | python3 -I -c 'import json,sys; o=[a for a in sys.argv[1:] if a]; print(next((x.get("short_id") or x["id"][:8] for x in json.load(sys.stdin) if any(str(x.get("original") or "").startswith(a) for a in o)), ""))' "$HELD0" "${{HELD0_ORIG:-}}" 2>/dev/null)
        else
            HID=$(bm_last2 "${{REPO_TAGS[$i]:-{slug}}}" | head -n 1)
        fi
        if [[ -n "$HID" ]] && restic "${{RL[@]}}" tag "${{HTAG[@]}}" "$HID" >>"$RUN_LOG" 2>&1; then
            held_note "${{REPOS[$i]}}" 1
            log_line "Kept in ${{REPOS[$i]}} too: the snapshot from before the files disappeared (marked bm-held) - release it: Enter on the job › 🔓 Release, or $0 --release-held"
        else
            log_line "WARNING: couldn't mark the snapshot from before the files disappeared in ${{REPOS[$i]}} - nothing is removed this run, but later runs may thin it there: restore what you need now"
        fi
    fi
    [[ -f "$HELD_F" && "${{APPEND_ONLY[$i]:-0}}" == 1 ]] && held_note "${{REPOS[$i]}}" 0     # (noted there by an earlier version: nothing to release)
    # (a snapshot an earlier version set aside left no note: it was kept for ever and nothing offered its release. Looked for once
    # per destination, then noted like today's — the app offers 🔓 Release and the reminders)
    HELD_SEEN="$LOG_DIR/.{slug}.held-looked"; HSH=$(printf '%s' "${{REPOS[$i]}}" | md5sum | cut -c1-12)
    if [[ "${{APPEND_ONLY[$i]:-0}}" != 1 ]] && ! grep -qxF -- "$HSH" "$HELD_SEEN" 2>/dev/null &&
            HJ=$(restic --no-lock snapshots --tag "${{REPO_TAGS[$i]:-{slug}}},bm-held" "${{BM_HOSTF[@]}}" --json 2>>"$RUN_LOG"); then
        if ! grep -qxF -- "$HSH" "$HELD_F" 2>/dev/null && python3 -I -c 'import json, sys
sys.exit(0 if any("bm-held" in (x.get("tags") or []) for x in json.load(sys.stdin) or []) else 1)' <<<"$HJ" 2>/dev/null; then
            held_note "${{REPOS[$i]}}" 1
            log_line "Found in ${{REPOS[$i]}}: a snapshot an earlier version set aside after many files disappeared (marked bm-held). It's kept until you release it: Enter on the job › 🔓 Release, or $0 --release-held"
        fi
        printf '%s\n' "$HSH" >> "$HELD_SEEN"
    fi
    # (set aside long enough: thinned like the others again. Only those with a day on them — older ones wait for you)
    if [[ -f "$HELD_F" && "${{APPEND_ONLY[$i]:-0}}" != 1 ]]; then
        read -r HN HL <<<"$(bm_release_held "${{PRUNE_TAGS[$i]:-{slug}}}" due)"; held_note "${{REPOS[$i]}}" "${{HL:-1}}"
        (( ${{HN:-0}} > 0 )) && log_line "Released in ${{REPOS[$i]}}: $HN snapshot(s) that had been set aside after many files disappeared"
    fi
    # A folder is skipped, or all are empty: since when is noted. Back: is a file missing that the snapshot from before holds?
    # Then that one is set aside — the newest ones are all without it, and this very clean-up would remove it.
    BACK_HOLD=0; AWAY_HOLD=0
    if [[ "${{APPEND_ONLY[$i]:-0}}" == 1 ]]; then rm -f -- "$(bm_since_file "${{REPOS[$i]}}")"
    elif bm_away_hold "${{REPOS[$i]}}"; then AWAY_HOLD=1; fi
    if (( ! AWAY_HOLD )) && [[ -f "$(bm_since_file "${{REPOS[$i]}}")" ]]; then
        BLINES=$(bm_since_back "${{REPOS[$i]}}"); BACK_N=0
        if [[ -n "$BLINES" ]]; then
            BTAG="${{REPO_TAGS[$i]:-{slug}}}"; [[ "${{MODES[$i]}}" == copy ]] && BTAG="${{REPO_TAGS[0]}}"
            bm_back_hold "$BTAG" "$HELD_DAYS" <<<"$BLINES"; BACK_HOLD=$?
        fi
        BSAY="a folder that was away or empty is back, but $( (( BACK_N )) && echo "$BACK_N file(s) it had before are missing" || echo "it couldn't be compared with the backup from before")"
        if (( BACK_HOLD == 2 )); then
            log_line "WARNING: a folder that was away or empty is back, and the snapshot from before couldn't be looked at or marked to keep - nothing old is removed this run; the next one tries again"
            WARN_NOTES+=$'\n'"⚠️ ${{REPOS[$i]}}: a folder that was away or empty is back, and the backup from before couldn't be looked at or marked to keep. No old one was removed; the next run tries again."
        else
            bm_since_done "${{REPOS[$i]}}"
        fi
        if (( BACK_HOLD == 1 )); then
            BKEEP="it's kept until you release it"; (( HELD_DAYS > 0 )) && BKEEP="it's kept for $HELD_DAYS days"
            if (( HELD_DAYS < 0 )); then BKEEP="nothing is removed this run, later runs thin as usual (this job's own choice)"
            else held_note "${{REPOS[$i]}}" 1; BKEEP+=" (Enter on the job › 🔓 Release it, when you're sure)"; fi
            log_line "WARNING: $BSAY. The snapshot from before ($BACK_IDS): $BKEEP"
            WARN_NOTES+=$'\n'"⚠️ ${{REPOS[$i]}}: $BSAY. The backup from before ($BACK_IDS) still has them: $BKEEP. Get files back: ♻️ Get a File Back."
        fi
    fi
    read -r KD KW KM KY KH KL <<<"${{KEEPS[$i]:-$KEEP_DAILY $KEEP_WEEKLY $KEEP_MONTHLY $KEEP_YEARLY}}"
        KEEPX=(); [[ "${{KH:-0}}" != 0 ]] && KEEPX+=(--keep-hourly "$(bm_k "$KH")"); [[ "${{KL:-0}}" != 0 ]] && KEEPX+=(--keep-last "$(bm_k "$KL")")
    PRUNE_RC=0
    PT="${{PRUNE_TAGS[$i]:-{slug}}}"
    if [[ "${{APPEND_ONLY[$i]:-0}}" == 1 ]]; then
        log_line "$RESTIC_REPOSITORY is append-only (nothing can be deleted there) — no prune; its own lifecycle rules clean up."
        PT=""
    elif (( HOLD_PRUNE )); then
        log_line "Retention held this run: ${{HOLD_WHY:-many files disappeared (the snapshot from before them stays, tagged bm-held)}}."
        PT=""
    elif (( AWAY_HOLD && ${{#SRC_SKIPPED[@]}} )); then
        log_line "Retention held: ${{#SRC_SKIPPED[@]}} folder(s) skipped - the old snapshots hold their last good copies."
        PT=""
    elif (( AWAY_HOLD )); then
        log_line "WARNING: the folders being backed up are EMPTY (only their .sync marker left) - old snapshots on $RESTIC_REPOSITORY were kept, not thinned"
        WARN_NOTES+=$'\\n'"⚠️ ${{REPOS[$i]}}: the folders being backed up are EMPTY (only their .sync marker left) - deleted by mistake? Old snapshots were kept (none thinned) so a good copy stays. Get files back: ♻️ Get a File Back."
        PT=""
    elif (( BACK_HOLD )); then
        log_line "Retention held this run: see the line about the folder that's back."
        PT=""
    else
        log_line "Applying retention policy on $RESTIC_REPOSITORY (daily=$KD, weekly=$KW, monthly=$KM, yearly=${{KY:-0}}, hourly=${{KH:-0}}, last=${{KL:-0}}; -1 = all)..."
    fi
    [[ "$SRC_EMPTY" == 1 && -n "$PT" ]] && WARN_NOTES+=$'\n'"⚠️ ${{REPOS[$i]}}: the folders being backed up are EMPTY (only their .sync marker left). Old snapshots are cleaned up all the same (this job's own choice, in ⚙️ Advanced): get files back while there are any: ♻️ Get a File Back."
    if [[ -n "$PT" ]]; then
        # (of the very tags that are thinned: a copy holds the first destination's snapshots, under that one's tag)
        ODT=(); for T in ${{PRUNE_TAGS[$i]:-{slug}}}; do ODT+=(--tag "$T"); done
        ODD=$(restic --no-lock snapshots "${{ODT[@]}}" "${{BM_HOSTF[@]}}" --json 2>/dev/null | bm_clock_odd)
        if [[ -n "$ODD" ]]; then
            log_line "WARNING: snapshot ${{ODD%% *}} on $RESTIC_REPOSITORY is dated ${{ODD#* }}, later than now ($(date '+%Y-%m-%d %H:%M')) - old snapshots were kept, not thinned"
            WARN_NOTES+=$'\n'"🕰 ${{REPOS[$i]}}: a backup there is dated ${{ODD#* }}, and this computer says it's $(date '+%Y-%m-%d %H:%M'). Cleaning up by date would now delete the wrong ones, so nothing is removed. Is this computer's clock right? If it is, the clock was wrong when that backup was made: remove just that one - restic forget ${{ODD%% *}} - or leave it, and cleaning up starts again once that date has passed."
            PT=""
        fi
    fi
    if [[ -n "$PT" ]] && bm_keep_none "$KD" "$KW" "$KM" "$KY" "$KH" "$KL"; then
        log_line "Every keep number is 0: no rule, so every snapshot is kept (set how many to keep in ✏️ Edit)."
        PT=""
    fi
    PSEG=1
    PSEG=$(( $(wc -l < "$RUN_LOG") + 1 ))     # (the reason of a failed prune: from here on, not from the backup)
    # which snapshots to keep: every run; freeing their space (prune — reads and rewrites the repository's packs:
    # slow, and on cloud storage it costs downloads): once a week
    PF="$LOG_DIR/.{slug}.pruned.$(printf '%s' "${{REPOS[$i]}}" | md5sum | cut -c1-12)"
    PRUNE=(prune); [[ -f "$PF" && -n "$(find "$PF" -mmin -10080 2>/dev/null)" ]] && PRUNE=()
    # (again before removing old snapshots: right after a power cut a leftover lock may still have been too fresh,
    # or another user's restic just starting, when this run began — rather than waiting 10 minutes on it)
    if bm_locks_ours_and_old; then
        UL=$(restic unlock 2>&1); [[ "$UL" == *"removed "[1-9]* ]] && log_line "Stale locks left by a run that was stopped: $UL"
    fi
    for T in $PT; do
        restic "${{RL[@]}}" forget \\
            --tag "$T" "${{BM_HOSTF[@]}}" --group-by host,tags --keep-tag bm-held \\
            --keep-daily "$(bm_k "$KD")" \\
            --keep-weekly "$(bm_k "$KW")" \\
            --keep-monthly "$(bm_k "$KM")" \\
            --keep-yearly "$(bm_k "${{KY:-0}}")" "${{KEEPX[@]}}" >>"$RUN_LOG" 2>&1 || PRUNE_RC=$?
    done
    # (only when every lock there is a leftover made here: restic counts a lock as stale when it can't signal its
    # process — another user's or root's restic, still working, would look stale to it)
    if (( PRUNE_RC != 0 )) && tail -n +"$PSEG" "$RUN_LOG" | grep -qiE 'already locked|repository is locked' && \\
            bm_locks_ours_and_old; then
        # a lock left by a run that was killed blocks every prune from now on (the repository just grows): only when
        # it's in the way, restic unlock removes STALE locks (a run that's still going keeps its lock) - then once more
        log_line "A lock is in the way of removing old snapshots - removing stale locks and trying again"
        restic unlock >>"$RUN_LOG" 2>&1
        PRUNE_RC=0
        PSEG=$(( $(wc -l < "$RUN_LOG") + 1 ))
        for T in $PT; do
            restic "${{RL[@]}}" forget --tag "$T" "${{BM_HOSTF[@]}}" --group-by host,tags --keep-tag bm-held --keep-daily "$(bm_k "$KD")" \\
                --keep-weekly "$(bm_k "$KW")" --keep-monthly "$(bm_k "$KM")" \\
                --keep-yearly "$(bm_k "${{KY:-0}}")" "${{KEEPX[@]}}" >>"$RUN_LOG" 2>&1 || PRUNE_RC=$?
        done
    fi
    # (the week's clean-up is a step of its own, and counts as done only when IT went through: see --prune-only)
    if (( PRUNE_RC == 0 && ${{#PRUNE[@]}} )) && [[ -n "$PT" ]]; then
        PSEG=$(( $(wc -l < "$RUN_LOG") + 1 ))
        if restic "${{RL[@]}}" prune >>"$RUN_LOG" 2>&1; then touch "$PF"; else PRUNE_RC=$?; fi
    fi
    if (( PRUNE_RC != 0 )); then
        log_line "WARNING: forget/prune on $RESTIC_REPOSITORY exited $PRUNE_RC (the backup itself succeeded)."
        WARN_NOTES+=$'\n'"⚠️ ${{REPOS[$i]}}: old snapshots weren't removed (retention failed: $(bm_why "$RUN_LOG" "$PSEG")) - it keeps growing until that's fixed"
    fi
    [[ -n "${{CRUMB_DST_IDS[$i]:-}}" && -d "${{CRUMB_DST_PATHS[$i]}}" && ! -s "${{CRUMB_DST_PATHS[$i]}}/$CRUMB_NAME" ]] \
        && bm_dest_there && crumb_write destination "${{CRUMB_DST_PATHS[$i]}}" "${{CRUMB_DST_IDS[$i]}}"
    # ("backed up" means arrived: a repository in a folder that's a cloud mount uploads after restic said done)
    if [[ "$RESTIC_REPOSITORY" == /* ]] && [[ "$(findmnt -n -o FSTYPE --target "$RESTIC_REPOSITORY" 2>/dev/null | tail -n 1)" == fuse.rclone ]]; then
        BM_UPLOADING=""; bm_rclone_settle "$RESTIC_REPOSITORY"
        [[ -n "$BM_UPLOADING" ]] && log_line "WARNING: $BM_UPLOADING" && WARN_NOTES+=$'\n'"⏳ ${{REPOS[$i]}}: $BM_UPLOADING"
    fi
    OK_REPOS+=("${{REPOS[$i]}}")   # as saved (a login file's address can hold a password)
done
unset RESTIC_REPOSITORY

if (( ${{#OK_REPOS[@]}} == 0 && ${{#FAILED_REPOS[@]}} == 0 )); then
    # nothing failed, but nothing was backed up either: that's not a success
    log_line "Restic backup '{slug}' finished with errors: nothing was backed up - every destination is switched off (backupmanager › ✏️ Edit)."
    notify_discord "⚠️ Restic Backup: nothing backed up" 15158332 "Every destination of '{slug}' is switched off."
    exit 1
fi
[[ -n "${{BM_PRESTEP_WARN:-}}" ]] && WARN_NOTES+=$'\n'"⚠️ $BM_PRESTEP_WARN"   # (its own ⚠️ went out too; the end isn't ✅)
# what wasn't backed up, and why: a report, attached to the alert (a run that skipped nothing: this job's reports go)
if (( ${{#OK_REPOS[@]}} > 0 )); then
    if bm_skip_report "$SKIP_DIR" "restic-{slug}" "Restic job '{slug}': $SOURCE_DIR" "$RUN_LOG" "$RUN_SEG"; then
        log_line "WARNING: $BM_SKIP_N item(s) were not backed up - the list, and why: $BM_SKIP_FILE"
        WARN_NOTES+=$'\n'"📄 $BM_SKIP_N item(s) not backed up - the full list and why is attached (also in $BM_SKIP_FILE)"
        export BM_ATTACH="$BM_SKIP_FILE"
    else
        bm_skip_clear "$SKIP_DIR" "restic-{slug}"
    fi
fi
SUMMARY="Backed up to ${{#OK_REPOS[@]}} of ${{#REPOS[@]}} repositories."
for R in "${{OK_REPOS[@]}}"; do SUMMARY+=$'\\n'"✓ $R"; done
for R in "${{FAILED_REPOS[@]}}"; do SUMMARY+=$'\\n'"✗ $R"; done
SUMMARY+="$WARN_NOTES"
NEXT=$(bm_next "$SUMMARY"); [[ -n "$NEXT" ]] && SUMMARY+=$'\\n\\n'"$NEXT"
if (( ${{#FAILED_REPOS[@]}} > 0 )); then
    log_line "Restic backup '{slug}' finished with errors: $SUMMARY"
    notify_discord "⚠️ Restic Backup Partly Failed" 15158332 "$SUMMARY"
    exit 1
fi
if [[ -n "${{SIZE_WARN:-}}" ]]; then   # (a completed backup — said with a warning)
    log_line "WARNING: $SIZE_WARN"
    log_line "Completed Restic backup '{slug}' with warnings: $SUMMARY"
    BM_GATE_DONE=1 notify_discord "⚠️ Restic Backup: Unusual Size" 15105570 "$SIZE_WARN"$'\n\n'"$SUMMARY"
    exit 0
fi
if [[ -n "$WARN_NOTES" ]]; then   # (made, but not all of it: its own ⚠️ — never inside a ✅ that may be switched off)
    log_line "Completed Restic backup '{slug}' with warnings: $SUMMARY"
    BM_GATE_DONE=1 notify_discord "⚠️ Restic Backup Completed with Warnings" 15105570 "$SUMMARY"
    exit 0
fi
if (( ${{#SRC_SKIPPED[@]}} )); then     # (said when it began, and weekly — here it's a run that did what it could)
    SUMMARY+=$'\\n'"📂 skipped for now: $(printf '%s, ' "${{SRC_SKIPPED[@]}}" | sed 's/, $//')"
    log_line "Completed Restic backup '{slug}' with warnings: $SUMMARY"
    notify_discord "✅ Restic Backup Completed (${{#SRC_SKIPPED[@]}} folder(s) skipped)" 3066993 "$SUMMARY"
    exit 0
fi
log_line "Completed Restic backup '{slug}': $SUMMARY"
notify_discord "✅ Restic Backup Completed" 3066993 "$SUMMARY"
exit 0
"""
    for kind, text in helpers.items():     # (its lists first: a run that starts in between finds new lists with the old script,
        # which doesn't read them — never the new script without its lists)
        hp, data = helper_path(script_path, kind), text.encode("utf-8", "surrogateescape")
        fh_keep(hp, "", data)
        put_file(hp, data, 0o600)
    put_file(script_path, script_content, 0o700)     # (yours only: an address may hold a login)
    check_script_again("restic", job, state)

    service_content = f"""[Unit]
Description=Restic Encrypted Backup ({slug})
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
ExecStart={script_path}
StandardOutput=journal
StandardError=journal
"""
    put_file(service_path, service_content, None)

    if schedule and schedule.lower() != "manual" and timer_wanted:
        timer_content = f"""[Unit]
Description=Scheduled Restic Backup Timer ({slug})

[Timer]
OnCalendar={oncal_days_out(schedule)}
Persistent=true
RandomizedDelaySec=2m

[Install]
WantedBy=timers.target
"""
        put_file(timer_path, timer_content, None)
        run_systemctl_user("daemon-reload")
        ok, out = run_systemctl_user("enable", "--now", timer_path.name)
        if not ok:
            return False, f"Saved script, but timer enable failed: {out}"
        return True, f"Saved {script_path.name} & enabled timer ({schedule})" + _restic_too_old_note(job) + linger_note()
    else:
        run_systemctl_user("disable", "--now", timer_path.name)
        if timer_path.exists():
            timer_path.unlink()
        run_systemctl_user("daemon-reload")
        why = "timer paused" if schedule.lower() != "manual" else "manual schedule"
        return True, f"Saved {script_path.name} ({why} — timer disabled)" + _restic_too_old_note(job)


def _restic_too_old_note(job: dict) -> str:
    p = job_tool_problem("restic", job)
    return f" ⚠️ {p}" if p else ""


def remove_restic_job_files(slug: str, job: dict | None = None) -> None:
    timer_name = f"restic-backup-{slug}.timer"
    service_name = f"restic-backup-{slug}.service"
    side, side_units = job_side_paths("restic", job or {"name": slug})
    if job is not None:
        trash_save("restic", job, [SYSTEMD_USER_DIR / timer_name, SYSTEMD_USER_DIR / service_name,
                                   SCRIPTS_DIR / f"restic-backup-{slug}.sh", *restic_helper_paths(slug), *side],
                   [(timer_name, "user"), *side_units])
    remove_job_side_files("restic", job or {"name": slug}, side)
    skipped_reports_remove(f"restic-{slug}")   # (its 📄 skipped-files reports)
    run_systemctl_user("disable", "--now", timer_name)
    run_systemctl_user("stop", service_name)
    for p in (
        SYSTEMD_USER_DIR / timer_name,
        SYSTEMD_USER_DIR / service_name,
        SCRIPTS_DIR / f"restic-backup-{slug}.sh",
        *restic_helper_paths(slug),       # (its lists: after the script that reads them)
    ):
        if p.exists():
            p.unlink()
    run_systemctl_user("daemon-reload")


