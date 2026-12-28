"""Round 9 of the microscope review, batch 2, area remote-firewall: the order of ufw's rules, scp, WireGuard, SSH keys, shares.
Every test runs the thing itself: the function, the script, or the app without a screen."""
import copy
import json
import os
import pwd
import shutil
import subprocess
import types

import pytest

from conftest import load_bm
from test_round8_remote_app import _answers, _bare, _bin, _inside, _run_fw

BM = load_bm()
App = BM.BackupManagerApp
BAN = "203.0.113.5"
RUN = subprocess.run      # (the bm fixture's own answers "disabled" to every ssh; here ssh is a stand-in)


# ------------------------------------------------------------------------------------------------ ufw: the order of its rules

def _ufw_run(tmp_path, cmds, off=False):
    """The commands, run by the real ufw in a private network → (what each said, its rules as the app reads them, the accept and
    drop lines of iptables)."""
    if not (shutil.which("ufw") or os.path.exists("/usr/sbin/ufw")) or not os.path.isdir("/usr/share/ufw/iptables"):
        pytest.skip("needs ufw")
    sh = ["mount -t tmpfs t /run && mkdir /run/u && cp -r /usr/share/ufw/iptables/*.rules /usr/share/ufw/ufw.conf /run/u/ || exit 9",
          "sed 's/^IPV6=.*/IPV6=yes/' /etc/default/ufw > /run/d && mount --bind /run/d /etc/default/ufw || exit 9",
          "mkdir /run/u/applications.d; printf '[Samba]\\ntitle=s\\ndescription=d\\nports=137,138/udp|139,445/tcp\\n\\n[OpenSSH]\\n"
          "title=s\\ndescription=d\\nports=22/tcp\\n' > /run/u/applications.d/x; mount --bind /run/u /etc/ufw || exit 9"]
    sh += [] if off else ["ufw --force enable || exit 9"]
    sh += [BM.shlex.join(c) + ' 2>&1 || echo "FAILED: $?"' for c in cmds]
    sh += ["echo ===4", "cat /etc/ufw/user.rules", "echo ===6", "cat /etc/ufw/user6.rules", "echo ===T", "iptables -S ufw-user-input"]
    r = _inside("\n".join(sh), tmp_path)
    if r.returncode == 9 or "===6" not in r.stdout:
        pytest.skip("ufw can't run in a private network here: " + (r.stderr or r.stdout)[-200:])
    said, rest = r.stdout.split("===4", 1)
    v4, rest = rest.split("===6", 1)
    v6, tables = rest.split("===T", 1)
    return said, {4: BM.ufw_parse_rules(v4, 4), 6: BM.ufw_parse_rules(v6, 6)}, tables


def _says(rules):
    return [BM.ufw_rule_says(r) for r in rules]


def _add(monkeypatch, tmp_path, before, *specs, off=False):
    """Plan rules on top of what `before` made, run them, and look where they went."""
    monkeypatch.setattr(BM, "ufw_app_ports", lambda name, root="/": {
        "samba": [[("udp", 137, 137), ("udp", 138, 138)], [("tcp", 139, 139), ("tcp", 445, 445)]], "openssh": [[("tcp", 22, 22)]]}
        .get(name.lower(), []))
    before = [["ufw", *b.split()] for b in before]
    _s, rules, _t = _ufw_run(tmp_path, before, off)
    plan = BM.ufw_place_all(rules, list(specs))
    if plan["problem"]:
        return plan, rules, ""
    said, after, tables = _ufw_run(tmp_path, before + plan["cmds"], off)
    assert "FAILED" not in said and "Skipping inserting" not in said, said
    assert all(len(BM.ufw_place(copy.deepcopy(after), *s)["cmds"]) == 1 for s in specs), "every rule is where the order wants it"
    assert "192.0.2." not in str(after) and "2001:db8" not in str(after), "nothing is left of the rules that held a place"
    return plan, after, tables


def test_a_limit_stays_below_a_ban(monkeypatch, tmp_path):
    """r2-ssh-firewall-1: the limit went on top, so the banned address could reach SSH again."""
    before = ["allow 22/tcp", f"prepend deny proto tcp from {BAN} to any port 22"]
    _p, r, tables = _add(monkeypatch, tmp_path, before, ("limit", "22", "tcp", "", "SSH"))
    assert _says(r[4]) == [f"deny 22/tcp from {BAN}/32", "limit 22/tcp from anywhere (SSH)"]
    assert _says(r[6]) == ["limit 22/tcp from anywhere (IPv6) (SSH)"]
    assert tables.index("DROP") < tables.index("limit-accept")


@pytest.mark.parametrize("wide", ["allow 22", "allow OpenSSH", "allow 20:30/tcp"])
def test_a_limit_goes_above_a_wider_allow_and_below_the_ban(monkeypatch, tmp_path, wide):
    """(added at the end, as "Turn ufw on" did, it stood below "allow 22" and did nothing)"""
    before = ["allow 80/tcp", f"deny from {BAN}", wide, "allow 443/tcp"]
    _p, r, _t = _add(monkeypatch, tmp_path, before, ("limit", "22", "tcp", "", ""))
    acts = [x["act"] + " " + (x["app"] or x["port"]) for x in r[4]]
    assert acts == ["allow 80", "deny any", "limit 22", "allow " + (wide.split()[1].split("/")[0]), "allow 443"]
    assert [x["act"] for x in r[6]] == ["allow", "limit", "allow", "allow"]


@pytest.mark.parametrize("last", [True, False])
def test_places_are_right_behind_an_app_profile(monkeypatch, tmp_path, last):
    """ufw counts the lines of a profile for "insert N", but shows and allows fewer numbers."""
    before = ["allow Samba", "allow 22"] + ([] if last else ["allow 80/tcp", "allow 443/tcp"])
    _p, r, _t = _add(monkeypatch, tmp_path, before, ("limit", "22", "tcp", "", ""))
    for fam in (4, 6):
        assert [x["app"] or x["act"] for x in r[fam]][:3] == ["Samba", "limit", "allow"], _says(r[fam])
    # (the profile itself as the new rule, above a ban for everyone; and off, where ufw only says "Rules updated")
    _p, r, _t = _add(monkeypatch, tmp_path, ["deny 80/tcp", "deny 139,445/tcp", "deny 137,138/udp"],
                     ("allow", "Samba", "any", "192.168.1.0/24", "", ["Samba"]), off=last)
    assert [(x["app"] or x["port"]) for x in r[4]] == ["80", "139,445", "137,138", "Samba"], "no one ban holds it all: said, not moved"
    assert len(_p["notes"]) == 2


def test_one_computer_goes_above_the_ban_for_everyone(monkeypatch, tmp_path):
    """r2-ssh-firewall-2: "deny 8080", then "allow 8080 only from 192.168.1.5": it stood below, and the page said it was added."""
    before = ["allow 80/tcp", "deny 8080/tcp"]
    _p, r, tables = _add(monkeypatch, tmp_path, before, ("allow", "8080", "tcp", "192.168.1.5", ""))
    assert _says(r[4])[1:] == ["allow 8080/tcp from 192.168.1.5/32", "deny 8080/tcp from anywhere"]
    assert tables.index("192.168.1.5") < tables.index("DROP")
    # (a network allowed never goes above the ban on one address in it)
    before = ["deny from 192.168.1.66", "deny 8080/tcp"]
    _p, r, _t = _add(monkeypatch, tmp_path, before, ("allow", "8080", "tcp", "192.168.1.0/24", ""))
    assert _says(r[4]) == ["deny any from 192.168.1.66/32", "allow 8080/tcp from 192.168.1.0/24", "deny 8080/tcp from anywhere"]
    assert "192.168.1.66" in _p["notes"][0]
    # (and where it would have to: said, nothing changed)
    plan, _r, _t = _add(monkeypatch, tmp_path, list(reversed(before)), ("allow", "8080", "tcp", "192.168.1.0/24", ""))
    assert not plan["cmds"] and "192.168.1.66" in plan["problem"]
    # (which rule it's about is said: "Turn ufw on" plans several; and the command given does take that ban away)
    assert plan["problem"].startswith("“allow 8080/tcp from 192.168.1.0/24” has to go above “deny 8080/tcp from anywhere”")
    hint = BM.re.search(r"\(sudo (ufw delete [^)]*)\)", plan["problem"]).group(1)
    said, after, _t = _ufw_run(tmp_path, [["ufw", *b.split()] for b in reversed(before)] + [BM.shlex.split(hint)])
    assert "FAILED" not in said and _says(after[4]) == ["deny 8080/tcp from anywhere"], said


def test_bans_go_above_what_they_block(monkeypatch, tmp_path):
    before = ["allow proto tcp from 192.168.1.0/24 to any port 8080", "deny 8080/tcp", "allow in on lo to any port 8080",
              "allow out 8080/tcp", "route allow 8080/tcp"]
    _p, r, _t = _add(monkeypatch, tmp_path, before, ("deny", "8080", "tcp", "", "mine"), ("reject", "8080", "any", BAN, ""))
    assert _says(r[4])[:3] == [f"reject 8080 from {BAN}/32", "deny 8080/tcp from anywhere (mine)", "allow 8080/tcp from 192.168.1.0/24"]
    assert len(r[4]) == 6 and len(r[6]) == 4, "everything else stays"


def test_turning_ufw_on_puts_ssh_where_it_counts(monkeypatch, tmp_path):
    """(the sibling: plain "ufw limit" at the end, below "allow 22")"""
    _s, rules, _t = _ufw_run(tmp_path, [["ufw", "allow", "22"], ["ufw", "deny", "51820/udp"]], off=True)
    app = _bare(monkeypatch, wg_tunnels=[{"name": "wg0", "listen_port": 51820}], nfs_exports=[{"path": "/srv/x"}])
    ran = []
    monkeypatch.setattr(app, "_fw_run", lambda title, cmds, plan=None, **k: ran.extend(cmds))
    app._ufw_on({"ufw": "inactive", "firewalld": False, "collisions": [], "ssh_ports": ["22"], "ufw_order": rules})
    modal, cb = app.windows[-1]
    cb(_answers(modal))
    said, after, _t = _ufw_run(tmp_path, [["ufw", "allow", "22"], ["ufw", "deny", "51820/udp"], *ran], off=True)
    assert "FAILED" not in said, said
    got = [(x["act"], x["port"]) for x in after[4]]
    assert got[:3] == [("limit", "22"), ("allow", "22"), ("allow", "51820")] and ("allow", "2049") in got


def test_shares_and_tunnels_open_their_port_the_same_way(monkeypatch, tmp_path):
    """(the siblings: "ufw allow" at the end, below a ban for everyone; run without sudo here)"""
    before = [["ufw", "deny", "445/tcp"], ["ufw", "deny", "51820/udp"], ["ufw", "deny", "2049"]]
    _s, rules, _t = _ufw_run(tmp_path, before)
    monkeypatch.setattr(BM, "ufw_read_rules", lambda root="/": copy.deepcopy(rules))
    app = _bare(monkeypatch)
    for steps in (BM.share_firewall_steps("ufw", "samba", ["445/tcp", "139/tcp"], "192.168.1.0/24 10.0.0.5"),
                  BM.share_firewall_steps("ufw", "nfs", ["2049/tcp"], "192.168.1.0/24"), app._wg_fw_steps("ufw", 51820)):
        assert all(c[:2] == ["sudo", "ufw"] for c in steps), steps
        said, after, _t = _ufw_run(tmp_path, before + [c[1:] for c in steps])
        assert "FAILED" not in said, said
        for x in after[4]:
            if x["act"] == "deny":
                below = after[4][after[4].index(x):]
                assert not any(y["act"] == "allow" and BM._ufw_touch(x, y) for y in below), _says(after[4])
    # (rules that can't be read: at the end, and said)
    monkeypatch.setattr(BM, "ufw_read_rules", lambda root="/": None)
    steps = BM.share_firewall_steps("ufw", "samba", ["445/tcp"], "192.168.1.0/24")
    assert steps[0][:3] == ["sudo", "ufw", "allow"] and steps[-1][0] == "printf"
    assert "couldn't be read" in BM.firewall_review_text("ufw", True, steps, "Samba", "445")
    assert BM.share_firewall_steps("ufw", "samba", ["445/tcp"], "nas.lan") == []


def test_a_rule_that_failed_leaves_the_old_order(monkeypatch, tmp_path):
    """The rule taken away for the move went back on top: above the ban, when it was a limit."""
    before = [f"deny from {BAN}", "allow 22", "limit 22/tcp", "allow 80/tcp"]
    base = [["ufw", *b.split()] for b in before]
    base[2] += ["comment", "my SSH"]
    _s, rules, _t = _ufw_run(tmp_path, base)
    plan = BM.ufw_place_all(rules, [("limit", "22", "tcp", "", "new")])
    for bad in [c for c in plan["cmds"] if "insert" in c]:
        ran = plan["cmds"][:plan["cmds"].index(bad)]
        back = BM.ufw_put_back([(c, "Rule deleted" if "delete" in c else "Rule inserted") for c in ran], plan["undo"])
        _s, after, _t = _ufw_run(tmp_path, base + ran + back)
        assert (_says(after[4]), _says(after[6])) == (_says(rules[4]), _says(rules[6]))
    # (and the page does it: the insert fails, the last thing run is what puts the old rule back)
    monkeypatch.setattr(BM, "ufw_read_rules", lambda root="/": rules)
    ran, shown = [], []
    monkeypatch.setattr(BM, "_sudo_out", lambda *c, timeout=20: (ran.append(list(c)), (1, "ERROR") if c[1] == "insert" and "new" in c else
                                                                 (0, "Rule deleted"))[1])
    monkeypatch.setattr(BM, "fw_backup", lambda t: "/nonexistent")
    monkeypatch.delenv("SSH_CONNECTION", raising=False)
    app = _bare(monkeypatch)
    monkeypatch.setattr(app, "call_from_thread", lambda fn, *a: fn(*a))
    monkeypatch.setattr(app, "_fw_after", lambda title, rc, out, backup: shown.append(rc))
    App._fw_run_worker.__wrapped__(app, "t", plan["cmds"], plan=plan)
    assert shown == [1] and ran[-1][:2] == ["ufw", "insert"] and "my SSH" in ran[-1]


def test_a_ban_added_while_the_form_was_open(monkeypatch, tmp_path):
    """The places were counted when the form opened. fail2ban's "ufw insert 1 deny from X" meanwhile moved them all, and the limit
    went above that ban."""
    before = [["ufw", "allow", "22"]]
    _s, then, _t = _ufw_run(tmp_path, before)
    plan = BM.ufw_place_all(then, [("limit", "22", "tcp", "", "SSH")])
    before.append(["ufw", "insert", "1", "deny", "from", BAN, "to", "any"])
    _s, now, _t = _ufw_run(tmp_path, before)

    def press(rules):
        ran, shown = [], []
        monkeypatch.setattr(BM, "ufw_read_rules", lambda root="/": copy.deepcopy(rules))
        monkeypatch.setattr(BM, "_sudo_out", lambda *c, timeout=20: (ran.append(list(c)), (0, "Rule inserted"))[1])
        monkeypatch.setattr(BM, "fw_backup", lambda t: "/nonexistent")
        monkeypatch.delenv("SSH_CONNECTION", raising=False)
        app = _bare(monkeypatch)
        monkeypatch.setattr(app, "call_from_thread", lambda fn, *a: fn(*a))
        monkeypatch.setattr(app, "_fw_after", lambda title, rc, out, backup: shown.append((rc, out)))
        App._fw_run_worker.__wrapped__(app, "t", plan["cmds"] + [["ufw", "--force", "enable"]], plan=copy.deepcopy(plan))
        return ran, shown
    ran, _shown = press(now)
    assert ran[-1] == ["ufw", "--force", "enable"], "what comes after the rules still does"
    _s, after, _t = _ufw_run(tmp_path, before + ran)
    assert _says(after[4]) == [f"deny any from {BAN}/32", "limit 22/tcp from anywhere (SSH)", "allow 22 from anywhere"]
    # (it can't be placed any more: nothing is run, and why is said. Not readable now: as planned)
    ban = {**now[4][0], "note": ""}
    wide = {**ban, "src": BM.ipaddress.ip_network("0.0.0.0/0")}
    ran, shown = press({4: [wide, ban], 6: []})
    assert ran == [] and shown[0][0] == 1 and BAN in shown[0][1]
    assert press(None)[0] == plan["cmds"] + [["ufw", "--force", "enable"]]


def test_rules_that_cannot_be_read(monkeypatch):
    """Not read is never "no rules": a limit doesn't go above a ban nobody saw, and it's said."""
    answers = {"user.rules": (0, "### RULES ###\n### tuple ### deny any any 0.0.0.0/0 any 203.0.113.5 in\n"), "user6.rules": (1, "no")}
    monkeypatch.setattr(BM, "_run_quiet", lambda c, **k: answers[os.path.basename(c[-1])])
    assert BM.ufw_read_rules("/nonexistent") is None
    plan = BM.ufw_place_all(None, [("limit", "22", "tcp", "", "")])
    assert [c[1] for c in plan["cmds"]] == ["limit"] and "couldn't be read" in plan["notes"][0]
    answers["user6.rules"] = (0, "### RULES ###\n")
    assert BM.ufw_rule_says(BM.ufw_read_rules("/nonexistent")[4][0]) == f"deny any from {BAN}/32"


# ------------------------------------------------------------------------------------------------ scp

class _Host:
    """A "computer" reached with a stand-in ssh: its commands run here, with its own home; scp's SFTP is the real server."""

    def __init__(self, monkeypatch, tmp_path):
        server = next((p for p in ("/usr/lib/openssh/sftp-server", "/usr/libexec/openssh/sftp-server", "/usr/lib/ssh/sftp-server",
                                   "/usr/libexec/sftp-server") if os.path.exists(p)), None)
        real, ssh = (shutil.which(n, path="/usr/bin:/bin:/usr/local/bin") for n in ("scp", "ssh"))      # (not conftest's stand-ins)
        ver = RUN([ssh, "-V"], capture_output=True, text=True).stderr if ssh else ""
        m = BM.re.search(r"OpenSSH_(\d+)", ver)
        if not server or not real or not m or int(m.group(1)) < 9:
            pytest.skip("needs scp 9 or newer and its SFTP server")
        self.home, self.here, b = tmp_path / "far" / "alex", tmp_path / "here", tmp_path / "bin"
        self.home.mkdir(parents=True)
        self.here.mkdir()
        _bin(b, "ssh", f"""[ "$1" = -V ] && exec {ssh} -V
            export HOME={self.home}; cd "$HOME"
            for a; do last=$a; done
            case "$last" in sftp) exec {server};; esac
            exec sh -c "$last"
            """)
        _bin(b, "scp", f'exec {real} -S {b}/ssh "$@"\n')
        monkeypatch.setenv("PATH", f"{b}:{os.environ['PATH']}")
        monkeypatch.setattr(subprocess, "run", RUN)


async def _download(bm, monkeypatch, host, src):
    """What a download does: (questions asked, history entry, messages)."""
    monkeypatch.setattr(bm, "ssh_host_problem", lambda h: None)
    monkeypatch.setattr(bm, "ssh_control_dir", lambda: None)
    app = bm.BackupManagerApp()
    asked, said = [], []
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(0.3)
        app.state["scp_history"] = []
        monkeypatch.setattr(app, "_confirm", lambda title, text, *a, **k: asked.append(text))
        monkeypatch.setattr(app, "_result", lambda title, ok, text: said.append(text))
        app._scp_check_and_run({"host": "nas", "user": "alex", "port": "22"}, "down", src, str(host.here), {"preserve": True})
        for _ in range(150):
            await pilot.pause(0.1)
            if asked or said or any(e["result"] != "⏳" for e in app.state["scp_history"]):
                break
        await pilot.pause(0.3)
        return asked, dict((app.state["scp_history"] or [{}])[-1]), said


async def test_a_download_brings_the_file_asked_for(bm, monkeypatch, tmp_path):
    """r2-ssh-firewall-3: "report[1].pdf" is a pattern to scp: it brought report1.pdf, over the one here."""
    h = _Host(monkeypatch, tmp_path)
    for n in ("report[1].pdf", "report1.pdf", "a*b", "aXb", "back\\slash?", "plain name"):
        (h.home / n).write_text(f"far {n}")
    (h.here / "report1.pdf").write_text("mine")
    for src in ("report[1].pdf", "a*b", "back\\slash?", "plain name"):
        asked, e, _said = await _download(bm, monkeypatch, h, f"~/{src}")
        assert not asked and e["result"] == "✅" and e["src"] == f"~/{src}"
        assert (h.here / src).read_text() == f"far {src}"
    assert (h.here / "report1.pdf").read_text() == "mine" and not (h.here / "aXb").exists()


async def test_a_whole_home_gets_a_folder_of_its_own(bm, monkeypatch, tmp_path):
    """r2-ssh-firewall-5: "~" put what's in the home folder there straight into the one here, over .bashrc and the keys, unasked."""
    h = _Host(monkeypatch, tmp_path)
    (h.home / ".bashrc").write_text("far")
    (h.here / ".bashrc").write_text("mine")
    for src in ("~", "~/", "~/.", "."):
        asked, e, _said = await _download(bm, monkeypatch, h, src)
        assert not asked and e["result"] == "✅", (src, asked, e)
        assert (h.here / ".bashrc").read_text() == "mine" and (h.here / "alex" / ".bashrc").read_text() == "far"
        asked, _e, _said = await _download(bm, monkeypatch, h, src)
        assert asked and "here/alex already exists" in asked[0]
        shutil.rmtree(h.here / "alex")
    for src in ("/", "~nobody-here"):
        asked, e, said = await _download(bm, monkeypatch, h, src)
        assert not asked and not e and "Nothing was copied" in said[0]


# ------------------------------------------------------------------------------------------------ SSH keys

@pytest.fixture
def keys(monkeypatch, tmp_path):
    if not shutil.which("ssh-keygen"):
        pytest.skip("needs ssh-keygen")
    d = tmp_path / ".ssh"
    d.mkdir(mode=0o700)
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "mine", "-f", str(d / "id_ed25519")], check=True)
    b = tmp_path / "bin"
    _bin(b, "ssh-copy-id", f'cat "$2" >> {tmp_path}/copied\n')
    _bin(b, "ssh", "echo SSH_KEY_AUTH_OK\n")
    monkeypatch.setenv("PATH", f"{b}:{os.environ['PATH']}")
    monkeypatch.setattr(BM, "SSH_DIR", d)
    real = subprocess.run      # (whoever answers: "y" to every question)
    monkeypatch.setattr(BM.subprocess, "run", lambda cmd, *a, **k: real(cmd, *a, **({"input": "y\n\n\n", "text": True} | k) if
                                                                       cmd[0] == "ssh-keygen" else k))
    app = _bare(monkeypatch)
    monkeypatch.setattr(app, "suspend", lambda: BM.contextlib.nullcontext())
    monkeypatch.setattr(BM, "press_enter", lambda *a: None)
    for n in ("refresh_all", "refresh_ssh_page", "_offer_rclone_remote"):
        monkeypatch.setattr(app, n, lambda *a, **k: None)
    return types.SimpleNamespace(app=app, dir=d, key=d / "id_ed25519", copied=tmp_path / "copied", tmp=tmp_path)


@pytest.mark.parametrize("case", ["empty", "no .pub", "elsewhere", "after a failed test", "the wizard itself", "the .pub picked"])
def test_key_setup_never_replaces_a_key(keys, monkeypatch, case):
    """r2-wireguard-remote-4: "Overwrite (y/n)?" came without a word about what y takes away: the key every host lets in."""
    app, key = keys.app, keys.key
    field = {"empty": "", "elsewhere": str(keys.tmp / "stick" / "id_ed25519"), "the .pub picked": f"{key}.pub"}.get(case, str(key))
    if case == "elsewhere":
        (keys.tmp / "stick").mkdir()
        key = keys.tmp / "stick" / "id_ed25519"
        shutil.copy2(keys.key, key)
    before, pub = key.read_bytes(), (keys.dir / "id_ed25519.pub").read_text()
    theirs = keys.key.read_bytes()
    if case in ("no .pub", "after a failed test", "the wizard itself"):
        (keys.dir / "id_ed25519.pub").unlink()
    if case == "the wizard itself":
        app._run_ssh_key_wizard({"target": "alex@nas", "gen_new": True, "key_name": "id_ed25519", "selected_pub": ""})
    elif case == "after a failed test":
        asked = []
        monkeypatch.setattr(app, "call_from_thread", lambda fn, *a: fn(*a))
        monkeypatch.setattr(BM, "_run_quiet", lambda *a, **k: (255, "Permission denied"))
        monkeypatch.setattr(app, "_confirm", lambda t, x, b, fn, *a: asked.append(fn))
        App._ssh_add_test.__wrapped__(app, "alex", "nas", "22", field)
        asked[0]()
    else:
        app._ssh_add_manual()
        modal, cb = app.windows[-1]
        cb(_answers(modal, host="nas", user="alex", key_file=field, how="copy"))
    assert key.read_bytes() == before and keys.key.read_bytes() == theirs, "the key is the same one"
    assert keys.copied.read_text().split()[:2] == pub.split()[:2], "and that one was copied"
    assert app.state["ssh_hosts"][0]["key_file"] == str(key)


def test_a_lone_pub_is_kept_and_used(keys):
    """The .pub picked, with its key on a stick or in an agent: "id.pub.pub" was looked for. And ssh-keygen replaces a .pub without
    a question."""
    app, pub = keys.app, keys.dir / "agent.pub"
    shutil.copy2(f"{keys.key}.pub", pub)
    was = pub.read_text()
    app._run_ssh_key_wizard({"target": "alex@nas", "gen_new": True, "key_name": "agent", "selected_pub": ""})
    assert pub.read_text() == was and not (keys.dir / "agent").exists() and not keys.copied.exists()
    app._run_ssh_key_wizard(app._ssh_key_cfg("alex", "nas", "22", str(pub)))
    assert pub.read_text() == was and not (keys.dir / "agent").exists() and keys.copied.read_text() == was


def test_a_new_key_is_still_made(keys):
    """... where there's none; and "a brand-new one" under a name that's taken is refused, not asked about."""
    app = keys.app
    app._run_ssh_key_wizard({"target": "alex@nas", "gen_new": True, "key_name": "id_ed25519", "selected_pub": ""})
    assert "exists already" in app.said[-1] and not keys.copied.exists()
    app._run_ssh_key_wizard(app._ssh_key_cfg("alex", "nas", "22", "~/.ssh/id_other") | {"key_name": str(keys.dir / "id_other")})
    assert (keys.dir / "id_other").exists() and (keys.dir / "id_other.pub").read_text().split()[1] in keys.copied.read_text()


# ------------------------------------------------------------------------------------------------ shares

def test_a_new_shared_folder_belongs_to_who_writes_in_it(monkeypatch, tmp_path):
    """r2-shares-2: made with "sudo mkdir" it was root's: the share said read-write, and nobody could write."""
    try:
        me = pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        pytest.skip("this user has no name here")
    monkeypatch.setenv("USER", me)
    monkeypatch.setattr(BM, "smb_validate", lambda *a: (True, ""))
    monkeypatch.setattr(BM, "read_bytes_maybe_root", lambda p: b"[global]\n")
    app = _bare(monkeypatch)
    new = tmp_path / "srv" / "share"

    def made(steps):
        step = [c for c in steps if str(new) in c]
        assert len(step) == 1 and step[0][0] == "sudo"
        subprocess.run(["sh", "-c", 'umask 022; exec "$@"', "sh", *step[0][1:]], check=True)
        st = new.stat()
        shutil.rmtree(tmp_path / "srv")
        return st.st_uid, oct(st.st_mode & 0o777)
    share = {"name": "x", "path": str(new), "users": [me], "readonly": False}
    for sh in (share, {**share, "users": [], "guest": True, "force_user": me}, {**share, "users": ["root", me]}):
        steps, tmps, err = app._smb_apply_plan([sh], sh, False, False, "")
        assert not err and made(steps) == (os.getuid(), "0o755")
        [os.unlink(t) for t in tmps]
    ex = {"path": str(new), "clients": "192.168.1.0/24", "squash": "all", "anonuid": os.getuid(), "anongid": os.getgid()}
    steps, tmps = app._nfs_apply_plan([ex], ex, False, "")
    assert made(steps) == (os.getuid(), "0o755")
    [os.unlink(t) for t in tmps]
    # (only somebody else is named: theirs; several: it's said who can write)
    assert app._smb_writer({**share, "users": ["nobody"]}) == "nobody"
    assert BM.share_new_folder_step("/srv/x", "nobody")[3:5] == ["-o", "nobody"]
    app._smb_review({**share, "users": [me, "nobody"]}, None, False, False, "")
    text = app.windows[-1][0].fields[-1]["value"]
    assert f"belongs to {me}" in text and "nobody can read in it, not write" in text
    for p in ("srv/share", "./x", "~/x"):
        assert "full path" in BM.share_path_problem(p) and "full path" in BM.share_path_problem(p, samba=True)


def test_a_folder_with_keys_is_never_relabelled(monkeypatch, tmp_path):
    """r2-shares-4: with Samba's label on ~/.ssh, sshd refuses every key login to this computer."""
    monkeypatch.setattr(BM, "smb_validate", lambda *a: (True, ""))
    monkeypatch.setattr(BM, "read_bytes_maybe_root", lambda p: b"[global]\n")
    monkeypatch.setattr(BM, "selinux_enforcing", lambda: True)
    app = _bare(monkeypatch)
    keys = tmp_path / "data"
    (keys / ".ssh").mkdir(parents=True)
    for path, homes in ((str(BM.HOME), True), ("/home", True), (str(keys), False)):
        sh = {"name": "x", "path": path, "users": ["alex"]}
        app._smb_review(sh, None, False, True, "")
        text = app.windows[-1][0].fields[-1]["value"]
        steps = app._smb_apply_plan([sh], sh, False, True, "")[0]
        flat = [BM.shlex.join(c) for c in steps]
        assert not any("samba_share_t" in c or "chcon" in c for c in flat), flat
        assert any("samba_enable_home_dirs" in c for c in flat) == homes
        assert "aren't labelled" in text and "restorecon" in text
    asked = []
    monkeypatch.setattr(app, "_confirm", lambda t, x, *a: asked.append(x))
    app._smb_remove({"name": "x", "path": str(BM.HOME)})
    app._smb_remove({"name": "x", "path": "/srv/share"})
    assert "semanage fcontext -d" in asked[0] and "semanage" not in asked[1]
    sh = {"name": "x", "path": "/srv/share", "users": ["alex"]}
    assert any("samba_share_t" in BM.shlex.join(c) for c in app._smb_apply_plan([sh], sh, False, True, "")[0])


# ------------------------------------------------------------------------------------------------ WireGuard

A, B, S = ("A" * 42 + "E=", "B" * 42 + "E=", "S" * 42 + "E=")


@pytest.mark.parametrize("heads", [("[Peer] # phone", "[Peer] # laptop"), ("[Peer]", "[Peer] # laptop"), ("[Peer] # phone", "# laptop\n[peer]"),
                                   ("[Peer]\n# phone", "[PEER]#laptop")])
def test_a_comment_behind_a_section_loses_no_device(heads):
    """r2-wireguard-remote-1: "[Peer] # laptop" wasn't seen as a section: its key replaced the first device's."""
    text = (f"[Interface] # home\nPrivateKey = {S}\nAddress = 10.8.0.1/24\nListenPort = 51820\n{heads[0]}\nPublicKey = {A}\n"
            f"AllowedIPs = 10.8.0.2/32\nPresharedKey = {S}\n\n{heads[1]}\nPublicKey = {B} # b\nAllowedIPs = 10.8.0.3/32\nOdd = 1\n"
            f"PrivateKey = {S}\n")
    t, priv, psks, _kept, dropped = BM.wg_takeover_plan(text)
    assert [(p["public_key"], p["allowed_ips"]) for p in t["peers"]] == [(A, "10.8.0.2/32"), (B, "10.8.0.3/32")]
    assert t["role"] == "server" and priv == S and psks == {A: S} and t["peers"][1]["name"] in ("laptop", "peer2")
    assert BM.wg_peers_problem(text, t) == "" and len(BM.wg_parse_any(text)["peers"]) == 2
    assert "Odd = 1" in str(dropped) and S[:20] not in str(dropped), "never a key on the screen"
    conf, key = BM.parse_wg_conf(text.replace(f"PresharedKey = {S}\n", ""))
    assert key == S and len(conf["peers"]) == 2


def test_a_take_over_that_would_lose_a_device_is_refused(monkeypatch):
    app = _bare(monkeypatch, wg_tunnels=[{"name": "wg0", "external": True, "peers": []}])
    asked = []
    monkeypatch.setattr(app, "query_one", lambda *a: types.SimpleNamespace(cursor_row=0))
    monkeypatch.setattr(app, "_confirm", lambda *a: asked.append(a))
    base = f"[Interface]\nPrivateKey = {S}\nAddress = 10.8.0.1/24\n[Peer]\nPublicKey = {A}\nAllowedIPs = 10.8.0.2/32\n"
    for more, ok in (("", True), (f"PublicKey = {B}\n", False), ("[Peer]\nAllowedIPs = 10.8.0.3/32\n", False), ("[Peer];x\n", False)):
        monkeypatch.setattr(BM, "_quiet_out", lambda *a, text=base + more, **k: text)
        n = len(asked), len(app.said)
        app._wg_takeover()
        assert (len(asked) > n[0], len(app.said) > n[1]) == (ok, not ok), more
    assert "device would be lost" in app.said[-1]


OFFICE, VPN = {"name": "office", "public_key": A, "endpoint": "192.0.2.1:51820", "allowed_ips": "10.20.0.0/16"}, \
    {"name": "vpn", "public_key": B, "endpoint": "198.51.100.1:51820", "allowed_ips": "0.0.0.0/0, ::/0"}


def _open_routing(monkeypatch, t):
    app = _bare(monkeypatch, wg_tunnels=[t])
    monkeypatch.delenv("SSH_CONNECTION", raising=False)
    monkeypatch.setattr(app, "_wg_selected", lambda *a, **k: t)
    monkeypatch.setattr(app, "refresh_wg_page", lambda: None)
    monkeypatch.setattr(BM, "local_lan_networks", lambda: ["192.168.1.0/24"])
    monkeypatch.setattr(BM, "wg_clear_user_rules", lambda *a: None)
    monkeypatch.setattr(BM, "wg_apply_or_restore", lambda t, before: (True, "ok"))
    monkeypatch.setattr(BM, "apply_wg_tunnel", lambda t, priv="": (True, "ok"))
    app._wg_routing()
    return app, *app.windows[-1]


def _goes_to(t, ip):
    """The peer WireGuard sends an address to: the longest network, of two equal ones the later."""
    best = None
    for p in t["peers"]:
        for n in BM._wg_nets(p.get("allowed_ips", "")):
            if BM.ipaddress.ip_address(ip) in n and (best is None or n.prefixlen >= best[0]):
                best = (n.prefixlen, p["name"])
    return best[1] if best else None


def test_routing_with_two_servers(monkeypatch):
    """r2-wireguard-remote-2: the first peer got "everything", in pieces that beat the real gateway's 0.0.0.0/0."""
    def tunnel(**routing):
        return copy.deepcopy({"name": "wg5", "role": "client", "address": "10.9.0.2/24", "routing": {"mode": "full", **routing},
                              "peers": [OFFICE, VPN]})
    # (taken over, only a new DNS server: nothing else changes)
    t = tunnel()
    _app, modal, cb = _open_routing(monkeypatch, t)
    cb(_answers(modal, dns="10.9.0.1"))
    assert [p["allowed_ips"] for p in t["peers"]] == [OFFICE["allowed_ips"], VPN["allowed_ips"]] and t["routing"]["mode"] == "full"
    assert t["dns"] == "10.9.0.1"
    # everything, but the LAN direct: to the real gateway, each server's own address outside, the office as it was
    _app, modal, cb = _open_routing(monkeypatch, t)
    cb(_answers(modal, mode="full", lan=True))
    assert [_goes_to(t, x) for x in ("9.9.9.9", "10.20.3.4", "10.9.0.1", "192.168.1.7", "192.0.2.1", "198.51.100.1", "2001:db8::1")] == \
        ["vpn", "office", "vpn", None, None, None, "vpn"]
    # (and again, now that no peer says 0.0.0.0/0: still the same gateway; its server moves)
    app, modal, cb = _open_routing(monkeypatch, t)
    assert _answers(modal)["mode"] == "full"
    cb(_answers(modal, dns=""))
    assert _goes_to(t, "9.9.9.9") == "vpn" and _goes_to(t, "10.20.3.4") == "office"
    app._wg_settings()
    modal, cb = app.windows[-1]
    assert _answers(modal)["endpoint"] == VPN["endpoint"]
    cb(_answers(modal, endpoint="203.0.113.9:51820"))
    assert [_goes_to(t, x) for x in ("203.0.113.9", "198.51.100.1", "192.0.2.1", "10.20.3.4")] == [None, "vpn", None, "office"]
    assert t["peers"][0]["endpoint"] == OFFICE["endpoint"]
    # only the tunnel's own network; only these; and back to everything
    _app, modal, cb = _open_routing(monkeypatch, t)
    cb(_answers(modal, mode="tunnel"))
    assert [_goes_to(t, x) for x in ("9.9.9.9", "2001:db8::1", "10.9.0.1", "10.20.3.4")] == [None, None, "vpn", "office"]
    _app, modal, cb = _open_routing(monkeypatch, t)
    cb(_answers(modal, mode="split", nets="10.30.0.0/16, 10.20.5.0/24"))
    assert [_goes_to(t, x) for x in ("9.9.9.9", "10.30.1.1", "10.20.5.1")] == [None, "vpn", "office"]
    _app, modal, cb = _open_routing(monkeypatch, t)
    cb(_answers(modal, mode="full", lan=False))
    assert _goes_to(t, "9.9.9.9") == "vpn" and t["peers"][1]["allowed_ips"] == "0.0.0.0/0, ::/0"
    # (both say everything: one of them gets it)
    t = tunnel()
    t["peers"][0]["allowed_ips"] = "0.0.0.0/0"
    _app, modal, cb = _open_routing(monkeypatch, t)
    cb(_answers(modal, mode="tunnel"))
    assert _goes_to(t, "9.9.9.9") is None


def test_routing_with_one_server_is_as_before(monkeypatch):
    t = {"name": "wg5", "role": "client", "address": "10.9.0.2/24", "routing": {"mode": "tunnel"},
         "peers": [{**VPN, "allowed_ips": "10.9.0.0/24"}]}
    _app, modal, cb = _open_routing(monkeypatch, t)
    assert _answers(modal)["mode"] == "tunnel" and "imported" not in str(modal.fields)
    cb(_answers(modal, mode="full", lan=True))
    assert _goes_to(t, "9.9.9.9") == "vpn" and _goes_to(t, "192.168.1.7") is None and t["peers"][0]["allowed_ips"].endswith("::/0")
    assert t["peers"][0]["allowed_ips"] == BM.wg_allowed_ips(t["routing"], "10.9.0.0/24") and "gateway" not in t["routing"]


@pytest.mark.parametrize("fails", [False, True])
def test_the_kill_switch_holds_while_routing_changes(monkeypatch, tmp_path, fails):
    """r2-wireguard-remote-6: with the tunnel down, a new DNS server took the block away: those users went out over the normal
    connection, and the page still said "kill switch"."""
    if not shutil.which("ip"):
        pytest.skip("needs ip")
    r = {"mode": "full", "nets": [], "users": ["root"], "killswitch": True, "full_except_lan": True, "exclude": ["192.168.1.0/24"]}
    t = {"name": "wgkill0", "role": "client", "address": "10.9.0.2/24", "routing": r, "table_offset": 1, "peers": [dict(VPN)]}
    sh = []
    monkeypatch.setattr(BM, "_run_quiet", lambda c, **k: (sh.append(c[-1]) if c[:4] == ["sudo", "-n", "sh", "-c"] else None, (0, ""))[1])
    monkeypatch.setattr(BM, "apply_wg_tunnel", lambda t, priv="": (False, "No space left") if fails else (True, "Saved"))
    app = _bare(monkeypatch, wg_tunnels=[t])
    monkeypatch.delenv("SSH_CONNECTION", raising=False)
    monkeypatch.setattr(app, "_wg_selected", lambda *a, **k: t)
    monkeypatch.setattr(app, "refresh_wg_page", lambda: None)
    monkeypatch.setattr(BM, "local_lan_networks", lambda: ["192.168.1.0/24"])
    app._wg_routing()
    modal, cb = app.windows[-1]
    cb(_answers(modal, dns="10.9.0.1"))
    assert t["routing"]["killswitch"] and sh
    head = ("ip link set lo up; ip link add eth9 type dummy || exit 9; ip addr add 192.168.1.50/24 dev eth9; ip link set eth9 up; "
            "ip route add default via 192.168.1.1\n" + "\n".join(x for x in BM.wg_user_rules(t)[0] if "%i" not in x) + "\n")
    ask = "\nfor a in 9.9.9.9 192.168.1.7; do ip route get $a uid 0 >/dev/null 2>&1 && echo open || echo blocked; done\n"
    out = _inside(head + ask + "\n".join(sh) + ask, tmp_path)
    if out.returncode == 9:
        pytest.skip("no private network here")
    assert out.stdout.split() == ["blocked", "open"] * 2, out.stdout + out.stderr
    # (turned off: gone)
    if not fails:
        sh.clear()
        app._wg_routing()
        modal, cb = app.windows[-1]
        cb(_answers(modal, kill=False, users=""))
        out = _inside(head + "\n".join(sh) + ask, tmp_path)
        assert out.stdout.split() == ["open", "open"], out.stdout + out.stderr


def _deploy(monkeypatch, tmp_path, rc, apply=lambda t, priv="": (True, "ok"), **answers):
    old = {"name": "nas", "public_key": "OLD", "allowed_ips": "10.8.0.5/32", "host_key": "K"}
    t = {"name": "wg0", "role": "server", "address": "10.8.0.1/24", "listen_port": 51820, "public_key": "S", "peers": [old]}
    app = _bare(monkeypatch, wg_tunnels=[t])
    app.sshc_hosts = [{"host": "nas", "user": "alex"}]
    app.calls = []
    for n, f in {"_wg_selected": lambda *a, **k: t, "refresh_wg_page": lambda: None, "_remote_key": lambda h: "K",
                 "_remote_close": lambda h: None, "suspend": lambda: BM.contextlib.nullcontext()}.items():
        monkeypatch.setattr(app, n, f)
    monkeypatch.setattr("builtins.input", lambda *a: "")
    monkeypatch.setattr(BM, "ssh_host_problem", lambda h: None)
    monkeypatch.setattr(BM, "apply_wg_tunnel", apply)
    monkeypatch.setattr(BM, "wg_genkey", lambda: ("P", "NEW"))
    monkeypatch.setattr(BM, "WG_CLIENT_DIR", tmp_path / "clients")
    monkeypatch.setattr(BM, "remote_ssh", lambda h, cmd, **k: (app.calls.append(cmd), ["sh", "-c", "exit 0" if "cat >" in cmd else f"exit {rc}"])[1])
    app._wg_deploy()
    modal, cb = app.windows[-1]
    assert _answers(modal)["again"] == "now"
    cb(_answers(modal, h0=True, endpoint="vpn.example.com:51820", **answers))
    return app, t


def test_deploy_has_no_third_state(monkeypatch, tmp_path):
    """The owner's choice 2: restart it now with the new key, or not now = nothing changes, the old key on both sides."""
    app, t = _deploy(monkeypatch, tmp_path, 0)
    assert [p["public_key"] for p in t["peers"]] == ["NEW"] and app.calls[-1].endswith("bm wg0 1 1 NEW 1")
    for rc in (8, 9):      # (not now; it didn't start with the new one, and the old one is back)
        app, t = _deploy(monkeypatch, tmp_path, rc, again="later")
        assert app.calls[-1].endswith("bm wg0 1 1 NEW 0")
        assert [p["public_key"] for p in t["peers"]] == ["OLD"] and "0 of 1" in app.said[-1]
        assert len(list((tmp_path / "clients").iterdir())) == 1, "and the new key's file is gone (the first deploy's stays)"


def test_deploy_contacts_nobody_when_this_side_fails(monkeypatch, tmp_path):
    """r2-wireguard-remote-7: /etc/wireguard couldn't be written; every host got its new key all the same, and was cut off."""
    app, t = _deploy(monkeypatch, tmp_path, 0, apply=lambda t, priv="": (False, "No space left"))
    assert not app.calls and [p["public_key"] for p in t["peers"]] == ["OLD"]
    assert "No space left" in app.said[-1] and "No host was contacted" in app.said[-1]
    assert not list((tmp_path / "clients").iterdir())
    # (and at the end: it's said, not hidden in the last line)
    n = []
    app, t = _deploy(monkeypatch, tmp_path, 0, apply=lambda t, priv="": (n.append(1), (len(n) < 2, "No space left"))[1])
    assert "couldn't take the result over" in app.said[-1]


def _install(tmp_path, *args, up=True, conf="[Interface]\n# made by backupmanager\nKEY OLD\n", starts=True, unit=True):
    """The remote script with a "wg0" that may run already → (exit code, config there, what was run, output)."""
    home, b, etc, net = (tmp_path / x for x in ("h", "b", "etc", "net"))
    for d in (home, b, etc, net):
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir()
    log = tmp_path / "log"
    log.write_text("")
    if up:
        (net / "wg0").mkdir()
    if conf:
        (etc / "wg0.conf").write_text(conf)
    _bin(b, "sudo", 'exec "$@"\n')
    _bin(b, "wg", "exit 0\n")
    _bin(b, "wg-quick", f'echo "wg-quick $*" >> {log}; [ "$1" != down ] || rmdir {net}/wg0\n')
    # (a service that only starts where nothing runs beside it, and with the new config only when "starts")
    _bin(b, "systemctl", f"""echo "$*" >> {log}
        case "$1" in is-active) {'exit 0' if unit else 'exit 3'};;
        restart) {'' if unit else f'[ ! -e {net}/wg0 ] || exit 1'}
          rm -rf {net}/wg0; grep -q "KEY OLD" {etc}/wg0.conf || {'true' if starts else 'exit 1'}; mkdir {net}/wg0;; esac\n""")
    (home / ".bm-wg-wg0.conf").write_text("[Interface]\n# made by backupmanager\nKEY NEW\n")
    sh = BM.WG_REMOTE_INSTALL.replace("/etc/wireguard", str(etc)).replace("/sys/class/net", str(net))
    r = subprocess.run(["sh", "-c", sh, "bm", "wg0", *args], capture_output=True, text=True, timeout=30,
                       env={**os.environ, "HOME": str(home), "PATH": f"{b}:{os.environ['PATH']}"})
    assert not (home / ".bm-wg-wg0.conf").exists(), "the private key never stays in the home folder there"
    there = (etc / "wg0.conf").read_text() if (etc / "wg0.conf").exists() else ""
    return types.SimpleNamespace(rc=r.returncode, key=there.split("KEY ")[-1].strip() if there else "", log=log.read_text(),
                                 up=(net / "wg0").exists(), said=r.stdout + r.stderr, noted=(home / ".bm-wg-wg0.installed").exists())


def test_the_remote_script_has_no_third_state(tmp_path):
    for start in ("0", "1"):
        x = _install(tmp_path, start, "0", "K", "0")
        assert (x.rc, x.key, x.log, x.noted) == (8, "OLD", "", False), x      # (not now: nothing touched)
        x = _install(tmp_path, start, "0", "K", "1")
        assert (x.rc, x.key, x.up) == (0, "NEW", True) and "restart wg-quick@wg0" in x.log and ("enable" in x.log) == (start == "1"), x
        x = _install(tmp_path, start, "0", "K", "1", unit=False)      # (started by hand with wg-quick)
        assert (x.rc, x.key, x.up) == (0, "NEW", True) and "wg-quick down wg0" in x.log, x
        x = _install(tmp_path, start, "0", "K", "1", starts=False)      # (the new one doesn't start: the old one back)
        assert (x.rc, x.key, x.up, x.noted) == (9, "OLD", True, False), x
        x = _install(tmp_path, start, "0", "K", "1", conf="")      # (NetworkManager's own wg0: not ours to take down)
        assert (x.rc, x.key, x.up, x.log) == (7, "", True, ""), x
    x = _install(tmp_path, "0", "0", "K", "0", up=False)      # (not running: the new key counts from its first start)
    assert (x.rc, x.key, x.up) == (0, "NEW", False)


async def test_an_import_keeps_out_the_servers_it_can_find(bm, monkeypatch, tmp_path):
    """One server's name that can't be looked up took every server's address off the list, the gateway's too: the tunnel swallowed its
    own packets. And a server with an IPv6 address was called "none, couldn't be looked up"."""
    monkeypatch.setattr(bm, "resolve_targets", lambda x: ([], "no") if "office" in x else ([f"{x}/128" if ":" in x else f"{x}/32"], "") if x
                        else ([], ""))
    assert bm.wg_endpoint_ips([{"endpoint": "office.example.com:1"}, {"endpoint": "203.0.113.9:1"}]) == (["203.0.113.9/32"], "office.example.com")
    monkeypatch.setattr(bm, "wg_ssh_client", lambda: "198.51.100.7")
    monkeypatch.setattr(bm, "wg_via_tunnel", lambda c, t: False)
    monkeypatch.setattr(bm, "wg_pubkey", lambda p: "PUB")
    app, done = _bare(monkeypatch, wg_tunnels=[]), []
    monkeypatch.setattr(app, "_wg_finish_new", lambda t, priv, start, boot, fw, note: done.append((t, note)))
    f = tmp_path / "vpn.conf"
    for first, second in (("office.example.com", "203.0.113.9"), (None, "[2001:db8::9]")):
        f.write_text("[Interface]\nPrivateKey = x\nAddress = 10.8.0.2/24\n" + (f"[Peer]\nPublicKey = A\nAllowedIPs = 10.20.0.0/16\n"
                     f"Endpoint = {first}:51820\n" if first else "") + f"[Peer]\nPublicKey = B\nAllowedIPs = 0.0.0.0/0\nEndpoint = {second}:51820\n")
        app._wg_import()
        modal, cb = app.windows[-1]
        cb(_answers(modal, file=str(f), start=False, boot=False))
        t, note = done[-1]
        assert ("couldn't be looked up" in note) == bool(first), note
        if first:
            assert "office.example.com" in note and t["routing"]["exclude"] == ["198.51.100.7/32", "203.0.113.9/32"]
            assert not bm.wg_covers(t["peers"][1]["allowed_ips"], "203.0.113.9") and t["peers"][0]["allowed_ips"] == "10.20.0.0/16"


def _links(monkeypatch, exist=("enp6s0", "bridge0", "wg0", "wg1", "docker0", "veth12", "virbr0", "vnet9", "lo", "office")):
    """A computer like the owner's server: its address on a bridge, tunnels, containers and VMs beside it."""
    addrs = {"bridge0": "192.168.1.4", "wg1": "10.8.0.1", "virbr0": "192.168.122.1", "lo": "127.0.0.1"}

    def run(cmd, timeout=0, **k):
        if cmd == ["ip", "-4", "-j", "route", "show", "default"]:
            return 0, json.dumps([{"dst": "default", "dev": "bridge0"}])
        if cmd == ["ip", "-j", "link", "show"]:
            return 0, json.dumps([{"ifname": n} for n in exist])
        if cmd[:5] == ["ip", "-j", "link", "show", "type"]:
            return 0, json.dumps([{"ifname": "office"}] if cmd[-1] == "wireguard" else [])
        if cmd == ["ip", "-4", "-j", "addr", "show"]:
            return 0, json.dumps([{"ifname": n, "addr_info": [{"local": a, "prefixlen": 24}]} for n, a in addrs.items()])
        return 1, ""
    monkeypatch.setattr(BM, "_run_quiet", run)
    monkeypatch.setattr(BM, "wg_iface_up", lambda name: name in exist)


def test_nat_is_picked_from_this_computers_own_interfaces(monkeypatch):
    """The owner, 2026-12-21: NAT was set to br0 on a server whose interface is bridge0 — typed, never checked, and NAT
    did nothing. The list holds this computer's real networks, the way to the internet first; never a tunnel (by name
    or by kind), a container's, a VM's or loopback."""
    _links(monkeypatch)
    ch = BM.nat_iface_choices()
    assert [n for _l, n in ch] == ["bridge0", "enp6s0"]
    assert "192.168.1.4/24" in ch[0][0] and "internet" in ch[0][0] and "no IPv4 address" in ch[1][0]
    assert [n for _l, n in BM.nat_iface_choices(keep="vnet9")][-1] == "vnet9"     # (the saved one is always there)
    assert BM.nat_iface_problem("bridge0") is None
    assert "no network interface called br0" in BM.nat_iface_problem("br0")
    assert BM.nat_iface_problem("a b") and BM.nat_iface_problem("")


def test_nat_interface_in_the_forms(monkeypatch):
    """New server: the list, its first entry chosen; a name that isn't there refused. ⚙ Settings: a server's NAT can be
    changed later, and a tunnel saved with a missing name opens on ✏️ with that name, refused until it's fixed."""
    _links(monkeypatch)
    monkeypatch.setattr(BM.shutil, "which", lambda x: "/usr/sbin/" + x)
    app = _bare(monkeypatch, wg_tunnels=[])
    monkeypatch.setattr(app, "_wg_finish_new", lambda t, *a: app.state["wg_tunnels"].append(t))
    monkeypatch.setattr(BM, "wg_genkey", lambda: ("priv", "pub"))
    app._wg_new_server()
    modal, cb = app.windows[-1]
    v = _answers(modal)
    assert v["wan"] == "bridge0"
    router = "makes this computer a router"     # (a network change: said in both forms, review 2026-12-28)
    assert any(router in str(f.get("value")) for f in modal.fields if f["kind"] == "note")
    validate = modal.validate
    assert validate(_answers(modal, nat=True)) is None
    assert "br0" in validate(_answers(modal, nat=True, wan="__other", wan_other="br0"))
    assert validate(_answers(modal, nat=False, wan="__other", wan_other="br0")) is None    # (no NAT: not asked)
    cb(_answers(modal, nat=True))
    t = app.state["wg_tunnels"][-1]
    assert t["nat"] and t["wan"] == "bridge0"
    # a tunnel saved with a name that isn't here: ⚙ Settings opens on ✏️ with it, and takes the right one
    t["wan"] = "br0"
    monkeypatch.delenv("SSH_CONNECTION", raising=False)
    monkeypatch.setattr(app, "_wg_selected", lambda *a, **k: t)
    monkeypatch.setattr(app, "refresh_wg_page", lambda: None)
    monkeypatch.setattr(app, "_prime_sudo", lambda *a, **k: True)
    monkeypatch.setattr(BM, "apply_wg_tunnel", lambda t, priv="": (True, "ok"))
    app._wg_settings()
    modal, cb = app.windows[-1]
    v = _answers(modal)
    assert (v["wan"], v["wan_other"], v["nat"]) == ("__other", "br0", True)
    assert any(router in str(f.get("value")) for f in modal.fields if f["kind"] == "note")
    validate = modal.validate
    assert "br0" in validate(v)
    cb(_answers(modal, wan="bridge0"))
    assert t["wan"] == "bridge0" and t["nat"]
    assert BM.wg_nat_rules(t)[0][1].endswith("-o bridge0 -j MASQUERADE")
