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


