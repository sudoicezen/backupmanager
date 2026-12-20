"""Pre-backup steps keep their values in the script (one quoted word each, no lists: decided 2026-12-20, docs/DECISIONS.md). Proven here: real
runs with names that would break any other way of quoting. Snapshot schedules too: one or two names each."""
import gzip
import json
import os
import re
import sqlite3
import subprocess
import time
from pathlib import Path

import pytest
from conftest import load_bm

BM = load_bm()
NAMES = ["it's", 'a "b"', "$(touch HIT)", "`touch HIT`", "x; touch HIT", "-dash", "#hash", "[a]*?", "back\\slash", " ends in space ", "two\nlines", "ünï"]


def _run(tmp_path, steps: list[dict]) -> str:
    """The steps' script, run with a docker that writes down what it's given (NUL-ended) and says something."""
    b = tmp_path / "bin"
    b.mkdir(exist_ok=True)
    (b / "docker").write_text(f'#!/bin/bash\nprintf "%s\\0" "$@" >> "{tmp_path}/asked"\necho dumped\n')
    (b / "docker").chmod(0o755)
    (tmp_path / "asked").write_text("")
    h = tmp_path / "steps.pre.sh"
    h.write_text(BM.pre_hook_script(steps, "docker"))
    r = subprocess.run(["bash", str(h)], capture_output=True, text=True, timeout=120, cwd=tmp_path, env={**os.environ, "PATH": f"{b}:{os.environ['PATH']}"})
    assert not list(tmp_path.rglob("HIT")), r.stdout
    assert r.returncode == 0, r.stdout + r.stderr
    return (tmp_path / "asked").read_text()


@pytest.mark.parametrize("name", NAMES)
def test_a_sqlite_dump_with_any_name(tmp_path, name):
    d, out = tmp_path / f"data {name}", tmp_path / f"dumps {name}"
    d.mkdir()
    db = d / f"{name}.db"
    with sqlite3.connect(db) as c:
        c.execute("create table t(x)")
        c.execute("insert into t values ('here')")
    c.close()
    _run(tmp_path, [{"type": "sqlite", "path": str(db), "folder": str(out), "keep": 2, "label": name}])
    made, = out.iterdir()
    assert b"here" in gzip.decompress(made.read_bytes())


@pytest.mark.parametrize("name", NAMES)
def test_container_steps_ask_for_exactly_that_one(tmp_path, name):
    out = tmp_path / f"dumps {name}"
    said = _run(tmp_path, [{"type": "postgres", "container": name, "user": name, "folder": str(out), "label": name},
                           {"type": "mysql", "container": name, "user": name, "folder": str(out) + "/my", "label": name}]).split("\0")
    assert said[0:2] == ["exec", name] and f"--username={name}" in said and said.count(name) == 2, said
    assert len([f for f in out.rglob("*.sql.gz")]) == 2


@pytest.mark.parametrize("name", NAMES)
def test_a_command_of_yours_is_run_as_it_stands(tmp_path, name):
    cmd = f"printf %s {BM.shlex.quote(name)} > {BM.shlex.quote(str(tmp_path / 'got'))}"
    _run(tmp_path, [{"type": "command", "command": cmd, "label": f"Run: {cmd}"}])
    assert (tmp_path / "got").read_text() == name


def _snapshot_run(tmp_path, job: dict, tool: str, code: str, monkeypatch) -> None:
    """A snapshot schedule's script, run with stand-ins for the tool and for root (the folder is this user's here)."""
    monkeypatch.setattr(BM, "SNAPSHOT_CLOCK_DIR", tmp_path / "clock")
    b = tmp_path / "bin"
    b.mkdir()
    (b / tool).write_text(code)
    (b / tool).chmod(0o755)
    sh = BM._snapshot_script({"name": "s", "keep": 2, "max_days": 0, **job})
    if job["fs"] == "btrfs":
        assert sh.count('"$(stat -c %u .)" == 0 ') == 1
        sh = sh.replace('"$(stat -c %u .)" == 0 ', f'"$(stat -c %u .)" == {os.getuid()} ')
    sh = re.sub(r"^bm_outbox\(\)", "bm_outbox_real()", sh, flags=re.M).replace("snap_fail()", "bm_outbox() { :; }\nsnap_fail()", 1)
    p = tmp_path / "s.sh"
    p.write_text(sh)
    r = subprocess.run(["bash", str(p)], capture_output=True, text=True, timeout=120, cwd=tmp_path,
                       env={**os.environ, "PATH": f"{b}:{os.environ['PATH']}", "ZSTATE": str(tmp_path / "z"), "ASKED": str(tmp_path / "asked")})
    assert r.returncode == 0 and not list(tmp_path.rglob("HIT")), r.stdout + r.stderr


@pytest.mark.parametrize("name", NAMES)
def test_a_btrfs_schedule_with_any_folder_name(tmp_path, monkeypatch, name):
    src, dest = tmp_path / f"data {name}", tmp_path / f"snaps {name}"
    src.mkdir()
    dest.mkdir(mode=0o755)
    old = ["auto-s-2026-01-0%d_000000" % d for d in (1, 2, 3)]
    for n in (*old, "auto-s-2-2026-01-01_000000", "mine"):
        (dest / n).mkdir()
    _snapshot_run(tmp_path, {"fs": "btrfs", "target": str(src), "dest_dir": str(dest)}, "btrfs",
                  '#!/bin/bash\nprintf "%s\\0" "$@" >> "$ASKED"\ncase "$2" in snapshot) mkdir "${@: -1}" ;; delete) rmdir "${@: -1}" ;; esac\n', monkeypatch)
    asked = (tmp_path / "asked").read_text().split("\0")
    assert asked[:4] == ["subvolume", "snapshot", "-r", str(src)], asked
    left = {p.name for p in dest.iterdir()}
    assert len(left) == 4 and {old[2], "auto-s-2-2026-01-01_000000", "mine"} <= left, left      # (the newest two, and what isn't this schedule's)


def test_a_zfs_schedule_for_a_dataset_with_a_space(tmp_path, monkeypatch):
    """(ZFS itself allows letters, digits, - _ . : and spaces, nothing else)"""
    now = int(time.time())
    snaps = [{"n": "auto-s-2026-01-0%d_000000" % d, "creation": now - (10 - d) * 86400, "txg": d, "guid": d, "holds": []} for d in (1, 2, 3)]
    (tmp_path / "z").write_text(json.dumps({"txg": 3, "ds": {"tank/my data": {"snaps": snaps, "marks": [], "written": 0}}}))
    _snapshot_run(tmp_path, {"fs": "zfs", "target": "tank/my data"}, "zfs", Path(__file__).with_name("fake_zfs.py").read_text(), monkeypatch)
    left = [s["n"] for s in json.loads((tmp_path / "z").read_text())["ds"]["tank/my data"]["snaps"]]
    assert len(left) == 2 and left[0] == snaps[2]["n"], left
