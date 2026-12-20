"""What the scripts rely on in the programs they run (docs/TOOL_CONTRACTS.md): one real run for each line, with whatever version is here."""
import json
import os
import re
import subprocess
from pathlib import Path

import pytest
from test_round9_sync_run import _needs

DOC = Path(__file__).resolve().parents[1] / "docs" / "TOOL_CONTRACTS.md"
LINE = r"^\d{4}/\d\d/\d\d \d\d:\d\d:\d\d (INFO|NOTICE|ERROR|CRITICAL) *: "


@pytest.fixture()
def rc(tmp_path, monkeypatch):
    """rclone here, as on a schedule but for what a sync's script takes away. → (exit code, everything it said)"""
    _needs("rclone")
    monkeypatch.chdir(tmp_path)
    for d in ("a", "b"):
        (tmp_path / d).mkdir()

    def run(*args: str, **env) -> tuple[int, str]:
        e = {k: v for k, v in os.environ.items() if k not in ("INVOCATION_ID", "JOURNAL_STREAM")}
        r = subprocess.run(["rclone", *args], capture_output=True, text=True, env={**e, **env}, timeout=120)
        return r.returncode, r.stdout + r.stderr
    return run


def _put(**files: str) -> None:
    for name, text in files.items():
        p = Path(name.replace("__", "/"))
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)


def test_every_line_has_a_test_and_the_other_way_round():
    ids = re.findall(r"^\| ([A-Z]+-\d+) \|", DOC.read_text(), re.M)
    tests = re.findall(r"^def test_([a-z]+)_(\d+)_", Path(__file__).read_text(), re.M)
    assert len(ids) == len(set(ids)) and sorted(ids) == sorted(f"{a.upper()}-{n}" for a, n in tests)


def test_rc_1_a_line_on_the_screen(rc):
    _put(a__x="1")
    assert re.search(LINE + r"x: ", rc("copy", "a", "b", "-v")[1], re.M)
    # (the script's own cure: neither of the two reaches the program)
    sync = (DOC.parents[1] / "src" / "lib" / "14_sync_jobs.py").read_text()
    assert "\nexport -n INVOCATION_ID JOURNAL_STREAM\n" in sync


def test_rc_2_a_log_file_looks_the_same_on_a_schedule(rc):
    _put(a__x="1")
    assert rc("copy", "a", "b", "-v", "--log-file=log", INVOCATION_ID="x", JOURNAL_STREAM="8:1")[0] == 0
    assert re.search(LINE + r"x: Copied \(new\)$", Path("log").read_text(), re.M), Path("log").read_text()


def test_rc_3_a_dry_run_names_every_file(rc):
    _put(a__new="1", a__both="longer", b__both="1", b__gone="1")
    code, said = rc("sync", "a", "b", "--dry-run")
    assert code == 0 and said.count("Skipped copy as --dry-run") == 2 and said.count("Skipped delete as --dry-run") == 1, said
    assert re.search(LINE + r"both: Skipped copy as --dry-run", said, re.M), said


def test_rc_4_not_there_has_its_own_exit_code(rc):
    assert rc("cat", "a/nothing")[0] in (3, 4) and rc("lsf", "nowhere")[0] == 3


def test_rc_5_the_old_version_goes_aside_first(rc):
    if os.geteuid() == 0:
        pytest.skip("root reads a file with no permissions")
    _put(a__x="newer, longer", b__x="old")
    Path("a/x").chmod(0)
    assert rc("sync", "a", "b", "--backup-dir", "kept", "--retries=1")[0] != 0
    assert not Path("b/x").exists() and Path("kept/x").read_text() == "old"


def test_rc_6_out_of_a_folder_inside(rc):
    _put(b__kept__x="old")
    code, said = rc("move", "b/kept", "b", "--ignore-existing", "-v")
    assert (code == 0 and Path("b/x").read_text() == "old") or (code != 0 and "overlapping remotes" in said and Path("b/kept/x").exists()), said
    assert rc("copy", "b/kept", "b", "--ignore-existing")[0] == 0 and (Path("b/x").read_text() == "old")


def test_rc_7_names_as_they_are_in_a_list(rc):
    names = [" a ", "#b", ";c", "d [1]", "é*"]
    for n in [*names, "not me"]:
        (Path("a") / n).write_text("x")
    Path("list").write_text("".join(n + "\n" for n in names))
    assert rc("copy", "a", "b", "--files-from-raw", "list")[0] == 0
    assert sorted(p.name for p in Path("b").iterdir()) == sorted(names)


def test_rc_8_what_differs_goes_to_a_file(rc):
    _put(a__same="1", b__same="1", a__x="1", b__x="2")
    code, _ = rc("check", "a", "b", "--one-way", "--differ", "d")
    assert code != 0 and Path("d").read_text() == "x\n"


def test_rc_9_a_half_read_source_deletes_nothing(rc):
    if os.geteuid() == 0:
        pytest.skip("root reads a file with no permissions")
    _put(a__x="1", a__y="1", b__gone="1")
    Path("a/x").chmod(0)
    code, said = rc("sync", "a", "b", "--retries=1")
    assert code != 0 and Path("b/gone").exists() and "not deleting files as there were IO errors" in said, said


def test_rc_10_too_many_deletions_stop_it(rc):
    _put(a__x="1", **{f"b__g{i}": "1" for i in range(9)})
    assert rc("sync", "a", "b", "--max-delete", "2", "--retries=1")[0] != 0 and len(list(Path("b").glob("g*"))) >= 7


def test_rc_11_a_list_in_the_order_asked_for(rc):
    _put(a__x="123")
    assert re.fullmatch(r"3\t\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\tx\n",
                        subprocess.run(["rclone", "lsf", "-R", "--files-only", "--format", "stp", "--separator", "\t", "a"],
                                       capture_output=True, text=True, timeout=60).stdout)


def test_rc_12_what_a_storage_can_do(rc):
    r = subprocess.run(["rclone", "backend", "features", "a"], capture_output=True, text=True, timeout=60)
    f = json.loads(r.stdout)["Features"]
    assert {"Move", "Copy"} <= set(f) and isinstance(f["Move"], bool)
