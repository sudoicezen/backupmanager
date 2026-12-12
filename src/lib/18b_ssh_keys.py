# ── SSH keys: best practice checks and revoking a key on a host ───────────────────────────────────────────────
# One key per computer, made on that computer, never copied: then a lost or retired computer is one key to revoke,
# and nothing else has to change. Everything here reads PUBLIC keys and the private key's header only (to see
# whether it has a passphrase) — never the secret part.

SSH_KEY_RE = re.compile(r"(?:^|\s)((?:ssh|ecdsa|sk)-[A-Za-z0-9@._-]+)\s+([A-Za-z0-9+/]+=*)(?:\s+(.*))?$")
SSH_BLOB_RE = re.compile(r"^[A-Za-z0-9+/]{16,}=*$")


def ssh_key_fields(line: str) -> dict | None:
    """A public key line (id_x.pub, or an authorized_keys line with options in front) → type, blob, comment,
    options, SHA256 fingerprint (the same as ssh-keygen -l prints). None for blank, comment or unreadable lines."""
    import base64
    import hashlib
    line = (line or "").strip()
    if not line or line.startswith("#"):
        return None
    m = SSH_KEY_RE.search(line)
    if not m:
        return None
    kind, blob, comment = m.group(1), m.group(2), (m.group(3) or "").strip()
    try:
        raw = base64.b64decode(blob, validate=True)
    except Exception:
        return None
    fp = "SHA256:" + base64.b64encode(hashlib.sha256(raw).digest()).decode().rstrip("=")
    return {"type": kind, "blob": blob, "comment": comment, "options": line[:m.start(1)].strip(), "fp": fp,
            "bits": ssh_rsa_bits(raw) if kind == "ssh-rsa" else 0}


def ssh_rsa_bits(raw: bytes) -> int:
    """The size of an RSA public key (its blob: string type, mpint e, mpint n)."""
    try:
        i, parts = 0, []
        for _ in range(3):
            n = int.from_bytes(raw[i:i + 4], "big")
            parts.append(raw[i + 4:i + 4 + n])
            i += 4 + n
        return int.from_bytes(parts[2], "big").bit_length()
    except Exception:
        return 0


def ssh_private_key_has_passphrase(priv: str) -> bool | None:
    """Reads the private key's HEADER only (its cipher name), never the key: True / False / None (can't tell)."""
    import base64
    try:
        with open(priv, "r", errors="replace") as fh:
            text = fh.read(1024)          # (the header and the cipher's name: the first few hundred bytes)
    except OSError:
        return None
    if "BEGIN OPENSSH PRIVATE KEY" in text:
        body = "".join(x for x in text.splitlines() if x and not x.startswith("-----"))
        try:
            raw = base64.b64decode(body[:200] + "=" * (-len(body[:200]) % 4))
        except Exception:
            return None
        magic = b"openssh-key-v1\x00"
        if not raw.startswith(magic):
            return None
        n = int.from_bytes(raw[len(magic):len(magic) + 4], "big")
        return raw[len(magic) + 4:len(magic) + 4 + n] != b"none"
    if "PRIVATE KEY-----" in text:      # (older PEM files say so in their header)
        return "ENCRYPTED" in text.split("\n\n")[0] or "BEGIN ENCRYPTED PRIVATE KEY" in text
    return None


def ssh_key_advice(k: dict) -> list[str]:
    """What's worth changing about one of this computer's keys (k from list_local_ssh_pubkeys), plain words."""
    out: list[str] = []
    try:
        f = ssh_key_fields(Path(k["pub_path"]).read_text(errors="replace"))
    except OSError:
        f = None
    if not f:
        return ["Its public key file can't be read."]
    if f["type"] == "ssh-dss":
        out.append("DSA: an old, weak kind of key that current SSH servers refuse. Make a new Ed25519 key.")
    elif f["type"] == "ssh-rsa" and 0 < f["bits"] < 3072:
        out.append(f"RSA {f['bits']} bits: weaker than recommended (3072+). Make a new Ed25519 key.")
    label = f["comment"].strip('"\'')
    host = label.rsplit("@", 1)[1].split()[0].strip('"\'') if "@" in label else ""
    me = os.uname().nodename
    # (an e-mail address as the label — many guides say to — or localhost isn't a computer's name)
    if host and "." not in host and host.lower() not in ("localhost", me.split(".")[0].lower()):
        out.append(f"Its label names another computer ({host}). If this key was copied from there (and not just "
                   "made before this computer was renamed), give each computer its own key: then losing one means "
                   "revoking one key, not replacing it everywhere.")
    try:
        if os.stat(k["priv_path"]).st_mode & 0o077:
            out.append(f"Others on this computer can read the private key: chmod 600 {k['priv_path']}")
    except OSError:
        pass
    if not f["type"].startswith("sk-") and ssh_private_key_has_passphrase(k["priv_path"]) is False:
        # (a hardware key's file is useless without the token itself: no passphrase needed)
        out.append("No passphrase: anyone who gets a copy of the file can use it. That's needed for a key that "
                   "scheduled backups use on their own. Then keep that key for backups only, and limit it on the "
                   "server (see SSH key best practices). For your own logins, add one: "
                   f"ssh-keygen -p -f {k['priv_path']}")
    return out


def ssh_key_label() -> str:
    """A new key's label: whose and which computer, and when — what a server's list of allowed keys shows."""
    import getpass
    try:
        who = getpass.getuser()
    except Exception:
        who = "me"
    return f"{who}@{os.uname().nodename} {time.strftime('%Y-%m-%d')}"


def authorized_keys_entries(text: str) -> list[dict]:
    """The keys in an authorized_keys file, in order (line number, type, comment, fingerprint, options)."""
    out = []
    for n, line in enumerate((text or "").splitlines(), start=1):
        f = ssh_key_fields(line)
        if f:
            out.append({**f, "line": n})
    return out


SSH_AUTH_FILES = (".ssh/authorized_keys", ".ssh/authorized_keys2")   # (sshd's default: it reads both)

# awk: does this line allow key k? (the key data right after its type — never text inside another key's options;
# a Windows line ending ignored, as sshd does)
_AK_HIT = (r'function hit(  l,n,a,i){ l=$0; sub(/\r$/,"",l); n=split(l,a,/[ \t]+/); '
           r'for(i=1;i<n;i++) if(a[i] ~ /^(ssh|ecdsa|sk)-/ && a[i+1]==k) return 1; return 0 }')


def ssh_revoke_command(blob: str) -> str:
    """The shell (sh) script that removes ONE key from the files sshd reads by default on a host (~/.ssh/
    authorized_keys and authorized_keys2): a dated copy is kept next to each first, the new file is written beside
    it and moved into place (never half-written), a linked file is changed where it really lives, and it's checked
    afterwards. Prints "REVOKED <copies>" and exits 0 when it removed it somewhere; exit 4 = in neither file."""
    if not SSH_BLOB_RE.match(blob or ""):
        raise ValueError("not an SSH key")
    return (
        "k='" + blob + "'; done=''; any=''\n"
        "has() { awk -v k=\"$k\" '" + _AK_HIT + " hit() {f=1} END{exit !f}' \"$1\"; }\n"
        "for f in \"$HOME/" + SSH_AUTH_FILES[0] + "\" \"$HOME/" + SSH_AUTH_FILES[1] + "\"; do\n"
        "  [ -f \"$f\" ] || continue; any=1\n"
        "  [ -L \"$f\" ] && f=$(readlink -f \"$f\")\n"
        "  [ -r \"$f\" ] || { [ -n \"$done\" ] && echo \"PARTLY$done\"; echo \"Can't read $f (only root can?) - "
        "nothing was changed there.\"; exit 5; }\n"
        "  has \"$f\" || continue\n"
        "  b=\"$f.before-revoke-$(date +%Y%m%d-%H%M%S)\"\n"
        "  cp -p -- \"$f\" \"$b\" || { [ -n \"$done\" ] && echo \"PARTLY$done\"; echo \"Couldn't keep a copy of $f first - nothing was changed there.\"; exit 5; }\n"
        "  t=$(mktemp \"$f.XXXXXX\") || { [ -n \"$done\" ] && echo \"PARTLY$done\"; echo \"Couldn't write next to $f - nothing was changed there.\"; exit 5; }\n"
        "  awk -v k=\"$k\" '" + _AK_HIT + " !hit()' \"$f\" > \"$t\" && chmod 600 \"$t\" && mv -f -- \"$t\" \"$f\" || "
        "{ rm -f \"$t\"; [ -n \"$done\" ] && echo \"PARTLY$done\"; echo \"Couldn't write $f - nothing was changed there.\"; exit 5; }\n"
        "  ! has \"$f\" || { [ -n \"$done\" ] && echo \"PARTLY$done\"; echo \"The key is still in $f.\"; exit 6; }\n"
        "  done=\"$done $b\"\n"
        "done\n"
        "[ -n \"$done\" ] && { echo \"REVOKED$done\"; exit 0; }\n"
        "[ -n \"$any\" ] || { echo \"There's no ~/.ssh/authorized_keys there - this server keeps its keys elsewhere "
        "(ask its admin, or see AuthorizedKeysFile in its sshd_config).\"; exit 3; }\n"
        "echo \"That key isn't in ~/.ssh/authorized_keys or authorized_keys2 there (already removed, or kept elsewhere).\"; exit 4\n"
    )


SSH_READ_KEYS = ('for f in ~/.ssh/authorized_keys ~/.ssh/authorized_keys2; do [ -f "$f" ] || continue; '
                 '{ [ -r "$f" ] && cat "$f" && echo; } || echo "BM-UNREADABLE $f"; done; echo BM-READ-OK')

def remote_sh(script: str) -> str:
    """A script for a host's shell, whatever that shell is (bash, zsh, fish…): handed to sh as base64 text."""
    import base64
    return "echo " + base64.b64encode(script.encode()).decode() + " | base64 -d | sh"


SSH_KEY_BEST_PRACTICES = """\
SSH KEYS: THE HABITS THAT KEEP A LOST COMPUTER FROM BECOMING A LOST SERVER

1. One key per computer, made on that computer. Never copy a private key (id_ed25519, without .pub) to another
computer. Make a fresh one there: ➕ Add Host on that computer makes one. If a laptop is lost, stolen or retired,
you revoke just its key, and every other computer keeps working.

2. Ed25519. Short, fast and strong. RSA only for old servers that can't do Ed25519, and then 3072 bits or more.
DSA keys are refused by current SSH servers.

3. A label that says where it lives. The comment at the end of a key (e.g. alex@laptop 2026-12) is what you
see in a server's list of allowed keys. With one key per computer, that's how you know which line to remove.

4. A passphrase, except for keys that work on their own. A passphrase means a stolen key file is useless.
Scheduled backups can't type one, so a backup key usually has none: keep it for backups only, and limit what it
can do on the server (point 6).

5. Revoke what's no longer used. A lost or retired computer: on 🔑 Hosts & Keys, pick each host › 🗝 Keys
allowed on this host › revoke that computer's key. Replacing a key: set the new one up on every host, test it,
then revoke the old one. Every key a server allows is a way in; old ones are forgotten ways in.
For experienced users: sshd's RevokedKeys file blocks a key on the whole server even if someone adds it back
(ssh-keygen -k makes one). Careful: if sshd can't read that file, NOBODY can log in with a key there.

6. Limit backup keys on the server. In the server's ~/.ssh/authorized_keys, options in front of a key limit it:
  restrict  no shell tricks: no port, agent or X11 forwarding, no terminal
  from="192.168.1.20"  only from this address
  command="…"  only this one command (e.g. a restic or borg server in append-only mode: 🧰 Tools has the line)
A backup key that's stolen then can't open a shell, and can't delete your backups.

7. Keep private keys private. ~/.ssh is 700 and private keys 600 (ssh refuses keys others can read). Don't
put ~/.ssh in a sync folder or a cloud drive.

8. Check the server's fingerprint the first time. When ssh asks "Are you sure you want to continue
connecting?", compare the fingerprint with the one the server shows (ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
on the server). Afterwards ssh warns you if it ever changes.

Sources: OpenSSH's manuals (sshd(8) "AUTHORIZED_KEYS FILE FORMAT", ssh-keygen(1)); NIST IR 7966 "Security of
Interactive and Automated Access Management Using Secure Shell (SSH)".
"""
