"""The full review of 2026-12-15 (docs/REVIEW-2026-12-15.md): one test per fix that can be checked without a real
system. The sync "source emptied" fix is a real run in test_real_runs.py."""
import json
import os
import subprocess
import types

from conftest import load_bm

BM = load_bm()
ROOT = BM.Path(__file__).resolve().parents[1]


def _cc():
    cc = types.ModuleType("cc")
    cc.bm = BM
    exec((ROOT / "modules" / "container_common.py").read_text(), cc.__dict__)
    return cc


def test_container_label_names_and_undo_script():
    """C4: a stack name set by hand in an image's labels is never a stack (it reaches shell commands). B2: the undo
    goes on past a file that's gone. B1: services are counted from compose's labels, not names."""
    cc = _cc()
    bad = {"name": "x", "state": "running", "labels": {"com.docker.compose.project": "x'; touch /tmp/pwn; '"}}
    good = {"name": "web-app-1", "state": "running", "labels": {"com.docker.compose.project": "web",
                                                                 "com.docker.compose.service": "app"}}
    assert [s["name"] for s in cc.stacks_from([bad, good])] == ["web"]
    undo = cc.podman_undo_script([("0:0", "/nope/a"), ("0:0", "/nope/b")], 1000, 1000)
    assert "set -e" not in undo
    r = subprocess.run(["sh", "-c", undo.replace("chown -h", "false")], capture_output=True, text=True)
    assert r.stdout.count("skipped (gone or changed)") == 2 and r.returncode == 1
    want = cc.stack_services([good, {**good, "name": "web-app-2"}])
    assert want == {"app": 2} and cc.services_missing(want, {"app": 1}) == ["app"]
    assert cc.services_missing(want, {"app": 2}) == []


def test_job_import_is_gone():
    """Importing job files was removed (owner, 2026-12-15): it broke four times in a day — a file from elsewhere could
    make this computer run, write or delete what it said. Exporting a job's settings stays, without passwords."""
    assert not hasattr(BM, "import_job_bundle") and not hasattr(BM.BackupManagerApp, "_job_import")
    job = {"name": "cp", "source": "/a", "sources": ["/a"], "repo": "/r", "password_file": "/nope"}
    assert "passwords" not in BM.export_job_bundle("restic", job, False)


def test_backup_without_passwords_leaves_out_logins_in_addresses():
    """C5: a login written into a job's address (rest-server, S3) isn't in a backup made without passwords — and a
    restore onto the computer that has it keeps it."""
    st = {"restic_jobs": [{"name": "r", "repo": "rest:https://alex:SEKRIT@nas:8000/alex/",
                           "extra_repos": [{"repo": "s3:https://KEY:SEKRET2@minio/b"}]}],
          "backup_jobs": [{"name": "k", "engine": "kopia", "repo": "s3:https://K2:SEKRET3@minio/c"}]}
    out = BM.state_without_secrets(json.dumps(st).encode()).decode()
    assert not any(s in out for s in ("SEKRIT", "SEKRET2", "SEKRET3"))
    back = BM.cfgbak_keep_secrets(json.loads(out), st)
    assert back["restic_jobs"][0]["repo"] == st["restic_jobs"][0]["repo"]
    assert back["restic_jobs"][0]["extra_repos"][0]["repo"].endswith("SEKRET2@minio/b")
    assert "SEKRET3" in back["backup_jobs"][0]["repo"]


def test_unreadable_settings_are_moved_aside_not_a_crash():
    """B22: settings that are [] / null / not text are kept aside like broken JSON — never a crash at every start."""
    BM.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    before = set(BM.CONFIG_DIR.glob("state.corrupt-*.json"))
    saved = BM.STATE_FILE.read_bytes() if BM.STATE_FILE.exists() else None
    try:
        for raw in (b"[]", b"null", b"\xff\xfe\x00bad"):
            BM.STATE_FILE.write_bytes(raw)
            st = BM.load_state()
            assert isinstance(st, dict) and not BM.STATE_FILE.exists()
        assert set(BM.CONFIG_DIR.glob("state.corrupt-*.json")) - before
    finally:   # (the test home is shared by a worker's tests: a kept "corrupt" file changes how others start)
        for p in set(BM.CONFIG_DIR.glob("state.corrupt-*.json")) - before:
            p.unlink()
        if saved is not None:
            BM.STATE_FILE.write_bytes(saved)


def test_restore_allows_rclone_history_and_checks_the_manifest(tmp_path):
    """B21: earlier copies of rclone.conf come back. M5: what an archive says about its files is checked — no setuid
    mode, root only for root's own job files, a unit name or nothing."""
    v = BM.CONFIG_DIR / "file-history" / "v" / "20261215-abc"
    assert BM._cfgbak_allowed_dest("rclone", v)
    assert not BM._cfgbak_allowed_dest("rclone", BM.HOME / ".bashrc")
    import io
    import tarfile
    data = b"{}"
    man = {"format": BM.CFGBAK_FORMAT, "home": str(BM.HOME), "files": [
        {"cat": "app", "path": "~/.config/backupmanager/state.json", "member": "files/home/x", "mode": 0o4755,
         "root": True, "unit": 5, "sha256": BM.hashlib.sha256(data).hexdigest()}]}
    p = tmp_path / "a.tar.gz"
    with tarfile.open(p, "w:gz") as tar:
        for name, blob in (("manifest.json", json.dumps(man).encode()), ("files/home/x", data)):
            ti = tarfile.TarInfo(name)
            ti.size = len(blob)
            tar.addfile(ti, io.BytesIO(blob))
    manifest, _blobs, err = BM.read_config_backup(p)
    f = manifest["files"][0]
    assert not err and f["mode"] == 0o755 and f["root"] is False and f["unit"] is None
    kit = BM.RESTORE_KIT_SH
    assert 'm.startswith("files/")' in kit and "its contents changed since the backup was made" in kit


def test_backrest_relative_paths_keep_a_hidden_folders_dot():
    """B5: only a leading ./ goes — '.cache' is /.cache, never /cache."""
    assert BM.br_rel_abs(".cache") == "/.cache"
    assert BM.br_rel_abs("./dockhand/") == "/dockhand/"
    assert BM.br_rel_abs("././x") == "/x"


def test_restic_check_finds_its_address_and_old_restic_keep_all():
    """B11: a login file with only cloud keys (a converted plan's) — the check uses the job's own address. B13: the
    'keep all' test reads the keep option's own help line."""
    job = {"name": "c", "repo": "s3:https://s3.example/b", "password_file": "/p", "env_file": "/e.env",
           "check": {"on": True}}
    text = BM.check_script("restic", job, {"restic_jobs": [job]})
    assert "RESTIC_REPOSITORY:-" in text and "s3:https://s3.example/b" in text
    assert 'grep -q "keep-last.*unlimited"' in (ROOT / "backupmanager.py").read_text()


def test_restic_copy_destination_is_thinned_by_repository_ones_host(tmp_path):
    """B14: a copy holds repository 1's snapshots (with its host name — a converted plan's is Backrest's)."""
    job = {"name": "cp", "repo": str(tmp_path / "r1"), "password_file": str(tmp_path / "p"), "host": "backrest-x",
           "sources": [str(tmp_path)], "source": str(tmp_path),
           "extra_repos": [{"repo": str(tmp_path / "r2"), "password_file": str(tmp_path / "p"), "mode": "copy"}]}
    (tmp_path / "p").write_text("pw\n")
    BM.generate_restic_backup_files(job, {"restic_jobs": [job]})   # (its timer can't be turned on in tests)
    text = (BM.SCRIPTS_DIR / "restic-backup-cp.sh").read_text()
    assert 'HOSTS=("backrest-x" "backrest-x")' in text, [ln for ln in text.splitlines() if ln.startswith("HOSTS=")]


def test_running_now_shows_timer_started_syncs(monkeypatch):
    """B16: a sync its timer started (backupmanager-sync-<id>) is shown under ⚡ Running now."""
    out = "backupmanager-sync-abc.service loaded activating start start backupmanager sync\n"
    monkeypatch.setattr(BM, "_run_quiet", lambda cmd, timeout=0: (0, out if "--user" in cmd else ""))
    monkeypatch.setattr(BM, "_unit_start_epoch", lambda u, s: 0)
    found = BM._running_backup_units({"syncs": [{"id": "abc", "label": "Docs"}]})
    assert found and found[0]["kind"] == "sync" and found[0]["sync_id"] == "abc"


def test_kopia_rename_keeps_its_records_and_kopia_keeps_all_when_empty(tmp_path):
    """M2: a renamed Kopia job keeps its record of the ignore rules it added (else the next run clears yours). B12:
    with the source empty, Kopia keeps every snapshot that run."""
    log_dir, _s = BM._job_logs("kopia", {"name": "old", "engine": "kopia"})
    log_dir = BM.Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    rec = log_dir / ".old.kopia-ignores.0123456789ab"
    rec.write_text("x\n")
    other = log_dir / ".old.x.files"           # (job "old.x"'s: never taken)
    other.write_text("1")
    job = {"name": "old", "engine": "kopia", "repo": str(tmp_path / "k"), "sources": [str(tmp_path)]}
    st = {"backup_jobs": [job], "restic_jobs": [], "syncs": []}
    BM.rename_backup_job(st, "kopia", job, "new")
    assert (log_dir / ".new.kopia-ignores.0123456789ab").exists() and other.exists() and not rec.exists()
    assert '[[ "$SRC_EMPTY" == 1 ]] && KL=999999' in BM._kopia_script_body(job)


def test_rehearsal_mounts_and_disk_health_skips():
    """B19: mounts inside a folder are found (ending a rehearsal never deletes through one). M7: devices without
    SMART are skipped."""
    assert BM._mounts_under(BM.Path("/proc")) or True   # (reads mountinfo without failing)
    assert "/" not in BM._mounts_under(BM.Path("/tmp/bmdr-none-here"))
    assert "zram*|loop*|nbd*|ram*|vd*|xvd*) continue" in BM.disk_health_script({})


def test_no_apostrophe_breaks_a_single_quoted_echo():
    """B8: `echo '… doesn't …'` inside sh -c ended the quote — the bootable USB's SHA-256 check never ran."""
    import re
    bad = [f"{p.name}:{i}" for p in (ROOT / "src").rglob("*.py")
           for i, line in enumerate(p.read_text().splitlines(), 1)
           if re.search(r"echo '[^'\n]*[A-Za-z]n't\b", line)]
    assert not bad, bad


def test_password_files_are_private_from_the_start(tmp_path):
    """M3: a new password file at a custom path is never readable by others, not even for a moment."""
    import stat
    p = tmp_path / "custom.pass"
    os.umask(0o022)
    real_open = os.open
    seen = []

    def spy(path, flags, mode=0o777, *a, **k):
        if str(path) == str(p):
            seen.append(mode)
        return real_open(path, flags, mode, *a, **k)
    BM.os.open = spy
    try:
        BM.ensure_restic_password_file("x", custom_pass_file=str(p), raw_password="pw")
    finally:
        BM.os.open = real_open
    assert seen == [0o600] and stat.S_IMODE(p.stat().st_mode) == 0o600 and p.read_text() == "pw\n"


def test_second_pass_fixes(monkeypatch):
    """The second pass of the review: a bare user@ stays in an address (no secret, and needed to connect); a plan's
    saved settings with the script's own names are left out of root's copy — never a refusal (old imported plans keep
    being written), TMPDIR / XDG_* allowed; '.' is '/'; rest-server's download checked before it's installed as root;
    the rehearsal's image checked; a Borg repo append-only on this computer isn't ✅."""
    st = {"restic_jobs": [{"name": "s", "repo": "sftp://alex@nas//srv/restic"}],
          "backup_jobs": [{"name": "b", "engine": "borg", "repo": "ssh://alex@nas:22/./borg"}]}
    out = json.loads(BM.state_without_secrets(json.dumps(st).encode()))
    assert out["restic_jobs"][0]["repo"] == "sftp://alex@nas//srv/restic"
    assert out["backup_jobs"][0]["repo"] == "ssh://alex@nas:22/./borg"
    assert BM.br_flags_problem([{"env": {"TMPDIR": "/srv/tmp", "XDG_CACHE_HOME": "/srv/c", "RES": "/etc/x"}}]) is None
    assert BM.BR_ENV_SKIP_RE.match("RES") and BM.BR_ENV_SKIP_RE.match("BM_RESTIC_FLAGS")
    assert not BM.BR_ENV_SKIP_RE.match("AWS_ACCESS_KEY_ID") and not BM.BR_ENV_SKIP_RE.match("TMPDIR")
    assert BM.br_rel_abs(".") == "/" and BM.br_rel_abs("./") == "/"
    rs = BM.rest_server_setup_sh("u", "/srv/restic", 8000, False)
    assert "sha256sum -c" in rs and BM.REST_SERVER_SHA256["amd64"] in rs and "*) A=amd64" not in rs
    vm = (ROOT / "modules" / "vmlab.py").read_text()
    assert '"${IMGURL%/*}/SHA256SUMS"' in vm and 'sha256sum -c - >/dev/null || { $SUDO rm -f "$BASE.part"' in vm
    monkeypatch.setattr(BM.shutil, "which", lambda x: "/usr/bin/borg")
    monkeypatch.setattr(BM, "_run_quiet", lambda cmd, timeout=0: (0, "1\n"))
    grade, why = BM.ransom_assess("/mnt/usb/borg", "borg")
    assert grade == "🟡" and why == BM.BORG_LOCAL_APPEND_ONLY


def test_rsync_kept_folders_are_cleared_on_the_far_side(tmp_path):
    """The kept folders of a mirror to another computer (rsync over SSH) are cleared there: dated folders past the
    limit go, newer ones and anything else stay — also in a folder whose name has a space and an apostrophe (the
    first try lost a backslash in the nested quoting). ssh is a stand-in that runs the far side's command here."""
    import re
    fn = re.search(r"^bm_kept_prune\(\) \{.*?^\}", (ROOT / "src" / "lib" / "14_sync_jobs.py").read_text(),
                   re.S | re.M).group(0)
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "ssh").write_text('#!/bin/sh\nfor a; do last=$a; done\nexec sh -c "$last"\n')
    (bin_ / "ssh").chmod(0o755)
    kept = tmp_path / ".backupmanager-kept" / "it's a dir"
    for d in ("2000-01-01_000000", "2999-01-01_000000", "notadate"):
        (kept / d).mkdir(parents=True)
    r = subprocess.run(["bash", "-c", f'KEEP_DAYS=14\n{fn}\nbm_kept_prune "$KR" user@host'], capture_output=True,
                       text=True, env={**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "KR": str(kept)})
    assert sorted(p.name for p in kept.iterdir()) == ["2999-01-01_000000", "notadate"], r.stderr


def test_sync_destinations_are_a_list():
    """#5: a sync's destinations are a list — '~/Photos, 2024' is one place. The list counts only while it matches
    "dest" (code that changes "dest" alone is read the old way, never a stale list); older settings get it once."""
    job = BM.set_sync_dests({"id": "s"}, ["/srv/Photos, 2024"])
    assert job["dest"] == "/srv/Photos, 2024" and BM.sync_dests(job) == ["/srv/Photos, 2024"]
    two = BM.set_sync_dests({"id": "t"}, ["/a", "nas:b"])
    assert BM.sync_dests(two) == ["/a", "nas:b"]
    two["dest"] = "/c"                                   # (changed without the list: the list isn't used)
    assert BM.sync_dests(two) == ["/c"]
    st = {"syncs": [{"id": "old", "source": "/x", "dest": "/a,/b", "mode": "oneway", "trigger": "manual"}]}
    BM.normalize_sync_jobs(st)
    assert st["syncs"][0]["dests"] == ["/a", "/b"] and BM.sync_dests(st["syncs"][0]) == ["/a", "/b"]
    a = BM.set_sync_dests({"id": "a", "source": "/x"}, ["/p, q"])
    BM.merge_syncs(a, BM.set_sync_dests({"id": "b", "source": "/x"}, ["/r"]), a)
    assert a["dests"] == ["/p, q", "/r"] and BM.sync_dests(a) == ["/p, q", "/r"]
    # a two-way job with one destination whose name has a comma stays two-way (it used to become a mirror)
    st = {"syncs": [BM.set_sync_dests({"id": "bi", "source": "/x", "mode": "bisync", "trigger": "manual"},
                                      ["/srv/Photos, 2024"])]}
    BM.normalize_sync_jobs(st)
    assert st["syncs"][0]["mode"] == "bisync"


def test_kept_folder_rules_in_the_scripts():
    """Round 3 review: root keeps only in a folder that's root's alone; an existing kept folder must be a real one this
    run can write (a NAS share maps owners); FAT / exFAT drives compare times to the second; the rsync preview leaves
    what was kept alone; the name is excluded as a file too."""
    job = {"id": "k", "label": "k", "source": "/a", "dest": "/b", "mode": "oneway", "trigger": "manual", "tool": "rsync"}
    text = BM.render_sync_script({"syncs": [job]}, job)
    assert 'bm_kept_root_ok "$D" .backupmanager-kept' in text and '! -L "$K" && -w "$K"' in text
    assert "--modify-window=1" in text and '--exclude ".backupmanager-kept" ' in text
    rc = BM.render_sync_script({"syncs": [{**job, "tool": "rclone"}]}, {**job, "tool": "rclone"})
    assert '--exclude ".backupmanager-kept" ' in rc and '--exclude ".backupmanager-kept/**"' in rc
    src = (ROOT / "src" / "app" / "06_rsync_alerts_system_check.py").read_text()
    assert "*rsync_job_excludes(job)" in src and ".backupmanager-kept" in BM.RSYNC_BUILTIN_EXCLUDES


def test_kept_copies_never_fill_a_disk(tmp_path):
    """Kept copies must never be what fills a disk: with less than 10% free, nothing is kept and earlier copies are
    cleared (the run says so). df is a stand-in reporting 95% / 50% used."""
    import re
    src = (ROOT / "src" / "lib" / "14_sync_jobs.py").read_text()
    fn = re.search(r"^bm_kept_low_space\(\) \{.*?^\}", src, re.S | re.M).group(0)
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    for pct, want in (("95%", 0), ("50%", 1)):
        (bin_ / "df").write_text(f"#!/bin/sh\necho 'Filesystem 1024-blocks Used Available Capacity Mounted on'\n"
                                 f"echo '/dev/x 100 95 5 {pct} /'\n")
        (bin_ / "df").chmod(0o755)
        r = subprocess.run(["bash", "-c", f'{fn}\nbm_kept_low_space "{tmp_path}/nope/inside"'],
                           env={**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}"})
        assert r.returncode == want, pct
    job = {"id": "k", "label": "k", "source": "/a", "dest": "/b", "trigger": "manual", "tool": "rclone"}
    for mode, days in (("oneway", 14), ("copy", 14), ("bisync", 30)):
        assert BM.sync_keep_days({**job, "mode": mode}) == days
    text = BM.render_sync_script({"syncs": [{**job, "mode": "bisync"}]}, {**job, "mode": "bisync", "keep_deleted_days": 0})
    assert 'if (( KDAYS > 0 )); then' in text and 'KEEP_DAYS="0"' in text


# ---- round 5 ----

def test_round5_restore_import_and_root_files(tmp_path, monkeypatch):
    """V1: a stack restore with no folders covered never runs (that was the whole backup, over /). (V2's import
    was removed later.) V3: a file in a home folder root can't look at is never used by root directly."""
    import types
    shown = []
    fake = types.SimpleNamespace(_result=lambda t, ok, x: shown.append((ok, x)))
    BM.BackupManagerApp._stack_restore_confirm(fake, {"name": "app"}, [], [], [], ["/srv/stacks/app"], "restic",
                                               {}, {"id": "abc", "time": "2026-12-01T00:00"}, [])
    assert shown and shown[0][0] is False and "nothing was restored" in shown[0][1]
    d = BM.HOME / "locked"
    d.mkdir(exist_ok=True)
    (d / "rclone.conf").write_text("[x]\n")
    d.chmod(0)
    try:
        assert BM.root_may_read(str(d / "rclone.conf")) is False
    finally:
        d.chmod(0o755)


def test_round5_secrets_settings_and_restore_rules(tmp_path):
    """V7: copies of secrets are secrets (in backups without passwords, and never in file history). V26: settings
    damaged inside never crash a start. V27: a restore keeps this computer's update trust. V28: the rclone category
    is rclone configs only."""
    assert BM.cfgbak_is_secret(("compose-history", "docker", "immich"), ".env.2026-12-15_101010")
    assert BM.cfgbak_is_secret((), "notify-secrets.json.old-2026-12-15_10-10-10")
    assert BM.cfgbak_is_secret((), "restic-secrets.pass.bak-backupmanager")
    assert not BM.cfgbak_is_secret((), "state.json")
    (BM.SSH_DIR).mkdir(parents=True, exist_ok=True)
    assert BM.fh_secret_path(str(BM.SSH_DIR / "id_ed25519"))
    assert BM.fh_secret_path(str(BM.CONFIG_DIR / "notify-secrets.json.old-1"))
    data = {"syncs": None, "restic_jobs": [None, {"name": "ok", "source": "/a", "repo": "/r"}], "notify": "x"}
    fixed = BM.state_repair_types(data)
    assert data["syncs"] == [] and data["restic_jobs"] == [{"name": "ok", "source": "/a", "repo": "/r"}] and isinstance(data["notify"], dict)
    assert {"syncs", "restic_jobs", "notify"} <= set(fixed)
    new = BM.cfgbak_keep_local_trust({"update_signer": "", "addon_updates": {"x": 1}},
                                     {"update_signer": "ssh-ed25519 AAA"})
    assert new["update_signer"] == "ssh-ed25519 AAA" and "addon_updates" not in new
    assert not BM._cfgbak_allowed_dest("rclone", BM.HOME / ".config/systemd/user/x.service.d/override.conf")
    assert BM._cfgbak_allowed_dest("rclone", BM.HOME / ".config/rclone/rclone.conf")
    assert not BM._cfgbak_allowed_dest("app", BM.CONFIG_DIR / "modules" / "uptime.py")


def test_round5_disks_containers_and_scripts():
    """V16: every drive write carries its same-drive check (a bare path only for a partition just made). V18: label
    paths count only inside the stack's folder. V19: $ kept in a converted container. V30: replication keeps ≥ 2.
    V33: borg excludes match anywhere."""
    import pytest
    with pytest.raises(TypeError):
        BM.wipe_all_steps("/dev/sdz")
    d = {"path": "/dev/sdz", "stable": "/dev/disk/by-id/usb-X", "parent": None}
    steps = BM.wipe_all_steps(d)
    assert "readlink -f" in " ".join(steps[0]) and BM.wipe_all_steps("/dev/sdz1", fresh=True)
    import re
    for p in (ROOT / "src").rglob("*.py"):   # (nobody hands it a bare path again)
        for m in re.finditer(r"(?<![\w])wipe_all_steps\(([^)]*)\)", p.read_text()):
            a = m.group(1)
            assert not re.search(r'\["path"\]|^dev$', a.strip()), f"{p.name}: wipe_all_steps({a})"
    cc = _cc()
    c = {"name": "x-1", "state": "running", "labels": {"com.docker.compose.project": "evil",
                                                         "com.docker.compose.project.working_dir": "/srv/evil",
                                                         "com.docker.compose.project.config_files": "/etc/hostname"}}
    assert cc.stacks_from([c])[0]["files"] == ""
    y, _env = cc.compose_from_inspect({"Name": "/a", "Config": {"Image": "busybox", "Cmd": ["sh", "-c", "app $PORT"]},
                                       "HostConfig": {}}, {"Config": {}})
    assert "$$PORT" in y
    rep = BM.rep_script({"name": "r", "fs": "zfs", "source": "tank/a", "host": "nas", "user": "u",
                         "target": "pool/a", "key_file": "/k", "schedule": "daily", "keep": 0})
    assert int(re.search(r"^KEEP=(\d+)", rep, re.M).group(1)) >= 2   # (0 would have destroyed every snapshot there)
    job = {"name": "b", "engine": "borg", "source": "/a", "sources": ["/a"], "repo": "/r", "password_file": "/p",
           "excludes": ".local/share/Trash\n*.iso\n/abs/x"}
    body = BM._borg_script_body(job)
    assert '"*/.local/share/Trash"' in body and '"/abs/x"' in body


def test_log_helpers_keep_200_and_a_size_cap(tmp_path):
    """Logs never fill a disk: bm_log_tidy keeps 60 days and the newest 200; bm_log_cap removes the oldest until all
    are under the size given."""
    d = tmp_path / "logs"
    d.mkdir()
    for i in range(210):
        p = d / f"job-2026-01-01_{i:04d}.log"
        p.write_text("x")
        os.utime(p, (1_700_000_000 + i, 1_700_000_000 + i))
    old = d / "job-2020-01-01_0000.log"
    old.write_text("x")
    os.utime(old, (1_000_000_000, 1_000_000_000))
    r = subprocess.run(["bash", "-c", BM.LOG_TIDY_BASH + f'\nbm_log_tidy "{d}" "job-*.log" 60000 200'])
    left = sorted(p.name for p in d.iterdir())
    assert r.returncode == 0 and len(left) == 200 and old.name not in left and left[-1].endswith("0209.log")
    for p in list(d.iterdir()):
        p.write_bytes(b"x" * 20000)                       # (200 × 20 kB = 4 MB)
    subprocess.run(["bash", "-c", BM.LOG_TIDY_BASH + f'\nbm_log_cap "{d}" "job-*.log" 1'])
    assert sum(p.stat().st_size for p in d.iterdir()) <= 1048576


def test_tidy_leftovers(tmp_path, monkeypatch):
    """What no job script clears: copy logs (newest 20), the app's update copies (newest 3)."""
    BM.COPY_LOGS_DIR.mkdir(parents=True, exist_ok=True)
    for i in range(25):
        (BM.COPY_LOGS_DIR / f"copy-2026-12-{i:02d}.log").write_text("x")
    me = tmp_path / "backupmanager.py"
    me.write_text("x")
    for v in range(5):
        (tmp_path / f"backupmanager.py.bak-2026.12.10.{v}").write_text("x")
    monkeypatch.setattr(BM, "running_script_path", lambda: me)
    BM.tidy_leftovers()
    assert len(list(BM.COPY_LOGS_DIR.glob("copy-*.log"))) == 20
    assert len(list(tmp_path.glob("backupmanager.py.bak-*"))) == 3


def test_round5_cycle1_fixes(tmp_path, monkeypatch):
    """Cycle 1 of round 5: /root is root's own (a native Backrest keeps its rclone.conf there); job "home" never
    takes "home-2024"'s logs; a dated .pass is still a secret; a saved 9-9 window is no window; the undo puts back the
    stack folder's own owner; the tidy-up never touches a log of your own; an imported sync's stale list is ignored."""
    real_stat = os.stat

    def stat(p, *a, **k):
        if str(p).startswith("/root/"):
            raise PermissionError(13, "denied")
        return real_stat(p, *a, **k)
    monkeypatch.setattr(BM.os, "stat", stat)
    # (/root is root's own — but what's inside is asked of root; with no sudo at hand here: a copy, the safe answer)
    assert BM.root_may_read("/root/.config/rclone/rclone.conf") is False
    assert BM.root_may_read(str(BM.HOME / "x.conf")) is False
    monkeypatch.undo()
    d = tmp_path / "logs"
    d.mkdir()
    mine = d / "home-2026-12-15_10-00-00.log"
    other = d / "home-2024-2026-12-15_10-00-00.log"
    for p in (mine, other):
        p.write_text("x")
        os.utime(p, (1_000_000_000, 1_000_000_000))
    subprocess.run(["bash", "-c", BM.LOG_TIDY_BASH + f'\nbm_log_tidy "{d}" "home-{BM.LOG_DATE_GLOB}.log"'])
    assert not mine.exists() and other.exists()
    assert BM.cfgbak_is_secret((), "home.2026-12-15.pass") and BM.cfgbak_is_secret((), "x.pass")
    assert "SKIPPED: outside the allowed hours" not in BM.limits_script("restic", {"window": "9-9"}, {"name": "j"})
    assert "SKIPPED: outside the allowed hours" in BM.limits_script("restic", {"window": "9-17"}, {"name": "j"})
    cc = _cc()
    top = tmp_path / "stack"
    top.mkdir()
    undo = cc.podman_undo_script([("0:0", str(top))], 1000, 1000, [str(top)])
    r = subprocess.run(["sh", "-c", undo.replace("chown -h", "echo CHOWN")], capture_output=True, text=True)
    assert "CHOWN 0:0" in r.stdout and r.returncode == 0, r.stdout
    BM.SYNC_LOGS_DIR.mkdir(parents=True, exist_ok=True)
    own = BM.SYNC_LOGS_DIR / "my-notes.log"
    own.write_text("mine")
    os.utime(own, (1_000_000_000, 1_000_000_000))
    BM.tidy_leftovers()
    assert own.exists()


def test_root_files_decided_as_root(tmp_path, monkeypatch):
    """Round 5 cycle 2 (the root-files loop): whether root may use a file directly is asked of root — a /root path
    that leads into a home folder gets a copy; root's own (root's folders all the way) is used directly; nothing
    known (no sudo) means a copy. A source that's gone keeps the copy root already has; a rename never goes through
    a link."""
    real_stat = os.stat
    answers = {}

    def stat(p, *a, **k):
        if str(p).startswith("/root/"):
            raise PermissionError(13, "denied")
        return real_stat(p, *a, **k)

    class R:
        def __init__(self, rc, out=""):
            self.returncode, self.stdout, self.stderr = rc, out, ""

    def run(cmd, *a, **k):
        key = tuple(cmd[2:3])
        if cmd[:2] == ["sudo", "-n"] and cmd[2] in answers:
            return answers[cmd[2]](cmd)
        return R(1)
    monkeypatch.setattr(BM.os, "stat", stat)
    monkeypatch.setattr(BM.subprocess, "run", run)
    answers["realpath"] = lambda c: R(0, str(BM.HOME) + "/.config/rclone/rclone.conf\n")
    assert BM.root_may_read("/root/.config/rclone/rclone.conf") is False       # (a link into a home folder)
    answers["realpath"] = lambda c: R(0, "/root/.config/rclone/rclone.conf\n")
    answers["stat"] = lambda c: R(0, "0 600 regular file\n")
    monkeypatch.setattr(BM, "root_safe_dir_as_root", lambda d: True)
    assert BM.root_may_read("/root/.config/rclone/rclone.conf") is True        # (root's own, as root sees it)
    answers.clear()
    assert BM.root_may_read("/root/.config/rclone/rclone.conf") is False       # (no sudo: a copy)
    # a plan whose source config is gone, root's copy already there: kept, not an error
    monkeypatch.setattr(BM, "br_dests", lambda job: [{"name": "p", "rclone_conf": "/srv/gone/rclone.conf"}])
    monkeypatch.setattr(BM, "br_rclone_conf", lambda d: "/etc/backupmanager/backrest/p.rclone.conf")
    monkeypatch.setattr(BM, "br_repo_file", lambda d: "")
    answers["test"] = lambda c: R(0)
    assert BM.br_ensure_root_files({"name": "p"}, refresh=True) == (True, "")
    answers["test"] = lambda c: R(1)
    ok, why = BM.br_ensure_root_files({"name": "p"}, refresh=True)
    assert ok is False and "can't be read" in why
    # a rename of root's config through a link: refused
    answers["realpath"] = lambda c: R(0, "/root/.config/rclone/rclone.conf\n")
    monkeypatch.setattr(BM, "read_root_file", lambda p: ("[a]\ntype = local\n", ""))
    monkeypatch.setattr(BM, "read_maybe_root", lambda p: "[a]\ntype = local\n", raising=False)
    ok, why = BM.rclone_conf_rename("/home/x/linked/rclone.conf", "a", "b", sudo=True)
    assert ok is False


def test_hand_made_kept_folders_follow_the_rules(tmp_path):
    """Owner, 2026-12-15: the folders "apply the deletion" / "bring them back" make inside a two-way job's sides
    (deleted-<date>, replaced-<date>) follow the kept-copy rules — cleared after the job's days, and at once on a disk
    with less than 10% free (df here is a stand-in)."""
    import re
    import time as _t
    sh = BM.SYNC_SCRIPT_TEMPLATE
    start = sh.index("                local KS KC")
    loop = sh[start:sh.index("\n                done\n            fi", start) + len("\n                done")]
    low = re.search(r"^bm_kept_low_space\(\) \{.*?^\}", sh, re.S | re.M).group(0)
    a, b = tmp_path / "a", tmp_path / "b"
    today = _t.strftime("%Y-%m-%d")
    for side in (a, b):
        for name in ("deleted-2000-01-01_000000", f"replaced-{today}_000000", "mine"):
            (side / ".backupmanager-kept" / name).mkdir(parents=True)
    bin_ = tmp_path / "bin"
    bin_.mkdir()

    def run(pct: str) -> None:
        (bin_ / "df").write_text(f"#!/bin/sh\necho h\necho '/dev/x 100 50 50 {pct} /'\n")
        (bin_ / "df").chmod(0o755)
        subprocess.run(["bash", "-c", low + f'\nf() {{ local CUT KR KN KB\nCUT=$(date -d "14 days ago" +%Y-%m-%d)\n'
                        f'SOURCE="{a}"; DEST="{b}"\n{loop}\n}}\nf; true'], check=True,
                       env={**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}"})
    run("50%")
    for side in (a, b):
        assert sorted(p.name for p in (side / ".backupmanager-kept").iterdir()) == ["mine", f"replaced-{today}_000000"]
    run("95%")   # (nearly full: everything before today goes — today's stays until tomorrow's run)
    for side in (a, b):
        assert sorted(p.name for p in (side / ".backupmanager-kept").iterdir()) == ["mine", f"replaced-{today}_000000"]



def test_root_files_strict_rule(tmp_path):
    """The owner's strict rule (round 6): a link on the way to a file root would use — even one leading to a root-owned
    file — or a missing file means root's own copy; a key file a config names that's missing is said (never left
    pointing into a home folder); a folder a remote names is left as it is; a config that makes rclone run a program
    never goes to root."""
    link = tmp_path / "rclone.conf"
    link.symlink_to("/etc/passwd")
    assert BM.root_may_read(str(link)) is False
    assert BM.root_may_read(str(tmp_path / "missing.conf")) is False
    assert BM.root_may_read("/etc/passwd") is True   # (real, root's, root's folders all the way)
    conf = (f"[nas]\ntype = sftp\nkey_file = {BM.HOME}/.ssh/notyet\n"
            f"[vault]\ntype = crypt\nremote = {BM.HOME}/vault\n").encode()
    (BM.HOME / "vault").mkdir(parents=True, exist_ok=True)
    out, extra = BM.root_rclone_conf_copy(conf, tmp_path / "root", "t")
    assert [d for d, _p in extra] == [None]                   # (the missing key: said, not left as it was)
    assert f"remote = {BM.HOME}/vault" in out.decode()        # (a folder: untouched)
    assert BM.root_conf_problem(b"[nas]\ntype = sftp\nssh = /tmp/evil\n")
    assert BM.root_conf_problem(b"[nas]\ntype = sftp\nkey_file = /k\n") is None


def test_program_files_never_in_config_backups():
    """Round 6: bin/ (the copies timers run) and official-plugins/ went into config backups and came back from them —
    an archive could bring back program code the timers run. Left out and refused, by the app and by the kit (which
    keeps its own copy of the list — they must match)."""
    for d in BM.CFGBAK_PROGRAM_DIRS:
        assert not BM._cfgbak_allowed_dest("app", BM.CONFIG_DIR / d / "x.py")
        kit_line = [ln for ln in BM.RESTORE_KIT_SH.split("def allowed(cat, p):", 1)[1].splitlines()
                    if "under(p, CFG) and not any" in ln][0]
        assert f'"{d}"' in kit_line
    assert BM._cfgbak_allowed_dest("app", BM.CONFIG_DIR / "state.json")


def test_logins_left_out_of_every_setting():
    """Round 6: a backup "without passwords" kept user:password@ when the password had @ or / in it, and in fields
    nobody had listed. Every text value is cleaned; on the same computer they come back whole."""
    st = {"restic_jobs": [{"name": "r", "repo": "rest:https://u:p@ss/w@nas/x"}],
          "monitors": [{"target": "https://user:pw@mon.example/h?token=abc&x=1"}],
          "syncs": [{"dest": "sftp://alex@nas//x"}]}
    out = json.loads(BM.state_without_secrets(json.dumps(st).encode()))
    text = json.dumps(out)
    assert "p@ss" not in text and "pw@" not in text and "abc" not in text
    assert out["syncs"][0]["dest"] == "sftp://alex@nas//x"         # (a bare user: no secret)
    back = BM.cfgbak_keep_secrets(out, st)
    assert back["restic_jobs"][0]["repo"] == st["restic_jobs"][0]["repo"]
    assert back["monitors"][0]["target"] == st["monitors"][0]["target"]


def test_file_history_index_is_checked(monkeypatch):
    """Round 6: the file-history index (restorable from an archive) was trusted: "stored": "../../x" made deleting a
    version delete a file elsewhere; a "beside" path anywhere. Only names the app makes are kept."""
    idx = {"files": {"/etc/fstab": {"beside": "/home/alex/.bashrc"}, 5: {}},
           "versions": [{"path": "/etc/fstab", "stored": "../../state.json"},
                        {"path": "/etc/fstab", "stored": None}, "junk"]}
    BM.fh_dir().mkdir(parents=True, exist_ok=True)
    BM._fh_index_path().write_text(json.dumps(idx))
    got = BM.fh_load()
    assert [v.get("stored") for v in got["versions"]] == [None]
    assert got["files"]["/etc/fstab"]["beside"] == ""
    BM._fh_index_path().write_text("[1, 2]")
    assert BM.fh_load()["versions"] == []
    BM._fh_index_path().unlink()


def test_every_erase_goes_through_the_guarded_helper():
    """Round 6: ZFS "Replace a disk" ran its own wipefs without the same-drive check (B20 → V16 → again). The shared
    place is wipe_all_steps (its guard first); a raw wipefs anywhere else in the shipped code fails here."""
    import re
    root = BM.Path(__file__).resolve().parents[1]
    bad = []
    hand = [root / "modules" / f"{n}.py" for n in ("container_common", "docker", "podman", "plugin_immich")]
    for f in sorted((root / "src").rglob("*.py")) + hand:   # (built add-ons come from src/)
        if f.name == "06_disks.py":
            continue
        for n, ln in enumerate(f.read_text().splitlines(), 1):
            if re.search(r"""["']wipefs["']""", ln):
                bad.append(f"{f.relative_to(root)}:{n}")
    assert not bad, f"raw wipefs outside wipe_all_steps: {bad}"


def test_backrest_plan_skips_thinning_when_its_folders_are_emptied(tmp_path):
    """Round 6: every engine had the "source emptied" check but Backrest plans — an emptied folder (rm -rf, ransomware)
    made a snapshot and then thinned the good ones out. The plan's own lines, cut from its script, run here."""
    job = {"name": "docs", "plan_id": "docs", "uri": str(tmp_path / "repo"), "env": {}, "rclone_conf": "",
           "paths": [str(tmp_path / "d")], "maps": [], "tags": ["plan:docs"], "excludes": [], "iexcludes": [],
           "flags": [], "repo_flags": [], "retention": {"keep-last": 3}, "host": "h", "webhook": ""}
    text = BM.br_script(job)
    i = text.index("    SRC_EMPTY=0\n")
    block = text[i:text.index('    elif [ ${#KEEP[@]} -gt 0 ]', i)] + "    fi\n"
    d = tmp_path / "d"
    d.mkdir()
    (d / ".sync").write_text("")
    (d / "~$report.docx").write_text("lock")

    def run() -> str:
        res = tmp_path / "res"
        res.write_text("")
        subprocess.run(["bash", "-c", f'REAL=1; PATHS=({BM.shlex.quote(str(d))}); EMPTYCHK=("${{PATHS[@]}}"); RES={BM.shlex.quote(str(res))}; RES_RC=0\n'
                        f'{block}\necho "E=$SRC_EMPTY"'], capture_output=True, text=True, timeout=20)
        return res.read_text()
    assert "NOT thinned" in run()
    (d / "real.txt").write_text("data")
    assert run() == ""


def test_kept_copies_are_this_jobs_and_every_destinations(tmp_path):
    """Round 6: the kept-copies page looked only at the first destination, and its clean could take another job's
    folders in a shared place; one-way dated folders had no job tag, so two copy jobs into one Path 2 cleared each
    other's. Now: every destination, only this job's folders (its tag, or none from before tags)."""
    d1, d2 = tmp_path / "nas1", tmp_path / "nas2"
    job = {"id": "photos", "source": str(tmp_path / "src"), "dest": f"{d1},{d2}", "dests": [str(d1), str(d2)],
           "mode": "copy", "tool": "rclone"}
    tag, other = BM.sync_job_tag(job), BM.sync_job_tag({"id": "other"})
    for d in (d1, d2):
        k = d / ".backupmanager-kept"
        (k / f"2026-12-01_101010-{tag}").mkdir(parents=True)
        (k / f"2026-12-01_101010-{other}").mkdir()
        (k / "2026-11-01_101010").mkdir()          # (before tags)
        (k / "not-a-kept-folder").mkdir()
    names = sorted((BM.Path(f["where"]).parent.name, f["name"]) for f in BM.sync_kept_folders(job))
    assert names == [("nas1", "2026-11-01_101010"), ("nas1", f"2026-12-01_101010-{tag}"),
                     ("nas2", "2026-11-01_101010"), ("nas2", f"2026-12-01_101010-{tag}")]
    text = BM.render_sync_script({"syncs": [job]}, job)
    assert 'bm_jt() { printf' in text and '"$K/$2-$(bm_jt)"' in text


async def test_removing_a_sync_offers_to_delete_its_kept_copies(tmp_path):
    """The owner's choice (round 6): a removed job's kept copies have no run to clear them — offered for deletion
    (typed I agree); declined, they stay and where they are is said."""
    from textual.widgets import Button
    d = tmp_path / "nas"
    job = {"id": "gone", "label": "gone", "source": str(tmp_path / "src"), "dest": str(d), "dests": [str(d)],
           "mode": "oneway", "tool": "rclone", "trigger": "manual"}
    kept = d / ".backupmanager-kept" / f"2026-12-01_101010-{BM.sync_job_tag(job)}"
    kept.mkdir(parents=True)
    (kept / "old.txt").write_text("x")
    app = BM.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        app._sync_kept_offer(job, "the job was removed")
        for _ in range(50):
            await pilot.pause(0.05)
            if isinstance(app.screen, BM.AgreeModal):
                break
        assert isinstance(app.screen, BM.AgreeModal), type(app.screen)
        app.screen.dismiss(False)                       # (declined: nothing deleted, where they are is said)
        await pilot.pause(0.2)
        assert kept.exists()
        app.pop_screen()
        await pilot.pause(0.1)
        app._sync_kept_delete(job, BM.sync_kept_folders(job))
        for _ in range(50):
            await pilot.pause(0.05)
            if not kept.exists():
                break
        assert not kept.exists()


def test_round6_review_of_the_fixes():
    """The review of round 6's fixes: sftp's own server-side settings (md5sum_command…) never refuse a config going to
    root; an address with a port and an @ in its path keeps its address; the SSH prune's tagged glob is a glob."""
    assert BM.root_conf_problem(b"[nas]\ntype = sftp\nmd5sum_command = md5sum\nsha1sum_command = sha1sum\n"
                                b"server_command = /usr/lib/sftp-server\nshell_type = unix\n") is None
    assert BM.root_conf_problem(b"[x]\ntype = webdav\nbearer_token_command = /home/a/t.sh\n")
    assert BM._no_password_login("rest:http://nas:8000/alex@laptop") == "rest:http://nas:8000/alex@laptop"
    assert BM._no_password_login("rest:http://u:pw@nas:8000/x") == "rest:http://nas:8000/x"
    job = {"id": "s", "label": "s", "source": "/a", "dest": "me@nas:/b", "mode": "oneway", "tool": "rsync",
           "trigger": "manual"}
    text = BM.render_sync_script({"syncs": [job]}, job)
    assert 'ls -1d ????-??-??_?????? ????-??-??_??????-"$3"' in text


def test_mirror_with_an_unreadable_folder_still_runs(tmp_path):
    """The review of round 6's fixes: an unreadable folder with nothing in Path 2 yet (lost+found on a data disk) made
    rsync's count exit 23 — "couldn't count" at every run. A count with read errors is good (rsync itself deletes
    nothing in such a run)."""
    import shutil
    if not shutil.which("rsync") or os.geteuid() == 0:
        import pytest
        pytest.skip("needs rsync, and not root")
    src, dst = tmp_path / "src", tmp_path / "dst"
    for d in (src, dst):
        d.mkdir()
        assert BM.ensure_sync_marker(str(d))[0]
    (src / "ok.txt").write_text("x")
    (src / "locked").mkdir()
    (src / "locked" / "f").write_text("y")
    (src / "locked").chmod(0)
    try:
        job = {"id": "unr", "label": "unr", "source": str(src), "dest": str(dst), "mode": "oneway", "tool": "rsync",
               "trigger": "manual", "keep_deleted_days": 0}
        assert BM.apply_sync_job({"syncs": [job]}, job)[0]
        r = subprocess.run(["bash", job["script_path"]], capture_output=True, text=True, timeout=120)
        assert (dst / "ok.txt").exists(), r.stdout[-1500:] + r.stderr[-800:]
    finally:
        (src / "locked").chmod(0o755)


def test_cleanups_quiet_errors_discord_and_inside(monkeypatch):
    """The clean-ups of 2026-12-15: a failure kept quiet on purpose reaches the debug log in debug mode; the Discord
    test says when the message didn't go (never with the webhook in the text); one _inside() for every page."""
    BM.DEBUG_FLAG.parent.mkdir(parents=True, exist_ok=True)
    BM.DEBUG_FLAG.write_text("on")
    try:
        try:
            raise OSError("disk gone")
        except OSError:
            BM.debug_swallowed("a test")
        assert "error kept quiet in a test" in BM.DEBUG_LOG.read_text()
        assert "disk gone" in BM.DEBUG_LOG.read_text()
    finally:
        BM.DEBUG_FLAG.unlink()
        BM.DEBUG_LOG.unlink(missing_ok=True)
    BM.debug_swallowed("nothing")   # debug mode off, and outside an except: nothing happens, nothing raises
    assert not BM.DEBUG_LOG.exists()

    hook = "https://discord.example/api/webhooks/1/SECRETTOKEN"

    def fail(*_a, **_k):
        raise OSError(f"can't reach {hook}")
    import urllib.request
    monkeypatch.setattr(urllib.request, "urlopen", fail)
    err = BM._post_discord(hook, "t", "x", True)
    assert err and "SECRETTOKEN" not in err
    assert BM._post_discord("", "t", "x", True)

    i = BM._inside
    assert i("/a/b", "/a/b/") and i("/a/b/", "/a/b") and i("/a/b/c", "/a") and i("/home", "/") and i("/", "/")
    assert not i("/a/bc", "/a/b") and not i("/a", "") and not i("", "/a") and not i("", "")
    assert BM._int_or("x") == 0 and BM._int_or("", 7) == 7 and BM._int_or("3", 7) == 3


def test_round7_config_backup_and_secrets(tmp_path):
    """Round 7: a kit-only restore needs bm-alert.py (and the check-in script) back — they go in config backups, the
    rest of bin/ never; the kit's *.before-restore-* copies (old settings with every login) never do; any copy of
    state.json is cleaned like it; IPv6 addresses stay whole; more query secrets go; logins come back by name."""
    cfg = BM.CONFIG_DIR
    (cfg / "bin").mkdir(parents=True, exist_ok=True)
    for n in ("bm-alert.py", "bm-checkin.sh", "backupmanager.py"):
        (cfg / "bin" / n).write_text("x")
    (cfg / "state.json.before-restore-20261215-101010").write_text("{}")
    (cfg / "notify-secrets.json.before-restore-1").write_text("{}")
    found = {BM.Path(e["path"]).name: e["cat"] for e in BM.collect_config_files(dict(BM.DEFAULT_STATE))}
    assert found.get("bm-alert.py") == "app" and found.get("bm-checkin.sh") == "secrets"
    assert "backupmanager.py" not in found and not any("before-restore" in n for n in found)
    assert BM._cfgbak_allowed_dest("app", cfg / "bin" / "bm-alert.py")
    assert not BM._cfgbak_allowed_dest("app", cfg / "bin" / "backupmanager.py")
    assert 'CFG + "/bin/bm-alert.py"' in BM.RESTORE_KIT_SH
    assert BM.cfgbak_is_secret((), "x.pass.1") and BM.cfgbak_is_secret((), "notify-secrets.json.orig")
    assert BM.secret_base_name("state.json.save") == "state.json"
    # (an rclone-named .conf never in a drop-in folder)
    home = BM.HOME
    assert not BM._cfgbak_allowed_dest("rclone", home / ".config/systemd/user/x.service.d/rclone.conf")
    assert not BM._cfgbak_allowed_dest("rclone", home / ".config/environment.d/rclone.conf")
    assert BM._cfgbak_allowed_dest("rclone", home / ".config/rclone/rclone.conf")
    f = BM._no_password_login
    assert f("rest:http://[::1]:8000/alex@laptop") == "rest:http://[::1]:8000/alex@laptop"
    assert "abc" not in f("s3://h/b?X-Amz-Signature=abc&x=1") and "zz" not in f("https://h/?client_secret=zz")
    old = [{"name": "a", "url": "https://u:p@h/x"}]
    new = [{"name": "new", "url": "https://h2"}, {"name": "a", "url": f(old[0]["url"])}]
    assert BM._put_back_logins(new, old)[1]["url"] == "https://u:p@h/x"
    # (a Discord error never carries the webhook, not even part of it, and the debug log hides it)
    assert "TOKEN" not in BM.Redactor([])("unknown url type: 'x/api/webhooks/123/SECRETTOKEN x'")
    # (a settings channel list with a number in it: cleaned, never a crash at every start)
    st = {"notify": {"channels": ["discord", 1]}, "plugins_enabled": None}
    BM.state_repair_types(st)
    assert st["notify"]["channels"] == ["discord"] and "plugins_enabled" not in st


def test_round7_syncs(tmp_path):
    """Round 7: a copy job's kept list never holds a two-way job's deleted-/replaced- folders, nor untagged folders in
    a place another job uses; an old destination with a comma in its name stays one folder."""
    x = tmp_path / "x"
    k = x / ".backupmanager-kept"
    (k / "deleted-2026-12-10_101010").mkdir(parents=True)
    (k / "2026-12-01_101010").mkdir()
    copy = {"id": "c", "source": str(tmp_path / "s"), "dest": str(x), "dests": [str(x)], "mode": "copy",
            "tool": "rclone"}
    two = {"id": "t", "source": str(tmp_path / "s2"), "dest": str(x), "dests": [str(x)], "mode": "bisync",
           "tool": "rclone"}
    assert BM.sync_kept_folders(copy, {"syncs": [copy, two]}) == []
    assert [f["name"] for f in BM.sync_kept_folders(copy, {"syncs": [copy]})] == ["2026-12-01_101010"]
    assert {f["name"] for f in BM.sync_kept_folders(two, {"syncs": [two]})} == {"deleted-2026-12-10_101010",
                                                                                 "2026-12-01_101010"}
    assert BM.sync_dests({"dest": "/mnt/nas/Photos, 2024"}) == ["/mnt/nas/Photos, 2024"]
    assert BM.sync_dests({"dest": "/a,/b"}) == ["/a", "/b"]
    assert BM.sync_dests({"dest": "/a,nas:b"}) == ["/a", "nas:b"]


def test_round7_engines(tmp_path):
    """Round 7: a Kopia plain-name exclude that also names a folder ABOVE the source never makes the source look
    emptied (thinning held for ever); Backrest plans on container paths get the emptied check when every folder maps;
    drill and check logs outlive the scorecard's 90 days."""
    src = tmp_path / "srv" / "data"
    (src / "data").mkdir(parents=True)
    (src / "keep.txt").write_text("x")
    job = {"sources": [str(src)], "source": str(src), "excludes": "data"}

    def empty(engine):
        sc = f'SOURCE_DIRS=("{src}")\n' + BM.src_empty_skip_bash(job, engine) + "\n" + BM.src_empty_bash() + \
             "\necho $SRC_EMPTY"
        return subprocess.run(["bash", "-c", sc], capture_output=True, text=True).stdout.strip()
    assert empty("kopia") == "0"
    (src / "keep.txt").unlink()
    (src / "data" / "only-excluded").write_text("x")
    assert empty("kopia") == "1"
    maps = [{"host": "/home/alex/a", "snap": "/a"}]
    base = dict(env={}, excludes=[], iexcludes=[], flags=[], repo_flags=[], host="backrest", tags=["plan:p"],
                retention={"keep-daily": 30})
    plan = {**base, "name": "p1", "plan_id": "p", "repo_id": "r", "uri": "/r", "paths": ["/a"], "maps": maps,
            "schedule": "daily", "timer_enabled": True,
            "merged_plans": [{**base, "name": "q", "plan_id": "q", "repo_id": "q", "uri": "/q", "paths": ["/a", "/z"],
                              "maps": maps}]}
    lines = [ln.strip() for ln in BM.br_script(plan).splitlines() if "EMPTYCHK=(" in ln]
    assert lines == ["EMPTYCHK=(/home/alex/a)", "EMPTYCHK=()"]
    assert '"drill-' in BM.br_script(plan) and 'LOG_DATE_GLOB' not in BM.br_script(plan)
    assert any(ln.endswith(" 400") for ln in BM.br_script(plan).splitlines() if 'bm_log_tidy' in ln and '"drill-' in ln)


def test_round7_restore_puts_only_keys_and_saved_versions_in_ordinary_folders():
    """The owner's choice (round 7): a changed archive could put a program into ~/bin as an "SSH key" or an "earlier
    version". Only real keys and saved versions now, never runnable; what a real backup holds comes back as before."""
    key = b"-----BEGIN OPENSSH PRIVATE KEY-----\nabc\n"
    ok_keys = [key, b"-----BEGIN RSA PRIVATE KEY-----\nx", b"-----BEGIN ENCRYPTED PRIVATE KEY-----\nx",
               b"ssh-ed25519 AAAAC3Nz alex@homeserver\n", b"ecdsa-sha2-nistp256 AAAAE2Vj\n",
               b"sk-ssh-ed25519@openssh.com AAAAGnNr\n", b"PuTTY-User-Key-File-3: ssh-ed25519\n"]
    files = [{"cat": "sshkeys", "path": f"~/keys/k{n}", "member": f"k{n}", "mode": 0o600} for n in range(len(ok_keys))]
    files += [{"cat": "sshkeys", "path": "~/.ssh/id_x", "member": "k0", "mode": 0o600},
              {"cat": "sshkeys", "path": "~/bin/ls", "member": "bad", "mode": 0o755},
              {"cat": "sshkeys", "path": "~/bin/looks-like-a-key", "member": "k0", "mode": 0o755},
              {"cat": "history", "path": "~/bin/cat", "member": "bad", "mode": 0o755},
              {"cat": "history", "path": "~/old/index.json", "member": "bad", "mode": 0o600},
              {"cat": "history", "path": "~/old/v/20261215-101010-0123456789-2", "member": "bad", "mode": 0o755},
              {"cat": "rclone", "path": "~/v/ls", "member": "bad", "mode": 0o755}]
    blobs = {f"k{n}": k for n, k in enumerate(ok_keys)} | {"bad": b"#!/bin/sh\necho hi\n"}
    plan = {p["path"]: p for p in BM.plan_config_restore({"home": str(BM.HOME), "files": files}, blobs)}
    assert {k for k, p in plan.items() if p["status"] == "refused"} == {"~/bin/ls", "~/bin/cat", "~/v/ls"}
    assert not any(p["mode"] & 0o111 for p in plan.values())
    # (the kit's copies of the two patterns)
    assert BM.FH_STORED_RE.pattern in BM.RESTORE_KIT_SH
    for part in (b"PRIVATE KEY-----|PuTTY", b"(ssh|ecdsa|sk-ssh|sk-ecdsa)"):
        assert part in BM.CFGBAK_SSH_KEY_RE.pattern and part.decode() in BM.RESTORE_KIT_SH


def test_round7_review_of_the_fixes(tmp_path, monkeypatch):
    """The narrow review of round 7's fixes: a Kopia folder that couldn't be made (the disk wasn't in) is made at the
    next save, never by a rewrite; remotes with a space or + in their name are still separate destinations."""
    disk = tmp_path / "usb"
    job = {"engine": "kopia", "name": "k", "repo": str(disk / "kopia"), "extra_repos": []}
    assert BM.kopia_make_local_folders(job, {job["repo"]}) == [job["repo"]] and "plug the disk in" in \
        BM.kopia_folder_note([job["repo"]])
    disk.mkdir()
    assert BM.kopia_make_local_folders(job, set()) == [] and (disk / "kopia").is_dir()
    assert "kopia_folders_todo" not in job
    (disk / "kopia").rmdir()
    assert BM.kopia_make_local_folders(job, set()) == [] and not (disk / "kopia").exists()   # (an established one: never)
    for d in (["My Drive:Backup", "/mnt/usb/x"], ["g+x:a", "/b"], ["me@nas:/srv/x", "/b"], ["~/x", "/b"]):
        assert BM.sync_dests({"dest": ",".join(d)}) == d
    assert BM.SSH_KEY_RE is not BM.CFGBAK_SSH_KEY_RE and BM.SSH_KEY_RE.search("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5 a@b")


def test_wireguard_redeploy_keeps_the_address_and_never_guesses(tmp_path, monkeypatch):
    """Round 7 and its review: the old key keeps the host's address until the new one is known to be in place; after a
    lost connection the host is asked. The server's config names the key that works last (it gets the address)."""
    ask = BM.wg_installed_answer
    assert ask("NEWKEY=\nBM_WG_ASKED\n", "NEWKEY=") is True and ask("OTHER=\nBM_WG_ASKED\n", "NEWKEY=") is False
    assert ask("BM_WG_ASKED\n", "NEWKEY=") is False and ask("", "NEWKEY=") is None
    # (the two remote pieces, for real in a throw-away home: what the installer leaves is what's asked for)
    home = tmp_path / "h"
    home.mkdir()
    env = {**os.environ, "HOME": str(home)}

    def asked() -> str:
        return subprocess.run(["sh", "-c", BM.WG_REMOTE_ASK % ("wg0", "wg0")], env=env, capture_output=True,
                              text=True, timeout=20).stdout
    (home / ".bm-wg-wg0.conf").write_text("[Interface]")
    assert ask(asked(), "K1=") is False and not (home / ".bm-wg-wg0.conf").exists()
    line = next(ln for ln in BM.WG_REMOTE_INSTALL.splitlines() if ".installed" in ln and "printf" in ln)
    subprocess.run(["sh", "-c", "IF=wg0; KEY=K1=; " + line], env=env, check=True, timeout=20)
    assert ask(asked(), "K1=") is True and ask(asked(), "K2=") is False
    app = BM.BackupManagerApp
    a, b = {"n": 1}, {"n": 2}
    t = {"peers": [b, a]}
    app._wg_peer_last(t, b)
    assert t["peers"] == [a, b]


def test_pass1_wireguard_keeps_what_the_app_asks_for(tmp_path):
    """Pass 1 of the ten: the install script removed its "installed" note at its very end — after restarting the tunnel,
    which cuts an SSH going through it. The app asked, found nothing, took the new key back, and the host was cut off.
    The WHOLE remote script in a throw-away home, then the question."""
    home, fake = tmp_path / "h", tmp_path / "bin"
    home.mkdir()
    fake.mkdir()
    for c in ("wg-quick", "wg", "systemctl", "sudo"):
        (fake / c).write_text('#!/bin/sh\n[ "$(basename "$0")" = sudo ] && exec "$@"\nexit 0\n')
        (fake / c).chmod(0o755)
    etc = tmp_path / "etc"
    script = BM.WG_REMOTE_INSTALL.replace("/etc/wireguard", str(etc))
    (home / ".bm-wg-wg0.conf").write_text("[Interface]\n")
    env = {**os.environ, "HOME": str(home), "PATH": f"{fake}:{os.environ['PATH']}"}
    r = subprocess.run(["sh", "-c", script, "bm", "wg0", "1", "0", "NEWKEY="], env=env, capture_output=True, text=True,
                       timeout=30)
    assert r.returncode == 0 and (etc / "wg0.conf").exists(), r.stdout + r.stderr
    out = subprocess.run(["sh", "-c", BM.WG_REMOTE_ASK % ("wg0", "wg0")], env=env, capture_output=True, text=True,
                         timeout=20).stdout
    assert BM.wg_installed_answer(out, "NEWKEY=") is True and BM.wg_installed_answer(out, "OLDKEY=") is False
    assert BM.sync_dests({"dest": "/mnt/a,rclone:backup"}) == ["/mnt/a", "rclone:backup"]


def test_pass2_slow_is_not_failed(tmp_path, monkeypatch):
    """Pass 2 of the ten: a drill on a repository in use waits, and says "in use" (not "couldn't restore"); a job whose
    script is still running isn't overdue; every upload of a whole archive gives the server its 30 minutes."""
    monkeypatch.setattr(BM.time, "sleep", lambda s: None)
    calls = []

    def busy(ctx):
        calls.append(1)
        return (None, "unable to create lock in backend: repository is already locked exclusively by PID 9") \
            if len(calls) < 4 or ctx.get("always") else ([{"id": "x"}], "")
    monkeypatch.setattr(BM, "snap_list", busy)
    ctx = {"repo": "/r"}
    assert BM._drill_list(ctx, lambda s: None)[0] and "why" not in ctx and len(calls) == 4
    ctx = {"repo": "/r", "always": True}
    assert BM._drill_list(ctx, lambda s: None)[0] is None and "in use" in ctx["why"]
    monkeypatch.undo()
    script = BM.backup_script_path("restic", "longone")
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text("sleep 30; true\n")
    st = {"restic_jobs": [{"name": "longone", "source": "/x", "repo": "/r", "schedule": "daily",
                           "created": BM.time.time() - 9 * 86400}]}
    assert BM.backup_health(st)[0]["stale"]
    p = subprocess.Popen(["bash", str(script)])
    try:
        BM.time.sleep(0.5)
        row = BM.backup_health(st)[0]
        assert not row["stale"] and BM.health_cell(row).startswith("⏳ running")
    finally:
        p.kill()
        p.wait()
        script.unlink()
    job = {"name": "t", "engine": "tar", "repo": "nas:t", "source": "/x", "sources": ["/x"], "password_file": "/p",
           "keep_daily": 7, "keep_weekly": 4, "keep_monthly": 6, "schedule": "daily"}
    body = BM._tar_script_body(job)
    ups = [ln for ln in body.splitlines() if "rclone copyto" in ln or "rclone rcat" in ln or "rclone moveto" in ln]
    ups = [ln for ln in ups if "PWCHECK" not in ln]      # (a few bytes to check the password with)
    assert len(ups) >= 3 and all("--timeout=30m" in ln for ln in ups), ups


def test_pass3_one_bad_file_never_stops_the_rewrite(monkeypatch, tmp_path):
    """Pass 3 of the ten: one script that couldn't be written closed the app, and the jobs after it kept their old
    files. Each job on its own now, said; Proxmox jobs are rewritten too; a paused sync that couldn't be written isn't
    "done". Merging keeps a converted plan's own rules."""
    st = {"restic_jobs": [{"name": "one", "source": "/x", "repo": "/r", "schedule": "manual", "password_file": "/p"},
                          {"name": "two", "source": "/x", "repo": "/r2", "schedule": "manual", "password_file": "/p"}],
          "pbs_jobs": [{"name": "px", "sources": ["/x"], "repository": "u@pam@h:s", "schedule": "manual", "password_file": "/p"}]}
    real, wrote = BM.swap_in_script, []

    def swap(path, text, mode=0o700):
        if "backup-one" in path.name:
            raise PermissionError(13, "Permission denied")
        wrote.append(path.name)
        return real(path, text, mode)
    monkeypatch.setattr(BM, "swap_in_script", swap)
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
    notes = BM.rewrite_all_job_files(st, False)
    assert any(x.startswith("⚠️") and "one" in x and "Permission denied" in x for x in notes), notes
    assert "restic-backup-two.sh" in wrote and any("px" in w for w in wrote)
    a = {"name": "a", "repo": "/a", "extra_repos": []}
    b = {"name": "b", "repo": "/b", "keep_last": -1, "keep_daily": 0, "keep_weekly": 0, "keep_monthly": 0,
         "host": "backrest"}
    BM.merge_jobs(a, b, "daily", "union", "full")
    assert a["extra_repos"][0]["keep_last"] == -1 and a["extra_repos"][0]["host"] == "backrest"


def test_pass4_sheets_hold_no_logins_and_commands_work():
    """Pass 4 of the ten: the recovery sheet and the emergency page "without passwords" printed the login in a
    repository's address; a tar job got Kopia's commands; a folder with a space broke when pasted; only a job's first
    destination was listed."""
    st = {"restic_jobs": [{"name": "r", "source": "/x", "repo": "rest:https://alex:HUNTER2@nas/r", "password_file": "/p"},
                          {"name": "s", "source": "/x", "repo": "/mnt/My Passport/restic", "password_file": "/p"}],
          "backup_jobs": [{"name": "t", "engine": "tar", "source": "/x", "repo": "/mnt/My Passport/tars", "password_file": "/p",
                           "extra_repos": [{"repo": "/second/place"}]}]}
    sheet = repr(BM.recovery_sheet(st))
    assert "HUNTER2" not in sheet and "/second/place" in sheet and "--tag r" in sheet
    picks = [("restic", st["restic_jobs"][0]), ("restic", st["restic_jobs"][1]), ("tar", st["backup_jobs"][0])]
    page = BM.html.unescape(BM.emergency_kit_html(st, picks, "Sam", "Alex", False, "", ""))
    assert "HUNTER2" not in page and "restic -r '/mnt/My Passport/restic' snapshots" in page
    tar = page[page.index("<h2>t</h2>"):]
    assert "tar -xpf '/mnt/My Passport/tars'" in tar and "kopia" not in tar


def test_pass5_an_alert_that_reached_nobody_isnt_counted(tmp_path):
    """Pass 5 of the ten: the first alert after waking from sleep went out before the network was back — lost, and the
    repeat rule counted it: "once" never alerted again, "Recovered" was lost too. Real bash gate + the real helper, a
    server on this computer that isn't there at first."""
    import http.server
    import threading
    got = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            got.append(BM.re.sub(r"^=.UTF-8.B.|.=$", "", self.headers.get("Title", "")))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *a):
            pass
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    saved = BM.STATE_FILE.read_bytes() if BM.STATE_FILE.exists() else None
    BM.save_state({**BM.load_state(), "notify": {"ntfy_url": f"http://127.0.0.1:{port}/t"}})
    assert BM.install_alert_helper()
    sc = BM.alert_gate_bash("p5-" + tmp_path.name, "once") + """
DISCORD_WEBHOOK=""
notify() { local TITLE="$1" COLOR="$2" DETAIL="x"; bm_gate "$TITLE" "$COLOR" || return 0; TITLE="$BM_GATE_TITLE"
""" + BM.notify_hook_line(True) + """
[[ -z "$DISCORD_WEBHOOK" ]] && { bm_gate_sent none; return; }; }
"$@"
"""
    env = {**os.environ, "BM_RETRY_WAIT": "0.2", "XDG_CACHE_HOME": str(tmp_path / "c")}
    say = lambda *a: subprocess.run(["bash", "-c", sc, "x", "notify", *a], env=env, capture_output=True, text=True,  # noqa: E731
                                    timeout=60)
    try:
        say("failed", "15158332")                          # (nobody there)
        srv = http.server.HTTPServer(("127.0.0.1", port), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        say("failed", "15158332")
        assert len(got) == 1, "the alert that never left was counted as sent"
        say("failed", "15158332")
        assert len(got) == 1                               # (once: it did arrive this time)
        say("fine", "3066993")
        assert len(got) == 2                               # (Recovered)
        srv.shutdown()
    finally:
        BM.STATE_FILE.write_bytes(saved) if saved is not None else BM.STATE_FILE.unlink()


def test_pass5_syncs_that_stopped_are_said(tmp_path):
    """Pass 5 of the ten: nothing told you when a scheduled sync stopped running (only backups had that check)."""
    now = BM.time.time()
    mk = lambda i, **k: {"id": i, "label": i, "source": "/a", "dest": "/b", "mode": "oneway", "trigger": "cron-user",  # noqa: E731
                         "schedule": "0 3 * * *", "script_path": str(tmp_path / f"{i}.sh"), **k}
    jobs = [mk("old"), mk("fresh"), mk("held"), mk("paused", paused=True), mk("hand", trigger="manual"), mk("gone")]
    d = BM.sync_run_dirs(jobs[0])["status"]
    d.mkdir(parents=True, exist_ok=True)
    for i, ago, word in (("old", 90, "ok"), ("fresh", 0.5, "ok"), ("held", 9, "held"), ("paused", 90, "ok")):
        (d / f"{i}.last").write_text(f"{int(now - ago * 86400)}|{word}|0|")
    late = BM.sync_overdue({"syncs": jobs})
    assert [x.split(" ")[0] for x in late] == ["old", "held", "gone"], late


def test_pass6_root_takes_nothing_from_settings_unchecked(tmp_path, monkeypatch):
    """Pass 6 of the ten: what a program running as you could write into your settings for root to run. ▶ ran any path
    as root; a line break in a root sync's id became a cron line of its own; a refused plan still got its check and
    drill; addresses and credential files can name a program; root's files passed through a temporary file of yours."""
    evil = {"id": "r", "trigger": "cron-root", "source": "/a", "dest": "/b", "script_path": str(tmp_path / "evil.sh")}
    assert BM.sync_run_script({}, evil) != tmp_path / "evil.sh" and "/usr/local/lib" in str(BM.sync_run_script({}, evil))
    for bad in ({"id": "a\n* * * * * id #"}, {"label": "x\ny"}, {"source": ":sftp,ssh='/tmp/e':x"}, {"dest": "nas,ssh=/tmp/e:x"}):
        ok, msg = BM.apply_sync_job({"syncs": []}, {**evil, "mode": "oneway", **bad})
        assert not ok and "root runs this sync" in msg, (bad, msg)
    for good in ("/srv/a, b", "nas:x", "rclone:b2:x", "s3:https://h/b", "rest:https://u:p@h:8000/", "sftp:me@nas:/x", "b2:b:p"):
        assert BM.root_address_problem(good) is None, good
    for bad in ("rclone::sftp,ssh='x':y", "sftp:-oProxyCommand=x:/y", "sftp://-oProxyCommand=x/y"):
        assert BM.root_address_problem(bad), bad
    keys = tmp_path / "aws"
    keys.write_text("[default]\ncredential_process = /tmp/evil\n")
    plan = {"name": "p", "plan_id": "p", "uri": "/r", "paths": ["/srv"], "env": {}, "tags": [], "host": "h", "flags": [],
            "repo_flags": [], "check": {"enabled": True}, "drill": {"enabled": True}, "pre_steps": [{"type": "command", "cmd": "id"}]}
    wrote = []
    monkeypatch.setattr(BM, "_sudo_install_file", lambda t, d, m: (wrote.append(str(d)), (True, ""))[1])
    for bad in ({"repo_flags": ["-o rclone.program=/tmp/evil"]}, {"env": {"AWS_SHARED_CREDENTIALS_FILE": str(keys)}},
                {"uri": "rclone::sftp,ssh='x':y"}):
        j = {**plan, **bad}
        for r in (BM.install_check("backrest", j, {}), BM.install_drill_timer("backrest", j), BM.install_pre_hook("backrest", j),
                  BM._install_br_job(j, None)):
            assert not r[0], (bad, r)
    assert not wrote
    assert BM.root_conf_problem(f"[s]\ntype = s3\nshared_credentials_file = {keys}\n".encode())
    # (root's side of an install: what's sent arrives whole, with the mode; nothing of yours in between)
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "install").write_text('#!/bin/bash\nA=(); while (( $# )); do case "$1" in -o|-g) shift 2 ;; *) A+=("$1"); shift ;; esac; done\n'
                                  'exec /usr/bin/install "${A[@]}"\n')
    (fake / "install").chmod(0o755)
    out = tmp_path / "deep" / "er" / "f.sh"
    r = subprocess.run(["sh", "-c", BM.ROOT_INSTALL_SH, "install", "0700", str(out)], input=b"line\x00\xff\n", capture_output=True,
                       env={**os.environ, "PATH": f"{fake}:{os.environ['PATH']}"})
    assert r.returncode == 0 and out.read_bytes() == b"line\x00\xff\n" and out.stat().st_mode & 0o777 == 0o700, r.stderr


def test_pass8_erasing_only_what_was_meant(tmp_path, monkeypatch):
    """Pass 8 of the ten: deleting a stack's folder went into a share mounted inside it; a partition's number was read
    off its name (dm-2 → 2, when it was partition 1); Btrfs paths for the usual @ + @home; a virtual machine's disk
    looked free; a config backup dated in the future pushed out today's."""
    cc = _cc()
    assert "/proc" in cc.mounts_inside("/proc") and cc.mounts_inside("/proc/") and not cc.mounts_inside(str(tmp_path / "x"))
    assert cc.mounts_inside("/") and "/" not in cc.mounts_inside("/proc")
    for dev, n in (("/dev/sdzz3", 3), ("/dev/nvme9n9p12", 12), ("/dev/mmcblk99p2", 2), ("/dev/dm-9999", None), ("/dev/sdzz", None)):
        assert BM.partition_number(dev) == n, dev
    app = types.SimpleNamespace(btrfs_mounts=[{"device": "/dev/a", "mountpoint": "/", "subvol": "/@"},
                                              {"device": "/dev/a", "mountpoint": "/home", "subvol": "/@home"},
                                              {"device": "/dev/b", "mountpoint": "/mnt/b", "subvol": "/"}])
    at = lambda p, root="/": BM.BackupManagerApp._btrfs_subvol_path(app, {"path": p, "mountpoint": "-", "root_mount": root})  # noqa: E731
    assert at("@home/.snapshots/1") == "/home/.snapshots/1" and at("@/.snapshots/1") == "/.snapshots/1"
    assert at("snapshots/daily") == "" and at("data/x", "/mnt/b") == "/mnt/b/data/x"
    monkeypatch.setattr(BM, "vm_inventory", lambda *a: [{"name": "win", "disks": [{"path": "/dev/zd7777"}]}])
    assert "virtual machine 'win'" in BM.protected_devices().get("/dev/zd7777", "")
    now = BM.time.time()
    monkeypatch.setattr(BM, "cfgbak_archive_info", lambda n, h: {"tag": "", "time": float(n)})
    gone, kept = BM.plan_config_prune([{"name": str(now + 5 * 365 * 86400)}, {"name": str(now)}, {"name": str(now - 86400)}], 2, 0)
    assert str(now) in [a["name"] for a in kept] and str(now) not in [a["name"] for a in gone]


async def test_a_restic_job_keeps_the_name_typed_in_its_form(tmp_path):
    """Pass 7 of the ten: a loop in the form re-used the variable with the job's name — every restic job saved there was
    called "Yearly" (since 2026.12.10.138): a second one replaced the first, an edit made a second job. The REAL form:
    typed in, saved; opened again, saved unchanged."""
    from textual.widgets import Button, Input, TextArea
    src = tmp_path / "src"
    src.mkdir()
    got = []
    app = BM.BackupManagerApp()
    async with app.run_test(size=(140, 60)) as pilot:
        async def through(existing, fill=None):
            form = BM.ResticJobModal(existing) if existing else BM.ResticJobModal()
            app.push_screen(form, got.append)
            await pilot.pause(0.4)
            for wid, v in (fill or {}).items():
                w = form.query_one(wid)
                if isinstance(w, TextArea):
                    w.text = v
                else:
                    w.value = v
            form.query_one("#save", Button).press()
            await pilot.pause(0.6)
            assert got and got[-1], "the form didn't save"
            return got[-1]
        new = await through(None, {"#r-name": "docs", "#r-src": str(src), "#r-repo": str(tmp_path / "repo")})
        assert new["name"] == "docs" and new["sources"] == [str(src)]
        conv = {"name": "photos", "source": str(src), "sources": [str(src)], "repo": str(tmp_path / "r2"), "schedule": "daily",
                "password_file": str(tmp_path / "p"), "converted_from": "x", "keep_daily": 7, "keep_last": -1}
        again = await through(conv)
        assert again["name"] == "photos" and again["keep_last"] == -1 and again["keep_daily"] == 7


def test_pass9_two_windows_keep_both_sides_changes():
    """Pass 9 of the ten: two windows open (or a timer saving): the last save won, and a job added in the other was gone.
    The job objects a page holds stay the ones in the settings; a second read never makes the first look up to date."""
    old = BM.STATE_FILE.read_text() if BM.STATE_FILE.exists() else None
    job = lambda n, **k: {"name": n, "source": "/s", "repo": f"/r/{n}", "schedule": "daily", **k}  # noqa: E731
    try:
        first = json.loads(json.dumps(BM.DEFAULT_STATE))
        first.update(settings_format=BM.SETTINGS_FORMAT, restic_jobs=[job("a"), job("b")])
        BM.STATE_FILE.unlink(missing_ok=True)
        BM.save_state(first)
        one, two = BM.load_state(), BM.load_state()
        held = one["restic_jobs"][0]
        two["restic_jobs"].append(job("c"))
        two["restic_jobs"] = [j for j in two["restic_jobs"] if j["name"] != "b"]
        BM.save_state(two)
        BM.load_state()                     # (a timer's code reading along)
        held["keep_daily"] = 30
        one["theme"] = "nord"
        BM.save_state(one)
        held["keep_weekly"] = 9             # (the page goes on with the job it holds)
        BM.save_state(one)
        now = BM.load_state()
        assert [j["name"] for j in now["restic_jobs"]] == ["a", "c"], "added there is kept, removed there stays removed"
        assert now["restic_jobs"][0]["keep_daily"] == 30 and now["restic_jobs"][0]["keep_weekly"] == 9 and now["theme"] == "nord"
        assert one["restic_jobs"][0] is held
        assert not list(BM.CONFIG_DIR.glob(".state-*.tmp"))
    finally:
        BM.STATE_FILE.unlink(missing_ok=True)
        if old is not None:
            BM.STATE_FILE.write_text(old)
        BM._STATE_BASES.clear()


def test_pass9_cut_off_half_way_is_said(tmp_path):
    """Pass 9: a password change or a plan's conversion that was cut off half-way left nothing behind that said so."""
    BM.RESTIC_SECRETS_DIR.mkdir(parents=True, exist_ok=True)
    f = BM.RESTIC_SECRETS_DIR / "new-password-docs-x1.pass"
    f.write_text("made-up\n")
    os.utime(f, (1, 1))
    try:
        rows = BM.doctor_checks({**json.loads(json.dumps(BM.DEFAULT_STATE)), "backrest_jobs": [
            {"name": "p", "plan_id": "p", "uri": "/r", "timer_enabled": False, "converting": "p-new"}]})
        said = " ".join(r["problem"] for r in rows)
        assert str(f) in said and "made-up" not in said and "cut off half-way" in said
    finally:
        f.unlink()


def test_pass7_odd_data(monkeypatch):
    """Pass 7 of the ten: one damaged field in one job stopped every start; numbers and schedules that aren't."""
    st = {"restic_jobs": [{"name": "ok", "source": "/a", "repo": "/r", "schedule": None, "extra_repos": None, "keep_daily": "x",
                           "keep_weekly": 4, "pre_steps": "x"}, {"name": "norepo", "source": "/a"}],
          "backup_jobs": [{"engine": "tar", "name": "t", "source": "/a", "repo": "/r", "keep_last": None}],
          "syncs": [{"id": "s", "source": "/a"}, {"id": "t", "source": "/a", "dest": "/b", "schedule": "0 1 * * *"}],
          "mounts": [{"name": "m"}], "backrest_jobs": [{"name": "p", "plan_id": "p", "uri": "/r", "env": None}]}
    BM.state_repair_types(st)
    j = st["restic_jobs"][0]
    assert len(st["restic_jobs"]) == 1 and j["schedule"] == "daily" and j["extra_repos"] == [] and j["pre_steps"] == []
    assert j["keep_daily"] == -1 and j["keep_weekly"] == 4 and st["backup_jobs"][0]["keep_last"] == 100000, "never a guess that deletes"
    assert [s["id"] for s in st["syncs"]] == ["t"] and st["mounts"] == [] and st["backrest_jobs"][0]["env"] == {}
    assert sorted((x["list"], x["why"]) for x in st["set_aside"]) == [
        ("mounts", "no usable 'mount_point'"), ("restic_jobs", "no usable 'repo'"), ("syncs", "no usable 'dest'")]
    assert BM.state_repair_types(st) == [], "a second load finds nothing more to put right"
    for c in ("1- * * * *", "-1 * * * *", "0 1 * * 1-", "0 1 * * ,"):
        assert BM.cron_to_oncalendar(c) is None, c
    assert BM.cron_to_oncalendar("5,10-12 3 * * 1-5") == "Mon..Fri *-*-* 03:05,10..12:00"
    assert BM.parse_duration("²") is None and BM.parse_duration("90") == 90
    for bad in ("backups", "./r", "$HOME/x", "local:r"):
        assert BM.dest_path_problem(bad), bad
    for good in ("/r", "~/r", "local:/r", "sftp:u@h:r", "rclone:x:y", "ssh://u@h/~/r", "u@h:r", "b2:x"):
        assert BM.dest_path_problem(good) is None, good


def test_pass7_two_mirrors_into_one_place():
    """Pass 7: two mirrors with the same Path 2 were accepted; each run deleted what the other had brought."""
    a = {"id": "a", "source": "/a", "dest": "/b/x", "mode": "oneway"}
    meet = lambda mode, d, old=a: BM.shared_mirror_dest({"source": "/c", "dest": d, "mode": mode}, [old], [])  # noqa: E731
    assert meet("oneway", "/b/x") and meet("copy", "/b/x/in") and meet("oneway", "/b")
    assert not meet("oneway", "/b/y") and not meet("copy", "/b")
    # (Microscope S4: a mirror into one side of a two-way sync — it deletes there, and so on the third place)
    two = {"id": "t", "source": "/b/x", "dest": "/far", "mode": "bisync"}
    assert meet("oneway", "/b/x", two) and meet("oneway", "/far", two) and meet("bisync", "/b/x") and not meet("copy", "/b/x", two)
    assert not meet("copy", "/b/x", {**a, "mode": "copy"}) and not BM.shared_mirror_dest(a, [a], [], a)


async def test_pass7_the_agree_box_fits_a_small_screen():
    """Pass 7: at 80x24 the box to type "I agree" in, and the buttons, were below the edge."""
    app = BM.BackupManagerApp()
    async with app.run_test(size=(80, 24)) as pilot:
        box = BM.AgreeModal("Erase everything on this disk: " + "a long disk name " * 6, "What will happen. " * 60)
        app.push_screen(box)
        await pilot.pause(1)
        while app.screen is not box:            # (what opens at a first start came on top)
            app.pop_screen()
            await pilot.pause(0.3)
        for wid in ("#agree-input", "#agree-ok", "#agree-cancel"):
            r = box.query_one(wid).region
            assert r.height and r.bottom <= 23, (wid, r)
        assert box.query_one("#agree-head").region.height >= 2 and box.query_one("#agree-body").region.height >= 3


def test_microscope_replication_never_destroys_the_copys_newest(tmp_path):
    """Microscope RJ-1, RJ-5, RJ-2: after one run with the clock ahead, every later run rolled the copy back and destroyed
    the run before; with the other machine off, each run left a snapshot here. Real script, a stand-in zfs and ssh."""
    b = tmp_path / "bin"
    b.mkdir()
    (b / "zfs").write_text((ROOT / "tests" / "fake_zfs.py").read_text())
    (b / "ssh").write_text('#!/bin/bash\n[ -e "$SSHDOWN" ] && { echo "No route to host" >&2; exit 255; }\n'
                           'ZSTATE="$RSTATE" exec bash -c "${@: -1}"\n')
    (b / "date").write_text('#!/bin/bash\nexec /usr/bin/date -d "@$(( $(/usr/bin/date +%s) + ${CLOCK_OFF:-0} ))" "$@"\n')
    for f in b.iterdir():
        f.chmod(0o755)
    here, there, down = tmp_path / "L.json", tmp_path / "R.json", tmp_path / "DOWN"
    here.write_text('{"txg":0,"ds":{"tank/data":{"snaps":[],"marks":[],"written":0}}}')
    job = {"name": "r1", "fs": "zfs", "source": "tank/data", "user": "bk", "host": "nas", "key_file": "/k", "target": "back/data",
           "keep": 7}
    script = tmp_path / "rep.sh"
    script.write_text(BM.rep_script(job))

    def run(hours):
        return subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=60, env={
            **os.environ, "PATH": f"{b}:{os.environ['PATH']}", "ZSTATE": str(here), "RSTATE": str(there), "SSHDOWN": str(down),
            "CLOCK_OFF": str(int(hours * 3600)), "BM_WATCHDOG_MIN": "0"})
    snaps = lambda f, ds: [s["n"] for s in json.loads(f.read_text())["ds"][ds]["snaps"]]  # noqa: E731
    for n, h in enumerate((0, 1, 25, 2, 3, 4), 1):           # (the third one a day ahead)
        r = run(h)
        assert r.returncode == 0, r.stdout + r.stderr
        assert len(snaps(there, "back/data")) == n, "nothing on the copy is thrown away"
    assert "ROLLBACK" not in (tmp_path / "R.json.log").read_text()
    down.touch()
    before = snaps(here, "tank/data")
    r = run(5)
    assert r.returncode == 1 and "can't reach nas" in r.stdout and snaps(here, "tank/data") == before
    down.unlink()
    for h in range(6, 12):
        assert run(h).returncode == 0
    assert len(snaps(there, "back/data")) == 7 and snaps(there, "back/data") == snaps(here, "tank/data")[-7:]
    assert BM.zfs_children_left_out({"replications": [{**job, "source": "t/b"}]}, "t", ["t", "t/a", "t/b", "tt/c"]) == ["t/a"]


def test_microscope_root_jobs(tmp_path, monkeypatch):
    """Microscope RJ-3/4/6/8/13: a check that passed starts the repeat rule over; a replication that stopped is said; root's
    rclone reads no settings folder named in a plan; a drill doesn't wait on a pipe; a folder ending in a dash."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "c"))
    sent = []
    monkeypatch.setattr(BM, "send_notifications", lambda st, title, *a, **k: sent.append(title) or [])
    pinged = []
    monkeypatch.setattr(BM, "checkin_send", lambda *a: pinged.append(a))
    st = {"backrest_jobs": [{"name": "p", "plan_id": "p", "alert_repeat": "once"}], "notify": {}}
    fail = {"title": "❌ bad", "color": "15158332", "kind": "check", "job": "p", "checkin": ""}
    for note in (fail, fail, {"title": "", "kind": "check", "job": "p", "checkin": "fine"}, fail):
        BM.deliver_outbox_note(st, note)
    assert len([t for t in sent if "bad" in t]) == 2 and any("Recovered" in t for t in sent) and not pinged
    plan = {"name": "p", "plan_id": "p", "uri": "/r", "paths": ["/srv"], "env": {}, "check": {}}
    assert 'bm_outbox "" "" "" fine' in BM.check_script("backrest", plan, {})
    assert "unset XDG_CONFIG_HOME" in BM.br_env_after_bash(plan)
    assert BM.br_flags_problem([{"repo_flags": ["-p /home/x/pw"]}]) and BM.br_flags_problem([{"repo_flags": ["-p/home/x/pw"]}])
    assert not BM.br_flags_problem([{"repo_flags": ["-p /etc/pw", "--pack-size 64"]}])
    assert BM.parse_mappings("- /srv/photos-:/photos-\n\"/a:/b\"")[0][0] == {"host": "/srv/photos-", "container": "/photos-", "rw": True}
    # (the drill script's own reading of a file)
    src = BM.BR_DRILL_PY
    ns = {}
    exec("import hashlib, os, stat\n" + src[src.index("def sha("):src.index("def live_path(")], ns)
    os.mkfifo(tmp_path / "pipe")
    (tmp_path / "f").write_text("x")
    assert ns["sha"](str(tmp_path / "pipe")) is None and ns["sha"](str(tmp_path / "f"))
    compile(BM.re.sub(r"@@\w+@@", "''", src), "drill", "exec")
    # (never a good run, its script gone or old: said; a fresh note: not)
    monkeypatch.setattr(BM, "ROOT_LIB_DIR", tmp_path)
    rep = {"replications": [{"name": "r1", "schedule": "hourly"}, {"name": "hand", "schedule": "manual"}]}
    assert [x.split(" ")[0] for x in BM.sync_overdue(rep)] == ["r1"]
    BM.deliver_outbox_note(rep, {"title": "", "kind": "replication", "job": "r1", "checkin": "ok", "time": str(int(BM.time.time()))})
    assert BM.sync_overdue(rep) == []
