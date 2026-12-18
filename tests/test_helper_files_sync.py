"""Helper files for SYNC jobs (decided 2026-12-18): a sync's folders, destinations and lists are in plain files beside its
script (rclone-sync-<id>.source, .dests, .own-excludes, .skip, .watch-exclude, .places), read by bash, never quoted in.
The real runs with awkward names are in test_real_runs.py."""
import hashlib
import os
import re
import subprocess
from pathlib import Path

from test_helper_files import AWKWARD


def _old_excl(bm, items) -> str:
    """How 2026.12.16.1 quoted an exclude list into the script (OWN_EXCL=(…) / SKIP_EXCL=(…))."""
    return " ".join(f'--exclude "{bm._bash_dq(x)}"' for x in items)


def _sig_part(script: str) -> str:
    """The script's lines that set its lists, and the two-way baseline's FILTER_SIG and PAIR_HASH lines, as they are in it."""
    head = script[script.index('BM_LISTS="'):script.index('SYNC_MODE="')]
    sig = re.search(r"^\s*(FILTER_SIG=\$\(printf .*)$", script, re.M).group(1)
    pair = re.search(r"^\s*(PAIR_HASH=\$\(printf .*)$", script, re.M).group(1)
    return head + "NETX=()\nDEST=\"${DESTS[0]}\"\n" + sig + "\n" + pair + '\necho "$FILTER_SIG $PAIR_HASH"\n'


def test_the_two_way_baseline_keeps_its_name_and_signature(bm, tmp_path):
    """Moving the lists out of the script must not change FILTER_SIG ("excl-2" + the exclude arrays, "--exclude" words and
    all) or PAIR_HASH (md5 of "SOURCE|DEST"): either one changing starts every two-way pair from a fresh baseline."""
    home = Path(os.environ["HOME"])
    src = home / "sync me (2024) it's $HOME"          # (a side holding the job's own run folders: own-excludes not empty)
    src.mkdir(exist_ok=True)
    dest = tmp_path / "the other side `x` \\ #1"
    job = {"id": "sig", "label": "sig", "source": str(home), "dest": str(dest), "mode": "bisync", "trigger": "manual",
           "tool": "rclone", "skip": [a.lstrip("/") for a in AWKWARD] + ["*.iso", "/Videos/raw"]}
    own, skip = bm.own_run_excludes(job), bm.skip_patterns(job)
    assert own and len(skip) > len(AWKWARD)
    script = tmp_path / "rclone-sync-sig.sh"
    new = bm.render_sync_script({"syncs": [job]}, job, script)
    for kind, text in bm.sync_helper_files({"syncs": [job]}, job).items():
        bm.helper_path(script, kind).write_text(text, encoding="utf-8", errors="surrogateescape")
    part = _sig_part(new)
    assert "excl-2" in part and "--exclude" in part
    got = subprocess.run(["bash", "-c", bm.BM_READ_LIST_BASH + part], capture_output=True, text=True)
    assert got.returncode == 0, got.stderr
    old_vals = (f'SOURCE="{bm._bash_dq(job["source"])}"\nDESTS=("{bm._bash_dq(str(dest))}")\n'
                f"OWN_EXCL=({_old_excl(bm, own)})\nSKIP_EXCL=({_old_excl(bm, skip)})\n")
    was = subprocess.run(["bash", "-c", old_vals + part[part.index("NETX=()"):]], capture_output=True, text=True)
    assert was.returncode == 0, was.stderr
    assert got.stdout == was.stdout, (got.stdout, was.stdout)
    sig, pair = got.stdout.split()
    assert pair == hashlib.md5(f"{home}|{dest}".encode()).hexdigest()
    # (and the same as the app's own idea of the pair's baseline name)
    assert pair in str(bm.pair_baseline(job, str(dest), False)[0])
    assert sig == hashlib.md5(("\n".join(["excl-2", *(w for x in own for w in ("--exclude", x)),
                                          *(w for x in skip for w in ("--exclude", x))]) + "\n").encode()).hexdigest()[:12]


def test_no_folder_name_is_in_the_script(bm, tmp_path):
    job = {"id": "nm", "label": "nm", "source": "/srv/Photos (2024) it's", "dest": "/mnt/b/$HOME and $(date),nas:back\\slash",
           "dests": ["/mnt/b/$HOME and $(date)", "nas:back\\slash"], "mode": "oneway", "trigger": "manual",
           "skip": ["Very Private Folder"]}
    text = bm.render_sync_script({"syncs": [job]}, job, tmp_path / "rclone-sync-nm.sh")
    for name in ("Photos (2024)", "$HOME and", "back\\\\slash", "back\\slash", "Very Private Folder"):
        assert name not in text, name
    assert f'BM_LISTS="{tmp_path}/rclone-sync-nm"' in text
    h = bm.sync_helper_files({"syncs": [job]}, job)
    assert h["source"] == "/srv/Photos (2024) it's\n"
    assert h["dests"] == "/mnt/b/$HOME and $(date)\nnas:back\\slash\n"
    assert "Very Private Folder" in h["skip"] and h["watch-exclude"].count("\n") == 1
    assert h["places"] == "".join(f"{x}\n{bm.root_realpath(x)}\n" for x in ("/srv/Photos (2024) it's", "/mnt/b/$HOME and $(date)"))


def _saved(bm, tmp_path, **extra):
    src, dst = tmp_path / "a", tmp_path / "b"
    for d in (src, dst):
        d.mkdir(exist_ok=True)
        assert bm.ensure_sync_marker(str(d))[0]
    (src / "f.txt").write_text("x")
    job = {"id": "lists", "label": "lists", "source": str(src), "dest": str(dst), "mode": "oneway", "trigger": "manual",
           "tool": "rsync", **extra}
    st = {"syncs": [job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}
    ok, msg = bm.apply_sync_job(st, job)
    assert ok, msg
    return job, st, src, dst


def test_a_missing_list_stops_the_run_with_its_alert(bm, tmp_path, monkeypatch):
    monkeypatch.setattr(bm, "run_systemctl_user", lambda *a, **k: (True, ""))
    job, st, src, dst = _saved(bm, tmp_path)
    script = Path(job["script_path"])
    for p in bm.sync_helper_paths(script):
        assert p.is_file() and p.stat().st_mode & 0o777 == 0o600, p
    bm.helper_path(script, "dests").unlink()
    r = subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=120)
    assert r.returncode == 1 and "rclone-sync-lists.dests is missing" in r.stderr and "save it again" in r.stderr, r.stderr
    assert not (dst / "f.txt").exists()
    last = (bm.sync_run_dirs(job)["status"] / "lists.last").read_text()
    assert last.split("|")[1] == "error" and "save the job again" in last
    # an empty Path 1 list: the same (never a run with no source)
    bm.helper_path(script, "dests").write_text(str(dst) + "\n")
    bm.helper_path(script, "source").write_text("")
    r = subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=120)
    assert r.returncode == 1 and "(empty)" in r.stderr and not (dst / "f.txt").exists(), r.stderr
    # written again: it runs
    assert bm.apply_sync_job(st, job)[0]
    r = subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and (dst / "f.txt").exists(), r.stderr


def test_a_name_with_a_line_break_is_refused_when_saved(bm, tmp_path, monkeypatch):
    monkeypatch.setattr(bm, "run_systemctl_user", lambda *a, **k: (True, ""))
    for bad in ({"source": str(tmp_path / "Holiday\nPhotos")}, {"dest": "/mnt/x\ny"}, {"skip": ["ok", "a\rb"]}):
        job = {"id": "lb", "label": "lb", "source": str(tmp_path), "dest": "/mnt/x", "mode": "oneway", "trigger": "manual",
               **bad}
        ok, msg = bm.apply_sync_job({"syncs": [job]}, job)
        assert not ok and "line break" in msg and "mv " in msg, msg
        assert not bm.sync_script_path({"syncs": [job]}, job).exists() and "script_path" not in job


def test_the_lists_go_with_the_script(bm, tmp_path, monkeypatch):
    """Removed with the job; listed as its files (✋ hand-edit guard, uninstall); in a config backup."""
    monkeypatch.setattr(bm, "run_systemctl_user", lambda *a, **k: (True, ""))
    job, st, _src, _dst = _saved(bm, tmp_path)
    script = Path(job["script_path"])
    listed = [x["path"] for x in bm.job_artifacts(st, "sync", job)["files"]]
    assert all(str(p) in listed for p in bm.sync_helper_paths(script)), listed
    assert all(str(p) in bm._guarded_paths(st, "sync", job) for p in bm.sync_helper_paths(script))
    files = {f["path"]: f["cat"] for f in bm.collect_config_files(st)}
    assert all(files.get(str(p)) == "scripts" for p in bm.sync_helper_paths(script)), files
    for p in bm.sync_helper_paths(script):
        assert bm._cfgbak_allowed_dest("scripts", p), p
        assert bm._cfgbak_allowed_dest("system", bm.ROOT_LIB_DIR / p.name), p
    assert not bm._cfgbak_allowed_dest("system", bm.ROOT_LIB_DIR / "rclone-sync-lists.conf")
    # an emptied Path 1 list is found (a power cut right after the save); an empty skip list is fine
    bm.helper_path(script, "source").write_text("")
    bm.helper_path(script, "skip").write_text("")
    empty = [os.path.basename(r["path"]) for r in bm.emptied_files(st)]
    assert "rclone-sync-lists.source" in empty and "rclone-sync-lists.skip" not in empty, empty
    notes = bm.teardown_sync_job(job)
    assert not script.exists() and not any(p.exists() for p in bm.sync_helper_paths(script)), notes


def test_root_place_record_is_read_from_its_list_or_an_old_script(bm, tmp_path, monkeypatch):
    """A root sync that may read your folders: what each folder led to when saved. From its .places file — or, for a
    script an older version installed (no lists beside it yet), from the case lines in the script."""
    script = tmp_path / "rclone-sync-r.sh"
    odd = "/home/alex/Photos (2024) it's \"q\" $x"
    bm.helper_path(script, "places").write_text(f"{odd}\n/real/one\n/b\n/b\n{odd}\n/second/ignored\n")
    assert bm.sync_recorded_places(script) == {odd: "/real/one", "/b": "/b"}
    bm.helper_path(script, "places").unlink()
    old = ('        case "$1" in\n'
           f'            "{bm._bash_dq(odd)}") W="{bm._bash_dq("/real/one")}" ;;\n'
           '            "/b") W="/b" ;;\n            *) W="" ;;\n        esac\n')
    monkeypatch.setattr(bm, "_run_quiet", lambda cmd, **k: (0, old) if cmd[:3] == ["sudo", "-n", "cat"] and cmd[3] == str(script)
                        else (1, ""))
    assert bm.sync_recorded_places(script) == {odd: "/real/one", "/b": "/b"}
    # and the script's own check reads the list the same way
    job = {"id": "r", "label": "r", "source": "/srv/a", "dest": "/srv/b", "mode": "oneway", "trigger": "cron-root",
           "root_reads_user": True}
    text = bm.render_sync_script({"syncs": [job]}, job, script)
    fn = text[text.index("bm_root_read_ok() {"):]
    fn = fn[:fn.index("\n}\n") + 3]
    probe = (f'SAVED_PLACES=({bm.shlex.quote(odd)} /x /srv/a {bm.shlex.quote(str(tmp_path))})\n'
             'is_remote() { return 1; }\n' + fn.replace("[[ $EUID -ne 0 ]] && return 0", ":") +
             f'bm_root_read_ok /srv/a; echo "a=$?"; bm_root_read_ok {bm.shlex.quote(odd)}; echo "odd=$?"\n')
    r = subprocess.run(["bash", "-c", probe], capture_output=True, text=True)
    # (/srv/a was recorded as leading to tmp_path: it doesn't now; the odd one leads to /x, which isn't there)
    assert r.stdout.split() == ["a=1", "odd=1"], r.stdout + r.stderr
    r = subprocess.run(["bash", "-c", probe.replace(f"/srv/a {bm.shlex.quote(str(tmp_path))}", f"{tmp_path} {tmp_path}")
                        .replace("bm_root_read_ok /srv/a", f"bm_root_read_ok {tmp_path}")], capture_output=True, text=True)
    assert r.stdout.split()[0] == "a=0", r.stdout + r.stderr
