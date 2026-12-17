"""Round 8, area markers-mounts: .sync markers, breadcrumbs and mounts. Every test runs the thing itself."""
import json
import os
import subprocess
import types
from pathlib import Path

import pytest

from conftest import load_bm

BM = load_bm()
APP = BM.BackupManagerApp


class Screen:
    """Just enough of the app to run one of its methods: what it says and starts is noted."""

    def __init__(self, state=None, **more):
        self.state, self.said, self.steps, self.log_streaming = state or {}, [], [], False
        self.__dict__.update(more)

    def set_status(self, text):
        self.said.append(text)

    def refresh_all(self):
        pass

    def _result(self, title, ok, text):
        self.said.append(f"{ok} {text}")

    def call_from_thread(self, fn, *a):
        fn(*a)


def stand_in(folder: Path, name: str, body: str) -> None:
    folder.mkdir(exist_ok=True)
    (folder / name).write_text("#!/bin/sh\n" + body)
    (folder / name).chmod(0o755)


@pytest.fixture()
def units(tmp_path, monkeypatch):
    """Your and the system's unit folders, with one rclone mount each way: user(), system()."""
    u, s = tmp_path / "user", tmp_path / "system"
    u.mkdir(), s.mkdir()
    monkeypatch.setattr(BM, "SYSTEMD_USER_DIR", u)
    monkeypatch.setattr(BM, "SYSTEMD_SYSTEM_DIR", s)
    monkeypatch.setattr(BM, "save_state", lambda st: None)
    monkeypatch.setattr(BM, "SYNC_SCRIPT_PATH", tmp_path / "none.sh")
    return u, s


def unit_text(folder: str) -> str:
    return f"[Service]\nExecStart=/usr/bin/rclone mount gdrive: {folder} --vfs-cache-mode full\n"


# ----- mounts -----
def test_your_own_mount_isnt_replaced_by_the_system_unit_it_came_from(units, tmp_path):
    """1: taken over, then switched off with its file kept: the next start made the mount "system" again."""
    u, s = units
    mp = str(tmp_path / "cloud")
    (s / "rclone-gdrive.service").write_text(unit_text(mp))
    (u / "rclone-mount-rclone-gdrive.service").write_text(unit_text(mp))
    st = {"mounts": [], "syncs": []}
    for _start in range(2):
        BM.scan_existing_services(st)
        assert [(m["scope"], m["unit_name"]) for m in st["mounts"]] == [("user", "rclone-mount-rclone-gdrive.service")]
    # an entry an earlier version flipped is put back
    st["mounts"] = [{**st["mounts"][0], "scope": "system", "unit_name": "rclone-gdrive.service",
                     "unit_path": str(s / "rclone-gdrive.service")}]
    BM.scan_existing_services(st)
    assert st["mounts"][0]["scope"] == "user"
    # your service's file is gone (deleted by hand): the system one mounts the folder, and is the one shown
    gone = {"mounts": [dict(st["mounts"][0])], "syncs": []}
    (u / "rclone-mount-rclone-gdrive.service").rename(tmp_path / "aside")
    BM.scan_existing_services(gone)
    assert [(m["scope"], m["unit_name"]) for m in gone["mounts"]] == [("system", "rclone-gdrive.service")]
    (tmp_path / "aside").rename(u / "rclone-mount-rclone-gdrive.service")
    # a system mount nobody took over is still found, and kept up to date
    (u / "rclone-mount-rclone-gdrive.service").unlink()
    st = {"mounts": [], "syncs": []}
    BM.scan_existing_services(st)
    (s / "rclone-gdrive.service").write_text(unit_text("/srv/elsewhere"))
    BM.scan_existing_services(st)
    assert [(m["scope"], m["mount_point"]) for m in st["mounts"]] == [("system", "/srv/elsewhere")]


def mounted(monkeypatch, *folders):
    monkeypatch.setattr(BM, "get_fuse_rclone_mounts", lambda: [{"source": "gdrive:", "mount_point": str(f), "fstype": "fuse.rclone"}
                                                             for f in folders])


def test_startup_leaves_system_mounts_and_unknown_states_alone(units, tmp_path, monkeypatch):
    """1 and 4: "Failed to connect to bus" isn't a failed service, and a system service's mount isn't taken down at start-up."""
    mp = tmp_path / "cloud"
    mp.mkdir()
    st = {"mounts": [{"name": "g", "mount_point": str(mp), "scope": "user", "unit_name": "rclone-mount-g.service"}]}
    mounted(monkeypatch, mp)

    def issues(user: str, system: str = "inactive"):
        monkeypatch.setattr(BM, "run_systemctl_user", lambda *a: (user == "active", user))
        monkeypatch.setattr(BM, "run_systemctl_system_status", lambda x: system)
        return BM.scan_stale_and_conflicting_mounts(st)["issues"]
    for state in ("active", "activating", "deactivating", "Failed to connect to bus: No medium found", "timed out"):
        assert issues(state) == []
    assert [i["auto"] for i in issues("failed")] == [True] and len(issues("inactive")) == 1
    # stacked twice while the service can't be asked: shown, not touched by itself
    mounted(monkeypatch, mp, mp)
    assert [i["auto"] for i in issues("Failed to connect to bus: No medium found")] == [False]
    assert [i["auto"] for i in issues("active")] == [True]
    # a system entry: shown, never by itself; and nothing at all when your own service runs that folder
    mounted(monkeypatch, mp)
    st["mounts"][0].update(scope="system", unit_name="g.service")
    assert [i["auto"] for i in issues("active")] == [False]
    st["mounts"].append({"name": "h", "mount_point": str(mp), "scope": "user", "unit_name": "rclone-mount-h.service"})
    assert issues("active") == []


def test_stale_mount_fix_says_what_didnt_start_again(monkeypatch):
    """4: "restarted 1 service(s)!" was said whatever the restart answered."""
    monkeypatch.setattr(BM, "unmount_path_lazy", lambda mp: (True, ""))
    rep = {"issues": [{"mount_point": "/mnt/c", "service": "rclone-mount-c.service", "restart_user_unit": True}]}
    for ok in (False, True):
        monkeypatch.setattr(BM, "run_systemctl_user", lambda *a: (ok, "" if ok else "Failed to connect to bus"))
        app = Screen()
        APP._execute_stale_mount_fix(app, rep, quiet_startup=True, left=1)
        assert ("restarted 1" in app.said[-1]) is ok and ("rclone-mount-c.service (Failed to connect" in app.said[-1]) is not ok
        assert "1 more mount(s)" in app.said[-1]
    app = Screen()
    APP._execute_stale_mount_fix(app, {"issues": []}, quiet_startup=True, left=2)
    assert "Cleared" not in app.said[-1] and "2 more mount(s)" in app.said[-1]


async def test_startup_fix_never_unmounts_a_system_mount(bm, monkeypatch):
    """1: the real start: an inactive system unit and a mounted folder."""
    took = []
    issue = {"mount_point": "/srv/x", "service": "x.service", "scope": "system", "category": "Blocking Mount (Service Failed)",
             "detail": "", "restart_user_unit": False, "auto": False}
    monkeypatch.setattr(bm, "scan_stale_and_conflicting_mounts", lambda st: {"active_fuse": [], "issues": [issue],
                                                                             "conflicting_system_units": []})
    monkeypatch.setattr(bm, "unmount_path_lazy", lambda mp: (took.append(mp), (True, ""))[1])
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(0.5)
        assert took == []


def test_diagnose_names_only_system_units_of_the_same_folder(units, monkeypatch):
    """7: a system mount of another folder was blamed, with the advice to switch it off."""
    _u, s = units
    (s / "films.service").write_text(unit_text("/srv/films"))
    (s / "cloud.service").write_text(unit_text("/mnt/cloud"))
    monkeypatch.setattr(BM, "run_systemctl_system_status", lambda n: "active")
    mine = {"mounts": [{"name": "c", "mount_point": "/mnt/cloud", "scope": "user"}]}
    said = json.dumps(BM.diagnose_mount_crash_history(mine)["causes"])
    assert "cloud.service" in said and "films.service" not in said
    (s / "cloud.service").unlink()
    assert "System-Level" not in json.dumps(BM.diagnose_mount_crash_history(mine)["causes"])


def test_system_state_without_an_answer_isnt_inactive(tmp_path, monkeypatch):
    for err, want in (("echo 'Failed to connect to bus' >&2; exit 1", "unknown"), ("echo inactive; exit 3", "inactive")):
        monkeypatch.setattr(BM.subprocess, "run", lambda cmd, _e=err, **k: subprocess.CompletedProcess(
            cmd, 1, *(("", "Failed to connect to bus") if "bus" in _e else ("inactive\n", ""))))
        assert BM.run_systemctl_system_status("x.service") == want


# ----- names from findmnt and /proc/mounts -----
RAW = "/media/alex/Donn\\xc3\\xa9es\\x20\\x5c1"
REAL = "/media/alex/Données \\1"


def findmnt_says(monkeypatch, text: str) -> None:
    monkeypatch.setattr(BM, "_run_quiet", lambda cmd, timeout=60, **k: (0, text) if cmd[0] == "findmnt" else (1, ""))


def test_findmnt_names_are_read_back_as_they_are(monkeypatch):
    """5, x1, x2, x4: a space or an accent in a mount point."""
    assert BM.decode_findmnt(RAW) == REAL and BM.decode_findmnt("/mnt/Données") == "/mnt/Données"
    assert os.fsencode(BM.decode_findmnt("/mnt/\\xe9")) == b"/mnt/\xe9" and BM.shown_path(BM.decode_findmnt("/mnt/\\xe9")) == "/mnt/?"
    findmnt_says(monkeypatch, f"{RAW} /dev/sdb1[/@]\n/ /dev/sda1\n")
    assert BM.btrfs_mount_points() == [(REAL, "/dev/sdb1[/@]"), ("/", "/dev/sda1")]
    assert BM.btrfs_nested_mounts("/media/alex") == [REAL]
    monkeypatch.setattr(BM.shutil, "which", lambda n, **k: None)
    assert [(r["kind"], r["target"]) for r in BM.scrub_targets()] == [("btrfs", REAL), ("btrfs", "/")]
    findmnt_says(monkeypatch, f"/dev/sdb1 {RAW} ext4 1234 Donn\\xc3\\xa9es\\x20B\n")
    got = BM.fs_identity("/x")
    assert got["mount_point"] == REAL and got["label"] == "Données B" and got["fs_uuid"] == "1234"


def test_a_real_findmnt_name_with_an_accent(tmp_path):
    """The escapes as the installed findmnt writes them."""
    script = ('mkdir "$1/é x" && mount -t tmpfs t "$1/é x" && findmnt -rn -o TARGET --mountpoint "$1/é x"')
    r = subprocess.run(["unshare", "-rm", "sh", "-c", script, "sh", str(tmp_path)], capture_output=True, text=True) \
        if BM.shutil.which("unshare") and BM.shutil.which("findmnt") else None
    if not r or r.returncode:
        pytest.skip("needs unshare with a private mount, and findmnt")
    assert BM.decode_findmnt(r.stdout.strip()) == str(tmp_path / "é x")


def test_adding_a_disk_to_btrfs_uses_the_real_path_and_checks_it_first(monkeypatch):
    """5: the disk was erased, then the add failed on a path that doesn't exist."""
    monkeypatch.setattr(BM, "wipe_all_steps", lambda d: [["wipe"]])
    d = {"path": "/dev/sdz", "stable": "/dev/sdz"}
    ran, app = [], Screen(require_dep_ids=lambda *a: True, _prime_sudo=lambda: True, refresh_disks_page=lambda: None,
                          _run_terminal_steps=lambda steps, intro: bool(ran.append(steps)) or True)
    form = {}
    app._disk_guarded = lambda d, title, what, extra, button, go: form.update(go=go, mnt=extra[0]["options"][0][1])
    findmnt_says(monkeypatch, f"{RAW} /dev/sdb1\n")
    APP._disk_btrfs_add(app, d)
    assert form["mnt"] == REAL
    form["go"]({"mnt": form["mnt"], "after": "none"})
    assert ran == [[["wipe"], ["sudo", "btrfs", "device", "add", "-f", "/dev/sdz", REAL]]]
    findmnt_says(monkeypatch, "/ /dev/sda1\n")          # taken out meanwhile
    form["go"]({"mnt": form["mnt"], "after": "none"})
    assert len(ran) == 1 and "nothing was erased" in app.said[-1]


def test_scan_roots_read_accents_from_proc_mounts(monkeypatch):
    """6: a drive called Données was looked for as DonnÃ©es."""
    text = "/dev/sdb1 /media/alex/Données\\0401 ext4 rw 0 0\nproc /proc proc rw 0 0\n"
    real = Path.read_text
    monkeypatch.setattr(Path, "read_text", lambda self, *a, **k: text if str(self) == "/proc/mounts" else real(self, *a, **k))
    assert "/media/alex/Données 1" in BM.crumb_scan_roots()


def test_snapshot_view_sees_a_disk_inside_an_accented_folder(tmp_path, monkeypatch):
    """x3: said when it's switched on, not at the first run."""
    f = tmp_path / "Données"
    f.mkdir()
    monkeypatch.setattr(BM, "snapview_split", lambda paths: (list(paths), []))
    monkeypatch.setattr(BM.shutil, "which", lambda n, *a, **k: f"/usr/bin/{n}")      # (also where ZFS isn't installed)
    raw = str(f).replace("é", "\\xc3\\xa9") + "/disk ext4\n"
    monkeypatch.setattr(BM.subprocess, "run", lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, raw, ""))
    assert "is mounted inside" in (BM.snapview_problem([str(f)]) or "")


# ----- breadcrumbs -----
def crumbs(tmp_path: Path, code: str, job: str = "restic:docs") -> str:
    fn = BM.CRUMB_BASH.replace("@@STATE@@", str(tmp_path / "state")).replace("@@JOB@@", BM._bash_dq(job))
    return subprocess.run(["bash", "-uc", fn + code], capture_output=True, text=True, cwd=tmp_path, timeout=60).stdout


def test_breadcrumb_on_a_full_disk_leaves_nothing_and_heals(tmp_path):
    """2: the empty note a full disk left made the folder "a different drive" at every later run."""
    src = tmp_path / "src"
    src.mkdir()
    (src / "a").write_text("x")
    note = src / BM.CRUMB_NAME
    guard = 'crumb_guard source "$PWD/src" id1; echo "$?|$CRUMB_INFO"'
    # (no file may grow: every write fails as on a full disk)
    assert crumbs(tmp_path, "trap '' XFSZ; ulimit -f 0; " + guard).startswith("0|")
    assert sorted(p.name for p in src.iterdir()) == ["a"] and not (tmp_path / "state" / "id1.seen").exists()
    note.write_text("")                                             # left by an earlier version
    assert crumbs(tmp_path, guard).startswith("0|")
    assert BM.crumb_read(str(src))["id"] == "id1" and (tmp_path / "state" / "id1.seen").exists()
    assert sorted(p.name for p in src.iterdir()) == [BM.CRUMB_NAME, "a"]
    assert crumbs(tmp_path, guard.replace("id1", "id2")).startswith("1|a different folder")


def test_python_breadcrumb_leaves_no_half_file(tmp_path, monkeypatch):
    def full(*a):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(BM.os, "replace", full)
    assert BM.crumb_write(str(tmp_path), "id1", "source", ["restic:x"]) is False
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("name", ['My "best" pics', "back\\slash", "new\nline", "tab\there", "Données $x*[a] & 'b'"])
def test_breadcrumb_with_odd_names_is_read_back(tmp_path, name):
    """11: a quote or backslash in the path made a note the app couldn't read: "its breadcrumb is gone"."""
    src = tmp_path / name
    src.mkdir()
    out = crumbs(tmp_path, f'crumb_write source {BM.shlex.quote(str(src))} id1; echo $?', 'restic:a "b" \\c')
    assert out == "0\n"
    got = json.loads((src / BM.CRUMB_NAME).read_text())
    assert got["path"] == str(src) and got["jobs"] == ['restic:a "b" \\c'] and BM.crumb_read(str(src))["id"] == "id1"


def test_breadcrumb_written_badly_before_still_counts(tmp_path):
    (tmp_path / BM.CRUMB_NAME).write_text('{\n  "backupmanager_crumb": 1,\n  "id": "abc",\n  "path": "/My "best" pics"\n}\n')
    assert BM.crumb_read(str(tmp_path)) == {"id": "abc"}
    assert BM.crumb_write(str(tmp_path), "other", "source", ["x"]) is False        # never over another folder's
    assert BM.crumb_write(str(tmp_path), "abc", "source", ["x"]) and BM.crumb_read(str(tmp_path))["jobs"] == ["x"]


def test_another_drive_isnt_taken_for_the_right_one(tmp_path, monkeypatch):
    """10: a job's files written again while another drive was plugged in: its id was taken over."""
    monkeypatch.setattr(BM, "CRUMB_STATE_DIR", tmp_path / "seen")
    monkeypatch.setattr(BM, "save_state", lambda st: None)
    usb, src = tmp_path / "usb", tmp_path / "src"
    for d in (usb, src):
        d.mkdir()
        (d / "f").write_text("x")
    job = {"name": "docs", "source": str(src), "sources": [str(src)], "repo": str(usb)}
    st = {"restic_jobs": [job]}
    first = BM.ensure_job_crumbs("restic", job)[str(usb)]
    usb.rename(tmp_path / "right")
    usb.mkdir()
    assert BM.crumb_write(str(usb), "otherdrive", "destination", ["restic:x"])
    assert BM.ensure_job_crumbs("restic", job)[str(usb)] == first
    assert [(p["path"], p["why"]) for p in BM.crumb_problems(st)] == [(str(usb), BM.CRUMB_OTHER)]
    # a new job there takes the id that's on it, as before
    assert BM.ensure_job_crumbs("restic", {"name": "n", "source": str(src), "sources": [str(src)], "repo": str(usb)})[str(usb)] == "otherdrive"
    # changed on purpose: 🧭 offers it, and every job there follows
    menu = {}
    app = Screen(st, _menu_fns=lambda title, items: menu.update(dict(items)), _doctor_run=lambda: None,
                 _confirm=lambda title, text, label, go, variant="": go(),
                 _regenerate_job=lambda kind, j: (False, "no") if menu.get("fail") else (bool(BM.ensure_job_crumbs(kind, j)), ""))
    app._crumb_other_drive = types.MethodType(APP._crumb_other_drive, app)
    APP._crumb_show(app, BM.crumb_problems(st), {})
    pick = next(fn for label, fn in menu.items() if label.startswith("🔁"))
    # the right drive is back (or a third one is in) by the time of the yes: that yes wasn't for it
    ask = app._confirm
    note = usb / BM.CRUMB_NAME
    was = note.read_text()

    def swapped(title, text, label, go, variant=""):
        note.write_text(was.replace("otherdrive", "thirddrive"))
        go()
        note.write_text(was)
    app._confirm = swapped
    pick()
    assert app.said[-1].startswith("False Nothing was changed") and BM.crumb_problems(st)[0]["id"] == first
    app._confirm = ask
    menu["fail"] = True
    pick()
    assert app.said[-1].startswith("False") and BM.crumb_problems(st)     # its script still knows the old one: still shown
    menu["fail"] = False
    pick()
    assert app.said[-1].startswith("True") and BM.crumb_problems(st) == []
    assert BM.ensure_job_crumbs("restic", job)[str(usb)] == "otherdrive"


# ----- .sync markers -----
def test_root_record_that_couldnt_be_changed_is_said(tmp_path, monkeypatch):
    """3: the new marker was "OK" everywhere while root's sync refused at every run."""
    monkeypatch.setattr(BM, "ROOT_MARKER_PIN_DIR", tmp_path / "rootpins")
    (tmp_path / "rootpins").mkdir()
    d, plain = tmp_path / "d", tmp_path / "plain"
    for x in (d, plain):
        x.mkdir()
        assert BM.ensure_sync_marker(str(x))[0]
    BM.root_pin_path(str(d)).write_text(BM.marker_pin_path(str(d)).read_text())
    monkeypatch.setattr(BM, "_sudo_install_bytes", lambda data, dest, mode, keep_bak="": (False, "a password is required"))
    asked, done = [], []
    app = Screen({"syncs": [], "mounts": []}, _prime_sudo=lambda: bool(asked.append(1)),
                 _reestablished=lambda ok, errs, n: done.append((ok, errs)))
    worker = APP._reestablish_worker.__wrapped__
    app._reestablish_worker = lambda chosen: worker(app, chosen)
    (plain / ".sync").unlink()
    APP._reestablish_chosen(app, [(str(plain), True)])
    assert not asked and done == [([str(plain)], [])]               # no record of root's: no question, nothing to say
    (d / ".sync").unlink()
    APP._reestablish_chosen(app, [(str(d), True)])
    assert asked and done[-1][0] == [str(d)] and "root" in done[-1][1][0] and "save" in done[-1][1][0]
    # sudo allowed: root's record follows, and the script root runs agrees
    monkeypatch.setattr(BM, "_sudo_install_bytes", lambda data, dest, mode, keep_bak="": (bool(dest.write_bytes(data)), ""))
    APP._reestablish_chosen(app, [(str(d), True)])
    assert done[-1] == ([str(d)], [])
    check = BM.marker_check_bash(tmp_path / "rootpins") + f'check_marker {BM.shlex.quote(str(d))}; echo $?'
    assert subprocess.run(["bash", "-c", check], capture_output=True, text=True).stdout.strip() == "0"


@pytest.mark.parametrize("make", [True, False])
def test_a_remote_that_stops_answering_is_said(tmp_path, monkeypatch, make):
    """12: the time limit of rclone lsf / mkdir ended the app."""
    def hangs(cmd, **k):
        raise subprocess.TimeoutExpired(cmd, 120)
    monkeypatch.setattr(BM, "read_marker", lambda loc: ("absent", {}))
    monkeypatch.setattr(BM.shutil, "which", lambda n, **k: f"/usr/bin/{n}")
    monkeypatch.setattr(BM.subprocess, "run", hangs)
    assert BM.ensure_sync_marker("slow:new", create_folder=make) == (False, "the remote didn't answer")
    assert BM.reestablish_marker("slow:lost") == (False, "the remote didn't answer")


def test_one_place_that_fails_doesnt_stop_the_others(tmp_path, monkeypatch):
    good = tmp_path / "good"
    good.mkdir()
    real = BM.reestablish_marker
    monkeypatch.setattr(BM, "marker_status", lambda loc, upgrade=False: {"state": "lost"})

    def one(loc, mounts=None, allow_moved=False):
        if loc == "bad":
            raise OSError(28, "No space left on device")
        return real(loc, mounts, allow_moved)
    monkeypatch.setattr(BM, "reestablish_marker", one)
    done = []
    app = Screen({"syncs": [], "mounts": []}, _reestablished=lambda ok, errs, n: done.append((ok, errs)))
    APP._reestablish_worker.__wrapped__(app, [("bad", True), (str(good), True)])
    assert done[0][0] == [str(good)] and "No space left" in done[0][1][0]


# ----- 📍 Choose… -----
def test_ssh_addresses_keep_the_port_and_the_folder():
    """8: restic lost the port; a Borg folder without a leading / became part of the port or the host name."""
    a = BM.ssh_repo_address
    assert a("restic", "alex", "nas", "2222", "/srv/b") == "sftp://alex@nas:2222//srv/b"
    assert a("restic", "alex", "nas", "2222", "~/b") == "sftp://alex@nas:2222/b"
    assert a("restic", "alex", "nas", "", "/srv/b") == "sftp:alex@nas:/srv/b"
    assert a("borg", "alex", "nas", "2222", "backups/docs") == "ssh://alex@nas:2222/./backups/docs"
    assert a("borg", "alex", "nas", "", "~/b") == "ssh://alex@nas/./b"
    assert a("borg", "alex", "nas", "", "/srv/b") == "ssh://alex@nas/srv/b"


@pytest.mark.parametrize("kind,want", [("restic", "sftp://alex@nas:2222//srv/b"), ("borg", "ssh://alex@nas:2222/srv/b")])
def test_choosing_an_ssh_server_gives_its_port(monkeypatch, kind, want):
    monkeypatch.setattr(BM, "get_rclone_remotes_detailed", lambda: [])
    menu, got = {}, []
    app = Screen(ssh_hosts_view=[{"host": "nas", "user": "alex", "port": 2222}], _known_repos=lambda k: [],
                 _menu_fns=lambda title, items: menu.update(dict(items)), push_screen=lambda modal, go: go({"path": "/srv/b"}))
    APP._pick_backup_location(app, kind, "docs", lambda loc, known: got.append(loc))
    next(fn for label, fn in menu.items() if "alex@nas" in label)()
    assert got == [want]


def test_a_kopia_repository_is_used_as_it_is(tmp_path):
    """9: the job got a second, empty repository inside the one picked."""
    (tmp_path / "kopia.repository.f").write_text("x")
    assert APP._repo_folder(str(tmp_path), "kopia-docs") == str(tmp_path)
    assert APP._repo_folder(str(tmp_path), "restic-docs") == str(tmp_path / "restic-docs")
