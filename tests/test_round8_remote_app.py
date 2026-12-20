"""Round 8 of the microscope review, area remote-app: firewall, scp, WireGuard, SSH hosts and hardening, the restic queue.
Every test runs the thing itself: the function, the script, or the app without a screen."""
import asyncio
import json
import os
import shutil
import subprocess
import textwrap
import time
import types

import pytest

from conftest import load_bm

BM = load_bm()
App = BM.BackupManagerApp


def _bin(folder, name, text):
    folder.mkdir(exist_ok=True)
    f = folder / name
    f.write_text("#!/bin/sh\n" + textwrap.dedent(text))
    f.chmod(0o755)
    return f


def _bare(monkeypatch, **state):
    """The app, not started: windows it opens are kept as (window, what happens with its answer)."""
    app = App()
    app.state = {**json.loads(json.dumps(BM.DEFAULT_STATE)), **state}
    app.windows, app.said = [], []
    monkeypatch.setattr(app, "push_screen", lambda m, cb=None, **k: app.windows.append((m, cb)))
    monkeypatch.setattr(app, "set_status", lambda t: app.said.append(t))
    monkeypatch.setattr(app, "_result", lambda title, ok, text: app.said.append(text))
    monkeypatch.setattr(app, "_prime_sudo", lambda: True)
    monkeypatch.setattr(app, "require_dep_ids", lambda *a, **k: True)      # (WireGuard isn't on every computer these run on)
    monkeypatch.setattr(BM, "save_state", lambda st: None)
    return app


def _answers(modal, **changed):
    """What the form gives when only these fields are touched."""
    out = {f["id"]: f.get("value") for f in modal.fields if f.get("id")}
    assert set(changed) <= set(out), (changed, out)
    return {**out, **changed}


def _inside(script, tmp_path, **env):
    """Run a script as "root" of a private view of the system (own network, own /run)."""
    if not shutil.which("unshare") or subprocess.run(["unshare", "-rnm", "true"], capture_output=True).returncode:
        pytest.skip("needs unshare with user namespaces")
    f = tmp_path / "inside.sh"
    f.write_text(script)
    return subprocess.run(["unshare", "-rnm", "bash", str(f)], capture_output=True, text=True, timeout=200,
                          env={**os.environ, "LC_ALL": "C", "PATH": "/usr/sbin:/usr/bin:/sbin:/bin", **env})


# ------------------------------------------------------------------------------------------------ firewall

def _ufw(tmp_path, cmds):
    """The commands, run by the real ufw in a private network; returns its rules, first to last."""
    if not (shutil.which("ufw") or os.path.exists("/usr/sbin/ufw")) or not os.path.isdir("/usr/share/ufw/iptables"):
        pytest.skip("needs ufw")
    sh = ["mount -t tmpfs t /run && mkdir /run/u && cp -r /usr/share/ufw/iptables/*.rules /usr/share/ufw/ufw.conf /run/u/ || exit 9",
          "cp -r /etc/ufw/applications.d /etc/ufw/*.init /run/u/ 2>/dev/null; mount --bind /run/u /etc/ufw || exit 9",
          "ufw --force enable || exit 9"]
    for c in cmds:
        sh.append(BM.shlex.join(c) + ' || echo "FAILED: $?"')
    sh += ["echo ===", "ufw status numbered"]
    r = _inside("\n".join(sh), tmp_path)
    if r.returncode == 9 or "===" not in r.stdout:
        pytest.skip("ufw can't run in a private network here: " + (r.stderr or r.stdout)[-200:])
    said, rules = r.stdout.split("===", 1)
    assert "FAILED" not in said, said + r.stderr
    return said, [" ".join(ln.split("]", 1)[1].split()) for ln in rules.splitlines() if ln.startswith("[")]


@pytest.mark.parametrize("action,word", [("deny", "DENY IN"), ("reject", "REJECT IN"), ("limit", "LIMIT IN")])
def test_a_block_replaces_the_rule_that_opened_the_port(tmp_path, action, word):
    """remote-app-1: ufw answered "Skipping inserting existing rule", exit 0, and the port stayed open."""
    cmds = [*BM.ufw_rule_cmds("allow", "8080", "tcp", ""), *BM.ufw_rule_cmds(action, "8080", "tcp", "", "mine")]
    said, rules = _ufw(tmp_path, cmds)
    v4 = [x for x in rules if "v6" not in x]
    assert len(v4) == 1 and v4[0].startswith(f"8080/tcp {word} Anywhere"), rules
    assert "Skipping inserting" not in said


def test_the_same_block_again_goes_to_the_top(tmp_path):
    """remote-app-x1: an identical deny below a narrower allow stayed below it."""
    cmds = [["ufw", "allow", "proto", "tcp", "from", "192.168.1.0/24", "to", "any", "port", "8080"], ["ufw", "deny", "8080/tcp"],
            *BM.ufw_rule_cmds("deny", "8080", "tcp", "")]
    _said, rules = _ufw(tmp_path, cmds)
    assert rules[0].startswith("8080/tcp DENY IN Anywhere") and "192.168.1.0/24" in rules[1], rules


def test_a_service_name_with_a_sender(tmp_path):
    """remote-app-13: "http" only from a network was asked for as an app profile, which ufw doesn't have."""
    cmds = BM.ufw_rule_cmds("allow", "http", "tcp", "192.168.1.0/24", "", ["OpenSSH", "Samba"])
    _said, rules = _ufw(tmp_path, cmds)
    assert rules == ["80/tcp ALLOW IN 192.168.1.0/24"]
    assert BM.ufw_rule_cmds("allow", "samba", "tcp", "10.0.0.0/8", "", ["Samba"])[0][-2:] == ["app", "samba"]


def _run_fw(monkeypatch, cmds, answers):
    ran, shown = [], []

    def sudo(*c, timeout=20):
        ran.append(list(c))
        return next((a for k, a in answers if k in " ".join(c)), (0, ""))
    monkeypatch.setattr(BM, "_sudo_out", sudo)
    monkeypatch.setattr(BM, "fw_backup", lambda t: "/nonexistent")
    monkeypatch.delenv("SSH_CONNECTION", raising=False)
    app = _bare(monkeypatch)
    monkeypatch.setattr(app, "call_from_thread", lambda fn, *a: fn(*a))
    monkeypatch.setattr(app, "_fw_after", lambda title, rc, out, backup: shown.append((rc, out)))
    App._fw_run_worker.__wrapped__(app, "t", cmds)
    return ran, shown[0]


def test_a_skipped_rule_is_a_failure_and_the_old_one_comes_back(monkeypatch):
    cmds = BM.ufw_rule_cmds("deny", "8080", "tcp", "")
    _ran, (rc, out) = _run_fw(monkeypatch, cmds, [("prepend", (0, "Skipping inserting existing rule"))])
    assert rc != 0 and "NOT added" in out
    ran, (rc, _out) = _run_fw(monkeypatch, cmds, [("delete limit", (0, "Rule deleted\nRule deleted (v6)")),
                                                  ("delete", (0, "Could not delete non-existent rule")),
                                                  ("prepend deny", (1, "ERROR: problem running"))])
    assert rc == 1 and ran[-1] == ["ufw", "limit", "proto", "tcp", "from", "any", "to", "any", "port", "8080"]
    assert len(ran) == len(cmds) + 1
    # (ufw that's off says "Rules updated" instead)
    ran, (rc, _out) = _run_fw(monkeypatch, cmds, [("delete allow", (0, "Rules updated\nRules updated (v6)")),
                                                  ("delete", (0, "Could not delete non-existent rule")),
                                                  ("prepend deny", (1, "ERROR: problem running"))])
    assert rc == 1 and ran[-1] == ["ufw", "allow", "proto", "tcp", "from", "any", "to", "any", "port", "8080"]


def test_add_rule_form_runs_those_commands(monkeypatch):
    app = _bare(monkeypatch)
    monkeypatch.delenv("SSH_CONNECTION", raising=False)
    ran = []
    monkeypatch.setattr(app, "_fw_run", lambda title, cmds, **k: ran.extend(cmds))
    app._ufw_add({"ufw": "active", "ufw_apps": ["Samba"]})
    modal, cb = app.windows[-1]
    v = _answers(modal, action="deny", port="8080")
    assert modal.validate(v) is None
    cb(v)
    assert ran[-1][:3] == ["ufw", "prepend", "deny"] and ["ufw", "--force", "delete", "allow"] in [c[:4] for c in ran]


def test_defaults_form_changes_only_what_you_change(monkeypatch, tmp_path):
    """remote-app-14: it opened at deny / allow / low, whatever was set, and wrote all three."""
    now = BM.ufw_settings("Status: active\nLogging: on (high)\nDefault: deny (incoming), deny (outgoing), disabled (routed)\n")
    assert now == {"in": "deny", "out": "deny", "log": "high"}
    assert BM.ufw_settings("Logging: off\nDefault: reject (incoming), allow (outgoing), deny (routed)\n") == \
        {"in": "reject", "out": "allow", "log": "off"}
    (tmp_path / "etc/default").mkdir(parents=True)
    (tmp_path / "etc/ufw").mkdir()
    (tmp_path / "etc/default/ufw").write_text('# DEFAULT_INPUT_POLICY="x"\nDEFAULT_INPUT_POLICY="DROP"\nDEFAULT_OUTPUT_POLICY="ACCEPT"\n')
    (tmp_path / "etc/ufw/ufw.conf").write_text("ENABLED=no\nLOGLEVEL=medium\n")
    assert BM.ufw_settings("Status: inactive\n", str(tmp_path)) == {"in": "deny", "out": "allow", "log": "medium"}
    app = _bare(monkeypatch)
    monkeypatch.delenv("SSH_CONNECTION", raising=False)
    ran = []
    monkeypatch.setattr(app, "_fw_run", lambda title, cmds, **k: ran.extend(cmds))
    app._ufw_defaults({"ufw": "active", "ufw_now": now})
    modal, cb = app.windows[-1]
    cb(_answers(modal))
    assert ran == [] and "Nothing to change" in app.said[-1]
    cb(_answers(modal, log="low"))
    assert ran == [["ufw", "logging", "low"]]
    app._ufw_defaults({"ufw": "active"})      # (nothing known: nothing is touched by itself)
    modal, cb = app.windows[-1]
    ran.clear()
    cb(_answers(modal))
    assert ran == []


@pytest.mark.parametrize("cat,where,unit", [
    ("ExecStart=/usr/bin/iptables-restore /etc/iptables/iptables.rules", "/etc/iptables/iptables.rules", "iptables.service"),
    ("ExecStart=/usr/libexec/iptables/iptables.init start", "/etc/sysconfig/iptables", "iptables.service"),
    ("", "/etc/iptables/rules.v4", "")])
def test_iptables_rules_go_where_they_are_loaded_from(monkeypatch, tmp_path, cat, where, unit):
    """remote-app-10: always /etc/iptables/rules.v4, which Fedora and Arch never load — and it said Done."""
    monkeypatch.setattr(BM.shutil, "which", lambda n, *a, **k: None)
    monkeypatch.setattr(BM, "_quiet_out", lambda cmd, timeout=10: cat)
    monkeypatch.setattr(BM, "run_systemctl_system_enabled", lambda u: False)
    plan = BM.ipt_save_plan()
    monkeypatch.undo()
    assert plan["unit"] == unit and not plan["on"]
    b = tmp_path / "bin"
    _bin(b, "iptables-save", "echo four\n")
    _bin(b, "ip6tables-save", "echo six; exit ${SIX:-0}\n")
    _bin(b, "restorecon", "exit 0\n")
    sh = plan["cmds"][0][2].replace("/etc/", f"{tmp_path}/etc/")
    run = lambda **e: subprocess.run(["sh", "-c", sh], env={**os.environ, "PATH": f"{b}:{os.environ['PATH']}", **e},  # noqa: E731
                                     capture_output=True, text=True)
    r = run()
    f = tmp_path / where.lstrip("/")
    assert r.returncode == 0 and f.read_text() == "four\n", r
    six = next(x for x in f.parent.iterdir() if x != f)
    r = run(SIX="1")
    assert r.returncode != 0 and six.read_text() == "six\n" and len(list(f.parent.iterdir())) == 2, "a failed save keeps the old file"
    app = _bare(monkeypatch)
    asked = []
    monkeypatch.setattr(app, "_confirm", lambda t, body, *a, **k: asked.append(body))
    app._ipt_save({"ufw": "inactive", "firewalld": False, "ipt_save": plan})
    assert "after a restart the" in asked[0] and (("systemctl enable iptables" in asked[0]) == bool(unit))
    app._ipt_save({"ufw": "inactive", "firewalld": False, "ipt_save": {**plan, "unit": "x.service", "on": True}})
    assert "loads again at every start" in asked[1]


# ------------------------------------------------------------------------------------------------ scp

async def _scp(bm, monkeypatch, tmp_path, script, until):
    b = tmp_path / "bin"
    _bin(b, "scp", script)
    monkeypatch.setenv("PATH", f"{b}:{os.environ['PATH']}")
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(0.3)
        monkeypatch.setattr(app, "_scp_size", lambda h, path, remote: 0)
        app.state["scp_history"] = []
        app._scp_run({"host": "nas", "user": "alex", "port": "22"}, "down", "/srv/x", str(tmp_path), {})
        e = app.state["scp_history"][-1]
        for _ in range(150):
            await pilot.pause(0.1)
            if until(app, e):
                break
        await pilot.pause(0.3)
        return app, dict(e)


async def test_scp_with_many_errors_ends(bm, monkeypatch, tmp_path):
    """remote-app-4: after 64 KB of "Permission denied" scp waited for ever for somebody to read them."""
    app, e = await _scp(bm, monkeypatch, tmp_path,
                        'i=0; while [ $i -lt 3000 ]; do echo "scp: /srv/x/file-$i: Permission denied" >&2; i=$((i+1)); done\n'
                        'touch "$(dirname "$0")/../ended"; exit 1\n', lambda app, e: e["result"] != "⏳")
    assert (tmp_path / "ended").exists() and e["result"] == "❌"


async def test_scp_that_cannot_start_is_written_down(bm, monkeypatch, tmp_path):
    real = subprocess.Popen

    def popen(args, *a, **k):
        if args and args[0] == "scp":
            raise FileNotFoundError(2, "No such file")
        return real(args, *a, **k)
    monkeypatch.setattr(bm.subprocess, "Popen", popen)
    app, e = await _scp(bm, monkeypatch, tmp_path, "exit 0\n", lambda app, e: e["result"] != "⏳")
    assert e["result"] == "❌" and not app.scp_active


async def test_copies_of_a_closed_window(bm, monkeypatch):
    """remote-app-18: closed during a copy, its row stayed "⏳" for ever, and the scp that went on couldn't be stopped."""
    p = subprocess.Popen(["sleep", "60"])
    try:
        row = {"when": 1, "dir": "down", "host_label": "nas", "target": "nas", "src": "/a", "dst": "/b", "result": "⏳"}
        st = json.loads(bm.STATE_FILE.read_text())
        st["scp_history"] = [{**row, "id": "old"}, {**row, "id": "gone", "app_proc": [os.getpid(), 1], "proc": []},
                             {**row, "id": "runs", "app_proc": [], "proc": bm.proc_stamp(p.pid)},
                             {**row, "id": "other", "app_proc": bm.proc_stamp(os.getpid())}]
        bm.STATE_FILE.write_text(json.dumps(st))
        app = bm.BackupManagerApp()
        async with app.run_test(size=(160, 50)) as pilot:
            await pilot.pause(0.3)
            app._switch_to_view("view-scp")
            await pilot.pause(0.3)
            app.refresh_scp_page()
            got = {e["id"]: e["result"] for e in app.state["scp_history"]}
            assert got["old"] == got["gone"] == "❔ the app was closed" and got["runs"] == got["other"] == "⏳", got
            monkeypatch.setattr(app, "_table_row", lambda *a: next(e for e in app.state["scp_history"] if e["id"] == "runs"))
            monkeypatch.setattr(app, "_confirm", lambda t, b, ok, fn, *a, **k: fn())
            menu = app._scp_row_menu()
            assert "Stop" in menu[0][0]
            menu[0][1]()
            assert p.wait(timeout=10) == -15
    finally:
        if p.poll() is None:
            p.kill()


# ------------------------------------------------------------------------------------------------ the restic queue

class _Proc:
    returncode = 0


def _job(name):
    return {"name": name, "source": "/x", "sources": ["/x"], "repo": f"/r/{name}", "password_file": "/p", "schedule": "manual"}


async def _queues(bm, monkeypatch, body):
    """Run body(app, ran, gates) with a runner that waits for gates[job]."""
    app = bm.BackupManagerApp()
    ran, texts = [], []
    gates: dict = {}
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause(0.3)

        async def runner(title, cmd, env, log_dir, slug, restic=False, job_key="", **k):
            run = {"title": title, "job_key": job_key, "cancelled": False, "proc": _Proc(), "modal": None}
            app._running_jobs = getattr(app, "_running_jobs", []) + [run]
            ran.append(slug)
            if slug in gates:
                await gates[slug].wait()
            return (130 if run["cancelled"] else 0), ""
        monkeypatch.setattr(app, "_run_backup_with_progress", runner)
        monkeypatch.setattr(bm, "generate_restic_backup_files", lambda *a, **k: (True, ""))
        monkeypatch.setattr(bm, "generate_engine_backup_files", lambda *a, **k: (True, ""))
        monkeypatch.setattr(app, "_show_text", lambda t, x: texts.append(x))
        await body(app, pilot, gates)
        await pilot.pause(0.5)
    return ran, texts


@pytest.mark.parametrize("engine", ["restic", "borg"])
async def test_a_second_backup_now_keeps_the_first_queue(bm, monkeypatch, engine):
    """remote-app-3: "Back up this job now" on d cancelled the queue a, b, c: b and c never ran, unsaid."""
    async def body(app, pilot, gates):
        go = (lambda js: app._run_restic_queue([(_job(n), "r") for n in js])) if engine == "restic" else \
            (lambda js: app._run_engine_queue(engine, [_job(n) for n in js]))
        gates["a"] = asyncio.Event()
        go("abc")
        await pilot.pause(0.3)
        go("d")
        await pilot.pause(0.3)
        gates["a"].set()
    ran, texts = await _queues(bm, monkeypatch, body)
    assert sorted(ran) == ["a", "b", "c", "d"] and "✅ c" in texts[0]


@pytest.mark.parametrize("engine", ["restic", "borg"])
async def test_a_cancelled_queue_stops_also_when_another_task_started(bm, monkeypatch, engine):
    """remote-app-11: the cancel was looked up in the task started last: "❌ a (exit 130)", and b and c still ran."""
    async def body(app, pilot, gates):
        gates["a"] = asyncio.Event()
        app._run_restic_queue([(_job(n), "r") for n in "abc"]) if engine == "restic" else \
            app._run_engine_queue(engine, [_job(n) for n in "abc"])
        await pilot.pause(0.3)
        app._running_jobs[0]["cancelled"] = True
        app._running_jobs.append({"title": "another", "job_key": "kopia:z", "cancelled": False, "proc": _Proc()})
        gates["a"].set()
    ran, texts = await _queues(bm, monkeypatch, body)
    assert ran == ["a"] and "⏹ a" in texts[0] and "⏭ c" in texts[0]


async def test_a_queue_closes_only_its_own_window(bm):
    """dismiss() closes what's on top: the first queue, going on to its next job, closed the second one's question."""
    app = bm.BackupManagerApp()
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause(0.3)
        mine, other = bm.BackupProgressModal("a", lambda: None), bm.BackupProgressModal("b", lambda: None)
        app.push_screen(mine)
        app.push_screen(other)
        await pilot.pause(0.3)
        app._queue_close({"modal": mine})
        await pilot.pause(0.3)
        assert app.screen is other and mine in app.screen_stack
        app._queue_close({"modal": other})
        await pilot.pause(0.3)
        assert app.screen is mine
        app._queue_close({})


async def test_a_cancelled_run_always_ends_as_cancelled(bm, monkeypatch, tmp_path):
    """Stopped, a program ends with 143, -15 or 1: a queue that couldn't find the run any more took that for a failure and went on."""
    app = bm.BackupManagerApp()
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause(0.3)
        job = asyncio.create_task(app._run_backup_with_progress(
            "x", ["sh", "-c", "trap 'exit 7' TERM; while :; do sleep 0.1; done"], dict(os.environ), tmp_path, "x", False, detach=False))
        for _ in range(50):
            await pilot.pause(0.1)
            if app.__dict__.get("_running_jobs") and app._running_jobs[-1]["proc"]:
                break
        await pilot.pause(0.5)
        app._running_jobs[-1]["cancel"]()
        rc, _out = await asyncio.wait_for(job, 60)
        assert rc == 130


# ------------------------------------------------------------------------------------------------ WireGuard

def _wg_tools(monkeypatch, tmp_path, links="", nm=""):
    b = tmp_path / "bin"
    _bin(b, "ip", f"case \"$*\" in *'link show type wireguard'*) printf '%s' '{links}';; *) echo '[]';; esac\n")
    _bin(b, "nmcli", f"case \"$*\" in *NAME,TYPE*) printf '%s\\n' '{nm}';; *interface-name*) echo wgnm0;; esac\n")
    monkeypatch.setenv("PATH", f"{b}:{os.environ['PATH']}")


async def test_a_wireguard_folder_nobody_may_look_into(bm, monkeypatch, tmp_path):
    """remote-app-2: /etc/wireguard is root's own (700): looking for wg0.conf in it ended the whole app."""
    _wg_tools(monkeypatch, tmp_path, '[{"ifname": "wg0"}]')

    class Shut(type(tmp_path)):
        def exists(self, **k):
            raise PermissionError(13, "Permission denied", str(self))
    monkeypatch.setattr(bm, "WG_DIR", Shut(tmp_path / "shut"))
    assert [f["name"] for f in bm.wg_find_existing(set())] == ["wg0"]
    # (whatever else goes wrong in there: the page opens)
    monkeypatch.setattr(bm, "wg_find_existing", lambda known: 1 / 0)
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(0.3)
        app._switch_to_view("view-wg")
        app.refresh_wg_page()
        await pilot.pause(0.5)
        assert app.is_running and not app._wg_scanning
        said = []
        monkeypatch.setattr(app, "_prime_sudo", lambda: True)
        monkeypatch.setattr(app, "_result", lambda t, ok, x: said.append(ok))
        app._wg_find()
        assert said == [False]


def test_a_networkmanager_tunnel_is_one_tunnel(monkeypatch, tmp_path):
    """remote-app-15: "Office VPN" on wgnm0 was offered twice, and its row always said down."""
    _wg_tools(monkeypatch, tmp_path, '[{"ifname": "wgnm0"}, {"ifname": "wgown"}]', "Office VPN:wireguard:wgnm0:yes")
    monkeypatch.setattr(BM, "WG_DIR", tmp_path / "none")
    found = {f["name"]: f for f in BM.wg_find_existing(set())}
    assert sorted(found) == ["Office VPN", "wgown"] and found["Office VPN"]["device"] == "wgnm0"
    assert [f["name"] for f in BM.wg_find_existing({"Office VPN"})] == ["wgown"], "also when it was added already"
    # (one saved by an earlier version has no "device")
    assert BM.wg_device({"name": "Office VPN", "source": "NetworkManager"}) == "wgnm0"
    assert BM.wg_device({"name": "wg0"}) == "wg0"


def _routing(monkeypatch, t):
    app = _bare(monkeypatch, wg_tunnels=[t])
    monkeypatch.delenv("SSH_CONNECTION", raising=False)
    monkeypatch.setattr(app, "_wg_selected", lambda *a, **k: t)
    monkeypatch.setattr(app, "refresh_wg_page", lambda: None)
    monkeypatch.setattr(BM, "local_lan_networks", lambda: ["192.168.1.0/24"])
    monkeypatch.setattr(BM, "wg_apply_or_restore", lambda t, before: (True, "ok"))
    app._wg_routing()
    return app.windows[-1]


def test_routing_of_an_imported_tunnel_stays(monkeypatch):
    """remote-app-6: it opened as "Everything"; a new DNS server sent all traffic through the tunnel."""
    t = {"name": "wg5", "role": "client", "address": "10.9.0.2/32", "routing": {"mode": "imported"},
         "peers": [{"public_key": "a", "allowed_ips": "10.9.0.0/24, 10.20.0.0/16"}, {"public_key": "b", "allowed_ips": "10.30.0.0/16"}]}
    modal, cb = _routing(monkeypatch, t)
    v = _answers(modal, dns="10.9.0.1")
    assert modal.validate(v) is None
    cb(v)
    assert [p["allowed_ips"] for p in t["peers"]] == ["10.9.0.0/24, 10.20.0.0/16", "10.30.0.0/16"]
    assert t["dns"] == "10.9.0.1" and t["routing"]["mode"] == "imported"
    # (only for some users: their routes are the imported networks)
    up, _down = BM.wg_user_rules({**t, "routing": {**t["routing"], "users": ["root"]}})
    assert any("route replace 10.30.0.0/16 dev" in x for x in up)
    # remote-app-16: a /32 has no network of its own to send
    assert "only this computer's own" in modal.validate(_answers(modal, mode="tunnel"))
    modal, _cb = _routing(monkeypatch, {**t, "address": "10.9.0.2/24", "routing": {"mode": "tunnel"}})
    assert _answers(modal)["mode"] == "tunnel" and modal.validate(_answers(modal)) is None


def test_a_new_client_needs_the_tunnels_network(monkeypatch):
    """remote-app-16: with 10.8.0.2 or 10.8.0.2/32 the tunnel came up and carried nothing."""
    app = _bare(monkeypatch)
    monkeypatch.setattr(app, "_wg_free_name", lambda: "wgx")
    app._wg_new_client()
    modal, _cb = app.windows[-1]
    ok = {"endpoint": "vpn.example.com:51820", "server_key": "A" * 42 + "E="}
    for addr, want in (("10.8.0.2", "10.8.0.2/24"), ("10.8.0.2/32", "10.8.0.2/24"), ("fd00::2/128", "fd00::2/64")):
        assert want in (modal.validate(_answers(modal, address=addr, **ok)) or ""), addr
    assert modal.validate(_answers(modal, address="10.8.0.2/24", **ok)) is None


@pytest.mark.parametrize("rc", [8, 0])
def test_deploy_without_start_keeps_the_running_key(monkeypatch, tmp_path, rc):
    """remote-app-7: the tunnel there went on with its old key, and the server forgot that key: cut off. (Since the owner's choice of
    2026-12-16 "not now", exit 8, changes nothing on either side: the new key isn't kept beside the old one any more.)"""
    old = {"name": "nas", "public_key": "OLD", "allowed_ips": "10.8.0.5/32", "host_key": "K"}
    t = {"name": "wg0", "role": "server", "address": "10.8.0.1/24", "listen_port": 51820, "public_key": "S", "peers": [old]}
    app = _bare(monkeypatch, wg_tunnels=[t])
    app.sshc_hosts = [{"host": "nas", "user": "alex"}]
    monkeypatch.setattr(app, "_wg_selected", lambda *a, **k: t)
    monkeypatch.setattr(app, "refresh_wg_page", lambda: None)
    monkeypatch.setattr(app, "_remote_key", lambda h: "K")
    monkeypatch.setattr(app, "_remote_close", lambda h: None)
    monkeypatch.setattr(app, "suspend", lambda: BM.contextlib.nullcontext())
    monkeypatch.setattr("builtins.input", lambda *a: "")
    monkeypatch.setattr(BM, "ssh_host_problem", lambda h: None)
    monkeypatch.setattr(BM, "apply_wg_tunnel", lambda t, priv="": (True, "ok"))
    monkeypatch.setattr(BM, "wg_genkey", lambda: ("P", "NEW"))
    monkeypatch.setattr(BM, "WG_CLIENT_DIR", tmp_path / "clients")
    monkeypatch.setattr(BM, "remote_ssh", lambda h, cmd, **k: ["sh", "-c", "exit 0" if "cat >" in cmd else f"exit {rc}"])
    app._wg_deploy()
    modal, cb = app.windows[-1]
    cb(_answers(modal, h0=True, start=False, endpoint="vpn.example.com:51820"))
    assert [p["public_key"] for p in t["peers"]] == (["OLD"] if rc == 8 else ["NEW"])
    assert ("0 of 1" if rc == 8 else "1 of 1") in app.said[-1]


def test_the_install_script_says_when_the_old_config_runs_on(tmp_path):
    home, b = tmp_path / "h", tmp_path / "bin"
    home.mkdir()
    for n in ("wg-quick", "wg", "systemctl"):
        _bin(b, n, "exit 0\n")
    _bin(b, "sudo", 'exec "$@"\n')
    (tmp_path / "net" / "wg0").mkdir(parents=True)
    (tmp_path / "etc").mkdir()
    (tmp_path / "etc" / "wg0.conf").write_text("# made by backupmanager\n")
    sh = BM.WG_REMOTE_INSTALL.replace("/etc/wireguard", str(tmp_path / "etc")).replace("/sys/class/net", str(tmp_path / "net"))

    def go(iface, start):
        (home / f".bm-wg-{iface}.conf").write_text("[Interface]\n# made by backupmanager\n")
        return subprocess.run(["sh", "-c", sh, "bm", iface, start, "0", "KEY"], capture_output=True, text=True, timeout=30,
                              env={**os.environ, "HOME": str(home), "PATH": f"{b}:{os.environ['PATH']}"}).returncode
    assert (go("wg0", "0"), go("wg0", "1"), go("wg7", "0")) == (8, 0, 0)
    assert (tmp_path / "etc" / "wg0.conf").exists()


# ------------------------------------------------------------------------------------------------ SSH hosts, hardening

HARD = {"password": "no", "root": "no", "ip_mode": "all", "allow_nets": ["192.168.1.0/24"]}


def test_key_setup_again_keeps_the_hardening_record(monkeypatch):
    """remote-app-5: 🔑 Re-run Key Setup dropped it, and the next hardening took the old limits away."""
    app = _bare(monkeypatch, ssh_hosts=[{"user": "alex", "host": "nas", "port": "22", "key_file": "a", "hardening": dict(HARD)},
                                        {"user": "alex", "host": "pi", "port": "22"}])
    app._record_ssh_host("alex", "nas", "22", "b")
    app._record_ssh_host("alex", "new", "22", "c")
    hosts = app.state["ssh_hosts"]
    assert [h["host"] for h in hosts] == ["nas", "pi", "new"]
    assert hosts[0]["hardening"] == HARD and hosts[0]["key_file"] == "b" and hosts[0]["verified"]


def test_hardening_says_what_the_new_file_takes_away(monkeypatch):
    """remote-app-5 and x2: a host hardened from another computer; "leave as it is" that didn't leave it."""
    conf, _n = BM.build_sshd_dropin({**HARD, "include_me_ip": False}, "alex", "192.168.1.9")
    h = {"user": "alex", "host": "nas", "port": "22"}
    st = BM.parse_harden_status("OPENSSH=9.6\nCLIENT_IP=192.168.1.9\nDROPIN=present\n" +
                                "".join(f"DROPIN_LINE {x}\n" for x in conf.splitlines()))
    app = _bare(monkeypatch, ssh_hosts=[h])
    app._open_harden_form(h, st, "tok", "/tmp/helper")
    modal, cb = app.windows[-1]
    shown = "\n".join(str(f.get("value")) for f in modal.fields)
    assert "no record" in shown and "AllowUsers *@192.168.1.0/24" in shown and "is not changed" not in shown
    v = _answers(modal, max_tries=True)
    assert modal.validate(v) is None
    cb(v)
    preview = "\n".join(str(f.get("value")) for f in app.windows[-1][0].fields)
    for gone in ("PasswordAuthentication no — goes", "PermitRootLogin no — goes", "— goes: the host's own"):
        assert gone in preview, preview
    assert any(ln.startswith("AllowUsers *@192.168.1.0/24") and "goes" in ln for ln in preview.splitlines())
    # nothing taken away: nothing said; a changed value and one under Match are named
    assert BM.sshd_dropin_lost(conf.splitlines(), conf + "MaxAuthTries 3\n") == []
    was = ["PermitRootLogin no", "Match Address 10.0.0.0/8", "    PasswordAuthentication yes", "Match all"]
    assert BM.sshd_dropin_lost(was, "PermitRootLogin prohibit-password\n") == [
        "PermitRootLogin no  →  prohibit-password",
        "PasswordAuthentication yes (for Address 10.0.0.0/8) — goes: the host's own setting counts again"]


def test_the_host_list_says_not_in_force():
    """remote-app-8: "🛡️ keys only, root off" while passwords worked."""
    assert App._hardening_summary(HARD).startswith("🛡️ keys only")
    s = App._hardening_summary({**HARD, "not_in_force": ["passwordauthentication is 'yes', not 'no'"]})
    assert s.startswith("⚠️ NOT") and "keys only" in s and "🛡️" not in s


def test_ctrl_d_at_press_enter(monkeypatch):
    """remote-app-12: it ended the app, after the host was hardened and before that was saved."""
    def no_input(*a):
        raise EOFError
    monkeypatch.setattr("builtins.input", no_input)
    h = {"user": "alex", "host": "nas", "port": "22"}
    app = _bare(monkeypatch, ssh_hosts=[dict(h)])
    monkeypatch.setattr(app, "suspend", lambda: BM.contextlib.nullcontext())
    monkeypatch.setattr(app, "refresh_ssh_page", lambda: None)
    monkeypatch.setattr(app, "refresh_all", lambda: None)
    monkeypatch.setattr(app, "_remote_put", lambda *a: (True, ""))
    monkeypatch.setattr(app, "_remote_sudo", lambda *a: 0)
    monkeypatch.setattr(app, "_remote_run_batch", lambda *a: (0, "OPENSSH=9.6\nAPPLIED=yes\n"))
    app._apply_harden(h, dict(HARD), "PasswordAuthentication no\n", "tok", "/tmp/helper")
    assert app.state["ssh_hosts"][0]["hardening"]["password"] == "no"
    # the key wizard: the hosts it verified are recorded
    (BM.SSH_DIR).mkdir(mode=0o700, parents=True, exist_ok=True)
    pub = BM.SSH_DIR / "id_round8.pub"
    pub.write_text("ssh-ed25519 AAAA x\n")
    monkeypatch.setattr(BM.shutil, "which", lambda n, *a, **k: f"/usr/bin/{n}")
    monkeypatch.setattr(BM.subprocess, "run", lambda *a, **k: types.SimpleNamespace(returncode=0, stdout="SSH_KEY_AUTH_OK", stderr=""))
    monkeypatch.setattr(app, "_offer_rclone_remote", lambda *a, **k: None)
    app._run_ssh_key_wizard({"target": "alex@pi", "port": "22", "selected_pub": str(pub)})
    pub.unlink()
    assert [x["host"] for x in app.state["ssh_hosts"]] == ["nas", "pi"]


def test_forget_a_host_that_comes_from_a_remote(monkeypatch):
    """remote-app-17: "Forgot alex@nas", and the row stayed."""
    app = _bare(monkeypatch)
    monkeypatch.setattr(app, "refresh_ssh_page", lambda: None)
    h = {"user": "alex", "host": "nas", "port": "22", "remote": "nas:"}
    monkeypatch.setattr(app, "_ssh_selected_host", lambda: h)
    app._handle_ssh_button("btn-ssh-forget-del")
    assert "stays in this list" in app.said[-1] and "nas:" in app.said[-1]
    h.pop("remote")
    app._handle_ssh_button("btn-ssh-forget-del")
    assert app.said[-1].startswith("Forgot alex@nas")


def test_health_names_a_changed_host_key(monkeypatch, tmp_path):
    """remote-app-9: "needs a key login", for a computer that answers with another key."""
    f = _bin(tmp_path / "bin", "fakessh", """\
        echo '@    WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED!     @' >&2
        echo 'Password authentication is disabled to avoid man-in-the-middle attacks.' >&2
        echo 'alex@nas: Permission denied (publickey,password).' >&2
        exit 255
        """)
    monkeypatch.setattr(BM, "remote_ssh", lambda *a, **k: [str(f)])
    assert "host key changed" in BM.fetch_health({"host": "nas", "user": "alex"})["error"]


def test_proc_stamp_knows_a_reused_number():
    p = subprocess.Popen(["sleep", "30"])
    s = BM.proc_stamp(p.pid)
    assert BM.proc_still(s) and BM.proc_still(json.loads(json.dumps(s))) and not BM.proc_still([p.pid, s[1] + 1])
    p.kill()
    p.wait()
    time.sleep(0.05)
    assert not BM.proc_still(s) and not BM.proc_still(None) and not BM.proc_still([])
