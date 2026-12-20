"""Round 9 of the review, area "health and alerts": what the daily disk check remembers (docs/DECISIONS.md, 2026-12-16), "not checked" is never
"healthy", "Forget this disk", a folder called "room-403" isn't a refused login, the reports look at the syncs, the check-in test can fail."""
import http.server
import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pytest
from conftest import load_bm

BM = load_bm()
pytestmark = pytest.mark.filterwarnings("ignore")
needs_bash = pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")


class Disks:
    """The generated check, with stand-ins for every tool it asks. disks: {device: (serial, wwn, port, smart)}; smart: ok, asleep,
    unreadable, part, or a number of reallocated sectors."""

    def __init__(self, tmp: Path):
        self.st, self.out, self.bin, self.box = tmp / "state", tmp / "out", tmp / "bin", tmp / "box"
        for d in (self.st, self.bin, self.box):
            d.mkdir()
        self.plan = tmp / "plan"
        self.pools, self.bad_pools, self.btrfs = ["tank"], {}, {}
        tools = {
            "lsblk": f'case "$*" in *UUID*) cat {tmp}/uuids; exit 0 ;; esac\nC=0; case "$*" in *SERIAL*) C=2 ;; *WWN*) C=3 ;; *MODEL*) echo "Model X"; exit 0 ;; esac\n'
                     f'[ $C = 0 ] && {{ awk -F"|" \'{{print $1" disk"}}\' {self.plan}; exit 0; }}\n'
                     f'for D; do :; done; awk -F"|" -v d="$D" -v c=$C \'$1==d{{print $c}}\' {self.plan}\n',
            "udevadm": f'for D; do :; done; awk -F"|" -v d="$D" \'$1==d && $4!=""{{print "ID_PATH="$4}}\' {self.plan}\n',
            "smartctl": f'for D; do :; done; S=$(awk -F"|" -v d="$D" \'$1==d{{print $5}}\' {self.plan}); echo "$D" >> {tmp}/asked\n'
                        'case "$S" in asleep) case "$*" in *standby*) exit 7 ;; *) exit 0 ;; esac ;; unreadable) exit 2 ;; part) exit 4 ;; ok) exit 0 ;; esac\n'
                        'echo "  5 Realloc x x x x x x x $S"\n',
            # (the real one says "no pools available" on its error output, and ends well)
            "zpool": f'case "$1" in list) cat {tmp}/pools ;; *) if grep -q "no pools" {tmp}/zstatus; then cat {tmp}/zstatus >&2; else cat {tmp}/zstatus; fi ;; esac\n',
            "findmnt": f"cat {tmp}/mounts 2>/dev/null\n",
            "btrfs": f'[ "$1" = device ] || exit 0\nF="{tmp}/fs-$(basename "$3")"; [ -e "$F" ] || exit 1; cat "$F"\n',
        }
        for n, body in tools.items():
            (self.bin / n).write_text("#!/bin/bash\n" + body)
            (self.bin / n).chmod(0o755)
        self.tmp = tmp
        self.text = BM.disk_health_script({}).replace("STATE=/var/lib/backupmanager;", f"STATE={self.st};").replace(
            "MSG=(); SIGS", f'bm_outbox() {{ [ -d {self.box} ] || return 1; echo "[$1$4] $3" >> {self.out}; }}\nMSG=(); SIGS', 1)

    def look(self, disks: dict) -> None:
        self.plan.write_text("".join(f"{d}|" + "|".join(str(x) for x in v) + "\n" for d, v in disks.items()))
        (self.tmp / "pools").write_text("".join(p + "\n" for p in self.pools))
        (self.tmp / "zstatus").write_text("".join(f"  pool: {p}\n state: {s}\n" for p, s in self.bad_pools.items()) or
                                          ("all pools are healthy\n" if self.pools else "no pools available\n"))
        (self.tmp / "mounts").write_text("".join(f"{m} {u}\n" for m, (u, _e) in self.btrfs.items()))
        (self.tmp / "uuids").write_text("".join(f"{u}\n" for u, _e in self.btrfs.values()))
        for f in self.tmp.glob("fs-*"):
            f.unlink()
        for m, (_u, e) in self.btrfs.items():
            if e is not None:
                (self.tmp / f"fs-{Path(m).name}").write_text(f"[/dev/x].corruption_errs {e}\n")

    def run(self, disks: dict, *args, rc: int = 0) -> str:
        self.look(disks)
        self.out.write_text("")
        for f in self.st.glob("disk-unreadable-*"):
            os.utime(f, (1, 1))                            # (a week and more)
        r = subprocess.run(["bash", "-c", self.text, "x", *(args or [""])], capture_output=True, text=True, timeout=60,
                           env={**os.environ, "PATH": f"{self.bin}:{os.environ['PATH']}"})
        assert r.returncode == rc and not r.stderr, r.stdout + r.stderr
        return r.stdout if args else self.out.read_text()


@pytest.fixture()
def disks(tmp_path):
    return Disks(tmp_path)


def _one(smart, dev="/dev/sdb", serial="SER1") -> dict:
    return {dev: (serial, "", "", smart)}


# ---------------------------------------------------------------- the rule, over everything the check looks at
@needs_bash
@pytest.mark.parametrize("what", ["disk", "unreadable disk", "btrfs", "zfs"])
def test_only_a_check_that_passed_ends_a_warning(disks, what):
    """Away, asleep, unreadable for weeks: nothing is sent, no "ok" either; back with the same problem (under another name): not news.
    Checked and passed: one "ok"; after that the same problem is news."""
    d = disks

    def step(how: str) -> str:
        if what == "btrfs":
            d.btrfs = {} if how == "away" else {"/mnt/R&D-" + ("2" if how == "bad again" else "1"): ("uu-1", {"can't": None, "ok": 0}.get(how, 3))}
            return d.run({})
        if what == "zfs":
            d.pools = [] if how == "away" else ["tank", "usb"]
            d.bad_pools = {"usb": "DEGRADED"} if how.startswith("bad") else {}
            if how == "can't":
                d.pools = ["tank"]          # (another pool is here and fine)
            return d.run({})
        bad = 12 if what == "disk" else "unreadable"
        if how == "away":
            return d.run({})
        if how == "can't":
            return d.run(_one("asleep" if what == "disk" else "part"))
        return d.run(_one("ok" if how == "ok" else bad, "/dev/sdc" if how == "bad again" else "/dev/sdb"))
    first = step("bad")
    if what == "unreadable disk":
        assert first == ""                  # (said after a week)
        first = step("bad")
    assert first.count("🩺") == 1 and "@DISK@" not in first and ("R&D-1" in first or what != "btrfs"), first
    said = [f for f in d.st.glob("disk-said-*")]
    assert len(said) == 1
    for _ in range(2):
        assert step("bad") == ""
        assert step("away") == "" and (d.st / "disk-health.sig").exists()
        for f in d.st.glob("disk-*"):       # (months later)
            os.utime(f, (time.time() - 200 * 86400,) * 2)
        assert step("away") == "" and said[0].exists()
        if what == "disk":
            (d.st / "disk-checked-SER1").touch()
        assert step("can't") == "", "couldn't look isn't healthy"
        assert step("bad again") == "", "the same one, under another name"
    assert step("ok") == "[ok] \n" and not list(d.st.glob("disk-said-*")) and step("ok") == ""
    again = step("bad")
    assert "🩺" in (again or step("bad")), "it came back"


@needs_bash
def test_two_disks_with_one_serial_number_are_told_apart(disks):
    """A dock with one chip for two bays. By WWN where that differs, else by the port."""
    for i, (w1, w2) in enumerate((("w1", "w2"), ("same", "same"), ("", ""))):
        for f in disks.st.iterdir():
            f.unlink()

        def two(a, b, w1=w1, w2=w2) -> dict:
            return {"/dev/sdb": ("DOCK1", w1, "port-1", a), "/dev/sdc": ("DOCK1", w2, "port-2", b)}
        first = disks.run(two("ok", 12))
        assert "/dev/sdc: 12 realloc" in first and "/dev/sdb" not in first
        assert disks.run(two("asleep", 12)) == "" and disks.run(two("ok", "asleep")) == "", "the healthy one's pass isn't the other one's"
        assert len(list(disks.st.glob("disk-said-*"))) == 1
        out = disks.run(two("asleep", 13))
        assert "/dev/sdc: 13" in out and "/dev/sdb" not in out
        # each alone in the dock later: still told apart
        assert disks.run({k: v for k, v in two("ok", 13).items() if k == "/dev/sdb"}) == ""
        assert disks.run(two("ok", "ok")) == "[ok] \n", i
        # one that can't be read for a week isn't hidden by its readable twin
        assert disks.run(two("unreadable", "ok")) == "" and "/dev/sdb: its health" in disks.run(two("unreadable", "ok"))


@needs_bash
def test_a_shared_note_from_before_ends_when_both_were_checked(disks):
    (disks.st / "disk-said-DOCK1").write_text("⚠️ @DISK@: 12 reallocated sectors\n")
    (disks.st / "disk-health.sig").write_text("abc\n")

    def two(a, b) -> dict:
        return {"/dev/sdb": ("DOCK1", "w1", "", a), "/dev/sdc": ("DOCK1", "w2", "", b)}
    disks.run({})
    for w in ("w1", "w2"):
        (disks.st / f"disk-checked-DOCK1~{w}").touch()
    assert disks.run(two("ok", "asleep")) == "" and (disks.st / "disk-said-DOCK1").exists(), "which of the two had it isn't known"
    assert disks.run(two("ok", 12)) == "", "told already, before they were told apart"
    assert not (disks.st / "disk-said-DOCK1").exists() and (disks.st / "disk-said-DOCK1~w2").exists()
    assert disks.run(two("ok", "ok")) == "[ok] \n"


@needs_bash
def test_a_shared_note_isnt_ended_by_the_healthy_one_alone(bm, disks, monkeypatch):
    """Seen both once, and from then on only the healthy one is plugged in: the other one wasn't checked. Gone for good: it can be forgotten."""
    (disks.st / "disk-said-DOCK1").write_text("#/dev/sdb|Old one|DOCK1|2026-12-01\n⚠️ @DISK@: 12 reallocated sectors\n")
    (disks.st / "disk-health.sig").write_text("abc\n")
    (disks.st / "disk-checked-DOCK1~w2").touch()
    ok1 = {"/dev/sdb": ("DOCK1", "w1", "", "ok")}
    both = {**ok1, "/dev/sdc": ("DOCK1", "w2", "", "asleep")}
    assert disks.run(both) == "" and disks.run(ok1) == "" and disks.run(ok1) == "", "no ok: the other one wasn't checked"
    assert (disks.st / "disk-said-DOCK1").exists()
    monkeypatch.setattr(bm, "DISK_STATE_DIR", disks.st)
    monkeypatch.setenv("PATH", f"{disks.bin}:{os.environ['PATH']}")
    disks.look(both)
    assert bm.disks_away() == []
    disks.look(ok1)
    assert [a["name"] for a in bm.disks_away()] == ["Old one"]


@needs_bash
def test_a_look_never_says_healthy_about_what_wasnt_checked(disks):
    """What "Daily Check & Alerts" shows right after it's switched on; and a look remembers nothing: the first alert still comes."""
    assert "All disks look healthy." in disks.run(_one("ok"), "--dry-run")
    for smart in ("unreadable", "part"):
        out = disks.run(_one(smart), "--dry-run")
        assert "healthy" not in out and "Not checked now:" in out and "/dev/sdb" in out, out
    assert "healthy" not in disks.run(_one("asleep"), "--dry-run")
    assert "12 reallocated" in disks.run(_one(12), "--dry-run") and "12 reallocated" in disks.run(_one(12))
    disks.run(_one("ok"), "--dry-run")
    assert "still open" in disks.run({}, "--dry-run").lower(), "a look at a good moment clears nothing it would say"
    disks.run(_one(12), "--test")
    assert disks.run(_one(12)) == ""


@needs_bash
def test_a_look_on_a_computer_without_pools_or_without_disks_to_ask(disks):
    """ZFS installed and no pool: nothing is unchecked. No disk with SMART at all (a virtual machine): not "all healthy"."""
    disks.pools = []
    assert disks.run(_one("ok"), "--dry-run") == "All disks look healthy.\n"
    out = disks.run({}, "--dry-run")
    assert "healthy" not in out and "no disk here" in out
    assert disks.run({}) == "" and disks.run({}) == ""


@needs_bash
def test_a_failing_disk_that_answers_only_in_part_was_checked(disks):
    """Many USB adapters end with "a part couldn't be read" (4) every time: the verdict and the values came. Its older, lower counts don't stay open."""
    smart = disks.bin / "smartctl"
    smart.write_text(f'#!/bin/bash\necho "SMART overall-health self-assessment test result: FAILED!"\necho "ID# ATTRIBUTE_NAME"\n'
                     f'echo "  5 Realloc x x x x x x x $(cat {disks.tmp}/n)"\nexit 12\n')
    (disks.tmp / "n").write_text("3")
    assert "3 realloc" in disks.run(_one("x")) and disks.run(_one("x")) == ""
    (disks.tmp / "n").write_text("4")
    out = disks.run(_one("x"))
    assert "4 realloc" in out and "3 realloc" not in out and "Still open" not in out


@needs_bash
def test_the_last_disk_with_smart_can_be_forgotten_too(bm, disks, monkeypatch):
    """A small computer that runs from an SD card, and its only USB disk died: the warning stayed open for ever."""
    disks.run(_one(12))
    monkeypatch.setattr(bm, "DISK_STATE_DIR", disks.st)
    monkeypatch.setenv("PATH", f"{disks.bin}:{os.environ['PATH']}")
    disks.look({"/dev/mmcblk0": ("CARD", "", "", "ok")})
    assert [a["key"] for a in bm.disks_away()] == ["SER1"]
    disks.look({})
    assert bm.disks_away() == [], "no block device at all: that's no answer"


@needs_bash
def test_an_alert_names_whats_open_elsewhere_by_model_and_serial(disks):
    disks.run(_one(12))
    out = disks.run(_one(7, "/dev/sdb", "OTHER"))          # (another disk is called sdb now)
    assert "/dev/sdb: 7 realloc" in out and "Model X (SER1): 12 realloc" in out
    # nobody could be told: what's new is news again, what was told stays told
    shutil.rmtree(disks.box)
    disks.run({**_one(9, "/dev/sdb", "OTHER"), **_one(12, "/dev/sdd")}, rc=1)
    disks.box.mkdir()
    assert disks.run(_one(12)) == "" and "9 realloc" in disks.run(_one(9, "/dev/sdb", "OTHER"))


# ---------------------------------------------------------------- "Forget this disk"
@needs_bash
async def test_forget_this_disk(bm, disks, monkeypatch):
    """Only for a disk with an open warning that isn't connected; the window names disk and serial; plugged in again it's checked."""
    disks.run({**_one(12), **_one(3, "/dev/sdd", "HERE")})
    monkeypatch.setattr(bm, "DISK_STATE_DIR", disks.st)
    monkeypatch.setenv("PATH", f"{disks.bin}:{os.environ['PATH']}")
    real = bm._run_quiet
    ran = []

    def quiet(cmd, *a, **k):
        if cmd[0] == "sudo":
            if cmd[2] == "rm":
                ran.append(cmd)
                cmd = cmd[2:]
            else:
                return 1, ""
        return real(cmd, *a, **k)
    monkeypatch.setattr(bm, "_run_quiet", quiet)
    monkeypatch.setattr(bm, "run_systemctl_system_enabled", lambda u: True)
    monkeypatch.setattr(bm, "scrub_targets", lambda: [])
    disks.look({**_one(12), **_one(3, "/dev/sdd", "HERE")})
    assert bm.disks_away() == [] and not bm.forget_disk("SER1")[0], "it's connected"
    disks.look(_one(3, "/dev/sdd", "HERE"))
    away = bm.disks_away()
    assert [(a["key"], a["name"], a["serial"]) for a in away] == [("SER1", "Model X", "SER1")] and "12 realloc" in away[0]["lines"][0]
    (disks.bin / "lsblk").rename(disks.bin / "off")
    (disks.bin / "lsblk").write_text("#!/bin/bash\nexit 1\n")
    (disks.bin / "lsblk").chmod(0o755)
    assert bm.disks_away() == [], "couldn't look: nothing to forget"
    (disks.bin / "off").rename(disks.bin / "lsblk")
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(0.5)
        while len(app.screen_stack) > 1:
            app.pop_screen()
        app._prime_sudo = lambda: True
        done, asked = [], []
        app._result = lambda t, ok, m: done.append((ok, m))
        app._confirm = lambda t, body, label, yes, *a, **k: asked.append((body, yes))
        app._dh_refresh = lambda prompt=True: None
        app._switch_to_view("view-diskhealth")
        await pilot.pause(0.5)
        btn = app.query_one("#btn-dh-forget", bm.Button)
        healthy = {"dev": "/dev/sdd", "model": "m", "ok": True, "issues": []}
        app._dh_show([dict(healthy)], [], [])
        assert not btn.display and "all healthy" in str(app.query_one("#dh-summary", bm.Label).render())
        app._dh_show([dict(healthy), {"dev": "/dev/sde", "model": "", "ok": None, "issues": []}], [], bm.disks_away())
        text = str(app.query_one("#dh-summary", bm.Label).render())
        assert btn.display and "healthy" not in text and "1 not checked" in text and "1 not connected" in text
        btn.press()
        await pilot.pause(0.3)
        assert asked and "Model X" in asked[0][0] and "SER1" in asked[0][0] and not ran
        asked[0][1]()
        assert done[-1][0] and ran, done
    assert not (disks.st / "disk-said-SER1").exists() and (disks.st / "disk-said-HERE").exists()
    assert disks.run(_one(3, "/dev/sdd", "HERE")) == ""
    assert "12 realloc" in disks.run({**_one(12), **_one(3, "/dev/sdd", "HERE")}), "plugged in again: checked like any other"


# ---------------------------------------------------------------- why it failed: 401 / 403
REFUSED = [
    "2026/12/10 10:00:00 ERROR : room-9/x.txt: Failed to copy: googleapi: Error 403: The user does not have sufficient permissions",
    "2026/12/10 10:00:00 NOTICE: Failed to sync: webdav root: read metadata failed: 401 Unauthorized",
    "2026/12/10 10:00:00 ERROR : : error reading source directory: couldn't list files: googleapi: Error 401: Invalid Credentials, authError",
    "2026/12/10 10:00:00 ERROR : a/b: Failed to copy: operation error S3: PutObject, https response error StatusCode: 403, RequestID: X",
    'CRITICAL: Failed to create file system for "nas:x/y": HTTP error 403 (403 Forbidden) returned body: ""',
    'Failed to lsd: couldn\'t refresh: oauth2: "invalid_grant" "Token has been expired or revoked."',
    "2026/12/10 10:00:00 ERROR : x: Failed to copy: (401/expired_access_token)",
    "Fatal: unable to open config file: unexpected HTTP response (403): 403 Forbidden",
    "Fatal: unable to open repository at rest:http://h:8000/room/: server response unexpected: 401 Unauthorized (401)",
    "Save(<data/ab>) returned error, retrying after 1s: b2_upload_file: 403: no",
    "Fatal: unable to open config file: Stat: Access Denied.",
    "ERROR error connecting to repository: unexpected status code 403",
    # (from a real run of Kopia against a server that answers 401: the number is all it says)
    "error connecting to repository: unable to read format blob: unable to complete GetBlob(kopia.repository,0,-1) despite 10 retries: "
    "error determining sharded path: error getting sharding parameters for storage: ReadStream .shards: 401",
    'can\'t connect to storage: error retrieving storage config from bucket "room": Access Denied.',
    '2026/12/10 10:00:00 ERROR : a b.txt: Failed to copy: Error in call to API function "files/upload": expired_access_token/',
    "2026/12/10 10:00:00 ERROR : : error reading source directory: invalid_access_token/..",
    "2026/12/10 10:00:00 ERROR : a: Failed to copy: Unknown 401 (401 expired_auth_token)",
    "2026/12/10 10:00:00 ERROR : a: Failed to copy: InvalidAuthenticationToken: IDX14100: JWT is not well formed",
]
NOT_REFUSED = [
    "2026/12/10 10:00:00 ERROR : room-403/plan.txt: Failed to copy: failed to open source object: open /srv/room-403/plan.txt: permission denied",
    '2026/12/10 10:00:00 ERROR : room 403: error reading source directory: failed to open directory "room 403": open /srv/room 403: permission denied',
    "2026/12/10 10:00:00 ERROR : error 403: Failed to copy: permission denied",
    "2026/12/10 10:00:00 ERROR : forbidden: Failed to copy: permission denied",
    "error: open /srv/access denied/status 403/x: permission denied",
    "/srv/room 403/x: open: [Errno 13] Permission denied: 'x'",
    "Fatal: unable to save snapshot: write /mnt/room-403/r: no space left on device",
    'ERROR Error when processing "room-403/x": unable to open file: open /srv/room-403/x: permission denied',
    "tar: room 403/x: Cannot open: Permission denied",
    "/srv/status 403: dir_open: [Errno 13] Permission denied: 'status 403'",
    "Repository /srv/403 does not exist.",
    'rsync: [sender] send_files failed to open "/srv/room-403/x": Permission denied (13)',
    "unable to open repository at sftp:me@h:/room-403/r: dial tcp 10.0.0.1:22: connection refused",
]


@needs_bash
@pytest.mark.parametrize("line,refused", [(x, True) for x in REFUSED] + [(x, False) for x in NOT_REFUSED])
def test_a_refused_login_is_read_from_the_tools_words_not_from_a_name(tmp_path, line, refused):
    log = tmp_path / "run.log"
    log.write_text("started\n" + line + "\nroom-403/ok.txt\n")
    r = subprocess.run(["bash", "-c", BM.WHY_BASH + '\nbm_why "$1"', "x", str(log)], capture_output=True, text=True)
    assert r.stdout.startswith("login rejected") is refused and not r.stderr, r
    hint = BM.failure_hint(line) or ""
    assert ("login was refused" in hint or "login ran out" in hint) is refused, hint


@needs_bash
def test_the_reason_isnt_taken_from_a_notice_about_a_name(tmp_path):
    """Only rclone's closing "NOTICE: Failed to …" counts: not a note about a file called "Failures …"."""
    log = tmp_path / "run.log"
    log.write_text("2026/12/10 10:00:00 ERROR : a.txt: Failed to copy: something odd\n"
                   "2026/12/10 10:00:00 NOTICE: Family photos.txt: Can't follow symlink without -L/--copy-links\n")
    why = lambda: subprocess.run(["bash", "-c", BM.WHY_BASH + '\nbm_why "$1"', "x", str(log)], capture_output=True, text=True).stdout      # noqa: E731
    assert "something odd" in why()
    log.write_text("2026/12/10 10:00:00 NOTICE: Failure: access denied.txt: Can't follow symlink without -L/--copy-links\n")
    assert "login" not in why()
    log.write_text("2026/12/10 10:00:00 NOTICE: Failed to sync: webdav root: 401 Unauthorized\n")
    assert why().startswith("login rejected")


def test_the_hint_finds_the_reason_in_the_middle_of_a_long_text():
    assert "login was refused" in (BM.failure_hint("started\nReadStream .shards: 401\nended with exit code 1\n") or "")


@needs_bash
@pytest.mark.parametrize("tool", ["rclone", "restic", "borg"])
def test_a_folder_called_room_403_with_the_real_tools(tmp_path, tool):
    """A file in it can't be read, or the destination can't be written: permissions, not the login."""
    if not shutil.which(tool):
        pytest.skip(f"needs {tool}")
    if os.geteuid() == 0:
        pytest.skip("root reads everything")
    src, dst = tmp_path / "room-403", tmp_path / "room-403-copy"
    src.mkdir(), dst.mkdir()
    (src / "plan 403.txt").write_text("x")
    env = {**os.environ, "RESTIC_PASSWORD": "x", "BORG_PASSPHRASE": "x", "RCLONE_CONFIG": str(tmp_path / "none.conf")}
    dst.chmod(0o500)
    cmd = {"rclone": ["rclone", "copy", "--retries", "1", str(src), str(dst)], "restic": ["restic", "init", "-r", str(dst / "r")],
           "borg": ["borg", "init", "-e", "none", str(dst / "r")]}[tool]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=120, env=env)
    finally:
        dst.chmod(0o700)
    assert r.returncode
    log = tmp_path / "run.log"
    log.write_text(r.stdout + r.stderr)
    why = subprocess.run(["bash", "-c", BM.WHY_BASH + '\nbm_why "$1"', "x", str(log)], capture_output=True, text=True).stdout
    assert "login" not in why and "login" not in (BM.failure_hint(log.read_text()) or ""), why


@needs_bash
@pytest.mark.parametrize("code,word", [(401, "Unauthorized"), (403, "Forbidden")])
@pytest.mark.parametrize("tool", ["rclone", "restic"])
def test_a_real_refusal_is_still_a_refused_login(tmp_path, tool, code, word):
    if not shutil.which(tool):
        pytest.skip(f"needs {tool}")
    with _server(code) as url:
        env = {**os.environ, "RESTIC_PASSWORD": "x", "RCLONE_CONFIG": str(tmp_path / "none.conf"), "no_proxy": "127.0.0.1"}
        cmd = {"rclone": ["rclone", "lsf", "--retries", "1", "--low-level-retries", "1", "--webdav-url", url, ":webdav:room"],
               "restic": ["restic", "-r", f"rest:{url}/room/", "snapshots"]}[tool]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=60, env=env)
        except subprocess.TimeoutExpired as e:
            pytest.skip(f"{tool} kept trying: {e}")
    log = tmp_path / "run.log"
    log.write_text(r.stdout + r.stderr)
    why = subprocess.run(["bash", "-c", BM.WHY_BASH + '\nbm_why "$1"', "x", str(log)], capture_output=True, text=True).stdout
    assert why.startswith("login rejected"), (why, log.read_text())


# ---------------------------------------------------------------- the reports and the syncs
class _server:
    def __init__(self, code: int):
        class H(http.server.BaseHTTPRequestHandler):
            def _no(self):
                self.send_response(code)
                self.send_header("Content-Length", "0")
                self.end_headers()
            do_GET = do_HEAD = do_PROPFIND = do_POST = _no

            def log_message(self, *a):
                pass
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)

    def __enter__(self) -> str:
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{self.srv.server_address[1]}"

    def __exit__(self, *a):
        self.srv.shutdown()
        self.srv.server_close()


def _sync(name: str, tmp: Path, last: str = "", days: float = 0, ok_days: float | None = None, held: str = "", emptied: bool = False, **more) -> dict:
    j = {"id": f"r9ha-{name}", "label": name, "source": "/a", "dest": "/b", "mode": "oneway", "trigger": "cron-user", "schedule": "0 3 * * *",
         "script_path": str(tmp / f"{name}.sh"), **more}
    (tmp / f"{name}.sh").write_text("")
    os.utime(tmp / f"{name}.sh", (1, 1))
    d = Path(BM.sync_run_dirs(j)["status"])
    d.mkdir(parents=True, exist_ok=True)
    for f in d.glob(f"{j['id']}.*"):
        f.unlink()
    if last:
        (d / f"{j['id']}.last").write_text(f"{int(time.time() - days * 86400)}|{last}\n")
    if ok_days is not None:
        (d / f"{j['id']}.ok").write_text(str(int(time.time() - ok_days * 86400)))
    if held:
        (d / f"{j['id']}.held.abc").write_text(f"{held}\n/b\n")
    if emptied:
        (d / f"{j['id']}.emptied").write_text("1")
    return j


def test_a_waiting_sync_isnt_called_overdue_while_it_runs(tmp_path):
    """Held every day for nine days: it has its own reminder. A dead timer, or another failure behind the question: still said."""
    held = {"held": "deletes 35", "ok_days": 9}
    late = lambda **k: BM.sync_overdue({"syncs": [_sync("s", tmp_path, **k)]})      # noqa: E731
    assert late(last="error|0|exit code 7", days=0.5, **held) == []
    assert late(last="error|0|exit code 7", days=0.5, ok_days=9, emptied=True, mode="bisync") == []
    dead = late(last="error|0|exit code 7", days=6, **held)
    assert len(dead) == 1 and "waits for your answer" in dead[0]
    assert len(late(last="error|0|exit code 1", days=0.5, **held)) == 1, "it fails for another reason now"
    assert len(late(last="error|0|exit code 7", days=0.5, ok_days=9)) == 1, "no question is open"


@pytest.mark.parametrize("report", ["monthly_report", "everything_report"])
def test_reports_name_each_sync_that_needs_a_look_once(tmp_path, report):
    syncs = [_sync("fine", tmp_path, "ok|1|", 0.2, 0.2), _sync("failed", tmp_path, "error|0|exit code 1", 0.2, 1),
             _sync("skips", tmp_path, "skipped|0|no marker", 0.2, 1), _sync("waits", tmp_path, "error|0|exit code 7", 0.2, 9, "deletes 35"),
             _sync("late", tmp_path, "ok|1|", 30, 30), _sync("both", tmp_path, "error|0|exit code 7", 20, 30, "deletes 35"),
             _sync("handmade", tmp_path, "error|0|exit code 1", 3, trigger="manual"), _sync("paused", tmp_path, "error|0|exit code 1", 30, paused=True),
             _sync("busy", tmp_path, "busy|0|an earlier run", 0.1, 0.5)]
    text, bad = getattr(BM, report)({"syncs": syncs})
    for n in ("failed", "skips", "waits", "late", "both", "handmade"):
        assert text.count(f"⚠️ {n}") == 1, (n, text)
    assert bad == 6 and "healthy" not in text and "⚠️ fine" not in text and "⚠️ paused" not in text and "⚠️ busy" not in text
    text, bad = getattr(BM, report)({"syncs": syncs[:1]})
    assert bad == 0
    if report == "monthly_report":
        assert "all healthy" in text
        text, bad = BM.monthly_report({"syncs": [syncs[0], syncs[7]]})
        assert "1 paused" in text and "healthy" not in text and bad == 0
        text, bad = BM.monthly_report({"syncs": [{**syncs[1], "alert": "off"}], "notify": {"off_overdue": False}})
        assert bad == 0, "'off' means nothing at all, when you chose that"


def test_the_weekly_summary_counts_a_sync_once(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(BM, "load_state", lambda: {"syncs": [_sync("waits", tmp_path, "error|0|exit code 7", 0.2, 9, "deletes 35")],
                                                   "notify": {"digest": True, "stale_alerts": True}})
    monkeypatch.setattr(BM, "send_notifications", lambda st, title, text, **k: sent.append((title, text)) or [])
    monkeypatch.setattr(BM, "report_due", lambda kind, cfg: kind == "digest")
    monkeypatch.setattr(BM, "send_overdue", lambda st, title, text, **k: sent.append((title, text)) or True)
    assert BM.run_health_alerts() == 0
    assert len(sent) == 1 and "(1 need attention)" in sent[0][0] and sent[0][1].count("waits") == 1, sent


# ---------------------------------------------------------------- the check-in test
@needs_bash
async def test_the_test_check_in_says_when_the_service_refuses(bm, tmp_path, monkeypatch):
    if not (shutil.which("curl") or shutil.which("wget")):
        pytest.skip("needs curl or wget")
    monkeypatch.setattr(bm, "CHECKIN_BIN", tmp_path / "bm-checkin.sh")
    monkeypatch.setattr(bm, "save_notify_secrets", lambda d: None)
    monkeypatch.setattr(bm, "install_job_script_copy", lambda *a, **k: None)
    monkeypatch.setattr(bm, "run_systemctl_user", lambda *a, **k: (True, ""))
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    app = bm.BackupManagerApp()
    async with app.run_test(size=(140, 45)) as pilot:
        await pilot.pause(0.4)
        app._result = lambda t, ok, m: done.append((t, ok))
        for code in (404, 200):
            done: list = []
            with _server(code) as url:
                while len(app.screen_stack) > 1:
                    app.pop_screen()
                forms = []
                monkeypatch.setattr(app, "push_screen", lambda s, cb=None, f=forms: f.append(cb))
                menus = []
                app._menu_fns = lambda t, items, menus=menus: menus.append(dict((x[0][:1], x[1]) for x in items))
                app._checkin_config()
                forms[0]({"kind": "url", "base": "", "key": "", "url_ok": url + "/{job}", "url_fail": "", "heartbeat": False, "minutes": "60"})
                menus[0]["🧪"]()
                end = time.time() + 60
                while not done and time.time() < end:
                    await pilot.pause(0.1)
                assert done == [("🧪 Test check-in", code == 200)]
                r = subprocess.run(["bash", str(tmp_path / "bm-checkin.sh"), "ok", "s", "n"], capture_output=True, timeout=60)
                assert r.returncode == 0, "a job never fails because of its check-in"


# ---------------------------------------------------------------- the Doctor and timers that are off on purpose
def _doctor_rows(bm, st: dict) -> list[dict]:
    return [r for r in bm.doctor_checks(st) if re.search(r"\btimer\b", r["problem"])]


@pytest.mark.parametrize("kind", ["restic", "borg", "kopia", "tar", "backrest"])
async def test_doctor_on_a_timer_thats_off_on_purpose(bm, tmp_path, monkeypatch, kind):
    for n in ("SCRIPTS_DIR", "SYSTEMD_USER_DIR", "RESTIC_LOGS_DIR", "HOOKS_DIR", "RESTIC_SECRETS_DIR", "ROOT_LIB_DIR", "BR_SECRET_DIR"):
        monkeypatch.setattr(bm, n, tmp_path / n)
        (tmp_path / n).mkdir()
    monkeypatch.setattr(bm, "run_systemctl_user", lambda *a, **k: (True, ""))
    monkeypatch.setattr(bm, "job_script_says", lambda *a, **k: [])   # (about timers: a program missing on this computer is another row)
    (tmp_path / "p").write_text("x")
    job = {"name": "r9j", "engine": kind, "repo": "/r", "password_file": str(tmp_path / "p"), "source": "/x", "sources": ["/x"], "schedule": "daily"}
    st = json.loads(json.dumps(bm.DEFAULT_STATE))
    if kind == "backrest":
        job = {"name": "r9j", "plan_id": "r9j", "uri": "/r", "env": {}, "rclone_conf": "", "paths": ["/x"], "maps": [], "schedule": "daily",
               "retention": {"keep-daily": 7}}                                              # (the old saved shape)
        st["backrest_jobs"] = [job]
        monkeypatch.setattr(bm, "install_br_job", lambda j, pw: (True, "ok"))
        write = lambda: None                                                                # noqa: E731
        monkeypatch.setattr(bm, "_file_there", lambda p, root, ok: not str(p).endswith(".timer") and Path(p).exists() or None
                            if not str(p).endswith(f"{bm.br_unit_base(job)}.timer") else False)
    else:
        st["restic_jobs" if kind == "restic" else "backup_jobs"] = [job]
        write = lambda: bm.write_whole_job(kind, job, st)                                   # noqa: E731
    job["schedule"] = "manual"
    write()
    assert _doctor_rows(bm, st) == []
    job.update(schedule="daily", timer_enabled=False)
    write()
    rows = _doctor_rows(bm, st)
    assert [(r["sev"], r["action"]) for r in rows] == [("ℹ️", "timeron")] and "switched off" in rows[0]["problem"], rows
    app = bm.BackupManagerApp()
    async with app.run_test() as pilot:
        await pilot.pause(0.2)
        app.state, app._prime_sudo = st, lambda: True
        app._result, app._doctor_run = lambda *a: None, lambda: None
        app._doctor_fix(kind, job, "timeron")
        assert job["timer_enabled"] is True
        if kind != "backrest":
            assert list((tmp_path / "SYSTEMD_USER_DIR").glob("*r9j.timer")) and all(r["sev"] != "❌" for r in _doctor_rows(bm, st))
            for f in (tmp_path / "SYSTEMD_USER_DIR").glob("*r9j.timer"):
                f.unlink()
            assert any(r["sev"] == "❌" and r["action"] == "regen" for r in _doctor_rows(bm, st)), "really missing: still said"
        # a check's own timer: named as that, and switching it on isn't switching the backup on
        job["timer_enabled"] = False
        job["check"] = {"enabled": True, "schedule": "weekly"}
        unit = f"{bm.check_unit_base(kind, job)}.timer"
        where = "system" if kind == "backrest" else "user"
        if kind != "backrest":
            (tmp_path / "SYSTEMD_USER_DIR" / unit).write_text("x")
            monkeypatch.setattr(bm, "_run_quiet", lambda cmd, *a, **k: (0, "disabled" if "is-enabled" in cmd else ""))
            row = [r for r in _doctor_rows(bm, st) if unit in r["problem"]]
            assert len(row) == 1 and "repository check" in row[0]["problem"] and "weekly" in row[0]["problem"], row
            job["check"]["enabled"] = False
            assert not [r for r in _doctor_rows(bm, st) if unit in r["problem"]]
        monkeypatch.setattr(bm, "_run_quiet", lambda cmd, *a, **k: (0, ""))
        app._doctor_fix(kind, job, f"enable:{where}:{unit}")
        assert job["timer_enabled"] is False
