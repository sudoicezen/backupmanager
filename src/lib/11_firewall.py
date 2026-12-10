# =========================================================================================
# --- FIREWALL: ufw, iptables & nftables — what's active, what collides, and changes with a backup first ---
# =========================================================================================
FW_BACKUP_DIR = CONFIG_DIR / "firewall-backups"
FW_GUIDE = """ufw, iptables, nftables, firewalld — which one?

All of them end up as rules in the same place: the kernel's netfilter. They are different ways of WRITING
those rules, and they don't know about each other.

• nftables (nft) — the kernel's modern rule engine. On current distributions "iptables" itself is usually a
  translation layer on top of it ("iptables v1.8 (nf_tables)").
• iptables — the classic command. Precise and universal, but rules you add by hand are gone after a reboot
  unless something saves and reloads them (iptables-persistent / netfilter-persistent, or a script).
• ufw — "Uncomplicated Firewall" (Debian / Ubuntu default). A friendly front end that writes iptables / nft
  rules for you, keeps them across reboots, and has simple commands (ufw allow 22/tcp).
• firewalld — the Fedora / RHEL / openSUSE equivalent of ufw (zones, services). Use one of ufw OR firewalld.

ufw — pros
  + Simple: allow / deny / limit a port or a network in one line; rules survive reboots by themselves.
  + Safe defaults (deny incoming, allow outgoing) and rate limiting for SSH (ufw limit).
  + Easy to read back (ufw status numbered) and to undo (ufw delete N).
ufw — cons
  − Only covers common cases; NAT, port forwarding and marking need its raw before.rules / after.rules files.
  − Docker bypasses it: ports a container publishes (-p 8080:80) are reachable even if ufw denies them,
    because Docker writes its own iptables rules ahead of ufw's.

iptables / nftables directly — pros
  + Everything is possible: NAT, forwarding, per-interface rules, connection marking, logging.
  + No extra layer; what you write is what runs.
iptables / nftables directly — cons
  − Easy to lock yourself out; rule ORDER matters.
  − Not persistent on its own — needs iptables-persistent / nftables.service, which can collide with ufw.

Collisions to know about
  1. ufw + hand-made iptables rules: ufw owns its own chains (ufw-…). Your rules sit beside them, aren't shown
     by ufw status, aren't saved by ufw, and their order relative to ufw's rules decides what wins.
  2. ufw + iptables-persistent / nftables.service: at boot both load rules; nftables.service usually starts
     with "flush ruleset", which wipes what ufw (or Docker, or WireGuard) set up.
  3. ufw + firewalld at the same time: two managers rewriting the same tables — use only one.
  4. iptables-legacy and iptables-nft both holding rules: two separate rule sets, both active, each tool only
     shows its own — very confusing. Stick to the nf_tables variant.
  5. Docker (and Podman, WireGuard PostUp NAT, fail2ban) add their own rules. Flushing iptables (iptables -F)
     or restoring an old rules file removes them until those services restart.
  6. Turning a firewall on over SSH without allowing SSH first locks you out (this page always adds it).

Rule of thumb: a desktop or a simple server → ufw (or firewalld on Fedora / RHEL). Routers, NAT, special
setups → nftables / iptables directly, with ufw and firewalld switched off.
"""


def _sudo_out(*cmd: str, timeout: int = 20) -> tuple[int, str]:
    return _run_quiet(["sudo", "-n", *cmd], timeout=timeout)


def _ppid(pid: str) -> str:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[1]
    except (OSError, IndexError):
        return ""


def _pcomm(pid: str) -> str:
    try:
        return Path(f"/proc/{pid}/comm").read_text().strip() if pid and pid != "0" else ""
    except OSError:
        return ""


def ssh_ports() -> list[str]:
    """Every port sshd listens on (sshd -T lists one 'port' line each), plus the one you're connected through
    right now. [] = couldn't tell — then ask rather than assume 22 (a wrong guess locks you out)."""
    ports: list[str] = []
    rc, out = _sudo_out("sshd", "-T")
    if rc == 0:
        # a ListenAddress with its own port wins over Port (sshd -T still prints "port 22" then)
        listen = re.findall(r"(?m)^listenaddress\s+\S*:(\d+)(?:\s+rdomain\s+\S+)?\s*$", out)
        ports += listen or re.findall(r"(?m)^port\s+(\d+)", out)
    # what really listens: the main sshd process only (each login's own sshd / sshd-session also listens — for
    # X11 and -R forwards — and those ports must never become "SSH" firewall rules), or systemd for it (ssh.socket)
    pids = set()
    rc, out = _run_quiet(["systemctl", "show", "-p", "MainPID", "ssh.service", "sshd.service"], timeout=10)
    if rc == 0:
        pids = {p for p in re.findall(r"MainPID=(\d+)", out) if p != "0"}
    rc, out = _sudo_out("ss", "-Hltnp")
    if rc == 0:
        for ln in out.splitlines():
            f = ln.split()
            if pids:
                mine = any(f"pid={p}," in ln for p in pids)
            else:
                # no systemd (OpenRC, runit, s6, a container where sshd is process 1): the listening sshd whose parent
                # isn't an sshd — a login's own sshd (X11 / -R forwards) has another sshd as its parent
                m = re.search(r'"sshd",pid=(\d+),', ln)
                mine = bool(m) and _pcomm(_ppid(m.group(1))) not in ("sshd", "sshd-session")
            if len(f) >= 4 and mine and not f[3].startswith(("127.", "[::1]", "::1")):
                m = re.search(r":(\d+)$", f[3])
                if m:
                    ports.append(m.group(1))
    for unit in ("ssh.socket", "sshd.socket"):
        rc, out = _run_quiet(["systemctl", "show", unit, "-p", "Listen", "-p", "ActiveState"], timeout=10)
        if rc == 0 and "ActiveState=active" in out:
            ports += re.findall(r":(\d+) \(Stream\)", out)
    conn = (os.environ.get("SSH_CONNECTION") or "").split()
    if len(conn) == 4 and conn[3].isdigit():
        ports.append(conn[3])
    return list(dict.fromkeys(ports))


def _ufw_rule_is_ssh(text: str, ports: list[str]) -> bool:
    """Does this ufw rule line cover SSH (by name or one of its ports)?"""
    return bool(re.search(r"\b(OpenSSH|SSH|ssh)\b", text)) or \
        any(re.search(rf"(?<![\d.]){re.escape(p)}(/tcp)?\b", text) for p in ports)


def rule_blocks_ssh(port: str, proto: str, src: str, ports: list[str], client: str | None = None) -> bool:
    """Would a block rule (deny / reject / DROP) for this port, protocol and source hit the SSH connection you're
    using? port: a number, a range (8000:8100) or a ufw service name. client: your SSH client's address
    (from SSH_CONNECTION); a rule only for other addresses doesn't touch it."""
    if proto == "udp":
        return False
    pt = (port or "").strip()
    if re.fullmatch(r"\d{1,5}(:\d{1,5})?", pt):
        lo, _, hi = pt.partition(":")
        hit = any(int(lo) <= int(p) <= int(hi or lo) for p in ports if str(p).isdigit())
    else:
        hit = pt.lower() in ("ssh", "openssh")
    if not hit:
        return False
    client = client if client is not None else (os.environ.get("SSH_CONNECTION") or "").split(" ")[0]
    if src.strip() and client:
        try:
            return ipaddress.ip_address(client) in ipaddress.ip_network(src.strip(), strict=False)
        except ValueError:
            return True
    return True


def ufw_rule_lets_client(text: str, client: str | None = None) -> bool:
    """Does a ufw rule ('22/tcp  ALLOW IN  192.168.1.0/24', 'OpenSSH (v6)  ALLOW IN  Anywhere (v6)', or an added
    'ufw allow from 10.0.0.0/8 to any port 22') let this SSH client's address in? No client known: any rule counts."""
    client = client if client is not None else (os.environ.get("SSH_CONNECTION") or "").split(" ")[0].split("%")[0]
    try:
        ip = ipaddress.ip_address(client)
    except ValueError:
        return True
    if re.search(r"\b(?:ALLOW|LIMIT)\s+FWD\b|^\s*ufw\s+route\b", text, re.I):
        return False   # (a forwarding rule: about traffic passing through, not into this computer)
    if text.strip().startswith("ufw "):   # a rule as added: no "from" = everyone, IPv4 and IPv6
        m = re.search(r"\bfrom\s+(\S+)", text)
        src = (m.group(1) if m else "any").strip()
        if src.lower() in ("any", "anywhere"):
            return True
    else:   # a line of `ufw status`: its source is after ALLOW / LIMIT (IN); "(v6)" lines are IPv6 only
        if ("(v6)" in text) != (ip.version == 6):
            return False
        m = re.search(r"\b(?:ALLOW|LIMIT)(?:\s+IN)?\s+(\S+)", text, re.I)
        src = (m.group(1) if m else "any").strip()
        if src.lower() in ("any", "anywhere"):
            return True
    try:
        return ip in ipaddress.ip_network(src, strict=False)
    except ValueError:
        return True   # (a name we can't check: not a reason to warn)


def session_ssh_ports(r: dict) -> list[str]:
    """The SSH ports to protect: the ones read from sshd, else the one this SSH session came in on (from
    SSH_CONNECTION — never a guess, and nothing run on the screen's thread)."""
    parts = (os.environ.get("SSH_CONNECTION") or "").split()
    here = [parts[3]] if len(parts) >= 4 and parts[3].isdigit() else []
    return list(dict.fromkeys([*(r.get("ssh_ports") or []), *here]))


def backup_allows_ssh(text: str, ports: list[str], client: str | None = None) -> bool:
    """Does a saved rule set (iptables-save / ufw user.rules) let SSH in on one of these ports — for this client
    address (from SSH_CONNECTION)? Only the filter table's incoming rules count (not nat's INPUT, nor FORWARD or
    Docker's chains), and a rule only for other addresses doesn't."""
    if not ports:
        return False
    client = client if client is not None else (os.environ.get("SSH_CONNECTION") or "").split(" ")[0]
    alt = "|".join(map(re.escape, ports))
    port_re = re.compile(rf"--dports? (?:\S*,)?(?:{alt})\b")
    incoming = re.compile(r"^-A (?:INPUT|ufw6?-user-input|ufw6?-user-limit-accept)\s")

    def for_client(ln: str) -> bool:
        m = re.search(r"(?:^|\s)(!\s+)?-s\s+(\S+)", ln)
        if not m or not client:
            return not m or not m.group(1)
        try:
            inside = ipaddress.ip_address(client) in ipaddress.ip_network(m.group(2), strict=False)
        except ValueError:
            return False
        return inside != bool(m.group(1))

    table, policy_accept, rules = "filter", False, []
    for ln in text.splitlines():
        ln = ln.strip()
        if ln.startswith("*"):
            table = ln[1:].strip()
        elif table == "filter" and ln.startswith(":INPUT "):
            policy_accept = ln.split()[1:2] == ["ACCEPT"]
        elif table == "filter" and incoming.match(ln) and port_re.search(ln) and " -p udp" not in ln:
            rules.append(ln)
    for ln in rules:   # (in order: the first rule that matches this client decides)
        if not for_client(ln):
            continue
        if re.search(r"-j (?:ACCEPT|ufw6?-user-limit-accept|ufw6?-user-limit)\b", ln):
            return True
        if re.search(r"-j (?:DROP|REJECT)\b", ln) and \
                not re.search(r"-m (?:recent|limit|hashlimit|connlimit|conntrack|state)\b", ln):
            return False   # (a DROP only under extra conditions — brute-force limits, INVALID packets — doesn't decide)
    return policy_accept


def ssh_port() -> str:
    return (ssh_ports() or ["22"])[0]


def firewall_report(root_ok: bool) -> dict:
    """What's active, the rules, and every collision we can see."""
    r: dict = {"ufw": None, "firewalld": run_systemctl_system_active("firewalld"),
               "nft_service": run_systemctl_system_enabled("nftables.service"),
               "docker": run_systemctl_system_active("docker"), "fail2ban": run_systemctl_system_active("fail2ban"),
               "persistent": bool(shutil.which("netfilter-persistent")) or Path("/etc/iptables/rules.v4").exists(),
               "variant": "", "legacy_rules": 0, "nft_rules": 0, "ufw_rules": [], "ipt_rules": [], "ssh_port": "22",
               "collisions": [], "root": root_ok, "nft_tables": []}
    if shutil.which("ufw"):
        r["ufw"] = "inactive"
        if root_ok:
            rc, out = _sudo_out("ufw", "status", "numbered")
            if rc == 0 and "Status: active" in out:
                r["ufw"] = "active"
                for line in out.splitlines():
                    m = re.match(r"^\[\s*(\d+)\]\s+(.*)$", line)
                    if m:
                        r["ufw_rules"].append((m.group(1), re.sub(r"\s{2,}", "  ", m.group(2).strip())))
            else:   # off: the rules it would use when turned on ("ufw allow 22/tcp" …)
                rc, out = _sudo_out("ufw", "show", "added")
                r["ufw_added"] = [l.strip() for l in out.splitlines() if l.strip().startswith("ufw ")] if rc == 0 else []
            rc, out = _sudo_out("ufw", "status", "verbose")
            m = re.search(r"Default: (.*)", out)
            r["ufw_defaults"] = m.group(1).strip() if m else ""
        elif run_systemctl_system_active("ufw"):
            r["ufw"] = "active?"         # the service runs; reading its rules needs sudo
    rc, out = _run_quiet(["iptables", "-V"], timeout=10)
    r["variant"] = "nf_tables" if "nf_tables" in out else ("legacy" if "legacy" in out else "")
    if root_ok:
        r["ssh_ports"] = ssh_ports()
        r["ssh_port"] = ",".join(r["ssh_ports"]) or "22"
        rc, out = _sudo_out("iptables", "-S", "INPUT")
        r["ipt_rules"] = [l for l in out.splitlines() if l.startswith("-A INPUT")] if rc == 0 else []
        if shutil.which("iptables-legacy"):
            rc, out = _sudo_out("iptables-legacy", "-S")
            r["legacy_rules"] = sum(1 for l in out.splitlines() if l.startswith("-A")) if rc == 0 else 0
        if shutil.which("iptables-nft"):
            rc, out = _sudo_out("iptables-nft", "-S")
            r["nft_rules"] = sum(1 for l in out.splitlines() if l.startswith("-A")) if rc == 0 else 0
        if shutil.which("nft"):
            rc, out = _sudo_out("nft", "list", "tables")
            r["nft_tables"] = [l.strip() for l in out.splitlines() if l.startswith("table")] if rc == 0 else []
    c = r["collisions"]
    ufw_on = r["ufw"] in ("active", "active?")
    if ufw_on and r["firewalld"]:
        c.append("❌ ufw AND firewalld are both running — two managers rewriting the same rules. Turn one off.")
    if (ufw_on or r["firewalld"]) and r["nft_service"]:
        c.append("⚠️ nftables.service is enabled next to " + ("ufw" if ufw_on else "firewalld") + " — at boot it "
                 "usually flushes the whole rule set, wiping what the other one (and Docker / WireGuard) set up. "
                 "Disable it: sudo systemctl disable nftables")
    if ufw_on and r["persistent"]:
        c.append("⚠️ iptables-persistent / netfilter-persistent is installed next to ufw — both load rules at boot. "
                 "Saved rules can duplicate or contradict ufw's. Keep one (usually ufw).")
    if r["legacy_rules"] and r["nft_rules"] and r["variant"]:
        c.append(f"⚠️ Rules exist in BOTH iptables-legacy ({r['legacy_rules']}) and iptables-nft ({r['nft_rules']}). "
                 "Both sets are active, and each tool only shows its own.")
    if ufw_on:
        own = [l for l in r["ipt_rules"] if "ufw-" not in l]
        if own:
            c.append(f"ℹ️ {len(own)} INPUT rule(s) were added outside ufw — ufw doesn't show, save or manage them, and "
                     "they're gone after a reboot unless something else saves them.")
    if r["docker"] and ufw_on:
        c.append("⚠️ Docker is running: ports containers publish (-p 8080:80) bypass ufw. Publish only on "
                 "127.0.0.1 (127.0.0.1:8080:80) for services that shouldn't be reachable from the network, or "
                 "filter them in the DOCKER-USER chain.")
    if r["fail2ban"]:
        c.append("ℹ️ fail2ban adds and removes its own rules — expect f2b-… entries that aren't yours.")
    if not ufw_on and not r["firewalld"] and not r["ipt_rules"] and root_ok and r["variant"]:
        c.append("ℹ️ No firewall is active: every listening service is reachable from the network.")
    return r


def run_systemctl_system_enabled(unit: str) -> bool:
    try:
        return subprocess.run(["systemctl", "is-enabled", "--quiet", unit], timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


FW_REVERT_MINUTES = 3


def fw_revert_unit() -> str:
    return f"backupmanager-fw-revert-{os.getuid()}"


def fw_revert_path() -> Path:
    return Path("/var/lib/backupmanager") / f"fw-revert-{os.getuid()}.sh"


def fw_revert_script(backup_dir: str | Path, ufw: bool) -> str:
    """A root script that puts the firewall back exactly as it was before a change made over SSH — run by a timer
    a few minutes later unless you say "keep". The rules saved before the change are written inside it, so root
    reads nothing in your home folder (sealed root jobs)."""
    import secrets as _s
    d = Path(backup_dir)
    lines = ["#!/usr/bin/env bash",
             "# backupmanager: undo a firewall change made over SSH that wasn't confirmed in time (you may have",
             "# been cut off). Puts back the rules saved just before the change. Remove this file to cancel.",
             "set -u", outbox_bash("firewall", "", "Firewall")]

    def here(text: str) -> str:
        tag = "BM_RULES_" + _s.token_hex(6)
        return f"<<'{tag}'\n{text.rstrip(chr(10))}\n{tag}"
    if ufw and (d / "ufw").is_dir():
        for f in sorted((d / "ufw").iterdir()):
            dest = "/" + f.name.replace("_", "/", 2)   # (etc_ufw_user.rules → /etc/ufw/user.rules)
            if not re.fullmatch(r"/etc/(ufw/[\w.-]+|default/ufw)", dest):
                continue
            lines.append(f"cat > {shlex.quote(dest)} {here(f.read_text(errors='replace'))}")
        lines.append("if grep -q '^ENABLED=no' /etc/ufw/ufw.conf 2>/dev/null; then ufw --force disable; "
                     "else ufw --force enable; fi   # (enable also reloads an active ufw)")
    else:
        for name, tool in (("iptables.rules", "iptables-restore"), ("ip6tables.rules", "ip6tables-restore")):
            if (d / name).is_file():
                lines.append(f"{tool} {here((d / name).read_text(errors='replace'))}")
    lines += ['logger -t backupmanager "firewall change undone: it was not confirmed in time" 2>/dev/null',
              'case "${1:-timeout}" in',
              '  now) WHY="you chose Undo now" ;;',
              '  failed) WHY="the change itself failed part-way" ;;',
              '  *) WHY="it was not confirmed within ' + str(FW_REVERT_MINUTES) + ' minutes (the SSH session may have '
              'been cut off)" ;;',
              'esac',
              'bm_outbox "🛡 Firewall change undone" 15105570 "A firewall change made over SSH was undone — $WHY. '
              'The rules from just before it are back." ""   # (an alert only: no check-in)',
              f"rm -f -- {shlex.quote(str(fw_revert_path()))}"]
    return "\n".join(lines) + "\n"


def fw_revert_arm(backup_dir: str | Path, ufw: bool) -> tuple[bool, str]:
    """Save the revert script (root-only) and start its timer. Needs cached sudo."""
    _run_quiet(["sudo", "-n", "systemctl", "stop", f"{fw_revert_unit()}.timer", f"{fw_revert_unit()}.service"],
               timeout=20)   # (an older change still waiting: you're connected, so it's confirmed)
    _run_quiet(["sudo", "-n", "systemctl", "reset-failed", f"{fw_revert_unit()}.timer", f"{fw_revert_unit()}.service"],
               timeout=20)   # (a finished or failed earlier one would block reusing the name)
    script = fw_revert_script(backup_dir, ufw)
    if "cat > /etc/" not in script and "-restore <<" not in script:
        return False, "the rules from before couldn't be saved in a form that can be put back"
    _run_quiet(["sudo", "-n", "install", "-d", "-m", "755", "/var/lib/backupmanager"], timeout=20)
    install_outbox()   # (the "undone" note needs it, also for people with no root jobs)
    ok, err = _sudo_install_bytes(script.encode(), fw_revert_path(), 0o700)
    if not ok:
        return False, err
    rc, out = _run_quiet(["sudo", "-n", "systemd-run", f"--unit={fw_revert_unit()}",
                          f"--on-active={FW_REVERT_MINUTES * 60}", "--timer-property=AccuracySec=1s",
                          "/bin/bash", str(fw_revert_path())], timeout=30)
    return rc == 0, out.strip()


def fw_revert_disarm(undo_now: bool = False) -> tuple[bool, str]:
    """Keep the new rules (stop the timer, remove the script) — or undo them right now."""
    if _run_quiet(["sudo", "-n", "test", "-e", str(fw_revert_path())], timeout=20)[0] != 0:
        return False, "already undone (the 3 minutes had passed, or sudo needs your password again)"
    if undo_now:
        rc, out = _run_quiet(["sudo", "-n", "/bin/bash", str(fw_revert_path()), "now"], timeout=60)
        _run_quiet(["sudo", "-n", "systemctl", "stop", f"{fw_revert_unit()}.timer"], timeout=20)
    else:
        rc, out = _run_quiet(["sudo", "-n", "systemctl", "stop", f"{fw_revert_unit()}.timer"], timeout=20)
        if rc != 0:
            return False, f"the automatic undo couldn't be stopped ({out.strip()[-200:]}) — it still runs"
    _run_quiet(["sudo", "-n", "rm", "-f", "--", str(fw_revert_path())], timeout=20)
    return rc == 0, out.strip()


def fw_backup(label: str) -> str:
    """Save the current rules (ufw files, iptables-save, nft ruleset) before a change. Needs cached sudo."""
    d = FW_BACKUP_DIR / f"{time.strftime('%Y-%m-%d_%H%M%S')}-{re.sub(r'[^A-Za-z0-9_-]', '_', label)[:30]}"
    try:
        d.mkdir(parents=True, exist_ok=True)
        os.chmod(FW_BACKUP_DIR, 0o700)
        saved, failed = 0, []
        for name, cmd in (("iptables.rules", ["iptables-save"]), ("ip6tables.rules", ["ip6tables-save"]),
                          ("nft.ruleset", ["nft", "list", "ruleset"])):
            if shutil.which(cmd[0]) or shutil.which(cmd[0], path="/usr/sbin:/sbin"):
                rc, out = _sudo_out(*cmd, timeout=30)
                if rc == 0:
                    (d / name).write_text(out)
                    saved += 1
                else:
                    failed.append(cmd[0])
        for f in ("/etc/ufw/user.rules", "/etc/ufw/user6.rules", "/etc/ufw/before.rules", "/etc/ufw/after.rules",
                  "/etc/ufw/before6.rules", "/etc/ufw/after6.rules", "/etc/ufw/ufw.conf", "/etc/default/ufw"):
            rc, out = _sudo_out("cat", f)
            if rc == 0:
                (d / "ufw").mkdir(exist_ok=True)
                (d / "ufw" / f.replace("/", "_").lstrip("_")).write_text(out)
        for f in d.rglob("*"):
            if f.is_file():
                os.chmod(f, 0o600)
        if failed and not saved:   # nothing could be read: there's nothing to go back to
            shutil.rmtree(d, ignore_errors=True)
            return f"(couldn't save a backup: {', '.join(failed)} failed — is sudo still active?)"
        olds = sorted(FW_BACKUP_DIR.iterdir())
        for o in olds[:-30]:
            shutil.rmtree(o, ignore_errors=True)
        return str(d)
    except OSError as e:
        return f"(couldn't save a backup: {e.strerror})"


def run_systemctl_system_active(unit: str) -> bool:
    try:
        return subprocess.run(["systemctl", "is-active", "--quiet", unit], timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def selinux_enforcing() -> bool:
    if not shutil.which("getenforce"):
        return False
    rc, out = _run_quiet(["getenforce"], timeout=5)
    return out.strip() == "Enforcing"


def _ini_safe(s: str) -> str:
    return re.sub(r"[\[\]\n\r]", "", s).strip()


def smb_share_section(sh: dict) -> str:
    lines = [f"[{_ini_safe(sh['name'])}]",
             f"   # managed by backupmanager — edit it there",
             f"   path = {sh['path']}"]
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
        if sh.get("force_user"):
            lines.append(f"   force user = {sh['force_user']}")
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
        opts += ["all_squash", f"anonuid={ex.get('anonuid', 65534)}", f"anongid={ex.get('anongid', 65534)}"]
    elif ex.get("squash") == "anon_ro":
        opts[0] = "ro"  # anonymous read-only is read-only whatever the checkbox says
        opts += ["all_squash", "anonuid=65534", "anongid=65534"]
    path = ex["path"] if " " not in ex["path"] else f'"{ex["path"]}"'
    clients = ex.get("clients") or "*"
    return f"{path}\t" + " ".join(f"{c}({','.join(opts)})" for c in clients.split())


def nfs_exports_text(exports: list[dict]) -> str:
    return ("# Generated by backupmanager — changes here are overwritten. Use backupmanager's\n"
            "# Storage → NFS page instead.\n"
            + "".join(nfs_export_line(e) + "\n" for e in exports))


def write_temp(text: str, suffix: str = "") -> str:
    with tempfile.NamedTemporaryFile("w", delete=False, suffix=suffix, prefix="backupmanager-") as tmp:
        tmp.write(text)
        os.chmod(tmp.name, 0o644)
        return tmp.name


def smb_validate(conf_text: str, shares_text: str) -> tuple[bool, str]:
    """testparm on the proposed config (include pointed at a temp copy of the shares file)."""
    if not shutil.which("testparm"):
        return True, "testparm not available — skipped the check."
    shares_tmp = write_temp(shares_text, ".conf")
    conf_tmp = write_temp(conf_text.replace(SMB_INCLUDE_LINE, f"include = {shares_tmp}"), ".conf")
    try:
        rc, out = _run_quiet(["testparm", "-s", "--suppress-prompt", conf_tmp], timeout=30)
    finally:
        os.unlink(shares_tmp)
        os.unlink(conf_tmp)
    bad = [ln for ln in out.splitlines() if re.search(r"Unknown parameter|ERROR|Error loading", ln, re.I)]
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
    if kind == "ufw":
        out = []
        for p in ports:
            num, _, proto = p.partition("/")
            out.append(["sudo", "ufw", "allow", "from", subnet, "to", "any", "port", num, "proto", proto or "tcp"]
                       if subnet else ["sudo", "ufw", "allow", p])
        return out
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
                                  "the box below. If you do, a permanent rule is added for the network you allowed (or "
                                  "for everyone if you left that empty), and it is [bold]not removed[/bold] when you "
                                  "stop sharing — remove it yourself if you no longer need it."},
        {"kind": "checkbox", "id": "fw", "label": f"Add a firewall rule for {what} ({fw}) — optional",
         "value": False},
    ]


def firewall_review_text(fw: str, open_fw: bool, steps: list[list[str]], what: str, ports: str) -> str:
    if not fw:
        return ""
    if open_fw:
        rules = [shlex.join(c) for c in steps if c[:2] in (["sudo", "firewall-cmd"], ["sudo", "ufw"])]
        if not rules:
            return (f"\n\nFirewall: not changed — the allowed clients aren't networks or addresses (a name or '*'), "
                    f"and opening {ports} to everyone isn't done for you. Allow it from your network yourself.")
        return ("\n\n⚠️ FIREWALL WILL BE CHANGED (you opted in): " + "; ".join(rules)
                + ". This rule stays after you stop sharing; remove it yourself if you no longer need it.")
    return (f"\n\nFirewall: not changed. If other computers can't connect, {fw} may be blocking {what} — "
            f"allow {ports} from your network yourself, or run this wizard again and opt in.")


def selinux_label_steps(path: str, setype: str) -> list[list[str]]:
    if shutil.which("semanage"):
        return [["sudo", "semanage", "fcontext", "-a", "-t", setype, f"{path}(/.*)?"],
                ["sudo", "restorecon", "-R", path]]
    return [["sudo", "chcon", "-R", "-t", setype, path]]


def check_runtime_environment(view_id: str | None = None) -> list[str]:
    """Non-package problems a binary check can't see (kernel features, session bus)."""
    problems: list[str] = []
    startup = view_id is None
    if (startup or view_id in ("view-mounts", "view-syncs", "view-settings", "view-restic", "view-logs",
                               "view-cfgbak")) \
            and shutil.which("systemctl"):
        try:
            res = subprocess.run(
                ["systemctl", "--user", "show-environment"], capture_output=True, text=True, timeout=5
            )
            if res.returncode != 0:
                problems.append(
                    "No systemd user session reachable (systemctl --user failed). Mounts, the sync "
                    "daemon and backup timers won't work. Log in via a full session, or run "
                    "'loginctl enable-linger $USER' and re-login."
                )
        except Exception:
            pass
    if startup and shutil.which("loginctl"):
        try:
            res = subprocess.run(
                ["loginctl", "show-user", os.environ.get("USER", ""), "-p", "Linger", "--value"],
                capture_output=True, text=True, timeout=5,
            )
            if res.returncode == 0 and res.stdout.strip() == "no":
                problems.append(
                    "User lingering is off: mounts, the sync daemon and backup timers only run while "
                    "you're logged in. Enable with 'sudo loginctl enable-linger $USER' if this is a server."
                )
        except Exception:
            pass
    if view_id == "view-mounts" and not Path("/dev/fuse").exists():
        problems.append("/dev/fuse is missing (FUSE kernel module not loaded, or running in a container).")
    if view_id == "view-zfs" and shutil.which("zfs") and not Path("/dev/zfs").exists():
        problems.append("/dev/zfs is missing: the ZFS kernel module isn't loaded (try 'sudo modprobe zfs').")
    return problems


def _remember_state(state: dict) -> dict:
    _NOTIFY_STATE.clear()
    _NOTIFY_STATE.update({"notify": state.get("notify") or {}})
    return state


def private_config_dir() -> None:
    """Your settings folder (jobs, plans, logins in state.json) is yours only: 0700, and state.json 0600 — made
    readable by others by older versions and some umasks. Never raises."""
    try:
        CONFIG_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not CONFIG_DIR.is_symlink() and CONFIG_DIR.stat().st_uid == os.getuid() and \
                CONFIG_DIR.stat().st_mode & 0o077:
            os.chmod(CONFIG_DIR, 0o700)
        for f in (CONFIG_DIR / "run" / "backupmanager-env").glob("*.env"):   # (.104/.105 left these on disk)
            if time.time() - f.stat().st_mtime > 86400:
                f.unlink()
        for f in [STATE_FILE, *CONFIG_DIR.glob("state.corrupt-*.json")]:
            if f.is_file() and not f.is_symlink() and f.stat().st_mode & 0o077:
                os.chmod(f, 0o600)
    except OSError:
        pass


def load_state() -> dict:
    private_config_dir()
    scrub_activity_log()
    if STATE_FILE.exists():
        try:
            data = {**copy.deepcopy(DEFAULT_STATE), **json.loads(STATE_FILE.read_text())}
            for s in data.get("syncs", []):
                if "mode" not in s:
                    s["mode"] = "oneway"
            normalize_sync_jobs(data)
            if migrate_alert_channels(data):     # old single webhook / per-job URLs → named Discord channels
                with contextlib.suppress(OSError):
                    save_state(data)
            return _remember_state(data)
        except json.JSONDecodeError:
            # Keep the broken file instead of silently overwriting it on the next save
            # (restic jobs are not re-discoverable from disk).
            backup = STATE_FILE.with_name(f"state.corrupt-{int(time.time())}.json")
            STATE_FILE.rename(backup)
            print(f"WARNING: {STATE_FILE} was unreadable; moved to {backup}", file=sys.stderr)
    return _remember_state(copy.deepcopy(DEFAULT_STATE))


def save_state(state: dict) -> None:
    private_config_dir()
    try:
        old_text = STATE_FILE.read_text() if STATE_FILE.exists() else ""
    except OSError:
        old_text = ""
    text = json.dumps(state, indent=2)
    # (a temporary file of its own — two saves at once never mix — created yours-only (0600) from the start)
    fd, tmp = tempfile.mkstemp(dir=CONFIG_DIR, prefix=".state-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(text)
        os.replace(tmp, STATE_FILE)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    if old_text and old_text != text:
        try:
            _log_state_changes(old_text, state)   # 🕘 Activity Log: what changed, with the copy from before
        except Exception:  # noqa: BLE001 — the log must never break saving
            pass


def get_rclone_remotes_detailed() -> list[dict]:
    if not shutil.which("rclone"):
        return []
    try:
        res = subprocess.run(
            ["rclone", "listremotes", "--long"], capture_output=True, text=True, check=True
        )
        remotes = []
        for line in res.stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            parts = line.split(None, 1)
            rname = parts[0].strip()
            rtype = parts[1].strip() if len(parts) > 1 else "Configured Remote"
            remotes.append({"name": rname, "type": rtype})
        return remotes
    except Exception:
        try:
            res = subprocess.run(
                ["rclone", "listremotes"], capture_output=True, text=True, check=True
            )
            return [{"name": r.strip(), "type": "Configured Remote"} for r in res.stdout.splitlines() if r.strip()]
        except Exception:
            return []


def run_systemctl_user(*args: str) -> tuple[bool, str]:
    try:
        res = subprocess.run(
            ["systemctl", "--user", *args], capture_output=True, text=True
        )
        if _DEBUG_HOOK and args and args[0] not in ("is-active", "is-enabled", "show", "status", "list-timers",
                                                    "list-units", "list-unit-files", "cat"):
            _DEBUG_HOOK(["systemctl", "--user", *args], res.returncode, (res.stdout + res.stderr) if res.returncode else "")
        return res.returncode == 0, (res.stdout + res.stderr).strip()
    except Exception as e:
        return False, str(e)


def run_systemctl_user_enabled_system(unit: str) -> str:
    """'yes' / 'no' for a system unit's start-at-boot state."""
    try:
        res = subprocess.run(["systemctl", "is-enabled", unit], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return "?"
    return "yes" if res.stdout.strip() in ("enabled", "enabled-runtime") else "no"


def run_systemctl_system_status(unit: str) -> str:
    try:
        res = subprocess.run(
            ["systemctl", "is-active", unit], capture_output=True, text=True
        )
        return res.stdout.strip() or "inactive"
    except Exception:
        return "unknown"


def get_restic_timer_status(slug: str) -> dict:
    timer_name = f"restic-backup-{slug}.timer"
    service_name = f"restic-backup-{slug}.service"
    timer_path = SYSTEMD_USER_DIR / timer_name
    installed = timer_path.exists()
    _, timer_active = run_systemctl_user("is-active", timer_name)
    _, timer_enabled = run_systemctl_user("is-enabled", timer_name)
    _, svc_active = run_systemctl_user("is-active", service_name)
    return {
        "installed": installed,
        "timer_name": timer_name,
        "service_name": service_name,
        "timer_active": timer_active or "inactive",
        "timer_enabled": timer_enabled or "disabled",
        "svc_active": svc_active or "inactive",
    }


def graphical_session() -> str:
    """'wayland', 'x11' or '' (SSH / console: no clipboard tool can reach your desktop)."""
    if os.environ.get("WAYLAND_DISPLAY"):
        return "wayland"
    if os.environ.get("DISPLAY"):
        return "x11"
    return ""


def _clipboard_backends() -> list[tuple[str, list[str], list[str], list[str]]]:
    """(name, copy cmd, read-back cmd, primary-selection cmd) usable in this session, best first."""
    out = []
    session = graphical_session()
    if session == "wayland" and shutil.which("wl-copy"):
        out.append(("wl-copy", ["wl-copy"], ["wl-paste", "--no-newline"], ["wl-copy", "--primary"]))
    if os.environ.get("DISPLAY"):  # also XWayland: X tools work there, but come second
        if shutil.which("xclip"):
            out.append(("xclip", ["xclip", "-selection", "clipboard"], ["xclip", "-selection", "clipboard", "-o"],
                        ["xclip", "-selection", "primary"]))
        if shutil.which("xsel"):
            out.append(("xsel", ["xsel", "--clipboard", "--input"], ["xsel", "--clipboard", "--output"],
                        ["xsel", "--primary", "--input"]))
    if sys.platform == "darwin" and shutil.which("pbcopy"):
        out.append(("pbcopy", ["pbcopy"], ["pbpaste"], []))
    return out


def write_system_clipboard(text: str) -> tuple[str, bool]:
    """Copy text and read it back. Returns (backend, verified).

    The clipboard tools fork a helper that keeps serving the text; its output must go to
    /dev/null (an inherited pipe made the call hang, the terminal got stray output) and it gets
    its own session so quitting the TUI doesn't take the clipboard contents with it.
    """
    data = text.encode("utf-8")
    quiet = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "start_new_session": True}
    for name, copy_cmd, read_cmd, primary_cmd in _clipboard_backends():
        try:
            subprocess.run(copy_cmd, input=data, check=True, timeout=3, **quiet)
            got = subprocess.run(read_cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=3).stdout
        except Exception:
            continue
        if got.rstrip(b"\n") == data.rstrip(b"\n"):
            if primary_cmd:  # middle-click paste too; best effort
                try:
                    subprocess.run(primary_cmd, input=data, timeout=3, **quiet)
                except Exception:
                    pass
            return name, True
    return "OSC-52", False


def clipboard_result_message(what: str, backend: str, verified: bool) -> tuple[str, str]:
    """(message, severity) telling the user honestly whether the copy really happened."""
    if verified:
        return f"📋 Copied {what} to the clipboard ({backend}, checked).", "information"
    session = graphical_session()
    if session:
        tool = "wl-clipboard" if session == "wayland" else "xclip"
        return (f"⚠️ Couldn't confirm {what} was copied: no working clipboard tool for your {session} session. "
                f"Install '{tool}' (or use 🖥️ Show in Terminal and copy it with the mouse).", "warning")
    return (f"⚠️ {what.capitalize()} was sent with OSC 52, which only some terminals accept (kitty, WezTerm, foot, "
            "iTerm2, Windows Terminal, tmux with set-clipboard on; not GNOME Terminal/Konsole by default). Over "
            "SSH no desktop clipboard is reachable — if paste is empty, use 🖥️ Show in Terminal and copy it "
            "with the mouse.", "warning")


