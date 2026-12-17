"""Round 9 of the microscope review, batch 2, area remote-firewall: the order of ufw's rules, scp, WireGuard, SSH keys, shares.
Every test runs the thing itself: the function, the script, or the app without a screen."""
import copy
import os
import shutil
import subprocess
import types

import pytest

from conftest import load_bm
from test_round8_remote_app import _answers, _bare, _bin, _inside, _run_fw

BM = load_bm()
App = BM.BackupManagerApp
BAN = "203.0.113.5"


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


def test_rules_that_cannot_be_read(monkeypatch):
    """Not read is never "no rules": a limit doesn't go above a ban nobody saw, and it's said."""
    answers = {"user.rules": (0, "### RULES ###\n### tuple ### deny any any 0.0.0.0/0 any 203.0.113.5 in\n"), "user6.rules": (1, "no")}
    monkeypatch.setattr(BM, "_run_quiet", lambda c, **k: answers[os.path.basename(c[-1])])
    assert BM.ufw_read_rules("/nonexistent") is None
    plan = BM.ufw_place_all(None, [("limit", "22", "tcp", "", "")])
    assert [c[1] for c in plan["cmds"]] == ["limit"] and "couldn't be read" in plan["notes"][0]
    answers["user6.rules"] = (0, "### RULES ###\n")
    assert BM.ufw_rule_says(BM.ufw_read_rules("/nonexistent")[4][0]) == f"deny any from {BAN}/32"
