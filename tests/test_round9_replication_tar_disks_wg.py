"""Round 9: Btrfs replication of a folder right under /, where a tar archive's files belong, an MBR disk's extended partition,
and a tunnel's own networks counted as this computer's LAN. Nothing here needs root, a real disk, Btrfs or a network."""
import ipaddress
import json
import os
import shutil
import subprocess

import pytest
from conftest import load_bm

import test_round8_remote_app as remote
import test_round8_snapshots_replication as repl

BM = load_bm()
needs_bash = pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")


# ---------------------------------------------------------------- 1: two slashes at the start
@needs_bash
def test_replication_of_a_folder_right_under_the_top(tmp_path):
    """/home: its snapshots' folder became //.bmrep-home, which the guard took for a folder that was swapped. The whole script,
    in a private root."""
    if not shutil.which("unshare") or subprocess.run(["unshare", "-rm", "chroot", "/", "true"], capture_output=True).returncode:
        pytest.skip("needs unshare with user namespaces")
    rep = repl.Rep(tmp_path)
    root = tmp_path / "root"
    for d in ("usr", "proc", "dev", "t", "tmp", "bmsub", "etc", "var/lib"):
        (root / d).mkdir(parents=True)
    for d in ("bin", "sbin", "lib", "lib64"):
        if os.path.islink(f"/{d}"):
            (root / d).symlink_to(f"usr/{d}")
        elif os.path.isdir(f"/{d}"):
            pytest.skip("needs a system with /usr merged")
    (root / "bmsub" / "who").write_text("me")
    if os.path.isdir("/etc/alternatives"):                 # (awk is a link through it on Debian and Ubuntu)
        shutil.copytree("/etc/alternatives", root / "etc" / "alternatives", symlinks=True)
    script = rep.script("home", "/bmsub", target="/t/there")
    (tmp_path / "job.sh").write_text(script)
    box = (f'cd "{tmp_path}" || exit 1; R="$PWD/root"; mount --bind /usr "$R/usr" && mount --rbind /proc "$R/proc" && '
           'mount --rbind /dev "$R/dev" && mount --bind "$PWD" "$R/t" || exit 99\n'
           'for AT in 0 3600; do AT=$AT PATH=/t/bin:/usr/bin:/usr/sbin BM_WATCHDOG_MIN=0 SSHDOWN=/t/DOWN chroot "$R" /bin/bash /t/job.sh || exit 1; done')
    r = subprocess.run(["unshare", "-rm", "bash", "-c", box], capture_output=True, text=True, timeout=120)
    if r.returncode == 99:
        pytest.skip("can't mount in a user namespace here")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "incremental: " in r.stdout and len(rep.copies()) == 2
    assert "command not found" not in r.stdout + r.stderr, r.stderr
    assert (root / ".bmrep-bmsub").is_dir()


@needs_bash
def test_the_guard_takes_a_folder_written_with_two_slashes(tmp_path):
    """Both that use it: the replication and the snapshot schedules. What it's there for stays: a link is refused."""
    rep = repl.Rep(tmp_path)
    (tmp_path / "data").mkdir()
    r = rep.run(rep.script("a", f"/{tmp_path}/data"), 0)
    assert r.returncode == 0 and rep.copies(), r.stdout + r.stderr
    (tmp_path / "snaps").mkdir(mode=0o755)
    (tmp_path / "link").symlink_to(tmp_path / "snaps")
    (tmp_path / "up").symlink_to(tmp_path)
    for path, want in ((f"/{tmp_path}/snaps", 0), (f"{tmp_path}/snaps/", 0), (f"//{tmp_path}/snaps", 0), (f"{tmp_path}/link", 1),
                       (f"/{tmp_path}/link", 1)):
        r = rep.run(f'{BM.ROOT_DIR_GUARD_BASH}\nbm_enter_root_dir "{path}" 755 && pwd', 0)
        assert r.returncode == want, (path, r.stdout, r.stderr)
    # (swapped for a link between the look and the cd: still refused)
    swap = f'realpath() {{ command realpath "$@"; rm -rf "{tmp_path}/snaps"; ln -s "{tmp_path}/data" "{tmp_path}/snaps"; }}\n'
    r = rep.run(f'{BM.ROOT_DIR_GUARD_BASH}\n{swap}bm_enter_root_dir "/{tmp_path}/snaps" 755', 0)
    assert r.returncode == 1 and "changed while it was opened" in r.stdout


# ---------------------------------------------------------------- 2: where a tar archive's files belong
def test_the_base_of_every_layout():
    one, many = ["home/", "home/alex/", "home/alex/notes.txt"], ["home/alex/home/", "home/alex/home/x", "home/alex/Pics/", "home/alex/Pics/p"]
    B = BM.tar_archive_base
    for pre in ("", "./", "/"):
        assert B([pre + n for n in one], ["/home/alex/home"], "/home/alex") == "/home/alex"
        assert B([pre + n for n in many], ["/home/alex/home", "/home/alex/Pics"], "/") == "/"
    assert B(["data/", "data/f"], ["/data/nas/data"], "/data/nas") == "/data/nas"
    assert B(["srv/", "srv/f"], ["/srv/docker/srv/"], "/srv/docker") == "/srv/docker"
    # the job's folders changed since the archive was made
    assert B(one, ["/home/alex/home", "/etc"], "/") == "/home/alex"                    # one added
    assert B(many, ["/home/alex/home"], "/home/alex") == "/"                           # one taken out
    assert B(["home/alex/Docs/", "home/alex/Docs/a", "home/alex/Pics/p"], ["/home/alex/Docs"], "/home/alex") == "/"
    assert B(["Docs/", "Docs/a"], ["/home/alex/Docs", "/home/alex/Pics"], "/") == "/home/alex"
    # right under /, and nothing to go by
    assert B(["home/", "home/alex/"], ["/home"], "/") == "/" and B(["home/", "home/alex/"], ["/home", "/srv/data"], "/") == "/"
    assert B([], ["/home/alex/home"], "/home/alex") == "/home/alex"
    # which of two "Docs" it was can't be told: never one person's over the other's
    assert B(["Docs/", "Docs/a"], ["/home/alex/Docs", "/home/bob/Docs"], "/") == "/"


def test_a_folder_named_like_the_top_one_goes_back_to_its_own_place(tmp_path, monkeypatch):
    """The job's real archives, listed, searched and restored: /home/alex/home was put back at /, over the live files."""
    for t in ("bash", "tar", "zstd"):
        if not shutil.which(t):
            pytest.skip(f"{t} isn't installed")
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
    top = str(tmp_path).split("/")[1]                      # (as "home" is for /home/alex/home)
    src, other, dest = tmp_path / top, tmp_path / "Pics", tmp_path / "archives"
    for d in (src / "alex", other, dest):
        d.mkdir(parents=True)
        assert BM.ensure_sync_marker(str(d if d != src / "alex" else src))[0]
    (src / "alex" / "notes.txt").write_text("old copy")
    (other / "p").write_text("p")
    (tmp_path / "pw").write_text("x\n")

    def job(name, *folders):
        j = {"name": name, "source": str(folders[0]), "sources": [str(f) for f in folders], "password_file": str(tmp_path / "pw"),
             "repo": str(dest), "engine": "tar", "tar_encrypt": False, "schedule": "daily", "keep_daily": 7}
        BM.generate_engine_backup_files(j, {"restic_jobs": [], "backup_jobs": [j], "backrest_jobs": [], "syncs": []})
        r = subprocess.run(["bash", str(BM.backup_script_path("tar", name))], capture_output=True, text=True, timeout=120)
        assert r.returncode == 0, r.stdout + r.stderr
        return next(p.name for p in dest.iterdir() if p.name.startswith(name + "-2"))
    note = str(src / "alex" / "notes.txt")
    for name, made_with, now in (("r9one", [src], [src]), ("r9add", [src], [src, other]),
                                 ("r9many", [src, other], [src, other]), ("r9less", [src, other], [src])):
        sid = job(name, *made_with)
        ctx = {"kind": "tar", "repo": str(dest), "pass_file": "", "sources": [str(x) for x in now], "name": name,
               "tar_base": os.path.dirname(str(now[0])) if len(now) == 1 else "/"}
        snap = {"id": sid, "paths": ctx["sources"]}
        assert note in [n["path"] for n in BM.snap_ls(ctx, snap, os.path.dirname(note))[0]], name
        base = str(tmp_path) if made_with == [src] else "/"
        assert BM.tar_snap_base(ctx, sid) == base, name
        cmd, env = BM.snap_restore_cmd(ctx, snap, note, "", True)
        assert f"-C {base} " in cmd[-1], (name, cmd)
        (src / "alex" / "notes.txt").unlink()
        r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=60)
        assert r.returncode == 0 and (src / "alex" / "notes.txt").read_text() == "old copy", (name, r.stderr)


# ---------------------------------------------------------------- 3: an extended partition
def _lsblk(ext_type="0x5", mounted="", luks=False):
    part = lambda n, size, **k: {"name": f"/dev/sdx{n}", "kname": f"/dev/sdx{n}", "type": "part", "size": size, **k}  # noqa: E731
    five = part(5, 10 ** 11, parttype="0x83", fstype="crypto_LUKS", uuid="LU-KS",
                children=[{"name": "/dev/mapper/c", "kname": "/dev/dm-77", "type": "crypt", "size": 10 ** 11, "fstype": "ext4",
                           "mountpoint": mounted or None}]) if luks else \
        part(5, 10 ** 11, parttype="0x83", fstype="ext4", uuid="FIVE", mountpoint=mounted or None)
    disk = {"name": "/dev/sdx", "kname": "/dev/sdx", "type": "disk", "size": 10 ** 12, "children": [
        part(1, 10 ** 9, parttype="0x83", fstype="ext4", label="boot"), part(2, 1024, parttype=ext_type), five,
        part(6, 10 ** 11, parttype="0x83", fstype="ext4", label="[music]", uuid="SIX")]}
    return json.dumps({"blockdevices": [disk]})


def _disks(monkeypatch, holds="", **kw):
    """The stand-in disk, as lsblk shows it; holds = what findmnt says / is on."""
    def run(cmd, timeout=0, **k):
        if cmd[:2] == ["lsblk", "-J"]:
            return 0, _lsblk(**kw)
        if cmd[:2] == ["lsblk", "-s"]:
            up = {"/dev/dm-77": ["/dev/dm-77", "/dev/sdx5"]}.get(cmd[-1], [cmd[-1]])
            return 0, "\n".join([*up, "/dev/sdx"])
        if cmd[0] == "findmnt" and cmd[-1] == "/" and holds:
            return 0, f"{holds} ext4\n"
        return 1, ""
    monkeypatch.setattr(BM, "_run_quiet", run)
    monkeypatch.setattr(BM, "vm_inventory", lambda *a: [])
    monkeypatch.setattr(BM.shutil, "which", lambda n, *a, **k: f"/x/{n}")
    monkeypatch.setattr(BM, "disk_seq", lambda dev: "")
    rows, err = BM.list_block_devices()
    assert not err
    return {r["path"].rsplit("/", 1)[-1]: r for r in rows}, rows


@pytest.mark.parametrize("ext_type", ["0x5", "0xf", "0x85", "0x05", None])
def test_an_extended_partition_goes_with_what_it_holds(monkeypatch, ext_type):
    by, rows = _disks(monkeypatch, ext_type=ext_type)
    ext = by["sdx2"]
    assert ext["logicals"] == ["/dev/sdx5", "/dev/sdx6"] and [r for r in rows if r.get("extended")] == [ext]
    assert [x["path"] for x in BM.device_family(ext, rows)] == ["/dev/sdx2", "/dev/sdx5", "/dev/sdx6"]
    assert len(BM.device_family(by["sdx"], rows)) == 5                                # (none twice)
    assert BM.device_guard(ext, rows, {}, delete=True) == (None, None)
    assert "sdx5, sdx6" in BM.device_guard(ext, rows, {})[0]
    assert BM.device_guard(by["sdx5"], rows, {}) == (None, None)                      # (the ones inside are as before)


def test_no_other_partition_is_taken_for_one(monkeypatch):
    for kind in ("0x83", "0xee", "0x55", "21686148-6449-6e6f-744e-656564454649", "0fc63daf-8483-4772-8e79-3d69d8477de4"):
        _by, rows = _disks(monkeypatch, ext_type=kind)
        assert not any(r.get("extended") for r in rows), kind


@pytest.mark.parametrize("luks", [False, True])
def test_the_system_inside_it_is_seen(monkeypatch, luks):
    inside = "/dev/dm-77" if luks else "/dev/sdx5"
    by, rows = _disks(monkeypatch, holds=inside, luks=luks)
    prot = BM.protected_devices()
    assert "the running system" in prot["/dev/sdx2"] and "sdx5" in prot["/dev/sdx2"] and "/dev/sdx6" not in prot
    block, warn = BM.device_guard(by["sdx2"], rows, prot, delete=True)
    assert block is None and "the running system" in warn
    assert "the running system" in BM.device_guard(by["sdx2"], rows, {inside: "the running system (/)"}, delete=True)[1]
    # mounted: no override, also when it's protected
    by, rows = _disks(monkeypatch, holds=inside, luks=luks, mounted="/")
    assert "in use (/)" in BM.device_guard(by["sdx2"], rows, BM.protected_devices(), delete=True)[0]
    assert "rescue USB" in BM.device_guard(by["sdx2"], rows, {}, delete=True)[0]
    # swap (sda5 on many older Ubuntu installs) can't be "unmounted": how to let it go is said
    by, rows = _disks(monkeypatch, luks=luks, mounted="[SWAP]")
    block = BM.device_guard(by["sdx2"], rows, {inside: "swap space in use"}, delete=True)[0]
    assert f"swapoff {inside}" in block and "Unmount" not in block
    by, rows = _disks(monkeypatch, luks=luks, mounted="/music")
    assert "Unmount it first" in BM.device_guard(by["sdx2"], rows, {}, delete=True)[0]


def test_fstab_and_crypttab_of_what_is_inside(monkeypatch, tmp_path):
    (tmp_path / "crypttab").write_text("c UUID=LU-KS none luks\n")
    monkeypatch.setattr(BM, "CRYPTTAB_PATH", tmp_path / "crypttab")
    monkeypatch.setattr(BM, "read_fstab", lambda: "UUID=SIX /music ext4 defaults 0 2\n/dev/mapper/c /secret ext4 defaults 0 2\n")
    by, rows = _disks(monkeypatch, luks=True)
    assert [e["file"] for e in BM.fstab_lines_of(by["sdx2"], rows)] == ["/music", "/secret"]
    assert "c UUID=LU-KS" in BM.crypttab_note(by["sdx2"], rows)


async def _page(monkeypatch, body, **kw):
    by, rows = _disks(monkeypatch, **kw)
    monkeypatch.setattr(BM, "read_fstab", lambda: "")
    prot = BM.protected_devices()
    async with BM.BackupManagerApp().run_test(size=(180, 55)) as pilot:
        app = pilot.app
        await pilot.pause(0.3)
        while len(app.screen_stack) > 1:
            app.pop_screen()
            await pilot.pause(0.05)
        app.disk_rows, app.disk_protected = rows, prot
        app.forms, app.texts, app.ran = [], [], []
        app.require_dep_ids = lambda *a, **k: True
        app._prime_sudo = lambda *a, **k: True
        app._run_terminal_steps = lambda steps, intro="": app.ran.extend(steps) or True
        app.refresh_disks_page = lambda: None
        app._show_text = lambda title, text, *a, **k: app.texts.append(f"{title}\n{text}")
        app._disks_worker = lambda then: then(rows, prot)
        app.push_screen = lambda m, cb=None, **k: app.forms.append((m, cb))
        body(app, by)


async def test_nothing_is_written_over_an_extended_partition(monkeypatch):
    """Every tool that erases: Format, Wipe, NUKE, a new pool or Btrfs, a mirror, more space for a Btrfs, a pool's new disk."""
    monkeypatch.setattr(BM, "_quiet_out", lambda cmd, *a, **k: "tank\n" if "list" in cmd else "config:\n\n\tNAME  STATE\n\ttank  ONLINE  0 0 0\n\t  /dev/sdq  ONLINE  0 0 0\n")
    monkeypatch.setattr(BM, "btrfs_mount_points", lambda: [("/b", "/dev/sdq")])

    def body(app, by):
        ext = by["sdx2"]
        for what in (app._disk_format, app._disk_wipe, app._disk_nuke, app._disk_zfs_attach, app._disk_btrfs_add, app._disk_zfs_pool,
                     app._disk_btrfs_new):
            app.texts.clear()
            what(ext)
            assert not app.forms and app.texts and "extended partition" in app.texts[-1], what.__name__
        acts = app._disk_actions()
        assert {b for b, (_t, fits, _do) in acts.items() if fits(ext)} == {"btn-disk-delpart", "btn-disk-info"}
        assert all(acts[b][1](by["sdx6"]) for b in ("btn-disk-format", "btn-disk-wipe", "btn-disk-nuke", "btn-disk-zpool"))
        for kind in ("zfs", "btrfs"):
            app._storage_new(kind)
            labels = [f["label"] for f in app.forms.pop()[0].fields if str(f.get("id", "")).startswith("d")]
            assert any(x.startswith("sdx6 ") for x in labels) and not any(x.startswith("sdx2 ") for x in labels)
        app._zpool_replace("tank")
        form, cb = app.forms.pop()
        cb({"old": form.fields[-1]["options"][0][1]})
        assert not any(v == "/dev/sdx2" for _l, v in app.forms.pop()[0].fields[-1]["options"])
        assert not app.ran
    await _page(monkeypatch, body)


async def test_deleting_one_names_everything_that_goes(monkeypatch):
    def body(app, by):
        monkeypatch.setattr(app, "_table_row", lambda *a: by["sdx2"])
        menu = [label for label, _fn in app._disk_row_menu()]
        assert len(menu) == 2 and "every partition in it" in menu[1], menu
        app._disk_delete_partition(by["sdx2"])
        form, cb = app.forms.pop()
        text = "\n".join(str(f.get("value")) for f in form.fields)
        assert "extended (holds sdx5, sdx6)" in text and "• sdx5" in text and "• sdx6" in text and "\\[music]" in text
        assert form.validate({"confirm": "sdx"}) and form.validate({"confirm": "sdx2"}) is None
        cb({"confirm": "sdx2"})
        assert ["sudo", "parted", "-s", "/dev/sdx", "rm", "2"] in app.ran
        # one more partition made in it while the window was open: nothing is done
        app.ran.clear()
        app._disk_delete_partition({**by["sdx2"], "logicals": ["/dev/sdx5"]})
        app.forms.pop()[1]({"confirm": "sdx2"})
        assert not app.ran and "sdx5, sdx6" in app.texts[-1]
        # an ordinary one says what it did before
        app._disk_delete_partition(by["sdx6"])
        assert "extended" not in "\n".join(str(f.get("value")) for f in app.forms.pop()[0].fields)
    await _page(monkeypatch, body)


async def test_deleting_one_with_the_system_in_it_needs_the_override(monkeypatch):
    def body(app, by):
        app._disk_delete_partition(by["sdx2"])
        form, _cb = app.forms.pop()
        assert "protected" in form.validate({"confirm": "sdx2"}) and form.validate({"confirm": "sdx2", "override": True}) is None
    await _page(monkeypatch, body, holds="/dev/dm-77", luks=True)


def test_parted_takes_what_is_inside_too(tmp_path):
    """Why they are all named: the tool itself, on a file."""
    if not shutil.which("parted"):
        pytest.skip("parted isn't installed")
    img = tmp_path / "disk.img"
    with open(img, "wb") as f:
        f.truncate(64 << 20)
    mk = ["mkpart", "primary", "1MiB", "10MiB", "mkpart", "extended", "10MiB", "60MiB", "mkpart", "logical", "11MiB", "30MiB"]
    assert subprocess.run(["parted", "-s", img, "mklabel", "msdos", *mk], capture_output=True).returncode == 0
    assert subprocess.run(["parted", "-s", img, "rm", "2"], capture_output=True).returncode == 0
    out = subprocess.run(["parted", "-ms", img, "print"], capture_output=True, text=True).stdout
    assert [ln.split(":")[0] for ln in out.splitlines()[2:]] == ["1"], out


# ---------------------------------------------------------------- 4: a tunnel's own networks aren't this computer's LAN
ROUTES = [("192.168.1.0/24", "eth0"), ("10.9.0.0/24", "office"), ("10.20.0.0/16", "office"), ("10.8.0.0/24", "corp"), ("10.5.0.0/24", "branch"),
          ("172.17.0.0/16", "docker0")]


def _ip(monkeypatch, routes=ROUTES, typed=True):
    def run(cmd, timeout=0, **k):
        if cmd[:3] == ["ip", "-4", "-j"]:
            return 0, json.dumps([{"dst": d, "dev": v, "scope": "link"} for d, v in routes])
        if cmd[:4] == ["ip", "-j", "link", "show"]:
            return (0, {"wireguard": '[{"ifname": "office"}]', "tun": '[{"ifname": "corp"}]', "ovpn": '[{}, {"ifname": "branch"}]'}.get(cmd[-1], "")) if typed else (0, "")
        return 1, ""
    monkeypatch.setattr(BM, "_run_quiet", run)


def test_a_tunnel_of_any_name_isnt_the_local_network(monkeypatch):
    _ip(monkeypatch)
    assert BM.local_lan_networks() == ["192.168.1.0/24"]
    _ip(monkeypatch, typed=False)                          # (ip prints nothing when there is none of that kind)
    assert "192.168.1.0/24" in BM.local_lan_networks()


def _client():
    return {"name": "office", "role": "client", "address": "10.9.0.2/24", "routing": {"mode": "split"},
            "peers": [{"public_key": "a", "allowed_ips": "10.9.0.0/24", "endpoint": "198.51.100.7:51820"}]}


def test_everything_except_my_lan_saved_twice(monkeypatch):
    """Once up, the tunnel's routes for "everything" are its own too: the second save took nearly all of IPv4 out of it."""
    t = _client()
    app = remote._bare(monkeypatch, wg_tunnels=[t])
    monkeypatch.delenv("SSH_CONNECTION", raising=False)
    monkeypatch.setattr(app, "_wg_selected", lambda *a, **k: t)
    monkeypatch.setattr(app, "refresh_wg_page", lambda: None)
    monkeypatch.setattr(BM, "wg_apply_or_restore", lambda t, before: (True, "ok"))
    routes, seen = ROUTES, []
    for _ in range(2):
        _ip(monkeypatch, routes)
        app._wg_routing()
        modal, cb = app.windows[-1]
        cb(remote._answers(modal, mode="full"))
        nets = [ipaddress.ip_network(x.strip()) for x in t["peers"][0]["allowed_ips"].split(",")]
        for host, goes in (("9.9.9.9", True), ("10.9.0.1", True), ("10.20.3.4", True), ("192.168.1.5", False), ("198.51.100.7", False)):
            assert any(ipaddress.ip_address(host) in n for n in nets) is goes, (host, t["peers"][0]["allowed_ips"])
        seen.append(t["peers"][0]["allowed_ips"])
        routes = ROUTES[:1] + [(str(n), "office") for n in nets if n.version == 4]
    assert seen[0] == seen[1]


def test_devices_get_only_the_real_lan(monkeypatch, tmp_path):
    """A new device, and the window that offers it ("this server's LAN")."""
    if not shutil.which("wg"):
        monkeypatch.setattr(BM, "wg_genkey", lambda: ("p" * 43 + "=", "q" * 43 + "="))
    _ip(monkeypatch)
    monkeypatch.setattr(BM, "WG_CLIENT_DIR", tmp_path / "clients")
    t = {"name": "office", "role": "server", "address": "10.9.0.1/24", "listen_port": 51820, "public_key": "S", "peers": []}
    app = remote._bare(monkeypatch, wg_tunnels=[t])
    fields = app._wg_peer_fields(t)
    assert "LAN (192.168.1.0/24)" in fields[0]["options"][1][0]
    _peer, conf = app._wg_make_peer(t, "phone", {"route": "lan", "endpoint": "vpn.example.com:51820", "dns": ""})
    assert "AllowedIPs = 10.9.0.0/24, 192.168.1.0/24\n" in conf, conf


def test_ip_lists_a_real_tunnel_by_its_kind(monkeypatch):
    """The command itself, on a real WireGuard device in a private network."""
    code = ("ip link add office type wireguard && ip addr add 10.9.0.2/24 dev office && ip link set office up || exit 99; "
            "ip -j link show type wireguard; echo; ip -j link show type tun; echo; ip -4 -j route show scope link")
    if not shutil.which("unshare") or not shutil.which("ip"):
        pytest.skip("needs unshare and ip")
    r = subprocess.run(["unshare", "-rn", "sh", "-c", code], capture_output=True, text=True)
    if r.returncode:
        pytest.skip("no WireGuard device in a user namespace here")
    lines = [x for x in r.stdout.splitlines() if x]      # (an older ip prints nothing where a newer one says [])
    wg, tun, routes = lines[0], "".join(lines[1:-1]), lines[-1]
    monkeypatch.setattr(BM, "_run_quiet", lambda cmd, timeout=0: (0, wg if "wireguard" in cmd else tun if "tun" in cmd else routes))
    assert "10.9.0.0/24" in routes and BM.local_lan_networks() == []
