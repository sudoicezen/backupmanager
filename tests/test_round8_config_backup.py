"""Round 8, config backups: what a run leaves out is said, restores never lose a newer password, rotation knows its own
archives, and nothing ends the app."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import pytest

import conftest

BM = conftest.load_bm()
LOCAL = BM.LOCAL_SOURCE


@pytest.fixture
def env(tmp_path, monkeypatch):
    """A root folder nobody may look into without "sudo", which is a stand-in: it runs what it's asked (opening that folder
    for it), or refuses when `nosudo` is there."""
    secret, nosudo = tmp_path / "rootsec", tmp_path / "nosudo"
    secret.mkdir()
    real = subprocess.run

    def run(cmd, *a, **k):
        if isinstance(cmd, (list, tuple)) and cmd and cmd[0] == "systemctl":
            return subprocess.CompletedProcess(cmd, 0, "" if k.get("text") else b"", "" if k.get("text") else b"")
        if not (isinstance(cmd, (list, tuple)) and cmd and cmd[0] == "sudo"):
            return real(cmd, *a, **k)
        text = bool(k.get("text"))
        if nosudo.exists():
            err = "sudo: a password is required\n"
            return subprocess.CompletedProcess(cmd, 1, "" if text else b"", err if text else err.encode())
        rest = list(cmd[1:])
        while rest and rest[0] == "-n":
            rest.pop(0)
        if "crontab" in rest or "systemctl" in rest:
            return subprocess.CompletedProcess(cmd, 1, "" if text else b"", "" if text else b"")
        assert any(str(tmp_path) in str(x) for x in rest) or rest[-1] == "true", rest
        rest = [x.replace("-o root -g root ", "") for x in rest]
        os.chmod(secret, 0o700)
        try:
            return real(rest, *a, **k)
        finally:
            os.chmod(secret, 0)
    monkeypatch.setattr(BM.subprocess, "run", run)
    monkeypatch.setattr(BM, "BR_SECRET_DIR", secret)
    monkeypatch.setattr(BM, "CFGBAK_STATUS_DIR", tmp_path / "status")
    monkeypatch.setattr(BM, "selinux_relabel", lambda *a, **k: None)
    BM.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    if not BM.STATE_FILE.exists():
        BM.STATE_FILE.write_text("{}")
    posted: list = []
    monkeypatch.setattr(BM, "_post_discord", lambda hook, title, text, ok, *a: posted.append((title, text)) or "")
    monkeypatch.setattr(BM, "send_notifications", lambda *a, **k: [])

    class E:
        pass
    e = E()
    e.secret, e.nosudo, e.posted, e.out = secret, nosudo, posted, tmp_path / "out"
    e.out.mkdir()

    def put(name, text):
        os.chmod(secret, 0o700)
        (secret / name).write_text(text)
        os.chmod(secret, 0)

    def files():
        os.chmod(secret, 0o700)
        try:
            return {x.name: x.read_text() for x in secret.iterdir()}
        finally:
            os.chmod(secret, 0)
    def changed():
        """Root's folder changed after the home copy was made (a password written again): the copy is stale, so a night
        without sudo really leaves the files out."""
        t = secret.stat().st_mtime_ns + 5_000_000_000
        os.utime(secret, ns=(t, t))
    e.put, e.files, e.changed = put, files, changed
    os.chmod(secret, 0)
    yield e
    os.chmod(secret, 0o700)


needs_user = pytest.mark.skipif(os.geteuid() == 0, reason="root can read everything")


def job(env, **k):
    return {"name": "nightly", "cats": ["app", "secrets"], "encrypt": False, "keep": 0, "max_days": 0,
            "dests": [{"source": LOCAL, "folder": str(env.out)}], **k}


def state(**k):
    st = {"notify": {}, "backrest_jobs": [{"name": "photos", "plan_id": "photos", "uri": "/mnt/b", "paths": ["/a"], "maps": [],
                                           "merged_plans": [{"name": "docs", "uri": "/mnt/c", "env": {"A": "b"}}]}], **k}
    return st


def run(env, j=None, st=None):
    return BM.run_config_backup_job(j or job(env), st if st is not None else state(), log=lambda m: None)


def wait_second():
    now = int(time.time())
    while int(time.time()) == now:
        time.sleep(0.02)


# ---------- 1
@needs_user
def test_a_plans_password_left_out_is_said_once(env):
    env.put("photos.pass", "x\n")
    env.nosudo.touch()
    ok, lines = run(env)
    st = BM.read_cfgbak_status({"name": "nightly"})
    assert ok and st["warned"], lines
    man = BM.read_config_backup(next(env.out.glob("*.tar.gz")))[0]
    left = {Path(x["path"]).name for x in man["skipped"]}
    assert {"photos.pass", "docs.pass", "docs.env"} <= left and "photos.env" not in left
    assert len(env.posted) == 1 and "left out" in env.posted[0][0] and "photos.pass" in env.posted[0][1]
    ok, _ = run(env)
    assert ok and BM.read_cfgbak_status({"name": "nightly"})["warned"] and len(env.posted) == 1, "not every night"
    st2 = state()
    st2["backrest_jobs"].append({"name": "music", "plan_id": "music", "uri": "/mnt/d"})
    run(env, st=st2)
    assert len(env.posted) == 2 and "music.pass" in env.posted[1][1], "a new one is said"


@needs_user
def test_an_alert_that_didnt_go_is_tried_again(env, monkeypatch):
    env.nosudo.touch()
    tried = []
    monkeypatch.setattr(BM, "_post_discord", lambda *a, **k: tried.append(1) or "can't reach Discord")
    run(env)
    run(env)
    assert len(tried) == 2


@needs_user
def test_the_whole_archive_is_not_rotated_away(env):
    """The one made by hand (with the password) is the only one that holds it: newer ones without it never push it out."""
    env.put("photos.pass", "x\n")
    env.put("docs.pass", "y\n")
    env.put("docs.env", "A=b\n")
    j = job(env, keep=2)
    ok, lines = run(env, j)
    whole = BM.read_cfgbak_status(j)["whole"]
    assert ok and not BM.read_cfgbak_status(j)["warned"] and (env.out / whole).exists(), lines
    assert any(f["path"].endswith("photos.pass") for f in BM.read_config_backup(env.out / whole)[0]["files"])
    env.nosudo.touch()
    env.changed()
    for _ in range(3):
        wait_second()
        run(env, j)
    assert (env.out / whole).exists() and len(list(env.out.glob("*.tar.gz"))) == 3
    env.nosudo.unlink()
    wait_second()
    run(env, j)
    wait_second()
    run(env, j)
    assert not (env.out / whole).exists() and len(list(env.out.glob("*.tar.gz"))) == 2, "a newer whole one: it goes"


# ---------- 2
@needs_user
@pytest.mark.parametrize("cached,keep_bak", [(False, True), (True, False)])
def test_a_newer_plan_password_is_copied_before_its_replaced(env, cached, keep_bak):
    env.put("photos.pass", "NEW\n")
    if not cached:
        env.nosudo.touch()
    f = {"cat": "secrets", "path": str(env.secret / "photos.pass"), "member": "m", "mode": 0o600, "root": True, "unit": None}
    plan = BM.plan_config_restore({"home": str(BM.HOME), "files": [f]}, {"m": b"OLD\n"})
    assert plan[0]["status"] == "changed"
    if not cached:
        env.nosudo.unlink()
    rep = BM.apply_config_restore(plan, {"secrets"}, keep_bak, False)
    have = env.files()
    assert have["photos.pass"] == "OLD\n" and "NEW\n" in have.values() and rep["baks"] == 1 and not rep["failed"], (have, rep)


@needs_user
def test_no_copy_no_replacing(env, monkeypatch):
    env.put("photos.pass", "NEW\n")
    inner = BM._run_quiet
    monkeypatch.setattr(BM, "_run_quiet", lambda c, *a, **k: (1, "No space left on device") if "cp" in c else inner(c, *a, **k))
    ok, why = BM._sudo_install_bytes(b"OLD\n", env.secret / "photos.pass", 0o600, ".bak-1")
    assert not ok and "No space left" in why and env.files() == {"photos.pass": "NEW\n"}


# ---------- 3
REMAP = [
    ("sftp:alex@nas:/home/alex/restic", False), ("nas:/home/alex/docs", False), ("/mnt/usb/home/alex/docs", False),
    ("gdrive:backup/home/alex/docs", False), ("ssh://alex@nas/home/alex/borg", False), ("alex@[fe80::1]:/home/alex/x", False),
    ("rsync -a x 'nas:/home/alex/docs/'", False), (":sftp,host=nas:/home/alex/x", False), ("sftp://nas//home/alex/r", False),
    ("/mnt/My Disk (1)/home/alex/x", False), ("/home/alexander/x", False),
    ("/home/alex/docs", True), ("PATH=/a:/home/alex/bin", True), ("PATH=$PATH:/home/alex/bin", True), ("PATH=:/home/alex/bin", True),
    ("-v /x:/home/alex/y", True), ("X='/home/alex/a b'", True), ("local:/home/alex/r", True), ("file:///home/alex/r", True),
    ("EnvironmentFile=-/home/alex/e", True), ("${X:-/home/alex/e}", True), ("ssh -i/home/alex/k", True), ("line\\n/home/alex/k", True),
    ("#!/home/alex/venv/bin/python", True), ("cd /home/alex; ls", True), ("a\n/home/alex", True),
]


@pytest.mark.parametrize("text,changes", REMAP)
def test_only_this_computers_paths_follow_a_new_user_name(text, changes):
    want = text.replace("/home/alex", "/home/bob") if changes else text
    assert BM.remap_home(text.encode(), "/home/alex", "/home/bob").decode() == want
    got = json.loads(BM.remap_home_json(json.dumps({"a": [text], "n": 1}).encode(), "/home/alex", "/home/bob"))
    assert got == {"a": [want], "n": 1}


def test_settings_are_remapped_value_by_value():
    st = {"syncs": [{"source": "/home/josé/a", "dest": "nas:/home/josé/a"}]}
    man = {"home": "/home/josé", "files": [{"cat": "app", "path": "~/.config/backupmanager/state.json", "member": "m", "mode": 0o600}]}
    it = BM.plan_config_restore(man, {"m": json.dumps(st).encode()})[0]
    assert json.loads(it["data"])["syncs"] == [{"source": f"{BM.HOME}/a", "dest": "nas:/home/josé/a"}]


# ---------- 4
def test_changed_files_list_is_merged(env):
    BM.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    d = BM.fh_dir()
    shutil.rmtree(d, ignore_errors=True)
    a, b = BM.HOME / "r8-a.conf", BM.HOME / "r8-b.conf"
    try:
        a.write_text("one")
        BM.fh_keep(a, "t", "two")
        old = (d / "index.json").read_bytes()
        stored = {v["stored"]: (d / "v" / v["stored"]).read_bytes() for v in BM.fh_load()["versions"]}
        b.write_text("b one")
        BM.fh_keep(b, "t", "b two")
        before = BM.fh_load()
        assert len(before["versions"]) == 2
        files = [{"cat": "history", "path": BM._portable_path(d / "index.json"), "member": "i", "mode": 0o600}] + [
            {"cat": "history", "path": BM._portable_path(d / "v" / n), "member": n, "mode": 0o600} for n in stored]
        plan = BM.plan_config_restore({"home": str(BM.HOME), "files": files}, {"i": old, **stored})
        rep = BM.apply_config_restore(plan, {"history"}, True, False)
        now = BM.fh_load()
        assert not rep["failed"] and [v["id"] for v in now["versions"]] == [v["id"] for v in before["versions"]]
        assert now["files"] == before["files"]
        # a new computer: the list the archive brings, not the "made by the restore" record of a moment ago
        shutil.rmtree(d)
        d.mkdir()
        plan = BM.plan_config_restore({"home": str(BM.HOME), "files": files}, {"i": old, **stored})
        (d / "index.json").write_text(json.dumps({"files": {str(a): {"first": time.time() + 5, "created": True}}, "versions": []}))
        BM.apply_config_restore(plan, {"history"}, True, False)
        now = BM.fh_load()
        assert not now["files"][str(a)].get("created") and len(now["versions"]) == 1
    finally:
        shutil.rmtree(d, ignore_errors=True)
        for f in [*BM.HOME.glob("r8-*")]:
            f.unlink()


# ---------- 5, x1
def test_rotation_leaves_a_computer_of_the_same_name_alone(env, monkeypatch):
    monkeypatch.setattr(BM, "cfgbak_host", lambda: "ubuntu")
    when = time.mktime((2026, 12, 1, 2, 0, 0, 0, 0, -1))
    fixed = time.strftime("%Y%m%d-%H%M%S", time.localtime(when))
    names = []
    for mark in ("aaaaaa", "bbbbbb"):      # (both timers in the same second)
        monkeypatch.setattr(BM, "cfgbak_mark", lambda m=mark: m)
        with monkeypatch.context() as m:
            real = time.strftime
            m.setattr(BM.time, "strftime", lambda f, *a: fixed if f == "%Y%m%d-%H%M%S" and not a else real(f, *a))
            assert run(env, st={"notify": {}})[0]
    names = sorted(p.name for p in env.out.glob("*.tar.gz"))
    assert len(names) == 2, names
    legacy = [f"backupmanager-config-ubuntu-202611{d:02}-020000-nightly.tar.gz" for d in (1, 2, 3)]
    for n in legacy:
        (env.out / n).write_text("x")
    ok, lines = run(env, job(env, keep=1), {"notify": {}})          # (computer b, now)
    left = {p.name for p in env.out.glob("*.tar.gz")}
    assert ok and names[0] in left and names[1] not in left and set(legacy) <= left
    assert any("3 older one(s) stay" in x for x in lines), lines
    gone, _kept, errs = BM.prune_config_backups(LOCAL, str(env.out), 1, 0, "nightly", dry_run=True)
    assert set(gone) == set(legacy) and not errs, "by hand, after seeing the list: those too, never the other computer's"


def test_archive_names_old_and_new():
    for mark in ("", "-m0a1b2c"):
        for tag in ("", "-nightly"):
            n = f"backupmanager-config-my-pc{mark}-20261201-020000{tag}.tar.gz.gpg"
            i = BM.cfgbak_archive_info(n, "my-pc")
            assert (i["host"], i["mark"], i["tag"], i["encrypted"]) == ("my-pc", mark[2:], tag[1:], True)
            assert BM.cfgbak_name_info(n) == {"host": "my-pc", "stamp": "20261201-020000", "schedule": tag[1:]}
            # (the version before this one reads its date and schedule, and takes it for another computer's: never deletes it)
            m = re.match(r"^backupmanager-config-(.+?)-(\d{8}-\d{6})(?:-([A-Za-z0-9_.-]+?))?\.tar\.gz(\.gpg)?$", n)
            assert m and m.group(1) == "my-pc" + mark and m.group(2) == "20261201-020000" and (m.group(3) or "") == tag[1:]
    assert re.fullmatch(r"([0-9a-f]{6})?", BM.cfgbak_mark()) and BM.cfgbak_mark() == BM.cfgbak_mark()


@pytest.mark.skipif(not shutil.which("hostname"), reason="needs hostname")
def test_the_restore_script_finds_a_marked_archive(tmp_path):
    kit = BM.RESTORE_KIT_SH
    i = kit.index("    ARCHIVE=$(for f in")
    end = 'cut -d" " -f3-)'
    part = kit[i:kit.index(end, i) + len(end)]
    host = os.uname().nodename
    for n in (f"{host}-20260101-020000", f"{host}-m123456-20261201-020000-nightly", "other-m654321-20261210-020000"):
        (tmp_path / f"backupmanager-config-{n}.tar.gz").write_text("x")
    r = subprocess.run(["bash", "-c", f'HERE="{tmp_path}"; HOME=/nowhere; cd /\n{part}\necho "$ARCHIVE"'], capture_output=True, text=True)
    assert r.stdout.strip().endswith("-m123456-20261201-020000-nightly.tar.gz"), r


# ---------- 6, 7
async def _page(app, pilot):
    for _ in range(12):
        await pilot.pause(0.1)
        while len(app.screen_stack) > 1:
            app.pop_screen()
            await pilot.pause(0.05)
    app._switch_to_view("view-cfgbak")
    await pilot.pause(0.5)


async def _until(pilot, cond, what):
    for _ in range(100):
        if cond():
            return
        await pilot.pause(0.1)
    pytest.fail(what)


async def test_a_full_disk_never_ends_the_app(env, monkeypatch):
    class Full:
        def __init__(self, *a, **k):
            raise OSError(28, "No space left on device")
    app = BM.BackupManagerApp()
    async with app.run_test(size=(150, 50)) as pilot:
        await _page(app, pilot)
        shown = []
        app._result = lambda title, ok, text: shown.append((ok, text))
        app.push_screen = lambda s, *a, **k: shown.append((None, str(vars(s))))
        monkeypatch.setattr(BM.tempfile, "TemporaryDirectory", Full)
        # (what's found to back up isn't this test's, and depended on what earlier tests left in the shared home: slow at times)
        monkeypatch.setattr(BM, "collect_config_files", lambda _st: [])
        monkeypatch.setattr(BM, "cfgbak_left_outside", lambda *_a: [])
        app._cfgbak_create_worker({"app"}, str(env.out), LOCAL, "")
        await _until(pilot, lambda: shown, "nothing shown")
        assert "No space left" in shown[-1][1]
        shown.clear()
        app._cfgbak_sched_run_worker(job(env))
        await _until(pilot, lambda: shown, "nothing shown")
        assert shown[-1][0] is False and "No space left" in shown[-1][1]
        assert BM.read_cfgbak_status({"name": "nightly"})["ok"] is False and env.posted
        shown.clear()
        app._cfgbak_load_worker({"name": "x.tar.gz", "location": "/nowhere/x.tar.gz"}, "")
        await _until(pilot, lambda: shown, "nothing shown")
        assert "No space left" in shown[-1][1] and app.is_running


async def test_run_now_asks_for_the_password_first(env):
    app = BM.BackupManagerApp()
    async with app.run_test(size=(150, 50)) as pilot:
        await _page(app, pilot)
        app.state["backrest_jobs"] = state()["backrest_jobs"]
        j, steps = job(env), []
        app._cfgbak_sched_selected = lambda: j
        app._prime_sudo = lambda: steps.append("sudo") or True
        app._cfgbak_sched_run_worker = lambda x: steps.append("run")
        app._cfgbak_sched_run()
        assert steps == ["sudo", "run"]
        j["cats"], app.cfgbak_entries = ["app"], []
        app._cfgbak_sched_run()
        assert steps == ["sudo", "run", "run"], "no question when nothing needs it"


@needs_user
async def test_a_folder_that_cant_be_opened_is_said(env, tmp_path):
    shut = tmp_path / "shut"
    (shut / "in").mkdir(parents=True)
    (env.out / "backupmanager-config-pc-20261201-020000.tar.gz").write_text("x")
    os.symlink("nowhere", env.out / "backupmanager-config-pc-20261202-020000.tar.gz")
    os.chmod(shut, 0)
    try:
        got, err = BM.list_config_backups(LOCAL, str(shut / "in"))
        assert got == [] and err and "doesn't exist" not in err
        app = BM.BackupManagerApp()
        async with app.run_test(size=(150, 50)) as pilot:
            await _page(app, pilot)
            app._cfgbak_list_worker([(LOCAL, str(shut / "in")), (LOCAL, str(env.out))])
            await _until(pilot, lambda: getattr(app, "cfgbak_archives", []), "the good place isn't listed")
            assert len(app.cfgbak_archives) == 1 and app.is_running
    finally:
        os.chmod(shut, 0o700)


# ---------- 8
@needs_user
def test_a_restore_script_that_cant_be_replaced_fails_nothing(env, monkeypatch):
    monkeypatch.setattr(BM, "write_restore_kit", lambda folder: (_ for _ in ()).throw(PermissionError(13, "Permission denied")))
    for _ in range(3):
        ok, lines = run(env, job(env, keep=2), {"notify": {}})
        assert ok and any("couldn't be put next to it" in x for x in lines), lines
        wait_second()
    assert len(list(env.out.glob("*.tar.gz"))) == 2 and not env.posted


def test_a_drive_without_permissions(env, monkeypatch):
    real = os.chmod

    def chmod(p, mode, **k):
        if str(p).startswith(str(env.out)):
            raise PermissionError(1, "Operation not permitted")
        return real(p, mode, **k)
    monkeypatch.setattr(BM.os, "chmod", chmod)
    ok, lines = run(env, st={"notify": {}})
    assert ok and (env.out / BM.RESTORE_KIT_NAME).read_text() == BM.RESTORE_KIT_SH, lines


def test_the_restore_script_never_goes_through_a_link(tmp_path):
    mine = tmp_path / "mine"
    mine.write_text("mine")
    kit = tmp_path / BM.RESTORE_KIT_NAME
    kit.symlink_to(mine)
    BM.write_restore_kit(tmp_path)
    assert mine.read_text() == "mine" and not kit.is_symlink() and kit.read_text() == BM.RESTORE_KIT_SH
    assert os.access(kit, os.X_OK) and not list(tmp_path.glob(".bm-kit-*"))


# ---------- 9
def test_files_kept_elsewhere_are_named_once(env, tmp_path, monkeypatch):
    ssh = tmp_path / "ssh"
    ssh.mkdir()
    monkeypatch.setattr(BM, "SSH_DIR", ssh)
    key = "-----BEGIN OPENSSH PRIVATE KEY-----\nx\n"
    for n in ("nas.pem", "id_ed25519", "with pub", "id_rsa"):
        (ssh / n).write_text(key)
    (ssh / "id_rsa.pub").write_text("ssh-rsa AAAA x")
    (ssh / "config").write_text(f'Host nas\n  IdentityFile {ssh}/nas.pem # mine\nHost b\n identityfile="{ssh}/with pub"\n'
                                f' IdentityFile {ssh}/gone\n IdentityFile {ssh}/id_rsa\n')
    st = {"notify": {}, "restic_jobs": [{"name": "docs", "password_file": "/mnt/k/docs.pass"}]}
    want = ["/mnt/k/docs.pass", str(ssh / "nas.pem"), str(ssh / "with pub"), str(ssh / "id_ed25519")]
    assert BM.cfgbak_left_outside(st, {"secrets", "sshkeys"}) == want
    j = job(env, cats=["app", "secrets", "ssh", "sshkeys"])
    for _ in range(2):
        ok, lines = run(env, j, st)
        assert ok and any(all(w in x for w in want) for x in lines), lines
    assert len(env.posted) == 1 and not BM.read_cfgbak_status(j)["warned"]
    assert BM.cfgbak_left_outside(st, {"app"}) == []


# ---------- 10
def test_nowhere_to_save_and_a_copy_that_wasnt_made_are_failures(env):
    ok, lines = run(env, job(env, dests=[]), {"notify": {}})
    assert not ok and any("no place to save" in x for x in lines) and len(env.posted) == 1
    assert not BM.read_cfgbak_status({"name": "nightly"})["last_ok"]
    st = {"notify": {}, "syncs": [{"id": "abc", "label": "config-backups-nightly", "source": str(env.out), "dest": "gdrive:x",
                                   "trigger": "cron-user"}]}
    ok, lines = run(env, st=st)
    assert not ok and any("script is missing" in x for x in lines) and len(env.posted) == 2


# ---------- 11
@pytest.mark.skipif(not (shutil.which("gpg") or shutil.which("gpg2")), reason="needs gpg")
def test_gpg_answers_in_english_and_accents_still_open(tmp_path, monkeypatch):
    plain, enc = tmp_path / "a.tar.gz", tmp_path / "a.tar.gz.gpg"
    plain.write_bytes(b"\x1f\x8bhello" * 50)
    with tempfile.TemporaryDirectory() as gh:      # (made the way it was before: this computer's own language)
        subprocess.run([BM.gpg_binary(), "--homedir", gh, "--batch", "--no-symkey-cache", "--pinentry-mode", "loopback", "--passphrase-fd", "0",
                        "--symmetric", "-o", str(enc), str(plain)], input="pässwörd é\n".encode(), check=True, capture_output=True)
    work = tmp_path / "w"
    work.mkdir()
    got, err = BM.fetch_config_backup(str(enc), work, "pässwörd é")
    assert got and got.read_bytes() == plain.read_bytes(), err
    fake = tmp_path / "gpg"                        # (a gpg that speaks German unless told not to)
    fake.write_text('#!/bin/sh\ncat >/dev/null\nif [ "$LC_ALL" = C.UTF-8 ] && [ -z "$LANGUAGE" ]; then echo "gpg: decryption failed: Bad session key" >&2\n'
                    'else echo "gpg: Entschlüsselung fehlgeschlagen: Falscher Sitzungsschlüssel" >&2; fi; exit 2\n')
    fake.chmod(0o755)
    monkeypatch.setattr(BM, "gpg_binary", lambda: str(fake))
    monkeypatch.setenv("LANGUAGE", "de")
    assert BM.fetch_config_backup(str(enc), work, "wrong")[1].startswith("Wrong passphrase")


def test_a_timer_run_that_stops_is_written_down(env, monkeypatch):
    monkeypatch.setattr(BM, "load_state", lambda: {"notify": {}, "cfgbak_jobs": [job(env)]})
    monkeypatch.setattr(BM, "build_config_archive", lambda *a, **k: (_ for _ in ()).throw(OSError(28, "No space left on device")))
    assert BM.run_scheduled_config_backup("nightly") == 1
    assert BM.read_cfgbak_status({"name": "nightly"})["ok"] is False and "No space left" in env.posted[0][1]


# ---------- found when the fixes were gone over
@needs_user
def test_a_whole_run_by_hand_doesnt_start_the_alerts_again(env):
    env.put("photos.pass", "x\n")
    env.nosudo.touch()
    run(env)
    assert len(env.posted) == 1
    env.nosudo.unlink()
    run(env)
    assert not BM.read_cfgbak_status({"name": "nightly"})["warned"]
    env.nosudo.touch()
    env.changed()
    run(env)
    assert BM.read_cfgbak_status({"name": "nightly"})["warned"] and len(env.posted) == 1, "the same files: said before"


def test_a_status_that_cant_be_written_keeps_the_last_one(env, monkeypatch):
    """It names the archive that must not be rotated away: a full disk must not empty it."""
    j = {"name": "nightly"}
    BM.write_cfgbak_status(j, {"whole": "a.tar.gz"})
    real = os.fdopen

    class Full:
        def __init__(self, fh): self.fh = fh
        def __enter__(self): return self
        def __exit__(self, *a): self.fh.close()
        def write(self, _): raise OSError(28, "No space left on device")
    monkeypatch.setattr(BM.os, "fdopen", lambda *a, **k: Full(real(*a, **k)))
    monkeypatch.setattr(Path, "write_text", lambda p, *a, **k: open(p, "w").close())     # (what a full disk leaves)
    BM.write_cfgbak_status(j, {"whole": "b.tar.gz"})
    assert BM.cfgbak_whole_names() == {"a.tar.gz"} and len(os.listdir(BM.CFGBAK_STATUS_DIR)) == 1


def test_an_unreachable_folder_is_never_called_missing(tmp_path, monkeypatch):
    """From Python 3.14 is_dir() answers False there, and the page keeps quiet about a folder that doesn't exist yet."""
    real = os.stat

    def st(p, *a, **k):
        if str(p) == str(tmp_path / "dead"):
            raise OSError(107, "Transport endpoint is not connected")
        return real(p, *a, **k)
    monkeypatch.setattr(BM.os, "stat", st)
    monkeypatch.setattr(Path, "is_dir", lambda p: False)
    assert "not connected" in BM.list_config_backups(LOCAL, str(tmp_path / "dead"))[1]
    assert "doesn't exist" in BM.list_config_backups(LOCAL, str(tmp_path / "none"))[1]


def test_a_damaged_version_entry_doesnt_stop_the_merge():
    have = json.dumps({"files": {}, "versions": [{"path": "/a", "id": "1", "when": 5}]}).encode()
    came = json.dumps({"files": {}, "versions": [{"path": ["x"], "id": {}}, {"path": "/a", "id": "1"}, {"path": "/b", "id": "2"}]}).encode()
    assert {str(v["path"]) for v in json.loads(BM.merge_fh_index(have, came, 0))["versions"]} == {"/a", "/b", "['x']"}
