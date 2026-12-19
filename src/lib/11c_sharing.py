# =========================================================================================
# --- 📡 SHARING: Samba shares & NFS exports from this computer (the text, checks and firewall steps) ---
# =========================================================================================


def selinux_enforcing() -> bool:
    if not shutil.which("getenforce"):
        return False
    rc, out = _run_quiet(["getenforce"], timeout=5)
    return out.strip() == "Enforcing"


def share_path_problem(path: str, samba: bool = False) -> str | None:
    """A folder that can't be written into Samba's / NFS's config as it is: a line break would add settings of its own
    (run as root), a double quote would end the NFS path early."""
    if re.search(r'[\x00-\x1f\x7f"]', path or ""):
        return "That folder's name has a line break, a control character or a double quote — rename it to share it."
    if not (path or "").startswith("/"):
        return "Type the folder's full path, starting with /."
    if samba and (path or "").rstrip().endswith("\\"):      # (there: "goes on on the next line" — the next setting was lost)
        return "That folder's name ends in a backslash, which Samba can't have — rename it to share it."
    return None


def share_exposes_secrets(path: str) -> str | None:
    """Anonymous access / "readable by everyone" on a folder holding your keys and passwords: ~/.ssh, backupmanager's
    settings, rclone's config. Anyone could read them — and ssh refuses private keys others can read (SSH backups
    would stop)."""
    p = os.path.realpath(os.path.expanduser(path))
    home = os.path.realpath(str(HOME))
    if p == "/home" or p == home or home.startswith(p.rstrip("/") + "/"):
        return f"it holds your home folder ({home}) — your SSH keys and saved passwords are in it"
    # (the secret folder itself, one inside it, or the one that holds it: ~/.ssh and ~/.config passed)
    for s in [os.path.join(home, x) for x in (".ssh", ".config/backupmanager", ".config/rclone", ".gnupg")] + \
            ["/etc/backupmanager", "/var/lib/backupmanager", "/root", "/etc/ssh"]:
        r = os.path.realpath(s)
        if p == r or p.startswith(r + "/") or r.startswith(p.rstrip("/") + "/"):
            return f"{s} is in it, or it's inside that folder (keys or saved passwords)"
    for sub in (".ssh", ".config/backupmanager", ".config/rclone", ".gnupg"):
        if os.path.exists(os.path.join(p, sub)):
            return f"it holds {sub} (keys or saved passwords)"
    return None


def nfs_clients_wide(clients: str) -> bool:
    """Is a whole network let in (wider than a /24)? "192.168.0.0/255.255.0.0" is one too."""
    for c in clients.split():
        c = c.split("(")[0]
        if "*" in c:
            return True
        try:
            n = ipaddress.ip_network(c, strict=False)
        except ValueError:
            continue
        if n.prefixlen < (24 if n.version == 4 else 64):
            return True
    return False


def _ini_safe(s: str) -> str:
    # (a backslash at the end means "goes on on the next line": the setting after it was lost)
    return re.sub(r"[\\\s]+$", "", re.sub(r"[\[\]\n\r]", "", s)).strip()


def smb_share_section(sh: dict) -> str:
    path = re.sub(r'[\x00-\x1f\x7f]', '', sh['path'])   # (never a line of its own)
    if path.rstrip().endswith("\\"):
        path += "/"      # (a share saved earlier: the same folder, without a line that goes on on the next one)
    lines = [f"[{_ini_safe(sh['name'])}]",
             f"   # managed by backupmanager — edit it there",
             "   path = " + path]
    if sh.get("comment"):
        lines.append(f"   comment = {_ini_safe(sh['comment'])}")
    anon_ro = bool(sh.get("anon_ro")) and not sh.get("guest")
    # Anonymous read-only: the share is read-only for everyone, and the named users get write
    # access back through "write list" (unless the whole share is read-only).
    lines.append(f"   read only = {'yes' if sh.get('readonly') or anon_ro else 'no'}")
    lines.append(f"   browseable = {'yes' if sh.get('browseable', True) else 'no'}")
    if sh.get("guest"):
        # Anonymous read & write. No "valid users" (it would turn anonymous visitors away); named users
        # can still log in. Everyone acts as the folder's owner so files stay usable.
        lines.append("   guest ok = yes")
        # (anonymous writers never act as root — a root-owned folder (a freshly formatted disk) gave every guest root's
        # rights there: then "nobody")
        if sh.get("force_user"):
            lines.append(f"   force user = {'nobody' if sh['force_user'] == 'root' else sh['force_user']}")
    elif anon_ro:
        # No "valid users" here: it would turn the anonymous visitors away.
        lines.append("   guest ok = yes")
        if sh.get("users") and not sh.get("readonly"):
            lines.append(f"   write list = {' '.join(sh['users'])}")
    else:
        lines.append("   guest ok = no")
        if sh.get("users"):
            lines.append(f"   valid users = {' '.join(sh['users'])}")
    if sh.get("hosts_allow"):
        lines.append(f"   hosts allow = {sh['hosts_allow']} 127.0.0.1")
    lines += ["   create mask = 0664", "   directory mask = 0775"]
    return "\n".join(lines) + "\n"


def smb_shares_conf(shares: list[dict]) -> str:
    head = ("# Generated by backupmanager — changes here are overwritten. Use backupmanager's\n"
            "# Storage → SMB page instead. Included from /etc/samba/smb.conf.\n\n")
    return head + "\n".join(smb_share_section(s) for s in shares)


SMB_MINIMAL_CONF = """# Created by backupmanager (your distro's samba package doesn't ship one).
[global]
   workgroup = WORKGROUP
   server string = %h
   server role = standalone server
   map to guest = bad user
   logging = systemd

"""


def smb_map_to_guest(text: str | None) -> str:
    """Current 'map to guest' value in [global] ('' if unset)."""
    section = ""
    for line in (text or "").splitlines():
        s_ = line.strip()
        m = re.match(r"^\[(.+)\]$", s_)
        if m:
            section = m.group(1).strip().lower()
        elif section == "global" and re.match(r"^map\s+to\s+guest\s*=", s_, re.I):
            return s_.split("=", 1)[1].strip().lower()
    return ""


def smb_conf_with_include(text: str | None, need_guest: bool = False) -> str:
    """Add our include line at the end; for guest/anonymous shares also make sure [global] maps unknown
    users to the guest account ('map to guest = bad user'), unless the admin set it explicitly."""
    base = text if text and text.strip() else SMB_MINIMAL_CONF
    if need_guest and not smb_map_to_guest(base):
        lines = base.splitlines()
        for i, line in enumerate(lines):
            if line.strip().lower() == "[global]":
                # Samba has no end-of-line comments, so the note goes on its own line.
                lines[i + 1:i + 1] = ["   # added by backupmanager for guest/anonymous shares:",
                                      "   map to guest = bad user"]
                base = "\n".join(lines) + "\n"
                break
    if any(ln.strip() == SMB_INCLUDE_LINE for ln in base.splitlines()):
        return base if base.endswith("\n") else base + "\n"
    # At the very end: the included file starts new [share] sections, so nothing may follow it.
    return base.rstrip("\n") + f"\n\n# Shares managed by backupmanager:\n{SMB_INCLUDE_LINE}\n"


def nfs_export_line(ex: dict) -> str:
    opts = ["ro" if ex.get("readonly") else "rw", "sync" if not ex.get("async") else "async", "no_subtree_check"]
    if ex.get("squash") == "none":
        opts.append("no_root_squash")
    elif ex.get("squash") == "all":
        # (every client acts as one account — never root (uid 0): a root-owned folder made every client root there,
        # able to leave a setuid-root file for any local user; then nobody)
        au, ag = int(ex.get("anonuid", 65534) or 65534), int(ex.get("anongid", 65534) or 65534)
        opts += ["all_squash", f"anonuid={au or 65534}", f"anongid={ag or 65534}"]
    elif ex.get("squash") == "anon_ro":
        opts[0] = "ro"  # anonymous read-only is read-only whatever the checkbox says
        opts += ["all_squash", "anonuid=65534", "anongid=65534"]
    raw = re.sub(r'[\x00-\x1f\x7f"]', "", ex["path"])      # (never a line or an option of its own)
    path = raw if " " not in raw else f'"{raw}"'
    clients = ex.get("clients") or "*"
    return f"{path}\t" + " ".join(f"{c}({','.join(opts)})" for c in clients.split())


def nfs_exports_text(exports: list[dict]) -> str:
    return ("# Generated by backupmanager — changes here are overwritten. Use backupmanager's\n"
            "# Storage → NFS page instead.\n"
            + "".join(nfs_export_line(e) + "\n" for e in exports))


def write_temp(text: str, suffix: str = "") -> str:
    with tempfile.NamedTemporaryFile("w", delete=False, suffix=suffix, prefix="backupmanager-",
                                     errors="surrogateescape") as tmp:      # (smb.conf's own bytes go back as they were)
        tmp.write(text)      # (yours alone, as made: smb.conf may be readable by root only, and root installs the copy)
        return tmp.name


def smb_validate(conf_text: str, shares_text: str) -> tuple[bool, str]:
    """testparm on the proposed config (include pointed at a temp copy of the shares file)."""
    if not shutil.which("testparm"):
        return True, "testparm not available — skipped the check."
    shares_tmp = write_temp(shares_text, ".conf")
    warned: list[str] = []
    conf_tmp = write_temp(conf_text.replace(SMB_INCLUDE_LINE, f"include = {shares_tmp}"), ".conf")
    try:
        rc, out = _run_quiet(["testparm", "-s", "--suppress-prompt", conf_tmp], timeout=30, warned=warned)
    finally:
        os.unlink(shares_tmp)
        os.unlink(conf_tmp)
    # (only what testparm says about a setting of these shares: its listing holds your own folder names and descriptions, and
    # an "error" in one of those refused the share; an old setting of your own smb.conf it doesn't know stops nothing)
    bad = [ln for ln in warned if (m := re.search(r'unknown parameter[^"]*"([^"]+)"', ln, re.I)) and
           re.search(rf"^\s*{re.escape(m[1])}\s*=", shares_text, re.M | re.I)]
    return rc == 0 and not bad, "\n".join(bad) or out.strip()[-600:]


def smb_existing_shares() -> list[dict]:
    """Shares Samba knows about (all files), for showing ones not managed here."""
    if not shutil.which("testparm"):
        return []
    rc, out = _run_quiet(["testparm", "-s", "--suppress-prompt"], timeout=30)
    shares, cur = [], None
    for line in out.splitlines():
        m = re.match(r"^\[(.+)\]$", line.strip())
        if m:
            cur = None if m.group(1).lower() in ("global",) else {"name": m.group(1), "path": ""}
            if cur:
                shares.append(cur)
        elif cur is not None and "=" in line:
            k, _, v = line.strip().partition("=")
            if k.strip() == "path":
                cur["path"] = v.strip()
    return shares


def smb_users_with_password() -> set[str] | None:
    rc, out = _run_quiet(["sudo", "-n", "pdbedit", "-L"], timeout=15)
    if rc != 0:
        return None
    return {ln.split(":")[0] for ln in out.splitlines() if ":" in ln}


def firewall_steps(kind: str, service: str, ports: list[str], subnet: str = "") -> list[list[str]]:
    if kind == "firewalld":
        if subnet:
            return [["sudo", "firewall-cmd", "--permanent",
                     f'--add-rich-rule=rule family="{"ipv6" if ":" in subnet else "ipv4"}" source address="{subnet}" '
                     f'service name="{service}" accept'],
                    ["sudo", "firewall-cmd", "--reload"]]
        return [["sudo", "firewall-cmd", "--permanent", f"--add-service={service}"],
                ["sudo", "firewall-cmd", "--reload"]]
    return []


def client_networks(clients: str) -> list[str]:
    """The networks a share's 'allowed clients' name, for firewall rules: 192.168.1.0/24, one address
    (192.168.1.20 → /32), Samba's '192.168.1.' (→ 192.168.1.0/24). Names, '*' and 'ALL' can't become a rule."""
    out = []
    for raw in re.split(r"[\s,]+", clients or ""):
        c = re.sub(r"\(.*$", "", raw.strip())   # (NFS options after the client)
        if re.fullmatch(r"(\d{1,3}\.){1,3}", c):   # Samba's prefix form
            parts = c.rstrip(".").split(".")
            c = ".".join(parts + ["0"] * (4 - len(parts))) + f"/{8 * len(parts)}"
        try:
            out.append(str(ipaddress.ip_network(c, strict=False)))
        except ValueError:
            continue
    return list(dict.fromkeys(out))


def share_firewall_steps(kind: str, service: str, ports: list[str], clients: str) -> list[list[str]]:
    """One rule per allowed network — never opened to everyone when the clients aren't networks (then: none)."""
    if kind == "ufw":      # (in one go: each rule moves the numbers of the next)
        nets = client_networks(clients)
        return ufw_open_steps(ports, nets, ufw_read_rules()) if nets else []
    return [s for net in client_networks(clients) for s in firewall_steps(kind, service, ports, net)
            if s[-1] not in ("--reload",)] + ([["sudo", "firewall-cmd", "--reload"]] if kind == "firewalld" and
                                               client_networks(clients) else [])


def guest_access_problems(path: str) -> list[str]:
    """Why anonymous visitors (Samba's guest account, 'nobody') couldn't read this folder."""
    probs = []
    p = Path(path)
    try:
        mode = p.stat().st_mode
        if mode & 0o005 != 0o005:
            probs.append(f"{path} isn't readable by 'others' (permissions {oct(mode & 0o777)[2:]})")
    except OSError:
        return []
    for parent in p.parents:
        try:
            if parent.stat().st_mode & 0o001 == 0:
                probs.append(f"{parent} doesn't let 'others' pass through it (no o+x) — common for home folders; "
                             "a folder outside your home (e.g. under /srv) avoids this")
                break
        except OSError:
            break
    return probs


ANON_WARNING = (
    "⚠️ SECURITY — anonymous access: anyone who can reach this computer{where} can open this share WITHOUT a "
    "password and read (and copy) every file in it and in its subfolders. There's no record of who did. "
    "Only use it for files you'd be happy for anyone on that network to have — never for documents, photos, "
    "backups, keys or anything personal — and limit it to your own network with 'Only allow this network'.\n"
    "Note: Windows 11 Pro / Enterprise refuse password-less (guest) connections by default, so Windows PCs will "
    "still need to log in as one of the named users; anonymous access mainly helps Linux, macOS, phones and TVs.")


def firewall_fields(fw: str, what: str, ports: str) -> list[dict]:
    """Opt-in firewall change for the share wizards: off by default, with a warning that says exactly
    what would change."""
    if not fw:
        return []
    return [
        {"kind": "note", "value": f"[bold yellow]⚠️ Firewall:[/bold yellow] {fw} is running on this computer and may "
                                  f"block {what} ({ports}). backupmanager leaves your firewall alone unless you tick "
                                  "the box below. If you do, a permanent rule is added for the network you allowed (none "
                                  "if you left that empty: it's never opened to everyone), and it is [bold]not removed[/bold] when you "
                                  "stop sharing — remove it yourself if you no longer need it."},
        {"kind": "checkbox", "id": "fw", "label": f"Add a firewall rule for {what} ({fw}) — optional",
         "value": False},
    ]


def firewall_review_text(fw: str, open_fw: bool, steps: list[list[str]], what: str, ports: str) -> str:
    if not fw:
        return ""
    if open_fw:
        rules = [shlex.join(c) for c in steps if c[:2] in (["sudo", "firewall-cmd"], ["sudo", "ufw"])]
        said = "".join("\n" + c[-1] for c in steps if c[:1] == ["printf"])
        if not rules and said:
            return "\n\nFirewall: not changed." + said
        if not rules:
            return (f"\n\nFirewall: not changed — no network or address was given as allowed (left empty, a name or '*'), "
                    f"and opening {ports} to everyone isn't done for you. Allow it from your network yourself.")
        return ("\n\n⚠️ FIREWALL WILL BE CHANGED (you opted in): " + "; ".join(rules)
                + ". This rule stays after you stop sharing; remove it yourself if you no longer need it." + said)
    return (f"\n\nFirewall: not changed. If other computers can't connect, {fw} may be blocking {what} — "
            f"allow {ports} from your network yourself, or run this wizard again and opt in.")


def selinux_share_steps(path: str) -> list[list[str]]:
    """Samba may read the shared folder under SELinux. Never by relabelling a folder that holds your home or your keys: with Samba's
    label on ~/.ssh, sshd may not read who is let in, and every key login to this computer is refused. SELinux has a switch for
    sharing homes; for another folder with keys in it there's none."""
    if not share_exposes_secrets(path):
        return selinux_label_steps(path, "samba_share_t")
    return [["sudo", "setsebool", "-P", "samba_enable_home_dirs", "on"]] if share_in_homes(path) else []


def share_in_homes(path: str) -> bool:
    p, home = os.path.realpath(os.path.expanduser(path)), os.path.realpath(str(HOME))
    return p == home or p.startswith(home + "/") or re.fullmatch(r"/home(/.*)?", p) is not None


def selinux_note(path: str) -> str:
    """What the person is told about it, before."""
    why = share_exposes_secrets(path)
    if not why:
        return ""
    return (f"\n\n⚠️ SELinux: the files aren't labelled for Samba, because {why}: with that label, key logins to this computer would be refused. " +
            ("Instead, Samba is allowed to share home folders (samba_enable_home_dirs)." if share_in_homes(path) else
             "Samba will probably not be allowed to read it. Share a folder inside it instead.") + selinux_undo_text(path))


def selinux_undo_text(path: str) -> str:
    """For a folder an earlier version did label."""
    pat = shlex.quote(re.sub(r"([.+*?^$()\[\]{}|\\])", r"\\\1", path) + "(/.*)?")
    return (f"\nAn earlier version labelled such a folder, and key logins to this computer may be refused since. To undo it:\n"
            f"  sudo semanage fcontext -d {pat}\n  sudo restorecon -RF {shlex.quote(path)}")


def share_new_folder_step(path: str, user: str) -> list[str]:
    """A shared folder that isn't there yet, made for the person who'll write in it (plain mkdir with sudo made it root's: the
    share said read-write, and nobody could write). The folders above it stay root's."""
    import pwd
    try:
        gid = pwd.getpwnam(user).pw_gid if user else os.getgid()
    except KeyError:
        user, gid = "", os.getgid()
    return ["sudo", "install", "-d", "-o", user or str(os.getuid()), "-g", str(gid), "-m", "755", path]


def selinux_label_steps(path: str, setype: str) -> list[list[str]]:
    # (a label set with chcon is undone by the next full relabel — the share then stops being readable: the lasting
    # way is semanage, which minimal Rocky / Alma / openSUSE installs lack: installed first)
    pre = []
    if not shutil.which("semanage"):
        pm = "dnf" if shutil.which("dnf") else "zypper" if shutil.which("zypper") else ""
        if pm:
            pre = [["sudo", pm, "install", "-y", "policycoreutils-python-utils"]]
        else:
            return [["sudo", "chcon", "-R", "-t", setype, path]]
    # (-a fails when the label is there already — every later edit of a share stopped here; the path is a pattern: "." means any)
    pat = re.sub(r"([.+*?^$()\[\]{}|\\])", r"\\\1", path) + "(/.*)?"
    q = shlex.join(["-t", setype, pat])
    return pre + [["sudo", "sh", "-c", f"semanage fcontext -a {q} 2>/dev/null || semanage fcontext -m {q}"],
                  ["sudo", "restorecon", "-R", path]]


