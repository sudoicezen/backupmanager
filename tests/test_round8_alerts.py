"""Round 8, alerts: what the line-by-line review found in the alerts, run for real — the OS alert script with stand-in tools,
mails to a small mail server and reports to a small web server on this computer, the windows in the headless app."""
import asyncio
import contextlib
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path

import pytest
from conftest import load_bm

BM = load_bm()
HOOK = "https://discord.com/api/webhooks/%d/x"


@pytest.fixture()
def channels(tmp_path, monkeypatch):
    monkeypatch.setattr(BM, "DISCORD_CHANNELS_DIR", tmp_path / "ch")
    monkeypatch.setattr(BM, "DEFAULT_CHANNEL_FILE", tmp_path / "ch" / "_default.url")
    monkeypatch.setattr(BM, "NOTIFY_SECRETS", tmp_path / "notify-secrets.json")
    yield tmp_path
    BM._NOTIFY_STATE.clear()


class OsAlerts:
    """The real OS alert script, its tools replaced by files that say what the test wants."""

    def __init__(self, tmp: Path, monkeypatch, **cfg):
        self.tmp, self.st = tmp, tmp / "state dir"
        monkeypatch.setattr(BM, "OS_ALERTS_STATE", self.st)
        monkeypatch.setattr(BM, "OS_ALERTS_SCRIPT", tmp / "os-alerts.sh")
        monkeypatch.setattr(BM, "install_job_script_copy", lambda *a, **k: (True, ""))
        b = tmp / "bin"
        b.mkdir()
        for n in ("journal", "zpool", "failed", "df"):
            (tmp / n).write_text("")
        stubs = {
            "journalctl": f'for a; do case "$a" in --cursor-file=*) echo c > "${{a#*=}}";; -n) exit 0;; esac; done; cat "{tmp}/journal"',
            "zpool": f'cat "{tmp}/zpool"', "df": f'echo "Use% Mounted on"; cat "{tmp}/df"',
            "systemctl": f'[[ "$*" == *--user* ]] || cat "{tmp}/failed"',
            "curl": f'[[ -e "{tmp}/offline" ]] && exit 6\nwhile (( $# )); do [[ "$1" == -d ]] && printf "%s\\n" "$2" >> "{tmp}/sent"; shift; done'}
        for n, body in stubs.items():
            (b / n).write_text("#!/bin/bash\n" + body + "\n")
            (b / n).chmod(0o755)
        st = {"notify": {"channels": ["main"], "default_channel": "main"},
              "os_alerts": {"enabled": True, "alert_extras": False, **cfg}}
        BM.save_channel(st, "main", HOOK % 1)
        BM.write_os_alerts_script(st)
        self.st.mkdir()
        (self.st / "journal.cursor").write_text("c\n")
        (tmp / "run").mkdir(mode=0o700)
        self.run_dir = str(tmp / "run")

    def go(self, *args) -> list[str]:
        """Run it; the texts that were sent in this run."""
        sent = self.tmp / "sent"
        sent.unlink(missing_ok=True)
        self.r = subprocess.run(["bash", str(self.tmp / "os-alerts.sh"), *args], capture_output=True, text=True, timeout=60, env={
            **os.environ, "PATH": f"{self.tmp}/bin:{os.environ['PATH']}", "XDG_RUNTIME_DIR": self.run_dir})
        assert not list(self.st.glob(".*")) and not list((self.tmp / "run").glob(".*")), "nothing left behind"
        return [json.loads(x)["embeds"][0]["description"] for x in sent.read_text().splitlines()] if sent.exists() else []


def pool(name="tank", state="DEGRADED", scan="scrub repaired 0B in 01:00:00 with 0 errors", errs=0) -> str:
    return (f"  pool: {name}\n state: {state}\nstatus: One or more devices has been removed.\n\tIt goes on.\n"
            f"action: Online the device.\n  scan: {scan}\nconfig:\n\n\tNAME STATE READ WRITE CKSUM\n\t{name} {state} 0 0 0\n"
            f"\t  sda ONLINE {errs} 0 0\n\nerrors: No known data errors\n")


def test_what_broke_is_in_the_message_however_long_the_log(channels, monkeypatch):
    """alerts-1: the log came first and pushed the pool, the services and the disks out — and they counted as told."""
    t = OsAlerts(channels, monkeypatch)
    (channels / "journal").write_text("".join(f"2026-12-16 pc kernel: I/O error {i} " + "x" * 300 + "\n" for i in range(40)))
    (channels / "zpool").write_text(pool("tank") + "\n" + pool("second", "FAULTED"))
    (channels / "failed").write_text("".join(f"unit-{i:02d}-{'n' * 60}.service loaded failed\n" for i in range(40)))
    (channels / "df").write_text("".join(f" 97% /mnt/disk{i}{'d' * 80}\n" for i in range(12)))
    msg, = t.go()
    assert len(msg.encode()) <= 1800
    assert "tank: DEGRADED" in msg and "second: FAULTED" in msg and "unit-00" in msg and "/mnt/disk0" in msg, msg
    assert re.search(r"\.\.\. and \d+ more", msg) and "40 new error(s)" in msg and "I/O error 39" in msg, msg
    assert msg.index("ZFS") < msg.index("failed:") < msg.index("almost full") < msg.index("new error(s)")
    (channels / "journal").write_text("")
    assert t.go() == []


def test_words_to_ignore_are_words(channels, monkeypatch):
    """alerts-4: "[drm" was a broken pattern: it hid every error, unsaid."""
    t = OsAlerts(channels, monkeypatch, ignore="[drm, a.c, $(x) 'q'")
    (channels / "journal").write_text("kernel: [DRM] noise\nkernel: EXT4-fs error\nkernel: abc\nkernel: a.c\nfoo $(x) 'q'\n")
    msg, = t.go()
    assert "2 new error(s)" in msg and "EXT4-fs error" in msg and "abc" in msg and "noise" not in msg and "$(x)" not in msg


def test_a_resilver_is_said_once(channels, monkeypatch):
    """alerts-5: its progress made every check a new problem."""
    t = OsAlerts(channels, monkeypatch)
    n = []
    for pct in (1, 22, 73):
        (channels / "zpool").write_text(pool(scan=f"resilver in progress since Wed Dec 16\n\t1.2T scanned, {pct}G issued\n\t{pct}% done, 0{pct}:00 to go"))
        n.append(len(t.go()))
    assert n == [1, 0, 0]
    (channels / "zpool").write_text(pool(errs=7))
    assert len(t.go()) == 1, "more errors on a device: said"


def test_a_preview_uses_nothing_up(channels, monkeypatch):
    """What a preview shows is still reported by the timer's next check."""
    t = OsAlerts(channels, monkeypatch)
    (channels / "zpool").write_text(pool())
    (channels / "failed").write_text("nginx.service loaded failed\n")
    before = {f.name: f.read_text() for f in t.st.iterdir()}
    assert t.go("--dry-run") == [] and "tank" in t.r.stdout and "nginx" in t.r.stdout
    assert {f.name: f.read_text() for f in t.st.iterdir()} == before
    msg, = t.go()
    assert "tank" in msg and "nginx" in msg


def test_a_full_home_disk_is_still_reported(channels, monkeypatch):
    """alerts-11: no folder could be made there, so the check ended before it looked at anything."""
    if os.geteuid() == 0:
        pytest.skip("root can write everywhere")
    t = OsAlerts(channels, monkeypatch)
    (channels / "df").write_text("100% /home\n")
    (channels / "zpool").write_text(pool(state="FAULTED"))
    t.st.chmod(0o500)
    try:
        msg, = t.go()
        assert "/home is 100% full" in msg and "FAULTED" in msg
        assert t.go() == [], "said once, also while nothing can be saved"
        (channels / "zpool").write_text(pool(state="UNAVAIL"))
        (channels / "offline").touch()
        assert t.go() == []
        (channels / "offline").unlink()
        assert len(t.go()) == 1, "not counted as told while nobody could be reached"
    finally:
        t.st.chmod(0o700)
    (channels / "df").write_text("")
    assert t.go() == [] and (t.st / "zfs.sig").exists() and not list((channels / "run").iterdir()), "back in its own folder"
    assert t.go() == []
    (channels / "zpool").write_text("all pools are healthy\n")
    assert t.go() == [] and not (t.st / "zfs.sig").exists()
    (channels / "failed").write_text("x.service loaded failed\n")
    assert t.go("--dry-run") == [] and "x.service" in t.r.stdout
    assert len(t.go()) == 1, "a preview uses nothing up"


def test_a_full_disk_without_a_session_folder_repeats_nothing(channels, monkeypatch):
    """A folder can still be made on the full disk, but what's copied into it is empty: the next place is used, or all that
    was told is told again at every check."""
    t = OsAlerts(channels, monkeypatch)
    (channels / "zpool").write_text(pool())
    assert len(t.go()) == 1
    t.run_dir = str(channels / "none")
    (channels / "tmp").mkdir()
    monkeypatch.setenv("TMPDIR", str(channels / "tmp"))
    cp = channels / "bin" / "cp"
    cp.write_text(f"""#!/bin/bash
[[ "$*" == *"/state dir/.new-"* ]] || exec {shutil.which("cp")} "$@"
for a; do [[ -d "$a" ]] && D="$a"; done
for a; do [[ -f "$a" ]] && : > "$D/${{a##*/}}"; done
exit 1
""")
    cp.chmod(0o755)
    assert t.go() == [], "told already"
    assert not list((channels / "tmp").iterdir())


# ---------------------------------------------------------------------------------------------- mail
class Mail:
    """A small mail server: refuses the addresses in `no` with their code; `got` = who each mail it took went to."""

    def __init__(self, no: dict):
        self.no, self.got = no, []
        self.s = socket.create_server(("127.0.0.1", 0))
        self.port = self.s.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                c, _ = self.s.accept()
            except OSError:
                return
            with contextlib.suppress(OSError), c, c.makefile("rwb") as f:
                def say(x):
                    f.write(x.encode() + b"\r\n")
                    f.flush()
                say("220 hi")
                to: list = []
                while ln := f.readline().decode().strip():
                    up = ln.upper()
                    if up.startswith("RCPT"):
                        a = re.search("<(.*?)>", ln).group(1)
                        if a in self.no:
                            say(f"{self.no[a]} no")
                        else:
                            to.append(a)
                            say("250 ok")
                    elif up == "DATA":
                        say("354 go")
                        while f.readline() not in (b".\r\n", b""):
                            pass
                        self.got.append(to)
                        say("250 ok")
                    elif up == "QUIT":
                        say("221 bye")
                        break
                    else:
                        if up.startswith(("MAIL", "RSET")):
                            to = []
                        say("250 ok")


@pytest.fixture()
def mail(channels, monkeypatch):
    monkeypatch.setenv("BM_RETRY_WAIT", "0.01")
    made = []

    def make(**no):
        m = Mail({f"{k}@example.com": v for k, v in no.items()})
        made.append(m)
        return m, {"notify": {"email_to": "good@example.com, bad@example.com", "email_from": "pc@example.com",
                              "smtp_host": "127.0.0.1", "smtp_port": m.port, "smtp_security": "none"}}
    yield make
    for m in made:
        m.s.close()


def test_a_mail_goes_once_to_who_took_it(mail):
    """alerts-2: one refused address, and everybody else got each alert four times (root's: every 15 minutes)."""
    m, st = mail(bad=550)
    assert BM.send_overdue(st, "t", "x") and m.got == [["good@example.com"]]
    m.got.clear()
    left: list = []
    assert BM.deliver_outbox_note(st, {"kind": "x", "job": "j", "title": "t", "detail": "d"}, checkin=False, left=left)
    assert left == [] and len(m.got) == 1
    # (an address that isn't taken yet: tried again, it alone)
    m, st = mail(bad=451)
    left = []
    assert BM.deliver_outbox_note(st, {"kind": "x2", "job": "j", "title": "t", "detail": "d"}, checkin=False, left=left)
    assert left == ["email to bad@example.com"] and m.got == [["good@example.com"]]
    m.no.clear()
    left2: list = []
    assert BM.deliver_outbox_note(st, {"kind": "x2", "job": "j", "title": "t", "detail": "d"}, checkin=False, only=set(left), left=left2)
    assert left2 == [] and m.got == [["good@example.com"], ["bad@example.com"]]
    # (refused for good at the second try: done, not for two days)
    m.no["bad@example.com"] = 550
    assert BM.deliver_outbox_note(st, {"kind": "x2", "job": "j", "title": "t", "detail": "d"}, checkin=False, only=set(left), left=left2)
    assert left2 == [] and len(m.got) == 2
    # (nobody took it: that is not sent)
    m, st = mail(bad=550, good=550)
    assert not BM.send_overdue(st, "t", "x") and m.got == []


def test_the_alert_helper_mails_once(mail, channels):
    """alerts-2, in bm-alert.py: the program your own jobs send with."""
    m, st = mail(bad=550)
    home = channels / "home"
    (home / ".config" / "backupmanager").mkdir(parents=True)
    (home / ".config" / "backupmanager" / "state.json").write_text(json.dumps(st))
    f = channels / "bm-alert.py"
    f.write_text(BM.alert_helper_text().replace(str(BM.CONFIG_DIR), str(home / ".config" / "backupmanager")))
    go = lambda: subprocess.run([BM.system_python(), str(f), "send", "t", "15158332", "text", "Test", "job on pc"], capture_output=True,  # noqa: E731
                                text=True, timeout=60, env={**os.environ, "HOME": str(home), "BM_RETRY_WAIT": "0.01", "BM_NOTIFY_STRICT": "2", "BM_CHECKIN": "0"})
    r = go()
    assert r.returncode == 0 and m.got == [["good@example.com"]], (r, m.got)
    m.got.clear()
    m.no["bad@example.com"] = 451
    assert go().returncode == 0 and m.got == [["good@example.com"]]


# ---------------------------------------------------------------------------------------------- ntfy
def test_a_report_too_big_for_ntfy_still_leaves_the_text(channels):
    """alerts-15: the server hangs up in the middle of it — a broken pipe, and the text was never sent alone."""
    s = socket.create_server(("127.0.0.1", 0))
    got = []

    def serve():
        while True:
            try:
                c, _ = s.accept()
            except OSError:
                return
            with contextlib.suppress(OSError), c:
                d = b""
                while b"\r\n\r\n" not in d:
                    d += c.recv(4096)
                head, _, body = d.partition(b"\r\n\r\n")
                if b"filename:" in head.lower():
                    c.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\x01\0\0\0\0\0\0\0")
                    continue        # (closed at once: the rest of it is refused)
                n = int(re.search(rb"(?i)content-length: (\d+)", head).group(1))
                while len(body) < n:
                    body += c.recv(4096)
                got.append(body.decode())
                c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
    threading.Thread(target=serve, daemon=True).start()
    d = channels / "skipped"
    d.mkdir()
    rep = d / "restic-x--2026-12-16_01-02-03.txt"
    rep.write_bytes(b"/a/file\n" * 700_000)
    try:
        st = {"notify": {"ntfy_url": f"http://127.0.0.1:{s.getsockname()[1]}/t"}}
        assert BM._send_notifications(st, "t", "many files left out", attach=str(rep)) == []
        assert got == ["many files left out"]
    finally:
        s.close()


# ---------------------------------------------------------------------------------------------- said only once it's said
def test_an_unusual_backup_is_told_when_the_network_is_back(tmp_path, monkeypatch):
    """alerts-3: tried once and noted as told, whatever came of it."""
    monkeypatch.setattr(BM, "ANOMALY_SEEN", tmp_path / "seen.json")
    monkeypatch.setenv("BM_RETRY_WAIT", "0")
    monkeypatch.setattr(BM, "backup_anomalies", lambda st: [{"name": n, "job": {}, "log": n, "why": ["w"]} for n in ("a", "b")])
    net, tries = [False], []

    def send(st, title, text, report=None, **k):
        tries.append(title)
        report["sent"] = int(net[0])
        return ["Gotify: broken for good"] + ([] if net[0] else ["ntfy: no network"])
    monkeypatch.setattr(BM, "send_notifications", send)
    assert BM.anomaly_alerts({}, wait=False) == 0 and len(tries) == 2, "the end of a backup isn't held up"
    tries.clear()
    assert BM.anomaly_alerts({}) == 0 and len(tries) == 5, "waited for the network, once"
    net[0] = True
    assert BM.anomaly_alerts({}, wait=False) == 2 and BM.anomaly_alerts({}) == 0


def test_waiting_for_the_network_forgets_no_other_run(tmp_path, monkeypatch):
    """The daily check waits for minutes: what a backup that ended meanwhile told stays told."""
    monkeypatch.setattr(BM, "ANOMALY_SEEN", tmp_path / "seen.json")
    monkeypatch.setattr(BM, "backup_anomalies", lambda st: [{"name": "a", "job": {}, "log": "a", "why": ["w"]}])

    def send(*a, **k):
        (tmp_path / "seen.json").write_text('["b"]')
        return True
    monkeypatch.setattr(BM, "send_overdue", send)
    assert BM.anomaly_alerts({}) == 1 and json.loads((tmp_path / "seen.json").read_text()) == ["a", "b"]


def test_a_reminder_counts_when_it_arrived(monkeypatch):
    """alerts-10: its time started over before it was sent."""
    j = {"id": "r8live", "label": "Live", "source": "/a", "dest": "/b", "dests": ["/b"], "mode": "oneway", "trigger": "realtime"}
    d = BM.sync_run_dirs(j)["status"]
    d.mkdir(parents=True, exist_ok=True)
    h, a = d / "r8live.held.x", d / "r8live.asked.x"
    h.write_text("deletes 30 70 100\n/b\n")
    a.write_text("")
    os.utime(a, (time.time() - 8 * 86400,) * 2)
    sent, net = [], [False]
    monkeypatch.setenv("BM_RETRY_WAIT", "0")

    def send(st, title, text, report=None, **k):
        sent.append(title)
        if report is not None:
            report["sent"] = int(net[0])
        return [] if net[0] else ["ntfy: no network"]
    monkeypatch.setattr(BM, "send_notifications", send)
    monkeypatch.setattr(BM, "load_state", lambda: {"syncs": [j], "notify": {"stale_alerts": False, "digest": False}})
    for f in ("write_prom_metrics", "anomaly_alerts", "refresh_sizes", "limit_alerts"):
        monkeypatch.setattr(BM, f, lambda *x, **k: None)
    monkeypatch.setattr(BM, "save_measured", lambda *x, **k: None)
    try:
        BM.run_health_alerts()
        assert len(sent) == 4
        net[0] = True
        BM.run_health_alerts()
        BM.run_health_alerts()
        assert len(sent) == 5 and "waits for your answer" in sent[-1]
    finally:
        h.unlink()
        a.unlink()


def test_a_storage_limit_isnt_said_daily_for_one_broken_service(monkeypatch):
    """The same as alerts-2: one service (or address) that never takes it made the others hear it every day."""
    n = []

    def send(*a, report=None, **k):
        n.append(1)
        if report is not None:
            report["sent"] = 1
        return ["Gotify: broken"]
    monkeypatch.setattr(BM, "send_notifications", send)
    monkeypatch.setattr(BM, "limit_rows", lambda st: [{"place": "/mnt/b", "pct": 95}])
    monkeypatch.setattr(BM, "limit_level", lambda r: 2)
    monkeypatch.setattr(BM, "limit_text", lambda r: "x")
    st = {"dest_limits": {"/mnt/b": 1}}
    BM.limit_alerts(st)
    BM.limit_alerts(st)
    assert len(n) == 1


# ---------------------------------------------------------------------------------------------- health
def test_when_a_run_started_is_not_when_it_was_looked_at(tmp_path):
    """alerts-7: the age came from /proc/PID's own time — when somebody first looked."""
    f = tmp_path / "job) 1 (x.sh"      # (its name is in /proc/PID/stat)
    f.write_text("#!/bin/bash\nread -r _\n")
    f.chmod(0o755)
    t0 = time.time()
    p = subprocess.Popen([str(f)], stdin=subprocess.PIPE)
    try:
        time.sleep(1.2)
        began = BM.script_running_since(str(f))
        assert began is not None and abs(began - t0) < 1, (began, t0)

        class Proc:     # (what an entry made just now looks like)
            def __truediv__(self, n):
                return Path(f"/proc/{p.pid}") / n

            def stat(self):
                raise AssertionError("its own time isn't asked")
        assert abs(BM.process_started(Proc()) - t0) < 1
    finally:
        p.communicate(b"\n", timeout=10)
    assert BM.script_running_since(str(f)) is None


def test_check_ins_name_the_computer_without_hostname(tmp_path, monkeypatch):
    """alerts-8: no `hostname` program, no name: two computers reported to one check. And a rewrite brings the fix."""
    b = tmp_path / "bin"
    b.mkdir()
    for t in ("bash", "tr", "sed", "cut", "grep", "md5sum", "cat"):
        if shutil.which(t):
            (b / t).symlink_to(shutil.which(t))
    (b / "uname").write_text('#!/bin/bash\n[[ "$1" == -n ]] && echo homeserver.example.lan\n')
    (b / "curl").write_text(f'#!/bin/bash\nwhile (( $# )); do [[ "$1" == -K ]] && cat "$2" >> {tmp_path}/asked; shift; done\n')
    for f in ("uname", "curl"):
        (b / f).chmod(0o755)
    cc = {"kind": "hc", "base": "https://hc.example", "key": "k", "url_ok": "", "url_fail": "", "heartbeat": False, "minutes": 15}
    monkeypatch.setattr(BM, "CHECKIN_BIN", tmp_path / "cfg" / "bm-checkin.sh")
    monkeypatch.setattr(BM, "NOTIFY_SECRETS", tmp_path / "s.json")
    monkeypatch.setattr(BM, "OS_ALERTS_SCRIPT", tmp_path / "none.sh")
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
    assert BM.regenerate_alert_scripts({}, False) == ["Rewrote 0 script(s)."] and not BM.CHECKIN_BIN.exists(), "off stays off"
    BM.save_notify_secrets({"checkin": cc})
    assert BM.regenerate_alert_scripts({}, False) == ["Rewrote 1 script(s)."]
    assert BM.CHECKIN_BIN.stat().st_mode & 0o777 == 0o700
    subprocess.run([shutil.which("bash"), str(BM.CHECKIN_BIN), "ok", "Restic backup", "Documents"], env={"PATH": str(b)}, timeout=30)
    assert "/k/homeserver-restic-backup-documents?" in (tmp_path / "asked").read_text()


def test_secrets_survive_a_write_that_fails(tmp_path, monkeypatch):
    """alerts-9: emptied first, then written: a full disk left nothing of the passwords."""
    f = tmp_path / "real.json"
    link = tmp_path / "notify-secrets.json"
    link.symlink_to(f)
    monkeypatch.setattr(BM, "NOTIFY_SECRETS", link)
    BM.save_notify_secrets({"smtp_pass": "one"})
    assert f.stat().st_mode & 0o777 == 0o600 and link.is_symlink()
    real = BM.os.fdopen

    class Full:
        def __init__(self, fh):
            self.fh = fh

        def __enter__(self):
            return self

        def __exit__(self, *a):
            self.fh.close()

        def write(self, t):
            self.fh.write(t[:3])
            self.fh.flush()
            raise OSError(28, "No space left on device")
    ch = tmp_path / "ch.url"
    BM._write_private(ch, "https://a")
    monkeypatch.setattr(BM.os, "fdopen", lambda fd, *a, **k: Full(real(fd, *a, **k)))
    for go in (lambda: BM.save_notify_secrets({"smtp_pass": "two"}), lambda: BM._write_private(ch, "https://b")):
        with pytest.raises(OSError):
            go()
    monkeypatch.setattr(BM.os, "fdopen", real)
    assert BM.notify_secrets() == {"smtp_pass": "one"} and ch.read_text() == "https://a\n"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["ch.url", "notify-secrets.json", "real.json"]


def test_a_file_name_is_no_failed_run(tmp_path):
    """alerts-12: the monthly report counted a good run as failed for a file called "holiday!!!.jpg"."""
    job = {"name": "r8month", "source": str(tmp_path), "sources": [str(tmp_path)], "repo": str(tmp_path / "r"), "password_file": "/tmp/p"}
    log_dir, slug = BM._job_logs("restic", job)
    Path(log_dir).mkdir(parents=True, exist_ok=True)
    f = Path(log_dir) / f"{slug}-2026-12-01_02-00-00.log"
    f.write_text("error: open /d/holiday!!!.jpg: permission denied\nerror: /d/backup failed.txt\nCompleted restic backup with warnings\n=== done\n")
    try:
        assert BM.month_runs("restic", job) == (1, 0)
        f.write_text("!!! backup failed\n")
        assert BM.month_runs("restic", job) == (1, 1)
    finally:
        f.unlink()


def test_ransom_check_lists_every_destination_of_a_merged_plan():
    """alerts-13."""
    j = {"name": "p", "plan_id": "p", "uri": "rest:http://nas/p", "merged_plans": [
        {"name": "q", "uri": "/mnt/usb/r"}, {"name": "o", "uri": "/mnt/old", "disabled": True}]}
    rows = BM.ransom_report({"backrest_jobs": [j]})
    assert [r["repo"] for r in rows] == ["rest:http://nas/p", "/mnt/usb/r"] and rows[1]["grade"] == "❌"
    assert all(r["jobref"] is j for r in rows)


def test_a_check_that_found_it_in_use_undoes_nothing():
    """alerts-14."""
    job = {"name": "r8check"}
    BM.RESTIC_LOGS_DIR.mkdir(parents=True, exist_ok=True)
    made, now = [], time.time()

    def log(day, text, ago):
        p = BM.RESTIC_LOGS_DIR / f"check-{BM.job_stem('restic', job)}-2026-12-{day:02d}_01-02-03.log"
        p.write_text(text + "\n")
        os.utime(p, (now - ago * 86400,) * 2)
        made.append(p)
    busy = "=== RESULT: no problems found; in use, so not checked: /r (checked next time) ==="
    try:
        log(14, busy, 2)
        assert BM._log_time("restic", job, "check") is None and "in use" in BM.last_check_result("restic", job)
        log(7, "=== RESULT: all repositories OK ===", 9)
        assert abs(BM._log_time("restic", job, "check") - (now - 9 * 86400)) < 5
        assert BM.last_check_result("restic", job).startswith("✅")
        log(8, "=== RESULT: problems in /r ===", 8)
        assert BM._log_time("restic", job, "check") is None and BM.last_check_result("restic", job).startswith("❌")
    finally:
        for p in made:
            p.unlink(missing_ok=True)


# ---------------------------------------------------------------------------------------------- the windows
def _in_app(check):
    async def go():
        app = BM.BackupManagerApp()
        async with app.run_test(size=(140, 50)) as pilot:
            await pilot.pause(0.3)
            await check(app, pilot)
    asyncio.run(go())


def test_removing_the_universal_webhook_names_who_uses_it(bm, channels, monkeypatch):
    """alerts-6: it said "No job sends to it", and every job was without Discord afterwards."""
    async def check(app, pilot):
        app.state["notify"] = {}
        app.state["syncs"] = [{"id": "s1", "label": "Photos"}, {"id": "s2", "label": "Quiet", "alert": "off"}, {"id": "s3", "label": "Own", "alert": "other"}]
        BM.save_channel(app.state, "main", HOOK % 1)
        BM.save_channel(app.state, "other", HOOK % 2)
        menus, asked = [], []
        monkeypatch.setattr(app, "_menu_fns", lambda title, items: menus.append((title, items)))
        monkeypatch.setattr(app, "_confirm", lambda title, body, label, yes, *a, **k: asked.append((body, yes)))
        pick = lambda word: next(f for lb, f in menus[-1][1] if word in lb)()  # noqa: E731
        app._discord_channel_menu("main")
        assert "1 job" in menus[-1][0]
        pick("Remove this webhook")
        pick("None:")
        assert "Photos" in asked[-1][0] and "nothing to Discord" in asked[-1][0] and "Quiet" not in asked[-1][0] and "Own" not in asked[-1][0]
        pick("'other'")
        assert "Photos" in asked[-1][0] and "'other' instead" in asked[-1][0]
        asked[-1][1]()
        assert BM.discord_channels(app.state) == ["other"] and BM.job_channel(app.state, app.state["syncs"][0]) == "other"
        assert BM.DEFAULT_CHANNEL_FILE.read_text().strip() == HOOK % 2
        app.state["syncs"] = []
        app._discord_channel_menu("other")
        pick("Remove this webhook")
        assert "No job sends to it" in asked[-1][0]
    _in_app(check)


def test_a_webhook_for_one_job_only(bm, channels, monkeypatch):
    """alerts-16: unticked, and it became everybody's anyway."""
    async def check(app, pilot):
        app.state["notify"] = {}
        menus, forms = [], []
        monkeypatch.setattr(app, "_menu_fns", lambda title, items: menus.append(title))
        monkeypatch.setattr(app, "push_screen", lambda scr, cb=None, **k: forms.append(cb))
        app._discord_channel_form()
        forms[-1]({"name": "family", "url": HOOK % 3, "make_default": False})
        assert BM.discord_channels(app.state) == ["family"] and BM.default_channel(app.state) == "" and not BM.DEFAULT_CHANNEL_FILE.exists()
        assert "send nothing to Discord" in menus[-1]
        app._discord_channel_form("family")
        forms[-1]({"url": HOOK % 4})
        assert BM.default_channel(app.state) == "" and BM.channel_url("family") == HOOK % 4
        app._discord_channel_form()
        forms[-1]({"name": "all", "url": HOOK % 5, "make_default": True})
        assert BM.default_channel(app.state) == "all" and BM.DEFAULT_CHANNEL_FILE.read_text().strip() == HOOK % 5
        # (a disk with no room: said, no crash, the old address still there)
        said = []
        monkeypatch.setattr(app, "_result", lambda title, ok, text: said.append((ok, text)))

        def full(*a, **k):
            raise OSError(28, "No space left on device")
        monkeypatch.setattr(BM.tempfile, "mkstemp", full)
        app._discord_channel_form("all")
        forms[-1]({"url": HOOK % 6})
        assert said and said[0][0] is False and "No space left" in said[0][1] and BM.channel_url("all") == HOOK % 5
    _in_app(check)


def test_applying_to_every_job_says_when_it_didnt(bm, monkeypatch):
    """alerts-17: a green window over a job that kept its old script."""
    async def check(app, pilot):
        said = []
        monkeypatch.setattr(app, "_result", lambda title, ok, text: said.append((ok, text)))
        for notes, root, want in ((["⚠️ a: not rewritten (x)", "Rewrote 1 script(s)."], False, False), (["Rewrote 2 script(s)."], False, True),
                                  (["Rewrote 2 script(s)."], True, False)):
            monkeypatch.setattr(BM, "rewrite_all_job_files", lambda st, ok, notes=notes: notes)
            monkeypatch.setattr(BM, "state_has_root_jobs", lambda st, root=root: root)
            said.clear()
            app._notify_apply_all()
            for _ in range(100):
                await pilot.pause(0.05)
                if said:
                    break
            assert said[0][0] is want and ("Every job now sends" in said[0][1]) is want, said
    _in_app(check)


def test_os_alerts_can_be_tested_without_discord(bm, channels, monkeypatch):
    """alerts-x1: "Pick a Discord webhook first", though ntfy is set up and the alerts go there."""
    async def check(app, pilot):
        app.state["notify"] = {"ntfy_url": "https://ntfy.example.invalid/t"}
        app.state["os_alerts"] = {}
        ran, said = [], []
        monkeypatch.setattr(BM, "write_os_alerts_script", lambda st: None)
        monkeypatch.setattr(BM, "_run_quiet", lambda cmd, **k: ran.append(cmd[-1]) or (0, ""))
        monkeypatch.setattr(app, "set_status", lambda t, *a, **k: said.append(t))
        app._switch_to_view("view-osalerts")
        await pilot.pause(0.5)
        app._handle_osalerts_button("btn-osa-test")
        assert "--test" in ran and "ntfy" in said[-1], (ran, said)
        ran.clear()
        app.state["notify"] = {}
        app._handle_osalerts_button("btn-osa-test")
        assert "--test" not in ran and "Nowhere to send it" in said[-1]
    _in_app(check)
