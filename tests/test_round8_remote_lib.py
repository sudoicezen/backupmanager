"""Round 8, remote-lib: SSH key checks, ~/.ssh/config, WireGuard files, health probes, and the settings' own repair."""
import ipaddress
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest
from conftest import load_bm
from test_screens import close_popups

BM = load_bm()


def _tool(folder: Path, name: str, text: str) -> None:
    folder.mkdir(exist_ok=True)
    (folder / name).write_text("#!/bin/sh\n" + text)
    (folder / name).chmod(0o755)


# --- remote-lib-1: the settings' repair ---
def test_every_advanced_choice_survives_save_and_load(tmp_path, monkeypatch):
    monkeypatch.setattr(BM, "CONFIG_DIR", tmp_path)
    for key, (_q, _why, opts) in BM.ADV_CHOICES.items():
        for _label, value in opts:
            job = {"id": "a", "source": "/srv/a", "dest": "/srv/b", key: value, "keep_extra": True, "keep_deleted_days": 30}
            data = json.loads(json.dumps({"syncs": [job]}))
            assert BM.state_repair_types(data) == [], (key, value)
            assert data["syncs"][0] == job and BM.adv_value(data["syncs"][0], key) == value
    assert not (tmp_path / ".repaired").exists()
    # (a damaged number still becomes "keep everything")
    data = {"restic_jobs": [{"name": "x", "repo": "/r", "source": "/s", "keep_last": "lots"}],
            "syncs": [{"source": "/a", "dest": "/b", "keep_deleted_days": []}]}
    assert BM.state_repair_types(data)
    assert data["restic_jobs"][0]["keep_last"] == -1 and data["syncs"][0]["keep_deleted_days"] == 100000


# --- remote-lib-2, 4, 7: the key check ---
def test_a_files_only_account_is_enough_for_backups_but_not_for_managing(tmp_path, monkeypatch):
    b = tmp_path / "bin"
    monkeypatch.setenv("PATH", f"{b}:{os.environ['PATH']}")
    monkeypatch.setattr(BM, "_SSH_KEY_OK", {})
    _tool(b, "ssh", "cat >/dev/null\necho 'This service allows sftp connections only.' >&2\nexit 1\n")
    assert BM.ssh_policy_problem(["sftp://alex@files.example:2222/srv/r"]) is None
    why = BM.ssh_host_problem({"user": "alex", "host": "files.example", "port": 2222})     # (nor does the easy answer stand for the strict one)
    assert why and "accepts your SSH key" in why and "normal shell" in why
    _tool(b, "ssh", "echo 'alex@other: Permission denied (publickey).' >&2\nexit 255\n")
    assert "doesn't accept an SSH key" in BM.ssh_policy_problem(["sftp:alex@other.example:/srv/r"])


def test_the_key_check_against_a_real_sftp_only_server(tmp_path, monkeypatch):
    sshd = shutil.which("sshd", path=os.environ["PATH"] + ":/usr/sbin:/usr/local/sbin")
    ssh = shutil.which("ssh")
    if not (sshd and ssh and shutil.which("ssh-keygen")) or os.geteuid() == 0:
        pytest.skip("needs sshd and ssh, as an ordinary user")
    for name, phrase in (("hk", ""), ("plain", ""), ("locked", "pw x")):
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", phrase, "-f", str(tmp_path / name)], check=True)
    (tmp_path / "ak").write_text((tmp_path / "plain.pub").read_text() + (tmp_path / "locked.pub").read_text())
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    (tmp_path / "conf").write_text(
        f"Port {port}\nListenAddress 127.0.0.1\nHostKey {tmp_path}/hk\nAuthorizedKeysFile {tmp_path}/ak\nPidFile none\nUsePAM no\n"
        "StrictModes no\nPasswordAuthentication no\nKbdInteractiveAuthentication no\nSubsystem sftp internal-sftp\nForceCommand internal-sftp\n")
    b = tmp_path / "bin"
    # (never the real ~/.ssh: ssh finds it by the user's entry, not by HOME)
    _tool(b, "ssh", f'exec {ssh} -F none -o UserKnownHostsFile={tmp_path}/kh -o IdentityAgent=none -o IdentitiesOnly=yes -i {tmp_path}/plain "$@"\n')
    monkeypatch.setenv("PATH", f"{b}:{os.environ['PATH']}")
    monkeypatch.setattr(BM, "_SSH_KEY_OK", {})
    import getpass
    me = getpass.getuser()
    srv = subprocess.Popen([sshd, "-D", "-e", "-f", str(tmp_path / "conf")], stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.1)
        if srv.poll() is not None:
            pytest.skip("sshd doesn't start here")
        if subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new", "-p", str(port), f"{me}@127.0.0.1", "true"],
                          stdin=subprocess.DEVNULL, capture_output=True).returncode == 255:
            pytest.skip("this account can't log in to its own sshd")
        assert BM.ssh_policy_problem([f"sftp://{me}@127.0.0.1:{port}/srv/r"]) is None
        assert BM.ssh_host_problem({"user": me, "host": "127.0.0.1", "port": port})
        if not shutil.which("rclone"):
            return
        # a key with a passphrase that rclone knows
        def hidden(text):
            return subprocess.run(["rclone", "obscure", text], capture_output=True, text=True, check=True).stdout.strip()
        monkeypatch.setenv("RCLONE_CONFIG", str(tmp_path / "rclone.conf"))
        remote = f"[enc]\ntype = sftp\nhost = 127.0.0.1\nport = {port}\nuser = {me}\nkey_file = {tmp_path}/locked\nshell_type = none\nkey_file_pass = "
        (tmp_path / "rclone.conf").write_text(remote + hidden("pw x") + "\n")
        assert BM.ssh_policy_problem(["enc:backups"]) is None and BM.ssh_policy_problem(["rclone:enc:backups"]) is None
        (tmp_path / "rclone.conf").write_text(remote + hidden("pw x") + f"\npass = {hidden('other')}\n")
        assert BM.ssh_policy_problem(["enc:backups"]) is None
        # (the login works, but its first folder can't be listed: that's not the key's fault)
        _tool(b, "rclone", f'[ "$1" = lsf ] || exec {shutil.which("rclone")} "$@"\nfor a; do l=$a; done\n'
                           f'exec {shutil.which("rclone")} lsf --retries 1 "$l{tmp_path}/not-there"\n')
        assert BM.ssh_policy_problem(["enc:backups"]) is None
        (tmp_path / "rclone.conf").write_text(remote + hidden("wrong") + "\n")
        why = BM.ssh_policy_problem(["enc:backups"])
        assert why and "passphrase" in why
    finally:
        srv.terminate()
        srv.wait(10)


def test_an_agent_remote_is_not_called_a_password_one(monkeypatch):
    conf = {"type": "sftp", "host": "nas.example", "user": "alex"}
    monkeypatch.setattr(BM, "rclone_remote_settings", lambda name: conf)
    why = BM.ssh_policy_problem(["nas:backups"])
    assert "ssh-agent" in why and "with a password" not in why
    for extra in ({"pass": "x"}, {"ask_password": "true"}):
        conf.update(extra)
        assert "with a password" in BM.ssh_policy_problem(["nas:backups"])
        conf.pop(next(iter(extra)))


def test_the_key_check_reads_ipv6_addresses(monkeypatch):
    asked = []
    monkeypatch.setattr(BM, "ssh_key_login_problem", lambda *a, **k: asked.append(a[:3]))
    for loc in ("sftp://alex@[fd00::5]:2222/srv/r", "sftp:alex@[fd00::5]:/srv/r", "ssh://alex@[fd00::5]:22/srv/r", "ssh://[fd00::5]/srv/r",
                "sftp:alex@nas:/srv/r", "sftp://nas.example:23//srv/r", "ssh://alex@nas/./r"):
        assert BM.ssh_policy_problem([loc]) is None
    assert asked == [("alex", "fd00::5", "2222"), ("alex", "fd00::5", ""), ("alex", "fd00::5", "22"), ("", "fd00::5", ""),
                     ("alex", "nas", ""), ("", "nas.example", "23"), ("alex", "nas", "")]


# --- remote-lib-8 ---
def test_a_key_label_that_ends_in_at(tmp_path):
    body = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIEm9b7Vd3yFQ0kq5q8k0l0mB0dJqv7X4m8J2m7b2c1aZ"
    for label in ("alex@", "alex@ 2024", "@"):
        (tmp_path / "k.pub").write_text(f"{body} {label}\n")
        out = BM.ssh_key_advice({"pub_path": str(tmp_path / "k.pub"), "priv_path": str(tmp_path / "k")})
        assert isinstance(out, list) and not any("can't be read" in x for x in out)


# --- remote-lib-12, x1 ---
def test_ssh_config_with_tabs_and_equal_signs(tmp_path):
    f = tmp_path / "config"
    f.write_text("Host\tnas\n\tHostName\t10.0.0.9\n\tPort  2222\nHost = eq\n  HostName = 10.0.0.1\n  User=alex\nHost a b *.lan\n IdentityFile ~/.ssh/x=y\nHost\n")
    got = {h["alias"]: h for h in BM.ssh_config_hosts(f)}
    assert list(got) == ["nas", "eq", "a", "b"]
    assert (got["nas"]["host"], got["nas"]["port"]) == ("10.0.0.9", "2222")
    assert (got["eq"]["host"], got["eq"]["user"]) == ("10.0.0.1", "alex") and got["b"]["key_file"] == "~/.ssh/x=y"


# --- remote-lib-13 ---
def _login_setup(home: Path, pre: str = "") -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-", "ask", "0"], input=pre + BM.REMOTE_LOGIN_SETUP, capture_output=True, text=True,
                          env={**os.environ, "HOME": str(home), "SHELL": "/bin/bash"}, timeout=60)


def test_login_setup_on_a_full_disk_leaves_the_shell_file_whole(tmp_path):
    (tmp_path / "dots").mkdir()
    real = tmp_path / "dots" / "bashrc"
    (tmp_path / ".bashrc").symlink_to(real)
    old = "alias ll='ls -l'\n" * 300
    real.write_text(old)
    real.chmod(0o600)
    # (a full disk: files can't grow past 4 KB, and the write fails half-way as it does there)
    r = _login_setup(tmp_path, "import resource, signal\nsignal.signal(signal.SIGXFSZ, signal.SIG_IGN)\n"
                               "resource.setrlimit(resource.RLIMIT_FSIZE, (4096, 4096))\n")
    assert r.returncode != 0 and "BM_DONE" not in r.stdout
    assert real.read_text() == old
    assert sorted(p.name for p in tmp_path.iterdir()) == [".bashrc", "dots"] and [p.name for p in real.parent.iterdir()] == ["bashrc"]
    r = _login_setup(tmp_path)
    assert r.returncode == 0 and "BM_DONE=1" in r.stdout, r.stderr
    assert (tmp_path / ".bashrc").is_symlink() and "BM_LOGIN_MODE=ask" in real.read_text() and real.read_text().startswith(old)
    bak = tmp_path / ".bashrc.bak-backupmanager"
    assert bak.read_text() == old and bak.stat().st_mode & 0o777 == real.stat().st_mode & 0o777 == 0o600
    assert subprocess.run(["bash", "-n", str(real)]).returncode == 0


# --- remote-lib-10, 11: the health page and the fleet look ---
def test_health_says_the_host_key_changed(monkeypatch):
    monkeypatch.setattr(BM.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(
        a, 255, "", "@ WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED! @\nPermission denied (publickey)."))
    assert "host key changed" in BM.fetch_health({"host": "nas.example", "user": "alex"})["error"]


def test_disks_are_seen_where_df_is_busybox(tmp_path, monkeypatch):
    b = tmp_path / "bin"
    monkeypatch.setenv("PATH", f"{b}:{os.environ['PATH']}")
    monkeypatch.setenv("HOME", str(tmp_path))
    for t in ("systemctl", "nvidia-smi"):
        _tool(b, t, "exit 1\n")
    head = 'echo "Filesystem 1024-blocks Used Available Capacity Mounted on"\n'
    _tool(b, "df", 'for a in "$@"; do case $a in -l|-x) echo "df: invalid option" >&2; exit 1;; esac; done\n' + head +
          'echo "tmpfs 100 50 50 50% /run"\necho "/dev/sda1 1000 950 50 95% /"\n')
    full = [("/", 95)]
    for shell in ("sh", "bash"):
        r = subprocess.run([shell, "-c", BM.FLEET_PROBE], capture_output=True, text=True, timeout=60)
        assert BM.parse_fleet(r.stdout)["disks"] == full, r.stdout + r.stderr
        r = subprocess.run([shell, "-c", BM.HEALTH_PROBE], capture_output=True, text=True, timeout=60)
        assert [(d["mount"], d["used"], d["total"]) for d in BM.parse_health(r.stdout)["disks"]] == [("/", 950 * 1024, 1000 * 1024)]
        # an old busybox: its timeout takes the seconds only after -t
        _tool(b, "timeout", '[ "$1" = -t ] || exit 127\nshift 2\nexec "$@"\n')
        r = subprocess.run([shell, "-c", BM.HEALTH_PROBE], capture_output=True, text=True, timeout=60)
        assert [d["mount"] for d in BM.parse_health(r.stdout)["disks"]] == ["/"]
        assert BM.parse_fleet(subprocess.run([shell, "-c", BM.FLEET_PROBE], capture_output=True, text=True, timeout=60).stdout)["disks"] == full
        (b / "timeout").unlink()
    # GNU's df: its own answer, once
    _tool(b, "df", head + 'echo "tank/data 1000 100 900 10% /tank"\n')
    r = subprocess.run(["sh", "-c", BM.FLEET_PROBE], capture_output=True, text=True, timeout=60)
    assert BM.parse_fleet(r.stdout)["disks"] == [("/tank", 10)]


def test_the_fleet_look_does_not_wait_for_a_dead_share(tmp_path, monkeypatch):
    if not shutil.which("timeout"):
        pytest.skip("needs timeout")
    b = tmp_path / "bin"
    monkeypatch.setenv("PATH", f"{b}:{os.environ['PATH']}")
    monkeypatch.setenv("HOME", str(tmp_path))
    _tool(b, "systemctl", "exit 1\n")
    _tool(b, "df", 'for a in "$@"; do [ "$a" = -l ] && exit 1; done\nexec sleep 45\n')
    r = subprocess.run(["bash", "-c", BM.FLEET_PROBE], capture_output=True, text=True, timeout=30)
    assert BM.parse_fleet(r.stdout)["now"]


# --- remote-lib-3: importing a provider's file ---
PROVIDER = ("[Interface]\nPrivateKey = {k}\nAddress = 10.7.0.2/32\nAddress = fd00::2/128\nDNS = 10.7.0.1\nDNS = 10.7.0.3\n{hooks}"
            "[Peer]\nPublicKey = {k}\nAllowedIPs = 0.0.0.0/0\nAllowedIPs = ::/0\nEndpoint = 192.0.2.7:51820\n")
KEY = "cGhhbnRvbWtleWZvcnRlc3RzMTIzNDU2Nzg5MDEyMzQ="
HOOK = "PostUp = iptables -I OUTPUT ! -o %i [x] -j REJECT"


def test_repeated_lines_of_a_wireguard_file_are_joined():
    conf, priv = BM.parse_wg_conf(PROVIDER.format(k=KEY, hooks=HOOK + "\nTable = off\nMTU = 1380\nSaveConfig = false\n"))
    assert priv == KEY and conf["address"] == "10.7.0.2/32, fd00::2/128" and conf["dns"] == "10.7.0.1, 10.7.0.3"
    assert conf["peers"][0]["allowed_ips"] == "0.0.0.0/0, ::/0" and conf["mtu"] == "1380"
    assert conf["left_out"] == [HOOK, "Table = off"]
    conf, _ = BM.parse_wg_conf(PROVIDER.format(k=KEY, hooks="") + f"PrivateKey = {KEY}\n")      # (a key in the wrong place isn't shown)
    assert len(conf["left_out"]) == 1 and KEY[:10] not in conf["left_out"][0]
    seen = BM.wg_parse_any(PROVIDER.format(k=KEY, hooks=""))
    assert seen["peers"][0]["allowed_ips"] == "0.0.0.0/0, ::/0" and seen["address"].startswith("10.7.0.2/32, ")


async def test_import_says_what_it_leaves_out(bm, tmp_path, monkeypatch):
    monkeypatch.setattr(bm, "wg_pubkey", lambda priv: "PUB")
    monkeypatch.setattr(bm, "wg_ssh_client", lambda: "")
    f = tmp_path / "vpn.conf"
    f.write_text(PROVIDER.format(k=KEY, hooks=HOOK + "\n"))
    made = []
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 60)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        monkeypatch.setattr(app, "require_dep_ids", lambda *a, **k: True)
        monkeypatch.setattr(app, "_wg_finish_new", lambda t, priv, start, boot, fw, note="": made.append((t, note)))
        app._wg_import()
        await pilot.pause(0.3)
        m = app.screen
        m.query_one("#f-file", bm.Input).value = str(f)
        m.query_one("#form-ok", bm.Button).press()
        await pilot.pause(0.4)
        assert not made and app.screen is m, "asked first: the kill switch would be gone"
        m.query_one("#f-ok_left", bm.Checkbox).value = True
        m.query_one("#form-ok", bm.Button).press()
        await pilot.pause(0.4)
        t, note = made[0]
        assert HOOK in note and "You can delete" not in note and t["peers"][0]["allowed_ips"] == "0.0.0.0/0, ::/0"
        await close_popups(app, pilot)


# --- remote-lib-5: routing while the name can't be looked up ---
async def test_routing_changes_nothing_when_a_name_cannot_be_found(bm, monkeypatch):
    tun = {"name": "wgt", "role": "client", "address": "10.8.0.2/24", "public_key": "C", "routing": {"mode": "tunnel"},
           "peers": [{"name": "server", "public_key": "S", "allowed_ips": "10.8.0.0/24", "endpoint": "vpn.example:51820"}]}
    before = json.loads(json.dumps(tun))
    applied, answers = [], {}
    monkeypatch.setattr(bm, "local_lan_networks", lambda: ["192.168.1.0/24"])
    monkeypatch.setattr(bm, "wg_ssh_client", lambda: "")
    monkeypatch.setattr(bm, "wg_clear_user_rules", lambda t, then=None: applied.append("cleared"))
    monkeypatch.setattr(bm, "wg_apply_or_restore", lambda t, b: (applied.append(t["peers"][0]["allowed_ips"]), (True, "ok"))[1])
    monkeypatch.setattr(bm, "resolve_targets", lambda text: answers.get(text, ([], f"Couldn't resolve '{text}'." if text else "")))
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 60)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        monkeypatch.setattr(app, "_prime_sudo", lambda: True)
        monkeypatch.setattr(app, "_wg_selected", lambda *a, **k: tun)

        async def apply(nets="", mode="full"):
            app._wg_routing()
            await pilot.pause(0.3)
            app.screen.query_one("#f-mode", bm.Select).value = mode
            app.screen.query_one("#f-nets", bm.Input).value = nets
            app.screen.query_one("#form-ok", bm.Button).press()
            await pilot.pause(0.4)
            await close_popups(app, pilot)
        await apply()
        assert tun == before and applied == []
        answers["vpn.example"] = (["2001:db8::7/128"], "")                 # (only an IPv6 address: not refused)
        await apply()
        assert applied[0] == "cleared" and "0.0.0.0/1" in applied[1]
        applied.clear()
        answers["vpn.example"] = (["192.0.2.7/32"], "")
        await apply()
        nets = [ipaddress.ip_network(x.strip()) for x in applied[1].split(",")]
        assert not any(ipaddress.ip_address("192.0.2.7") in n for n in nets)


# --- remote-lib-6: the DNS server of a tunnel that no longer has one ---
def test_emptied_dns_leaves_openresolv(tmp_path, monkeypatch):
    b, wgd = tmp_path / "bin", tmp_path / "wg"
    wgd.mkdir()
    log = tmp_path / "log"
    _tool(b, "resolvconf", f'echo "resolvconf $*" >> {log}\n')
    _tool(b, "wg-quick", f'echo "wg-quick $*" >> {log}\n')
    monkeypatch.setenv("PATH", f"{b}:{os.environ['PATH']}")
    monkeypatch.setattr(BM, "WG_DIR", wgd)
    monkeypatch.setattr(BM, "wg_iface_up", lambda n: True)
    monkeypatch.setattr(BM, "run_systemctl_system_active", lambda u: False)
    monkeypatch.setattr(BM, "_sudo_install_bytes", lambda data, path, mode: (Path(path).write_bytes(data), (True, ""))[1])
    real = subprocess.run

    def run(cmd, *a, **k):      # (no sudo: the same commands, as this user, on the folder above)
        if cmd[:2] == ["sudo", "-n"]:
            cmd = ["true"] if "install" in cmd else cmd[2:]
        return real(cmd, *a, **k)
    monkeypatch.setattr(BM.subprocess, "run", run)
    t = {"name": "wgt", "role": "client", "address": "10.8.0.2/24", "dns": "10.8.0.1", "peers": []}
    assert BM.apply_wg_tunnel(t)[0] and BM.apply_wg_tunnel({**t, "dns": "10.8.0.9"})[0]
    assert "resolvconf" not in log.read_text(), "wg-quick does it itself while there's a DNS line"
    log.write_text("")
    assert BM.apply_wg_tunnel({**t, "dns": ""})[0]
    lines = log.read_text().splitlines()
    assert lines[:2] == ["wg-quick down wgt", "wg-quick up wgt"] and len(lines) == 3
    assert lines[2].startswith("resolvconf -d ") and lines[2].endswith("wgt -f")
    log.write_text("")
    assert BM.apply_wg_tunnel({**t, "dns": ""})[0] and "resolvconf" not in log.read_text()


# --- remote-lib-9: devices of an IPv6 tunnel ---
def test_ipv6_devices_get_one_address_each():
    t = {"name": "wgt", "role": "server", "address": "fd00:8::1/64", "public_key": "S", "peers": []}
    for n in ("phone", "laptop"):
        t["peers"].append({"name": n, "public_key": n, "allowed_ips": BM.wg_next_address(t)})
    assert [p["allowed_ips"] for p in t["peers"]] == ["fd00:8::2/128", "fd00:8::3/128"]
    assert BM.wg_next_address({"address": "10.9.0.1/24", "peers": []}) == "10.9.0.2/32"
    # (devices added by an earlier version: right again at the next save; a real /32 network behind a device stays)
    t["peers"] = [{"name": "old", "public_key": "o", "allowed_ips": "fd00:8::2/32, 2001:db8::/32, 192.168.20.0/24"}]
    assert "AllowedIPs = fd00:8::2/128, 2001:db8::/32, 192.168.20.0/24\n" in BM.wg_render_conf(t)
    # (the same network typed with a host part: it's behind the device, not the device)
    t["peers"][0]["allowed_ips"] = "fd00:8::2/128, 2001:db8::1/32"
    assert "AllowedIPs = fd00:8::2/128, 2001:db8::1/32\n" in BM.wg_render_conf(t)
