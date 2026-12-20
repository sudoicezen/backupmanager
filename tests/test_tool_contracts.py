"""What the scripts rely on in the programs they run (docs/TOOL_CONTRACTS.md): one real run for each line, with whatever version is here."""
import json
import os
import re
import signal
import subprocess
import time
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


def _tool(name: str, env: dict):
    """→ run(*args) → (exit code, standard output, everything it said)"""
    _needs(name)

    def run(*args: str, **more) -> tuple[int, str, str]:
        r = subprocess.run([name, *args], capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL,
                           env={**os.environ, "INVOCATION_ID": "as-on-a-schedule", **env, **more})
        return r.returncode, r.stdout, r.stdout + r.stderr
    return run


def _unreadable(path: str) -> None:
    if os.geteuid() == 0:
        pytest.skip("root reads a file with no permissions")
    Path(path).chmod(0)


# ---- restic

@pytest.fixture()
def re_(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    run = _tool("restic", {"RESTIC_REPOSITORY": str(tmp_path / "repo"), "RESTIC_PASSWORD": "one", "RESTIC_CACHE_DIR": str(tmp_path / "cache")})
    _put(a__x="1", a__y="2")
    return run


def _snaps(run, *args) -> list:
    code, out, said = run("--no-lock", "snapshots", "--json", *args)
    assert code == 0, said
    return json.loads(out) or []


def test_re_1_no_repository(re_):
    code, _, said = re_("--no-lock", "cat", "config")
    assert code == 10 or (code == 1 and "Is there a repository at the following location" in said), (code, said)


def test_re_2_a_wrong_password(re_):
    re_("init")
    code, _, said = re_("--no-lock", "cat", "config", RESTIC_PASSWORD="two")
    assert code in (1, 12) and re.search("wrong password|no key found", said), (code, said)


def test_re_3_a_file_it_cant_read(re_):
    re_("init")
    _unreadable("a/x")
    assert re_("backup", "a")[0] == 3 and len(_snaps(re_)) == 1


def test_re_4_the_list_of_snapshots(re_):
    re_("init")
    assert _snaps(re_) == []
    assert re_("backup", "a", "--tag", "t", "--host", "h")[0] == 0
    s, = _snaps(re_)
    assert s["id"].startswith(s["short_id"]) and s["tags"] == ["t"] and s["hostname"] == "h" and s["paths"] == [str(Path("a").resolve())]
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?(Z|[+-]\d\d:\d\d)", s["time"])


def test_re_5_both_tags_or_one_of_them(re_):
    re_("init")
    re_("backup", "a", "--tag", "a")
    re_("backup", "a", "--tag", "a", "--tag", "b")
    assert len(_snaps(re_, "--tag", "a,b")) == 1 and len(_snaps(re_, "--tag", "a", "--tag", "b")) == 2


def test_re_6_marking_one_gives_it_a_new_id(re_):
    re_("init")
    re_("backup", "a")
    old, = _snaps(re_)
    assert re_("tag", "--add", "bm-held", old["id"])[0] == 0
    new, = _snaps(re_)
    assert new["id"] != old["id"] and new["original"] == old["id"] and new["tags"] == ["bm-held"]


def test_re_7_forget_keeps_what_it_should(re_):
    re_("init")
    re_("backup", "a", "--tag", "bm-held")
    re_("backup", "a")
    re_("backup", "a")
    re_("forget", "--group-by", "host")
    assert len(_snaps(re_)) == 3
    assert re_("forget", "--group-by", "host", "--keep-last", "1", "--keep-tag", "bm-held")[0] == 0
    left = _snaps(re_)
    assert len(left) == 2 and left[0]["tags"] == ["bm-held"]


def test_re_8_keep_all_as_a_word(re_):
    re_("init")
    for _ in range(2):
        re_("backup", "a")
    if not re.search("keep-last.*unlimited", re_("forget", "--help")[2]):
        pytest.skip("this restic doesn't take the word: the scripts give a number")
    assert re_("forget", "--keep-daily", "unlimited", "--keep-last", "unlimited")[0] == 0 and len(_snaps(re_)) == 2


def test_re_9_looking_past_a_lock(re_):
    re_("init")
    re_("backup", "a")
    p = subprocess.Popen(["restic", "backup", "--stdin"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         env={**os.environ, "RESTIC_REPOSITORY": "repo", "RESTIC_PASSWORD": "one", "RESTIC_CACHE_DIR": "cache"})
    try:
        for _ in range(300):
            there = {f for f in Path("repo/locks").iterdir() if re.fullmatch("[0-9a-f]{64}", f.name)}
            if there:
                break
            time.sleep(0.1)
        assert there and len(_snaps(re_)) == 1 and set(Path("repo/locks").iterdir()) == there
    finally:
        p.communicate(timeout=120)


def test_re_10_the_files_in_a_snapshot(re_):
    re_("init")
    re_("backup", str(Path("a").resolve()))
    rows = [json.loads(ln) for ln in re_("--no-lock", "ls", "--json", "latest")[1].splitlines()]
    x, = [r for r in rows if r.get("path") == str(Path("a/x").resolve())]
    assert x["type"] == "file" and x["size"] == 1


# ---- Borg

@pytest.fixture()
def bo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    run = _tool("borg", {"BORG_REPO": str(tmp_path / "repo"), "BORG_PASSPHRASE": "one", "BORG_BASE_DIR": str(tmp_path / "base")})
    _put(a__x="1", a__y="2")
    return run


def test_bo_1_no_repository(bo):
    code, _, said = bo("info")
    assert code >= 2 and "does not exist" in said, said
    _put(repo__note="something else")
    code, _, said = bo("info")
    assert code >= 2 and "not a valid repository" in said, said


def test_bo_2_a_warning_isnt_an_error(bo):
    bo("init", "--encryption=repokey-blake2")
    _unreadable("a/x")
    assert bo("create", "::one", "a")[0] == 1 and bo("list", "--short")[1] == "one\n"
    assert bo("create", "::one", "a")[0] >= 2       # (that name is taken)


def test_bo_3_the_list_of_archives(bo):
    bo("init", "--encryption=repokey-blake2")
    bo("create", "::one", "a")
    d = json.loads(bo("list", "--json")[1])
    assert d["archives"][0]["name"] == "one" and re.match(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d", d["archives"][0]["time"])
    assert re.fullmatch("[0-9a-f]{64}", d["repository"]["id"])


def test_bo_4_only_this_jobs_archives_are_thinned(bo):
    bo("init", "--encryption=repokey-blake2")
    for n in ("job-1", "job-2", "other-1", "other-2"):
        bo("create", f"::{n}", "a")
    assert bo("prune", "--glob-archives", "job-*", "--keep-daily", "1")[0] == 0
    left = bo("list", "--short")[1].split()
    assert "job-2" in left and "job-1" not in left and {"other-1", "other-2"} <= set(left)


def test_bo_5_what_went_missing(bo):
    bo("init", "--encryption=repokey-blake2")
    bo("create", "::one", "a")
    Path("a/x").unlink()
    bo("create", "::two", "a")
    code, out, _ = bo("diff", "::one", "two")
    assert code == 0 and re.search(r"^removed .* a/x$", out, re.M), out


def test_bo_6_somebody_else_is_busy(bo):
    bo("init", "--encryption=repokey-blake2")
    p = subprocess.Popen(["borg", "with-lock", "repo", "sleep", "60"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         env={**os.environ, "BORG_PASSPHRASE": "one", "BORG_BASE_DIR": str(Path("base").resolve())}, start_new_session=True)
    try:
        for _ in range(300):
            if Path("repo/lock.exclusive").exists():
                break
            time.sleep(0.1)
        code, _, said = bo("info", "--lock-wait", "1")
        assert code >= 2 and re.search(r"Failed to create/acquire the lock .*\(timeout\)", said), said
    finally:
        os.killpg(p.pid, signal.SIGTERM)
        p.wait(timeout=60)


def test_bo_7_space_kept_free(bo):
    bo("init", "--encryption=repokey-blake2")
    assert bo("config", "repo", "additional_free_space", "64M")[0] == 0
    assert re.search(r"^additional_free_space *= *64M$", Path("repo/config").read_text(), re.M)


# ---- Kopia

@pytest.fixture()
def ko(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    run = _tool("kopia", {"KOPIA_CONFIG_PATH": str(tmp_path / "k.config"), "KOPIA_PASSWORD": "one", "KOPIA_CHECK_FOR_UPDATES": "false",
                          "KOPIA_CACHE_DIRECTORY": str(tmp_path / "cache"), "KOPIA_LOG_DIR": str(tmp_path / "logs")})
    _put(a__x="1", a__y="2")
    (tmp_path / "repo").mkdir()
    code, _, said = run("repository", "create", "filesystem", "--path", str(tmp_path / "repo"))
    assert code == 0, said
    return run


def test_ko_1_the_one_it_made(ko):
    said = ko("snapshot", "create", "a")[2]
    made, = re.findall(r"Created snapshot with root [^ ]+ and ID ([0-9a-f]+)", said)
    assert f'"{made}"' in ko("snapshot", "list", "--all", "--show-identical", "--json")[1]


def test_ko_2_the_list_of_snapshots(ko):
    ko("snapshot", "create", "a")
    s, = json.loads(ko("snapshot", "list", "--json", "a")[1])
    assert re.fullmatch("[0-9a-f]+", s["id"]) and re.match(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z$", s["startTime"])
    assert s["source"]["path"] == str(Path("a").resolve()) and s["source"]["host"] and s["source"]["userName"]


def test_ko_3_what_went_missing(ko):
    ko("snapshot", "create", "a")
    Path("a/x").unlink()
    ko("snapshot", "create", "a")
    one, two = [s["id"] for s in json.loads(ko("snapshot", "list", "--json", "a")[1])]
    code, out, said = ko("diff", one, two)
    assert code == 0 and re.search(r"^removed .*x", out, re.M), said


def test_ko_4_two_the_same(ko):
    for _ in range(2):
        ko("snapshot", "create", "a")
    assert len(json.loads(ko("snapshot", "list", "--show-identical", "--json", "a")[1])) == 2


def test_ko_5_a_wrong_password(ko):
    ko("repository", "disconnect")
    code, _, said = ko("repository", "connect", "filesystem", "--path", str(Path("repo").resolve()), KOPIA_PASSWORD="two")
    assert code != 0 and "invalid repository password" in said, said


# ---- rsync

@pytest.fixture()
def sy(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    return _tool("rsync", {})


def test_sy_1_a_line_for_each_file(sy):
    _put(**{"a__new one": "1", "b__gone": "1"})
    said = sy("-a", "--delete", "--itemize-changes", "a/", "b/")[2]
    assert re.search(r"^>f[^ ]* +new one$", said, re.M) and re.search(r"^\*deleting +gone$", said, re.M), said


def test_sy_2_too_many_deletions_stop_it(sy):
    _put(a__x="1", **{f"b__g{i}": "1" for i in range(9)})
    code, _, said = sy("-a", "--delete", "--max-delete=2", "a/", "b/")
    assert code == 25 and "Deletions stopped due to --max-delete limit" in said and len(list(Path("b").glob("g*"))) == 7, said


def test_sy_3_what_it_cant_look_at_stays(sy):
    _put(a__d__x="1", a__y="1", a__z__k="1", b__d__x="1", b__d__more="1", b__z__k="1", b__z__gone="1")
    _unreadable("a/d")
    try:
        assert sy("-a", "--delete", "a/", "b/")[0] == 23
    finally:
        for d in ("a/d", "b/d"):
            Path(d).chmod(0o755)
    assert Path("b/d/x").exists() and Path("b/d/more").exists()


def test_sy_4_the_old_ones_are_kept(sy):
    _put(a__x="newer, longer", b__x="old", b__gone="1")
    assert sy("-a", "--delete", "--backup", f"--backup-dir={Path('kept').resolve()}", "a/", "b/")[0] == 0
    assert Path("kept/x").read_text() == "old" and Path("kept/gone").exists() and not Path("b/gone").exists()


def test_sy_5_its_number(sy):
    assert re.search(r"\b\d+\.\d+\.\d+\b", sy("--version")[1].splitlines()[0])
