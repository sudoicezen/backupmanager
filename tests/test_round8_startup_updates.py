"""Round 8, start-up and updates: one test per fix; each runs the thing itself."""
import json
import os
import pty
import select
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from conftest import load_bm

BM = load_bm()
TESTS = Path(__file__).resolve().parent


# --- 1: the stored rclone password reaches what timers start -------------------------------------------------------
def test_scheduled_config_backup_opens_an_encrypted_rclone_config(tmp_path):
    """The whole program, started as the timer starts it: the config backup must arrive on the remote."""
    if not shutil.which("rclone"):
        pytest.skip("needs rclone")
    home = tmp_path / "home"
    cfg = home / ".config" / "backupmanager"
    (cfg / "secrets").mkdir(parents=True)
    (home / ".config" / "rclone").mkdir()
    conf = home / ".config" / "rclone" / "rclone.conf"
    vault = tmp_path / "vault"
    vault.mkdir()
    conf.write_text(f"[vault]\ntype = alias\nremote = {vault}\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("RCLONE_", "BM_", "XDG_"))}
    bins = tmp_path / "bin"
    bins.mkdir()
    for n in ("sudo", "systemctl", "crontab", "docker", "podman"):     # (nothing of this computer's is asked)
        (bins / n).write_text("#!/bin/sh\nexit 1\n")
        (bins / n).chmod(0o755)
    env.update(HOME=str(home), BACKUPMANAGER_RUNNING="1", PATH=f"{bins}:{env.get('PATH', '/usr/bin:/bin')}")
    pw = cfg / "secrets" / "rclone-config.pass"
    pw.write_text("test-words\n")
    r = subprocess.run(["rclone", "config", "encryption", "set", "--config", str(conf), "--password-command",
                        f"cat {pw}"], env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if r.returncode or "Encrypted" not in conf.read_text():
        pytest.skip("this rclone can't encrypt its config without a terminal")
    (cfg / "state.json").write_text(json.dumps({"settings_format": BM.SETTINGS_FORMAT, "cfgbak_jobs": [
        {"name": "nightly", "schedule": "*-*-* 03:00:00", "keep": 3, "cats": ["app", "rclone"],
         "dests": [{"source": "vault:", "folder": "cfg"}]}]}))
    r = subprocess.run([sys.executable, str(TESTS.parent / "backupmanager.py"), "--bootstrapped",
                        "--run-config-backup", "nightly"], env=env, capture_output=True, text=True,
                       stdin=subprocess.DEVNULL, timeout=200)
    assert [p for p in vault.rglob("*") if p.is_file()], r.stdout + r.stderr


def test_rclone_password_env(tmp_path, monkeypatch):
    f = tmp_path / "pass"
    f.write_text("one two\n")
    monkeypatch.setattr(BM, "RCLONE_PASS_FILE", f)
    monkeypatch.setenv("RCLONE_CONFIG_PASS", "")      # (put back as it was afterwards)
    monkeypatch.setenv("RCLONE_ASK_PASSWORD", "x")
    BM.rclone_pass_env([])
    assert os.environ["RCLONE_CONFIG_PASS"] == "one two" and os.environ["RCLONE_ASK_PASSWORD"] == "x"
    os.environ["RCLONE_CONFIG_PASS"] = "already there"
    BM.rclone_pass_env(["--restore-drill", "restic", "a"])
    assert os.environ["RCLONE_CONFIG_PASS"] == "already there" and os.environ["RCLONE_ASK_PASSWORD"] == "false"

    f.write_text("ends in a space \n")       # (the form stores it as typed, and it opened the config when it was checked)
    os.environ["RCLONE_CONFIG_PASS"] = ""
    BM.rclone_pass_env([])
    assert os.environ["RCLONE_CONFIG_PASS"] == "ends in a space "


def test_doctor_asks_for_the_password_for_a_config_backup(tmp_path, monkeypatch):
    conf = tmp_path / "rclone.conf"
    conf.write_text("# Encrypted rclone configuration File\n\nRCLONE_ENCRYPT_V0:\nabc\n")
    monkeypatch.setattr(BM, "rclone_config_path", lambda: conf)
    monkeypatch.setattr(BM, "RCLONE_PASS_FILE", tmp_path / "none")

    def rows(src):
        return BM.doctor_rclone_rows({"cfgbak_jobs": [{"name": "n", "dests": [{"source": src, "folder": "x"}]}]})
    assert [r["action"] for r in rows("cloud:")] == ["rclonepass"]
    assert rows(BM.LOCAL_SOURCE) == []


# --- 2: Ctrl+C in the terminal stops the command, not the app ------------------------------------------------------
CTRL_C = r'''
import fcntl, subprocess, sys, termios
fcntl.ioctl(0, termios.TIOCSCTTY, 0)
sys.path.insert(0, {tests!r}); sys.argv = ["x"]
from conftest import load_bm
BM = load_bm()
class T(BM.BackupManagerApp):
    def on_ready(self):
        self.set_timer(0.5, self.go)
    def go(self):
        with self.suspend():
            print("CMD-RUNS", flush=True)
            rc = subprocess.run(["sleep", "60"]).returncode
        open({out!r}, "w").write(f"rc={{rc}}\n")
        self.set_timer(1.5, self.done)
    def done(self):
        open({out!r}, "a").write("alive\n")
        self.exit()
T().run()
'''


def test_ctrl_c_in_the_terminal_keeps_the_app(tmp_path):
    out = tmp_path / "out"
    code = CTRL_C.format(tests=str(TESTS), out=str(out))
    fd, tty = pty.openpty()
    p = subprocess.Popen([sys.executable, "-c", code], stdin=tty, stdout=tty, stderr=tty, cwd=TESTS,
                         start_new_session=True, env={**os.environ, "TERM": "xterm-256color"})
    os.close(tty)
    seen, sent, end = b"", False, time.time() + 150
    try:
        while time.time() < end:
            if select.select([fd], [], [], 0.5)[0]:
                try:
                    seen += os.read(fd, 65536)
                except OSError:
                    break
            if not sent and b"CMD-RUNS" in seen:
                time.sleep(1)
                os.write(fd, b"\x03")
                sent = True
    finally:
        p.kill()
        p.wait()
        os.close(fd)
    assert sent, seen[-2000:]
    assert out.read_text().splitlines() == [f"rc=-{int(signal.SIGINT)}", "alive"]


@pytest.mark.parametrize("how", ["kill -INT $$", "exit 130"])
@pytest.mark.parametrize("step,runs", [("install", ["install"]), ("update", ["update"])])
def test_ctrl_c_ends_the_whole_run_of_steps(tmp_path, monkeypatch, capsys, how, step, runs):
    """Stopped means stopped: the install isn't begun again after a refresh, and no later step starts."""
    log, apt, later = tmp_path / "log", tmp_path / "apt-get", tmp_path / "later"
    apt.write_text(f'#!/bin/bash\necho "$1" >> "{log}"\n{how}\n')
    later.write_text(f'#!/bin/bash\necho later >> "{log}"\n')
    apt.chmod(0o755)
    later.chmod(0o755)
    monkeypatch.setattr(BM, "PKG_REFRESH_STAMP", tmp_path / "stamp")
    assert BM.run_admin_steps([[str(apt), step, "x"] if step == "install" else [str(apt), step], [str(later)]]) is False
    assert log.read_text().split() == runs and "Ctrl+C" in capsys.readouterr().out
    assert not (tmp_path / "stamp").exists()       # (a refresh that was stopped doesn't count as done today)


def test_an_install_that_fails_is_still_tried_again(tmp_path, monkeypatch):
    log, apt = tmp_path / "log", tmp_path / "apt-get"
    apt.write_text(f'#!/bin/bash\necho "$1" >> "{log}"\n[ "$1" = update ] || [ "$(grep -c install "{log}")" -gt 1 ]\n')
    apt.chmod(0o755)
    monkeypatch.setattr(BM, "PKG_REFRESH_STAMP", tmp_path / "stamp")
    assert BM.run_admin_steps([[str(apt), "install", "x"]]) is True
    assert log.read_text().split() == ["install", "update", "install"] and (tmp_path / "stamp").exists()


# --- 3: a last check in the future ---------------------------------------------------------------------------------
@pytest.mark.parametrize("fn,worker,key", [
    ("_maybe_auto_check_updates", "_update_check_worker", "last_update_check"),
    ("_maybe_auto_check_tools", "_tool_check_worker", "last_tool_check")])
def test_a_check_time_still_to_come_doesnt_stop_the_checks(fn, worker, key):
    class App:
        state: dict = {}
        calls = 0
    setattr(App, worker, lambda self, _m: setattr(self, "calls", self.calls + 1))
    for at, want in ((time.time() + 400 * 86400, 1), (time.time() - 5, 0), (0, 1)):
        a = App()
        a.state = {key: at}
        getattr(BM.BackupManagerApp, fn)(a)
        assert a.calls == want, at


# --- 4: a venv whose python can't be started -----------------------------------------------------------------------
@pytest.mark.parametrize("mode", [0o755, 0o644])
def test_a_venv_python_that_cant_start_is_rebuilt(tmp_path, monkeypatch, mode):
    py = tmp_path / "venv" / "bin" / "python3"
    py.parent.mkdir(parents=True)
    py.write_bytes(b"")
    py.chmod(mode)
    g = BM._try_build_venv.__globals__
    monkeypatch.setitem(g, "VENV_PYTHON", py)
    monkeypatch.setitem(g, "APP_CONFIG_DIR", tmp_path)
    monkeypatch.setitem(g, "_build_venv", lambda: "built")
    assert BM._try_build_venv() == "built"


# --- 5: Download & Install pressed twice ---------------------------------------------------------------------------
def test_installing_twice_keeps_the_way_back(tmp_path, monkeypatch):
    target = tmp_path / "backupmanager.py"
    old, new = f'APP_VERSION = "{BM.APP_VERSION}"\n', 'APP_VERSION = "2099.01.01.1"\n'
    target.write_text(old)
    monkeypatch.setattr(BM, "running_script_path", lambda: target)
    monkeypatch.setattr(BM, "_update_ref", lambda: "x")
    monkeypatch.setattr(BM, "_http_get", lambda *_a, **_k: new.encode())
    monkeypatch.setattr(BM, "verify_release", lambda *_a, **_k: ("unsigned", ""))
    monkeypatch.setattr(BM, "CFGBAK_JOB_BIN", tmp_path / "none")
    ok, _m, first = BM.install_update("2099.01.01.1")
    assert ok and Path(first).read_text() == old and target.read_text() == new
    ok, msg, again = BM.install_update("2099.01.01.1")
    assert ok and again == "" and "already" in msg and Path(first).read_text() == old
    # a newer one came out in between: the copy is named after what it holds
    new = 'APP_VERSION = "2099.01.02.1"\n'
    ok, _m, second = BM.install_update("2099.01.01.1")
    assert ok and second.endswith(".bak-2099.01.01.1") and Path(first).read_text() == old


# --- 6: a modules/ folder of your own ------------------------------------------------------------------------------
def test_an_update_leaves_your_own_modules_folder_alone(tmp_path, monkeypatch):
    theirs = b"# the new add-on\n"
    old_addon = b"# the add-on as it was\n"
    sha = BM._sha256_bytes(theirs)
    monkeypatch.setattr(BM, "MODULES_DIR", tmp_path / "own")
    monkeypatch.setattr(BM, "fetch_module_bytes", lambda *_a: (theirs, ""))
    monkeypatch.setitem(BM.MODULE_INDEX, "firewall", {**BM.MODULE_INDEX["firewall"],
                                                      "sha256": BM._sha256_bytes(old_addon)})
    (tmp_path / "own").mkdir()
    (tmp_path / "modules").mkdir()
    (tmp_path / "own" / "docker.py").write_bytes(b"outdated")
    (tmp_path / "modules" / "docker.py").write_bytes(b"print('mine')\n")
    (tmp_path / "modules" / "firewall.py").write_bytes(old_addon)
    BM.update_installed_modules("".join(f'"file": "{f}", "sha256": "{sha}"\n' for f in ("docker.py", "firewall.py")),
                                tmp_path)
    assert (tmp_path / "modules" / "docker.py").read_bytes() == b"print('mine')\n"
    assert (tmp_path / "modules" / "firewall.py").read_bytes() == theirs
    assert (tmp_path / "own" / "docker.py").read_bytes() == theirs


# --- 7 and x1: names with letters outside English ------------------------------------------------------------------
def test_names_with_other_letters_are_found():
    class App:
        state = {"backrest_jobs": [{"name": "p", "repo": "rclone:müsik:b"}]}
        remotes_list: list = []
    assert BM.BackupManagerApp._remote_users(App(), "müsik") == ["Backrest p"]
    st = {"syncs": [{"label": "s", "source": "/mnt/Bücher/a"}], "smb_shares": [{"name": "t", "path": "/mnt/Bücher"}],
          "compose_stacks": {"docker": {"web": {"dir": "/mnt/Bücher/web"}}}}
    assert BM.path_users(st, "/mnt/Bücher") == ["sync job s", "SMB share t", "docker compose stack web"]


# --- 8: Fedora's relatives -----------------------------------------------------------------------------------------
@pytest.mark.parametrize("info,want", [
    ({"ID": "nobara", "ID_LIKE": "rhel centos fedora", "VERSION_ID": "41"}, "fedora"),
    ({"ID": "almalinux", "ID_LIKE": "rhel centos fedora", "VERSION_ID": "10.1"}, "rhel"),
    ({"ID": "centos", "ID_LIKE": "rhel fedora", "VERSION_ID": "9"}, "rhel"),
    ({"ID": "rhel", "ID_LIKE": "fedora"}, "rhel"),
    ({"ID": "fedora", "VERSION_ID": "43"}, "fedora")])
def test_distro_family_of_fedora_relatives(info, want):
    assert BM.distro_family(info) == want


# --- 9: Ctrl+D at "Press Enter" ------------------------------------------------------------------------------------
# (the tests' own input() raises EOFError, as Ctrl+D does)
async def test_ctrl_d_after_the_stale_mount_fix(bm, monkeypatch):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause()
        monkeypatch.setattr(bm, "run_systemctl_user", lambda *_a, **_k: (True, ""))
        done = []
        monkeypatch.setattr(app, "refresh_all", lambda *_a, **_k: done.append(1))
        app._execute_stale_mount_fix({"conflicting_system_units": ["x.service"], "issues": []})
        assert done


async def test_ctrl_d_after_the_key_setup_still_records_the_host(bm, monkeypatch, tmp_path):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause()
        key = tmp_path / "id"
        Path(str(key) + ".pub").write_text("ssh-ed25519 AAAA test\n")
        monkeypatch.setattr(bm.subprocess, "run", lambda cmd, *_a, **_k: subprocess.CompletedProcess(
            cmd, 0, "SSH_KEY_AUTH_OK\n", ""))
        hosts = []
        monkeypatch.setattr(app, "_record_ssh_host", lambda *a, **_k: hosts.append(a[1]))
        for n in ("refresh_all", "refresh_ssh_page", "_offer_rclone_remote"):
            monkeypatch.setattr(app, n, lambda *_a, **_k: None)
        monkeypatch.setattr(bm.shutil, "which", lambda n, *_a, **_k: f"/usr/bin/{n}")
        app._run_ssh_key_wizard({"target": "alex@nas", "selected_pub": f"{key}.pub"})
        assert hosts == ["nas"]
