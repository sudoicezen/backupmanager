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
    if len(conn) == 4 and conn[3].isdecimal():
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
        hit = any(int(lo) <= int(p) <= int(hi or lo) for p in ports if str(p).isdecimal())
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
    here = [parts[3]] if len(parts) >= 4 and parts[3].isdecimal() else []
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


def ufw_rule_cmds(action: str, port: str, proto: str, src: str, note: str = "", apps: list[str] | None = None) -> list[list[str]]:
    """The ufw commands that add one rule (without sudo). A block or limit goes to the top: the first rule that fits
    wins. "ufw prepend" leaves a rule for the same port, protocol and sender where and as it is, whatever its action
    ("Skipping inserting existing rule", exit 0): that one is deleted first (deleting one that isn't there is fine)."""
    number = port.replace(":", "").isdecimal()
    tail: list[str] = []
    is_app = not number and any(port.lower() == a.lower() for a in apps or [])
    served = []
    if not number and not is_app:
        for p in ("tcp", "udp"):
            with contextlib.suppress(OSError):
                socket.getservbyname(port, p)
                served.append(p)
    if number or served:      # (a service name, like http, is a port to ufw: "app http" is a profile it doesn't have)
        if proto != "any" and (number or proto in served):
            tail += ["proto", proto]
        tail += ["from", src or "any", "to", "any", "port", port]
    elif src:
        tail += ["from", src, "to", "any", "app", port]
    else:
        tail.append(port)
    say = ["comment", note[:60]] if note else []
    if action == "allow":      # (changes the same rule in place)
        return [["ufw", action, *tail, *say]]
    return [["ufw", "--force", "delete", a, *tail] for a in UFW_ACTIONS] + [["ufw", "prepend", action, *tail, *say]]


UFW_ACTIONS = ("allow", "limit", "deny", "reject")


def ufw_put_back(done: list[tuple[list[str], str]]) -> list[list[str]]:
    """The commands that add again what "ufw delete <action> …" took away, from [(command, its output)]."""
    back = []
    for cmd, out in done:
        if cmd[:3] == ["ufw", "--force", "delete"] and len(cmd) > 4 and cmd[3] in UFW_ACTIONS and \
                re.search(r"^Rules? (deleted|updated)", out, re.M):      # (ufw that's off says "Rules updated")
            back.append(["ufw"] + (["prepend"] if cmd[3] != "allow" else []) + cmd[3:])
    return back


def ufw_settings(verbose: str, root: str = "/") -> dict:
    """{"in", "out", "log"} as ufw has them now ("" = couldn't tell). ufw that's off says nothing about them: then from
    its own files."""
    now = {"in": "", "out": "", "log": ""}
    m = re.search(r"^Default: (.*)$", verbose, re.M)
    if m:
        for word, key in (("incoming", "in"), ("outgoing", "out")):
            w = re.search(rf"(allow|deny|reject) \({word}\)", m.group(1))
            now[key] = w.group(1) if w else ""
        m = re.search(r"^Logging: (?:on \((\w+)\)|(off))", verbose, re.M)
        now["log"] = (m.group(1) or m.group(2)) if m else ""
        return now
    for name, rows in (("etc/default/ufw", (("DEFAULT_INPUT_POLICY", "in"), ("DEFAULT_OUTPUT_POLICY", "out"))),
                       ("etc/ufw/ufw.conf", (("LOGLEVEL", "log"),))):
        try:
            text = (Path(root) / name).read_text(errors="replace")
        except OSError:
            continue
        for var, key in rows:
            m = re.search(rf"^\s*{var}=[\"']?(\w+)", text, re.M)
            w = m.group(1).lower() if m else ""
            now[key] = {"accept": "allow", "drop": "deny"}.get(w, w)
    return now


def ipt_save_plan() -> dict:
    """How to keep the iptables rules on this system: {"cmds", "files", "unit", "on"} — unit: what loads the files when
    the computer starts ("" = nothing does), on: is it switched on?"""
    if shutil.which("netfilter-persistent"):
        unit = "netfilter-persistent.service"
        return {"cmds": [["netfilter-persistent", "save"]], "files": "/etc/iptables/rules.v4 and rules.v6", "unit": unit,
                "on": run_systemctl_system_enabled(unit)}
    text = _quiet_out(["systemctl", "cat", "iptables.service"])
    unit = "iptables.service"
    if "/etc/iptables/iptables.rules" in text:        # Arch
        f4, f6 = "/etc/iptables/iptables.rules", "/etc/iptables/ip6tables.rules"
    elif "iptables.init" in text:                     # Fedora / RHEL: the iptables-services package
        f4, f6 = "/etc/sysconfig/iptables", "/etc/sysconfig/ip6tables"
    else:
        f4, f6, unit = "/etc/iptables/rules.v4", "/etc/iptables/rules.v6", ""
    # (written beside it first: a save that fails half-way never empties the file the computer starts with)
    steps = [f"umask 077; mkdir -p {os.path.dirname(f4)}"]
    for tool, f in (("iptables-save", f4), ("ip6tables-save", f6)):
        steps.append(f"{tool} > {f}.bm-new && mv -f {f}.bm-new {f} || {{ rm -f {f}.bm-new; exit 1; }}")
    steps.append(f"if command -v restorecon >/dev/null 2>&1; then restorecon {f4} {f6}; fi; true")
    return {"cmds": [["sh", "-c", "\n".join(steps)]], "files": f"{f4} and {f6}", "unit": unit,
            "on": bool(unit) and run_systemctl_system_enabled(unit) and run_systemctl_system_enabled("ip6tables.service")}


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
            r["ufw_now"] = ufw_settings(out)
            rc, out = _sudo_out("ufw", "app", "list")
            r["ufw_apps"] = [l.strip() for l in out.splitlines()[1:] if l.strip()] if rc == 0 else []
        elif run_systemctl_system_active("ufw"):
            r["ufw"] = "active?"         # the service runs; reading its rules needs sudo
    rc, out = _run_quiet(["iptables", "-V"], timeout=10)
    r["variant"] = "nf_tables" if "nf_tables" in out else ("legacy" if "legacy" in out else "")
    if root_ok:
        r["ssh_ports"] = ssh_ports()
        r["ipt_save"] = ipt_save_plan()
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



FW_REVERT_MINUTES = 3


def fw_revert_unit() -> str:
    return f"backupmanager-fw-revert-{os.getuid()}"


def fw_revert_path() -> Path:
    return Path("/var/lib/backupmanager") / f"fw-revert-{os.getuid()}.sh"


FW_EMPTY_RULES = "*filter\n:INPUT ACCEPT [0:0]\n:FORWARD ACCEPT [0:0]\n:OUTPUT ACCEPT [0:0]\nCOMMIT\n"


def fw_revert_boot_unit() -> str:
    """The undo also at the next start: locked out, people switch the computer off and on — the timer was gone then, and the new
    rules came back for good. It does nothing once the undo script is gone (kept, or undone)."""
    return ("[Unit]\nDescription=backupmanager: undo a firewall change that wasn't confirmed\n"
            f"ConditionPathExists={fw_revert_path()}\nAfter=ufw.service nftables.service netfilter-persistent.service docker.service local-fs.target\n\n"
            f"[Service]\nType=oneshot\nExecStart=/bin/bash {fw_revert_path()} boot\n\n[Install]\nWantedBy=multi-user.target\n")


def fw_revert_script(backup_dir: str | Path, ufw: bool) -> str:
    """A root script that puts the firewall back exactly as it was before a change made over SSH — run by a timer
    a few minutes later unless you say "keep". The rules saved before the change are written inside it, so root
    reads nothing in your home folder (sealed root jobs)."""
    import secrets as _s
    d = Path(backup_dir)
    lines = ["#!/usr/bin/env bash",
             "# backupmanager: undo a firewall change made over SSH that wasn't confirmed in time (you may have",
             "# been cut off). Puts back the rules saved just before the change. Remove this file to cancel.",
             "set -u", "BAD=''", outbox_bash("firewall", "", "Firewall")]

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
                     # (enable does nothing on a firewall that's on already: the old rules were back in the files, and the
                     # new ones went on shutting you out)
                     "else ufw --force enable && ufw reload; fi || BAD=1")
    else:
        for name, tool in (("iptables.rules", "iptables-restore"), ("ip6tables.rules", "ip6tables-restore")):
            if (d / name).is_file():
                # (no rules at all before: iptables-save writes nothing, and putting "nothing" back changed nothing)
                text = (d / name).read_text(errors="replace")
                lines.append(f"{tool} {here(text if '*filter' in text else text + FW_EMPTY_RULES)}")
                lines.append("[ $? = 0 ] || BAD=1")     # (on a line of its own: nothing may follow the rules' end mark)
    lines += ['logger -t backupmanager "firewall change undone: it was not confirmed in time" 2>/dev/null',
              'case "${1:-timeout}" in',
              '  now) WHY="you chose Undo now" ;;',
              '  failed) WHY="the change itself failed part-way" ;;',
              '  boot) WHY="this computer was started again before it was confirmed" ;;',
              '  *) WHY="it was not confirmed within ' + str(FW_REVERT_MINUTES) + ' minutes (the SSH session may have '
              'been cut off)" ;;',
              'esac',
              'if [ -n "$BAD" ]; then',
              '  bm_outbox "🛡 Firewall change NOT fully undone" 15158332 "A firewall change made over SSH was to be undone ($WHY), but '
              'loading the rules from before failed. Look at the firewall on this computer itself (its screen, not SSH)." ""',
              'else',
              '  bm_outbox "🛡 Firewall change undone" 15105570 "A firewall change made over SSH was undone — $WHY. '
              'The rules from just before it are back." ""   # (an alert only: no check-in)',
              'fi',
              f"rm -f -- {shlex.quote(str(fw_revert_path()))}",
              f"systemctl disable {fw_revert_unit()}-boot.service >/dev/null 2>&1; rm -f -- /etc/systemd/system/{fw_revert_unit()}-boot.service",
              '[ -z "$BAD" ]']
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
    if rc == 0:      # (and at the next start, should this computer be switched off before the timer runs)
        okb, errb = _sudo_install_file(fw_revert_boot_unit(), Path(f"/etc/systemd/system/{fw_revert_unit()}-boot.service"), "0644")
        if okb:
            _run_quiet(["sudo", "-n", "systemctl", "daemon-reload"], timeout=30)
            _run_quiet(["sudo", "-n", "systemctl", "enable", f"{fw_revert_unit()}-boot.service"], timeout=30)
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
    # (the script first: without it the one for the next start does nothing, whatever happens to the rest)
    _run_quiet(["sudo", "-n", "rm", "-f", "--", str(fw_revert_path())], timeout=20)
    _run_quiet(["sudo", "-n", "systemctl", "disable", f"{fw_revert_unit()}-boot.service"], timeout=20)
    _run_quiet(["sudo", "-n", "rm", "-f", "--", f"/etc/systemd/system/{fw_revert_unit()}-boot.service"], timeout=20)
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


