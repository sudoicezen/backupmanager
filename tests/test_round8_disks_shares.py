"""The eighth comb, area disks-shares: links on the Permissions page, a drive formatted again, bytes that aren't UTF-8 in fstab
and smb.conf, a backslash at the end in Samba's file, and volumes /etc/crypttab opens."""
import os
import shutil
import subprocess

import pytest

from conftest import load_bm

BM = load_bm()
ODD = b"# gro\xdfe Platte\nUUID=AB /data ext4 defaults 0 2\n"


async def until(pilot, ok, what):
    for _ in range(300):
        if ok():
            return
        await pilot.pause(0.05)
    raise AssertionError(what)


async def clear(app, pilot):
    for _ in range(12):
        if len(app.screen_stack) <= 1:
            return
        app.pop_screen()
        await pilot.pause(0.05)


# ----- 1: a link on the Permissions page -----
@pytest.mark.parametrize("preset", ["personal", "ssh", "mine"])
async def test_a_link_changes_the_real_folder(tmp_path, monkeypatch, preset):
    real = tmp_path / "real"
    real.mkdir(mode=0o755)
    key = real / "id_test"
    key.write_text("x")
    key.chmod(0o640)
    link = tmp_path / "link"
    link.symlink_to(real)
    shown, ran = [], []
    async with BM.BackupManagerApp().run_test() as pilot:
        app = pilot.app
        await clear(app, pilot)
        monkeypatch.setattr(app, "_perm_path", lambda: str(link))
        monkeypatch.setattr(app, "_prime_sudo", lambda: True)
        monkeypatch.setattr(app, "_run_terminal_steps", lambda steps, intro="": ran.extend(steps) or True)

        def push(screen, cb=None, **k):
            shown.append((screen, cb))
        monkeypatch.setattr(app, "push_screen", push)
        app._perm_form("mine" if preset == "mine" else "")
        if preset != "mine":
            screen, cb = shown.pop(0)
            assert str(real) in screen.fields[0]["value"] and str(link) in screen.fields[0]["value"]
            assert "(folder)" in screen.fields[0]["value"]
            cb({"preset": preset, "user": "", "group": "", "dmode": "", "fmode": "", "recursive": True})
        await until(pilot, lambda: shown, "no preview")
        screen, cb = shown.pop(0)
        assert str(link) in screen.fields[0]["value"]
        cb({"override": True, "confirm": "real"})
    assert ran
    for c in ran:
        assert str(real) in c and str(link) not in c, c
        c = c[1:] if c[0] == "sudo" else c
        if "chmod" in c:      # (changing the mode of your own files needs no root)
            subprocess.run(c, check=True)
    assert os.access(real, os.X_OK)
    if preset == "ssh":
        assert key.stat().st_mode & 0o777 == 0o600
    assert key.read_text() == "x"


# ----- 2: format a drive again and mount it at the same folder -----
async def test_a_switched_off_line_doesnt_stop_mounting_it_again(tmp_path, monkeypatch):
    fstab = tmp_path / "fstab"
    dev = "/dev/disk/by-id/ata-TEST-part1"
    fstab.write_text(f"{dev} /mnt/bm-r8 ext4 defaults 0 2\nUUID=root / ext4 defaults 0 1\n{BM.FSTAB_OFF}UUID=q /mnt/bm-r8-keep ext4 defaults 0 2\n")
    monkeypatch.setattr(BM, "FSTAB_PATH", fstab)
    monkeypatch.setattr(BM, "apply_fstab", lambda text, *a, **k: (fstab.write_text(text), (True, "ok"))[1])
    d = {"path": "/dev/sdx1", "stable": dev, "stable_kind": "by-id", "uuid": "NEW", "label": "", "fstype": "ext4", "size": 10 ** 9,
         "mounts": [], "type": "part", "parent": "/dev/sdx", "children": [], "model": ""}
    monkeypatch.setattr(BM, "list_block_devices", lambda: ([d], ""))
    shown, results = [], []
    async with BM.BackupManagerApp().run_test() as pilot:
        app = pilot.app
        await clear(app, pilot)
        app.refresh_fstab_page()      # (the page was open before: its copy has the line on)
        app._fstab_off_if_gone([{"spec": dev, "file": "/mnt/bm-r8", "dev": "/dev/sdx1", "dev_uuid": "OLD", "options": "defaults"}])
        assert f"{BM.FSTAB_OFF}{dev}" in fstab.read_text()
        monkeypatch.setattr(app, "push_screen", lambda s, cb=None, **k: shown.append((s, cb)))
        monkeypatch.setattr(app, "_result", lambda *a: results.append(a))
        monkeypatch.setattr(app, "_fs_save", lambda text, *a, **k: fstab.write_text(text))
        app._fs_local_form([d], {}, "/dev/sdx1")
        screen, cb = shown.pop()
        v = {"dev": "/dev/sdx1", "refer": "stable", "mp": "/mnt/bm-r8", "type": "", "options": "", "now": False, "override": False}
        assert screen.validate_fn(v) is None if hasattr(screen, "validate_fn") else screen.validate(v) is None
        cb(v)
        screen, cb = shown.pop()
        assert "switched-off line" in screen.fields[0]["value"]
        cb({})
    assert not results, results
    got = [(e["file"], e["disabled"]) for e in BM.parse_fstab(fstab.read_text())]
    assert sorted(got) == [("/", False), ("/mnt/bm-r8", False), ("/mnt/bm-r8-keep", True)]


# ----- 3, x1, x2: a byte that isn't UTF-8 in /etc/fstab -----
async def test_an_odd_byte_in_fstab_ends_nothing(tmp_path, monkeypatch):
    fstab = tmp_path / "fstab"
    fstab.write_bytes(ODD + b"UUID=CD /mnt/gr\xfcn ext4 defaults 0 2\n" + b"/dev/zvol/tank/v /vol ext4 defaults 0 2\n")
    monkeypatch.setattr(BM, "FSTAB_PATH", fstab)
    assert BM.fstab_backupmanager_entries() == []
    assert "/data" in BM.fstab_mount_points()
    assert [e["file"] for e in BM.zpool_users({}, "tank")["fstab"]] == ["/vol"]
    saved = []
    async with BM.BackupManagerApp().run_test() as pilot:      # (the first start ended here)
        app = pilot.app
        await clear(app, pilot)
        app.refresh_fstab_page()
        t = app.query_one("#fs-table")
        assert t.row_count == 3 and t.get_row_at(1)[2] == "/mnt/gr\ufffdn"
        assert app.fstab_text == BM.read_fstab()
        bak = tmp_path / "fstab.bak-backupmanager-1"
        bak.write_bytes(ODD)
        shown = []
        monkeypatch.setattr(app, "push_screen", lambda s, cb=None, **k: shown.append(cb))
        monkeypatch.setattr(app, "_fs_save", lambda text, *a, **k: saved.append(text))
        app._fs_restore()
        shown.pop()({"bak": str(bak)})
    assert saved[0].encode(errors="surrogateescape") == ODD


# ----- 4: ... and in smb.conf -----
def test_an_odd_byte_in_smb_conf_goes_back_as_it_was(tmp_path, monkeypatch):
    conf = tmp_path / "smb.conf"
    conf.write_bytes(b"[global]\n   server string = B\xfcro\n")
    monkeypatch.setattr(BM, "SMB_CONF", conf)
    monkeypatch.setattr(BM, "smb_service", lambda: "smbd")
    steps, tmps, err = BM.BackupManagerApp._smb_apply_plan(object(), [], None, False, False, "")
    try:
        assert not err and steps
        assert b"server string = B\xfcro\n" in open(tmps[0], "rb").read()
    finally:
        for t in tmps:
            os.unlink(t)


# ----- 5: a backslash at the end -----
def test_a_backslash_at_the_end_loses_no_setting(tmp_path):
    sh = {"name": "a", "path": "/srv/x\\", "comment": "Old C:\\ ", "users": ["u"]}
    text = BM.smb_share_section(sh)
    assert not [ln for ln in text.splitlines() if ln.rstrip().endswith("\\")], text
    assert BM.share_path_problem("/srv/x\\", samba=True) and BM.share_path_problem("/srv/x\\") is None
    assert BM.share_path_problem("/srv/a\\b", samba=True) is None
    if shutil.which("testparm"):
        f = tmp_path / "smb.conf"
        f.write_text("[global]\n" + text)
        out = subprocess.run(["testparm", "-s", "--suppress-prompt", str(f)], capture_output=True, text=True).stdout
        assert "read only = No" in out and "comment = Old C:\n" in out, out


# ----- 6: what's inside LUKS / LVM, and /etc/crypttab -----
def _rows(*extra):
    disk = {"path": "/dev/sdx", "parent": "", "uuid": "", "label": "", "fstype": "", "stable": "/dev/sdx"}
    luks = {"path": "/dev/sdx1", "parent": "/dev/sdx", "uuid": "LU-KS", "label": "", "fstype": "crypto_LUKS", "stable": "/dev/sdx1"}
    return [disk, luks, *extra]


def test_a_locked_volume_in_crypttab_is_named(tmp_path, monkeypatch):
    tab = tmp_path / "crypttab"
    tab.write_bytes(b"# gro\xdfe\nother UUID=ZZ none\nsecure UUID=lu-ks none luks\n")
    monkeypatch.setattr(BM, "CRYPTTAB_PATH", tab)
    monkeypatch.setattr(BM, "read_fstab", lambda: "/dev/mapper/secure /s ext4 defaults 0 2\n/dev/mapper/other /o ext4 defaults 0 2\n")
    rows = _rows()
    for d in rows:
        assert [(e["file"], e["dev"], e["dev_uuid"]) for e in BM.fstab_lines_of(d, rows)] == [("/s", "/dev/sdx1", "LU-KS")]
        assert "secure UUID=lu-ks" in BM.crypttab_note(d, rows) and "other" not in BM.crypttab_note(d, rows)
    tab.unlink()
    assert BM.crypttab_note(rows[0], rows) == "" and BM.fstab_lines_of(rows[0], rows) == []
    tab.mkdir()      # (can't be read: said, for a disk that holds an encrypted volume only)
    assert "can't be read" in BM.crypttab_note(rows[0], rows)
    plain = [{**rows[0], "path": "/dev/sdy"}]
    assert BM.crypttab_note(plain[0], plain) == ""


def test_whats_inside_is_found_from_the_whole_disk(tmp_path, monkeypatch):
    monkeypatch.setattr(BM, "CRYPTTAB_PATH", tmp_path / "none")
    monkeypatch.setattr(BM, "read_fstab", lambda: "UUID=IN /in ext4 defaults 0 2\n")
    rows = _rows({"path": "/dev/dm-0", "parent": "/dev/sdx1", "uuid": "", "label": "", "stable": "/dev/dm-0"},
                 {"path": "/dev/dm-1", "parent": "/dev/dm-0", "uuid": "IN", "label": "", "stable": "/dev/dm-1"})
    assert [e["file"] for e in BM.fstab_lines_of(rows[0], rows)] == ["/in"]


async def test_the_erase_window_shows_the_crypttab_line(tmp_path, monkeypatch):
    tab = tmp_path / "crypttab"
    tab.write_text("secure UUID=LU-KS none luks\n")
    monkeypatch.setattr(BM, "CRYPTTAB_PATH", tab)
    monkeypatch.setattr(BM, "read_fstab", lambda: "")
    rows = [{**r, "size": 10 ** 9, "type": "part", "model": "", "mounts": [], "children": []} for r in _rows()]
    async with BM.BackupManagerApp().run_test() as pilot:
        app = pilot.app
        await clear(app, pilot)
        app.disk_rows, app.disk_protected = rows, {}
        app._disk_format(rows[1])
        await pilot.pause(0.2)
        assert any("secure UUID=LU-KS" in str(f.get("value")) for f in app.screen.fields)


# ----- what the fixes must leave as it was -----
@pytest.mark.parametrize("how", ["/", "{t}/real/", "{t}/x/../real", "//{t}/real"])
async def test_a_path_that_is_no_link_isnt_called_one(tmp_path, monkeypatch, how):
    tmp = os.path.realpath(tmp_path)
    for n in ("real", "x"):
        os.mkdir(os.path.join(tmp, n))
    async with BM.BackupManagerApp().run_test() as pilot:
        app = pilot.app
        await clear(app, pilot)
        shown = []
        monkeypatch.setattr(app, "_perm_path", lambda: how.format(t=tmp))
        monkeypatch.setattr(app, "push_screen", lambda s, cb=None, **k: shown.append(s))
        app._perm_form("")
        assert "(folder)" in shown[0].fields[0]["value"] and "is a link" not in shown[0].fields[0]["value"]


async def test_an_entry_with_an_odd_byte_can_be_edited(tmp_path, monkeypatch):
    fstab = tmp_path / "fstab"
    fstab.write_bytes(b"# gro\xdfe\nUUID=CD /mnt/gr\xfcn ext4 nofail 0 2\n")
    monkeypatch.setattr(BM, "FSTAB_PATH", fstab)
    saved = []
    async with BM.BackupManagerApp().run_test() as pilot:
        app = pilot.app
        await clear(app, pilot)
        app.refresh_fstab_page()
        monkeypatch.setattr(app, "_fs_save", lambda text, *a, **k: saved.append(text))
        monkeypatch.setattr(app, "_mount_guard", lambda *a: a[-1]())
        app._fs_raw_editor(app.fstab_entries[0])
        await until(pilot, lambda: app.screen.query(BM.Input), "no form")
        vals = [i.value for i in app.screen.query(BM.Input)]
        assert "/mnt/gr\udcfcn" in vals
        e = app.fstab_entries[0]
        app.screen.dismiss({**{k: e[k] for k in ("spec", "file", "type", "dump", "pass", "label")}, "options": "nofail,noatime"})
        await until(pilot, lambda: saved, "not saved")
    assert saved and saved[0].encode(errors="surrogateescape") == b"# gro\xdfe\nUUID=CD\t/mnt/gr\xfcn\text4\tnofail,noatime\t0\t2\n"
