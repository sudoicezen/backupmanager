"""backupmanager module: wireguard — WireGuard VPN tunnels (server, clients, devices, deploy, routing)

BUILT by tools/build.py from the src/ pieces listed under "@module wireguard" in src/PARTS: edit those,
not this file. It runs inside backupmanager.py's own namespace, after its SHA-256 matched the one
that version of backupmanager.py expects; its page methods are added to BackupManagerApp."""
MODULE_KIND = "namespace"


# =========================================================================================
# --- WIREGUARD: tunnels, peers, per-user / per-network routing, deploy to hosts ---
# =========================================================================================
WG_DIR = Path("/etc/wireguard")
WG_CLIENT_DIR = CONFIG_DIR / "wireguard"
WG_TABLE_BASE = 51820


def wg_iface_problem(name: str) -> str | None:
    if not re.fullmatch(r"[A-Za-z0-9_=+.-]{1,15}", name or ""):
        return "Interface names are 1–15 letters, digits or _=+.- (e.g. wg0)."
    return None


def wg_genkey() -> tuple[str, str]:
    """(private, public) key pair from `wg`."""
    priv = subprocess.run(["wg", "genkey"], capture_output=True, text=True, check=True).stdout.strip()
    pub = subprocess.run(["wg", "pubkey"], input=priv + "\n", capture_output=True, text=True,
                         check=True).stdout.strip()
    return priv, pub


def wg_pubkey(priv: str) -> str:
    return subprocess.run(["wg", "pubkey"], input=priv.strip() + "\n", capture_output=True, text=True,
                          check=True).stdout.strip()


def wg_key_ok(key: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9+/]{42}[AEIMQUYcgkosw480]=", (key or "").strip()))


def wg_network(address: str) -> str:
    """'10.8.0.1/24' → '10.8.0.0/24' (the tunnel's network)."""
    first = address.split(",")[0].strip()
    return str(ipaddress.ip_interface(first).network)


def wg_lone_address(address: str) -> str:
    """Why an address can't stand for the tunnel's network ("" = it can): 10.8.0.2 or 10.8.0.2/32 is this computer alone,
    and a tunnel that carries only that comes up and reaches nothing."""
    ip = ipaddress.ip_interface(address.split(",")[0].strip())
    if ip.network.prefixlen < ip.max_prefixlen:
        return ""
    return (f"{ip.ip} without the size of the tunnel's network is only this computer itself. Add the size — "
            f"{ip.ip}/{24 if ip.version == 4 else 64} is the usual one (the server's admin knows).")


def wg_next_address(t: dict) -> str:
    net = ipaddress.ip_interface(t["address"].split(",")[0].strip()).network
    used = {str(ipaddress.ip_interface(t["address"].split(",")[0].strip()).ip)}
    for pr in t.get("peers", []):
        for a in pr.get("allowed_ips", "").split(","):
            a = a.strip()
            if a:
                try:
                    used.add(str(ipaddress.ip_interface(a).ip))
                except ValueError:
                    pass
    for host in net.hosts():
        if str(host) not in used:
            return f"{host}/{host.max_prefixlen}"
    return ""


def resolve_targets(text: str) -> tuple[list[str], str]:
    """'192.168.1.0/24, 10.0.0.5, example.com' → networks (hostnames resolved now, to /32 or /128)."""
    out: list[str] = []
    for tok in re.split(r"[,\s]+", (text or "").strip()):
        if not tok:
            continue
        try:
            out.append(str(ipaddress.ip_network(tok, strict=False)))
            continue
        except ValueError:
            pass
        if not re.fullmatch(r"[A-Za-z0-9.-]+", tok):
            return [], f"'{tok}' isn't an IP, network or host name."
        try:
            infos = socket.getaddrinfo(tok, None)
        except OSError:
            return [], f"Couldn't resolve '{tok}'."
        for fam, *_rest, sa in infos:
            ip = sa[0]
            out.append(f"{ip}/32" if fam == socket.AF_INET else f"{ip}/128")
    return list(dict.fromkeys(out)), ""


_NOT_LAN_PREFIXES = ("lo", "wg", "docker", "br-", "virbr", "veth", "vnet", "lxc", "tun", "tap", "zt")


def tunnel_ifaces() -> set[str]:
    """Network interfaces that are tunnels by what they are, not only by name: an imported one is called after its file."""
    tunnels = set()
    for kind in ("wireguard", "tun", "ovpn", "ovpn-dco"):      # (ovpn: OpenVPN's, done by the kernel)
        rc2, links = _run_quiet(["ip", "-j", "link", "show", "type", kind], timeout=10)
        with contextlib.suppress(ValueError, TypeError, AttributeError):
            tunnels |= {x.get("ifname", "") for x in json.loads(links or "[]")} if rc2 == 0 else set()
    return tunnels


def is_lan_iface(dev: str, tunnels: set[str]) -> bool:
    """A real network of this computer — not a tunnel, a container's or a VM's bridge, or loopback."""
    return bool(dev) and dev not in tunnels and not dev.startswith(_NOT_LAN_PREFIXES)


def local_lan_networks() -> list[str]:
    """Directly attached IPv4 networks (not tunnels, containers or VM bridges)."""
    rc, out = _run_quiet(["ip", "-4", "-j", "route", "show", "scope", "link"], timeout=10)
    nets = []
    # (tunnels by what they are: their own networks counted as this computer's LAN were kept OUT of it, and after
    # "Everything" nearly the whole internet was)
    tunnels = tunnel_ifaces()
    try:
        for r in json.loads(out) if rc == 0 else []:
            dev = r.get("dev", "")
            dst = r.get("dst", "")
            if "/" in dst and is_lan_iface(dev, tunnels):
                nets.append(str(ipaddress.ip_network(dst, strict=False)))
    except (ValueError, TypeError):
        pass
    return list(dict.fromkeys(nets))


def nat_iface_choices(keep: str = "") -> list[tuple[str, str]]:
    """The interfaces NAT can send a tunnel's traffic out of, for a list to pick from (owner, 2026-12-21: a typed name
    that doesn't exist — br0 for bridge0 — left NAT doing nothing, without a word). The one this computer reaches the
    internet through comes first; `keep` (the one saved) is always offered. Each says its addresses."""
    default, tunnels = default_route_iface(), tunnel_ifaces()
    addrs: dict[str, list[str]] = {}
    rc, out = _run_quiet(["ip", "-4", "-j", "addr", "show"], timeout=10)
    with contextlib.suppress(ValueError, TypeError, AttributeError):
        for x in json.loads(out or "[]") if rc == 0 else []:
            addrs[x.get("ifname", "")] = [f"{a.get('local')}/{a.get('prefixlen')}" for a in x.get("addr_info") or []
                                          if a.get("local")]
    rc, links = _run_quiet(["ip", "-j", "link", "show"], timeout=10)
    names: list[str] = []
    with contextlib.suppress(ValueError, TypeError, AttributeError):
        names = sorted({x.get("ifname", "") for x in json.loads(links or "[]")} - {""}) if rc == 0 else []
    names = names or sorted(addrs)
    names = [n for n in names if n in (default, keep) or is_lan_iface(n, tunnels)]
    names.sort(key=lambda n: (n != default, n))
    out_list = []
    for n in names:
        a = ", ".join(addrs.get(n) or []) or "no IPv4 address"
        out_list.append((f"{n} — {a}" + (" (this computer's way to the internet)" if n == default else ""), n))
    return out_list


def nat_iface_problem(name: str) -> str | None:
    """Why NAT can't use this interface name, or None."""
    if wg_iface_problem(name):
        return "That isn't an interface name (letters, digits or _=+.-, up to 15)."
    if not wg_iface_up(name):      # (any interface that exists, up or not)
        return f"There's no network interface called {name} on this computer (`ip -br link` lists them)."
    return None


def default_route_iface() -> str:
    rc, out = _run_quiet(["ip", "-4", "-j", "route", "show", "default"], timeout=10)
    try:
        routes = json.loads(out) if rc == 0 else []
        return routes[0].get("dev", "") if routes else ""
    except (ValueError, IndexError, AttributeError):
        return ""


def exclude_networks(base: str, holes: list[str]) -> list[str]:
    """base minus the holes, as a minimal list of networks (for 'everything except my LAN')."""
    nets = [ipaddress.ip_network(base)]
    for h in holes:
        hn = ipaddress.ip_network(h, strict=False)
        nxt = []
        for n in nets:
            if n.version == hn.version and hn.subnet_of(n):
                nxt.extend(n.address_exclude(hn))
            elif n.version == hn.version and n.subnet_of(hn):
                continue
            else:
                nxt.append(n)
        nets = nxt
    return [str(n) for n in sorted(nets, key=lambda n: (n.version, n.network_address))]


def wg_ssh_client() -> str:
    """The address the SSH session you're using comes from ("" when you're not on SSH)."""
    c = (os.environ.get("SSH_CONNECTION") or "").split(" ")[0].split("%")[0]
    try:
        return str(ipaddress.ip_address(c))
    except ValueError:
        return ""


def wg_via_tunnel(client: str, t: dict) -> bool:
    """Does this SSH session come in through the tunnel itself (from the tunnel's network or a network one of its
    peers stands for)? Then 'Everything' keeps it — and keeping it 'direct' would cut it off."""
    try:
        ip = ipaddress.ip_address(client)
    except ValueError:
        return False
    # (the tunnel's own network and the networks you listed for it — never the computed 'everything except …'
    # ranges, which cover nearly every address)
    nets = [wg_network(t.get("address", ""))] if t.get("address") else []
    nets += list((t.get("routing") or {}).get("nets") or [])
    for n in nets:
        try:
            net = ipaddress.ip_network(n, strict=False)
        except ValueError:
            continue
        if net.prefixlen > 0 and ip in net:
            return True
    return False


def _wg_nets(text: str) -> list:
    out = []
    for x in (text or "").split(","):
        with contextlib.suppress(ValueError):
            if x.strip():
                out.append(ipaddress.ip_network(x.strip(), strict=False))
    return out


def wg_sends_all(allowed: str) -> bool:
    """All IPv4 traffic? Written as 0.0.0.0/0, or in halves (0.0.0.0/1, 128.0.0.0/1: many providers do)."""
    return any(n.prefixlen == 0 for n in ipaddress.collapse_addresses([x for x in _wg_nets(allowed) if x.version == 4]))


def wg_covers(allowed: str, client: str) -> bool:
    try:
        ip = ipaddress.ip_address(client)
    except ValueError:
        return False
    return any(ip in n for n in _wg_nets(allowed))


def wg_ssh_cut_off(routing: dict, client: str, t: dict | None = None) -> bool:
    """Would this routing cut your SSH session off? Its replies go into the tunnel though it didn't come through it
    ('Everything', or a listed network your computer is in), or it came through the tunnel and its network isn't in there
    any more."""
    if not client:
        return False
    via = bool(t) and wg_via_tunnel(client, t)
    own = wg_network(t["address"]) if t and t.get("address") else ""
    if routing.get("users"):       # (only their traffic: the networks listed aren't sent through it for anyone else)
        return via and not wg_covers(own, client)
    if routing.get("mode") != "full":
        return wg_covers(", ".join([own] + [str(n) for n in routing.get("nets") or []]), client) != via
    if via:
        return False
    if ipaddress.ip_address(client).version == 6:
        return True   # (IPv6 'everything' has no exclusion list here)
    return not wg_covers(", ".join(str(n) for n in routing.get("exclude") or []), client)


def wg_allowed_ips(routing: dict, tunnel_net: str) -> str:
    """AllowedIPs for the client side: what goes through the tunnel."""
    mode = routing.get("mode", "tunnel")
    if mode == "full":
        v4 = exclude_networks("0.0.0.0/0", routing.get("exclude", [])) if routing.get("exclude") else ["0.0.0.0/0"]
        return ", ".join(v4 + ["::/0"])
    nets = [tunnel_net] + list(routing.get("nets", []))
    return ", ".join(dict.fromkeys(nets))


def wg_gateway_peer(t: dict) -> dict:
    """The peer "Everything" goes to: the one all traffic goes to now (also written as "all but my network"), else the first one.
    {} = no peers."""
    def share(p: dict) -> float:
        v4 = ipaddress.collapse_addresses([x for x in _wg_nets(p.get("allowed_ips", "")) if x.version == 4])
        return sum(x.num_addresses for x in v4) / 2 ** 32 + 0.6 * ("::/0" in p.get("allowed_ips", ""))
    peers = t.get("peers") or []
    big = max(peers, key=share, default={})      # (the first of equals)
    if big and share(big) > 0.5:
        return big
    was = (t.get("routing") or {}).get("gateway")      # (which one it was, before "only the tunnel's own network")
    return next((p for p in peers if was and p.get("public_key") == was), peers[0] if peers else {})


def wg_endpoint_ips(peers: list[dict]) -> tuple[list[str], str]:
    """The IPv4 addresses of the peers' own servers, which must stay out of the tunnel; and a name that can't be looked up (the
    others' addresses are there all the same)."""
    out: list[str] = []
    lost = ""
    for p in peers:
        host = str(p.get("endpoint") or "").rsplit(":", 1)[0].strip("[]")
        ips, _err = resolve_targets(host)
        if host and not ips:
            lost = lost or host
        out += [x for x in ips if ":" not in x and x not in out]
    return out, lost


def wg_route_peers(t: dict, routing: dict) -> None:
    """Write every peer's AllowedIPs for a routing mode: the gateway gets what the mode says, the others keep their own networks and
    nothing more (a second "0.0.0.0/0" sent everything there, whatever the page said)."""
    gw = wg_gateway_peer(t)
    theirs = []
    for p in t.get("peers") or []:
        if p is not gw:
            nets = [n for n in _wg_nets(p.get("allowed_ips", "")) if n.prefixlen >= 8]      # (nobody's own network is larger)
            p["allowed_ips"] = ", ".join(str(n) for n in nets)
            theirs += nets
    if not gw:
        return
    if routing.get("mode") == "full" and routing.get("exclude"):
        # (cut in pieces, "everything" would beat the others' networks)
        routing = {**routing, "exclude": [*routing["exclude"], *(str(n) for n in theirs if n.version == 4)]}
    mine = [n for n in _wg_nets(wg_allowed_ips(routing, wg_network(t["address"])))
            if not any(n.version == o.version and n.subnet_of(o) for o in theirs)]      # (two peers with one network: the last gets it)
    gw["allowed_ips"] = ", ".join(str(n) for n in mine)


def wg_user_rules(t: dict) -> tuple[list[str], list[str]]:
    """PostUp / PostDown lines that send only some Linux users' traffic through the tunnel (policy routing by
    UID). Table = off stops wg-quick adding routes for everyone."""
    import pwd
    r = t.get("routing") or {}
    users = r.get("users") or []
    if not users:
        return [], []
    table = WG_TABLE_BASE + 100 + (t.get("table_offset") or 0)
    dests = ["default"] if r.get("mode") == "full" else ([wg_network(t["address"])] + list(r.get("nets", [])))
    up, down = [], []
    for d in dests:
        six = ":" in d
        ip = "ip -6" if six else "ip -4"
        up.append(f"{ip} route replace {d} dev %i table {table}")
    if r.get("mode") == "full":
        up.append(f"ip -6 route replace default dev %i table {table}")
        for n in r.get("exclude") or []:      # ("keep my local network direct": for these users too. throw = look in the normal table)
            up.append(f"ip {'-6' if ':' in str(n) else '-4'} route replace throw {n} table {table}")
    if r.get("killswitch"):
        # (only what goes through the tunnel: "unreachable default" with "only these networks" blocked all their other traffic)
        for d in (["default", "::/0"] if r.get("mode") == "full" else dests):
            up.append(f"ip {'-6' if ':' in d else '-4'} route replace unreachable {'default' if d == '::/0' else d} metric 4096 table {table}")
    for i, u in enumerate(users):
        try:
            uid = pwd.getpwnam(u).pw_uid
        except KeyError:
            continue
        prio = 10000 + (t.get("table_offset") or 0) * 50 + i
        for fam in ("-4", "-6"):
            up.append(f"ip {fam} rule del priority {prio} 2>/dev/null || true; ip {fam} rule add uidrange {uid}-{uid} "
                      f"lookup {table} priority {prio}")
            if not r.get("killswitch"):
                down.append(f"ip {fam} rule del priority {prio} 2>/dev/null || true")
    # (answers for these users come in here while everybody else's way is another one: with a strict check they were dropped)
    up.append("sysctl -q -w net.ipv4.conf.%i.rp_filter=2 2>/dev/null || true")
    for fam in ("-4", "-6"):
        if not r.get("killswitch"):
            down.append(f"ip {fam} route flush table {table} 2>/dev/null || true")
    # IPv6 may be disabled: its rules must not stop the tunnel from coming up
    up = [x + " 2>/dev/null || true" if x.startswith("ip -6") else x for x in up]
    return up, down


def wg_nat_rules(t: dict) -> tuple[list[str], list[str]]:
    if t.get("role") != "server" or not t.get("nat") or not t.get("wan"):
        return [], []
    net, wan = wg_network(t["address"]), t["wan"]
    rules = [f"-t nat -A POSTROUTING -s {net} -o {wan} -j MASQUERADE", "-A FORWARD -i %i -j ACCEPT",
             "-A FORWARD -o %i -j ACCEPT"]
    up = ["sysctl -q -w net.ipv4.ip_forward=1"] + [f"iptables {x}" for x in rules]
    down = [f"iptables {x.replace(' -A ', ' -D ', 1) if x.startswith('-t') else x.replace('-A ', '-D ', 1)}"
            for x in rules]
    return up, down


def wg_device_ips(t: dict, allowed: str) -> str:
    """One device's addresses as written to a config. An IPv6 device got "/32" (its whole network: the last device added took
    everyone's traffic) from earlier versions: put right where it's an address of the tunnel itself. A /32 network behind a
    device stays, also when it was typed with a host part (2001:db8::1/32)."""
    out, own = [], []
    for a in str(t.get("address", "")).split(","):
        with contextlib.suppress(ValueError):
            own.append(ipaddress.ip_interface(a.strip()).network)
    for a in (x.strip() for x in allowed.split(",")):
        with contextlib.suppress(ValueError):
            i = ipaddress.ip_interface(a)
            if i.version == 6 and i.network.prefixlen == 32 and i.ip != i.network.network_address and \
                    any(i.ip in n for n in own):
                a = f"{i.ip}/128"
        out.append(a)
    return ", ".join(out)


def wg_render_conf(t: dict) -> str:
    """The local /etc/wireguard/<name>.conf. The private key lives in <name>.key next to it (root only) and is
    loaded by PostUp, so the config can be regenerated without ever reading the key back."""
    name = t["name"]
    lines = [f"# backupmanager WireGuard tunnel '{name}' ({t.get('role', 'client')}) — regenerated by backupmanager;",
             "# edit it there (manual edits here are overwritten).", "[Interface]", f"Address = {t['address']}"]
    if t.get("listen_port"):
        lines.append(f"ListenPort = {t['listen_port']}")
    if t.get("dns") and t.get("role") != "server":
        lines.append(f"DNS = {t['dns']}")
    if t.get("mtu"):
        lines.append(f"MTU = {t['mtu']}")
    uup, udown = wg_user_rules(t)
    nup, ndown = wg_nat_rules(t)
    extra = [(k, v) for k, v in t.get("extra_iface", [])]
    if uup:
        lines.append("Table = off")
        extra = [(k, v) for k, v in extra if k != "Table"]
    lines += [f"{k} = {v}" for k, v in extra if k in ("Table", "FwMark")]
    lines += [f"PreUp = {v}" for k, v in extra if k == "PreUp"]
    lines.append(f"PostUp = wg set %i private-key {WG_DIR / (name + '.key')}")
    lines += [f"PostUp = wg set %i peer {pr['public_key']} preshared-key {pr['psk_file']}"
              for pr in t.get("peers", []) if pr.get("psk_file")]
    lines += [f"PostUp = {x}" for x in uup + nup]
    lines += [f"PostUp = {v}" for k, v in extra if k == "PostUp"]
    lines += [f"PreDown = {v}" for k, v in extra if k == "PreDown"]
    lines += [f"PostDown = {x}" for x in udown + ndown]
    lines += [f"PostDown = {v}" for k, v in extra if k == "PostDown"]
    for pr in t.get("peers", []):
        lines += ["", f"# {pr.get('name', 'peer')}", "[Peer]", f"PublicKey = {pr['public_key']}"]
        if pr.get("allowed_ips"):
            lines.append(f"AllowedIPs = {wg_device_ips(t, pr['allowed_ips']) if t.get('role') == 'server' else pr['allowed_ips']}")
        if pr.get("endpoint"):
            lines.append(f"Endpoint = {pr['endpoint']}")
        if pr.get("keepalive"):
            lines.append(f"PersistentKeepalive = {pr['keepalive']}")
    return "\n".join(lines) + "\n"


def wg_conf_lines(text: str):
    """A wg-quick config line by line, as wg-quick reads it, what's behind a # cut off first ("[Peer] # laptop" is a section: it wasn't
    seen as one, and that device's key replaced the one before it) → (kind, key, value, comment); kind: "[interface]", "[peer]", "set"
    or "note" (only a comment)."""
    for raw in text.splitlines():
        line, _, com = raw.partition("#")
        line, com = line.strip(), com.strip("#; \t")
        if not line or line.startswith(";"):
            if raw.strip():
                yield "note", "", "", com or line.strip("; ")
        elif line.lower() in ("[interface]", "[peer]"):
            yield line.lower(), "", "", com
        elif "=" in line:
            k, v = line.split("=", 1)
            yield "set", k.strip(), v.strip(), com


def wg_peers_problem(text: str, new: dict) -> str:
    """Why a config can't be rewritten without losing a device ("" = it can)."""
    keys: list[int] = []
    for kind, k, _v, _com in wg_conf_lines(text):
        if kind == "[peer]":
            keys.append(0)
        elif kind == "set" and keys and k.lower() == "publickey":
            keys[-1] += 1
    if any(n != 1 for n in keys):
        return "one of its [Peer] sections has no PublicKey, or more than one"
    there = len(re.findall(r"(?mi)^\s*\[peer\]", text))
    if there != len(new["peers"]):
        return f"it has {there} [Peer] sections, and {len(new['peers'])} of them could be read"
    return ""


def wg_takeover_plan(text: str) -> tuple[dict, str, dict, list[str], list[str]]:
    """Read a hand-made wg-quick config for taking it over: (tunnel fields, private key, {peer public key: preshared
    key}, what's kept, what can't be kept)."""
    t: dict = {"peers": [], "extra_iface": []}
    priv, psks, kept, dropped = "", {}, [], []
    cur = None
    addrs, dns = [], []
    note = ""
    for kind, k, v, com in wg_conf_lines(text):
        if kind == "note":
            note = com[:40]     # a comment right above [Peer] is usually its name
            continue
        if kind == "[interface]":
            cur = t
            continue
        if kind == "[peer]":
            name = com[:40] or note
            cur = {"name": name} if name else {}
            t["peers"].append(cur)
            note = ""
            continue
        if cur is not None and cur is not t and not cur.get("name") and note:
            cur["name"] = note
        note = ""
        if cur is None:
            continue
        kl = k.lower()
        if cur is t:
            if kl == "privatekey":
                priv = v
            elif kl == "address":
                addrs += [a.strip() for a in v.split(",") if a.strip()]
            elif kl == "dns":
                dns += [a.strip() for a in v.split(",") if a.strip()]
            elif kl == "listenport":
                t["listen_port"] = v
            elif kl == "mtu":
                t["mtu"] = v
            elif kl in ("preup", "postup", "predown", "postdown", "table", "fwmark"):
                canon = {"preup": "PreUp", "postup": "PostUp", "predown": "PreDown", "postdown": "PostDown",
                         "table": "Table", "fwmark": "FwMark"}[kl]
                t["extra_iface"].append((canon, v))
                kept.append(f"{canon} = {v[:70]}")
            elif kl == "saveconfig":
                if v.lower() == "true":
                    dropped.append("SaveConfig = true (it would overwrite the managed config when the tunnel stops)")
            else:
                dropped.append("[Interface] " + wg_left_out(f"{k} = {v}"))
        else:
            if kl == "publickey":
                cur["public_key"] = v
            elif kl == "allowedips":
                cur["allowed_ips"] = ", ".join(a.strip() for a in ([cur["allowed_ips"]] if cur.get("allowed_ips")
                                                                     else []) + v.split(",") if a.strip())
            elif kl == "endpoint":
                cur["endpoint"] = v
            elif kl == "persistentkeepalive":
                cur["keepalive"] = v
            elif kl == "presharedkey":
                cur["_psk"] = v
            else:
                dropped.append("[Peer] " + wg_left_out(f"{k} = {v}"))
    t["address"] = ", ".join(addrs)
    if dns:
        t["dns"] = ", ".join(dns)
    for i, pr in enumerate(t["peers"]):
        pr.setdefault("name", f"peer{i + 1}")
        if pr.get("_psk") and pr.get("public_key"):
            psks[pr["public_key"]] = pr.pop("_psk")
        pr.pop("_psk", None)
    t["peers"] = [pr for pr in t["peers"] if pr.get("public_key")]
    if psks:
        kept.append(f"{len(psks)} preshared key(s) — moved to root-only files next to the config")
    t["role"] = "server" if t.get("listen_port") and not all(pr.get("endpoint") for pr in t["peers"]) else "client"
    full = any("0.0.0.0/0" in pr.get("allowed_ips", "") for pr in t["peers"])
    t["routing"] = {"mode": "full" if full else "imported"} if t["role"] == "client" else {}
    return t, priv, psks, kept, dropped


def wg_client_conf(t: dict, peer: dict, peer_priv: str, endpoint: str, routing: dict) -> str:
    """Config for a device that connects to server tunnel t."""
    lines = ["[Interface]", f"# {peer.get('name', 'peer')} → {t['name']} (made by backupmanager)",
             f"PrivateKey = {peer_priv}",
             f"Address = {peer['allowed_ips'].split(',')[0].split('/')[0].strip()}/"
             f"{ipaddress.ip_interface(t['address'].split(',')[0].strip()).network.prefixlen}"]
    if routing.get("dns"):
        lines.append(f"DNS = {routing['dns']}")
    lines += ["", "[Peer]", f"# {t['name']} server", f"PublicKey = {t['public_key']}",
              f"AllowedIPs = {wg_allowed_ips(routing, wg_network(t['address']))}",
              f"Endpoint = {endpoint}", "PersistentKeepalive = 25"]
    return "\n".join(lines) + "\n"


def wg_join(have: str, more: str) -> str:
    """A setting that may stand on several lines: all of them, in one."""
    return ", ".join(x.strip() for x in f"{have},{more}".split(",") if x.strip())


def wg_left_out(line: str) -> str:
    """A line that isn't taken over, as shown on the screen: never a key that stands in the wrong place."""
    k = line.split("=", 1)[0].strip()
    return f"{k} = (a key, not shown)" if k.lower().endswith("key") else line[:90]


def parse_wg_conf(text: str) -> tuple[dict, str]:
    """A wg-quick config (e.g. from a VPN provider) → interface dict + peers, plus the private key.
    iface["left_out"]: the lines that aren't taken over — to be said (a provider's kill switch is in PostUp)."""
    iface: dict = {"peers": [], "left_out": []}
    cur = None
    priv = ""
    for kind, k, v, _com in wg_conf_lines(text):
        if kind == "[interface]":
            cur = iface
            continue
        if kind == "[peer]":
            cur = {}
            iface["peers"].append(cur)
            continue
        if kind != "set" or cur is None:
            continue
        line = f"{k} = {v}"
        k = k.lower()
        if cur is iface:
            if k == "privatekey":
                priv = v
            elif k in ("address", "dns"):      # (may stand on several lines: the last one alone left IPv4 outside the tunnel)
                iface[k] = wg_join(iface.get(k, ""), v)
            elif k == "mtu":
                iface[k] = v
            elif not (k == "saveconfig" and v.lower() != "true") and not (k == "table" and v.lower() == "auto"):
                iface["left_out"].append(wg_left_out(line))
        else:
            if k == "publickey":
                cur["public_key"] = v
            elif k == "allowedips":
                cur["allowed_ips"] = wg_join(cur.get("allowed_ips", ""), v)
            elif k == "endpoint":
                cur["endpoint"] = v
            elif k == "persistentkeepalive":
                cur["keepalive"] = v
            elif k == "presharedkey":
                return {}, "This config uses a PresharedKey, which the guided setup doesn't support yet — " \
                           "copy it to /etc/wireguard yourself."
            else:
                iface["left_out"].append(wg_left_out(line))
    if not priv or not iface.get("address") or not iface["peers"]:
        return {}, "That doesn't look like a WireGuard client config (needs [Interface] with PrivateKey and " \
                   "Address, and at least one [Peer])."
    return iface, priv


# --- a device's config locked with a password, to send by email (owner, 2026-12-22) ---
# 256 everyday words (8 bits each): easy to read out on the phone and to type.
WG_LOCK_WORDS = tuple((
    'apple arrow baker bamboo banjo barrel basket beach beaver bell bench berry bike bird blanket block boat '
    'bottle bowl box bread brick bridge brush bucket bunny butter button cabin cactus cake camel camera candle '
    'canoe carpet carrot castle cat cello chair chalk cherry chess chicken circle clock cloud clover coat cobra '
    'coconut coffee comet cookie copper corn cotton cow crab crayon cricket crown cup curtain daisy desk diamond '
    'dinner doctor dog dolphin donkey door dragon drum duck eagle earth egg elbow engine fabric falcon farm '
    'feather fence field finger fire fish flag flute forest fork fossil fox frog garden ginger giraffe glass glove '
    'goat gold grape grass guitar hammer harbor hat hawk helmet hill honey horse house iron island jacket jam '
    'jelly jungle kettle key kitten ladder lake lamp lemon letter lily lion lizard lobster magnet mango maple '
    'marble meadow melon mirror monkey moon moose motor mountain mouse muffin music needle nest noodle oak ocean '
    'olive onion orange otter owl paddle panda paper parrot peach peanut pencil penguin pepper piano pickle pigeon '
    'pillow pine pirate planet plum pocket pony potato pumpkin puppy rabbit radio rainbow river robin robot rocket '
    'rose ruby saddle salmon sand scarf school shadow sheep shell ship shoe silver sister skate sled snail snow '
    'soap sock sofa spider spoon squash star station stone storm sugar summer sun swan table tiger toast tomato '
    'tractor train tree truck tulip turtle umbrella valley velvet violin wagon walnut water whale wheel window '
    'winter wolf wood yellow zebra acorn badger cereal dentist fiddle hippo kayak lantern tunnel walrus'
).split())
# (gpg's slowest password stretching: each guess at a stolen file costs far more)
WG_LOCK_S2K = ["--s2k-mode", "3", "--s2k-digest-algo", "SHA512", "--s2k-count", "65011712"]


def wg_lock_words(n: int = 7) -> str:
    """A new password of n random words (7 → 56 bits, stretched by gpg)."""
    return " ".join(secrets.choice(WG_LOCK_WORDS) for _ in range(n))


def wg_lock_conf(src, dest, password: str) -> tuple[bool, str]:
    """Write a password-locked copy of a device's config (gpg, AES-256) to dest; only you can read it. The password
    goes to gpg on its input, never on a command line. (ok, why not)."""
    dest = Path(os.path.expanduser(str(dest)))
    ok, err = _gpg_run(["--symmetric", "--cipher-algo", "AES256", *WG_LOCK_S2K, "-o", str(dest), str(src)], password)
    if not ok:
        with contextlib.suppress(OSError):
            dest.unlink()
        return False, err
    with contextlib.suppress(OSError):
        os.chmod(dest, 0o600)
    return True, ""


def wg_conf_locked(path) -> bool:
    return str(path).strip().lower().endswith(".gpg")


def wg_import_name(f) -> str:
    """The interface name an imported file gets: its name without the last ending, and a locked file's .gpg (at most 15 letters)."""
    f = Path(str(f))
    if wg_conf_locked(f):
        f = f.with_suffix("")
    return re.sub(r"[^A-Za-z0-9_=+.-]", "", f.stem)[:15]


def wg_read_conf_file(path: str, password: str = "") -> tuple[str, str]:
    """(the text of a WireGuard config someone chose, why it can't be read). A password-locked one (.gpg) is opened with
    password, into a folder only you can read next to your own device configs, and removed at once."""
    if not wg_conf_locked(path):
        return read_typed_file(path)
    look = path_look(path)
    if look != "file":
        return "", cant_look_text(path) if look == "?" else f"{path} isn't a file"
    if not password:
        return "", "That file is locked with a password: type the password you were given."
    if not gpg_binary():
        return "", "Opening a locked file needs gpg (package gnupg)."
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".bm-wg-open-", dir=CONFIG_DIR) as d:
        out = Path(d) / "device.conf"
        ok, err = _gpg_run(["--decrypt", "-o", str(out), os.path.expanduser(str(path))], password)
        if not ok:
            return "", ("Wrong password (or the file was damaged on the way)." if re.search(r"(?i)bad session key|bad passphrase|decryption failed", err)
                        else f"The locked file couldn't be opened: {err}")
        return out.read_text(errors="replace"), ""


# --- WireGuard tunnels set up outside this tool (wg-quick configs, NetworkManager, running interfaces) ---
def wg_find_existing(known: set[str]) -> list[dict]:
    """Tunnels on this computer that aren't in the list yet. Works without root (a cached sudo adds the
    /etc/wireguard files that aren't running or enabled)."""
    found: dict[str, dict] = {}

    def add(name: str, **kw) -> None:
        if not name or name in known or not re.fullmatch(r"[\w .:@=+-]{1,60}", name):
            return
        found.setdefault(name, {"name": name, "source": "wg-quick", "running": False, "boot": "no",
                                "address": ""}).update({k: v for k, v in kw.items() if v})
    # running interfaces
    try:
        links = json.loads(_quiet_out(["ip", "-j", "link", "show", "type", "wireguard"]) or "[]")
    except ValueError:
        links = []
    for l in links:
        add(l.get("ifname", ""), running=True)
    seen_only = set(found)      # (known only as a running interface, so far: no service, no config file)
    # wg-quick@ units (enabled or known to systemd)
    for line in _quiet_out(["systemctl", "list-unit-files", "wg-quick@*", "--no-legend", "--no-pager"]).splitlines():
        m = re.match(r"wg-quick@(.+?)\.service\s+(\S+)", line.strip())
        if m and m.group(1):
            seen_only.discard(m.group(1))
            add(m.group(1), boot="yes" if m.group(2) == "enabled" else "no")
    for line in _quiet_out(["systemctl", "list-units", "wg-quick@*", "--all", "--no-legend", "--no-pager"]).splitlines():
        m = re.search(r"wg-quick@(.+?)\.service", line)
        if m:
            seen_only.discard(m.group(1))
            add(m.group(1))
    # /etc/wireguard/*.conf (the folder is usually root-only: readable directly, or with a cached sudo)
    names = []
    try:
        names = [f for f in os.listdir(WG_DIR)]
    except PermissionError:
        names = _quiet_out(["sudo", "-n", "ls", "-1", str(WG_DIR)]).split()
    except OSError:
        pass
    for f in names:
        if f.endswith(".conf"):
            seen_only.discard(f[:-5])
            add(f[:-5], conf=str(WG_DIR / f))
    # NetworkManager WireGuard connections
    for line in _quiet_out(["nmcli", "-t", "-f", "NAME,TYPE,DEVICE,AUTOCONNECT", "connection", "show"]).splitlines():
        parts = re.split(r"(?<!\\):", line)
        if len(parts) >= 2 and parts[1] == "wireguard":
            nm = parts[0].replace("\\:", ":")
            dev = parts[2] if len(parts) > 2 else ""
            if dev != nm and dev in seen_only:      # ("Office VPN" on wg0 is one tunnel, not a second one called wg0)
                found.pop(dev, None)
            add(nm, source="NetworkManager", running=bool(dev), device=dev,
                boot="yes" if len(parts) > 3 and parts[3] == "yes" else "no")
    for f in found.values():
        if f["source"] == "wg-quick" and not f.get("conf") and \
                os.path.exists(WG_DIR / f"{f['name']}.conf"):      # (Path.exists fails where it isn't allowed to look)
            f["conf"] = str(WG_DIR / f"{f['name']}.conf")
        try:
            a = json.loads(_quiet_out(["ip", "-j", "addr", "show", "dev", f.get("device") or f["name"]]) or "[]")
            f["address"] = ", ".join(f"{x['local']}/{x['prefixlen']}" for x in (a[0].get("addr_info") or [])) if a else ""
        except (ValueError, KeyError, IndexError):
            pass
        f["running"] = f["running"] or wg_iface_up(f.get("device") or f["name"])
    return sorted(found.values(), key=lambda f: f["name"])


def wg_parse_any(text: str) -> dict:
    """Lenient read of any wg-quick config (server or client, PresharedKeys, PostUp…) — for showing it, not
    rewriting it."""
    iface: dict = {"peers": []}
    cur = iface
    for kind, k, v, _com in wg_conf_lines(text):
        if kind == "[peer]":
            cur = {}
            iface["peers"].append(cur)
            continue
        if kind != "set":
            continue
        k = k.lower()
        if cur is iface:
            if k in ("address", "dns"):
                iface[k] = wg_join(iface.get(k, ""), v)
            elif k in ("listenport", "mtu"):
                iface[{"listenport": "listen_port"}.get(k, k)] = v
            elif k in ("postup", "preup"):
                iface["has_hooks"] = True
        else:
            key = {"publickey": "public_key", "allowedips": "allowed_ips", "endpoint": "endpoint",
                   "persistentkeepalive": "keepalive"}.get(k)
            if key:
                cur[key] = wg_join(cur.get(key, ""), v) if key == "allowed_ips" else v
            elif k == "presharedkey":
                cur["psk"] = True
    return iface


def wg_device(t: dict) -> str:
    """The network interface of a tunnel: its name — or what NetworkManager calls it ("Office VPN" is on wg0)."""
    if t.get("source") != "NetworkManager":
        return t["name"]
    return (_quiet_out(["nmcli", "-g", "connection.interface-name", "connection", "show", t["name"]]).strip()
            or t.get("device") or t["name"])


def wg_iface_up(name: str) -> bool:
    return Path(f"/sys/class/net/{name}").exists()


# $1 = the interface. wg-quick takes a tunnel's DNS server out of openresolv on the way down only when the config it reads then
# still has a DNS line (the name's prefix as wg-quick's resolvconf_iface_prefix makes it)
WG_DNS_GONE = r"""
command -v resolvconf >/dev/null 2>&1 || exit 0
P=$(sed -n 's/^\([A-Za-z0-9-]\{1,\}\)\*$/\1./p' /etc/resolvconf/interface-order 2>/dev/null | head -n 1)
resolvconf -d "$P$1" -f
"""


def apply_wg_tunnel(t: dict, priv: str = "") -> tuple[bool, str]:
    """Write /etc/wireguard/<name>.conf (+ .key when a new private key is given) and reload it if it's up.
    Needs cached sudo."""
    subprocess.run(["sudo", "-n", "install", "-d", "-m", "700", "-o", "root", "-g", "root", str(WG_DIR)],
                   capture_output=True)
    if priv:
        ok, err = _sudo_install_bytes((priv.strip() + "\n").encode(), WG_DIR / f"{t['name']}.key", 0o600)
        if not ok:
            return False, f"Couldn't write the key: {err}"
    conf = WG_DIR / f"{t['name']}.conf"
    had_dns = _run_quiet(["sudo", "-n", "grep", "-qiE", r"^[[:space:]]*DNS[[:space:]]*=", str(conf)], timeout=15)[0] == 0
    subprocess.run(["sudo", "-n", "sh", "-c", f"[ -f {shlex.quote(str(conf))} ] && cp -p {shlex.quote(str(conf))} "
                                              f"{shlex.quote(str(conf))}.bak-backupmanager; "
                                              # (and the very first one, which no later save replaces)
                                              f"[ -f {shlex.quote(str(conf))} ] && cp -pn {shlex.quote(str(conf))} "
                                              f"{shlex.quote(str(conf))}.first-backupmanager || true"],
                   capture_output=True)
    text = wg_render_conf(t)
    ok, err = _sudo_install_bytes(text.encode(), conf, 0o600)
    if not ok:
        return False, f"Couldn't write {conf}: {err}"
    notes = "".join("\n⚠️ " + n for n in wg_setup_notes(t))
    if wg_iface_up(t["name"]):
        unit = f"wg-quick@{t['name']}"
        if run_systemctl_system_active(unit):
            rc, out = _run_quiet(["sudo", "-n", "systemctl", "restart", unit], timeout=60)
        else:
            rc, out = _run_quiet(["sudo", "-n", "sh", "-c", f"wg-quick down {shlex.quote(t['name'])}; "
                                                            f"wg-quick up {shlex.quote(t['name'])}"], timeout=60)
        if had_dns and "\nDNS = " not in text:
            _run_quiet(["sudo", "-n", "sh", "-c", WG_DNS_GONE, "sh", t["name"]], timeout=20)
        if rc != 0:
            return False, f"Saved, but restarting the tunnel failed: {out.strip()[-300:]}{notes}"
        return True, f"Saved and restarted {t['name']}.{notes}"
    return True, f"Saved {conf}.{notes}"


def wg_setup_notes(t: dict) -> list[str]:
    """Things known to stop a tunnel from working, said when it's saved."""
    notes = []
    if t.get("dns") and t.get("role") != "server" and not shutil.which("resolvconf"):
        # (wg-quick sets DNS = … through a resolvconf command; without one the tunnel doesn't come up at all)
        notes.append("This tunnel sets DNS, which wg-quick does through a 'resolvconf' command — none is installed, "
                     "so the tunnel won't come up. Install one — Debian / Ubuntu: systemd-resolved (or openresolv); "
                     "Fedora: systemd-resolvconf; Arch: openresolv — or remove the DNS setting.")
    r = t.get("routing") or {}
    for pr in t.get("peers") or []:
        host = str(pr.get("endpoint") or "").rsplit(":", 1)[0].strip("[]")
        if not host:
            continue
        try:
            ipaddress.ip_address(host)
        except ValueError:
            if r.get("mode") == "full" and r.get("exclude"):
                notes.append(f"The server is named {host}, and its address was looked up once to keep it outside the "
                             "tunnel. If that name's address changes (a home connection's dynamic address), the tunnel "
                             "stops working until it's saved again — an IP address there avoids that.")
            break
    return notes


def wg_clear_user_rules(t: dict, then: dict | None = None) -> None:
    """The per-user rules and their table, gone (a kill switch leaves them in place on purpose when the tunnel stops). then: the
    tunnel as it'll be from here on: with a kill switch, its users are blocked by the same command, until the tunnel is up (it
    may be down: those users went out over the normal connection, and the page still said "kill switch")."""
    users = (t.get("routing") or {}).get("users") or []
    block = [x for x in wg_user_rules(then)[0] if "%i" not in x] if then and (then.get("routing") or {}).get("killswitch") else []
    if not users and not block:
        return
    base = 10000 + (t.get("table_offset") or 0) * 50
    table = WG_TABLE_BASE + 100 + (t.get("table_offset") or 0)
    cmds = [f"ip {f} rule del priority {base + i} 2>/dev/null" for i in range(len(users)) for f in ("-4", "-6")] + \
           [f"ip {f} route flush table {table} 2>/dev/null" for f in ("-4", "-6")]
    _run_quiet(["sudo", "-n", "sh", "-c", "; ".join(cmds + block) + "; true"], timeout=20)


def wg_apply_or_restore(t: dict, before: dict) -> tuple[bool, str]:
    """Apply t; when that fails, the settings from before again — on disk, in t, and the tunnel up if it was."""
    was_up = wg_iface_up(t["name"])
    ok, msg = apply_wg_tunnel(t)
    if ok:
        return True, msg
    if (t.get("routing") or {}) != (before.get("routing") or {}):
        wg_clear_user_rules(t, before)
    _ok, back = wg_restore_tunnel(before, was_up)
    t.clear()
    t.update(before)
    return False, f"{msg}\n\n{back[:1].upper() + back[1:]}."


def wg_restore_tunnel(before: dict, was_up: bool) -> tuple[bool, str]:
    """A change that failed: the old settings back on disk AND the tunnel up again if it was (a failed restart leaves
    it down — a server's devices, or an SSH session through it, would be cut off)."""
    apply_wg_tunnel(before)
    if not was_up or wg_iface_up(before["name"]):
        return True, "the previous settings are back"
    unit = f"wg-quick@{before['name']}"
    rc, out = (_run_quiet(["sudo", "-n", "systemctl", "restart", unit], timeout=60)
               if run_systemctl_system_enabled(unit) or run_systemctl_system_active(unit) else
               _run_quiet(["sudo", "-n", "wg-quick", "up", before["name"]], timeout=60))
    if rc == 0 and wg_iface_up(before["name"]):
        return True, "the previous settings are back and the tunnel is up again"
    return False, f"⚠️ the tunnel is DOWN and couldn't be started again: {out.strip()[-200:]}"


WG_REMOTE_INSTALL = r"""
S=; [ "$(id -u)" = 0 ] || S=sudo
IF="$1"; START="$2"; INSTALL="$3"; KEY="$4"
# (AGAIN: a tunnel that runs there already: 1 = restart it now with the new key, 0 = leave that computer as it is. Never a new
# config on disk with the old key running: it worked until the next restart, and then was cut off)
AGAIN="${5:-$START}"; UP=
[ ! -e "/sys/class/net/$IF" ] || UP=1
# (a network this computer is on itself is never sent through the tunnel: its own neighbours - and the WireGuard server, when it's
# one of them - would be out of reach, also after a restart)
if command -v ip >/dev/null 2>&1 && command -v python3 >/dev/null 2>&1; then
  # (not this tunnel's own network, nor another WireGuard one's, whatever they're called: on a second deploy the running tunnel is such
  # a route too, and its own network was taken out of its config)
  WGS=" $IF $(ip -o link show type wireguard 2>/dev/null | awk -F': ' '{print $2}' | tr '\n' ' ') "
  HERE=$(ip -o route show scope link 2>/dev/null | awk -v w="$WGS" '{d=""; for (i = 1; i < NF; i++) if ($i == "dev") d = $(i + 1)} d != "" && index(w, " " d " ") == 0 && d !~ /^(wg|docker|br-|veth|virbr)/ {print $1}')
  python3 - "$HOME/.bm-wg-$IF.conf" $HERE <<'PY' || true
import ipaddress as I, os, re, sys
f = sys.argv[1]; here = []
for x in sys.argv[2:]:
    try: here.append(I.ip_network(x, strict=False))
    except ValueError: pass
out, left, mine = [], [], []
for ln in open(f):
    m = re.match(r"\s*Address\s*=\s*(.*)", ln, re.I)
    if m:
        mine += [I.ip_interface(x.strip()).network for x in m.group(1).split(",") if x.strip()]
for ln in open(f):
    m = re.match(r"(\s*AllowedIPs\s*=\s*)(.*)", ln, re.I)
    if m:
        keep = []
        for a in [x.strip() for x in m.group(2).split(",") if x.strip()]:
            n = I.ip_network(a, strict=False)
            own = any(n.version == h.version and n.overlaps(h) for h in mine)
            if not own and n.prefixlen and any(n.version == h.version and n.overlaps(h) for h in here): left.append(a)
            else: keep.append(a)
        ln = m.group(1) + ", ".join(keep) + "\n"
    out.append(ln)
if left:
    t = f + ".new"
    with os.fdopen(os.open(t, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as fh: fh.writelines(out)
    os.replace(t, f)
    print("    Not sent through the tunnel (this computer is on it directly): " + ", ".join(left))
PY
fi
# (the device's private key in your home folder: gone whatever happens below — installed or not)
trap 'rm -f "$HOME/.bm-wg-$IF.conf"' EXIT
if [ -n "$UP" ] && [ "$AGAIN" != 1 ]; then
  echo "    Not now, as asked: the tunnel there goes on with its old key, and nothing was changed."
  exit 8
fi
if ! command -v wg-quick >/dev/null 2>&1; then
  if [ "$INSTALL" = 1 ]; then
    echo ">>> Installing wireguard-tools…"
    if command -v apt-get >/dev/null 2>&1; then $S apt-get install -y wireguard-tools
    elif command -v dnf >/dev/null 2>&1; then $S dnf install -y wireguard-tools
    elif command -v pacman >/dev/null 2>&1; then $S pacman -S --needed --noconfirm wireguard-tools
    elif command -v zypper >/dev/null 2>&1; then $S zypper install -y wireguard-tools
    elif command -v apk >/dev/null 2>&1; then $S apk add wireguard-tools
    else echo "!!! Unknown package manager — install wireguard-tools there yourself."; exit 3; fi
  else
    echo "!!! wireguard-tools isn't installed there (tick 'Install WireGuard if missing')."; exit 3
  fi
fi
$S install -d -m 700 /etc/wireguard || exit 4
BAK=
if $S test -f "/etc/wireguard/$IF.conf"; then
  # (ours = a device's config this very server made: that computer's own backupmanager may have made a server there, or another one
  # a config — replaced, its devices were cut off)
  SRV=$(sed -n 's/^ *PublicKey *= *//p' "$HOME/.bm-wg-$IF.conf" | head -n 1)
  if ! $S grep -qi "made by backupmanager" "/etc/wireguard/$IF.conf" || { [ -n "$SRV" ] && ! $S grep -qF -- "$SRV" "/etc/wireguard/$IF.conf"; }; then
    echo "!!! This computer has a WireGuard config of its own called $IF (/etc/wireguard/$IF.conf). Nothing was changed there: deploy again with another interface name."; exit 7
  fi
  # (a dated copy, never over an earlier one: the second deploy overwrote the only copy of the first)
  BAK="/etc/wireguard/$IF.conf.bak-$(date +%Y%m%d-%H%M%S)"
  $S cp -p "/etc/wireguard/$IF.conf" "$BAK" || exit 5
elif [ -n "$UP" ]; then
  echo "!!! A network interface called $IF runs there, and it isn't from /etc/wireguard (NetworkManager's?). Nothing was changed there: deploy again with another interface name."; exit 7
fi
# (whole and on the disk before it takes the old one's place: empty after a power cut, this computer couldn't be reached any more)
N="/etc/wireguard/$IF.conf.bm-new"
$S install -m 600 "$HOME/.bm-wg-$IF.conf" "$N" && { $S sync "$N" 2>/dev/null || sync; } && $S mv -f "$N" "/etc/wireguard/$IF.conf" || { $S rm -f "$N"; exit 5; }
rm -f "$HOME/.bm-wg-$IF.conf"
# (which key is in place now — its PUBLIC half, left there: asked for when this connection is lost, also at the very
# end — restarting the tunnel cuts an SSH that goes through it, while this script still runs to its last line)
printf '%s\n' "$KEY" > "$HOME/.bm-wg-$IF.installed"
echo "    Installed /etc/wireguard/$IF.conf"
again() {
  # (one started by hand isn't the service's: the service couldn't start beside it. Quiet, and in one go: this SSH may go through it)
  if [ -e "/sys/class/net/$IF" ] && ! systemctl is-active --quiet "wg-quick@$IF" 2>/dev/null; then
    $S sh -c 'trap "" HUP; wg-quick down "$1" >/dev/null 2>&1; systemctl restart "wg-quick@$1"' sh "$IF"
  else
    $S systemctl restart "wg-quick@$IF"
  fi
}
if [ "$START" = 1 ] || [ -n "$UP" ]; then
  trap '' HUP
  [ "$START" != 1 ] || $S systemctl enable "wg-quick@$IF" >/dev/null 2>&1
  $S sync /etc/wireguard /etc/systemd/system /etc/systemd/system/multi-user.target.wants 2>/dev/null || sync
  if ! again; then
    # (it ran before: its old config back, so both sides go on with the old key)
    if [ -n "$UP" ] && [ -n "$BAK" ] && $S cp -p "$BAK" "$N" && { $S sync "$N" 2>/dev/null || sync; } && $S mv -f "$N" "/etc/wireguard/$IF.conf" && again; then
      rm -f "$HOME/.bm-wg-$IF.installed"
      echo "!!! WireGuard didn't start with the new config. The old one is back, and the tunnel there runs with its old key."
      exit 9
    fi
    exit 6
  fi
  echo "    Started wg-quick@$IF$([ "$START" != 1 ] || echo ' (and enabled at boot)')"
  $S wg show "$IF" 2>/dev/null | head -n 12
fi
echo BM_WG_OK
"""
# After a deploy that wasn't confirmed: was the new config installed? (the copied config goes first: an install still
# waiting — at a password question — can't put it in place after this was asked)
WG_REMOTE_ASK = 'rm -f "$HOME/.bm-wg-%s.conf"; cat "$HOME/.bm-wg-%s.installed" 2>/dev/null; echo BM_WG_ASKED'


def wg_installed_answer(out: str, key: str) -> bool | None:
    """True: the host has this key's config in place; False: it answered, and it hasn't; None: no answer."""
    lines = out.split()
    return None if "BM_WG_ASKED" not in lines else key in lines


class _ModuleAppMethods:     # (methods of BackupManagerApp — copied onto it when the module loads)
    # ----- WireGuard -----
    def _wg_tunnels(self) -> list[dict]:
        return self.state.setdefault("wg_tunnels", [])

    def refresh_wg_page(self) -> None:
        try:
            t = self.query_one("#wg-table", DataTable)
            pt = self.query_one("#wg-peers-table", DataTable)
        except Exception:
            return
        t.clear()
        pt.clear()
        self.wg_peer_rows = []
        for tun in self._wg_tunnels():
            r = tun.get("routing") or {}
            if tun.get("role") == "server":
                route = "NAT to " + tun["wan"] if tun.get("nat") else "tunnel only"
                if tun.get("nat") and nat_iface_problem(tun.get("wan") or ""):   # (a name typed wrong: NAT does nothing)
                    route = f"⚠️ NAT to {tun.get('wan') or '?'}: no such interface here — fix it in ⚙ Settings"
                where = f"listens :{tun.get('listen_port')}"
            else:
                route = {"full": "everything", "split": "only some networks", "tunnel": "tunnel network",
                         "imported": "as imported"}.get(r.get("mode", ""), r.get("mode", "?"))
                if r.get("full_except_lan") and r.get("mode") == "full":
                    route += " except LAN"
                if r.get("users"):
                    route += f" · users: {', '.join(r['users'])}" + (" · kill switch" if r.get("killswitch") else "")
                where = ", ".join(p.get("endpoint", "") for p in tun.get("peers", []))[:40]
            boot = ({"yes": "yes", "no": "no"}.get(_quiet_out(["nmcli", "-g", "connection.autoconnect", "connection",
                                                               "show", tun["name"]]).strip(), "?")
                    if tun.get("source") == "NetworkManager" else run_systemctl_user_enabled_system(f"wg-quick@{tun['name']}"))
            t.add_row(tun["name"], tun.get("role", "client"), tun["address"], where, str(len(tun.get("peers", []))),
                      route, "● up" if wg_iface_up(wg_device(tun)) else "○ down", boot)
            for p in tun.get("peers", []):
                self.wg_peer_rows.append((tun, p))
                pt.add_row(tun["name"], p.get("name", ""), p.get("allowed_ips", ""), p.get("endpoint", ""),
                           p.get("public_key", "")[:12] + "…", p.get("deployed", ""))
        for f in getattr(self, "wg_found", []):
            t.add_row(f"🔍 {f['name']}", "found", f.get("address", ""), f"{f['source']} — not managed here", "?",
                      "—", "● up" if f.get("running") else "○ down", f.get("boot", "?"))
        if not self._wg_tunnels() and not getattr(self, "wg_found", []):
            t.add_row("No tunnels yet", "", "", "Press ➕ New Tunnel… or 📥 Import Config…", "", "", "", "")
        if not getattr(self, "_wg_scanning", False):
            self._wg_scanning = True
            self._wg_scan_worker()

    @work(thread=True, group="wg-scan")
    def _wg_scan_worker(self) -> None:
        try:
            found = wg_find_existing({t["name"] for t in self._wg_tunnels()} |
                                     set(self.state.get("wg_ignored", [])))
        except Exception:  # noqa: BLE001 — (only a look around: it must never end the app)
            debug_swallowed("looking for WireGuard tunnels")
            return
        finally:
            self._wg_scanning = False
        if found != getattr(self, "wg_found", []):
            self.wg_found = found
            self.call_from_thread(self._wg_found_changed)

    def _wg_found_changed(self) -> None:
        self._wg_scanning = True        # don't scan again for this redraw
        self.refresh_wg_page()
        self._wg_scanning = False
        n = len(self.wg_found)
        if n and self.current_view == "view-wg":
            self.set_status(f"🔍 Found {n} WireGuard tunnel(s) set up outside this tool — 🔍 Add Existing Tunnels… "
                            "to manage them here.")

    def _wg_find(self) -> None:
        if not self._prime_sudo():
            self._result("🔍 Existing tunnels", False, "Reading /etc/wireguard needs sudo.")
            return
        try:
            found = wg_find_existing({t["name"] for t in self._wg_tunnels()})
        except Exception as e:  # noqa: BLE001
            self._result("🔍 Existing tunnels", False, f"Couldn't look for them: {e}")
            return
        self.wg_found = [f for f in found if f["name"] not in self.state.get("wg_ignored", [])]
        if not found:
            self._result("🔍 Existing tunnels", True, "No WireGuard tunnels found outside this tool (looked at "
                         "/etc/wireguard, wg-quick services, NetworkManager and running interfaces).")
            self.refresh_wg_page()
            return
        items = [(f"{f['name']}  ({f['source']}, {'up' if f.get('running') else 'down'}"
                  f"{', starts at boot' if f.get('boot') == 'yes' else ''}{', ' + f['address'] if f.get('address') else ''})",
                  f["name"]) for f in found]

        def chosen(names: list[str] | None) -> None:
            if names is None:
                return
            added = []
            for f in found:
                if f["name"] not in names:
                    continue
                t = {"name": f["name"], "external": True, "source": f["source"], "conf_path": f.get("conf", ""),
                     "role": "client", "address": f.get("address", ""), "peers": []}
                if f.get("device"):
                    t["device"] = f["device"]
                if f.get("conf"):
                    text = _quiet_out(["sudo", "-n", "cat", f["conf"]])
                    c = wg_parse_any(text)
                    t["address"] = c.get("address") or t["address"]
                    t["listen_port"] = c.get("listen_port", "")
                    t["peers"] = [{"name": f"peer{i + 1}", **{k: v for k, v in p.items() if k != "psk"}}
                                  for i, p in enumerate(c["peers"])]
                    t["role"] = "server" if c.get("listen_port") and not all(p.get("endpoint") for p in c["peers"]) \
                        else "client"
                full = any("0.0.0.0/0" in p.get("allowed_ips", "") for p in t["peers"])
                t["routing"] = {"mode": "full" if full else "imported"}
                self._wg_tunnels().append(t)
                added.append(f["name"])
            ign = self.state.setdefault("wg_ignored", [])
            for f in found:     # the ones left unticked aren't suggested again
                if f["name"] not in names and f["name"] not in ign:
                    ign.append(f["name"])
            save_state(self.state)
            self.wg_found = []
            self.refresh_wg_page()
            if added:
                self._result("🔍 Existing tunnels", True, "Added: " + ", ".join(added) + "\n\nThey keep their own "
                             "config files — nothing was changed. ▶ Up, ⏹ Down, ⏯ Start at Boot, 📊 Status and 📄 Show "
                             "Config work on them. Peers and routing are edited in their own config "
                             "(or NetworkManager), so those buttons explain instead of rewriting it.")
        self.push_screen(JobChecklistModal("🔍 WireGuard tunnels found on this computer", items,
                                           {f["name"] for f in found},
                                           "Tick the ones to show and control here. Their config files aren't "
                                           "changed. Unticked ones won't be suggested again.",
                                           "✅ Add Selected", None), chosen)

    def _wg_selected(self, role: str | None = None, editing: bool = False) -> dict | None:
        rows = self._wg_tunnels()
        try:
            r = self.query_one("#wg-table", DataTable).cursor_row
        except Exception:
            r = None
        if r is not None and r >= len(rows) and r - len(rows) < len(getattr(self, "wg_found", [])):
            self.set_status("That tunnel isn't managed here yet — 🔍 Add Existing Tunnels… adds it.")
            return None
        tun = self._table_row("wg-table", rows)
        if not tun:
            self.set_status("Select a tunnel first.")
            return None
        if editing and tun.get("external"):
            where = ("NetworkManager (nm-connection-editor, or nmcli connection edit " + tun["name"] + ")"
                     if tun.get("source") == "NetworkManager" else (tun.get("conf_path") or f"/etc/wireguard/{tun['name']}.conf"))
            self._result(f"WireGuard {tun['name']}", False,
                         f"{tun['name']} was set up outside this tool, so its peers and routing live in {where}. "
                         "It isn't rewritten unless you ask: " + (
                             "NetworkManager tunnels stay with NetworkManager." if tun.get("source") == "NetworkManager"
                             else "🛠 Take Over Management… converts it (the original is kept as a backup) so peers, "
                                  "routing and deploying work here too.")
                         + "\n\n▶ Up, ⏹ Down, ⏯ Start at Boot, 📊 Status and 📄 Show Config work on it either way.")
            return None
        if role and tun.get("role", "client") != role:
            self.set_status(f"That needs a {role} tunnel — '{tun['name']}' is a {tun.get('role', 'client')}.")
            return None
        return tun

    def _wg_free_name(self) -> str:
        used = {t["name"] for t in self._wg_tunnels()}
        i = 0
        while f"wg{i}" in used or Path(f"/sys/class/net/wg{i}").exists():
            i += 1
        return f"wg{i}"

    def _wg_finish_new(self, t: dict, priv: str, start: bool, boot: bool, fw_steps: list[list[str]],
                       extra_msg: str = "") -> None:
        if not self._prime_sudo():
            return
        # (a config made by hand, just not up now: it was overwritten unsaid, and the next save took its only copy)
        for ext in ("conf", "key"):
            if _run_quiet(["sudo", "-n", "test", "-e", str(WG_DIR / f"{t['name']}.{ext}")], timeout=15)[0] == 0:
                self._result("🔒 WireGuard", False, f"{WG_DIR}/{t['name']}.{ext} exists already: a tunnel that isn't set up here, or "
                             "was. Nothing was changed. Choose another name, or bring it in with 🔍 Add Existing Tunnels.")
                return
        t["table_offset"] = max([x.get("table_offset", 0) for x in self._wg_tunnels()] + [0]) + 1
        ok, msg = apply_wg_tunnel(t, priv)
        if not ok:
            self._show_text("WireGuard tunnel not saved", msg)
            return
        self._wg_tunnels().append(t)
        save_state(self.state)
        notes = [msg]
        if fw_steps:
            self._run_terminal_steps(fw_steps, "Opening the WireGuard port in the firewall (you opted in).")
        if boot:
            rc, out = _run_quiet(["sudo", "-n", "systemctl", "enable", f"wg-quick@{t['name']}"], timeout=30)
            notes.append("Starts at boot." if rc == 0 else f"⚠️ Couldn't enable at boot: {out.strip()[-150:]}")
        if start:
            rc, out = _run_quiet(["sudo", "-n", "systemctl", "restart", f"wg-quick@{t['name']}"], timeout=60)
            notes.append("Tunnel is up." if rc == 0 else f"⚠️ Starting failed: {out.strip()[-300:]}")
        self.refresh_wg_page()
        self._show_text(f"WireGuard '{t['name']}'", "\n".join(notes + ([extra_msg] if extra_msg else [])))

    def _wg_fw_steps(self, fw: str, port: int) -> list[list[str]]:
        if fw == "firewalld":
            return [["sudo", "firewall-cmd", "--permanent", f"--add-port={port}/udp"],
                    ["sudo", "firewall-cmd", "--reload"]]
        if fw == "ufw":
            return ufw_open_steps([f"{port}/udp"], [""], ufw_read_rules() if self._prime_sudo() else None)
        return []

    def _wg_new(self) -> None:
        if not self.require_dep_ids(["wireguard", "iproute2", "sudo"], "WireGuard"):
            return
        fields = [{"kind": "select", "id": "role", "label": "What should this tunnel do?", "value": "client",
                   "options": [("🔌 Client — connect this computer to a WireGuard server / VPN", "client"),
                               ("🏠 Server — let my other devices connect to this computer", "server")]},
                  {"kind": "note", "value": "[dim]Have a .conf file from a VPN provider? Use 📥 Import Config… "
                                            "instead.[/dim]"}]
        self.push_screen(FormModal("➕ New WireGuard tunnel", fields, "Next ›", "primary"),
                         lambda v: (self._wg_new_server() if v["role"] == "server" else self._wg_new_client())
                         if v else None)

    def _wg_wan_fields(self, nat: bool, wan: str) -> list[dict]:
        """NAT and the interface it sends out of: picked from this computer's own (a typed name that didn't exist left NAT
        doing nothing); ✏️ for a name the list doesn't show."""
        choices = nat_iface_choices(keep=wan)
        known = {n for _l, n in choices}
        pick = wan if wan in known else (choices[0][1] if choices and not wan else "__other")
        return [
            {"kind": "checkbox", "id": "nat", "value": nat,
             "label": "Let devices reach my network and the internet through this computer — turns on IP "
                      "forwarding and adds NAT (iptables) rules while the tunnel is up"},
            {"kind": "select", "id": "wan", "label": "Network interface towards your LAN / internet (for NAT):",
             "value": pick, "options": [*choices, ("✏️ Another name (type it below)", "__other")]},
            {"kind": "input", "id": "wan_other", "label": "…its name, only with ✏️ Another name:",
             "value": wan if pick == "__other" else ""},
            # (with the fields in both forms, new server and ⚙ Settings: turning NAT on later is the same network change)
            {"kind": "note", "value": "[yellow]⚠️ NAT / forwarding makes this computer a router for the tunnel: "
                                      "devices can reach everything it can. IP forwarding stays on until reboot "
                                      "after the tunnel stops.[/yellow]"},
        ]

    @staticmethod
    def _wg_wan(v: dict) -> str:
        return (v.get("wan_other") or "").strip() if v.get("wan") == "__other" else (v.get("wan") or "").strip()

    @classmethod
    def _wg_wan_problem(cls, v: dict) -> str | None:
        if not v.get("nat"):
            return None
        wan = cls._wg_wan(v)
        if not wan:
            return "Pick the network interface for NAT, or type its name."
        bad = nat_iface_problem(wan)
        if bad:
            return bad
        if not shutil.which("iptables"):
            return "NAT needs iptables (iptables-nft), which isn't installed — untick NAT or install it."
        return None

    def _wg_new_server(self) -> None:
        fw = firewall_kind()
        wan = default_route_iface()
        fields = [
            {"kind": "input", "id": "name", "label": "Interface name:", "value": self._wg_free_name()},
            {"kind": "input", "id": "address", "label": "This server's tunnel address and network:",
             "value": "10.8.0.1/24"},
            {"kind": "input", "id": "port", "label": "UDP port to listen on:", "value": "51820"},
            {"kind": "input", "id": "endpoint", "label": "How devices reach this computer — public IP or DNS name "
                                                         "(used in their configs; forward the UDP port on your router):",
             "value": socket.getfqdn() if "." in socket.getfqdn() else ""},
            *self._wg_wan_fields(False, wan),
            *([{"kind": "note", "value": f"[bold yellow]⚠️ Firewall:[/bold yellow] {fw} is running and may block "
                                         "the WireGuard port. It's left alone unless you tick the box; the rule "
                                         "isn't removed when you delete the tunnel."},
               {"kind": "checkbox", "id": "fw", "value": False, "label": f"Open the UDP port in {fw} — optional"}]
              if fw else []),
            {"kind": "checkbox", "id": "start", "value": True, "label": "Start it now"},
            {"kind": "checkbox", "id": "boot", "value": True, "label": "Start at boot"},
        ]
        names = {t["name"] for t in self._wg_tunnels()}

        def validate(v: dict) -> str | None:
            bad = wg_iface_problem(v["name"].strip())
            if bad:
                return bad
            if v["name"].strip() in names:
                return "A tunnel with that name exists."
            try:
                ipaddress.ip_interface(v["address"].strip())
                if wg_lone_address(v["address"].strip()):
                    return wg_lone_address(v["address"].strip())
            except ValueError:
                return "Address must look like 10.8.0.1/24."
            if not v["port"].strip().isdecimal() or not 1 <= int(v["port"]) <= 65535:
                return "Port must be 1–65535."
            return self._wg_wan_problem(v)

        def go(v: dict | None) -> None:
            if not v:
                return
            try:
                priv, pub = wg_genkey()
            except (OSError, subprocess.CalledProcessError) as e:
                self._show_text("Couldn't create keys", str(e))
                return
            port = int(v["port"])
            t = {"name": v["name"].strip(), "role": "server", "address": v["address"].strip(), "listen_port": port,
                 "public_key": pub, "endpoint_host": v["endpoint"].strip(), "nat": bool(v["nat"]),
                 "wan": self._wg_wan(v), "peers": []}
            self._wg_finish_new(t, priv, v["start"], v["boot"], self._wg_fw_steps(fw, port) if v.get("fw") else [],
                                f"Server public key: {pub}\nNext: ➕ Add Device… or 📦 Deploy to Hosts…")

        self.push_screen(FormModal("🏠 New WireGuard server", fields, "Create", "success", validate), go)

    def _wg_new_client(self) -> None:
        fields = [
            {"kind": "input", "id": "name", "label": "Interface name:", "value": self._wg_free_name()},
            {"kind": "input", "id": "address", "label": "This computer's tunnel address (given by the server admin):",
             "value": "10.8.0.2/24"},
            {"kind": "input", "id": "endpoint", "label": "Server address and port:", "value": "",
             "placeholder": "vpn.example.com:51820"},
            {"kind": "input", "id": "server_key", "label": "Server's public key:", "value": ""},
            {"kind": "input", "id": "dns", "label": "DNS server through the tunnel (optional):", "value": ""},
            {"kind": "note", "value": "Starts with only the tunnel's own network going through it — choose more with "
                                      "🧭 Routing… afterwards (everything, certain networks, certain users)."},
            {"kind": "checkbox", "id": "start", "value": True, "label": "Start it now"},
            {"kind": "checkbox", "id": "boot", "value": False, "label": "Start at boot"},
        ]
        names = {t["name"] for t in self._wg_tunnels()}

        def validate(v: dict) -> str | None:
            bad = wg_iface_problem(v["name"].strip())
            if bad or v["name"].strip() in names:
                return bad or "A tunnel with that name exists."
            try:
                ipaddress.ip_interface(v["address"].strip())
                if wg_lone_address(v["address"].strip()):
                    return wg_lone_address(v["address"].strip())
            except ValueError:
                return "Address must look like 10.8.0.2/24."
            if not re.fullmatch(r"\[?[A-Za-z0-9.:-]+\]?:\d{1,5}", v["endpoint"].strip()):
                return "Server address must be host:port (e.g. vpn.example.com:51820)."
            if not wg_key_ok(v["server_key"]):
                return "That isn't a WireGuard public key (44 characters ending in =)."
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            try:
                priv, pub = wg_genkey()
            except (OSError, subprocess.CalledProcessError) as e:
                self._show_text("Couldn't create keys", str(e))
                return
            t = {"name": v["name"].strip(), "role": "client", "address": v["address"].strip(),
                 "dns": v["dns"].strip(), "public_key": pub, "routing": {"mode": "tunnel"},
                 "peers": [{"name": "server", "public_key": v["server_key"].strip(), "endpoint": v["endpoint"].strip(),
                            "allowed_ips": wg_network(v["address"].strip()), "keepalive": "25"}]}
            self._wg_finish_new(t, priv, v["start"], v["boot"], [],
                                f"This computer's public key: {pub}\nAdd it on the server as a peer with "
                                f"AllowedIPs = {(me := ipaddress.ip_interface(t['address']).ip)}/{me.max_prefixlen}.")

        self.push_screen(FormModal("🔌 New WireGuard client", fields, "Create", "success", validate), go)

    def _wg_import(self) -> None:
        if not self.require_dep_ids(["wireguard", "iproute2", "sudo"], "WireGuard"):
            return
        fields = [
            {"kind": "input", "id": "file", "label": "WireGuard .conf file:", "value": str(HOME / "Downloads") + "/",
             "placeholder": "~/Downloads/my-vpn.conf"},
            {"kind": "input", "id": "pw", "label": "Its password (only for a locked .gpg file you were sent):", "value": "",
             "password": True},
            {"kind": "input", "id": "name", "label": "Interface name (blank = from the file name):", "value": ""},
            {"kind": "checkbox", "id": "start", "value": False, "label": "Start it now"},
            {"kind": "checkbox", "id": "boot", "value": False, "label": "Start at boot"},
            {"kind": "note", "value": "[dim]The private key goes into /etc/wireguard/<name>.key (root only). Delete "
                                      "the downloaded file afterwards.[/dim]"},
            {"kind": "checkbox", "id": "ok_left", "value": False,
             "label": "Import it even if some of its lines can't be taken over (you're told which ones first)"},
        ]
        client = wg_ssh_client()
        if client:
            fields += [
                {"kind": "checkbox", "id": "keep_ssh", "value": ":" not in client,
                 "label": f"If it sends everything through the tunnel: keep this SSH connection ({client}) direct"},
                {"kind": "checkbox", "id": "agree_ssh", "value": False,
                 "label": "I understand — starting a config that sends everything may cut off this SSH session"}]
        names = {t["name"] for t in self._wg_tunnels()}

        def validate(v: dict) -> str | None:
            f = Path(os.path.expanduser(v["file"].strip()))
            text, why = wg_read_conf_file(str(f), v.get("pw", ""))
            if why:
                return why + (". Use 🔍 Add Existing Tunnels for the configs in that folder." if f.parent == WG_DIR else ".")
            name = v["name"].strip() or wg_import_name(f)
            bad = wg_iface_problem(name)
            if bad or name in names:
                return bad or f"A tunnel named {name} exists — type another interface name."
            # (the second value is the PRIVATE KEY, or why it can't be read: it was shown on the screen as the error, and no
            # config could ever be imported)
            conf, why = parse_wg_conf(text)
            if not conf:
                return why
            if conf["left_out"] and not v.get("ok_left"):
                return ("These lines of the file wouldn't be taken over: " + " · ".join(conf["left_out"]) + " — a kill switch is often "
                        "in PostUp / PreDown. Tick 'Import it even if…' to go on without them, or copy the file to /etc/wireguard "
                        "yourself and use 🔍 Add Existing Tunnels, which keeps them.")
            full = any(wg_sends_all(p.get("allowed_ips", "")) or "::/0" in p.get("allowed_ips", "")
                       for p in conf["peers"])
            keep = full and v.get("keep_ssh") and ":" not in client
            hit = full or any(wg_covers(p.get("allowed_ips", ""), client) for p in conf["peers"])
            if client and hit and (v["start"] or v["boot"]) and not keep and not v.get("agree_ssh") and \
                    not wg_covers(wg_network(conf["address"].split(",")[0].strip()), client):
                return (f"You're connected over SSH from {client}, and this config sends that address through the "
                        "tunnel — starting it would cut you off. Keep this SSH connection direct, or tick "
                        "'I understand'.")
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            f = Path(os.path.expanduser(v["file"].strip()))
            name = v["name"].strip() or wg_import_name(f)
            text, why = wg_read_conf_file(str(f), v.get("pw", ""))
            conf, priv = parse_wg_conf(text) if not why else (None, "")
            if not conf:      # (changed or gone since it was looked at)
                self._show_text("📥 Import", f"{why or f'{f} changed meanwhile'}. Nothing was imported.")
                return
            try:
                pub = wg_pubkey(priv)
            except (OSError, subprocess.CalledProcessError):
                self._show_text("Bad key", "The PrivateKey in that file isn't valid.")
                return
            full = any(wg_sends_all(p.get("allowed_ips", "")) for p in conf["peers"])
            t = {"name": name, "role": "client", "address": conf["address"], "dns": conf.get("dns", ""),
                 "mtu": conf.get("mtu", ""), "public_key": pub, "peers": conf["peers"],
                 "routing": {"mode": "full" if full else "imported"}}
            for i, p in enumerate(t["peers"]):
                p.setdefault("name", "server" if i == 0 else f"peer{i + 1}")
            note = f"Imported from {f}. You can delete that file now" + (" (and the email it came with)." if wg_conf_locked(f) else ".")
            if conf["left_out"]:
                note = (f"Imported from {f}. Keep that file: these lines of it were NOT taken over (a kill switch in them doesn't work "
                        "here):\n" + "\n".join(f"  {x}" for x in conf["left_out"]))
            gw = next((p for p in t["peers"] if wg_sends_all(p.get("allowed_ips", ""))), None)
            if full and gw and client and v.get("keep_ssh") and ":" not in client and not wg_via_tunnel(client, t):
                # 'Everything' except this SSH session (and the server itself, or the packets would loop)
                ips, lost = wg_endpoint_ips(t["peers"])
                t["routing"] = {"mode": "full", "nets": [], "users": [], "full_except_lan": False, "exclude": [f"{client}/32", *ips]}
                had6 = "::/0" in gw.get("allowed_ips", "")
                wg_route_peers(t, t["routing"])
                gw["allowed_ips"] = ", ".join(x for x in gw["allowed_ips"].split(", ") if had6 or x != "::/0")
                if lost or not gw.get("endpoint"):
                    note += (f"\n⚠️ The server's address ({lost or 'none'}) couldn't be looked up, so it isn't kept "
                             "out of the tunnel — the tunnel may not come up. Set the endpoint to an IP address, or "
                             "use 🧭 Routing once it resolves.")
            self._wg_finish_new(t, priv, v["start"], v["boot"], [], note)

        self.push_screen(FormModal("📥 Import a WireGuard config", fields, "Import", "success", validate), go)

    def _wg_routing(self) -> None:
        t = self._wg_selected(editing=True)
        if not t:
            return
        if t.get("role") == "server":
            self._show_text("Routing for server tunnels", "What a device sends through the tunnel is set in that "
                            "device's own config — choose it when you ➕ Add Device… or 📦 Deploy to Hosts…. "
                            "To let devices reach your network / the internet, the server needs NAT (set when the "
                            "tunnel was created; remove and re-create to change it).")
            return
        r = t.get("routing") or {}
        lan = local_lan_networks()
        # (an imported tunnel opened as "Everything": a change of its DNS sent all traffic through it, and its own networks
        # were gone)
        known = r.get("mode") in ("full", "split", "tunnel")
        several = len(t["peers"]) > 1
        # (one taken over as "Everything", with more servers than one: what goes to which was never written here)
        imported = not known or (several and r["mode"] == "full" and "full_except_lan" not in r)
        now = ", ".join(x for x in (p.get("allowed_ips", "") for p in t["peers"]) if x)
        fields = [
            {"kind": "select", "id": "mode", "label": "What goes through the tunnel?", "value": "imported" if imported else r["mode"],
             "options": ([(f"✋ Keep it as {'it is' if known else 'imported'}: {now[:60] or 'nothing'}{'…' if len(now) > 60 else ''}", "imported")]
                         if not known or several else []) +
                        [("🌍 Everything (all internet traffic)", "full"),
                         ("🎯 Only the networks / hosts listed below", "split"),
                         ("🔒 Only the tunnel's own network", "tunnel")]},
            {"kind": "checkbox", "id": "lan", "value": bool(r.get("full_except_lan", True)),
             "label": f"With 'Everything': keep my local network direct — {', '.join(lan) or 'none found'} "
                      "(printers, NAS, router stay reachable)"},
            {"kind": "input", "id": "nets", "label": "Networks / hosts for 'only these' (comma separated):",
             "value": ", ".join(r.get("nets", [])), "placeholder": "192.168.50.0/24, 10.0.0.5, nas.example.com"},
            {"kind": "input", "id": "users", "label": "Only these Linux users' traffic (blank = everyone on this computer):",
             "value": ", ".join(r.get("users", [])), "placeholder": "e.g. torrent, backup"},
            {"kind": "note", "value": "[dim]Per-user routing sends just those users' programs through the tunnel — "
                                      "run a program as that user (sudo -u torrent …) or give a service its own "
                                      "user. Everyone else stays on the normal connection.[/dim]"},
            {"kind": "checkbox", "id": "kill", "value": bool(r.get("killswitch")),
             "label": "Kill switch for those users — block their traffic while the tunnel is down (until reboot or "
                      "until you turn it off here)"},
            {"kind": "input", "id": "dns", "label": "DNS server through the tunnel (optional):", "value": t.get("dns", "")},
        ]
        if several:
            gw = wg_gateway_peer(t).get("name") or "the first one"
            fields.insert(1, {"kind": "note", "value": f"[dim]This tunnel has {len(t['peers'])} servers. 'Everything' goes to {escape_markup(str(gw))}; the "
                                                       "others keep their own networks, with every choice below.[/dim]"})
        client = wg_ssh_client()
        if client:
            fields += [
                {"kind": "checkbox", "id": "keep_ssh", "value": ":" not in client,
                 "label": f"Keep this SSH connection direct ({client} skips the tunnel)" if ":" not in client else
                 f"(your SSH session comes over IPv6 from {client} — it can't be kept out of 'Everything')"},
                {"kind": "checkbox", "id": "agree_ssh", "value": False,
                 "label": "I understand — 'Everything' without that may cut off this SSH session (and after a "
                          "reboot too, if the tunnel starts at boot)"}]

        def routing_of(v: dict) -> dict:
            if v["mode"] == "imported" and known:      # (kept: as it is, also what's kept out)
                return {**r, "users": parse_user_list(v["users"])[0]}
            ex = lan if (v["mode"] == "full" and v["lan"]) else []
            if client and v.get("keep_ssh") and ":" not in client and v["mode"] == "full" and \
                    not wg_via_tunnel(client, t):   # (a session through the tunnel itself stays in it)
                ex = ex + [f"{client}/32"]
            users, _ = parse_user_list(v["users"])
            return {"mode": v["mode"], "users": users, "exclude": ex}

        def nets_of(v: dict) -> list[str]:
            if v["mode"] == "imported" and known:
                return list(r.get("nets") or [])
            return [str(n) for p in t["peers"] for n in _wg_nets(p.get("allowed_ips", ""))] if v["mode"] == "imported" else \
                resolve_targets(v["nets"])[0]

        def validate(v: dict) -> str | None:
            same = v["mode"] == "imported" and routing_of(v)["users"] == (r.get("users") or [])      # (it goes on as it does now)
            if client and not v.get("agree_ssh") and not same and \
                    wg_ssh_cut_off({**routing_of(v), "nets": nets_of(v) if v["mode"] != "tunnel" else []}, client, t):
                return (f"You're connected over SSH from {client}. This routing would cut the session off: its replies would go "
                        "the wrong way (into the tunnel, or no longer through it). Keep this SSH connection direct, or tick 'I understand'.")
            nets, err = resolve_targets(v["nets"])
            if err:
                return err
            if v["mode"] == "tunnel" and wg_lone_address(t["address"]):
                return ("This tunnel's address is only this computer's own, so 'only the tunnel's own network' would reach "
                        "nothing. Pick 'Only the networks / hosts listed below' and list the tunnel's network there "
                        "(e.g. 10.8.0.0/24).")
            if v["mode"] == "split" and not nets:
                return "List at least one network or host for 'only these'."
            users, err = parse_user_list(v["users"])
            if err:
                return err
            import pwd
            for u in users:
                try:
                    pwd.getpwnam(u)
                except KeyError:
                    return f"There's no user called {u}."
            if "root" in users:
                return "root can't be routed per user (WireGuard's own packets count as root's) — use another user."
            if v["kill"] and not users:
                return "The kill switch works per user — list the users, or untick it."
            return None

        def go(v: dict | None) -> None:
            if not v or not self._prime_sudo():
                return
            # (looked up again here: a name that can't be found now would quietly be left out)
            _n, err = resolve_targets(v["nets"])
            if err:
                self._result("🧭 Routing", False, f"{err} Nothing was changed.")
                return
            nets = nets_of(v)
            users, _ = parse_user_list(v["users"])
            kill = bool(v["kill"]) and bool(users)
            routing = {**r, "users": users, "killswitch": kill} if v["mode"] == "imported" and known else \
                {"mode": v["mode"], "nets": nets, "users": users, "killswitch": kill,
                 "full_except_lan": bool(v["lan"]), "exclude": routing_of(v)["exclude"],
                 **({"gateway": wg_gateway_peer(t).get("public_key", "")} if several else {})}
            # a host route to the server itself must never go into the tunnel
            if v["mode"] == "full" and t["peers"] and routing["exclude"]:
                # with an exclusion list wg-quick can't use its fwmark trick, so the server itself must stay
                # outside the tunnel or the encrypted packets would loop back into it (every one of them)
                ips, host = wg_endpoint_ips(t["peers"])
                if host:
                    self._result("🧭 Routing", False, f"The server's address ({host}) can't be looked up right now. With 'Everything' "
                                 "and something kept direct, the server must stay out of the tunnel, or nothing gets through — so "
                                 "nothing was changed. Try again when the name can be found (or use its IP address).")
                    return
                routing["exclude"] = routing["exclude"] + [x for x in ips if x not in routing["exclude"]]
            before = json.loads(json.dumps(t))
            wg_clear_user_rules(t, {**t, "routing": routing})
            t["routing"] = routing
            t["dns"] = v["dns"].strip()
            if v["mode"] != "imported":
                wg_route_peers(t, routing)
            ok, msg = wg_apply_or_restore(t, before)
            save_state(self.state)
            self.refresh_wg_page()
            if not ok:
                self._result("🧭 Routing", False, msg)
                return
            self.set_status(f"✅ Routing updated. {msg}")

        self.push_screen(FormModal(f"🧭 Routing for {t['name']}", fields, "Apply", "success", validate), go)

    def _wg_peer_fields(self, t: dict, name: str = "", route: str = "tunnel", dns: str = "") -> list[dict]:
        lan = local_lan_networks()
        return [
            {"kind": "select", "id": "route", "label": "What should the device send through the tunnel?",
             "value": route,
             "options": [("🔒 Only the tunnel network (reach this server and other devices)", "tunnel"),
                         (f"🏠 Tunnel + this server's LAN ({', '.join(lan) or 'none found'})", "lan"),
                         ("🌍 Everything (all its internet traffic — needs NAT on this server)", "full")]},
            {"kind": "input", "id": "endpoint", "label": "Server address devices connect to (host:port):",
             "value": f"{t.get('endpoint_host') or ''}:{t.get('listen_port', 51820)}"},
            {"kind": "input", "id": "dns", "label": "DNS for the device (optional):", "value": dns},
        ]

    def _wg_free_conf(self, t: dict, name: str, n: int = 1) -> Path:
        """A device's config file name that no other device uses and isn't there yet (two devices whose names are written the
        same way - alice@nas and root@nas, or two comments without Latin letters - never share one: it holds a private key)."""
        taken = {str(p.get("conf_file", "")) for tt in self.state.get("wg_tunnels", []) for p in tt.get("peers", [])}
        base = f"{t['name']}-{sanitize_slug(name) or 'device'}"
        while True:
            f = WG_CLIENT_DIR / (f"{base}.conf" if n == 1 else f"{base}-{n}.conf")
            if str(f) not in taken and not f.exists():
                return f
            n += 1

    def _wg_make_peer(self, t: dict, name: str, v: dict, behind: str = "", host_key: str = "",
                      addr: str = "", before: dict | None = None) -> tuple[dict, str]:
        """Create a peer on server tunnel t; returns (peer, client config text). addr: keep this tunnel address (a
        re-deploy); before: list the new peer ahead of this one (the old peer — the LAST peer with an address gets it
        from WireGuard, so the host keeps working on its old key until the new one is confirmed)."""
        priv, pub = wg_genkey()
        addr = addr or wg_next_address(t)
        lan = local_lan_networks()
        nets = lan if v["route"] == "lan" else []
        routing = {"mode": "full" if v["route"] == "full" else "split", "nets": nets, "dns": v.get("dns", "").strip()}
        peer = {"name": name, "public_key": pub, "allowed_ips": ", ".join([addr] + ([behind] if behind else [])),
                "host_key": host_key, "route": v["route"], "dns": v.get("dns", "").strip()}
        conf = wg_client_conf(t, peer, priv, v["endpoint"].strip(), routing)
        peers = t.setdefault("peers", [])
        if before is not None and before in peers:
            peers.insert(peers.index(before), peer)
        else:
            peers.append(peer)
        WG_CLIENT_DIR.mkdir(parents=True, exist_ok=True)
        os.chmod(WG_CLIENT_DIR, 0o700)
        # (every device its own file — the one place all callers pass through (V17 came back through "deploy to
        # hosts"): two devices whose names are written the same way (alice@nas and root@nas → "nas") never share one,
        # and an existing file is never overwritten: it holds another device's private key)
        n = 1
        while True:
            f = self._wg_free_conf(t, name, n)
            try:
                fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                break
            except FileExistsError:
                n += 1
        with os.fdopen(fd, "w") as fh:
            fh.write(conf)
        fsync_folder(f, f.parent)      # (its private key is nowhere else)
        peer["conf_file"] = str(f)
        return peer, conf

    def _wg_settings(self) -> None:
        """⚙ A tunnel's connection settings after it was made: MTU; for a server, NAT and its interface; for a tunnel to a
        server, that server's address (when it moved) and the keep-alive."""
        t = self._wg_selected(editing=True)
        if not t:
            return
        client = t.get("role") != "server" and t.get("peers")
        srv = wg_gateway_peer(t) if client else {}
        which = f" of {srv.get('name') or 'the first one'}" if client and len(t["peers"]) > 1 else ""
        fields = [{"kind": "input", "id": "mtu", "label": "MTU (blank = automatic; e.g. 1420, or 1280 for mobile "
                                                          "networks that drop big packets):", "value": str(t.get("mtu") or "")}]
        if client:
            fields += [{"kind": "input", "id": "endpoint", "label": f"Server address{which} (host:port):",
                        "value": srv.get("endpoint", "")},
                       {"kind": "input", "id": "keepalive", "label": "Keep-alive, seconds (25 keeps it open through "
                                                                     "home routers; 0 = off):",
                        "value": str(srv.get("keepalive") or "0")}]

        server = t.get("role") == "server"
        if server:
            fields += self._wg_wan_fields(bool(t.get("nat")), t.get("wan") or "")
        via = wg_via_tunnel(wg_ssh_client(), t) if wg_ssh_client() else False
        if via:
            fields.append({"kind": "checkbox", "id": "ok_cut", "value": False,
                           "label": "I understand: this SSH session comes through this tunnel — a wrong setting "
                                    "cuts it off (have another way in)"})

        def validate(v: dict) -> str | None:
            if via and not v.get("ok_cut"):
                return "This SSH session runs through this tunnel — tick the box if you have another way in."
            m = v["mtu"].strip()
            if m and (not m.isdecimal() or not 1280 <= int(m) <= 9000):
                return "MTU: a number from 1280 to 9000, or blank for automatic."
            if client:
                if self._wg_endpoint_problem(v["endpoint"]):
                    return "Server address: host:port, e.g. vpn.example.com:51820."
                if not v["keepalive"].strip().isdecimal() or int(v["keepalive"]) > 3600:
                    return "Keep-alive: seconds, 0 to 3600."
            return self._wg_wan_problem(v) if server else None

        def go(v: dict | None) -> None:
            if not v or not self._prime_sudo():
                return
            before = json.loads(json.dumps(t))
            was_up = wg_iface_up(t["name"])
            t["mtu"] = v["mtu"].strip()
            if server:
                t["nat"], t["wan"] = bool(v["nat"]), self._wg_wan(v) if v["nat"] else (t.get("wan") or "")
            if client:
                was = srv.get("endpoint", "")
                srv["endpoint"] = v["endpoint"].strip()
                srv["keepalive"] = "" if v["keepalive"].strip() == "0" else v["keepalive"].strip()
                r = t.get("routing") or {}
                if r.get("mode") == "full" and r.get("exclude") and srv["endpoint"] != was:
                    # 'Everything' with exclusions: the server itself stays outside the tunnel (as 🧭 Routing does) —
                    # the old server's addresses out, the new one's in, or the tunnel would swallow its own packets
                    old_ips, _e = wg_endpoint_ips([{"endpoint": was}])
                    new_ips, lost = wg_endpoint_ips(t["peers"])
                    if lost:
                        t.clear()
                        t.update(before)
                        self._result("⚙ Connection settings", False, f"{lost} can't be looked up right "
                                     "now — with 'Everything' routing the server must be kept out of the tunnel, so "
                                     "nothing was changed. Try again when the name resolves (or use its IP).")
                        return
                    r["exclude"] = [x for x in r["exclude"] if x not in old_ips and x not in new_ips] + new_ips
                    wg_route_peers(t, r)
            ok, msg = apply_wg_tunnel(t)
            if not ok:
                t.clear()
                t.update(before)
                _ok, back = wg_restore_tunnel(t, was_up)   # (the old settings back — and the tunnel up again)
                msg += f"\n{back}"
            save_state(self.state)
            self.refresh_wg_page()
            self._result("⚙ Connection settings", ok, msg)
        self.push_screen(FormModal(f"⚙ {t['name']}: connection settings", fields, "Apply", "primary", validate), go)

    # ----- a device's own menu (Enter on it): its QR code again, or new keys -----
    def _wg_peer_row_menu(self) -> list:
        row = self._table_row("wg-peers-table", getattr(self, "wg_peer_rows", []))
        if not row:
            return []
        t, p = row
        items = []
        if not t.get("external") and t.get("role") == "server":
            have = bool(p.get("conf_file")) and Path(p["conf_file"]).exists()
            items.append(("📱 Show its config / QR code again" if have else
                          "🔁 Re-issue it — new keys and a fresh config (its old one stops working)…",
                          (lambda: self._wg_peer_show(t, p)) if have else (lambda: self._wg_peer_reissue(t, p))))
            if have:
                items.append(("🔁 Re-issue it — new keys (e.g. a lost phone: its old config stops working)…",
                              lambda: self._wg_peer_reissue(t, p)))

        def press() -> None:
            b = self.query_one("#btn-wg-delpeer", Button)
            b.post_message(Button.Pressed(b))
        items.append(("🗑 Remove this device…", press))
        return items

    def _wg_peer_show(self, t: dict, p: dict) -> None:
        conf = Path(p["conf_file"]).read_text(errors="replace")
        text = (f"Config for {p['name']} ({p['conf_file']} — it holds the device's private key: delete the file once "
                "the device has it; after that, 🔁 Re-issue makes a new one):\n\n" + conf)
        self._wg_peer_offer(f"📱 {p['name']}", text, p["name"], p["conf_file"])

    def _wg_peer_offer(self, title: str, text: str, name: str, conf_file: str) -> None:
        """A device's config on the screen, with the ways to get it onto the device: a QR code for a phone, or a copy
        locked with a password to send by email."""
        def more() -> None:
            items = []
            if shutil.which("qrencode"):
                items.append(("📱 Show a QR code (for phones)",
                              lambda: self._run_terminal_steps([["sh", "-c", f"qrencode -t ansiutf8 < {shlex.quote(conf_file)}"]],
                                                               f"Scan this with the WireGuard app on {name}:")))
            items.append(("🔒 Save a copy locked with a password (to send by email)…", lambda: self._wg_peer_lock(name, conf_file)))
            self._menu_fns(f"📤 Get the config onto {name}", items)
        self._confirm(title, text.replace("[", "\\[") + ("" if shutil.which("qrencode") else
                      "\n(Install qrencode for a QR code for phones.)"), "📤 QR code / locked copy…", more, "primary")

    def _wg_peer_lock(self, name: str, conf_file: str) -> None:
        """💾 A password-locked copy of a device's config, to email: the app makes the password and shows it once - it's told
        by phone or text, never in the same email. 📥 Import Config… opens it (or gpg -d anywhere)."""
        if not self.require_dep_ids(["gpg"], "A locked copy"):
            return
        where = HOME / "Downloads" if (HOME / "Downloads").is_dir() else HOME
        fields = [
            {"kind": "input", "id": "dest", "label": "Save the locked copy as:", "value": str(where / (Path(conf_file).name + ".gpg"))},
            {"kind": "note", "value": "[dim]You'll get a password of 7 everyday words, shown once. Send the file by email; "
                                      "tell the password by phone or text — never in the same email.[/dim]"},
        ]

        def validate(v: dict) -> str | None:
            d = Path(os.path.expanduser(v["dest"].strip()))
            if not v["dest"].strip() or not d.name.endswith(".gpg"):
                return "The file name must end with .gpg."
            if d.exists() or d.is_symlink():
                return f"{d} is there already — type another name."
            if not d.parent.is_dir():
                return f"The folder {d.parent} doesn't exist."
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            d = Path(os.path.expanduser(v["dest"].strip()))
            pw = wg_lock_words()
            ok, err = wg_lock_conf(conf_file, d, pw)
            if not ok:
                self._result("🔒 Locked copy", False, f"It couldn't be saved: {err}")
                return
            self._show_text(f"🔒 Locked copy for {name}", (
                f"Saved: {d}\n\nIts password (shown only now — write it down):\n\n    {pw}\n\n"
                "• Send the file by email.\n• Tell the password by phone or text message — never in the same email.\n"
                "• On the other computer: 📥 Import Config… in Backup Manager opens it with the password.\n"
                f"  Without Backup Manager: gpg -d {d.name} > {d.name[:-4]}\n"
                "• Once the device works, delete the email and the file: whoever has both the file and the password "
                "can use the tunnel. (🔁 Re-issue makes the old config stop working.)"))
        self.push_screen(FormModal(f"🔒 A locked copy of {name}'s config", fields, "Save", "success", validate), go)

    @staticmethod
    def _wg_peer_route(p: dict) -> str:
        """How a device was set up to route (remembered since .144; older ones: read from its config if it's still
        there) — a re-issue keeps it instead of quietly dropping 'Everything'."""
        if p.get("route") in ("tunnel", "lan", "full"):
            return p["route"]
        try:
            m = re.search(r"(?mi)^\s*AllowedIPs\s*=\s*(.+)$", Path(p.get("conf_file", "")).read_text(errors="replace"))
        except OSError:
            m = None
        if m and "0.0.0.0/0" in m.group(1):
            return "full"
        return "lan" if m and len([x for x in m.group(1).split(",") if x.strip()]) > 1 else "tunnel"

    def _wg_peer_reissue(self, t: dict, p: dict) -> None:
        """New keys for a device (its address stays): the old config stops working — a lost phone is locked out."""
        if p.get("host_key"):
            self._result("🔁 Re-issue", False, f"{p['name']} was set up on that computer by 📦 Deploy — new keys here "
                         "alone would cut it off. Use 📦 Deploy to Hosts again for it: that makes new keys AND puts "
                         "the new config on the computer.")
            return
        fields = [{"kind": "note", "value": f"[bold]{p['name']}[/bold] gets new keys; its address "
                                            f"({p['allowed_ips']}) stays. [bold]Its old config stops working[/bold] — "
                                            "install the new one on the device."},
                  *self._wg_peer_fields(t, route=self._wg_peer_route(p), dns=p.get("dns", ""))]

        def go(v: dict | None) -> None:
            if not v or not self._prime_sudo():
                return
            priv, pub = wg_genkey()
            before = json.loads(json.dumps(t))
            was_up = wg_iface_up(t["name"])
            p["public_key"] = pub
            psk = p.pop("psk_file", None)        # (a preshared key from a taken-over setup: the new config has none)
            routing = {"mode": "full" if v["route"] == "full" else "split",
                       "nets": local_lan_networks() if v["route"] == "lan" else [], "dns": v.get("dns", "").strip()}
            p["route"], p["dns"] = v["route"], v.get("dns", "").strip()
            conf = wg_client_conf(t, p, priv, v["endpoint"].strip(), routing)
            WG_CLIENT_DIR.mkdir(parents=True, exist_ok=True)
            os.chmod(WG_CLIENT_DIR, 0o700)
            # (its own file when it has one in our folder; else a name no other device uses - two re-issued devices named the
            # same way overwrote each other's config and private key)
            own = Path(p.get("conf_file") or "")
            f = own if own.parent == WG_CLIENT_DIR and own.name.endswith(".conf") else self._wg_free_conf(t, p.get("name", ""))
            tmp = f.with_name(f.name + ".new")    # (swapped in only when the tunnel took the new key)
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600)
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w") as fh:
                fh.write(conf)
            fsync_folder(tmp, tmp.parent)
            ok, msg = apply_wg_tunnel(t)
            if ok:
                os.replace(tmp, f)
                p["conf_file"] = str(f)
                if psk and roots_place(psk, WG_DIR, ends=".psk"):
                    _run_quiet(["sudo", "-n", "rm", "-f", "--", psk], timeout=10)   # (only ever inside /etc/wireguard)
            else:
                tmp.unlink(missing_ok=True)
                t.clear()
                t.update(before)
                _ok, back = wg_restore_tunnel(t, was_up)   # (the old settings back — and the tunnel up again)
                msg += f"\n{back}"
            save_state(self.state)
            log_activity("WireGuard", f"Re-issued device {p['name']} on {t['name']}", msg)
            self.refresh_wg_page()
            if ok:
                self._wg_peer_show(t, p)
            else:
                self._result("🔁 Re-issue", False, msg)

        self.push_screen(FormModal(f"🔁 Re-issue {p['name']}", fields, "New Keys", "warning",
                                   lambda v: self._wg_endpoint_problem(v["endpoint"])), go)

    def _wg_endpoint_problem(self, ep: str) -> str | None:
        if not re.fullmatch(r"\[?[A-Za-z0-9.:-]+\]?:\d{1,5}", ep.strip()) or ep.strip().startswith(":"):
            return "Enter the server address devices use, as host:port (your public IP or DNS name)."
        return None

    def _wg_add_peer(self) -> None:
        t = self._wg_selected("server", editing=True)
        if not t:
            return
        fields = [{"kind": "input", "id": "name", "label": "Device name (e.g. phone, laptop):", "value": ""},
                  *self._wg_peer_fields(t),
                  {"kind": "input", "id": "behind", "label": "Network behind this device, for site-to-site "
                                                             "(optional, e.g. 192.168.20.0/24):", "value": ""}]

        def validate(v: dict) -> str | None:
            if not sanitize_slug(v["name"]):
                return "Give the device a name."
            # (its config file is named from the name: "My Phone" and "My-Phone" would share one — and its key)
            if any(sanitize_slug(str(p.get("name", ""))) == sanitize_slug(v["name"].strip()) for p in t.get("peers", [])):
                return "A device with that name (or one that's written the same way in a file name) exists."
            if v["behind"].strip():
                try:
                    ipaddress.ip_network(v["behind"].strip(), strict=False)
                except ValueError:
                    return "The network behind the device must look like 192.168.20.0/24."
            if not wg_next_address(t):
                return "The tunnel network is full."
            return self._wg_endpoint_problem(v["endpoint"])

        def go(v: dict | None) -> None:
            if not v or not self._prime_sudo():
                return
            before = json.loads(json.dumps(t))
            peer, conf = self._wg_make_peer(t, v["name"].strip(), v, v["behind"].strip())
            ok, msg = wg_apply_or_restore(t, before)
            save_state(self.state)
            self.refresh_wg_page()
            if not ok:
                if peer.get("conf_file"):
                    Path(peer["conf_file"]).unlink(missing_ok=True)
                self._result("➕ Add a device", False, f"{msg}\n\nThe device wasn't added.")
                return
            text = (f"{msg}\n\nConfig for {peer['name']} (saved as {peer['conf_file']} — copy it to the device, "
                    "then delete it; it contains the device's private key):\n\n" + conf)
            self._wg_peer_offer(f"Device '{peer['name']}' added", text, peer["name"], peer["conf_file"])

        self.push_screen(FormModal(f"➕ Add a device to {t['name']}", fields, "Create", "success", validate), go)

    def _wg_deploy(self) -> None:
        t = self._wg_selected("server", editing=True)
        if not t:
            return
        if not getattr(self, "sshc_hosts", None):
            try:
                self.refresh_ssh_connect()
            except Exception:
                pass
        hosts = [h for h in getattr(self, "sshc_hosts", []) if h.get("host")]
        if not hosts:
            self._show_text("No SSH hosts", "Add hosts on SSH → 🔑 Hosts & Keys first.")
            return
        fields: list[dict] = [{"kind": "note", "value": f"Each ticked host gets its own key and address in "
                                                        f"[bold]{t['name']}[/bold], its config is copied to "
                                                        "/etc/wireguard there and (optionally) started. sudo on the "
                                                        "host may ask for its password in the terminal."}]
        for i, h in enumerate(hosts):
            name = h.get("alias") or (f"{h['user']}@{h['host']}" if h.get("user") else h["host"])
            had = next((p for p in t.get("peers", []) if p.get("host_key") == self._remote_key(h)), None)
            fields.append({"kind": "checkbox", "id": f"h{i}", "value": False,
                           "label": name + (f"  (already a peer: {had['allowed_ips']})" if had else "")})
        fields += self._wg_peer_fields(t)
        fields += [
            {"kind": "input", "id": "iface", "label": "Interface name on the hosts:", "value": t["name"]},
            {"kind": "checkbox", "id": "install", "value": True, "label": "Install wireguard-tools there if missing"},
            {"kind": "checkbox", "id": "start", "value": True, "label": "Start it there and enable it at boot"},
            {"kind": "select", "id": "again", "label": "Where this tunnel runs already:", "value": "now", "options": [
                ("Restart it now with the new key (a few seconds without it)", "now"),
                ("Not now: nothing changes, it goes on with its old key on both sides", "later")]},
            {"kind": "checkbox", "id": "full_ok", "value": False,
             "label": "With 🌍 Everything: I understand a host I reach over the internet can become unreachable"},
        ]

        def validate(v: dict) -> str | None:
            if not any(v.get(f"h{i}") for i in range(len(hosts))):
                return "Tick at least one host."
            if v.get("route") == "full" and (v.get("start") or v.get("again") == "now") and not v.get("full_ok"):
                # all of the host's traffic, its SSH replies too, would leave through the tunnel: a server you
                # reach over the internet (a VPS) drops off the network, and stays off after a reboot
                return ("🌍 Everything sends ALL of each host's traffic through this tunnel — its SSH replies too. "
                        "A host you reach over the internet would become unreachable (also after a reboot). "
                        "Pick 'Only the tunnel network' for servers, or tick the 'I understand' box.")
            return wg_iface_problem(v["iface"].strip()) or self._wg_endpoint_problem(v["endpoint"])

        def go(v: dict | None) -> None:
            if not v or not self._prime_sudo():
                return
            chosen = [h for i, h in enumerate(hosts) if v.get(f"h{i}")]
            refused = [(h, ssh_host_problem(h)) for h in chosen]
            refused = [(h, w) for h, w in refused if w]
            if refused:
                self._result("SSH key required", False, "WireGuard is only deployed to hosts that accept your SSH key "
                             "— nothing was changed.\n\n" + "\n".join(f"• {w}" for _h, w in refused))
                return
            iface = v["iface"].strip()
            again = v.get("again", "now") == "now"
            before = json.loads(json.dumps(t))
            jobs = []
            for h in chosen:
                key = self._remote_key(h)
                # (a re-deploy: the old peer STAYS until the host has its new config — a failed copy or install must
                # never cut off a host that worked, maybe the very one this SSH goes through)
                # (every peer of this host is "old" — an earlier re-deploy that wasn't confirmed left two). The new
                # one keeps the host's tunnel address: SSH entries, syncs and backups that name it go on working
                olds = [p for p in t.get("peers", []) if key and p.get("host_key") == key]
                old = olds[-1] if olds else None
                addr = str(old.get("allowed_ips", "")).split(",")[0].strip() if old else ""
                name = h.get("alias") or h["host"]
                peer, conf = self._wg_make_peer(t, name, v, "", key, addr=addr, before=olds[0] if olds else None)
                jobs.append((h, peer, conf, olds))
            # (without its new keys here, a host that gets one is cut off: then nothing is sent to any of them)
            ok, msg = wg_apply_or_restore(t, before)
            if not ok:
                for _h, peer, _conf, _olds in jobs:
                    with contextlib.suppress(OSError):
                        os.unlink(peer["conf_file"])
                save_state(self.state)
                self.refresh_wg_page()
                self._result("📦 Deploy", False, f"{msg}\n\nNo host was contacted, and their tunnels go on as they were.")
                return
            results = []

            def here() -> None:      # (the address given to another key while a host is asked)
                done, why = apply_wg_tunnel(t)
                if not done:
                    print(f"    ⚠️ On this computer: {why}", flush=True)
            with self.suspend():
                print("\033[2J\033[H", end="")
                print(f"📦 Deploying WireGuard '{t['name']}' to {len(jobs)} host(s)  ({msg})\n")
                for h, peer, conf, olds in jobs:
                    old = olds[-1] if olds else None
                    who = h.get("alias") or (f"{h['user']}@{h['host']}" if h.get("user") else h["host"])
                    print(f"━━━ {who} → {peer['allowed_ips']} ━━━", flush=True)
                    installed_maybe = False   # (did the new config possibly reach /etc/wireguard on the host?)
                    try:
                        cp = subprocess.run(remote_ssh(h, f'umask 077; cat > "$HOME/.bm-wg-{iface}.conf"'),
                                            input=conf.encode(), timeout=120)
                        rc = cp.returncode
                        if rc == 0:
                            installed_maybe = True
                            rc = subprocess.run(remote_ssh(h, "sh -c " + shlex.quote(WG_REMOTE_INSTALL) +
                                                           f" bm {shlex.quote(iface)} {int(v['start'])} {int(v['install'])} "
                                                           + f"{shlex.quote(peer['public_key'])} {int(again)}",
                                                           tty=True, raw=True), timeout=900).returncode
                    except (OSError, subprocess.TimeoutExpired) as e:
                        print(f"!!! {e}")
                        rc = -1
                    # (3/4/5: stopped before the config was installed — nothing changed there; 8: it runs, and you said not now; 9: it
                    # didn't start with the new one, and the old one is back. 6, a lost connection, a
                    # timeout: the host may already use the new key — a restart over the tunnel cuts this very SSH)
                    if rc in (3, 4, 5, 7, 8, 9):      # (7: it has a config of its own by that name — left alone)
                        installed_maybe = False
                    self._remote_close(h)
                    if rc != 0 and installed_maybe:
                        # (never guessed — only one of the two keys can have the address: the host is asked which it
                        # uses. First as it is (the old key has the address); no answer: perhaps it switched and this
                        # SSH goes through the tunnel — the address goes to the new key, and it's asked again)
                        got = self._wg_ask_installed(h, iface, peer["public_key"])
                        if got is None and old:
                            self._wg_peer_last(t, peer)
                            here()
                            got = self._wg_ask_installed(h, iface, peer["public_key"])
                            if got is not True:      # (still not known, or not installed: back to the key that worked)
                                self._wg_peer_last(t, old)
                                here()
                        if got is False:
                            installed_maybe = False
                        elif got:
                            self._wg_peer_last(t, peer)
                    if rc == 0:
                        peer["deployed"] = who
                        print("    ✅ Done")
                        for o in olds:   # (its replacement works: the old keys go — the address is the new one's)
                            if o in t.get("peers", []):
                                t["peers"].remove(o)
                                if o.get("conf_file") and o["conf_file"] != peer["conf_file"]:
                                    with contextlib.suppress(OSError):
                                        os.unlink(o["conf_file"])
                    elif installed_maybe:
                        if got:
                            print(f"    ⚠️ Its new config is in place, but WireGuard didn't start cleanly (exit {rc}). "
                                  "The address belongs to its new key now; check the host "
                                  f"(sudo systemctl status wg-quick@{iface}), then deploy again.")
                        else:   # (both keys are kept; the address stays where it worked)
                            print(f"    ⚠️ Not confirmed (exit {rc}), and the host doesn't answer. " + (
                                  "Its tunnel address stays with its OLD key. If the host already uses the new config, "
                                  "its tunnel is down until you deploy again or put the old config back there "
                                  f"(/etc/wireguard/{iface}.conf.bak-<date>)." if old else
                                  "Its new key is allowed here; deploy again when you can reach it."))
                    else:
                        # (the new peer goes; the old one, if any, stays — the host keeps working as before)
                        t["peers"].remove(peer)
                        with contextlib.suppress(OSError):
                            os.unlink(peer["conf_file"])
                        print("    ⏸ Left as it is, as you chose: it goes on with its old key, on both sides." if rc == 8 else
                              f"    ❌ Failed (exit {rc}) — nothing changed for this host" +
                              (" (its working tunnel stays as it was)" if old else ""))
                    results.append((who, rc == 0, rc == 8))
                    print()
                ok, msg = apply_wg_tunnel(t)   # (only the peers that made it — and the old ones kept)
                try:
                    input("Press Enter to return to backupmanager… ")
                except EOFError:
                    pass
            save_state(self.state)
            self.refresh_wg_page()
            good, left = sum(1 for r in results if r[1]), sum(1 for r in results if r[2])
            self.set_status(f"📦 WireGuard deployed to {good} of {len(results)} host(s)."
                            + (f" {left} left as they were (their tunnel runs)." if left else ""))
            if not ok:
                self._result("📦 Deploy", False, f"This computer's own tunnel couldn't take the result over: {msg}\n\nA host that got its new "
                             "key may not get through until that's put right and the tunnel is saved again (⚙ Connection settings → Apply).")

        self.push_screen(FormModal(f"📦 Deploy '{t['name']}' to hosts", fields, "Deploy", "success", validate), go)

    def _wg_ask_installed(self, h: dict, iface: str, key: str) -> bool | None:
        """Ask a host whether the config with this key was installed (None: it doesn't answer)."""
        try:
            r = subprocess.run(remote_ssh(h, WG_REMOTE_ASK % (iface, iface), batch=True), capture_output=True,
                               text=True, timeout=30)
            return wg_installed_answer(r.stdout, key)
        except (OSError, subprocess.TimeoutExpired):
            return None
        finally:
            self._remote_close(h)

    @staticmethod
    def _wg_peer_last(t: dict, peer: dict) -> None:
        """List a peer last: WireGuard gives an address two peers name to the last one."""
        if peer in t.get("peers", []):
            t["peers"].remove(peer)
            t["peers"].append(peer)

    def _wg_takeover(self) -> None:
        rows = self._wg_tunnels()
        try:
            r = self.query_one("#wg-table", DataTable).cursor_row
        except Exception:
            r = None
        t = rows[r] if r is not None and 0 <= r < len(rows) else None
        if not t or not t.get("external"):
            self._result("🛠 Take over", False, "Select a tunnel that was added with 🔍 Add Existing Tunnels… — "
                         "tunnels made here are already managed.")
            return
        if t.get("source") == "NetworkManager":
            self._result("🛠 Take over", False, f"{t['name']} belongs to NetworkManager, which keeps its own settings — "
                         "taking it over would mean two tools fighting over one tunnel. Edit it with "
                         "nm-connection-editor, or delete it there and 📥 Import its config here.")
            return
        conf = t.get("conf_path") or str(WG_DIR / f"{t['name']}.conf")
        if not roots_place(conf, WG_DIR, ends=".conf", read=True):
            self._result("🛠 Take over", False, f"{conf} isn't a config file in {WG_DIR}: root doesn't read it.")
            return
        if not self._prime_sudo():
            return
        text = _quiet_out(["sudo", "-n", "cat", conf])
        if not text.strip():
            self._result("🛠 Take over", False, f"Couldn't read {conf}.")
            return
        new, priv, psks, kept, dropped = wg_takeover_plan(text)
        problems = []
        if not priv:
            if "wg set %i private-key" in text:
                problems.append("its private key is loaded from another file (PostUp) — not supported")
            else:
                problems.append("it has no PrivateKey")
        if not new.get("address"):
            problems.append("it has no Address")
        lost = wg_peers_problem(text, new)
        if lost:
            problems.append(f"{lost}, and a device would be lost")
        if problems:
            self._result("🛠 Take over", False, f"{t['name']} can't be taken over: " + "; ".join(problems) + ".")
            return
        bak = f"{conf}.bak-before-backupmanager"
        body = (f"Rewrites {conf} in the format this tool manages, so ➕ Add Device, 🧭 Routing, 📦 Deploy and "
                f"🗑 Remove Device work on {t['name']}.\n\n"
                f"• The original is copied to {bak} first.\n"
                f"• Its private key moves to {WG_DIR / (t['name'] + '.key')} (root only).\n"
                f"• Kept: address{'es' if ',' in new['address'] else ''} {new['address']}"
                + (f", port {new['listen_port']}" if new.get("listen_port") else "")
                + (f", DNS {new['dns']}" if new.get("dns") else "") + f", {len(new['peers'])} peer(s)"
                + ("".join(f"\n    – {k}" for k in kept)) + "\n"
                + (("[bold yellow]⚠️ Can't be kept (gone after the rewrite — still in the backup):[/bold yellow]"
                    + "".join(f"\n    – {d}" for d in dropped) + "\n") if dropped else "")
                + "\nIf it's up, it restarts once (a few seconds without the tunnel).")

        def go() -> None:
            if not self._prime_sudo():
                return
            rc, out = _run_quiet(["sudo", "-n", "cp", "-p", conf, bak], timeout=15)
            if rc != 0:
                self._result("🛠 Take over", False, f"Couldn't back up {conf}: {out.strip()[-200:]} — nothing changed.")
                return
            for pub, psk in psks.items():
                f = WG_DIR / f"{t['name']}-{hashlib.sha256(pub.encode()).hexdigest()[:10]}.psk"
                ok, err = _sudo_install_bytes((psk + "\n").encode(), f, 0o600)
                if not ok:
                    self._result("🛠 Take over", False, f"Couldn't save a preshared key: {err} — nothing changed "
                                 f"(the original is in {bak}).")
                    return
                for pr in new["peers"]:
                    if pr["public_key"] == pub:
                        pr["psk_file"] = str(f)
            try:
                pub_key = wg_pubkey(priv)
            except (OSError, subprocess.CalledProcessError):
                self._result("🛠 Take over", False, "The PrivateKey in that config isn't valid — nothing changed.")
                return
            t2 = {**{k: v for k, v in t.items() if k not in ("external", "source", "conf_path")}, **new,
                  "name": t["name"], "public_key": pub_key, "taken_over_from": bak}
            t2["table_offset"] = max([x.get("table_offset", 0) for x in self._wg_tunnels()] + [0]) + 1
            was_up = wg_iface_up(t["name"])
            ok, msg = apply_wg_tunnel(t2, priv)
            if not ok:
                rc, _o = _run_quiet(["sudo", "-n", "cp", "-p", bak, conf], timeout=15)
                back = "The original config was put back." if rc == 0 else f"⚠️ The original couldn't be put back: it's in {bak}."
                if was_up and not wg_iface_up(t["name"]):     # (and the tunnel itself: it stayed down, unsaid)
                    unit = f"wg-quick@{t['name']}"
                    _run_quiet(["sudo", "-n", "systemctl", "restart", unit] if run_systemctl_system_enabled(unit) else
                               ["sudo", "-n", "wg-quick", "up", t["name"]], timeout=60)
                    back += " The tunnel is up again." if wg_iface_up(t["name"]) else " ⚠️ The tunnel is DOWN."
                self._result("🛠 Take over", False, f"{msg}\n\n{back}")
                return
            self.state["wg_tunnels"] = [t2 if x is t else x for x in self._wg_tunnels()]
            save_state(self.state)
            self.refresh_wg_page()
            self._result("🛠 Take over", True, f"{t['name']} is now managed here. {msg}\nOriginal: {bak} "
                         "(copy it back over the .conf to undo).")
        self._confirm(f"🛠 Take over {t['name']}?", body, "Take Over", go, "warning")

    def _wg_external_button(self, bid: str, t: dict) -> bool:
        name, nm = t["name"], t.get("source") == "NetworkManager"
        if bid == "btn-wg-del":
            def forget() -> None:
                self.state["wg_tunnels"] = [x for x in self._wg_tunnels() if x is not t]
                save_state(self.state)
                self.refresh_wg_page()
                self.set_status(f"✅ {name} is no longer shown here (the tunnel itself wasn't touched).")
            self._confirm(f"Stop managing '{name}' here?", "It's only removed from this list — the tunnel, its config "
                          "and whether it starts at boot stay exactly as they are. 🔍 Add Existing Tunnels… brings it "
                          "back.", "Remove from List", forget, "warning")
            return True
        if nm:
            if bid == "btn-wg-show":
                self._show_text(f"📄 {name} (NetworkManager)", _quiet_out(["nmcli", "connection", "show", name])
                                or "nmcli couldn't show it.")
                return True
            if bid == "btn-wg-status":
                out = _quiet_out(["sudo", "-n", "wg", "show", wg_device(t)]) if self._prime_sudo() else ""
                self._show_text(f"📊 {name}", out.strip() or "The tunnel is down (or wg isn't installed).")
                return True
            cmd = {"btn-wg-up": ["nmcli", "connection", "up", name], "btn-wg-down": ["nmcli", "connection", "down", name],
                   "btn-wg-boot": ["nmcli", "connection", "modify", name, "connection.autoconnect",
                                   "no" if _quiet_out(["nmcli", "-g", "connection.autoconnect", "connection", "show",
                                                       name]).strip() == "yes" else "yes"]}[bid]
            rc, out = _run_quiet(cmd, timeout=60)
            self.set_status(f"✅ {name}: done." if rc == 0 else f"❌ {out.strip()[-200:]}")
            self.refresh_wg_page()
            return True
        if not self._prime_sudo():
            return True
        unit = f"wg-quick@{name}"
        if bid == "btn-wg-show":
            conf = t.get("conf_path") or str(WG_DIR / f"{name}.conf")
            text = _quiet_out(["sudo", "-n", "cat", "--", conf]) if roots_place(conf, WG_DIR, ends=".conf", read=True) else \
                f"Not shown: {conf} isn't a config file in {WG_DIR}."
            text = re.sub(r"(?im)^(\s*(PrivateKey|PresharedKey)\s*=\s*).*$", r"\1(hidden)", text)
            self._show_text(f"📄 {t.get('conf_path') or name}", text or "Couldn't read the config.")
        elif bid == "btn-wg-status":
            self._show_text(f"📊 {name}", _quiet_out(["sudo", "-n", "wg", "show", name]).strip() or "The tunnel is down.")
        elif bid == "btn-wg-up":
            rc, out = _run_quiet(["sudo", "-n", "systemctl", "restart", unit], timeout=60)
            self.set_status(f"✅ {name} is up." if rc == 0 else f"❌ {out.strip()[-200:]}")
        elif bid == "btn-wg-down":
            rc, out = _run_quiet(["sudo", "-n", "systemctl", "stop", unit], timeout=60)
            if rc == 0 and wg_iface_up(name):
                rc, out = _run_quiet(["sudo", "-n", "wg-quick", "down", name], timeout=60)
            self.set_status(f"✅ {name} is down." if rc == 0 else f"❌ {out.strip()[-200:]}")
        elif bid == "btn-wg-boot":
            on = run_systemctl_user_enabled_system(unit) == "yes"
            rc, out = _run_quiet(["sudo", "-n", "systemctl", "disable" if on else "enable", unit], timeout=30)
            self.set_status((f"✅ {name} {'no longer starts' if on else 'starts'} at boot.") if rc == 0
                            else f"❌ {out.strip()[-200:]}")
        self.refresh_wg_page()
        return True

    def _handle_wg_button(self, bid: str) -> bool:
        if not bid.startswith("btn-wg-"):
            return False
        simple = {"btn-wg-new": self._wg_new, "btn-wg-import": self._wg_import, "btn-wg-peer": self._wg_add_peer,
                  "btn-wg-find": self._wg_find, "btn-wg-takeover": self._wg_takeover,
                  "btn-wg-deploy": self._wg_deploy, "btn-wg-routing": self._wg_routing,
                  "btn-wg-settings": self._wg_settings,
                  "btn-wg-refresh": self.refresh_wg_page}
        if bid in simple:
            simple[bid]()
            return True
        if bid == "btn-wg-delpeer":
            row = self._table_row("wg-peers-table", getattr(self, "wg_peer_rows", []))
            if not row:
                self.set_status("Select a device in the lower table first.")
                return True
            t, p = row
            if t.get("external"):
                self._wg_selected(editing=True)
                return True

            def go_del() -> None:
                if not self._prime_sudo():
                    return
                before = json.loads(json.dumps(t))
                t["peers"] = [x for x in t["peers"] if x is not p]
                ok, msg = wg_apply_or_restore(t, before)
                if ok and p.get("conf_file"):
                    Path(p["conf_file"]).unlink(missing_ok=True)
                save_state(self.state)
                self.refresh_wg_page()
                self.set_status(f"✅ Removed {p.get('name')}. {msg}" if ok else f"❌ {msg}")

            self._confirm(f"Remove '{p.get('name')}' from {t['name']}?",
                          "It can no longer connect. (Its config on the device itself isn't removed.)", "Remove", go_del)
            return True
        t = self._wg_selected()
        if not t:
            return True
        unit = f"wg-quick@{t['name']}"
        if bid in ("btn-wg-up", "btn-wg-down", "btn-wg-boot", "btn-wg-status", "btn-wg-show", "btn-wg-del") \
                and t.get("external"):
            return self._wg_external_button(bid, t)
        if bid in ("btn-wg-up", "btn-wg-down", "btn-wg-boot", "btn-wg-status"):
            if not self._prime_sudo():
                return True
        if bid == "btn-wg-up":
            rc, out = _run_quiet(["sudo", "-n", "systemctl", "restart", unit], timeout=60)
            self.set_status(f"✅ {t['name']} is up." if rc == 0 else f"❌ {out.strip()[-200:]}")
            if rc != 0:
                _rc, log = _run_quiet(["sudo", "-n", "journalctl", "-u", unit, "-n", "20", "--no-pager"], timeout=15)
                self._show_text(f"{t['name']} didn't start", log)
        elif bid == "btn-wg-down":
            rc, out = _run_quiet(["sudo", "-n", "systemctl", "stop", unit], timeout=60)
            if rc == 0 and wg_iface_up(t["name"]):
                rc, out = _run_quiet(["sudo", "-n", "wg-quick", "down", t["name"]], timeout=60)
            note = " Kill switch still blocks its users until reboot or until you change Routing." \
                if (t.get("routing") or {}).get("killswitch") else ""
            self.set_status((f"✅ {t['name']} is down." + note) if rc == 0 else f"❌ {out.strip()[-200:]}")
        elif bid == "btn-wg-boot":
            on = run_systemctl_user_enabled_system(unit) == "yes"
            rc, out = _run_quiet(["sudo", "-n", "systemctl", "disable" if on else "enable", unit], timeout=30)
            self.set_status((f"✅ {t['name']} {'no longer starts' if on else 'starts'} at boot.") if rc == 0
                            else f"❌ {out.strip()[-200:]}")
        elif bid == "btn-wg-status":
            _rc, out = _run_quiet(["sudo", "-n", "wg", "show", t["name"]], timeout=15)
            extra = ""
            if (t.get("routing") or {}).get("users"):
                _r, rules = _run_quiet(["ip", "rule", "show"], timeout=10)
                extra = "\n\nRouting rules (per-user):\n" + rules
            self._show_text(f"📊 {t['name']}", (out.strip() or "The tunnel is down.") + extra)
        elif bid == "btn-wg-show":
            files = [p.get("conf_file") for p in t.get("peers", []) if p.get("conf_file")]
            self._show_text(f"📄 /etc/wireguard/{t['name']}.conf", wg_render_conf(t) + "\n# The private key is in "
                            f"/etc/wireguard/{t['name']}.key (root only).\n" + ("\nDevice configs:\n  " + "\n  ".join(files)
                                                                                 if files else ""))
        elif bid == "btn-wg-del":
            def go() -> None:
                if not self._prime_sudo():
                    return
                _run_quiet(["sudo", "-n", "systemctl", "disable", "--now", unit], timeout=60)
                if wg_iface_up(t["name"]):
                    _run_quiet(["sudo", "-n", "wg-quick", "down", t["name"]], timeout=60)
                wg_clear_user_rules(t)      # (a kill switch outlived its tunnel, with no page left to turn it off)
                files = [WG_DIR / f"{t['name']}.conf", WG_DIR / f"{t['name']}.key", *[p.get("psk_file") or "" for p in t.get("peers", [])]]
                _run_quiet(["sudo", "-n", "rm", "-f", "--", *[str(f) for f in files if roots_place(f, WG_DIR, ends=(".conf", ".key", ".psk"))]],
                           timeout=15)
                self.state["wg_tunnels"] = [x for x in self._wg_tunnels() if x is not t]
                save_state(self.state)
                self.refresh_wg_page()
                self.set_status(f"✅ Removed tunnel {t['name']}.")

            self._confirm(f"Remove tunnel '{t['name']}'?", "Stops it, removes it from boot and deletes "
                          f"/etc/wireguard/{t['name']}.conf and its key. Device configs saved in "
                          f"{WG_CLIENT_DIR} are kept. Firewall rules you added aren't removed.", "Remove", go)
        return True


_attach_app_methods(_ModuleAppMethods)
