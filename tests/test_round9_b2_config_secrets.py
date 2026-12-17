"""Round 2 of the fixes: what a config backup without passwords carries goes through one gate; 🗂 Changed Files; a file you
edited by hand outlives a rename. Every secret here is SECRET: none may be in an archive made without passwords."""
import base64
import hashlib
import json
import re
import shlex
import subprocess
import tarfile
import time
from pathlib import Path

import pytest

from conftest import load_bm

BM = load_bm()
SECRET = "Zq7SekritPlanted9"
B64 = base64.b64encode(SECRET.encode()).decode().rstrip("=")
OPEN = {c for c, _ in BM.CFGBAK_CATEGORIES} - {"secrets"}


@pytest.fixture()
def home(tmp_path, monkeypatch):
    """A home of its own: every folder constant that lay in the test home points into it."""
    old, new = str(BM.HOME), tmp_path / "home"
    new.mkdir()
    for k, v in list(vars(BM).items()):
        if isinstance(v, Path) and (str(v) + "/").startswith(old + "/"):
            monkeypatch.setattr(BM, k, Path(str(new) + str(v)[len(old):]))
    monkeypatch.setenv("HOME", str(new))
    for k in ("RCLONE_CONFIG", "XDG_CONFIG_HOME"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(BM, "FH_SETTINGS", {})
    monkeypatch.setattr(BM, "rclone_config_path", lambda: new / ".config" / "rclone" / "rclone.conf")
    monkeypatch.setattr(BM, "related_crontab", lambda root=False: "")
    BM.CONFIG_DIR.mkdir(parents=True)
    BM.SCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
    return new


def put(path: Path, text) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text if isinstance(text, bytes) else text.encode())
    return path


def archive(state: dict, cats: set, tmp_path: Path, entries=None) -> tuple[dict, dict, str]:
    """(contents by path, manifest, summary)"""
    out = tmp_path / f"out-{time.time_ns()}"
    out.mkdir()
    ok, summary, path, _n = BM.build_config_archive(BM.collect_config_files(state) if entries is None else entries, cats, out)
    assert ok, summary
    with tarfile.open(path) as tar:
        return {m.name: tar.extractfile(m).read() for m in tar.getmembers()}, \
            json.loads(tar.extractfile("manifest.json").read()), summary


def settings(**more) -> dict:
    return {"restic_jobs": [{"name": "web", "repo": f"rest:https://me:{SECRET}@nas/x", "pre_steps": [
                {"type": "command", "command": f"PGPASSWORD={SECRET} pg_dump db; curl -u me:{SECRET} https://h/x"}]}],
            "backrest_jobs": [{"name": "p", "plan_id": "p", "uri": "b2:x", "env": {"B2_ACCOUNT_KEY": SECRET}}],
            "monitors": [{"name": "m", "target": f"https://hc-ping.com/{SECRET}"}], "old_password": SECRET,
            "notify": {"ntfy_url": f"https://ntfy.sh/{SECRET}"}, "backup_jobs": [], "syncs": [], **more}


def holds_secret(data: bytes) -> bool:
    return SECRET.encode() in data or B64.encode() in data


def test_no_planted_secret_gets_out(home, tmp_path, monkeypatch):
    """A marked secret in every folder backupmanager names under its settings folder (read from its own source, so a new folder is
    tested the day it's made), one it never heard of, and every kind of file a config backup takes."""
    cfg = BM.CONFIG_DIR
    src = Path(BM.__file__).read_text() + "".join(
        p.read_text() for p in (Path(BM.__file__).parent / "modules").glob("*.py"))
    names = set(re.findall(r"CONFIG_DIR / f?\"([^\"{}]+)\"", src))
    assert {"hooks", "kopia", "deleted", "file-history", "firewall-backups"} <= names and len(names) > 40
    bare = {n for n in names if "." in n.strip(".") or n in BM.CFGBAK_OPEN_FILES}
    line = f"export RESTIC_PASSWORD={SECRET}\n"
    for n in names - {"file-history"}:
        if n in bare:
            put(cfg / n, line)
            put(cfg / f"{n}.old-20260101-101010", line)
            continue
        put(cfg / n / "a.sh", f"#!/bin/bash\n{line}mysqldump -uroot -p{SECRET} db\n")
        put(cfg / n / "note.txt", line)
        put(cfg / n / "deep" / "a.json", json.dumps({"x": {"password": SECRET}}))
        put(cfg / n / "broken.json", '{"password": "' + SECRET)
        put(cfg / n / "blob", b"\x00\x01" + SECRET.encode())
        put(cfg / n / "p.py", f'TOKEN="{SECRET}"\n')
        put(cfg / n / "key", f"-----BEGIN OPENSSH PRIVATE KEY-----\n{SECRET}\n")
    put(cfg / "never-heard-of" / "x", SECRET)
    put(cfg / "never-heard-of.txt", SECRET)
    put(cfg / "kopia" / "web--main-1.config.kopia-password", base64.b64encode(SECRET.encode()))
    put(cfg / "kopia" / "web--main-1.config", json.dumps({"storage": {"type": "s3", "config": {"secretAccessKey": SECRET}}}))
    put(BM.STATE_FILE, json.dumps(settings()))
    for copy in ("state.json.old-20260101-101010", "state.json.save"):
        put(cfg / copy, json.dumps(settings()))
    # (kept versions: of each kind, one nothing names any more, one of another user name's settings, the other folder)
    for path, text in ((BM.STATE_FILE, json.dumps(settings())), (home / ".bashrc", line), ("crontab:user", f"0 1 * * * TOKEN={SECRET} x\n"),
                       ("/etc/fstab", f"//nas/x /mnt cifs user=me,password=/{SECRET} 0 0\n"),
                       ("/home/alexold/.config/backupmanager/state.json", json.dumps(settings())),
                       ("/home/alexold/.config/backupmanager/restic-secrets/web.pass", SECRET), (home / "t.conf", f"token = {SECRET}\n")):
        idx = BM.fh_load()
        BM._fh_store(idx, str(path), text.encode(), "before", "x")
        BM.fh_save(idx)
    put(cfg / "file-history" / "v" / "20260101-101010-0123456789", f"[nas]\npass = {SECRET}\n")
    put(cfg / "file-history" / "mine.txt", SECRET)
    put(BM.SCRIPTS_DIR / "restic-backup-web.sh", f"#!/bin/bash\nexport RESTIC_REPOSITORY='rest:https://me:{SECRET}@nas/x'\n"
        f"sshpass -p '{SECRET} two words' ssh nas\ncurl -H 'Authorization: Bearer {SECRET}' https://h\n\xff".encode("latin-1"))
    put(BM.SYSTEMD_USER_DIR / "restic-backup-web.service", f'[Service]\nEnvironment="X_PASSWORD={SECRET} and more" B_TOKEN={SECRET}\n')
    put(BM.SSH_DIR / "config", f"Host nas\n  # password: {SECRET}\n  SetEnv API_TOKEN={SECRET}\n".replace("  # password", "password"))
    fstab = put(tmp_path / "fstab", f"//nas/a /mnt/a cifs user=me%{SECRET} 0 0\n//nas/b /mnt/b cifs password=/{SECRET},uid=1 0 0\n"
                "//nas/c /mnt/c cifs credentials=/etc/cred 0 0\n")
    mount = put(tmp_path / "x.mount", f"[Mount]\nType=cifs\nOptions=uid=1,password=/{SECRET}\n")
    monkeypatch.setattr(BM, "related_crontab", lambda root=False: f"0 1 * * * curl https://me:{SECRET}@nas/ && restic-backup-web.sh\n"
                        "0 2 * * * /home/alex/scripts/restic-backup-ok.sh\n")
    entries = BM.collect_config_files({}) + [
        {"cat": "reference", "path": str(f), "size": 1, "mode": 0o644, "root": True, "unit": None, "readable": True} for f in (fstab, mount)]
    got, man, summary = archive({}, OPEN - {"rclone", "sshkeys"}, tmp_path, entries)
    assert not [n for n, d in got.items() if holds_secret(d)]
    # what it's for still goes along, and what stayed out is named with the way to have it
    text = {Path(n).name: d.decode("utf-8", "replace") for n, d in got.items()}
    assert json.loads(text["state.json"])["restic_jobs"][0]["repo"] == "rest:https://nas/x"
    assert "credentials=/etc/cred" in text["fstab"] and "uid=1" in text["fstab"]
    assert text["crontab-user"] == "0 2 * * * /home/alex/scripts/restic-backup-ok.sh\n"
    assert any("/hooks/a.sh" in n for n in got) and "restic-backup-web.sh" in text and "restic-backup-web.service" in text
    held = {x["path"] for x in man["withheld"]}
    assert {str(cfg / "never-heard-of" / "x"), str(cfg / "hooks" / "blob"), str(cfg / "kopia" / "web--main-1.config"),
            "a line of your crontab (crontab -l)"} <= held
    assert "encrypted backup" in summary and "left out, because you chose no passwords" in summary and SECRET not in summary
    assert "a kept version of /etc/fstab — holds a password or login" in BM.cfgbak_withheld_text([x for x in man["withheld"] if x["of"]])
    assert not man["skipped"] and "unreadable" not in summary        # (no ⚠️ every night for what you chose)
    # the same files with passwords: all there, word for word
    got, man, _s = archive({}, OPEN | {"secrets"}, tmp_path, entries)
    assert not man["withheld"] and json.loads(next(d for n, d in got.items() if n.endswith("/state.json"))) == settings()
    assert any(n.endswith(".kopia-password") for n in got) and any(n.endswith("never-heard-of/x") for n in got)


def test_every_folder_of_the_settings_is_filed():
    """A new file or folder in the settings folder is either open (its text is cleaned), a secret, or never in a backup."""
    src = Path(BM.__file__).read_text()
    names = set(re.findall(r"CONFIG_DIR / f?\"([^\"{}]+)\"", src))
    left = {"venv", "modules", "official-plugins", "bisync-initialized", "run", "restoring", "tasks", "tmp"}     # (never taken along)
    unfiled = {n for n in names if n not in left | BM.CFGBAK_OPEN_DIRS | BM.CFGBAK_OPEN_FILES | BM.CFGBAK_SECRET_DIRS
               | BM.CFGBAK_SECRET_FILES | {"restic-secrets"} and not n.endswith((".log", ".lock", ".tmp"))}
    assert not unfiled


def test_the_gate_leaves_the_apps_own_files_whole(home):
    """What the jobs run on isn't changed: bm-alert.py, and scripts full of names like SKIP_KEY= and PASSWORD_FILE=."""
    alert = BM.alert_helper_text()
    assert alert and BM.cfgbak_gate(str(BM.ALERT_BIN), alert.encode(), "app") == (alert.encode(), "")
    job = {"name": "web", "repo": "/srv/r", "source": "/srv/d", "sources": ["/srv/d"], "password_file": "/srv/pw", "keep_daily": 7,
           "schedule": "daily"}
    st = {**json.loads(json.dumps(BM.DEFAULT_STATE)), "restic_jobs": [job]}
    BM.generate_restic_backup_files.__wrapped__(job, st)
    n = 0
    for e in ("borg", "kopia", "tar"):
        BM.generate_engine_backup_files.__wrapped__({**job, "engine": e}, st)
    for f in [*BM.SCRIPTS_DIR.glob("*.sh"), *BM.SYSTEMD_USER_DIR.glob("*.*")]:
        for kept in (False, True):       # (an earlier version of it too)
            assert BM.cfgbak_gate(str(f), f.read_bytes(), "scripts", kept) == (f.read_bytes(), ""), f
        n += 1
    assert n >= 8
    for s in ("sort -t, --key=2 x", "TOKEN=$(cat /x)", 'curl -u "me:$PW" https://h', "rest:http://nas:8000/alex@laptop",
              "sk-2024-holiday-in-sweden", "/srv/ghp_photos_of_the_year_2024", "7z a -p$PW x",
              "RESTIC_PASSWORD_FILE=/srv/pw", "/etc/fstab", "pre --password-file /x"):
        assert BM._no_password_login(s) == s


def test_logins_come_back_on_the_computer_that_has_them():
    """What the gate took out of the settings' commands, addresses and secret-named settings is put back on the same computer."""
    old = settings()
    new = json.loads(BM.state_without_secrets(json.dumps(old).encode()))
    assert SECRET not in json.dumps(new)
    assert BM.cfgbak_keep_secrets(new, json.loads(json.dumps(old))) == old


def test_a_kept_version_without_a_login_goes_along(home, tmp_path):
    """Whole or not at all: a version's name is its checksum. One without a password is in a backup without passwords."""
    for path, text in (("/etc/fstab", b"UUID=1 / ext4 defaults 0 1\n"), (str(BM.STATE_FILE), b'{"restic_jobs": [], "backrest_jobs": []}')):
        idx = BM.fh_load()
        BM._fh_store(idx, path, text, "before", "x")
        BM.fh_save(idx)
    got, man, _s = archive({}, {"history"}, tmp_path)
    kept = {n.rsplit("-", 1)[1]: d for n, d in got.items() if "/file-history/v/" in n}
    assert len(kept) == 2 and not man["withheld"]
    assert all(hashlib.sha256(d).hexdigest()[:10] == n for n, d in kept.items())


def test_a_restore_never_replaces_a_whole_kept_version(home):
    """An older archive made without passwords holds kept versions with the login cut out: the whole one here stays."""
    idx = BM.fh_load()
    v = BM._fh_store(idx, "/etc/fstab", b"//n/x /m cifs password=abc 0 0\n", "before", "x")
    BM.fh_save(idx)
    f = {"cat": "history", "path": f"~/.config/backupmanager/file-history/v/{v['stored']}", "member": "m", "mode": 0o600, "root": False}
    man = {"home": str(home), "files": [f]}
    assert BM.plan_config_restore(man, {"m": b"//n/x /m cifs password= 0 0\n"})[0]["status"] == "same"
    (BM.FH_DIR_DEFAULT / "v" / v["stored"]).write_bytes(b"damaged")
    assert BM.plan_config_restore(man, {"m": b"//n/x /m cifs password= 0 0\n"})[0]["status"] == "changed"


def test_a_copies_folder_of_yours_brings_only_its_own_files(home, tmp_path, monkeypatch):
    """Photos in the copies folder, and the config backups saved there, were in every config backup: twice the size each run."""
    mine = home / "Backups"
    monkeypatch.setattr(BM, "FH_SETTINGS", {"dir": str(mine)})
    idx = BM.fh_load()
    v = BM._fh_store(idx, str(home / ".bashrc"), b"x\n", "before", "x")
    o = BM._fh_store(idx, "crontab:user", b"0 1 * * * y\n", "original", "x", only=True)
    BM.fh_save(idx)
    for n in ("photo.jpg", "v/photo.jpg", "backupmanager-config-x.tar.gz", "sub/index.json"):
        put(mine / n, "mine")
    taken = {e["path"] for e in BM.collect_config_files({}) if e["path"].startswith(str(mine))}
    assert taken == {str(mine / "index.json"), str(mine / "v" / v["stored"]), str(mine / "originals" / "v" / o["stored"])}


def test_restore_under_another_name_keeps_the_versions(home):
    """The list of kept versions follows the new user name: it named the old home, and the rclone.conf versions were deleted."""
    old_home = "/home/alexold"
    data = b"[nas]\ntype = sftp\n"
    vid = f"20260101-101010-{hashlib.sha256(data).hexdigest()[:10]}"
    rec = {"id": vid, "path": f"{old_home}/.config/rclone/rclone.conf", "when": time.time(), "why": "x", "sha": "x", "size": 1, "mode": 0o600,
           "kind": "before", "stored": vid}
    index = json.dumps({"files": {f"{old_home}/.bashrc": {"first": 1, "beside": f"{old_home}/.bashrc.old-1"}}, "versions": [rec]}).encode()
    base = "~/.config/backupmanager/file-history/"
    man = {"home": old_home, "files": [
        {"cat": "history", "path": base + "index.json", "member": "i", "mode": 0o600, "root": False},
        {"cat": "rclone", "path": base + f"v/{vid}", "member": "v", "mode": 0o600, "root": False}]}
    rep = BM.apply_config_restore(BM.plan_config_restore(man, {"i": index, "v": data}), {"history", "rclone"}, True, False)
    assert len(rep["written"]) == 2 and not rep["failed"]
    idx = BM.fh_load()
    assert [v["path"] for v in idx["versions"]] == [str(home / ".config/rclone/rclone.conf")]
    assert list(idx["files"]) == [str(home / ".bashrc")] and idx["files"][str(home / ".bashrc")]["beside"].startswith(str(home))
    assert (BM.FH_DIR_DEFAULT / "v" / vid).read_bytes() == data


def test_files_changed_together_go_back_to_one_version_each(home):
    """Two versions of each file within two minutes: the nearest one of the other file goes back, not the newest."""
    a, b = home / "a.conf", home / "b.conf"
    idx, t = BM.fh_load(), time.time()
    for i, when in enumerate((t - 60, t - 20)):
        for f, off in ((a, 0), (b, 1)):
            v = BM._fh_store(idx, str(f), f"{f.name} v{i + 1}\n".encode(), "before", "x")
            v["when"] = when + off
    idx["versions"].append({"id": "n", "path": str(home / "c"), "when": t - 60, "why": "", "sha": "", "size": 0, "kind": "before", "stored": None})
    BM.fh_save(idx)
    for when, want in ((t - 60, b"b.conf v1\n"), (t - 20, b"b.conf v2\n")):
        got = BM.fh_impact({}, str(a), b"now\n", b"x\n", when)["together"]
        assert [BM.fh_version_data(v) for v in got] == [want]


ENGINES = ("restic", "borg", "kopia", "tar")


@pytest.mark.parametrize("kind", ENGINES)
def test_rename_keeps_what_you_edited(home, monkeypatch, kind):
    """A script and a timer edited by hand are kept as a copy and named; "always keep mine" doesn't stay on a file that's gone."""
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
    job = {"name": "web", "engine": kind, "repo": str(home / "r"), "source": str(home), "sources": [str(home)],
           "password_file": str(home / "pw"), "keep_daily": 7, "schedule": "daily"}
    st = {**json.loads(json.dumps(BM.DEFAULT_STATE)), ("restic_jobs" if kind == "restic" else "backup_jobs"): [job]}
    make = BM.generate_restic_backup_files if kind == "restic" else BM.generate_engine_backup_files
    make(job, st)
    script = BM.backup_script_path(kind, "web")
    timer = BM.SYSTEMD_USER_DIR / f"{BM.job_stem(kind, job)}.timer"
    script.write_text(script.read_text() + "# MY SCRIPT\n")
    timer.write_text(timer.read_text() + "# MY TIMER\n")
    db = BM._gen_db()
    db["pinned"][str(script)] = True
    BM._gen_save(db)
    notes = "\n".join(BM.rename_backup_job(st, kind, job, "site"))
    for f, mark in ((script, "# MY SCRIPT"), (timer, "# MY TIMER")):
        copies = list(f.parent.glob(f"{f.name}.hand-edited-*"))
        assert not f.exists() and [mark in c.read_text() for c in copies] == [True] and str(copies[0]) in notes
    assert "always keep mine" in notes
    db = BM._gen_db()
    assert str(script) not in db["hashes"] and str(script) not in db["pinned"]


def test_rename_changes_nothing_when_the_copy_cant_be_made(home, monkeypatch):
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
    pw = put(BM.CONFIG_DIR / "restic-secrets" / "web.pass", "x\n")
    job = {"name": "web", "repo": str(home / "r"), "source": str(home), "sources": [str(home)], "password_file": str(pw),
           "keep_daily": 7, "schedule": "daily"}
    st = {**json.loads(json.dumps(BM.DEFAULT_STATE)), "restic_jobs": [job]}
    BM.generate_restic_backup_files(job, st)
    script = BM.backup_script_path("restic", "web")
    script.write_text(script.read_text() + "# MINE\n")

    def full(*_a):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(BM, "_save_hand_edit", full)
    with pytest.raises(OSError):
        BM.rename_backup_job(st, "restic", job, "site")
    assert job["name"] == "web" and "# MINE" in script.read_text() and pw.exists() and not pw.with_name("site.pass").exists()


def test_a_sync_set_up_another_way_keeps_what_you_edited(home, monkeypatch):
    """Its script goes to root's folder, or its timer is taken down (another trigger, a pause): the edited ones are kept."""
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
    job = {"id": "docs", "label": "docs", "source": "/a", "dest": "/b", "mode": "oneway", "trigger": "cron-user", "scheduler": "timer",
           "script_path": str(BM.SCRIPTS_DIR / "rclone-sync-docs.sh")}
    svc, tmr = BM.sync_timer_paths(job)
    files = [Path(job["script_path"]), svc, tmr]
    for f in files:
        put(f, "made\n")
    BM.gen_record([str(f) for f in files])
    for f in (files[0], tmr):
        f.write_text("made\n# MINE\n")
    notes = "\n".join(BM.teardown_sync_job(job, keep_trigger="manual", keep_script=BM.ROOT_LIB_DIR / "rclone-sync-docs.sh"))
    assert not any(f.exists() for f in files)
    for f in (files[0], tmr):
        copy = next(f.parent.glob(f"{f.name}.hand-edited-*"))
        assert "# MINE" in copy.read_text() and str(copy) in notes
    assert not list(svc.parent.glob(f"{svc.name}.hand-edited-*"))


def test_the_copy_of_the_archives_is_said_only_once_its_there(bm, monkeypatch):
    """🛡 Also Back Up / Sync the Archives: the sync asks its own questions first. Cancelled: nothing is said, nothing linked.
    Answered: it's linked by its id and said when it's set up — or that it couldn't be."""
    cfg = {"name": "nightly", "dests": [{"source": bm.LOCAL_SOURCE, "folder": "/srv/cfg"}], "schedule": "*-*-* 03:00:00"}
    app = bm.BackupManagerApp.__new__(bm.BackupManagerApp)
    said, asked, worked, forms = [], [], [], []
    app.state = {**json.loads(json.dumps(bm.DEFAULT_STATE)), "cfgbak_jobs": [cfg]}
    app.remotes_list = [{"name": "drive", "type": "drive"}]
    for name, fn in {"_cfgbak_covered_by": lambda f: [], "_result": lambda *a, **k: said.append(a),
                     "push_screen": lambda screen, then=None: forms.append(then), "require_dep_ids": lambda *a, **k: True,
                     "_crypt_ask_new_sync": lambda res, plain: asked.append(res), "set_status": lambda *a: None,
                     "set_timer": lambda *a, **k: None, "_root_rclone_first": lambda jobs, go, no: go(),
                     "_sync_save_worker": lambda job, old, marker, note: worked.append(job), "refresh_all": lambda: None,
                     "_check_sync_markers": lambda: None, "_job_markers": lambda *a, **k: None}.items():
        monkeypatch.setattr(app, name, fn, raising=False)
    monkeypatch.setattr(bm, "plain_cloud_remote", lambda d: "drive")
    monkeypatch.setattr(bm, "save_state", lambda st: None)
    app._cfgbak_protect(cfg, True)
    forms[0]({"how": "sync", "remote": "drive", "rpath": "cfg", "when": "0 4 * * *"})
    assert len(asked) == 1 and not said and not app.state["syncs"] and "linked_syncs" not in cfg       # (left there: cancelled)
    app._save_sync_job({**asked[0], "_crypt_asked": ["drive"], "_gap_ok": True, "_cmp_ok": True, "_unsafe_ok": True, "_previewed": True,
                        "_shared_ok": True}, None)
    job, = app.state["syncs"]
    assert worked == [job] and not said and not [k for k in job if k.startswith("_")]
    app.log_streaming = False
    app._sync_saved(job, False, "no room", [], "", False, True)
    assert cfg["linked_syncs"] == [job["id"]] and said[0][1] is False and "no room" in said[0][2]


STEPS = [f"PGPASSWORD='{SECRET} two' pg_dump db", f"mysqldump -uroot -p'{SECRET} x' db; redis-cli -a {SECRET} save",
         f"""sh -c 'curl -d "{{\\"token\\":\\"{SECRET}\\"}}" https://h/x?key={SECRET}'""", f"DB_PASS={SECRET} /srv/dump.sh db",
         f"curl https://api.telegram.org/bot12:{SECRET}/sendMessage; curl https://kuma.lan/api/push/{SECRET}", f"smbclient -U me%{SECRET} //n/x",
         f"7z a -p{SECRET} x; mongodump -p {SECRET} --db x", f'X_PASS="a\\"{SECRET}" y', f"sh -c 'TOKEN='\\''a {SECRET}'\\'' y'"]


def test_a_job_with_passwords_in_its_steps(home, tmp_path, monkeypatch):
    """The scripts carry each step in quotes: a password in quotes itself got through there, and "NAME=" was all that was left of some
    steps (which then "went well" with nothing dumped). What's left is a script bash can read, with every command still in it."""
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
    steps = [{"type": "command", "command": c} for c in STEPS]
    job = {"name": "web", "repo": "/srv/r", "source": "/srv/d", "sources": ["/srv/d"], "password_file": "/srv/pw", "keep_daily": 7,
           "schedule": "daily", "pre_steps": steps}
    plan = {"name": "p", "plan_id": "p", "uri": f"rest:https://me:{SECRET}@nas/x", "paths": ["/srv"], "env": {"B2_ACCOUNT_KEY": SECRET},
            "pre_steps": steps, "merged_plans": [{"name": "q", "uri": f"rest:https://me:{SECRET}@nas/y"}]}
    st = {**json.loads(json.dumps(BM.DEFAULT_STATE)), "restic_jobs": [job], "backrest_jobs": [plan]}
    put(BM.STATE_FILE, json.dumps(st))
    put(BM.HOOKS_DIR / "web.sh", BM.pre_hook_script(steps, "docker"))
    got, man, _s = archive(st, OPEN, tmp_path)
    assert not [n for n, d in got.items() if holds_secret(d)] and not man["withheld"]
    out = next(d for n, d in got.items() if n.endswith("/hooks/web.sh")).decode()
    put(tmp_path / "x.sh", out)
    r = subprocess.run(["bash", "-n", str(tmp_path / "x.sh")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    for word in ("pg_dump db", "save", "/srv/dump.sh db", "//n/x", "--db x"):
        assert any(ln.startswith("BM_STEP=") and word in ln for ln in out.splitlines()), word      # (what runs, not what's said of it)
    # back on this computer every step has its password again, a plan's too
    new = json.loads(next(d for n, d in got.items() if n.endswith("/state.json")))
    assert BM.cfgbak_keep_secrets(new, json.loads(json.dumps(st))) == st


def test_cleaned_once_is_clean():
    """Cleaned text cleaned again stays as it is: the word after a blanked password was taken for the password the next time."""
    for c in [*STEPS, *(f"bash -c {shlex.quote(c)}" for c in STEPS), *(f"sh -c {shlex.quote('bash -c ' + shlex.quote(c))}" for c in STEPS)]:
        once = BM._no_password_login(c)
        assert SECRET not in once and BM._no_password_login(once) == once, c
        assert subprocess.run(["bash", "-n", "-c", once], capture_output=True).returncode == 0, once


def test_logins_a_storage_just_calls_key(home):
    """B2's login is named "key", in rclone's and Kopia's files alike; an rclone.conf of another user name is still one."""
    for name in ("/home/alexold/.config/rclone/rclone.conf", "/home/alexold/mine.conf"):
        assert BM.cfgbak_gate(name, f"[b]\ntype = b2\naccount = 1\nkey = {SECRET}\n".encode(), "history", True)[0] is None
    conf = str(BM.CONFIG_DIR / "kopia" / "web.config")

    def kopia(**c):
        return BM.cfgbak_gate(conf, json.dumps({"storage": {"type": "x", "config": c}, "caching": {"maxCacheSize": 5}}).encode(), "kopia")[0]
    assert kopia(bucketName="b", keyID="1", key=SECRET) is None and kopia(remotePath="n:x", embeddedConfig=f"[n]\npass = {SECRET}") is None
    assert kopia(path="/srv/r", fileMode=384, dirMode=448, dirShards=None) and kopia(host="nas", port=22, username="me", keyfile="/k")


def test_a_plugin_is_held_back_for_a_login_not_for_code(home):
    """password=pw in a plugin is code: it was left out of the backup; API_TOKEN = "…", a real one, went along."""
    p = str(BM.CONFIG_DIR / "plugins" / "mine.py")
    fine = b"def f(password=None):\n    run(password=password, token=cfg.token)\n    TOKEN = load()\n"
    assert BM.cfgbak_gate(p, fine, "app") == (fine, "")
    for bad in (f"API_TOKEN = '{SECRET}'", f"d = {{'password': \"{SECRET}\"}}", f"token: str = '{SECRET}'", f"run('PGPASSWORD={SECRET} pg_dump')",
                f"get('https://me:{SECRET}@nas/')"):
        assert BM.cfgbak_gate(p, bad.encode(), "app")[0] is None, bad


def test_a_copies_folder_that_cant_be_opened(home, tmp_path, monkeypatch):
    """The copies folder is there but can't be read: the config backup still goes on (it ended with an error)."""
    put(BM.STATE_FILE, "{}")
    real = Path.exists

    def exists(self, *a, **k):
        if str(self).startswith(str(tmp_path / "shut")):
            raise PermissionError(13, "Permission denied")
        return real(self, *a, **k)
    (tmp_path / "shut").mkdir()
    monkeypatch.setattr(BM, "FH_SETTINGS", {"dir": str(tmp_path / "shut")})
    monkeypatch.setattr(Path, "exists", exists)
    got, _m, _s = archive({}, {"app", "history"}, tmp_path)
    assert any(n.endswith("/state.json") for n in got)


def test_back_to_cron_keeps_an_edited_timer(home, monkeypatch):
    """A new schedule no timer can have takes the timer away with the same trigger: an edited one is kept then too."""
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
    job = {"id": "docs", "label": "docs", "source": "/a", "dest": "/b", "mode": "oneway", "trigger": "cron-user", "scheduler": "timer",
           "script_path": str(BM.SCRIPTS_DIR / "rclone-sync-docs.sh")}
    _svc, tmr = BM.sync_timer_paths(job)
    put(tmr, "made\n").chmod(0o600)
    BM.gen_record([str(tmr)])
    tmr.write_text("made\n# MINE\n")
    BM.teardown_sync_job(job, keep_trigger="cron-user", keep_script=Path(job["script_path"]))
    copy, = tmr.parent.glob(f"{tmr.name}.hand-edited-*")
    assert not tmr.exists() and "# MINE" in copy.read_text() and copy.stat().st_mode & 0o777 == 0o600


def test_a_command_that_reads_the_password_stays():
    """"--password-command=cat /p" was cut to "--password-command= /p"; one that holds the password itself still goes."""
    for ok in ("--password-command=cat /p", "RESTIC_PASSWORD_COMMAND='cat /srv/pw'", "BORG_PASSCOMMAND=\"pass show borg\"",
               "rclone lsd x: --password-command 'cat /p' --fast-list"):
        assert BM._no_password_login(ok) == ok
    for bad in (f"--password-command=echo {SECRET}", f"RESTIC_PASSWORD_COMMAND='echo {SECRET}' restic snapshots",
                f"BORG_PASSCOMMAND=\"echo '{SECRET}'\" borg list"):
        out = BM._no_password_login(bad)
        assert not holds_secret(out.encode()) and out == BM._no_password_login(out), out
    assert "restic snapshots" in BM._no_password_login(f"RESTIC_PASSWORD_COMMAND='echo {SECRET}' restic snapshots")
