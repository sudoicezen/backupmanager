"""Helper files (decided 2026-12-18): a job's folders and lists in plain files beside its script, read by bash, never
quoted into it. These check the shared pieces every job type uses."""
import subprocess

AWKWARD = ["/data/Photos (2024)", "/data/it's \"quoted\"", "/data/$HOME and $(date)", "/data/back\\slash",
           "/data/ leading and trailing ", "/data/#not a comment", "-starts-with-a-dash", "/data/star*?[x]",
           "/data/tab\there", "/data/ünï cødé", "/data/a;b&c|d`e`"]


def read_back(bm, tmp_path, text: bytes | None, check="") -> subprocess.CompletedProcess:
    f = tmp_path / "list"
    if text is not None:
        f.write_bytes(text)
    script = bm.BM_READ_LIST_BASH + f'''
X=(stale entry)
bm_read_list X "$1" || exit 7
{check}
(( ${{#X[@]}} )) && printf '%s\\0' "${{X[@]}}"; true
'''
    return subprocess.run(["bash", "-c", script, "bash", str(f)], capture_output=True)


def test_every_awkward_name_comes_back_exactly(bm, tmp_path):
    names = AWKWARD + ["/data/not-utf8-\udcff-byte"]
    r = read_back(bm, tmp_path, bm.helper_text(names).encode("utf-8", "surrogateescape"))
    assert r.returncode == 0, r.stderr
    got = [x.decode("utf-8", "surrogateescape") for x in r.stdout.split(b"\0")[:-1]]
    assert got == names


def test_a_missing_list_stops_and_never_keeps_the_old_values(bm, tmp_path):
    r = read_back(bm, tmp_path, None)
    assert r.returncode == 7 and b"missing" in r.stderr and not r.stdout


def test_an_empty_list_is_empty_and_windows_line_ends_are_dropped(bm, tmp_path):
    r = read_back(bm, tmp_path, b"")
    assert r.returncode == 0 and r.stdout == b""
    r = read_back(bm, tmp_path, b"/a b\r\n/c\r\n")
    assert r.stdout.split(b"\0")[:-1] == [b"/a b", b"/c"]


def test_a_name_with_a_line_break_is_refused_with_a_way_out(bm):
    assert bm.line_break_problem(AWKWARD) == ""
    msg = bm.line_break_problem(["/ok", "/data/Holiday\nPhotos"])
    assert "Holiday⏎Photos" in msg and "mv '/data/Holiday\nPhotos' '/data/Holiday Photos'" in msg, msg
    assert bm.line_break_problem(["/x\r"]) and bm.line_break_problem(["\n"])
    try:
        bm.helper_text(["/a\nb"])
    except ValueError:
        pass
    else:
        raise AssertionError("helper_text wrote a name with a line break")


def test_helper_files_are_written_before_the_script_and_private(bm, tmp_path, monkeypatch):
    order = []
    real = bm.put_file
    monkeypatch.setattr(bm, "put_file", lambda p, d, mode=0o600, **k: order.append(str(p)) or real(p, d, mode, **k))
    script = tmp_path / "scripts" / "photos.sh"
    script.parent.mkdir()
    ok, err = bm.write_job_files(script, "#!/bin/bash\n", {"sources": "/a\n", "excludes": ""})
    assert ok, err
    assert order == [str(tmp_path / "scripts/photos.sources"), str(tmp_path / "scripts/photos.excludes"), str(script)]
    assert (script.with_suffix(".sources").stat().st_mode & 0o777) == 0o600 and (script.stat().st_mode & 0o777) == 0o755
    # a helper that can't be written: the script isn't either (the old one keeps running with its old lists)
    script.write_text("old\n")
    monkeypatch.setattr(bm, "put_file", lambda p, d, mode=0o600, **k: (_ for _ in ()).throw(OSError(28, "No space left")))
    ok, err = bm.write_job_files(script, "new\n", {"sources": "/b\n"})
    assert not ok and "No space left" in err and script.read_text() == "old\n"


def test_root_helper_files_go_through_roots_installer_first(bm, tmp_path, monkeypatch):
    got = []
    monkeypatch.setattr(bm, "_sudo_install_bytes", lambda data, dest, mode, keep_bak="": got.append((str(dest), mode)) or (True, ""))
    ok, _ = bm.write_job_files(tmp_path / "bm-sync-x.sh", "#!/bin/bash\n", {"sources": "/a\n"}, root=True)
    assert ok and got == [(str(tmp_path / "bm-sync-x.sources"), 0o600), (str(tmp_path / "bm-sync-x.sh"), 0o755)]


def test_restic_src_empty_skip_from_its_list_matches_the_old_one(bm, tmp_path):
    """The "folder emptied" check's leave-outs, built by the script from the same excludes file restic reads, are the
    ones the app used to quote into the script — for every kind of exclude, and Kopia's way too."""
    srcs = ["/data/Photos (2024)/", "/srv/x"]
    excl = ["*.tmp", "node_modules", "/data/Photos (2024)/cache/", "/data/Photos (2024)/$HOME and $(date)", "/elsewhere/y",
            "rel/path", "/", "it's \"q\"", "#hash", "star*?[x]"]
    job = {"sources": srcs, "excludes": bm.excl_text(excl)}
    for engine in ("restic", "kopia"):
        old = bm.src_empty_skip_bash(job, engine)
        new = bm.src_empty_skip_list_bash(engine)
        dump = 'printf "%s\\0" "${SRC_EMPTY_SKIP[@]}"; printf "|\\0"; printf "%s\\0" "${SRC_EMPTY_PRUNE[@]}"'
        a = subprocess.run(["bash", "-c", old + "\n" + dump], capture_output=True).stdout
        pre = 'SOURCE_DIRS=(); EXCLUDES=(); mapfile -t SOURCE_DIRS < "$1"; mapfile -t EXCLUDES < "$2"\n'
        (tmp_path / "s").write_text(bm.helper_text(srcs))
        (tmp_path / "e").write_text(bm.helper_text(bm.excl_list(job["excludes"])))
        b = subprocess.run(["bash", "-c", pre + new + "\n" + dump, "bash", str(tmp_path / "s"), str(tmp_path / "e")], capture_output=True).stdout
        assert a == b and b"Photos (2024)/cache" in b, (engine, a, b)


def test_restic_job_with_a_line_break_in_a_name_is_refused_when_saved(bm, monkeypatch):
    monkeypatch.setattr(bm, "run_systemctl_user", lambda *a, **k: (True, ""))
    job = {"name": "lb", "source": "/data/a", "sources": ["/data/a", "/data/Holiday\nPhotos"], "repo": "/r", "password_file": "/p"}
    ok, msg = bm.generate_restic_backup_files(job, {"restic_jobs": [job]})
    assert not ok and "Holiday⏎Photos" in msg
    assert not (bm.SCRIPTS_DIR / "restic-backup-lb.sh").exists() and not (bm.SCRIPTS_DIR / "restic-backup-lb.sources").exists()


def test_restic_helper_files_go_and_move_with_the_job(bm, monkeypatch):
    monkeypatch.setattr(bm, "run_systemctl_user", lambda *a, **k: (True, ""))
    job = {"name": "hf", "source": "/data/a", "sources": ["/data/a"], "repo": "/r", "password_file": "/p", "schedule": "manual"}
    st = {"restic_jobs": [job], "backup_jobs": [], "backrest_jobs": [], "syncs": []}
    assert bm.generate_restic_backup_files(job, st)[0]
    paths = {x["path"] for x in bm.job_artifacts(st, "restic", job)["files"]}
    assert {str(p) for p in bm.restic_helper_paths("hf")} <= paths
    bm.rename_backup_job(st, "restic", job, "hf2")
    assert not any(p.exists() for p in bm.restic_helper_paths("hf"))
    assert bm.generate_restic_backup_files(job, st)[0] and all(p.exists() for p in bm.restic_helper_paths("hf2"))
    bm.remove_restic_job_files("hf2", job)
    assert not any(p.exists() for p in bm.restic_helper_paths("hf2"))
    # an emptied list of folders (a power cut right after it was saved) is found; an empty excludes list is normal
    assert bm.generate_restic_backup_files(job, st)[0]
    bm.restic_helper_paths("hf2")[0].write_text("")
    assert [r["path"] for r in bm.emptied_files(st)] == [str(bm.restic_helper_paths("hf2")[0])]


def test_config_backup_carries_every_backup_jobs_lists_and_the_kit_lets_them_back(bm, tmp_path):
    """A restic or Borg script restored from a config backup without its lists stops every run ("save the job again")."""
    import re as _re
    bm.SCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
    made = []
    for e in ("restic", "borg"):
        (bm.SCRIPTS_DIR / f"{e}-backup-docs.sh").write_text("#!/bin/bash\n")
        for x in bm.BACKUP_LIST_SUFFIXES:
            p = bm.SCRIPTS_DIR / f"{e}-backup-docs{x}"
            p.write_text("/data\n")
            made.append(p)
    got = {f["path"] for f in bm.collect_config_files({})}
    assert {str(p) for p in made} <= got, sorted({str(p) for p in made} - got)
    assert all(bm._cfgbak_allowed_dest("scripts", p) for p in made)
    assert not bm._cfgbak_allowed_dest("scripts", bm.SCRIPTS_DIR / "other-thing.repos")
    # the restore kit holds the same list (it runs without the app)
    kit = _re.search(r"^BACKUP_LISTS = (\(.*\))$", bm.RESTORE_KIT_SH, _re.M)
    assert kit and eval(kit[1]) == bm.BACKUP_LIST_SUFFIXES


def test_what_is_still_quoted_into_scripts_comes_back_exactly_in_bash(bm):
    """After the helper files, a few app-made values are still written into scripts (labels, root's remote map, the check script):
    each through one quoting style. Every awkward name must come back from real bash exactly as it went in."""
    import shlex
    names = AWKWARD + ["/data/two\nlines", "/data/!bang", "/data/'single'", "/data/\\$(x)"]
    for v in names:
        for script in (f'x="{bm._bash_dq(v)}"', f"x={shlex.quote(v)}"):
            r = subprocess.run(["bash", "-c", script + '; printf %s "$x"'], capture_output=True, text=True)
            assert r.stdout == v, (script, r.stdout, v)
    # the shield pairs use $'…'
    job = {"id": "x", "source": "/data/it's (1) $x", "dest": "/srv/b\\c", "dests": ["/srv/b\\c"], "trigger": "cron-root"}
    vr = bm.sync_shield_vr(job)
    r = subprocess.run(["bash", "-c", "bm_shielded() { printf %s \"$BM_SHIELD_PAIRS\"; }\n" + vr + "bm_vr"], capture_output=True, text=True)
    assert all(p in r.stdout for p in ("/data/it's (1) $x::", "/srv/b\\c::")), r.stdout


def test_an_agreed_root_syncs_reading_commands_run_wherever_they_stand(bm, tmp_path):
    """The upgrade drill, 2026-12-18: "NAME=value bm_shielded rclone …" after another word (bm_into FILE all …) was taken for a
    program's name: every agreed root sync failed with exit 127 after the update. Now it's one command, and nothing else is used."""
    import re as _re
    job = {"id": "r", "label": "r", "source": "/data/it's (1) $x", "dest": "/srv/b", "dests": ["/srv/b"], "mode": "oneway",
           "trigger": "cron-root", "root_reads_user": True, "schedule": "0 3 * * *"}
    for tool in ("rclone", "rsync"):
        for view in (False, True):
            j = {**job, "tool": tool, "snap_view": view}
            s = bm.render_sync_script({"syncs": [j]}, j, tmp_path / "r.sh")
            lines = s.splitlines()
            fns = _re.search(r"^bm_into\(\) \{.*?^\}$", s, _re.M | _re.S)[0] + "\n" + next(ln for ln in lines if ln.startswith("bm_vr() {"))
            r = subprocess.run(["bash", "-c", f'bm_shielded() {{ echo "$BM_SHIELD_PAIRS"; "$@"; }}\n{fns}\nJOURNAL_STREAM="" bm_into {tmp_path}/o all bm_vr '
                                'echo "a  b"; echo "rc=$?"; echo "left=${BM_SHIELD_PAIRS:-none}"'], capture_output=True, text=True)
            assert r.stdout == "rc=0\nleft=none\n", r.stdout + r.stderr
            out = (tmp_path / "o").read_text()
            assert "/data/it's (1) $x::" in out and out.endswith("a  b\n")
            # each command that reads goes through it, and never as "NAME=value command" again
            assert [ln for ln in lines if "BM_SHIELD_PAIRS=$'" in ln and not ln.startswith("bm_vr() {")] == []
            assert sum(f"bm_vr {tool}" in ln for ln in lines) >= 3
            assert f'bm_into "$DRY{"F" if tool == "rsync" else ""}" all bm_vr {tool} ' in s      # (what it would delete is counted through it too)
