"""backupmanager module: firewall — the firewall page (ufw, iptables, nftables: rules, backups, undo over SSH)

BUILT by tools/build.py from the src/ pieces listed under "@module firewall" in src/PARTS: edit those,
not this file. It runs inside backupmanager.py's own namespace, after its SHA-256 matched the one
that version of backupmanager.py expects; its page methods are added to BackupManagerApp."""
MODULE_KIND = "namespace"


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


class _ModuleAppMethods:     # (methods of BackupManagerApp — copied onto it when the module loads)
    # ----- 🔥 Firewall -----
    def refresh_fw_page(self, prompt: bool = True) -> None:
        root = (prompt and self._prime_sudo()) or \
            subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode == 0
        try:
            self.query_one("#fw-status", TextArea).load_text("⏳ Reading the firewall…")
        except Exception:
            return
        self._fw_worker(root)

    @work(thread=True, exclusive=True, group="fw")
    def _fw_worker(self, root: bool) -> None:
        rep = firewall_report(root)
        self.call_from_thread(self._fw_show, rep)

    def _fw_show(self, r: dict) -> None:
        self.fw = r
        ufw = {None: "not installed", "inactive": "installed, OFF", "active": "ON", "active?": "running (🔄 Refresh "
               "with sudo to read its rules)"}[r["ufw"]]
        lines = [f"ufw:        {ufw}" + (f"   (defaults: {r.get('ufw_defaults')})" if r.get("ufw_defaults") else ""),
                 f"firewalld:  {'ON' if r['firewalld'] else 'off'}",
                 f"iptables:   {r['variant'] or 'not found'} variant" + (f", {len(r['ipt_rules'])} INPUT rule(s)"
                                                                       if r["root"] else ""),
                 f"nftables:   " + (", ".join(t.replace('table ', '') for t in r["nft_tables"]) or "no tables")
                 + ("   · nftables.service enabled" if r["nft_service"] else ""),
                 f"Also:       Docker {'running' if r['docker'] else 'off'} · fail2ban "
                 f"{'running' if r['fail2ban'] else 'off'} · iptables-persistent "
                 f"{'installed' if r['persistent'] else 'not installed'}"
                 + (f" · SSH on port {r['ssh_port']}" if r["root"] else ""), ""]
        if not r["root"]:
            lines.append("🔒 Rules need sudo to read — press 🔄 Refresh.")
        lines += ["Collisions & notes:" if r["collisions"] else "✅ No collisions found."] + \
                 [f"  {c}" for c in r["collisions"]]
        lines += ["", "Not sure which to use? 📖 ufw vs iptables — which one? explains the pros, cons and collisions."]
        self.query_one("#fw-status", TextArea).load_text("\n".join(lines))
        t = self.query_one("#fw-table", DataTable)
        t.clear()
        self.fw_rows = []
        for n, rule in r["ufw_rules"]:
            self.fw_rows.append(("ufw", n, rule))
            t.add_row(n, "ufw", rule)
        for i, rule in enumerate(r["ipt_rules"], 1):
            if r["ufw"] == "active" and "ufw-" in rule:
                continue        # ufw's own plumbing — managed above
            self.fw_rows.append(("iptables", str(i), rule))
            t.add_row(str(i), "iptables (by hand)" if r["ufw"] == "active" else "iptables", rule)

    def _fw_need(self, then, ufw: bool = False) -> None:
        """Read the firewall as it is right now — in the background (about ten sudo / systemctl / sshd commands; one
        that hangs used to freeze the whole screen) — then call then(report). Nothing is called when sudo isn't
        given or ufw is needed but not installed."""
        if getattr(self, "_fw_busy", False):   # a second press while the first is still reading / changing
            self.set_status("⏳ The firewall is still busy with the last step — a moment…")
            return
        if not self._prime_sudo():
            self.set_status("The firewall needs sudo.")
            return
        self._fw_busy = True
        self.set_status("⏳ Reading the firewall…")
        self._fw_need_worker(then, ufw, False)

    @work(thread=True, group="fw-need")
    def _fw_need_worker(self, then, ufw: bool, installed: bool) -> None:
        try:
            r = firewall_report(True)
        except Exception as e:  # noqa: BLE001 — never leave the page stuck as "busy"
            self.call_from_thread(self._fw_need_failed, str(e))
            return
        self.call_from_thread(self._fw_need_done, then, ufw, installed, r)

    def _fw_need_failed(self, err: str) -> None:
        self._fw_busy = False
        self._result("🔥 Firewall", False, f"Couldn't read the firewall: {err}")

    def _fw_need_done(self, then, ufw: bool, installed: bool, r: dict) -> None:
        self.fw = r
        self.set_status("")
        if ufw and r["ufw"] is None:
            if not installed and self.require_dep_ids(["ufw"], "ufw"):
                self._fw_need_worker(then, ufw, True)   # read it again now that ufw is there
                return
            self._fw_busy = False
            if installed:
                self.set_status("⚠️ ufw still isn't found after installing it — check the install output.")
            return
        self._fw_busy = False
        then(r)

    def _fw_after(self, title: str, rc: int, out: str, backup: str) -> None:
        self._fw_busy = False
        self.refresh_fw_page(prompt=False)

        self._result(title, rc == 0, (out.strip()[-2500:] or ("Done." if rc == 0 else f"exit {rc}"))
                     + (f"\n\nThe rules from before are saved in {backup} (🕘 Restore Rules… puts them back)."
                        if backup and os.path.isdir(backup) else "\n\nNo copy of the rules from before was saved."))
        if getattr(self, "_fw_armed", False):
            self._fw_armed = False

            def keep() -> None:
                self._in_background(lambda: fw_revert_disarm(False), lambda r: self.set_status(
                    "✅ New firewall rules kept." if r[0] else f"⚠️ {r[1]}"))

            def undo() -> None:
                self._in_background(lambda: fw_revert_disarm(True), lambda r: (self.refresh_fw_page(prompt=False),
                                    self.set_status("↩️ The rules from before are back." if r[0] else
                                                    f"⚠️ Couldn't undo: {r[1][-200:]}")))
            self._menu_fns(f"🛟 Can you still reach this computer? (no answer = undone in {FW_REVERT_MINUTES} min)", [
                ("✅ Yes — keep the new rules", keep),
                ("↩️ Undo now — put the rules from before back", undo)])
            self.set_status(f"🛟 Firewall changed over SSH: it's undone by itself in {FW_REVERT_MINUTES} minutes "
                            "unless you choose Keep.")

    def _fw_run(self, title: str, cmds: list[list[str]], no_backup: bool = False) -> None:
        """Make the change in the background (a backup of the rules first, then each command — up to a minute
        each): the screen stays usable meanwhile."""
        if getattr(self, "_fw_busy", False):
            self.set_status("⏳ The firewall is still busy with the last step — a moment…")
            return
        self._fw_busy = True
        self.set_status(f"⏳ Firewall: {title}…")
        self._fw_run_worker(title, cmds, no_backup)

    def _fw_no_backup(self, title: str, cmds: list[list[str]], why: str) -> None:
        self._fw_busy = False
        self.set_status("")
        self._confirm("⚠️ The current rules couldn't be saved",
                      f"Before changing the firewall, its rules are saved so 🕘 Restore Rules… can put them back. "
                      f"That didn't work:\n{why}\n\nNothing was changed. Change it anyway, with no way back?",
                      "Change it anyway", lambda: self._fw_run(title, cmds, no_backup=True), "warning")

    @work(thread=True, group="fw-run")
    def _fw_run_worker(self, title: str, cmds: list[list[str]], no_backup: bool = False) -> None:
        backup, outs, rc = "", [], 0
        try:
            if not no_backup:
                backup = fw_backup(title)
                if backup.startswith("("):   # no copy to go back to: asked first, nothing changed yet
                    self.call_from_thread(self._fw_no_backup, title, cmds, backup)
                    return
            armed = False
            ufw = any(c and c[0] == "ufw" for c in cmds)
            if os.environ.get("SSH_CONNECTION") and backup and os.path.isdir(backup) and \
                    (ufw or any(c and c[0] in ("iptables", "ip6tables", "iptables-restore", "ip6tables-restore")
                                for c in cmds)):
                # 🛟 over SSH: the rules from before come back by themselves unless you confirm you can still connect
                armed, why = fw_revert_arm(backup, ufw)
                if not armed:
                    outs.append(f"(the automatic undo couldn't be set up: {why})")
            done = []
            for c in cmds:
                rc, out = _sudo_out(*c, timeout=60)
                if rc == 0 and c[0] == "ufw" and "Skipping inserting" in out:   # (exit 0, and nothing was changed)
                    rc = 1
                    out += "\nufw left the rule that was there as it is: this one was NOT added."
                done.append((c, out))
                outs.append(f"$ {shlex.join(c)}\n{out.strip()}")
                if rc != 0:
                    break
            for c in ufw_put_back(done) if rc != 0 and not armed else []:
                _rc, out = _sudo_out(*c, timeout=60)
                outs.append(f"(the rule from before, put back)\n$ {shlex.join(c)}\n{out.strip()}")
            if armed and rc != 0:   # (the change failed: nothing new to keep — the undo puts back what was there)
                _run_quiet(["sudo", "-n", "/bin/bash", str(fw_revert_path()), "failed"], timeout=60)
                _run_quiet(["sudo", "-n", "systemctl", "stop", f"{fw_revert_unit()}.timer"], timeout=20)
                armed = False
            self._fw_armed = armed
            log_activity("Firewall", f"{title}" + ("" if rc == 0 else " (failed)"),
                         "\n".join(shlex.join(c) for c in cmds),
                         [{"type": "fw", "path": backup}] if backup and os.path.isdir(backup) else [])
        except Exception as e:  # noqa: BLE001
            rc = rc or 1
            outs.append(f"error: {e}")
        self.call_from_thread(self._fw_after, title, rc, "\n\n".join(outs), backup)

    def _handle_fw_button(self, bid: str) -> bool:
        if not bid.startswith("btn-fw-"):
            return False
        if bid == "btn-fw-guide":
            self._show_text("📖 ufw vs iptables — which one?", FW_GUIDE)
            return True
        if bid == "btn-fw-refresh":
            self.refresh_fw_page()
            return True
        handler = {"btn-fw-backup": self._fw_backup_now, "btn-fw-restore": self._fw_restore,
                   "btn-fw-showall": self._fw_show_all, "btn-fw-ufw-on": self._ufw_on, "btn-fw-ufw-off": self._ufw_off,
                   "btn-fw-ufw-add": self._ufw_add, "btn-fw-ufw-del": lambda: self._fw_delete("ufw"),
                   "btn-fw-ufw-defaults": self._ufw_defaults, "btn-fw-ufw-reset": self._ufw_reset,
                   "btn-fw-ipt-add": self._ipt_add, "btn-fw-ipt-del": lambda: self._fw_delete("iptables"),
                   "btn-fw-ipt-save": self._ipt_save}.get(bid)
        if handler:
            handler()
        return True

    def _fw_backup_now(self) -> None:
        if self._prime_sudo():
            self.set_status("⏳ Saving the firewall rules…")
            self._fw_backup_worker()

    @work(thread=True, group="fw-read")
    def _fw_backup_worker(self) -> None:   # (sudo commands: never on the screen's thread)
        d = fw_backup("manual")
        self.call_from_thread(self._result, "💾 Firewall rules", not d.startswith("("),
                              f"Saved to {d}" if not d.startswith("(") else d.strip("()"))

    def _fw_show_all(self) -> None:
        if self._prime_sudo():
            self.set_status("⏳ Reading every firewall rule…")
            self._fw_show_all_worker()

    @work(thread=True, group="fw-read")
    def _fw_show_all_worker(self) -> None:
        parts = []
        if shutil.which("ufw"):
            parts.append("=== ufw status verbose ===\n" + _sudo_out("ufw", "status", "verbose")[1])
        parts.append("=== iptables -S ===\n" + _sudo_out("iptables", "-S")[1])
        if shutil.which("nft"):
            parts.append("=== nft list ruleset ===\n" + _sudo_out("nft", "list", "ruleset", timeout=30)[1])
        self.call_from_thread(self._show_text, "📜 All firewall rules", "\n\n".join(parts)[-60000:])

    # -- ufw
    def _ufw_on(self, r: dict | None = None) -> None:
        if r is None:   # read the firewall first (in the background), then come back here
            self._fw_need(lambda rep: self._ufw_on(r=rep), ufw=True)
            return
        if not r:
            return
        if r["ufw"] == "active":
            self._result("ufw", True, "ufw is already on.")
            return
        ports = r.get("ssh_ports") or []
        port = ", ".join(f"{p}/tcp" for p in ports) or "?"
        over_ssh = bool(os.environ.get("SSH_CONNECTION"))
        fields = [{"kind": "note", "value": "Turning ufw on blocks every incoming connection that no rule allows "
                                            "(outgoing traffic is still allowed by default)."}]
        if r["firewalld"]:
            fields.append({"kind": "note", "value": "[bold red]❌ firewalld is running — two firewalls at once "
                                                    "collide. Turn firewalld off first (sudo systemctl disable --now "
                                                    "firewalld).[/bold red]"})
        for c in r["collisions"]:
            if c.startswith("⚠️") or c.startswith("❌"):
                fields.append({"kind": "note", "value": c})
        if not ports:
            fields.append({"kind": "input", "id": "ssh_port_in", "value": "", "placeholder": "22",
                           "label": "[yellow]Couldn't read which port SSH listens on (sshd -T failed).[/yellow] "
                                    "SSH port(s), comma-separated — check /etc/ssh/sshd_config:"})
        fields += [{"kind": "checkbox", "id": "ssh", "value": True,
                    "label": f"Allow SSH (port {port}) first" + (" — you're connected over SSH right now; "
                                                                "without this you'd be locked out" if over_ssh else "")},
                   {"kind": "checkbox", "id": "limit", "value": True,
                    "label": "…with rate limiting (ufw limit: blocks an address after 6 tries in 30 s)"}]
        extra_ports = []
        if self.state.get("smb_shares"):
            extra_ports.append(("Samba", "Samba / SMB shares you set up here"))
        if self.state.get("nfs_exports"):
            extra_ports.append(("nfs", "NFS exports you set up here"))
        for t in self.state.get("wg_tunnels", []):
            if t.get("listen_port"):
                extra_ports.append((f"{t['listen_port']}/udp", f"WireGuard {t['name']}"))
        for i, (pt, why) in enumerate(extra_ports):
            fields.append({"kind": "checkbox", "id": f"x{i}", "value": True, "label": f"Allow {pt} — {why}"})

        def validate(v: dict) -> str | None:
            if r["firewalld"]:
                return "firewalld is running — turn it off first."
            if over_ssh and not v["ssh"]:
                return "You're connected over SSH — leaving SSH out would lock you out. Tick it."
            if v["ssh"] and not ports:
                given = [x.strip() for x in (v.get("ssh_port_in") or "").split(",") if x.strip()]
                if not given or not all(x.isdecimal() and 0 < int(x) < 65536 for x in given):
                    return "Type the port(s) SSH listens on (e.g. 22) — guessing wrong would lock you out."
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            cmds = []
            use = ports or [x.strip() for x in (v.get("ssh_port_in") or "").split(",") if x.strip()]
            if v["ssh"]:
                for p in use:
                    cmds.append(["ufw", "limit" if v["limit"] else "allow", f"{p}/tcp", "comment", "SSH"])
            for i, (pt, why) in enumerate(extra_ports):
                if v.get(f"x{i}"):
                    cmds.append(["ufw", "allow", pt, "comment", why[:60]])
            cmds.append(["ufw", "--force", "enable"])
            self._fw_run("ufw on", cmds)
        self.push_screen(FormModal("✅ Turn ufw on", fields, "Turn On", "warning", validate), go)

    def _ufw_off(self, r: dict | None = None) -> None:
        if r is None:   # read the firewall first (in the background), then come back here
            self._fw_need(lambda rep: self._ufw_off(r=rep), ufw=True)
            return
        if r:
            self._confirm("⏹ Turn ufw off?", "Every listening service becomes reachable from the network until it's "
                          "turned on again. Its rules are kept.", "Turn Off",
                          lambda: self._fw_run("ufw off", [["ufw", "disable"]]), "warning")

    def _ufw_add(self, r: dict | None = None) -> None:
        if r is None:   # read the firewall first (in the background), then come back here
            self._fw_need(lambda rep: self._ufw_add(r=rep), ufw=True)
            return
        if not r:
            return
        fields = [
            {"kind": "select", "id": "action", "label": "Action:", "value": "allow", "options": [
                ("Allow", "allow"), ("Deny (drop silently)", "deny"), ("Reject (tell the sender)", "reject"),
                ("Limit — allow, but block an address after 6 tries in 30 s (good for SSH)", "limit")]},
            {"kind": "input", "id": "port", "label": "Port, range or service name (22, 8000:8100, samba, http):",
             "value": ""},
            {"kind": "select", "id": "proto", "label": "Protocol:", "value": "tcp", "options": [
                ("TCP", "tcp"), ("UDP", "udp"), ("Both", "any")]},
            {"kind": "input", "id": "src", "label": "Only from (blank = anywhere; an address or network like "
                                                    "192.168.1.0/24):", "value": ""},
            {"kind": "input", "id": "comment", "label": "Note (shown in the list):", "value": ""},
        ]
        if r["ufw"] != "active":
            fields.insert(0, {"kind": "note", "value": "ufw is off — the rule is stored and works once ufw is on."})
        over_ssh = bool(os.environ.get("SSH_CONNECTION"))
        sshp = session_ssh_ports(r)
        if over_ssh:
            fields += [{"kind": "note", "value": f"[bold yellow]⚠️ You're connected over SSH (port "
                                                 f"{', '.join(sshp)}). Denying or rejecting that port stops new SSH "
                                                 "logins to this computer.[/bold yellow]"},
                       {"kind": "checkbox", "id": "agree", "value": False,
                        "label": "I understand — I may block my own SSH logins"}]

        def validate(v: dict) -> str | None:
            pt = v["port"].strip()
            if over_ssh and v["action"] in ("deny", "reject") and not v.get("agree") and \
                    rule_blocks_ssh(pt, v["proto"], v["src"], sshp):
                return "This rule blocks SSH — the way you're connected. Tick 'I understand' to add it anyway."
            if not re.fullmatch(r"\d{1,5}(:\d{1,5})?|[A-Za-z][A-Za-z0-9 ._-]*", pt):
                return "Port: a number, a range like 8000:8100, or a service name like samba."
            if ":" in pt and v["proto"] == "any":
                return "A port range needs TCP or UDP."
            if v["src"].strip():
                try:
                    ipaddress.ip_network(v["src"].strip(), strict=False)
                except ValueError:
                    return "'Only from' must be an address or network (192.168.1.0/24)."
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            pt, src = v["port"].strip(), v["src"].strip()
            self._fw_run(f"ufw {v['action']} {pt}",
                         ufw_rule_cmds(v["action"], pt, v["proto"], src, v["comment"].strip(), r.get("ufw_apps")))
        self.push_screen(FormModal("➕ ufw rule", fields, "Add Rule", "primary", validate), go)

    def _ufw_defaults(self, r: dict | None = None) -> None:
        if r is None:   # read the firewall first (in the background), then come back here
            self._fw_need(lambda rep: self._ufw_defaults(r=rep), ufw=True)
            return
        if not r:
            return
        now = {"in": "", "out": "", "log": "", **(r.get("ufw_now") or {})}

        def pick(key: str, label: str, options: list[tuple[str, str]]) -> dict:   # (starts as it is now, never at "our" value)
            known = now[key] in [o[1] for o in options]
            return {"kind": "select", "id": key, "label": label, "value": now[key] if known else "keep",
                    "options": options if known else [(f"leave as it is ({now[key] or 'unknown'})", "keep")] + options}
        was = r.get("ufw_defaults") or f"incoming {now['in'] or 'unknown'}, outgoing {now['out'] or 'unknown'} (ufw is off)"
        fields = [
            {"kind": "note", "value": f"Now: {was} · logging {now['log'] or 'unknown'}\nOnly what you change here is changed."},
            pick("in", "Incoming (nothing matches a rule):",
                 [("deny — recommended", "deny"), ("reject", "reject"), ("allow — no protection", "allow")]),
            pick("out", "Outgoing:",
                 [("allow — recommended", "allow"), ("deny — you must allow everything you use", "deny"),
                  ("reject — the same, but programs are told at once", "reject")]),
            pick("log", "Logging:",
                 [("off", "off"), ("low", "low"), ("medium", "medium"), ("high", "high"), ("full", "full")]),
        ]

        over_ssh = bool(os.environ.get("SSH_CONNECTION"))
        # the rules in force (ufw on) or the ones it will use when turned on (ufw off)
        texts = [t for _n, t in r.get("ufw_rules") or []] + list(r.get("ufw_added") or [])
        ssh_ok = any(_ufw_rule_is_ssh(text, r.get("ssh_ports") or []) and
                     not re.search(r"\b(deny|reject|limit-?out|out)\b", text, re.I) and
                     ufw_rule_lets_client(text) for text in texts)   # (a rule only for other addresses doesn't)
        if over_ssh and not ssh_ok:
            fields += [{"kind": "note", "value": "[bold red]⚠️ You're connected over SSH and no ufw rule allows SSH. "
                                                 "With incoming 'deny' or 'reject' (and ufw on), new SSH logins stop "
                                                 "working — add an SSH rule first (➕ Add Rule).[/bold red]"},
                       {"kind": "checkbox", "id": "agree", "value": False,
                        "label": "I understand — apply anyway"}]

        def validate(v: dict) -> str | None:
            if over_ssh and not ssh_ok and v["in"] not in ("allow", "keep", now["in"]) and not v.get("agree"):
                return "Add an SSH rule first, or tick 'I understand'."
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            cmds = [["ufw", "default", v[k], word] for k, word in (("in", "incoming"), ("out", "outgoing"))
                    if v[k] not in ("keep", now[k])]
            if v["log"] not in ("keep", now["log"]):
                cmds.append(["ufw", "logging", v["log"]])
            if cmds:
                self._fw_run("ufw defaults", cmds)
            else:
                self.set_status("Nothing to change: the defaults and logging are as they were.")
        self.push_screen(FormModal("⚙ ufw defaults & logging", fields, "Apply", "warning", validate), go)

    def _ufw_reset(self, r: dict | None = None) -> None:
        if r is None:   # read the firewall first (in the background), then come back here
            self._fw_need(lambda rep: self._ufw_reset(r=rep), ufw=True)
            return
        if r:
            self._confirm("♻ Reset ufw?", "Turns ufw off and deletes ALL its rules (ufw keeps .rules backups in "
                          "/etc/ufw, and this tool saves a copy too). Everything becomes reachable until you turn it on "
                          "again.", "Reset ufw", lambda: self._fw_run("ufw reset", [["ufw", "--force", "reset"]]))

    # -- iptables
    def _ipt_add(self, r: dict | None = None) -> None:
        if r is None:   # read the firewall first (in the background), then come back here
            self._fw_need(lambda rep: self._ipt_add(r=rep))
            return
        if not r:
            return
        manager = "ufw" if r["ufw"] == "active" else ("firewalld" if r["firewalld"] else "")
        fields = [
            {"kind": "input", "id": "port", "label": "Port or range (22, 8000:8100):", "value": ""},
            {"kind": "select", "id": "proto", "label": "Protocol:", "value": "tcp", "options": [("TCP", "tcp"),
                                                                                               ("UDP", "udp")]},
            {"kind": "input", "id": "src", "label": "Only from (blank = anywhere):", "value": ""},
            {"kind": "select", "id": "target", "label": "Action:", "value": "ACCEPT",
             "options": [("ACCEPT (allow)", "ACCEPT"), ("DROP (block silently)", "DROP"),
                         ("REJECT (block, tell the sender)", "REJECT")]},
            {"kind": "note", "value": "[dim]Added at the top of INPUT, so it wins over later rules. Gone after a reboot "
                                      "unless you 💾 Make Permanent.[/dim]"},
        ]
        if manager:
            fields.insert(0, {"kind": "note", "value": f"[bold yellow]⚠️ {manager} is managing this firewall. A rule "
                                                       f"added here sits outside {manager}: it doesn't show in "
                                                       f"{manager}, isn't saved by it, and can be overridden or "
                                                       f"cleared when {manager} reloads. Usually you want "
                                                       f"{'➕ Allow / Deny / Limit (ufw)' if manager == 'ufw' else 'firewall-cmd'} "
                                                       "instead.[/bold yellow]"})
            fields.append({"kind": "checkbox", "id": "anyway", "value": False,
                           "label": f"Add it with iptables anyway — I understand it's outside {manager}"})
        over_ssh = bool(os.environ.get("SSH_CONNECTION"))
        sshp = session_ssh_ports(r)
        if over_ssh:
            fields += [{"kind": "note", "value": f"[bold red]⚠️ You're connected over SSH (port {', '.join(sshp)}). "
                                                 "A DROP or REJECT rule for that port goes before everything else — "
                                                 "it cuts this session off at once.[/bold red]"},
                       {"kind": "checkbox", "id": "agree", "value": False,
                        "label": "I understand — I may lose this SSH session"}]

        def validate(v: dict) -> str | None:
            if not re.fullmatch(r"\d{1,5}(:\d{1,5})?", v["port"].strip()):
                return "Port: a number or a range like 8000:8100."
            if over_ssh and v["target"] != "ACCEPT" and not v.get("agree") and \
                    rule_blocks_ssh(v["port"].strip(), v["proto"], v["src"], sshp):
                return "This rule blocks SSH — the session you're using. Tick 'I understand' to add it anyway."
            if v["src"].strip():
                try:
                    ipaddress.ip_network(v["src"].strip(), strict=False)
                except ValueError:
                    return "'Only from' must be an address or network."
            if manager and not v.get("anyway"):
                return f"Tick the box to add it outside {manager} — or use {manager} instead."
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            cmd = ["iptables", "-I", "INPUT", "1", "-p", v["proto"], "--dport", v["port"].strip()]
            if v["src"].strip():
                cmd += ["-s", v["src"].strip()]
            cmd += ["-m", "comment", "--comment", "backupmanager", "-j", v["target"]]
            self._fw_run(f"iptables {v['target']} {v['port'].strip()}", [cmd])
        self.push_screen(FormModal("➕ iptables rule", fields, "Add Rule", "warning", validate), go)

    def _ipt_save(self, r: dict | None = None) -> None:
        if r is None:   # read the firewall first (in the background), then come back here
            self._fw_need(lambda rep: self._ipt_save(r=rep))
            return
        if not r:
            return
        manager = "ufw" if r["ufw"] == "active" else ("firewalld" if r["firewalld"] else "")
        plan = r.get("ipt_save") or ipt_save_plan()
        body = f"Saves the current iptables rules to {plan['files']}"
        if plan["unit"] and plan["on"]:
            body += f", which {plan['unit']} loads again at every start."
        elif plan["unit"]:
            units = plan["unit"] + (" ip6tables.service" if plan["unit"] == "iptables.service" else "")
            body += (f".\n\n[bold yellow]⚠️ {plan['unit']}, which loads them when the computer starts, isn't switched on "
                     "(or not for IPv6 too): after a restart the rules are gone.[/bold yellow] Switch it on afterwards: "
                     f"sudo systemctl enable {units}")
        else:
            body += (".\n\n[bold yellow]⚠️ Nothing on this computer loads that file when it starts: after a restart the "
                     "rules are gone.[/bold yellow] To have them loaded, install 'iptables-persistent' (Debian / Ubuntu) "
                     "or 'iptables-services' (Fedora / RHEL) first, then come back here. Saving now only keeps a copy.")
        if manager:
            body += (f"\n\n[bold red]⚠️ {manager} is active.[/bold red] Saving its rules with iptables-persistent too "
                     f"means both load rules at boot — duplicates and contradictions. Use {manager}'s own rules "
                     "instead unless you know you want this.")
        self._confirm("💾 Make iptables rules permanent?", body, "Save Rules",
                      lambda: self._fw_run("iptables save", plan["cmds"]), "error" if manager else "warning")

    # -- delete a rule (either kind)
    def _fw_delete(self, kind: str, preset: tuple | None = None, r: dict | None = None) -> None:
        if r is None:   # read the firewall first (in the background), then come back here
            self._fw_need(lambda rep: self._fw_delete(kind=kind, preset=preset, r=rep), ufw=(kind == "ufw"))
            return
        if not r:
            return
        if kind == "ufw":   # numbers from ufw right now: an older list may be off by one after any change
            rows = [("ufw", n, text) for n, text in r.get("ufw_rules") or []]
            if preset and (preset[1], preset[2]) not in {(x[1], x[2]) for x in rows}:
                self._result("Delete a rule", False, "The rules changed since this list was shown — nothing was "
                             "deleted. The page is refreshed; pick the rule again.")
                self.refresh_fw_page(False)
                return
        else:
            rows = [x for x in getattr(self, "fw_rows", []) if x[0] == kind]
        if not rows:
            self._result("Delete a rule", True, f"No {kind} rules to delete." + (" (ufw is off.)" if kind == "ufw" and
                                                                                 r["ufw"] != "active" else ""))
            return

        def do(key: str) -> None:
            row = preset if preset and preset[1] == key and kind != "ufw" else \
                next((x for x in rows if x[1] == key), None)
            if row is None:
                self._result("Delete a rule", False, "That rule isn't in the list any more — nothing was deleted.")
                self.refresh_fw_page(False)
                return
            if kind == "ufw":
                title, cmd = f"Delete ufw rule {row[1]}?", [["ufw", "--force", "delete", row[1]]]
            else:
                spec = row[2].split(None, 2)[2] if row[2].startswith("-A ") else row[2]
                title, cmd = "Delete this iptables rule?", [["iptables", "-D", "INPUT", *shlex.split(spec)]]
            warn = ""
            ports = session_ssh_ports(r) or ["22"]   # (22 only when not on SSH at all: just for the hint)
            ipt_ssh = kind != "ufw" and "ACCEPT" in row[2] and (
                re.search(r"--dports? (?:\S*,)?(?:" + "|".join(map(re.escape, ports)) + r")\b", row[2])
                or re.search(r"\bssh\b", row[2])
                or re.search(r"\bESTABLISHED\b", row[2]))   # "keep open connections": your SSH session is one
            if (ipt_ssh or (kind == "ufw" and _ufw_rule_is_ssh(row[2], ports))) and \
                    os.environ.get("SSH_CONNECTION"):
                warn = "\n\n[bold red]⚠️ This looks like the SSH rule and you're connected over SSH — deleting it " \
                       "can lock you out.[/bold red]"
            def checked(rep: dict) -> None:
                # ufw deletes by number: read the rules again right before, so a rule added in the meantime (fail2ban,
                # another admin) can't shift the numbers and make this delete a different rule — the SSH one, say
                if kind == "ufw" and (row[1], row[2]) not in {(n, t) for n, t in rep.get("ufw_rules") or []}:
                    self._result("Delete a rule", False, "The rules changed while you were deciding — nothing was "
                                 "deleted. The page is refreshed; pick the rule again.")
                    self.refresh_fw_page(False)
                    return
                self._fw_run(f"delete {kind} rule", cmd)
            self._confirm(title, f"{row[2]}{warn}", "Delete Rule",
                          lambda: self._fw_need(checked, ufw=True) if kind == "ufw" else checked({}))
        if preset:
            do(preset[1])
            return
        self.push_screen(FormModal(f"🗑 Delete a {kind} rule", [
            {"kind": "select", "id": "rule", "label": "Rule:", "options": [(f"{x[1]}. {x[2]}"[:110], x[1]) for x in rows],
             "value": rows[0][1]}], "Next ›", "primary"), lambda v: v and do(v["rule"]))

    def _fw_row_menu(self) -> list:
        row = self._table_row("fw-table", getattr(self, "fw_rows", []))
        if not row:
            return []
        return [(f"🗑 Delete this {row[0]} rule…", lambda: self._fw_delete(row[0], row))]

    def _fw_restore(self, pick: str = "", r: dict | None = None) -> None:
        if not self._prime_sudo():
            return
        dirs = sorted((d for d in FW_BACKUP_DIR.iterdir() if d.is_dir()), reverse=True) if FW_BACKUP_DIR.is_dir() else []
        if not dirs:
            self._result("🕘 Restore", True, "No saved rules yet — they're saved automatically before every change, "
                         "or with 💾 Back Up Rules Now.")
            return
        if r is None:   # read the firewall first (in the background), then come back here
            self._fw_need(lambda rep: self._fw_restore(pick, rep))
            return
        opts = [(d.name.replace("_", " "), str(d)) for d in dirs[:40]]
        fields = [{"kind": "select", "id": "dir", "label": "Saved rules:", "options": opts,
                   "value": pick if pick in [o[1] for o in opts] else opts[0][1]},
                  {"kind": "select", "id": "what", "label": "Restore:", "value": "ufw" if shutil.which("ufw") else "ipt",
                   "options": [("ufw's rule files, then reload ufw (when ufw manages the firewall)", "ufw"),
                               ("The whole iptables rule set (iptables-restore)", "ipt")]},
                  {"kind": "note", "value": "[dim]Restoring the whole iptables set also replaces rules Docker, "
                                            "WireGuard or fail2ban added since — restart those services afterwards. "
                                            "With ufw active, restore ufw's files instead.[/dim]"}]
        over_ssh = bool(os.environ.get("SSH_CONNECTION"))
        sshp = session_ssh_ports(r)
        if over_ssh:
            fields += [{"kind": "note", "value": f"[bold red]⚠️ You're connected over SSH (port {', '.join(sshp)}). "
                                                 "If the saved rules don't let SSH in, restoring them cuts this "
                                                 "session off.[/bold red]"},
                       {"kind": "checkbox", "id": "agree_ssh", "value": False,
                        "label": "I understand — I may lose this SSH session"}]

        v6 = ":" in (os.environ.get("SSH_CONNECTION") or "").split(" ")[0]   # (this session came in over IPv6)

        def saved_text(v: dict) -> str:
            d = Path(v["dir"])
            if v["what"] != "ufw":
                files = [d / ("ip6tables.rules" if v6 else "iptables.rules")]
            else:
                files = [f for f in (d / "ufw").glob("*user*.rules") if ("user6" in f.name) == v6]
            try:
                return "\n".join(f.read_text(errors="replace") for f in files if f.exists())
            except OSError:
                return ""

        def validate(v: dict) -> str | None:
            if over_ssh and not v.get("agree_ssh") and not backup_allows_ssh(saved_text(v), sshp):
                return ("Those saved rules don't seem to let SSH in on port " + ", ".join(sshp or ["?"]) +
                        " — restoring them would cut you off. Tick 'I understand' to restore them anyway.")
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            d = Path(v["dir"])
            if v["what"] == "ufw":
                files = list((d / "ufw").glob("*")) if (d / "ufw").is_dir() else []
                if not files:
                    self._result("🕘 Restore", False, "That backup has no ufw files.")
                    return
                cmds = [["install", "-m", "644" if f.name in ("etc_ufw_ufw.conf", "etc_default_ufw") else "640", str(f), "/" + f.name.replace("_", "/", 2)] for f in files]
                # (a copy made while ufw was off says so: "reload" then did nothing, and the next start had no firewall)
                off = next((bool(re.search(r"^ENABLED=no", f.read_text(errors="replace"), re.M)) for f in files
                            if f.name == "etc_ufw_ufw.conf"), False)
                try:
                    on_now = "ENABLED=yes" in Path("/etc/ufw/ufw.conf").read_text(errors="replace")
                except OSError:
                    on_now = True
                if off and not on_now:
                    pass           # (off then, off now: its rules are in the files, for when you switch it on)
                elif off and v.get("ufw_off"):
                    cmds.append(["ufw", "--force", "disable"])
                else:
                    cmds += [["ufw", "--force", "enable"], ["ufw", "reload"]]
            else:
                if not (d / "iptables.rules").exists():
                    self._result("🕘 Restore", False, "That backup has no iptables rules.")
                    return
                def load(tool: str, f: Path) -> list[str]:      # (a copy with no rules at all means "everything open")
                    if "*filter" in f.read_text(errors="replace"):
                        return [tool, str(f)]
                    return ["sh", "-c", f"{{ cat {shlex.quote(str(f))}; printf %s {shlex.quote(FW_EMPTY_RULES)}; }} | {tool}"]
                cmds = [load("iptables-restore", d / "iptables.rules")]
                if (d / "ip6tables.rules").exists():
                    cmds.append(load("ip6tables-restore", d / "ip6tables.rules"))
            self._fw_run("restore", cmds)
        fields.append({"kind": "checkbox", "id": "ufw_off", "value": False,
                       "label": "If that copy was made while ufw was off: switch ufw off too (unticked: its rules, and ufw stays on)"})
        self.push_screen(FormModal("🕘 Restore firewall rules", fields, "Restore", "warning", validate, agree=True), go)


_attach_app_methods(_ModuleAppMethods)
