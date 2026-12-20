"""Helper files for Borg jobs (2026-12-18), Kopia and tar (2026-12-20): a job's folders, destinations, password files and excludes
are lines of files beside its script (read by bm_read_list), never quoted into it."""
import os
import shutil
import subprocess

import pytest
from test_helper_files import AWKWARD


def _st(job):
    return {"restic_jobs": [], "backup_jobs": [job], "backrest_jobs": [], "syncs": []}


def _job(tmp_path, name="hf", **kw):
    src = tmp_path / "src"
    src.mkdir(exist_ok=True)
    pw = tmp_path / "pw"
    pw.write_text("p\n")
    return {"name": name, "engine": "borg", "source": str(src), "sources": [str(src)], "repo": str(tmp_path / "r"),
            "password_file": str(pw), "keep_daily": 7, "schedule": "manual", **kw}


def test_borg_lists_are_files_beside_the_script_never_in_it(bm, tmp_path, monkeypatch):
    monkeypatch.setattr(bm, "run_systemctl_user", lambda *a, **k: (True, ""))
    srcs = ["/data" + n if not n.startswith("/") else n for n in AWKWARD]
    job = _job(tmp_path, sources=srcs, source=srcs[0], excludes="\n".join(["*.iso", "#odd/one", "/data/Photos (2024)/cache"]),
               extra_repos=[{"repo": "ssh://nas/./b o r g", "password_file": "/k/it's.pass"}])
    ok, msg = bm.generate_engine_backup_files(job, _st(job))
    assert ok, msg
    script = bm.backup_script_path("borg", "hf")
    text = script.read_text()
    for n in srcs + ["b o r g", "it's.pass", "Photos (2024)/cache"]:
        assert n.strip() not in text, n
    read = lambda k: bm.helper_path(script, k).read_text().split("\n")[:-1]  # noqa: E731
    assert read("sources") == srcs
    assert read("repos") == [str(tmp_path / "r"), "ssh://nas/./b o r g"]
    assert read("passfiles") == [str(tmp_path / "pw"), "/k/it's.pass"]
    assert read("crumbdests") == [str(tmp_path / "r"), ""]
    assert read("excludes") == ["*.iso", "fm:#odd/one", "*/#odd/one", "/data/Photos (2024)/cache"]
    assert "-name" in read("emptyskip") and "*.iso" in read("emptyskip")
    for k in bm.BORG_HELPERS:
        assert (bm.helper_path(script, k).stat().st_mode & 0o777) == 0o600, k
    assert (script.stat().st_mode & 0o777) == 0o700        # (as before: it reads the password file)
    assert subprocess.run(["bash", "-n", str(script)]).returncode == 0
    # the script's own reading gives back each list exactly
    head = text[:text.index("LOG_DIR=")]
    probe = head + '\nprintf "%s\\0" "${SOURCE_DIRS[@]}"; printf "|%s|" "$TARGET_DISPLAY" "$BM_LIST_FAIL"'
    r = subprocess.run(["bash", "-c", probe], capture_output=True)
    got = r.stdout.split(b"\0")
    assert [x.decode() for x in got[:-1]] == srcs
    assert got[-1].decode() == f"|{tmp_path / 'r'}, ssh://nas/./b o r g|||"   # (TARGET_DISPLAY, then BM_LIST_FAIL: empty)


def test_a_missing_or_empty_list_stops_the_run_and_says_so(bm, tmp_path, monkeypatch):
    monkeypatch.setattr(bm, "run_systemctl_user", lambda *a, **k: (True, ""))
    job = _job(tmp_path)
    assert bm.generate_engine_backup_files(job, _st(job))[0]
    script = bm.backup_script_path("borg", "hf")
    bm.helper_path(script, "sources").unlink()
    r = subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 1 and "list file(s) are missing, empty or can't be read: sources" in r.stdout, r.stdout + r.stderr
    assert "sources is missing" in r.stderr
    bm.helper_path(script, "sources").write_text("")
    r = subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 1 and "sources (it lists no folder)" in r.stdout
    assert bm.generate_engine_backup_files(job, _st(job))[0]
    bm.helper_path(script, "excludes").unlink()
    r = subprocess.run(["bash", str(script), "--list"], capture_output=True, text=True, timeout=60)
    assert r.returncode == 1 and "excludes" in r.stdout


def test_names_borg_cant_take_are_refused_when_saved(bm, tmp_path, monkeypatch):
    monkeypatch.setattr(bm, "run_systemctl_user", lambda *a, **k: (True, ""))
    job = _job(tmp_path, "refused", sources=["/data/Holiday\nPhotos"])
    ok, msg = bm.generate_engine_backup_files(job, _st(job))
    assert not ok and "line break" in msg and "mv " in msg
    assert not bm.backup_script_path("borg", "refused").exists() and not bm.helper_path(bm.backup_script_path("borg", "refused"), "sources").exists()
    job = _job(tmp_path, "refused", sources=["/data/caf\udce9"])        # (a name in Latin-1 on disk: not UTF-8)
    ok, msg = bm.generate_engine_backup_files(job, _st(job))
    assert not ok and "UTF-8" in msg and "folder it's in" in msg
    job = _job(tmp_path, "refused", excludes="/data/x/caf\udce9")
    assert "UTF-8" in bm.generate_engine_backup_files(job, _st(job))[1]
    assert bm.borg_names_problem(["/data/ünï cødé", *AWKWARD], "*.iso") == ""
    assert bm.borg_names_problem(["/ok"], "", ["/r"], ["/p\n"])
    for engine in ("kopia", "tar"):      # (not UTF-8: these take it)
        job = _job(tmp_path, "refused", engine=engine, sources=["/data/Holiday\nPhotos"])
        ok, msg = bm.generate_engine_backup_files(job, _st(job))
        assert not ok and "line break" in msg and not bm.backup_script_path(engine, "refused").exists()
        assert bm.engine_names_problem({**job, "sources": ["/data/caf\udce9"]}) == ""


def test_borg_exclude_lines_mean_what_the_command_line_meant(bm):
    lines = bm.borg_exclude_lines({"excludes": "#tmp/x\nbuild\n/abs/#y\nre:^a#b$\n"})
    assert lines == ["fm:#tmp/x", "*/#tmp/x", "*/build", "/abs/#y", "re:^a#b$"]
    # a folder you pick whose name ends in a space (an exclude line is stripped) or holds a line break: exactly that one
    assert bm.path_as_exclude("borg", "/d/trail ") == r"re:^d/trail\ $"
    assert bm.path_as_exclude("borg", "/d/a\nb") == r"re:^d/a\x0ab$"
    assert bm.path_as_exclude("borg", "/d/star*?[x]") == "/d/star[*][?][[]x]"     # (as before)
    assert bm.path_as_exclude("restic", "/d/trail ") == "/d/trail?"                # (restic's: unchanged)


@pytest.mark.parametrize("engine", ["borg", "kopia", "tar"])
def test_every_place_that_lists_moves_or_removes_a_job_takes_its_lists(bm, tmp_path, monkeypatch, engine):
    monkeypatch.setattr(bm, "run_systemctl_user", lambda *a, **k: (True, ""))
    job = _job(tmp_path, engine=engine)
    st = _st(job)
    assert bm.generate_engine_backup_files(job, st)[0]
    script = bm.backup_script_path(engine, "hf")
    helpers = [str(bm.helper_path(script, k)) for k in bm.ENGINE_HELPERS[engine]]
    arts = {x["path"]: x for x in bm.job_artifacts(st, engine, job)["files"]}
    assert all(h in arts and arts[h]["main"] and not arts[h]["secret"] for h in helpers)
    assert set(helpers) <= set(bm._guarded_paths(st, engine, job))
    assert set(helpers) <= set(bm.uninstall_plan(st)["files"])
    # an emptied list (a power cut right after it was saved) is found like an emptied script
    bm.helper_path(script, "sources").write_text("")
    assert str(bm.helper_path(script, "sources")) in [r["path"] for r in bm.emptied_files(st)]
    bm.helper_path(script, "excludes").write_text("")       # (no excludes: as it should be)
    assert str(bm.helper_path(script, "excludes")) not in [r["path"] for r in bm.emptied_files(st)]
    # a rename takes the old lists away; the job written again has its lists under the new name
    bm.rename_backup_job(st, engine, job, "hf2")
    assert not [h for h in helpers if os.path.exists(h)]
    assert bm.generate_engine_backup_files(job, st)[0]
    new = bm.backup_script_path(engine, "hf2")
    assert all(bm.helper_path(new, k).exists() for k in bm.ENGINE_HELPERS[engine])
    # removing the job removes them
    bm.remove_backup_job_files(engine, "hf2", job)
    assert not new.exists() and not [k for k in bm.ENGINE_HELPERS[engine] if bm.helper_path(new, k).exists()]
    # a script left behind by a job no longer in the settings: uninstall takes its lists too
    assert bm.generate_engine_backup_files(job, st)[0]
    plan = bm.uninstall_plan({"backup_jobs": []})
    assert all(str(bm.helper_path(new, k)) in plan["files"] for k in bm.ENGINE_HELPERS[engine])


@pytest.mark.parametrize("engine", ["kopia", "tar"])
def test_kopia_and_tar_lists_are_files_too(bm, tmp_path, monkeypatch, engine):
    monkeypatch.setattr(bm, "run_systemctl_user", lambda *a, **k: (True, ""))
    srcs = ["/data" + n if not n.startswith("/") else n for n in AWKWARD]
    odd = srcs[0].rstrip("/") + "/$(touch x) `y` \"q\""
    job = _job(tmp_path, engine=engine, sources=srcs, source=srcs[0], excludes="\n".join(["*.iso", odd]),
               repo="/mnt/b $HOME/`id`", extra_repos=[{"repo": "rclone:nas:it's", "password_file": "/k/it's.pass"}])
    ok, msg = bm.generate_engine_backup_files(job, _st(job))
    assert ok, msg
    script = bm.backup_script_path(engine, "hf")
    text = script.read_text()
    for n in srcs + ["touch x", "nas:it's", "it's.pass", "/mnt/b"]:
        assert n.strip() not in text, n
    read = lambda k: bm.helper_path(script, k).read_text().split("\n")[:-1]  # noqa: E731
    assert read("sources") == srcs and read("repos") == ["/mnt/b $HOME/`id`", "rclone:nas:it's"]
    if engine == "kopia":
        assert read("folderexcludes") == [srcs[0].rstrip("/"), "/$(touch x) `y` \"q\""] and "*.iso" in read("excludes")
        assert read("passfiles") == [str(tmp_path / "pw"), "/k/it's.pass"] and "*.iso" in read("emptyprune")
    else:
        assert "--exclude=*.iso" in read("excludes") and any(x.endswith("/$(touch x) `y` \"q\"") for x in read("excludes"))
        assert read("passfiles") == [bm.TAR_NOT_ENCRYPTED]
    for k in bm.ENGINE_HELPERS[engine]:
        assert (bm.helper_path(script, k).stat().st_mode & 0o777) == 0o600, k
    assert subprocess.run(["bash", "-n", str(script)]).returncode == 0
    # a list that's gone: nothing runs, and it's said
    bm.helper_path(script, "excludes").unlink()
    r = subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 1 and "can't be read: excludes" in r.stdout, r.stdout + r.stderr


@pytest.mark.parametrize("engine", ["kopia", "tar"])
def test_awkward_names_are_backed_up_and_left_out_for_real(bm, tmp_path, monkeypatch, engine):
    if not shutil.which(engine):
        pytest.skip(f"{engine} isn't installed")
    monkeypatch.setattr(bm, "run_systemctl_user", lambda *a, **k: (True, ""))
    top = tmp_path / "it's $(id) [x] \"q\" \\b"
    for d, f in (("keep me", "a"), ("leave $(out)", "b"), ("-dash #", "c"), ("sub/leave $(out)", "d")):
        (top / d).mkdir(parents=True)
        (top / d / f).write_text(f)
    other = tmp_path / "leave $(out)"
    other.mkdir()
    (other / "e").write_text("e")
    for d in (top, other):
        assert bm.ensure_sync_marker(str(d))[0]
    (tmp_path / "r").mkdir()
    for srcs in ([str(top)], [str(top), str(other)]):
        name = f"real{len(srcs)}"
        job = _job(tmp_path, name, engine=engine, sources=srcs, source=srcs[0], excludes=bm.path_as_exclude(engine, str(top / "leave $(out)"), str(top)))
        ok, msg = bm.generate_engine_backup_files(job, _st(job))
        assert ok, msg
        script = bm.backup_script_path(engine, name)
        r = subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=300)
        assert r.returncode == 0, r.stdout[-2500:] + r.stderr[-1500:]
        out = tmp_path / f"out{len(srcs)}"
        out.mkdir()
        if engine == "tar":
            made = max((tmp_path / "r").glob(f"{name}-*.tar*"), key=os.path.getmtime)
            assert subprocess.run(["tar", "-xf", str(made), "-C", str(out)]).returncode == 0
        else:
            import json
            env = {**os.environ, "KOPIA_CONFIG_PATH": str(bm.kopia_config_path(job, job["repo"])), "KOPIA_PASSWORD": "p", "KOPIA_CHECK_FOR_UPDATES": "false"}
            for s in json.loads(subprocess.run(["kopia", "snapshot", "list", "--json"], env=env, capture_output=True, text=True).stdout):
                if s["source"]["path"] in srcs:
                    assert subprocess.run(["kopia", "snapshot", "restore", s["id"], str(out / str(len(s["source"]["path"])))], env=env, capture_output=True).returncode == 0
        got = sorted(p.name for p in out.rglob("*") if p.is_file() and not p.name.startswith("."))
        assert got == ["a", "c", "d"] + (["e"] if len(srcs) == 2 else []), got
