"""Pre-backup steps keep their values in the script (one quoted word each, no lists: decided 2026-12-20, docs/DECISIONS.md). Proven here: real
runs with names that would break any other way of quoting."""
import gzip
import os
import sqlite3
import subprocess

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
