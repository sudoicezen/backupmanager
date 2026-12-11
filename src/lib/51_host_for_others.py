# --- 🏠 BACK UP SOMEONE ELSE HERE: RETIRED (owner, 2026-12-11 — hosting other people's backups is a security risk
# not worth carrying). What's left: guests set up by 2026.12.10.176–.188 can still be revoked — their key removed,
# their account locked — so no one's access is ever left behind. Nothing new can be set up. ---

GUESTS_HOME = Path("/var/lib/backupmanager/guests")      # the guest accounts' homes (their authorized_keys)
HFO_NAME_RE = re.compile(r"[a-z][a-z0-9-]{1,20}")
HFO_PATH_RE = re.compile(r"/[A-Za-z0-9._/-]+")


def hfo_account(name: str) -> str:
    return f"bm-{name}"


def hfo_check(g: dict) -> None:
    """A guest's name (and folder, when known) as written into the root script that revokes it — checked first (the
    settings file is yours: a hand-edited guest must never become a root command)."""
    p = str(g.get("path", "") or "")
    if not HFO_NAME_RE.fullmatch(str(g.get("name", ""))) or \
            (p and (not HFO_PATH_RE.fullmatch(p) or any(x in (".", "..") for x in p.split("/")))):
        raise ValueError(f"guest settings not safe to use: {g.get('name')!r}")


def hfo_leftover_guests(state: dict) -> list[dict]:
    """Guests that may still be able to push here: the ones in your settings, and any account folder left in
    GUESTS_HOME (settings restored from an older copy, or lost). Each {name, path ('' = not known)}."""
    out = {g["name"]: {"name": g["name"], "path": g.get("path", "")} for g in state.get("guests") or []
           if isinstance(g, dict) and HFO_NAME_RE.fullmatch(str(g.get("name", "")))}
    try:
        for d in GUESTS_HOME.iterdir():
            if d.is_dir() and HFO_NAME_RE.fullmatch(d.name) and (d.name not in out) and \
                    d.name not in (state.get("guests_revoked") or []):
                out[d.name] = {"name": d.name, "path": ""}
    except OSError:
        pass
    return list(out.values())


def hfo_revoke_sh(g: dict) -> str:
    hfo_check(g)
    q = shlex.quote
    where = g.get("path") or "its folder"
    return f"""#!/usr/bin/env bash
# backupmanager: stop a guest pushing here — their key goes, their account is locked, anything they run now ends.
# Their data stays (remove it yourself when you're sure).
set -uo pipefail
ACCT={q(hfo_account(g['name']))}; SSHD={q(str(GUESTS_HOME / g['name'] / '.ssh'))}
# locked and stopped FIRST: nothing of theirs runs while their folder is touched
usermod -L -e 1 "$ACCT" 2>/dev/null || true
pkill -KILL -u "$ACCT" 2>/dev/null || true
# their .ssh is in a folder they owned: if it's a link (to someone else's keys), the link itself goes — root never
# deletes anything through it
if [ -L "$SSHD" ]; then rm -f "$SSHD" || exit 1
elif [ -d "$SSHD" ]; then rm -f "$SSHD/authorized_keys" || {{ echo "Couldn't remove $SSHD/authorized_keys"; exit 1; }}
fi
[ ! -e "$SSHD/authorized_keys" ] || exit 1
echo "✅ $ACCT can't push here any more (data kept in {where.replace(chr(34), '')})."
"""
