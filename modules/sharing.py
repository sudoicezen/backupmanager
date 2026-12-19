"""backupmanager module: sharing — sharing folders from this computer (Samba shares, NFS exports)

BUILT by tools/build.py from the src/ pieces listed under "@module sharing" in src/PARTS: edit those,
not this file. It runs inside backupmanager.py's own namespace, after its SHA-256 matched the one
that version of backupmanager.py expects; its page methods are added to BackupManagerApp."""
MODULE_KIND = "namespace"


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


class _ModuleAppMethods:     # (methods of BackupManagerApp — copied onto it when the module loads)
    # ---------------- SMB shares (server) ----------------
    def refresh_smbshares_page(self) -> None:
        mine = self.state.setdefault("smb_shares", [])
        svc = smb_service()
        active = run_systemctl_system_active(svc)
        fw = firewall_kind()
        line = (f"Samba service ({svc}): {'[green]running[/green]' if active else '[yellow]not running[/yellow]'}"
                f" · firewall: {fw or 'none detected'}"
                + (" · SELinux: enforcing" if selinux_enforcing() else ""))
        if not shutil.which("smbd"):
            line = "[yellow]Samba isn't installed — Share a Folder… offers to install it.[/yellow]"
        self.query_one("#smb-status", Label).update(line)
        t = self.query_one("#smb-table", DataTable)
        t.clear()
        names = {s["name"].lower() for s in mine}
        self.smb_rows = []
        for sh in mine:
            who = ", ".join(sh.get("users", []))   # (not `names`: that's the set of shares made here, used below)
            if sh.get("guest"):
                access = "⚠️ anonymous read & write" + (f" + {who}" if who else "")
            elif sh.get("anon_ro"):
                access = (who + " + " if who else "") + "⚠️ anonymous read-only"
            else:
                access = who or "?"
            t.add_row(sh["name"], sh["path"], access, "read-only" if sh.get("readonly") else "read-write",
                      "✅ backupmanager")
            self.smb_rows.append(sh)
        for sh in smb_existing_shares() if shutil.which("testparm") else []:
            if sh["name"].lower() not in names and sh["name"].lower() not in ("homes", "printers", "print$"):
                t.add_row(sh["name"], sh["path"], "—", "—", "other (smb.conf)")
                self.smb_rows.append({**sh, "external": True})

    def _smb_selected(self) -> dict | None:
        t = self.query_one("#smb-table", DataTable)
        rows = getattr(self, "smb_rows", [])
        if rows and t.cursor_row is not None and 0 <= t.cursor_row < len(rows):
            r = rows[t.cursor_row]
            if r.get("external"):
                self.set_status(f"'{r['name']}' is defined in your own smb.conf — edit it there.")
                return None
            return r
        self.set_status("Select a share first.")
        return None

    def _smb_wizard(self, existing: dict | None = None) -> None:
        if not self.require_dep_ids(["samba", "sudo"], "Share a folder over SMB"):
            return
        cur = existing or {}
        others = {s["name"].lower() for s in self.state.get("smb_shares", []) if s is not existing}
        fields = [
            {"kind": "note", "value": "Step 1 of 3 — the folder and the name other computers see."},
            {"kind": "paths", "id": "path", "label": "Folder to share (one):", "value": [cur["path"]] if cur else []},
            {"kind": "input", "id": "name", "label": "Share name (what others see):", "value": cur.get("name", "")},
            {"kind": "input", "id": "comment", "label": "Description (optional):", "value": cur.get("comment", "")},
            {"kind": "checkbox", "id": "readonly", "label": "Read-only (others can't change files)",
             "value": cur.get("readonly", False)},
            {"kind": "select", "id": "anon", "label": "Anonymous access (no password needed):",
             "value": "rw" if cur.get("guest") else ("ro" if cur.get("anon_ro") else "off"),
             "options": [("Off — only named users with a Samba password (recommended)", "off"),
                         ("Read-only — anyone can read; named users log in to change files", "ro"),
                         ("Read and write — anyone can read, change and delete files", "rw")]},
            {"kind": "note", "value": "[dim]Both anonymous choices show a security warning you must confirm before "
                                      "anything is applied.[/dim]"},
            {"kind": "checkbox", "id": "browseable", "label": "Visible when browsing the network",
             "value": cur.get("browseable", True)},
        ]

        def validate(v):
            if len(v["path"]) != 1:
                return "Choose exactly one folder."
            if v["path"][0] in ("/", "/etc", "/root", "/boot", "/usr", "/var"):
                return "Don't share a system folder."
            bad = share_path_problem(v["path"][0], samba=True)
            if bad:
                return bad
            if v.get("anon") in ("ro", "rw"):
                why = share_exposes_secrets(v["path"][0])
                if why:
                    return (f"Not anonymously: {why}. Anyone on the network could read them (and ssh stops using a "
                            "key others can read). Share a folder inside it instead, or keep access to named users.")
            name = v["name"] or os.path.basename(v["path"][0])
            if not re.match(r"^[A-Za-z0-9][A-Za-z0-9 _.-]{0,79}$", name):
                return "Share names use letters, digits, spaces, _ . - (max 80)."
            if name.lower() in others | {"global", "homes", "printers", "print$", "ipc$"}:
                return f"A share called '{name}' already exists."
            return None

        def step1(v):
            if not v:
                return
            self._smb_wizard2({**v, "path": v["path"][0], "name": v["name"] or os.path.basename(v["path"][0])},
                              existing)

        self.push_screen(FormModal("📤 Share a folder (SMB)", fields, "Next ›", "primary", validate), step1)

    def _smb_wizard2(self, v: dict, existing: dict | None) -> None:
        cur = existing or {}
        me = os.environ.get("USER", "")
        fw, se = firewall_kind(), selinux_enforcing()
        subnet = default_subnet()
        fields = [
            {"kind": "note", "value": "Step 2 of 3 — who may connect."},
            {"kind": "note", "value": {
                "off": "[dim]Anonymous access: off — only the named users below can connect.[/dim]",
                "ro": "[bold yellow]Anonymous access: READ-ONLY[/bold yellow] (chosen on the previous screen) — named "
                      "users below log in to change files (optional).",
                "rw": "[bold red]Anonymous access: READ AND WRITE[/bold red] (chosen on the previous screen) — anyone "
                      "can change files; named users below are optional.",
            }[v.get("anon", "off")]},
            {"kind": "input", "id": "users",
             "label": "Named users (space separated, must exist on this computer)"
                      + (":" if v.get("anon", "off") == "off" else " — optional:"),
             "value": " ".join(cur.get("users", [me] if me else []))},
            {"kind": "input", "id": "hosts", "label": f"Only allow this network (optional, e.g. {subnet or '192.168.1.0/24'}):",
             "value": cur.get("hosts_allow", "")},
        ]
        perm_probs = guest_access_problems(v["path"])
        if perm_probs:
            fields.append({"kind": "note", "value": "[yellow]If you choose a password-less option:[/yellow] anonymous "
                                                    "visitors read files as the 'nobody' user, and right now "
                                                    + "; ".join(perm_probs) + "."})
            fields.append({"kind": "checkbox", "id": "chmod",
                           "label": f"Let everyone read files in {v['path']} (chmod -R o+rX) — optional, changes permissions",
                           "value": False})
        fields += firewall_fields(fw, "Samba", "TCP 445 and 139")
        if se:
            fields.append({"kind": "checkbox", "id": "se",
                           "label": "Label the folder for Samba (SELinux samba_share_t — required on Fedora/RHEL)",
                           "value": True})
        known = {u[0] for u in local_users()} | {"root"}

        def validate(x):
            us = x["users"].split()
            if v.get("anon", "off") == "off" and not us:
                return "Name at least one user, or go back and allow anonymous access."
            bad = [u for u in us if u not in known]
            if bad:
                return f"No such local user: {', '.join(bad)}."
            if x["hosts"] and not re.match(r"^[0-9A-Fa-f.:/ ]+$", x["hosts"]):
                return "Networks look like 192.168.1.0/24 (space separated)."
            return None

        def step2(x):
            if not x:
                return
            try:
                owner = Path(v["path"]).owner() if Path(v["path"]).exists() else me
            except (KeyError, OSError):
                owner = me
            anon = v.get("anon", "off")
            share = {"name": v["name"], "path": v["path"], "comment": v["comment"], "readonly": v["readonly"],
                     "browseable": v["browseable"],
                     # "guest" = anonymous read & write; "anon_ro" = anonymous read-only (named users may write).
                     "guest": anon == "rw", "anon_ro": anon == "ro",
                     "users": x["users"].split(),
                     # Anonymous writers act as the folder's owner, so their files are usable afterwards.
                     "force_user": owner if anon == "rw" else "", "hosts_allow": x["hosts"].strip()}
            self._smb_review(share, existing, bool(x.get("fw")), bool(x.get("se")), fw, bool(x.get("chmod")))

        self.push_screen(FormModal("📤 Share a folder (SMB)", fields, "Next ›", "primary", validate), step2)

    @staticmethod
    def _smb_writer(share: dict) -> str:
        """Who a new shared folder is made for ("" = you): you when you may use it or it's anonymous, else the first one named."""
        me, users = os.environ.get("USER", ""), [u for u in share.get("users") or [] if u != "root"]
        return "" if share.get("guest") or me in users or not users else users[0]

    def _smb_apply_plan(self, shares: list[dict], new_share: dict | None, open_fw: bool, label_se: bool,
                        fw: str, chmod: bool = False) -> tuple[list[list[str]], list[str], str]:
        """(steps, temp files to delete afterwards, error). Validates with testparm first."""
        # (one that only root may read was taken for "there's none", and a nearly empty one written over it)
        raw = read_bytes_maybe_root(str(SMB_CONF))
        if raw is None and (SMB_CONF.exists() or not os.access(SMB_CONF.parent, os.X_OK) and SMB_CONF.parent.exists()):
            return [], [], f"{SMB_CONF} couldn't be read, so nothing was changed (it would have been replaced)."
        cur_conf = raw.decode(errors="surrogateescape") if raw is not None else None
        need_guest = any(sh.get("guest") or sh.get("anon_ro") for sh in shares)
        new_conf = smb_conf_with_include(cur_conf, need_guest)
        shares_text = smb_shares_conf(shares)
        ok, report = smb_validate(new_conf, shares_text)
        if not ok:
            return [], [], f"testparm rejected the new configuration, so nothing was changed:\n\n{report}"
        tmps = []
        steps: list[list[str]] = []
        stamp = time.strftime("%Y%m%d-%H%M%S")
        look = path_look(new_share["path"]) if new_share else "dir"
        if look == "":
            steps.append(share_new_folder_step(new_share["path"], self._smb_writer(new_share)))
        elif look == "?":      # (it may be there, closed to you: install -d would give it another owner)
            steps.append(["sudo", "mkdir", "-p", new_share["path"]])
        if new_conf != (cur_conf or ""):
            tmp = write_temp(new_conf)
            tmps.append(tmp)
            if cur_conf is not None:
                steps.append(["sudo", "cp", "-p", str(SMB_CONF), f"{SMB_CONF}.bak-backupmanager-{stamp}"])
            try:      # (it keeps its own permissions: one readable by root only stays like that)
                mode = f"{SMB_CONF.stat().st_mode & 0o7777:o}"
            except OSError:
                mode = "644"
            steps.append(["sudo", "install", "-D", "-m", mode, tmp, str(SMB_CONF)])
        tmp = write_temp(shares_text)
        tmps.append(tmp)
        steps.append(["sudo", "install", "-D", "-m", "644", tmp, str(SMB_SHARES_CONF)])
        if shutil.which("restorecon"):
            steps.append(["sudo", "restorecon", str(SMB_CONF), str(SMB_SHARES_CONF)])
        if new_share and label_se:
            steps += selinux_share_steps(new_share["path"])
        if new_share and chmod and (new_share.get("guest") or new_share.get("anon_ro")) and \
                not share_exposes_secrets(new_share["path"]):    # (never over your keys and saved passwords)
            steps.append(["sudo", "chmod", "-R", "o+rX", new_share["path"]])
        if new_share and open_fw:
            # one rule per allowed network (only networks: a name or '*' would mean opening it to everyone)
            steps += share_firewall_steps(fw, "samba", ["445/tcp", "139/tcp"], new_share.get("hosts_allow", ""))
        svc = smb_service()
        steps += [["sudo", "systemctl", "enable", "--now", svc], ["sudo", "systemctl", "reload-or-restart", svc]]
        if new_share and new_share.get("users"):
            # Samba keeps its own passwords: ask only for users who don't have one yet.
            loop = "; ".join(f"sudo pdbedit -L -u {shlex.quote(u)} >/dev/null 2>&1 || "
                             f"{{ echo; echo \"Set a Samba password for {u}:\"; sudo smbpasswd -a {shlex.quote(u)}; }}"
                             for u in new_share["users"])
            steps.append(["bash", "-c", loop])
        return steps, tmps, ""

    def _smb_review(self, share: dict, existing: dict | None, open_fw: bool, label_se: bool, fw: str,
                    chmod: bool = False) -> None:
        shares = [s for s in self.state.get("smb_shares", []) if s is not existing] + [share]
        if open_fw and fw == "ufw":
            self._prime_sudo()      # (its rules are read first, to put the new one where it counts)
        steps, tmps, err = self._smb_apply_plan(shares, share, open_fw, label_se, fw, chmod)
        if err:
            self._show_text("SMB share not created", err)
            return
        text = ("Share definition (in /etc/samba/backupmanager-shares.conf):\n\n" + smb_share_section(share)
                + "\nThese commands run in the terminal (you'll be asked for passwords there):\n\n"
                + "\n".join(shlex.join(c) for c in steps))
        if share.get("guest") and not share.get("readonly"):
            text += ("\n\n⚠️ Anyone on your network can change and delete files in this folder. Files they create "
                     f"belong to {share.get('force_user') or 'the folder owner'}.")
        if not Path(share["path"]).exists():
            who = self._smb_writer(share) or os.environ.get("USER", "you")
            more = [u for u in share.get("users") or [] if u not in (who, "root")]
            text += f"\n\nThe folder is new and belongs to {who}."
            if more and not share.get("readonly") and not share.get("guest"):
                text += (f" {', '.join(more)} can read in it, not write: to let them, give it a group they're all in (sudo chgrp GROUP "
                         f"{shlex.quote(share['path'])}, then sudo chmod g+ws).")
        if label_se:
            text += selinux_note(share["path"])
        text += firewall_review_text(fw, open_fw, steps, "Samba", "TCP 445 and 139")
        anonymous = share.get("guest") or share.get("anon_ro")
        fields = []
        if anonymous:
            where = f" from {share['hosts_allow']}" if share.get("hosts_allow") else " on your network (or beyond, if this port is reachable from the internet)"
            warn = ANON_WARNING.format(where=where)
            if share.get("guest") and not share.get("readonly"):
                warn += ("\nREAD AND WRITE: they can also CHANGE, OVERWRITE and DELETE every file — including by "
                         "accident, a virus or ransomware on any machine on your network. Keep backups of this folder "
                         "and use it only for scratch / drop-box files.")
            if not share.get("hosts_allow"):
                warn += "\nYou left 'Only allow this network' empty — consider going back and setting it."
            try:
                cur_conf = SMB_CONF.read_text(errors="replace") if SMB_CONF.exists() else ""
            except OSError:
                cur_conf = ""
            mtg = smb_map_to_guest(cur_conf)
            if mtg and mtg not in ("bad user", "bad password"):
                warn += (f"\nYour smb.conf sets 'map to guest = {mtg}', which backupmanager leaves alone; with it, "
                         "visitors without an account may be refused.")
            elif not mtg:
                text += ("\n\n[global] gets 'map to guest = bad user' so visitors without an account become the guest user. "
                         "(It also means a mistyped user name logs in as a guest — to guest shares — instead of being "
                         "refused: if a login to a private share seems to 'work' but shows nothing, check the name.)")
            probs = guest_access_problems(share["path"])
            if probs and not chmod:
                warn += "\nAnonymous visitors probably can't read it yet: " + "; ".join(probs) + "."
            fields.append({"kind": "note", "value": f"[bold red]{warn}[/bold red]"})
            fields.append({"kind": "checkbox", "id": "ack",
                           "label": ("I understand anyone can read, change and delete files in this share without a "
                                     "password" if share.get("guest") and not share.get("readonly") else
                                     "I understand anyone can read this share without a password"), "value": False})
        fields.append({"kind": "text", "value": text})

        def validate(v):
            return None if not anonymous or v.get("ack") else \
                "Tick the box to confirm you understand the security warning (or Cancel)."

        def go(v):
            for_cleanup = list(tmps)
            if v is None:
                for t in for_cleanup:
                    os.unlink(t)
                return
            ok = self._run_terminal_steps(steps, f"Setting up the SMB share '{share['name']}'…")
            for t in for_cleanup:
                os.unlink(t)
            live = not ok and (read_bytes_maybe_root(str(SMB_SHARES_CONF)) or b"").decode(errors="replace") == smb_shares_conf(shares)
            if live:      # (its configuration is in place: it IS shared, whatever failed after that — "wasn't changed" was said)
                self.state["smb_shares"] = shares
                save_state(self.state)
                self._result("📤 Share a folder (SMB)", False, f"'{share['name']}' is set up, but a later step failed (see the terminal "
                             "output): a Samba password, the firewall, or Samba itself. ✏️ Edit it and Apply again to redo those, or "
                             "🗑 stop sharing it.")
            elif ok:
                self.state["smb_shares"] = shares
                save_state(self.state)
                self.set_status(f"✅ Sharing {share['path']} as '{share['name']}'. Use 🔗 How to Connect for the address.")
            else:
                self.set_status("⚠️ Setup stopped early — see the terminal output; the share list wasn't changed.")
            self.refresh_smbshares_page()

        self.push_screen(FormModal("📤 Share a folder (SMB) — Step 3 of 3", fields,
                                   "Apply", "warning" if anonymous else "success", validate), go)

    def _smb_remove(self, share: dict) -> None:
        shares = [s for s in self.state.get("smb_shares", []) if s is not share]
        labelled = selinux_undo_text(share["path"]) if selinux_enforcing() and share_exposes_secrets(share["path"]) else ""

        def go() -> None:      # (the plan, and its copies of the settings, only once it's confirmed: Cancel leaves none behind)
            steps, tmps, err = self._smb_apply_plan(shares, None, False, False, "")
            if err:
                self._show_text("Not changed", err)
                return
            ok = self._run_terminal_steps(steps, f"Removing the SMB share '{share['name']}'…")
            for t in tmps:
                os.unlink(t)
            if ok:
                self.state["smb_shares"] = shares
                save_state(self.state)
            self.set_status(f"✅ Stopped sharing '{share['name']}' (the folder and its files are untouched)."
                            if ok else "⚠️ Didn't finish — see the terminal output.")
            self.refresh_smbshares_page()

        self._confirm("Stop sharing?", f"Removes the share [bold]{share['name']}[/bold] ({share['path']}). The folder "
                      "and its files stay. Firewall rules and Samba passwords are left as they are." + labelled.replace("[", "\\["), "Stop Sharing", go, "warning")

    def _connect_info(self, kind: str) -> None:
        rc, out = _run_quiet(["hostname", "-I"], timeout=5)
        ips = [ip for ip in out.split() if "." in ip] or ["<this-computer's-IP>"]
        host = socket.gethostname()
        if kind == "smb":
            items = self.state.get("smb_shares", [])
            if not items:
                self.set_status("No shares yet.")
                return
            lines = []
            for sh in items:
                lines.append(f"[{sh['name']}]  ({sh['path']})")
                for addr in [host] + ips:
                    lines.append(f"   Windows Explorer:  \\\\{addr}\\{sh['name']}")
                    lines.append(f"   macOS Finder (⌘K) / Linux file manager:  smb://{addr}/{sh['name']}")
                lines.append("   Another Linux PC with backupmanager: fstab → Add Mount → SMB")
                lines.append("   Log in with: " + ("no password (guest)" if sh.get("guest") else
                                                   f"{' or '.join(sh.get('users', []))} + their Samba password"))
                if sh.get("anon_ro"):
                    lines.append("   Or read-only without a password: connect as guest / anonymous "
                                 "(Linux: mount -o guest; Windows 11 Pro blocks this by default)")
                lines.append("")
            self._show_text("How to connect (SMB)", "\n".join(lines))
        else:
            items = self.state.get("nfs_exports", [])
            if not items:
                self.set_status("No exports yet.")
                return
            lines = []
            for ex in items:
                lines.append(f"{ex['path']}  (allowed: {ex['clients']})")
                for addr in ips:
                    lines.append(f"   sudo mount -t nfs {addr}:{ex['path']} /mnt/somewhere")
                lines.append("   Another Linux PC with backupmanager: fstab → Add Mount → NFS "
                             f"(server {ips[0]}, export {ex['path']})")
                lines.append("")
            self._show_text("How to connect (NFS)", "\n".join(lines))

    def _handle_smb_button(self, bid: str) -> bool:
        if not bid.startswith("btn-smb-"):
            return False
        if bid == "btn-smb-refresh":
            self.refresh_smbshares_page()
        elif bid == "btn-smb-add":
            self._smb_wizard()
        elif bid == "btn-smb-info":
            self._connect_info("smb")
        elif bid == "btn-smb-pass":
            users = [u[0] for u in local_users()]
            if not users:
                self.set_status("No regular users found.")
                return True

            def go(v):
                if v:
                    self._run_terminal_steps([["sudo", "smbpasswd", "-a", v["user"]]],
                                             f"Set the Samba password for {v['user']} (separate from the login password):")
                    self.set_status(f"Samba password for {v['user']} updated (if it was accepted in the terminal).")

            self.push_screen(FormModal("👤 Samba password", [
                {"kind": "note", "value": "Samba keeps its own passwords. Pick a user; you type the password in the "
                                          "terminal."},
                {"kind": "select", "id": "user", "label": "User:", "options": [(u, u) for u in users]}],
                "Set Password…", "primary"), go)
        elif bid in ("btn-smb-edit", "btn-smb-del"):
            sh = self._smb_selected()
            if sh:
                if bid == "btn-smb-edit":
                    self._smb_wizard(sh)
                else:
                    self._smb_remove(sh)
        return True

    # ---------------- NFS exports (server) ----------------
    def refresh_nfsexports_page(self) -> None:
        mine = self.state.setdefault("nfs_exports", [])
        svc = nfs_server_service()
        active = run_systemctl_system_active(svc)
        fw = firewall_kind()
        line = (f"NFS server ({svc}): {'[green]running[/green]' if active else '[yellow]not running[/yellow]'}"
                f" · firewall: {fw or 'none detected'}")
        if not shutil.which("exportfs"):
            line = "[yellow]The NFS server isn't installed — Share a Folder… offers to install it.[/yellow]"
        self.query_one("#nfs-status", Label).update(line)
        t = self.query_one("#nfs-table", DataTable)
        t.clear()
        self.nfs_rows = []
        squash = {"root": "remote root → nobody", "all": "⚠️ anonymous read & write (as owner)",
                  "anon_ro": "anonymous read-only (as nobody)", "none": "remote root trusted"}
        for ex in mine:
            t.add_row(ex["path"], ex["clients"], "read-only" if ex.get("readonly") else "read-write",
                      squash.get(ex.get("squash", "root"), "?"), "✅ backupmanager")
            self.nfs_rows.append(ex)
        files = [Path("/etc/exports")] + sorted(Path("/etc/exports.d").glob("*.exports"))
        for f in files:
            if f == NFS_EXPORTS_FILE:
                continue
            try:
                for line_ in f.read_text(errors="replace").splitlines():
                    s_ = line_.strip()
                    if s_ and not s_.startswith("#"):
                        parts = s_.split(None, 1)
                        t.add_row(parts[0], parts[1] if len(parts) > 1 else "", "—", "—", f"other ({f.name})")
                        self.nfs_rows.append({"path": parts[0], "external": True, "file": str(f)})
            except OSError:
                continue

    def _nfs_selected(self) -> dict | None:
        t = self.query_one("#nfs-table", DataTable)
        rows = getattr(self, "nfs_rows", [])
        if rows and t.cursor_row is not None and 0 <= t.cursor_row < len(rows):
            r = rows[t.cursor_row]
            if r.get("external"):
                self.set_status(f"That export is in {r['file']} — edit it there.")
                return None
            return r
        self.set_status("Select an export first.")
        return None

    def _nfs_wizard(self, existing: dict | None = None) -> None:
        if not self.require_dep_ids(["nfs-server", "sudo"], "Share a folder over NFS"):
            return
        cur = existing or {}
        subnet = default_subnet()
        fw = firewall_kind()
        fields = [
            {"kind": "note", "value": "Step 1 of 2 — the folder and who may connect."},
            {"kind": "paths", "id": "path", "label": "Folder to share (one):", "value": [cur["path"]] if cur else []},
            {"kind": "input", "id": "clients",
             "label": "Allowed machines (network like 192.168.1.0/24, IPs or names; space separated; * = anyone):",
             "value": cur.get("clients", subnet or "")},
            {"kind": "checkbox", "id": "readonly", "label": "Read-only", "value": cur.get("readonly", False)},
            {"kind": "select", "id": "squash", "label": "How remote users map to users here:",
             "value": cur.get("squash", "root"), "options": [
                 ("Remote root becomes 'nobody' (default, safest)", "root"),
                 ("Anonymous READ-ONLY: everyone acts as 'nobody' and can only read", "anon_ro"),
                 ("Anonymous READ & WRITE: everyone acts as this folder's owner (simplest on a home network)", "all"),
                 ("Trust remote root (no_root_squash) — only for machines you fully trust", "none")]},
        ]
        fields.append({"kind": "checkbox", "id": "keys_ok", "value": False,
                       "label": "Only for a folder holding my keys (like my home folder): I understand the machines let in can read them"})
        fields += firewall_fields(fw, "NFS", "TCP 2049")
        others = {e["path"] for e in self.state.get("nfs_exports", []) if e is not existing}

        def validate(v):
            if len(v["path"]) != 1:
                return "Choose exactly one folder."
            if v["path"][0] in ("/", "/etc", "/root", "/boot", "/usr", "/var"):
                return "Don't export a system folder."
            bad = share_path_problem(v["path"][0])
            if bad:
                return bad
            if v["squash"] in ("all", "anon_ro") and share_exposes_secrets(v["path"][0]):
                # (anonymous: whoever connects reads it, acting as you — on your home network too)
                return (f"Not anonymously: {share_exposes_secrets(v['path'][0])}. Every machine let in could read your keys. Share a "
                        "folder inside it instead, or pick the first choice (remote root becomes 'nobody').")
            if share_exposes_secrets(v["path"][0]) and not v.get("keys_ok"):
                return (f"{share_exposes_secrets(v['path'][0])}. NFS believes the user number a machine tells it: anyone on a machine "
                        "let in can read your keys. Share a folder inside it, or tick 'I understand' below.")
            wide = nfs_clients_wide(v["clients"])
            if wide and share_exposes_secrets(v["path"][0]):
                return (f"Not to a whole network: {share_exposes_secrets(v['path'][0])}. Name the machines that may "
                        "connect, or export a folder inside it.")
            if v["path"][0] in others:
                return "That folder is already exported."
            if not v["clients"].strip():
                return "Say which machines may connect (* for anyone)."
            if not re.match(r"^[A-Za-z0-9.:/*_ -]+$", v["clients"]):
                return "Machines look like 192.168.1.0/24, 192.168.1.20 or pc.local."
            return None

        def step1(v):
            if not v:
                return
            path = v["path"][0]
            try:
                st_ = os.stat(path)
                uid, gid = st_.st_uid, st_.st_gid
            except OSError:
                uid, gid = os.getuid(), os.getgid()
            ex = {"path": path, "clients": " ".join(v["clients"].split()),
                  "readonly": v["readonly"] or v["squash"] == "anon_ro",
                  "squash": v["squash"], "anonuid": uid, "anongid": gid}
            self._nfs_review(ex, existing, bool(v.get("fw")), fw)

        self.push_screen(FormModal("📤 Share a folder (NFS)", fields, "Next ›", "primary", validate), step1)

    def _nfs_apply_plan(self, exports: list[dict], new_ex: dict | None, open_fw: bool,
                        fw: str) -> tuple[list[list[str]], list[str]]:
        tmp = write_temp(nfs_exports_text(exports), ".exports")
        steps: list[list[str]] = []
        look = path_look(new_ex["path"]) if new_ex else "dir"
        if look == "":
            steps.append(share_new_folder_step(new_ex["path"], ""))
        elif look == "?":      # (it may be there, closed to you: install -d would give it another owner)
            steps.append(["sudo", "mkdir", "-p", new_ex["path"]])
        svc = nfs_server_service()
        f = str(NFS_EXPORTS_FILE)
        # Install, apply; if exportfs rejects it, put the previous file back and re-apply.
        steps.append(["bash", "-c",
                      f"set -e; sudo mkdir -p /etc/exports.d; "
                      f"[ -f {f} ] && sudo cp -p {f} {f}.prev || sudo rm -f {f}.prev; "
                      f"sudo install -m 644 {shlex.quote(tmp)} {f}; "
                      f"command -v restorecon >/dev/null && sudo restorecon {f} || true; "
                      f"sudo systemctl enable --now {svc}; "
                      f"if ! sudo exportfs -ra; then echo 'exportfs rejected it — restoring the previous exports'; "
                      f"if [ -f {f}.prev ]; then sudo mv -f {f}.prev {f}; else sudo rm -f {f}; fi; "
                      f"sudo exportfs -ra; exit 1; fi; sudo rm -f {f}.prev; echo; sudo exportfs -v"])
        if new_ex and open_fw:
            steps += share_firewall_steps(fw, "nfs", ["2049/tcp"], new_ex["clients"])
        return steps, [tmp]

    def _nfs_review(self, ex: dict, existing: dict | None, open_fw: bool, fw: str) -> None:
        exports = [e for e in self.state.get("nfs_exports", []) if e is not existing] + [ex]
        if open_fw and fw == "ufw":
            self._prime_sudo()
        steps, tmps = self._nfs_apply_plan(exports, ex, open_fw, fw)
        text = (f"Export line (in {NFS_EXPORTS_FILE}):\n\n{nfs_export_line(ex)}\n\n"
                "These commands run in the terminal:\n\n" + "\n".join(shlex.join(c) for c in steps))
        if ex["squash"] == "none":
            text += "\n\n⚠️ no_root_squash: root on an allowed machine can read and change everything in this folder."
        if ex["clients"] == "*":
            text += "\n\n⚠️ '*' lets any machine that can reach this computer mount the folder."
        text += firewall_review_text(fw, open_fw, steps, "NFS", "TCP 2049")
        fields = []
        anon_rw = ex["squash"] == "all" and not ex.get("readonly")
        if anon_rw or ex["squash"] == "anon_ro":
            where = "any machine" if ex["clients"] == "*" else f"any machine in {ex['clients']}"
            warn = (f"⚠️ SECURITY — anonymous access: NFS has no passwords, so {where} can mount this folder and "
                    + ("READ, CHANGE, OVERWRITE and DELETE every file in it (all as this folder's owner) — including "
                       "by accident, a virus or ransomware. Keep backups and use it only for files you can lose."
                       if anon_rw else "read every file in it. Only share files you'd be happy for those machines to have."))
            fields += [{"kind": "note", "value": f"[bold red]{warn}[/bold red]"},
                       {"kind": "checkbox", "id": "ack", "value": False,
                        "label": "I understand these machines get anonymous " + ("read & write" if anon_rw else "read") +
                                 " access"}]
        fields.append({"kind": "text", "value": text})

        needs_ack = len(fields) > 1

        def validate(v):
            if needs_ack and not v.get("ack"):
                return "Tick the box to confirm you understand the security warning (or Cancel)."
            return None

        def go(v):
            if v is None:
                for t in tmps:
                    os.unlink(t)
                return
            ok = self._run_terminal_steps(steps, f"Exporting {ex['path']} over NFS…")
            for t in tmps:
                os.unlink(t)
            live = not ok and (read_bytes_maybe_root(str(NFS_EXPORTS_FILE)) or b"").decode(errors="replace") == nfs_exports_text(exports)
            if live:
                self.state["nfs_exports"] = exports
                save_state(self.state)
                self._result("📤 Share a folder (NFS)", False, f"{ex['path']} IS shared, but a later step failed (see the terminal output), "
                             "like the firewall rule. ✏️ Edit it and Apply again, or stop sharing it.")
            elif ok:
                self.state["nfs_exports"] = exports
                save_state(self.state)
                self.set_status(f"✅ {ex['path']} is shared over NFS. 🔗 How to Connect shows the mount command.")
            else:
                self.set_status("⚠️ Didn't finish — see the terminal output; the export list wasn't changed.")
            self.refresh_nfsexports_page()

        self.push_screen(FormModal("📤 Share a folder (NFS) — Step 2 of 2", fields,
                                   "Apply", "warning" if len(fields) > 1 else "success", validate), go)

    def _handle_nfs_button(self, bid: str) -> bool:
        if not bid.startswith("btn-nfs-"):
            return False
        if bid == "btn-nfs-refresh":
            self.refresh_nfsexports_page()
        elif bid == "btn-nfs-add":
            self._nfs_wizard()
        elif bid == "btn-nfs-info":
            self._connect_info("nfs")
        elif bid in ("btn-nfs-edit", "btn-nfs-del"):
            ex = self._nfs_selected()
            if not ex:
                return True
            if bid == "btn-nfs-edit":
                self._nfs_wizard(ex)
            else:
                exports = [e for e in self.state.get("nfs_exports", []) if e is not ex]

                def go() -> None:      # (planned once it's confirmed: Cancel leaves no copy behind)
                    steps, tmps = self._nfs_apply_plan(exports, None, False, "")
                    ok = self._run_terminal_steps(steps, f"Removing the NFS export {ex['path']}…")
                    for t in tmps:
                        os.unlink(t)
                    if ok:
                        self.state["nfs_exports"] = exports
                        save_state(self.state)
                    self.set_status(f"✅ Stopped exporting {ex['path']} (files untouched)." if ok
                                    else "⚠️ Didn't finish — see the terminal output.")
                    self.refresh_nfsexports_page()

                self._confirm("Stop sharing?", f"Stops exporting [bold]{ex['path']}[/bold]. Machines that have it "
                              "mounted lose access; the folder and files stay.", "Stop Sharing", go, "warning")
        return True


_attach_app_methods(_ModuleAppMethods)
