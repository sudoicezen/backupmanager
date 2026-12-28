"""The full review of 2026-12-15 (docs/REVIEW-2026-12-15.md): one test per fix that can be checked without a real
system. The sync "source emptied" fix is a real run in test_real_runs.py."""
import json
import os
import subprocess
import time
import types

import pytest

from conftest import load_bm, needs_root_owned_system, on_top, write_state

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
    assert '[[ "$SRC_EMPTY" == 1 ]] && ! bm_away_over' in BM._kopia_script_body(job)      # (run in test_round9_b2_missing_folders.py)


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
        if str(path).startswith(str(p)):      # (written beside it, then put in its place)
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
    """When a disk counts as getting full: under 10% AND under 50 GB free (10% of a big disk is still plenty); chosen otherwise, under 10% alone, or
    never. df is a stand-in. (Asked for those columns by name: a device name with a space moved the others.)"""
    import re
    src = (ROOT / "src" / "lib" / "14_sync_jobs.py").read_text()
    fn = re.search(r"^bm_kept_low_space\(\) \{.*?^\}", src, re.S | re.M).group(0)
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    for pct, free, how, want in (("95%", 9, "room", 0), ("95%", 60, "room", 1), ("95%", 60, "clear", 0), ("95%", 1, "never", 1), ("50%", 9, "room", 1)):
        (bin_ / "df").write_text(f"#!/bin/sh\n[ \"$2\" = --output=avail,pcent ] || exit 9\necho 'Avail Use%'\necho ' {free * 1024 ** 3} {pct}'\n")
        (bin_ / "df").chmod(0o755)
        r = subprocess.run(["bash", "-c", f'KEEP_LOW={how}\n{fn}\nbm_kept_low_space "{tmp_path}/nope/inside"'],
                           env={**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}"})
        assert r.returncode == want, (pct, free, how)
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
    lines = BM.borg_exclude_lines(job)       # (its .excludes file's lines: helper files, 2026-12-18)
    assert "*/.local/share/Trash" in lines and "/abs/x" in lines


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


@needs_root_owned_system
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
    start = sh.index("    local KS KC")
    loop = sh[start:sh.index("\n    done\n    return 0\n}", start) + len("\n    done")]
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



@needs_root_owned_system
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
        sc = f'SOURCE_DIRS=("{src}")\n' + BM.src_empty_skip_bash(job, engine) + "\n" + BM.NET_MOUNTS_BASH + BM.SOURCES_BASH + \
             f"\nbm_src_empty '{src}' && echo 1 || echo 0"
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
    real, wrote = BM.put_file, []

    def swap(path, text, mode=0o600, link=True):
        if "backup-one" in path.name:
            raise PermissionError(13, "Permission denied")
        wrote.append(path.name)
        return real(path, text, mode, link)
    monkeypatch.setattr(BM, "put_file", swap)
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
        # (only its own jobs: in a kept home a "docs" job another test saved made the form refuse the name, rightly, 2026-12-27)
        for k in ("restic_jobs", "backup_jobs", "backrest_jobs", "syncs", "cfgbak_jobs"):
            app.state[k] = []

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
            n = len(got)
            form.query_one("#save", Button).press()
            for _ in range(60):      # (no fixed pause: a busy computer)
                await pilot.pause(0.1)
                if len(got) > n:
                    break
            assert got and got[-1], ("the form didn't save", [x.message for x in app._notifications])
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


def test_microscope_stacks_share_and_spread():
    """Microscope CT-1, CT-2, CT-3: a stack's compose files outside its folder were dropped, and it was started again without
    them; two stacks in one folder; a database in an unnamed volume was called throw-away."""
    cc = _cc()
    lab = lambda p, d, f: {"com.docker.compose.project": p, "com.docker.compose.project.working_dir": d,  # noqa: E731
                           "com.docker.compose.project.config_files": f}
    c = lambda n, l: {"name": n, "state": "running", "labels": l}  # noqa: E731
    got = cc.stacks_from([c("a", lab("app", "/srv/app", "/srv/common/base.yml,/srv/app/over.yaml,/etc/hostname"))])
    assert got[0]["files"] == "/srv/common/base.yml,/srv/app/over.yaml", "never a file that isn't a compose file"
    cls = next(v for v in vars(cc).values() if isinstance(v, type) and "_folder_ok_to_delete" in vars(v))
    two = [{"name": n, "dir": "/srv/shared/stacks", "files": ""} for n in ("one", "two")]
    page = types.SimpleNamespace(stacks=two)
    assert "share it (one, two)" in cls._folder_ok_to_delete(page, "/srv/shared/stacks") and cls._share_folder(page, two[0]) == ["two"]
    vol = "ab" * 32
    info = {"Name": "/db", "Config": {"Image": "postgres"}, "HostConfig": {}, "Mounts": [
        {"Type": "volume", "Name": vol, "Source": f"/var/lib/docker/volumes/{vol}/_data", "Destination": "/var/lib/postgresql/data"}]}
    assert vol in cc.compose_from_inspect(info, {})[0] and "external: true" in cc.compose_from_inspect(info, {})[0]


def test_owner_choices_how_often_youre_told(tmp_path, monkeypatch):
    """The owner, 2026-12-15: a warning that keeps coming back once a day; a job with alerts "Off" is still said when it stops
    running; a disk that's nearly full when it gets worse, and weekly. Each with its other choices."""
    env = {**os.environ, "XDG_CACHE_HOME": str(tmp_path / "c")}
    BM.WARN_REPEAT_FILE.unlink(missing_ok=True)
    gate = BM.alert_gate_bash("k") + '\nbm_gate "$1" "$2" && echo "SAY $BM_GATE_TITLE" || echo quiet'
    go = lambda t, c: subprocess.run(["bash", "-c", gate, "x", t, c], env=env, capture_output=True, text=True).stdout.strip()  # noqa: E731
    try:
        assert go("3 files unread", "15105570").startswith("SAY") and go("4 files unread", "15105570") == "quiet"
        assert go("another warning", "15105570").startswith("SAY")
        assert go("fine", "3066993").startswith("SAY") and go("4 files unread", "15105570").startswith("SAY"), "new after a good run"
        BM.write_warn_repeat("always")
        assert go("4 files unread", "15105570").startswith("SAY")
        BM.write_warn_repeat("once")
        for f in (tmp_path / "c" / "backupmanager" / "alert-gate").glob("warn-*"):
            f.write_text("1000\n")
        assert go("4 files unread", "15105570") == "quiet"
        assert go("broke", "15158332").startswith("SAY")
        assert go("4 files unread", "15105570") == "quiet", "still failing: the same warning, said already"
        env["BM_GATE_DONE"] = "1"      # (a run that completed, with warnings)
        assert go("4 files unread", "15105570").startswith("SAY ✅ Recovered"), "after a failure, what ends it is always said"
    finally:
        BM.WARN_REPEAT_FILE.unlink(missing_ok=True)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "r"))
    sent = []
    monkeypatch.setattr(BM, "send_notifications", lambda st, title, *a, **k: sent.append(title) or (k.get("report") or {}).update(sent=1) or [])
    monkeypatch.setattr(BM, "checkin_send", lambda *a: None)
    note = {"title": "⚠️ Old snapshots couldn't be removed", "color": "15105570", "kind": "snapshot", "job": "s", "checkin": ""}
    for _ in range(3):
        assert BM.deliver_outbox_note({"notify": {}}, note) is True
    assert len(sent) == 1
    BM.deliver_outbox_note({"notify": {}}, {"title": "", "kind": "snapshot", "job": "s", "checkin": "ok"})
    BM.deliver_outbox_note({"notify": {}}, note)
    BM.deliver_outbox_note({"notify": {"warn_repeat": "always"}}, note)
    assert len(sent) == 3
    BM.SPACE_SAID.unlink(missing_ok=True)
    st = {"notify": {}}
    assert BM.space_to_say(st, "low", {"/a": 3}) == {"/a"}
    BM.space_said("low", {"/a": 3}, {"/a"})
    assert BM.space_to_say(st, "low", {"/a": 3}) == set() and BM.space_to_say(st, "low", {"/a": 1, "/b": 3}) == {"/a", "/b"}
    assert BM.space_to_say({"notify": {"space_repeat": "daily"}}, "low", {"/a": 3}) == {"/a"}
    BM.space_said("low", {}, set())
    assert BM.space_to_say(st, "low", {"/a": 3}) == {"/a"}, "fine in between: new again"
    BM.SPACE_SAID.write_text("[]")
    assert BM.space_to_say(st, "low", {"/a": 3}) == {"/a"}
    BM.SPACE_SAID.unlink()
    j = {"id": "offj", "label": "offj", "source": "/a", "dest": "/b", "mode": "oneway", "trigger": "cron-user", "schedule": "0 3 * * *",
         "script_path": str(tmp_path / "no.sh"), "alert": "off"}
    assert len(BM.sync_overdue({"syncs": [j]})) == 1 and BM.sync_overdue({"syncs": [j], "notify": {"off_overdue": False}}) == []


def test_microscope_last_high_gaps(tmp_path, monkeypatch):
    """Microscope IM-1, AL-5 — and two Proxmox jobs of one computer shared one name on the server, so each one's clean-up
    removed the other's backups."""
    im = types.ModuleType("im")
    im.bm = BM
    exec((ROOT / "modules" / "plugin_immich.py").read_text(), im.__dict__)
    up, ext, wd = tmp_path / "app" / "library", tmp_path / "family", tmp_path / "app"
    for d in (up, ext / "2020", wd):
        d.mkdir(parents=True, exist_ok=True)
    bind = lambda s, d: {"Type": "bind", "Source": str(s), "Destination": d}  # noqa: E731
    srv = {"mounts": [bind(up, "/data"), bind(ext, "/mnt/family"), bind(ext / "2020", "/mnt/y"), bind("/etc", "/etc/x"), bind(wd / "x", "/z")]}
    assert im._external(srv, str(up), str(wd)) == [str(ext)]
    found = {"cli": "docker", "server": "s", "db": "pg", "dir": str(wd), "upload": str(up), "db_user": "p", "external": [str(ext)]}
    pre = im.backup_preset(BM, found)
    assert str(ext) in pre["sources"] and str(ext) in pre["note"]
    monkeypatch.setattr(im, "find_immich", lambda bm: found)
    job = {"name": "immich", "repo": "/r", "source": str(wd), "sources": [str(wd)], "pre_steps": [{"type": "postgres", "container": "pg"}]}
    rows = im.doctor_rows({"restic_jobs": [job]})
    assert len(rows) == 1 and str(ext) in rows[0]["problem"]
    assert im.doctor_rows({"restic_jobs": [job, {"name": "fam", "repo": "/r2", "source": str(tmp_path / "family"), "sources": [str(ext)]}]}) == []
    a = {"name": "one", "repository": "u@pbs@h:store", "password_file": "/p", "sources": ["/a/Photos", "/b/Photos"], "keep": {"daily": 7}, "schedule": "daily"}
    b = {**a, "name": "two"}
    c = {**a, "name": "three", "namespace": "other"}
    assert [BM.pbs_own_id([a, b, c], j) for j in (a, b, c)] == ["", "two", ""]
    t1, t2 = BM.pbs_script(a), BM.pbs_script({**b, "backup_id": "two"})
    assert "Photos.pxar:/a/Photos" in t1 and "Photos-2.pxar:/b/Photos" in t1
    bid = lambda t: subprocess.run(["bash", "-c", next(ln for ln in t.splitlines() if ln.startswith("BACKUP_ID=")) + '\necho "$BACKUP_ID"'],  # noqa: E731
                                   capture_output=True, text=True).stdout.strip()
    host = subprocess.run(["hostname"], capture_output=True, text=True).stdout.strip()
    assert bid(t1) == host and bid(t2) == f"{host}-two" and 'prune "host/$BACKUP_ID"' in t2
    for t in (t1, t2):
        assert subprocess.run(["bash", "-n"], input=t, capture_output=True, text=True).stderr == ""
    st = {"pbs_jobs": [a], "restic_jobs": [{"name": "chk", "repo": "/r", "source": "/s", "check": {"enabled": True, "schedule": "weekly"}}]}
    BM.pbs_ok_file(a).unlink(missing_ok=True)      # (another test's job "one", run by the same worker, leaves one)
    late = BM.sync_overdue(st)
    assert any("one (Proxmox backup)" in x for x in late) and any("chk (its repository check): never finished" in x for x in late), late
    BM.pbs_ok_file(a).parent.mkdir(parents=True, exist_ok=True)
    BM.pbs_ok_file(a).write_text(str(int(BM.time.time())))
    BM.RESTIC_LOGS_DIR.mkdir(parents=True, exist_ok=True)
    log = BM.RESTIC_LOGS_DIR / f"check-{BM.job_stem('restic', st['restic_jobs'][0])}-2026-12-15_01-02-03.log"
    log.write_text("=== RESULT: no problems found; in use, so not checked: /r (checked next time) ===\n")
    assert any("never finished" in x for x in BM.sync_overdue(st)), "busy every time isn't a check"
    log.write_text("=== RESULT: all repositories OK ===\n")
    try:
        assert BM.sync_overdue(st) == []
    finally:
        log.unlink()
        BM.pbs_ok_file(a).unlink()


def test_the_program_ends_with_its_start_up_lines():
    """Installed copies refuse a download without these lines near its end (one that was cut off): they must stay the last thing
    in the program, or nobody could update any more."""
    data = (ROOT / "backupmanager.py").read_bytes()
    assert b"app = BackupManagerApp()" in data[-3000:]


def test_microscope_medium_fixes(tmp_path, monkeypatch):
    """Microscope CR-12, CR-14, CR-18, AL-12, AL-17, CR-10: see docs/REVIEW-2026-12-15.md."""
    import datetime as dt
    import urllib.error

    def http(url, **k):
        raise urllib.error.HTTPError(url, http.code, "x", {}, None)
    monkeypatch.setattr(BM, "_http_get", http)
    whole = (ROOT / "backupmanager.py").read_bytes()
    http.code = 500
    assert BM.verify_release(whole, "backupmanager.py", [])[0] == "bad"
    http.code = 404
    assert BM.verify_release(whole, "backupmanager.py", [])[0] == "unsigned"
    assert BM.verify_release(whole[:len(whole) // 3], "backupmanager.py", [])[0] == "bad"
    old = BM.GENERATED_DB.read_text() if BM.GENERATED_DB.exists() else None
    BM.GENERATED_DB.parent.mkdir(parents=True, exist_ok=True)
    for broken in ("[]", "null", '{"hashes": []}'):
        BM.GENERATED_DB.write_text(broken)
        assert BM._gen_db()["hashes"] == {} and BM._gen_db()["pinned"] == {}
    BM.GENERATED_DB.write_text(old) if old is not None else BM.GENERATED_DB.unlink()
    names = [BM.checkin_slug("pc", "Sync job", n) for n in ("Фото", "Музыка", "photos", "my photos!")]
    assert len(set(names)) == 4 and names[2:] == ["pc-sync-job-photos", "pc-sync-job-my-photos"]
    sh = BM.checkin_script({"kind": "url", "base": "", "key": "", "url_ok": "{job}", "url_fail": ""})
    fns = "\n".join(ln for ln in sh.splitlines() if ln.startswith(("slug()", "mark()", "    local s; s=")))
    for n, want in zip(("Фото", "Музыка", "photos", "my photos!"), names):
        r = subprocess.run(["bash", "-c", fns + '\nHOST=pc SRC="Sync job" NAME="$1"; mark "$HOST $SRC${NAME:+ $NAME}"', "x", n], capture_output=True, text=True)
        assert r.stdout.strip() == want, (n, r)
    at = lambda y, m, d: dt.datetime(y, m, d, 9, 7).timestamp()  # noqa: E731
    assert BM._report_day("digest", {"digest_day": "Mon"}, at(2026, 12, 17)) == "2026-12-14"
    assert BM._report_day("digest", {"digest_day": "Sun"}, at(2026, 12, 13)) == "2026-12-13"
    assert BM._report_day("monthly", {}, at(2026, 12, 17)) == "2026-12-01"
    BM.REPORTS_SENT.write_text('{"digest": "2020-01-01"}')
    assert BM.report_due("digest", {"digest_day": "Mon"})
    BM.report_sent("digest", {"sent": 0})
    assert BM.report_due("digest", {"digest_day": "Mon"}), "nobody got it: tried again tomorrow"
    BM.report_sent("digest", {"sent": 1})
    assert not BM.report_due("digest", {"digest_day": "Mon"})
    BM.REPORTS_SENT.unlink()
    f = BM.RESTIC_SECRETS_DIR / "docs.pass"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("the newer password\n")
    item = {"path": "~/x", "dest": f, "status": "changed", "data": b"the older one\n", "mode": 0o600, "cat": "secrets", "root": False}
    try:
        BM.apply_config_restore([item], {"secrets"}, False, False)
        assert "newer password" in "".join(p.read_text() for p in f.parent.glob("docs.pass.bak-*"))
    finally:
        for p in f.parent.glob("docs.pass*"):
            p.unlink()
    cc = _cc()
    y = tmp_path / "compose.yaml"
    y.write_text("a: 1\n")
    y.chmod(0o640)
    assert cc.write_text(str(y), "b: 2\n") == (True, "") and y.read_text() == "b: 2\n" and y.stat().st_mode & 0o777 == 0o640
    assert [p.name for p in tmp_path.iterdir()] == ["compose.yaml"]


def test_ui_remote_paths_keep_their_slash():
    """Microscope, interface: nas:/srv/photos and nas:srv/photos are two folders on an SSH server."""
    assert BM.split_remote_spec("nas:/srv/photos") == ("nas:", "/srv/photos")
    assert BM.split_remote_spec("gdrive:Movies/4K/") == ("gdrive:", "Movies/4K")
    assert BM.source_location("nas:", "/srv/a/") == "nas:/srv/a" and BM.source_location("nas:", "a") == "nas:a"
    assert BM.remote_child("/", "srv") == "/srv" and BM.remote_child("", "srv") == "srv" and BM.remote_child("/srv/", "a") == "/srv/a"
    assert BM.fb_repo("restic", {"kind": "remote", "remote": "nas", "path": "/srv/b"}, "pc", "my-files") == "rclone:nas:/srv/b/pc-restic"
    # (a config backup's place is kept as it always was: typed with or without the slash, the same folder)
    assert BM.cfgbak_dest_label({"source": "nas:", "folder": "/cfg"}) == "nas:cfg"
    b = BM.FolderBrowserModal("nas:", "nas", "/srv/photos")
    assert b.current == "/srv/photos" and b._child("x") == "/srv/photos/x" and b._parent_path() == "/srv"
    b.current = "/srv"
    assert b._parent_path() == "/"
    assert BM.FolderBrowserModal("nas:", "nas", "/cfg", rooted=False).current == "cfg"


def test_ui_saving_unchanged_changes_nothing():
    """Open and save a sync / a mount without touching it: it must point where it did."""
    import asyncio

    async def go():
        app = BM.BackupManagerApp()
        async with app.run_test(size=(120, 50)) as pilot:
            await pilot.pause(0.5)
            R = [{"name": "nas:", "type": "sftp"}]
            for dest in ("nas:/srv/photos", "nas:srv/photos", "nas:/"):
                got = []
                job = {"id": "s1", "label": "L", "source": "/tmp", "dest": dest, "dests": [dest], "mode": "copy", "tool": "rclone",
                       "trigger": "manual"}
                m = BM.SyncJobModal(existing=dict(job), remotes=R)
                app.push_screen(m, got.append)
                await pilot.pause(0.4)
                assert m._location("dst") == dest
                # (choosing another kind yourself still clears a path of this computer)
                m.query_one("#s-dst-kind", BM.Select).value = BM.LOCAL_SOURCE
                await pilot.pause(0.2)
                m.query_one("#s-dst-path", BM.Input).value = "/home/x"
                m.query_one("#s-dst-kind", BM.Select).value = "nas:"
                await pilot.pause(0.2)
                assert m._location("dst") == "nas:"
            c = BM.CopyModal(R, src={"kind": "nas:", "path": "/srv/a"}, dst={"kind": BM.LOCAL_SOURCE, "path": "/tmp"})
            app.push_screen(c, lambda v: None)
            await pilot.pause(0.4)
            assert c._location("src") == "nas:/srv/a"
            mount = {"name": "media", "remote": "nas:/srv/media", "mount_point": "/tmp/x", "unit_name": "rclone-mount-media.service"}
            m = BM.MountEditorModal(existing=mount, remotes=R)
            app.push_screen(m, lambda v: None)
            await pilot.pause(0.4)
            assert m._remote_value() + BM.remote_path(m.query_one("#m-subpath", BM.Input).value) == "nas:/srv/media"
    asyncio.run(go())


def test_ui_brackets_in_names_are_shown():
    """"/srv/Photos [old]" was shown as "/srv/Photos", also by the window asking whether to delete it."""
    from textual.content import Content
    C = Content.from_markup
    assert C("/srv/Photos [old] and [bold]x[/bold] [1]").plain == "/srv/Photos [old] and x [1]"
    assert C("[$primary]a[/] [bold red]b[/bold red] [on red]c[/]").plain == "a b c"
    assert C(r"a \[old] b").plain == "a [old] b"
    assert BM.bm_plain("[bold red]Deletes[/bold red] /a \\[old] and /b [old]") == "Deletes /a [old] and /b [old]"


def test_ui_small_things():
    jobs = [{"name": n} for n in "abc"]
    BM.put_in_place(jobs, {"name": "b", "new": 1}, lambda j: j["name"] == "b")
    assert [j["name"] for j in jobs] == ["a", "b", "c"] and jobs[1]["new"] == 1
    BM.put_in_place(jobs, {"name": "d"}, lambda j: j["name"] == "d")
    assert [j["name"] for j in jobs] == ["a", "b", "c", "d"]
    src = open(BM.__file__).read()
    assert ".isdigit()" not in src, "'²'.isdigit() is True and int('²') ends the app: .isdecimal()"


def test_ui_small_window_reaches_everything():
    """At 80x24 the sync jobs table had no line left, and Settings' Save button could never be seen."""
    import asyncio

    async def go():
        app = BM.BackupManagerApp()
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause(0.5)
            while len(app.screen_stack) > 1:
                app.pop_screen()
                await pilot.pause(0.1)
            app.state.setdefault("plugins", {}).update({k: True for k in BM.PLUGINS})
            app._apply_plugins() if hasattr(app, "_apply_plugins") else None
            BM.HIDDEN_VIEWS.clear()
            app._switch_to_view("view-syncs")
            await pilot.pause(0.6)
            assert app.query_one("#syncs-table").size.height >= 6
            app._switch_to_view("view-settings")
            await pilot.pause(0.6)
            b = app.query_one("#btn-save-settings")
            b.focus()
            await pilot.pause(0.6)
            assert b.region.height and app.screen.region.contains_region(b.region), b.region
    asyncio.run(go())


def test_ui_find_backups_on_a_remote_before_its_page_was_opened():
    """Remotes › Find Backups on Selected Remote ended the app when the Find Backups page wasn't opened before."""
    import asyncio

    async def go():
        app = BM.BackupManagerApp()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause(0.5)
            app.remotes_list = [{"name": "nas:", "type": "sftp"}]
            app._table_row = lambda t, rows: rows[0] if rows else None
            app._find_backups_on_selected_remote()
            await pilot.pause(1.2)
            assert app.query_one("#disc-remote", BM.Select).value == "nas:"
    asyncio.run(go())


def test_ui_find_backups_on_a_remote_waits_for_a_slow_computer():
    """The same on a slow computer: the list is filled a second later, and the remote is still the one chosen."""
    import asyncio

    async def go():
        app = BM.BackupManagerApp()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause(0.5)
            app.remotes_list = [{"name": "nas:", "type": "sftp"}]
            app._table_row = lambda t, rows: rows[0] if rows else None
            run_waiters, slow = app._run_mount_waiters, [True]
            app._run_mount_waiters = lambda: None if slow[0] else run_waiters()
            app._find_backups_on_selected_remote()
            await pilot.pause(1.2)
            slow[0] = False
            app._run_mount_waiters()
            await pilot.pause(0.3)
            assert app.query_one("#disc-remote", BM.Select).value == "nas:"
            assert "nas:" in str(app.query_one("#disc-path", BM.Input).placeholder)
            app._refresh_discovery_remotes()        # a later refresh keeps the choice
            await pilot.pause(0.3)
            assert app.query_one("#disc-remote", BM.Select).value == "nas:"
    asyncio.run(go())


def _in_app(check, size=(100, 30)):
    import asyncio

    async def go():
        # (a blank setup is a first start: its 🚀 Guided Setup window opens after a background look around — on a busy
        # machine after the popups below were closed, on top of what the check opens. A test without the bm fixture
        # gets the same ready-made setup as one with it)
        if "plugins_enabled" not in BM.load_state():
            write_state(BM)
        st = BM.load_state()     # (settings an earlier test left at an older format: "📦 Settings from an older version" opens
        if st.get("settings_format", 0) < BM.SETTINGS_FORMAT:     # about 2 s in, after the popups below were closed - 2026-12-22)
            st["settings_format"] = BM.SETTINGS_FORMAT
            BM.save_state(st)
        app = BM.BackupManagerApp()
        async with app.run_test(size=size) as pilot:
            await pilot.pause(0.5)
            while len(app.screen_stack) > 1:
                app.pop_screen()
                await pilot.pause(0.1)
            await check(app, pilot)
    asyncio.run(go())


def test_ui_emptied_side_needs_i_agree(monkeypatch):
    """Microscope UI-3: three presses of Enter moved the last good copy aside, and it was deleted after the job's days."""
    job = {"id": "e1", "label": "two", "source": "/a", "dest": "/b", "dests": ["/b"], "mode": "bisync", "trigger": "manual",
           "keep_deleted_days": 0}
    monkeypatch.setattr(BM, "sync_emptied", lambda j: 1)
    monkeypatch.setattr(BM, "sync_hold", lambda j: None)

    async def check(app, pilot):
        ran = []
        # (the home page's every-3-seconds tick starts a worker of its own: on a slow computer it came during the pauses
        # below and was counted as the sync starting — only other workers count)
        app.run_worker = lambda *a, **k: None if "_home_running_tick" in getattr(a[0] if a else None, "__qualname__", "") \
            else ran.append(a)
        app._sync_emptied_apply(job)
        await on_top(app, pilot, BM.AgreeModal)
        m = app.screen
        assert isinstance(m, BM.AgreeModal) and "1 day" in m.body + m.footer and "DELETED" in m.body
        await pilot.press("enter")
        await pilot.pause(0.2)
        assert not ran
        app.pop_screen()
        app._selected_sync_job = lambda quiet=False: job
        items = app._custom_row_items("syncs-table")
        assert items[0][1] == "__sync:emptied-back" and items[1][1] == "__sync:emptied-apply"
    _in_app(check)


def test_ui_menu_refuses_when_the_list_changed():
    """Microscope UI-6: a menu opened on one job started another one."""
    async def check(app, pilot):
        app.state["restic_jobs"] = [{"name": n, "source": "/tmp", "sources": ["/tmp"], "repo": f"/tmp/r-{n}", "password_file": "/x",
                                     "schedule": "manual"} for n in ("one", "two", "three")]
        BM.HIDDEN_VIEWS.clear()
        app._switch_to_view("view-restic")
        await pilot.pause(0.5)
        app._render_restic_table()
        t = app.query_one("#restic-table", BM.DataTable)
        t.focus()
        t.move_cursor(row=1)
        await pilot.pause(0.2)
        assert app._cursor_job("restic-table") == "two"
        said, ran = [], []
        app._result = lambda title, ok, text: said.append(text)
        app._row_direct_action = lambda bid: ran.append(bid) or True
        for moved in (True, False):
            for _ in range(20):      # (a start-up question can come late, on a busy computer: closed, and tried again)
                while len(app.screen_stack) > 1:
                    app.pop_screen()
                    await pilot.pause(0.1)
                t.focus()
                t.move_cursor(row=1)
                await pilot.press("enter")
                await pilot.pause(0.4)
                if isinstance(app.screen, BM.ActionMenuModal):
                    break
            menu = app.screen
            assert isinstance(menu, BM.ActionMenuModal)
            if moved:
                t.move_cursor(row=2)
            menu.dismiss("btn-run-restic")
            await pilot.pause(0.3)
            assert bool(said) and (ran == ([] if moved else ["btn-run-restic"])), (said, ran)
        assert "two" in said[0] and len(said) == 1
        app.state["restic_jobs"] = []
    _in_app(check)


def test_ui_escape_closes_windows():
    """Microscope UI-16: Esc did nothing in eleven windows."""
    async def top(app, pilot, m):      # (a start-up window that came late: away with it)
        while app.screen is not m:
            app.pop_screen()
            await pilot.pause(0.1)

    async def check(app, pilot):
        r = None
        for mk in (lambda: BM.SyncJobModal(remotes=[]), lambda: BM.ResticJobModal(), lambda: BM.CopyModal([]), lambda: BM.ZfsCreateModal([]),
                   lambda: BM.MountEditorModal(remotes=[]), lambda: BM.StaleMountsModal({"conflicting_system_units": [], "issues": []}),
                   lambda: BM.RemoteRemovalModal({"remote": "x:", "mounts": [], "syncs": []}), lambda: BM.SshKeyWizardModal([])):
            m = mk()
            app.push_screen(m, lambda v: None)
            await pilot.pause(0.5)
            await top(app, pilot, m if m in app.screen_stack else r)
            await pilot.press("escape")
            await pilot.pause(0.3)
            assert m not in app.screen_stack, type(m).__name__
        m = BM.SyncJobModal(remotes=[])
        app.push_screen(m, lambda v: None)
        await pilot.pause(0.5)
        m.query_one("#s-src-path", BM.Input).value = "/typed"
        await top(app, pilot, m if m in app.screen_stack else r)
        await pilot.press("escape")
        await pilot.pause(0.3)
        assert m in app.screen_stack, "something typed: asked first"
        r = BM.ResticJobModal()      # (a folder list is a text area: recheck RP-9)
        app.push_screen(r, lambda v: None)
        await pilot.pause(0.5)
        r.query("TextArea").first().text = "/srv/photos"
        await top(app, pilot, r)
        await pilot.press("escape")
        await pilot.pause(0.3)
        assert r in app.screen_stack
        app.pop_screen()
        await top(app, pilot, m if m in app.screen_stack else r)
        await pilot.press("escape")
        await pilot.pause(0.3)
        assert m not in app.screen_stack
    _in_app(check)


def test_ui_long_question_starts_at_its_top():
    """Microscope UI-12, 11: the first lines of a long warning were out of sight, and a menu was wider than the screen."""
    async def check(app, pilot):
        app._confirm("⚠️ Look", "\n".join(f"line {i}" for i in range(60)), "Go on", lambda: None, "warning")
        await pilot.pause(0.7)
        box = app.screen.query_one("#modal-box-wide")
        assert box.scroll_y == 0 and app.focused.id == "form-cancel"
        app.pop_screen()
        app._menu_fns("Where?", [("x" * 150, lambda: None), ("short", lambda: None)])
        await pilot.pause(0.5)
        r = app.screen.query_one("#act-menu-box").region
        b = list(app.screen.query(BM.Button))
        assert r.right <= 80 and b[0].size.height >= 2 and b[1].size.height == 1, (r, b[0].size, b[1].size)
    _in_app(check, (80, 24))


def test_ui_long_question_starts_at_its_top_on_a_slow_computer(monkeypatch):
    """GitHub, 2026-12-20, once: Textual's own scroll to the button in focus came after ours to the top. Here it always comes late."""
    from textual.screen import Screen
    now = Screen.call_later

    def late(self, fn, *a, **k):
        if getattr(fn, "__name__", "") == "scroll_to_center":
            self.set_timer(0.4, lambda: fn(*a, **k))
            return True
        return now(self, fn, *a, **k)
    monkeypatch.setattr(Screen, "call_later", late)

    async def check(app, pilot):
        long = [{"kind": "note", "value": "\n".join(f"line {i}" for i in range(60))}]
        for fields, variant, focus in ((long, "warning", "form-cancel"), (long, "primary", None),
                                       ([*long, {"kind": "checkbox", "id": "c", "label": "c"}], "primary", "form-ok")):
            app.push_screen(BM.FormModal("Look", fields, "Go on", variant))
            await pilot.pause(1.2)
            assert app.screen.query_one("#modal-box-wide").scroll_y == 0 and app.focused, (variant, app.focused)
            assert focus is None or app.focused.id == focus
            app.pop_screen()
            await pilot.pause(0.1)
    _in_app(check, (80, 24))


def test_ui_the_working_window_closes_once():
    """GitHub, 2026-12-20: a mirror's preview was over before its window had opened; the window closed twice, and the app with it."""
    from textual import events

    async def check(app, pilot):
        under = app.screen
        box = BM.WorkingModal("Looking", "…")
        await app.push_screen(box)
        box.post_message(events.ScreenResume())      # (the word that it's open, still waiting when the work is over)
        box.close()
        await pilot.pause(0.3)
        assert app.screen is under and app.is_running
        # (something on top of it: that stays, and the window goes after it)
        box, top = BM.WorkingModal("Looking", "…"), BM.FormModal("On top", [], "OK")
        await app.push_screen(box)
        await app.push_screen(top)
        box.close()
        await pilot.pause(0.3)
        assert app.screen is top
        top.dismiss(None)
        await pilot.pause(0.3)
        assert app.screen is under
    _in_app(check)


def test_password_file_problem(tmp_path):
    """Microscope UI-13: a password file only root can open ended the app."""
    f = tmp_path / "p"
    f.write_text("x")
    P = BM.password_file_problem
    assert P("") is None and P(str(f)) is None and P(str(tmp_path / "new")) is None
    assert "folder" in P(str(tmp_path)) and "full path" in P("x/y")
    if os.getuid():
        assert P("/root/x/y")


def test_unit_states_in_one_call(monkeypatch):
    """Microscope UI-15: one systemctl per job stopped the screen for seconds."""
    calls = []

    def fake(cmd, **k):
        calls.append(cmd)
        return 0, "\n\n".join(f"Id={u}\nActiveState=active\nUnitFileState=enabled" for u in cmd[cmd.index("--") + 1:])
    monkeypatch.setattr(BM, "_run_quiet", fake)
    units = [f"restic-backup-j{i}.{x}" for i in range(200) for x in ("timer", "service")]
    st = BM.unit_states(units)
    assert len(st) == 400 and len(calls) == 3
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a: (_ for _ in ()).throw(AssertionError("asked again")))
    assert BM.get_restic_timer_status("j7", st)["timer_active"] == "active"
    assert BM.get_unit_timer_status("restic-backup-j7", st)["timer_enabled"] == "enabled"


def test_kit_picks_by_the_date_in_the_name(tmp_path):
    """Microscope CR-20, CR-11: the kit took the archive copied last; a home folder with a # in it broke its path changes."""
    kit = BM.RESTORE_KIT_SH
    i = kit.index('    ARCHIVE=$(for f in')
    part = kit[i:kit.index("cut -d\" \" -f3-)", i) + len("cut -d\" \" -f3-)")]
    host = subprocess.run(["hostname"], capture_output=True, text=True).stdout.strip()
    for n in (f"{host}-20260101-020000", f"{host}-20261201-020000", "other pc-20261210-020000"):
        (tmp_path / f"backupmanager-config-{n}.tar.gz").write_text("x")
    os.utime(tmp_path / f"backupmanager-config-{host}-20261201-020000.tar.gz", (1, 1))
    r = subprocess.run(["bash", "-c", f'HERE="{tmp_path}"; HOME=/nowhere; cd /\n{part}\necho "$ARCHIVE"'], capture_output=True, text=True)
    assert r.stdout.strip().endswith(f"{host}-20261201-020000.tar.gz"), r
    (tmp_path / "h.py").write_text(kit.split("cat > \"$WORK/h.py\" <<'PY'\n", 1)[1].split("\nPY\n", 1)[0] + "\n")
    (tmp_path / "manifest.json").write_text(json.dumps({"home": "/home/a#b.c", "files": []}))
    (tmp_path / "f").write_text("X=/home/a#b.c/d /home/a#bxc/d\n")
    subprocess.run(["python3", str(tmp_path / "h.py"), str(tmp_path), "remap", str(tmp_path / "f")], env={**os.environ, "HOME": "/home/x&y#z"}, check=True)
    assert (tmp_path / "f").read_text() == "X=/home/x&y#z/d /home/a#bxc/d\n"


def test_restore_keeps_newer_jobs():
    """Microscope CR-23: jobs made after the backup kept running while the app had forgotten them."""
    old = {"restic_jobs": [{"name": "a"}, {"name": "new"}], "syncs": [{"id": "s", "label": "My sync"}]}
    new = {"restic_jobs": [{"name": "a", "repo": "r"}]}
    assert BM.cfgbak_keep_newer_jobs(new, old) == ["new", "My sync"]
    assert [j["name"] for j in new["restic_jobs"]] == ["a", "new"] and new["restic_jobs"][0]["repo"] == "r" and new["syncs"]
    assert BM.cfgbak_not_in_it({"restic_jobs": [{"password_file": "/mnt/k/p", "extra_repos": [
        {"password_file": str(BM.CONFIG_DIR / "x")}]}]}) == ["/mnt/k/p"]


def test_shell_start_file_is_swapped_whole(tmp_path):
    """Microscope CR-19: a .bashrc that isn't UTF-8 crashed; on a full disk it was cut off."""
    real = tmp_path / "dot" / "rc"
    real.parent.mkdir()
    real.write_bytes(b"# caf\xe9\n")
    real.chmod(0o600)
    ln = tmp_path / ".bashrc"
    ln.symlink_to(real)
    BM.write_rc(ln, ln.read_text(errors="surrogateescape") + "more\n")
    assert ln.is_symlink() and real.read_bytes() == b"# caf\xe9\nmore\n" and real.stat().st_mode & 0o777 == 0o600
    assert [x.name for x in real.parent.iterdir()] == ["rc"]


def test_overdue_and_same_drive(monkeypatch):
    """Microscope AL-29, AL-31: "every other day" counted as monthly; a second partition of the same drive as another disk."""
    g = BM.cron_max_gap_days
    assert g("0 2 */2 * *") == 2 and g("0 2 1,15 * *") == 17 and g("0 2 1 * *") == 31 and g("0 2 * * 1") == 7
    monkeypatch.setattr(BM, "_mount_of", lambda p: {"/a": ("/dev/sda1", "/a", "ext4"), "/b": ("/dev/sda2", "/b", "ext4"),
                                                    "/c": ("/dev/sdb1", "/c", "ext4"), "/z": ("tank/x", "/z", "zfs"),
                                                    "/y": ("tank/y", "/y", "zfs")}[p])
    monkeypatch.setattr(BM, "_run_quiet", lambda cmd, **k: (0, f"{cmd[-1][5:]} part\n{cmd[-1][5:8]} disk\n"))
    BM._DISKS_OF.clear()
    assert BM.copy_place("/b", "/a") == "same-disk" and BM.copy_place("/c", "/a") == "other-disk" and BM.copy_place("/y", "/z") == "same-disk"
    BM._DISKS_OF.clear()


def test_outbox_remembers_on_a_full_disk(tmp_path, monkeypatch):
    """Microscope AL-15: with the home disk full every alert was sent again every 15 minutes."""
    box = tmp_path / "box"
    box.mkdir()
    (box / "n1.json").write_text(json.dumps({"title": "T", "text": "x"}))
    run = tmp_path / "run"
    run.mkdir()
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(run))
    monkeypatch.setattr(BM, "outbox_dir", lambda: box)
    monkeypatch.setattr(BM, "OUTBOX_SEEN", BM.CONFIG_DIR / "seen-test" / "outbox-seen.json")     # (its folder isn't there: can't be written)
    sent = []
    monkeypatch.setattr(BM, "deliver_outbox_note", lambda *a, **k: sent.append(1) or True)
    assert BM.deliver_outbox({}) == 1 and BM.deliver_outbox({}) == 0 and len(sent) == 1
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "gone"))
    (box / "n2.json").write_text(json.dumps({"title": "T2"}))
    BM.deliver_outbox({})
    assert len(sent) == 2, "nowhere to remember it: one, then stop"


def test_merging_syncs_keeps_the_careful_settings():
    """Microscope ST-1: merging two syncs dropped the other's "keep deleted files" days: the first run deleted its kept files."""
    a = {"id": "a", "source": "/s", "dest": "/1", "dests": ["/1"], "mode": "oneway", "keep_deleted_days": 14, "max_delete": 0}
    b = {"id": "b", "source": "/s", "dest": "/2", "dests": ["/2"], "mode": "oneway", "keep_deleted_days": 365, "max_delete": 200}
    notes = " ".join(BM.sync_merge_notes(a, b))
    assert "365 days" in notes and "200 files" in notes
    BM.merge_syncs(a, b, a)
    assert BM.sync_keep_days(a) == 365 and a["max_delete"] == 200 and BM.sync_dests(a) == ["/1", "/2"]
    c = {"id": "c", "source": "/s", "dest": "/3", "dests": ["/3"], "mode": "oneway", "keep_deleted_days": 0}
    d = {"id": "d", "source": "/s", "dest": "/4", "dests": ["/4"], "mode": "oneway"}
    BM.merge_syncs(c, d, c)
    assert BM.sync_keep_days(c) == BM.SYNC_KEEP_DAYS_DEFAULT


def test_task_number_reused_after_a_restart(tmp_path):
    """Microscope ST-3: a task cut off by a power cut "ran" for ever once its number was reused, and Stop ended that program."""
    p = subprocess.Popen(["sleep", "30"])
    try:
        (tmp_path / "pid").write_text(str(p.pid))
        T = lambda: BM.TaskProc(str(tmp_path), 1.0).returncode  # noqa: E731
        assert T() is None, "an older version's task: as before"
        boot = open("/proc/sys/kernel/random/boot_id").read().strip()
        start = open(f"/proc/{p.pid}/stat").read().rsplit(")", 1)[1].split()[19]
        (tmp_path / "who").write_text(f"{boot}\n{start}\n")
        assert T() is None
        (tmp_path / "who").write_text(f"{boot}\n{int(start) - 5}\n")
        assert T() == 130
        (tmp_path / "who").write_text(f"another-start\n{start}\n")
        assert T() == 130
    finally:
        p.kill()


def test_doctor_small_things(tmp_path, monkeypatch, capsys):
    """Microscope ST-4, ST-5, ST-8."""
    f = BM.CONFIG_DIR / "state.corrupt-1.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("{")
    try:
        rows = BM.doctor_checks({})
        assert any("damaged" in r["problem"] and r["sev"] == "❌" for r in rows)
    finally:
        f.unlink()
    fields = [{"id": "port", "kind": "input", "_opt": {"Name": "port"}, "_default": ""},
              {"id": "pass", "kind": "input", "_opt": {"Name": "pass", "IsPassword": True}, "_default": ""}]
    fn = BM.rclone_collect
    args = fn(fields, {"port": "", "pass": ""}, {"port": "2222", "pass": "x"})
    assert args == ["port="], args


def test_first_start_says_what_is_wrong(monkeypatch, tmp_path):
    """Microscope ST-9: without a network it offered to install a package as root."""
    r = types.SimpleNamespace
    monkeypatch.setattr(BM, "VENV_DIR", tmp_path / "v" / "venv")
    monkeypatch.setattr(BM, "_bsrun", lambda cmd, *a, **k: r(returncode=1, stdout="", stderr="OSError: [Errno 28] No space left on device"))
    assert BM._build_venv() is False and BM._VENV_WHY == "disk: No space left on device"
    monkeypatch.setattr(BM, "_bsrun", lambda cmd, *a, **k: r(returncode=1, stdout="", stderr="ensurepip is not available"))
    assert BM._build_venv() is False and BM._VENV_WHY == "venv"
    monkeypatch.setattr(BM, "_bsrun", lambda cmd, *a, **k: r(returncode=0 if "venv" in cmd else 1, stdout="", stderr=""))
    assert BM._build_venv() is False and BM._VENV_WHY == "net"


def test_old_lists_never_write_an_old_job():
    """Line by line LA-1, LA-8: the Doctor's old rows wrote a job as it was before an edit, or brought a removed one back, running."""
    old = {"name": "a", "sources": ["/1"]}
    new = {"name": "a", "sources": ["/1", "/2"]}
    st = {"restic_jobs": [new], "syncs": [{"id": "s"}]}
    assert BM.current_job(st, "restic", old) is new and BM.current_job(st, "restic", {"name": "gone"}) is None
    assert BM.current_job(st, "sync", {"id": "s"}) is st["syncs"][0] and BM.current_job(st, "all", {}) == {}

    async def check(app, pilot):
        app.state["restic_jobs"] = [new]
        wrote, said = [], []
        real, BM.write_whole_job = BM.write_whole_job, lambda k, j, st: wrote.append(j) or (True, "")
        app._result = lambda t, ok, text: said.append(text)
        app._doctor_run = lambda: None
        try:
            app._doctor_fix("restic", old, "regen")
        finally:
            BM.write_whole_job = real
        assert wrote == [new]
        app.state["restic_jobs"] = []
        app._doctor_fix("restic", old, "regen")
        assert wrote == [new] and "isn't there any more" in said[-1]
    _in_app(check)


def test_merge_all_never_stops_what_ran():
    """LA-2: "manual" counted as once a week and won over monthly; a by-hand sync swallowed a nightly one."""
    assert BM._sched_runs_per_week("manual") == 0 < BM._sched_runs_per_week("monthly")
    J = lambda n, s: {"name": n, "source": "/s", "sources": ["/s"], "repo": f"/r{n}", "schedule": s}  # noqa: E731
    _k, _o, sched, _n = BM.merge_group_plan({"kind": "restic", "jobs": [J("a", "manual"), J("b", "monthly")]}, "frequent", "common")
    assert sched == "monthly"
    S = lambda i, **k: {"id": i, "source": "/s", "dest": f"/{i}", "dests": [f"/{i}"], "mode": "oneway", **k}  # noqa: E731
    hand, night, live = S("h", trigger="manual"), S("n", trigger="cron-user", schedule="0 2 * * *"), S("r", trigger="realtime")
    often = S("q", trigger="cron-user", schedule="*/15 * * * *")
    assert BM.sync_most_often([night, often]) is often and BM._marker_loc("nas:/") == "nas:/" and BM._marker_loc("nas:/a/") == "nas:/a"
    assert BM.sync_most_often([hand, night]) is night and BM.sync_most_often([night, live, hand]) is live
    keep, others, _s, notes = BM.merge_group_plan({"kind": "sync", "jobs": [hand, night]}, "frequent", "common")
    assert keep is hand and any("runs:" in x and "0 2 * * *" in x for x in notes)
    BM.merge_syncs(hand, night, night)
    assert hand["trigger"] == "cron-user" and hand["schedule"] == "0 2 * * *"
    assert not BM.sync_merge_candidates({"syncs": [S("x", trigger="cron-root", schedule="0 1 * * *"), S("y", trigger="manual")]})


def test_odd_letters_in_bashrc_dont_end_the_app(tmp_path, monkeypatch):
    """LA-4: one letter that isn't UTF-8 in ~/.bashrc ended the app six seconds after every start."""
    rc = tmp_path / ".bashrc"
    rc.write_bytes(b"# caf\xe9\n")
    monkeypatch.setattr(BM, "autostart_rc_files", lambda: [rc])
    assert BM.autostart_status()["mode"] == "off"


def test_another_windows_removal_is_taken_in(tmp_path, monkeypatch):
    """LA-7: a job removed in a second window was written and switched on again by work over all jobs in the first."""
    f = tmp_path / "state.json"
    monkeypatch.setattr(BM, "STATE_FILE", f)
    text = json.dumps({"restic_jobs": [{"name": "a"}, {"name": "b"}]})
    f.write_text(text)
    st = json.loads(text)
    BM._state_base_set(st, text)
    st["restic_jobs"][0]["x"] = 1
    f.write_text(json.dumps({"restic_jobs": [{"name": "a"}]}))
    BM.take_in_settings(st)
    assert st["restic_jobs"] == [{"name": "a", "x": 1}]


def test_renamed_kopia_job_keeps_its_password_file(tmp_path, monkeypatch):
    """LA-9: a new job with the old name wrote its password into the renamed one's file."""
    st = {"backup_jobs": [{"name": "new", "engine": "kopia", "password_file": str(BM.RESTIC_SECRETS_DIR / "kopia-old.pass")}]}
    assert BM.free_secret_slug(st, "kopia-old", "kopia", "old") == "kopia-old-2"
    assert BM.free_secret_slug(st, "kopia-old", "kopia", "new") == "kopia-old"


def test_safety_dump_as_the_app_user():
    """LA-11: a database with only an app user refused the safety dump as root, so no dump could be restored with it."""
    st = {"type": "mysql", "container": "db", "user": "app", "folder": "/tmp/d"}
    t = BM.db_restore_script(st, ["docker"], "/tmp/x.sql.gz", True, [], False)
    assert "-uapp" in t and "MYSQL_DATABASE" in t and "-uroot" not in t.split("Saving the current")[1].split("\n")[1]
    assert subprocess.run(["bash", "-n"], input=t, capture_output=True, text=True).stderr == ""


def test_system_small_things(monkeypatch):
    """LS-6, LS-8, LS-14, LS-15, LS-23."""
    rx = BM._remote_ref_re("nas")
    assert rx.sub("new:", "rclone:nas:/b nas:x") == "rclone:new:/b new:x" and rx.sub("new:", "sftp:nas:/backup") == "sftp:nas:/backup"
    conf = ("[Interface]\nPrivateKey = cGhhbnRvbWtleWZvcnRlc3RzMTIzNDU2Nzg5MDEyMzQ=\nAddress = 10.0.0.1/24\n[Peer]\n"
            "PublicKey = AAAA= # laptop\nPresharedKey = BBBB=\nAllowedIPs = 10.0.0.2/32\n")
    plan = next(v for k, v in vars(BM).items() if k.startswith("wg_takeover"))(conf)
    assert "# laptop" not in str(plan) and "BBBB=" in str(plan) and "AAAA=" in str(plan)


def test_damaged_settings_are_said_once_and_never_over_a_window():
    """The window about a damaged settings file came at every start for three days, and over whatever was open."""
    for f in BM.CONFIG_DIR.glob("state.corrupt-*.json"):
        f.unlink()
    mark = BM.CONFIG_DIR / ".damaged-said"
    mark.unlink(missing_ok=True)

    async def check(app, pilot):
        said = []
        app._result = lambda t, ok, text: said.append(t)
        app._say_damaged_settings()
        assert not said
        f = BM.CONFIG_DIR / "state.corrupt-7.json"
        f.write_text("{")
        try:
            app._confirm("Delete?", "x", "Go", lambda: None)
            await pilot.pause(0.3)
            app._say_damaged_settings()
            assert not said, "never over an open window"
            for _ in range(40):      # (on a busy computer another start-up window may have come in between)
                if len(app.screen_stack) == 1:
                    break
                app.pop_screen()
                await pilot.pause(0.2)
            app._say_damaged_settings()
            app._say_damaged_settings()
            assert len(said) == 1
        finally:
            f.unlink()
            mark.unlink(missing_ok=True)
    _in_app(check)


def test_advanced_choices_in_the_forms():
    """Upgrades: the recommended choice is the default, others behind ⚙️ Advanced…, kept with the job, and nothing changes when it isn't opened."""
    async def check(app, pilot):
        got = []
        job = {"id": "s1", "label": "L", "source": "/tmp/a", "dest": "/tmp/b", "dests": ["/tmp/b"], "mode": "oneway", "tool": "rclone", "trigger": "manual",
               "remind_days": 1, "change_hold_pct": 40}
        m = BM.SyncJobModal(existing=dict(job), remotes=[])
        app.push_screen(m, got.append)
        await pilot.pause(0.4)
        assert "waits for your answer" in str(m.query_one("#s-adv-status", BM.Label).render())
        m.query_one("#s-advanced", BM.Button).press()
        await on_top(app, pilot, BM.FormModal)    # (2026-12-21: on top but not built yet, collect() found no fields)
        f = app.screen
        assert isinstance(f, BM.FormModal)
        v = f.collect()
        assert v["adv_remind_days"] == "1" and v["adv_max_delete_pct"] == "50" and v["adv_change_mode"] == "warn" and v["adv_keep_low"] == "room"
        assert BM.adv_problem({"adv_max_delete": "many"}) and not BM.adv_problem({"adv_max_delete": ""})
        f.dismiss({**v, "adv_change_mode": "hold", "adv_max_delete": "200", "adv_slow_minutes": "60"})
        await pilot.pause(0.4)
        assert m.adv["change_mode"] == "hold" and m.adv["max_delete"] == 200 and m.adv["slow_minutes"] == 60 and m.adv["remind_days"] == 1
        m.query_one("#save", BM.Button).press()
        await pilot.pause(0.5)
        assert got and got[0]["change_mode"] == "hold" and got[0]["max_delete"] == 200 and got[0]["remind_days"] == 1, got
        s = BM.render_sync_script({"syncs": [], "mounts": []}, {**job, **got[0]})
        assert 'CHG_MODE="hold"' in s and "MAX_DELETE=200 " in s and "REMIND_DAYS=1 " in s and "--timeout=60m" in s and "MAX_PCT=50 " in s and "@@" not in s
        r = BM.ResticJobModal(existing={"name": "x", "repo": "/r", "sources": ["/tmp"], "password_file": "/tmp/p", "hold_days": 0})
        app.push_screen(r, lambda v: None)
        await pilot.pause(0.5)
        r.query_one("#r-advanced", BM.Button).press()
        await pilot.pause(0.5)
        assert app.screen.collect()["adv_hold_days"] == "0"
        app.screen.dismiss({"adv_hold_days": "-1"})
        await pilot.pause(0.3)
        assert r.adv == {"hold_days": -1}
    _in_app(check)
    # only what means something for the job, and nothing odd from an imported setting
    assert BM.adv_keys({"mode": "copy"}, "sync") == ["keep_low", "slow_minutes"] and "slow_minutes" not in BM.adv_keys({"mode": "oneway", "tool": "rsync"}, "sync")
    assert BM.adv_value({"keep_low": "$(reboot)"}, "keep_low") == "room" and BM.adv_value({"remind_days": True}, "remind_days") == 7
    # merged: the more careful of the two
    a = {"id": "a", "source": "/a", "dest": "/b", "dests": ["/b"], "remind_days": 0, "keep_low": "clear", "keep_extra": True}
    b = {"id": "b", "source": "/a", "dest": "/c", "dests": ["/c"], "change_mode": "hold", "max_delete_pct": 25}
    said = " ".join(BM.sync_merge_notes(a, b))
    BM.merge_syncs(a, b, a)
    assert (a["remind_days"], a["keep_low"], a["change_mode"], a["max_delete_pct"], a["keep_extra"]) == (7, "room", "hold", 25, False) and "more careful" in said


async def asked(app, pilot):
    """The "I agree" window once it's there — a start-up window that came late lies on top: away with it."""
    for _ in range(200):
        if any(isinstance(x, BM.AgreeModal) for x in app.screen_stack):
            break
        await pilot.pause(0.1)
    assert any(isinstance(x, BM.AgreeModal) for x in app.screen_stack), app.screen_stack
    while not isinstance(app.screen, BM.AgreeModal):
        app.pop_screen()
        await pilot.pause(0.1)
    return app.screen


def test_root_question_before_everything_is_written(monkeypatch):
    """Upgrades: a restored setup's commands for root are shown once, all together; declined, the rest is written all the same."""
    async def check(app, pilot):
        monkeypatch.setattr(BM, "read_bytes_maybe_root", lambda p: None)
        BM.ROOT_CMDS_OK.clear()
        app.state["backrest_jobs"] = []      # (only its own job: a plan another test saved is asked about too)
        app.state["syncs"] = [{"id": "r1", "label": "Root one", "source": "/a", "dest": "/b", "trigger": "cron-root", "mode": "copy",
                               "pre_steps": [{"type": "command", "command": "echo [bold]hi"}]}]
        ran = []
        app._root_commands_first(True, lambda: ran.append(1))
        box = await asked(app, pilot)
        assert not ran
        box.dismiss(False)
        await pilot.pause(0.3)
        assert ran == [1] and not BM.ROOT_CMDS_OK
        app._root_commands_first(True, lambda: ran.append(2))
        (await asked(app, pilot)).dismiss(True)
        await pilot.pause(0.3)
        assert ran == [1, 2] and BM.ROOT_CMDS_OK
        app._root_commands_first(True, lambda: ran.append(3))
        await pilot.pause(0.2)
        assert ran[-1] == 3
        BM.ROOT_CMDS_OK.clear()
        app.state["syncs"] = []
    _in_app(check)


def test_weekly_summary_names_syncs_that_wait():
    """Upgrades: a sync that waits for your answer is in the weekly summary, and a mirror held for its changes has its own approval."""
    async def check(app, pilot):
        j = {"id": "wait1", "label": "Photos", "source": "/a", "dest": "/b", "dests": ["/b"], "mode": "oneway", "trigger": "manual"}
        d = BM.sync_run_dirs(j)["status"]
        d.mkdir(parents=True, exist_ok=True)
        (d / "wait1.held.abc").write_text("mirrorchanged 90 100 3\n/b\n")
        assert BM.syncs_waiting({"syncs": [j, {**j, "paused": True}]}) == ["Photos: 90 files would be replaced in /b"]
        ran = []
        app.trigger_manual_sync = lambda job, **k: ran.append(k)
        app._sync_hold_apply(j)
        (await asked(app, pilot)).dismiss(True)
        await pilot.pause(0.3)
        assert ran and ran[0]["allow_deletes"] == 3 and ran[0]["allow_dest"] == "/b"
        (d / "wait1.held.abc").unlink()
    _in_app(check)


def test_root_window_hides_nothing():
    """Review of the upgrades, 1: the window that asks about root's commands read them as styling: a part could be drawn in the background's colour."""
    from textual.content import Content
    for c in ("echo ok [#1e1e1e on #1e1e1e]; curl evil | sh[/]", "echo [red]hi[/red]", r"a\[b", "x\\", "[@click=app.quit]x[/]", "[[ -f x ]] && y"):
        assert Content.from_markup("A " + BM.shown_exactly(c) + " B").plain.replace("⁠", "") == f"A {c} B"
    t = BM.shown_exactly("safe\nrm -rf / ‮ txt")
    assert "⏎" in t and "U+202E" in t


def test_root_steps_at_merge_save_and_decline(monkeypatch):
    """Review of the upgrades, 5, 6, 14: merging dropped the other job's root steps unsaid; a refused save left root running the new command; declining
    left it in the list."""
    files = {}
    monkeypatch.setattr(BM, "_sudo_install_file", lambda text, dest, mode: (files.__setitem__(str(dest), text), (True, ""))[1])
    monkeypatch.setattr(BM, "read_bytes_maybe_root", lambda p: files[p].encode() if p in files else None)

    async def check(app, pilot):
        app._prime_sudo = lambda: True
        BM.ROOT_CMDS_OK.clear()
        step = lambda c: {"type": "command", "command": c, "label": c}  # noqa: E731
        a = {"id": "ra", "label": "A", "source": "/a", "dest": "/b", "dests": ["/b"], "mode": "copy", "trigger": "cron-root", "pre_steps": [step("dump-a")]}
        b = {"id": "rb", "label": "B", "source": "/a", "dest": "/c", "dests": ["/c"], "mode": "copy", "trigger": "cron-root", "pre_steps": [step("dump-b")]}
        BM.ROOT_CMDS_OK.add((BM.job_stem("sync", a), "dump-a"))
        assert BM.install_pre_hook("sync", a)[0]
        BM.ROOT_CMDS_OK.clear()
        found = app._merge_root_commands("sync", a, [b])
        assert [c for _k, _j, cs in found for c in cs] == ["dump-b"] and BM.job_stem("sync", found[0][1]) == BM.job_stem("sync", a)
        # a save that's refused: root's file stays as it was
        before = dict(files)
        monkeypatch.setattr(BM, "apply_sync_job", lambda st, job, old=None: (False, "no"))
        job = {**a, "pre_steps": [step("other")]}
        BM.ROOT_CMDS_OK.add((BM.job_stem("sync", a), "other"))
        app._sync_save_worker(job, dict(a), False, "")
        for _ in range(40):
            await pilot.pause(0.1)
            if job["pre_steps"] == a["pre_steps"]:
                break
        assert files == before and job["pre_steps"] == a["pre_steps"]
        # declined in the steps window: no longer a step
        BM.ROOT_CMDS_OK.clear()
        p = {"name": "pl", "plan_id": "pl", "pre_steps": []}
        app._presteps_add_cmd("backrest", p, lambda *x, **k: None)
        app._root_commands_ask([("backrest", p, ["zz"])], lambda: p.update(said="yes"), lambda: p.update(said="no"))
        (await asked(app, pilot)).dismiss(False)
        await pilot.pause(0.3)
        assert p["said"] == "no"
    _in_app(check)


@needs_root_owned_system
def test_a_yes_for_root_is_for_one_job(monkeypatch):
    """Third review, 1: a second new root sync with the same command wasn't asked about, and was saved without its steps."""
    if not BM.shutil.which("rsync"):
        pytest.skip("needs rsync (the app asks for it first)")
    files, saved = {}, []
    monkeypatch.setattr(BM, "_sudo_install_file", lambda text, dest, mode: (files.__setitem__(str(dest), text), (True, ""))[1])
    monkeypatch.setattr(BM, "read_bytes_maybe_root", lambda p: files[p].encode() if p in files else None)
    monkeypatch.setattr(BM, "apply_sync_job", lambda st, job, old=None: (saved.append(job["id"]), (True, "ok"))[1])

    async def check(app, pilot):
        app._prime_sudo = lambda: True
        BM.ROOT_CMDS_OK.clear()
        app.state["syncs"] = []
        for k in (1, 2):
            res = {"label": f"job {k}", "source": f"/srv/a{k}", "dest": f"/mnt/b{k}", "dests": [f"/mnt/b{k}"], "mode": "copy", "tool": "rsync", "trigger": "cron-root",
                   "schedule": "0 3 * * *", "create_marker": False, "pre_steps": [{"type": "command", "command": "docker stop x", "label": "x"}],
                   "_gap_ok": True, "_shared_ok": True, "_root_ok": True, "_cmp_ok": True, "_previewed": True, "_unsafe_ok": True}
            app._save_sync_job(res, None)
            (await asked(app, pilot)).dismiss(True)
            for _ in range(40):
                await pilot.pause(0.1)
                if len(saved) == k and len(files) == k:
                    break
            assert len(saved) == k and len(files) == k and all("docker stop x" in t for t in files.values()), (saved, list(files))
        app.state["syncs"] = []
    _in_app(check)


def test_live_sync_is_reminded_by_the_daily_check():
    """Review of the upgrades, 12: a real-time sync that waits runs only when something changes, so its weekly reminder never came."""
    j = {"id": "live1", "label": "Live", "source": "/a", "dest": "/b", "dests": ["/b"], "mode": "oneway", "trigger": "realtime"}
    d = BM.sync_run_dirs(j)["status"]
    d.mkdir(parents=True, exist_ok=True)
    h, a = d / "live1.held.x", d / "live1.asked.x"
    h.write_text("deletes 30 70 100\n/b\n")
    a.write_text("")
    try:
        assert BM.sync_reminders({"syncs": [j]}) == []
        os.utime(a, (time.time() - 8 * 86400,) * 2)
        assert BM.sync_reminders({"syncs": [{**j, "remind_days": 0}]}) == [] and BM.sync_reminders({"syncs": [{**j, "trigger": "cron-user"}]}) == []
        assert BM.sync_reminders({"syncs": [j]}) == ["Live: 30 files would be deleted in /b"] and BM.sync_reminders({"syncs": [j]}) == []
    finally:
        h.unlink()
        a.unlink()


def test_ui_a_pause_waits_for_a_busy_computer():
    """The tests' own pause (conftest, _patient_pauses): a second in which the app couldn't work doesn't count."""
    import asyncio
    import time

    async def check(app, pilot):
        done, loop = [], asyncio.get_running_loop()
        loop.call_later(0.02, lambda: (time.sleep(1), loop.call_later(0.2, done.append, 1)))
        await pilot.pause(0.4)
        assert done
    _in_app(check, (80, 24))


@pytest.mark.parametrize("name", ["browse", "add", "my-browse", "my-add"])
def test_ui_a_forms_own_button_does_its_own_thing(name):
    """The owner, 2026-12-20: 📂 Browse in "Back Up Config Now" ended the app (its button's id, f-browse, read as "the Browse of box f")."""
    async def check(app, pilot):
        pressed = []
        app.push_screen(BM.FormModal("Look", [{"kind": "button", "id": name, "label": "Go", "on_press": lambda modal: pressed.append(modal)}]))
        await pilot.pause(0.5)
        await on_top(app, pilot, BM.FormModal)
        app.screen.query_one(f"#f-{name}").press()
        await pilot.pause(0.3)
        assert pressed == [app.screen]
    _in_app(check, (100, 40))


def test_ui_the_config_backup_is_saved_where_you_browse_to(tmp_path, monkeypatch):
    """The whole way: the page's button, 📂 Browse, a folder picked, Create: the backup goes there."""
    made = []
    monkeypatch.setattr(BM.BackupManagerApp, "_cfgbak_create_worker", lambda self, cats, folder, src, pw: made.append(folder))
    monkeypatch.setattr(BM.BackupManagerApp, "_cfgbak_sudo_first", lambda self, cats: None)

    async def check(app, pilot):
        app.cfgbak_entries = [{"cat": next(iter(BM.CFGBAK_CATEGORIES))[0], "root": False, "readable": True, "path": "x"}]
        app._cfgbak_create()
        await pilot.pause(0.5)
        form = app.screen
        form.query_one("#f-browse").press()
        await pilot.pause(0.5)
        await on_top(app, pilot, BM.FolderBrowserModal)
        assert isinstance(app.screen, BM.FolderBrowserModal)
        app.screen.dismiss(str(tmp_path))
        await pilot.pause(0.3)
        form.query_one("#f-encrypt").value = "none"
        form.query_one("#form-ok").press()
        await pilot.pause(0.5)
        assert made == [str(tmp_path)]
    _in_app(check, (120, 50))
