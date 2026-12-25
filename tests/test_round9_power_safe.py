"""Round 9: power cuts. "Done" is said once it's on the disk, and what a cut-off run left is compared by what's in it. The power cut: a
file of zeros with the source's size and date, and the note of a run under another start of the computer. Generated scripts, real tools."""
import hashlib
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from conftest import load_bm

import test_round8_snapshots_replication as repl
from test_round8_restore_kit import _Computer, _helper
from test_round9_sync_run import KEPT, Sync, _needs, _stand_in, _two_way, tree

BM = load_bm()
ONE_WAY = [(m, t) for m in ("oneway", "copy") for t in ("rclone", "rsync")]


@pytest.fixture(autouse=True)
def _own_logs():
    """Each test reads its own sync log only (the jobs of one kind share an id)."""
    for f in BM.sync_run_dirs({"id": "x", "trigger": "manual"})["log"].glob("sync-*.log"):
        f.unlink()


def _note(s: Sync, boot: str = "another-start", ago: int = 5) -> Path:
    h = hashlib.md5(f"{s.a}|{s.b}".encode()).hexdigest()[:12]
    f = Path(BM.sync_run_dirs(s.job)["status"]) / f"{s.job['id']}.writing.{h}"
    if boot:
        f.write_text(f"{int(time.time()) - ago} {boot}\n")
    return f


def _lose(p: Path, size: int | None = None) -> None:
    """What ext4 shows after the cut: the right size and date, zeros inside."""
    st = p.stat()
    p.write_bytes(b"\0" * (st.st_size if size is None else size))
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))


def _tools(tool: str) -> None:
    _two_way() if tool == "two-way" else _needs(tool)


# ---------- what a cut-off run left ----------
@pytest.mark.parametrize("mode,tool", ONE_WAY)
def test_files_of_zeros_are_found_and_copied_again(tmp_path, monkeypatch, mode, tool):
    _needs(tool)
    s = Sync(tmp_path, monkeypatch, mode, tool, files=30, skip=["*.log"])
    big = os.urandom(3_000_000)
    odd = ["# a [b] $x", "-dash", "sp ace/ü 'q'", "big.bin"]
    for n in odd:
        (s.a / n).parent.mkdir(exist_ok=True)
        (s.a / n).write_bytes(big if n == "big.bin" else n.encode() * 9)
    (s.a / "own.log").write_text("mine here")
    assert s.run() == 0, s.out
    assert not _note(s, "").exists()
    (s.b / "own.log").write_bytes(b"\0" * 9)
    shutil.copystat(s.a / "own.log", s.b / "own.log")
    for n in odd + ["d1/f0001"]:
        _lose(s.b / n)
    half = bytearray(big)                                   # (only a part of a file didn't make it)
    half[1_000_000:2_000_000] = b"\0" * 1_000_000
    (s.b / "big.bin").write_bytes(half)
    shutil.copystat(s.a / "big.bin", s.b / "big.bin")
    assert s.run() == 0 and (s.b / "-dash").read_bytes()[0] == 0          # (size and date: nothing to see for the tools)
    note = _note(s)
    (s.a / "d2/f0002").write_text("edited since")
    before = tree(s.a)
    assert s.run() == 0, s.out
    assert tree(s.a) == before and (s.a / "own.log").read_text() == "mine here"
    got = tree(s.b)
    assert got.pop("own.log") == b"\0" * 9                  # (left out of this sync: left alone)
    before.pop("own.log")
    assert got == before
    assert "5 file(s) in" in s.log() and "damaged by a power cut" in s.log(), s.log()
    assert not note.exists()
    n = s.log().count("compared by what's in them")
    assert s.run() == 0 and s.log().count("compared by what's in them") == n == 1      # (once)


def test_very_many_files(tmp_path, monkeypatch):
    """Not one by one: their checksums in one go - strange names, a file only the copy has, and one that can't be read among them."""
    _needs("rsync")
    s = Sync(tmp_path, monkeypatch, "copy", "rsync", files=400)
    for n in ("-a b", "\\x *[q]", "new\nline"):
        (s.a / n).write_text("good " + n)
    assert s.run() == 0, s.out
    (s.b / "extra").write_text("x")
    for n in ("-a b", "\\x *[q]", "new\nline", "d1/f0001"):
        _lose(s.b / n)
    calls = tmp_path / "calls"
    _stand_in(tmp_path, s.script, "stat", f'[[ "$*" == *%Z* ]] && echo x >> {calls}')
    _note(s)
    assert s.run() == 0, s.out + s.log()
    got = tree(s.b)
    assert got.pop("extra") == b"x" and got == tree(s.a) and "4 file(s) in" in s.log()
    assert len(calls.read_text().split()) < 12


@pytest.mark.parametrize("tool", ["rclone", "rsync"])
def test_a_damaged_original_never_replaces_the_copy_nor_the_other_way_round(tmp_path, monkeypatch, tool):
    _needs(tool)
    s = Sync(tmp_path, monkeypatch, "oneway", tool, files=5)
    assert s.run() == 0, s.out
    _lose(s.a / "d1/f0001")
    _note(s)
    assert s.run() == 0, s.out
    assert (s.b / "d1/f0001").read_text() == "good 1" and (s.a / "d1/f0001").read_bytes() == b"\0" * 6
    assert "the originals were damaged" in s.log()


@pytest.mark.parametrize("side", ["a", "b"])
@pytest.mark.parametrize("checksums", [False, True])
def test_two_way_zeros_never_travel(tmp_path, monkeypatch, side, checksums):
    """Either side; the right size, shorter, or empty with a date of its own - which a two-way sync takes for an edit."""
    _two_way()
    s = Sync(tmp_path, monkeypatch, "bisync", files=30, **({"download_hash": True} if checksums else {}))
    (s.a / "lost.txt").write_text("x" * 9000)
    assert s.run() == 0, s.out
    assert s.run() == 0, s.out            # (rclone has the lists from before its last run from the second one on)
    good = tree(s.a)
    x, y = (s.a, s.b) if side == "a" else (s.b, s.a)
    _lose(x / "d1/f0001")
    _lose(x / "d2/f0002", 0)
    (x / "d3/f0003").write_bytes(b"")
    (x / "d4/f0004").write_bytes(b"\0" * 5000)
    st = (x / "lost.txt").stat()
    (x / "lost.txt").write_bytes(b"x" * 4096)
    os.utime(x / "lost.txt", ns=(st.st_atime_ns, st.st_mtime_ns))
    (y / "d5/f0005").write_text("an edit on the good side")
    good["d5/f0005"] = b"an edit on the good side"
    _note(s)
    _went_off(s, tmp_path, "crash" if side == "a" else "unknown")
    assert s.run(BM_BOOT_TIME=str(int(time.time()) + 5)) == 0, s.out + s.log()
    assert tree(s.a) == good and tree(s.b) == good
    assert "damaged by a power cut" in s.log()


def _went_off(s: Sync, tmp_path, how: str) -> None:
    """`last -x shutdown reboot`, as it looks after the power went, after a proper shutdown, and where it knows nothing."""
    said = {"crash": "reboot\nreboot\nshutdown\nreboot", "clean": "reboot\nshutdown\nreboot", "unknown": "reboot\nreboot"}[how]
    b = tmp_path / "bin"
    b.mkdir(exist_ok=True)
    (b / "last").write_text("#!/bin/bash\ncat <<'E'\n" + "".join(f"{x:8} system x\n" for x in said.split()) + "\nwtmp begins\nE\n")
    (b / "last").chmod(0o755)
    t = s.script.read_text()
    if f"{b}:" not in t:
        s.script.write_text(t.replace('export PATH="', f'export PATH="{b}:'))


@pytest.mark.parametrize("side", ["a", "b"])
def test_two_way_after_a_restart_with_no_run_cut_off(tmp_path, monkeypatch, side):
    """You saved a file, the power went: it's empty. The sync wasn't running, and carried the empty file over the good one."""
    _two_way()
    s = Sync(tmp_path, monkeypatch, "bisync", files=30)
    assert s.run() == 0, s.out
    good = tree(s.a)
    x = getattr(s, side)
    (x / "d1/f0001").write_bytes(b"")
    (x / "d2/f0002").write_bytes(b"\0" * 8192)
    _went_off(s, tmp_path, "crash")
    m = next(Path(BM.sync_run_dirs(s.job)["bisync"]).glob("*.init"))
    os.utime(m, (time.time() - 100, time.time() - 100))
    assert s.run(BM_BOOT_TIME=str(int(time.time()))) == 0, s.out + s.log()
    assert tree(s.a) == good and tree(s.b) == good
    # emptied by somebody since the start: theirs, and it goes across
    (x / "d1/f0001").write_bytes(b"")
    os.utime(m, (time.time() - 9000, time.time() - 9000))
    assert s.run(BM_BOOT_TIME=str(int(time.time()) - 5000)) == 0, s.out + s.log()
    assert (s.a / "d1/f0001").read_bytes() == b"" == (s.b / "d1/f0001").read_bytes()
    # ... or before a proper shutdown, or where nobody knows how it went off
    for n, how in (("d3/f0003", "clean"), ("d4/f0004", "unknown")):
        _went_off(s, tmp_path, how)
        (x / n).write_bytes(b"")
        os.utime(m, (time.time() - 100, time.time() - 100))
        assert s.run(BM_BOOT_TIME=str(int(time.time()))) == 0, s.out + s.log()
        assert (s.a / n).read_bytes() == b"" == (s.b / n).read_bytes(), how


def test_two_way_nobody_can_tell_which_one_is_right(tmp_path, monkeypatch):
    _two_way()
    s = Sync(tmp_path, monkeypatch, "bisync", files=30)
    assert s.run() == 0, s.out
    st = (s.a / "d1/f0001").stat()
    (s.b / "d1/f0001").write_text("g##d 1")                  # (garbage, not zeros: exFAT shows what lay there before)
    os.utime(s.b / "d1/f0001", ns=(st.st_atime_ns, st.st_mtime_ns))
    _note(s)
    (s.a / "new").write_text("waits")
    assert s.run() == 7, s.out
    assert (s.a / "d1/f0001").read_text() == "good 1" and not (s.b / "new").exists()
    h = BM.sync_hold(s.job)
    assert h["kind"] == "cutoff" and h["files"] == 1 and "d1/f0001" in s.log()
    assert s.run() == 7 and s.run("--allow-deletes", "-1", str(s.b)) == 0, s.out + s.log()
    assert (s.b / "new").exists() and (s.a / "d1/f0001").read_text() == "good 1" and not BM.sync_hold(s.job)
    assert not _note(s, "").exists()


def test_a_bring_back_that_was_cut_off(tmp_path, monkeypatch):
    """The side being brought back holds zeros: "the files are back" - and the good side is the other one, whatever the zeros' date."""
    _two_way()
    s = Sync(tmp_path, monkeypatch, "bisync", files=30)
    assert s.run() == 0, s.out
    good = tree(s.a)
    _lose(s.b / "d1/f0001")
    n = _note(s)
    n.with_name(n.name.replace(".writing.", ".bringing.")).write_text("2\n")
    assert s.run() == 0, s.out + s.log()
    assert tree(s.a) == good == tree(s.b) and "The files are back" in s.log()


def test_a_run_that_was_ended_without_a_restart_costs_no_comparing(tmp_path, monkeypatch):
    _needs("rclone")
    s = Sync(tmp_path, monkeypatch, "oneway", files=5)
    assert s.run() == 0, s.out
    _lose(s.b / "d1/f0001")
    n = _note(s, Path("/proc/sys/kernel/random/boot_id").read_text().strip())
    assert s.run() == 0, s.out
    assert "compared by what's in them" not in s.log() and not n.exists()


@pytest.mark.parametrize("tool", ["rclone", "rsync"])
def test_the_note_is_there_while_it_writes(tmp_path, monkeypatch, tool):
    """Killed in the middle: the note stays, with this start of the computer; a damaged note counts by its own date."""
    _needs(tool)
    s = Sync(tmp_path, monkeypatch, "oneway", tool, files=5)
    real = shutil.which(tool)
    _stand_in(tmp_path, s.script, tool, 'case " $* " in *" -n "*|*--dry-run*|*--version*|*" lsf "*|*--list-only*) ;; '
              f'*" {s.a}"*) {shlex.quote(str(real))} "$@"; kill -9 0 ;; esac')
    subprocess.run(["setsid", "-w", "bash", str(s.script)], env=s.env, capture_output=True, timeout=100)
    n = _note(s, "")
    assert n.read_text().split()[1] == Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    (tmp_path / "bin" / tool).unlink()
    _lose(s.b / "d1/f0001")
    n.write_bytes(b"\0" * 47)
    assert s.run() == 0, s.out + s.log()
    assert tree(s.a) == tree(s.b) and not n.exists()


@pytest.mark.parametrize("mode", ["oneway", "bisync"])
def test_a_folder_here_and_a_place_rclone_reaches(tmp_path, monkeypatch, mode):
    """The other side isn't a folder of this computer (a remote): by its checksums, and by what's in it where it knows none (crypt)."""
    _two_way()
    far = tmp_path / "far"
    far.mkdir()
    conf = tmp_path / "rclone.conf"
    pw = subprocess.run(["rclone", "obscure", "pw"], capture_output=True, text=True).stdout.strip()
    conf.write_text(f"[far{mode}]\ntype = alias\nremote = {far}\n\n[sec{mode}]\ntype = crypt\nremote = {tmp_path / 'enc'}\npassword = {pw}\n")
    monkeypatch.setenv("RCLONE_CONFIG", str(conf))
    for i, remote in enumerate((f"far{mode}:", f"sec{mode}:")):
        s = Sync(tmp_path / str(i), monkeypatch, mode, files=0) if (tmp_path / str(i)).mkdir() is None else None
        job = {**s.job, "id": f"r{i}", "source": remote + "x", "dest": str(s.b)}
        assert BM.ensure_sync_marker(remote + "x")[0]
        for n in ("one", "two"):
            (tmp_path / n).write_text(f"good {n}")
            subprocess.run(["rclone", "--config", str(conf), "copyto", str(tmp_path / n), f"{remote}x/{n}"], check=True)
        ok, err = BM.apply_sync_job({"syncs": [job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}, job)
        assert ok, err
        s.job, s.script = job, Path(job["script_path"])
        s.a = remote + "x"
        assert s.run() == 0, s.out + s.log()
        assert (s.b / "one").read_text() == "good one"
        _lose(s.b / "one")
        _note(s)
        assert s.run() == 0, s.out + s.log()
        assert (s.b / "one").read_text() == "good one", (remote, s.log())
        there = subprocess.run(["rclone", "--config", str(conf), "cat", f"{remote}x/one"], capture_output=True, text=True).stdout
        assert there == "good one"


def test_rsync_to_a_server_that_went_off(tmp_path, monkeypatch):
    """The copy is on another computer: asked there (a stand-in for ssh), and only when that one was off since."""
    _needs("rsync")
    b = tmp_path / "bin"
    b.mkdir()
    (b / "ssh").write_text('#!/bin/bash\nwhile [[ "$1" == -* ]]; do case "$1" in -o|-l|-p|-i) shift 2 ;; *) shift ;; esac; done\nshift\n'
                           'echo "$*" >> "$SSHLOG"\nexec sh -c "$*"\n')
    (b / "ssh").chmod(0o755)
    up = tmp_path / "uptime"
    up.write_text("5.00 1.00\n")
    (b / "cut").write_text(f'#!/bin/bash\n[[ "${{@: -1}}" == /proc/uptime ]] && set -- "${{@:1:$#-1}}" {up}\nexec {shutil.which("cut")} "$@"\n')
    (b / "cut").chmod(0o755)
    s = Sync(tmp_path, monkeypatch, "oneway", "rsync", files=5)
    s.env |= {"SSHLOG": str(tmp_path / "ssh.log")}
    t = s.script.read_text()
    t = t.replace('export PATH="', f'export PATH="{b}:')
    BM.helper_path(s.script, "dests").write_text(f"nas:{s.b}\n")      # (Path 2: its list beside the script)
    # (its .sync marker over SSH isn't what's looked at here)
    t = t.replace("COUNT_FILE=\"\"\nrun_job() {", "check_marker() { MARKER_INFO=; return 0; }\nCOUNT_FILE=\"\"\nrun_job() {", 1)
    s.script.write_text(t)
    assert t.count(f'export PATH="{b}:') == 2 and s.run() == 0, s.out + s.log()
    assert "sync" not in s.log().split("Note:")[-1] or "can't be asked" not in s.log(), s.log()
    n = Path(BM.sync_run_dirs(s.job)["status"]) / f"{s.job['id']}.writing.{hashlib.md5(f'{s.a}|nas:{s.b}'.encode()).hexdigest()[:12]}"
    assert not n.exists()
    for uptime, back in (("99999999.0 1\n", False), ("5.0 1\n", True)):
        _lose(s.b / "d1/f0001")
        up.write_text(uptime)
        n.write_text(f"{int(time.time()) - 50} another\n")
        assert s.run() == 0, s.out + s.log()
        assert ((s.b / "d1/f0001").read_text() == "good 1") == back, s.log()


# ---------- "done" is on the disk ----------
def _sync_tool(tmp_path, script: Path | None, body: str) -> Path:
    """`sync` first on the script's PATH: noted, then BODY, then the real one."""
    log = tmp_path / "sync.log"
    _stand_in(tmp_path, script, "sync", f'echo "$*" >> {shlex.quote(str(log))}\n{body}')
    return log


@pytest.mark.parametrize("mode,tool", [*ONE_WAY, ("bisync", "rclone")])
def test_a_run_is_ok_once_its_on_the_disk(tmp_path, monkeypatch, mode, tool):
    _two_way() if mode == "bisync" else _needs(tool)
    s = Sync(tmp_path, monkeypatch, mode, tool, files=5)
    fail = tmp_path / "fail"
    fail.write_text("")
    log = _sync_tool(tmp_path, s.script, f'if [[ "$1" == -f && -e {fail} ]]; then echo "sync: error syncing \'$3\': Input/output error" >&2; exit 1; fi')
    assert s.run() not in (0, 7), s.out
    assert s.state()[1] == "error" and "isn't safely on the disk" in s.log() and "Input/output error" in s.log()
    assert not list(Path(BM.sync_run_dirs(s.job)["bisync"]).glob(f"bisync_{hashlib.md5(f'{s.a}|{s.b}'.encode()).hexdigest()}.init*"))
    # refused: those files may be lost, though the computer never went off
    assert _note(s, "").read_text().split()[1] == "failed"
    _lose(s.b / "d1/f0001")
    fail.unlink()
    r = s.run(*(["--resync"] if mode == "bisync" else []))
    assert r == 0, s.out + s.log()
    assert tree(s.a) == tree(s.b) and s.state()[1] == "ok" and not _note(s, "").exists()
    want = {str(s.b)} | ({str(s.a)} if mode == "bisync" else set())
    assert {x.split()[-1] for x in log.read_text().splitlines() if x.startswith("-f")} == want
    # nothing to copy: no disk is woken for it
    log.write_text("")
    assert s.run() == 0, s.out
    assert not [x for x in log.read_text().splitlines() if x.startswith("-f")], log.read_text()   # (not "-f" anywhere: a temp folder's random name can hold it)


def test_a_disk_that_never_answers(tmp_path, monkeypatch):
    _needs("rsync")
    s = Sync(tmp_path, monkeypatch, "oneway", "rsync", files=5)
    _sync_tool(tmp_path, s.script, '[[ "$1" == -f ]] && { trap "" TERM; exec sleep 60; }')
    t = time.time()
    assert s.run(BM_FLUSH_SECS="1") not in (0, 7), s.out
    # (well before the disk would answer: a run that waited for it takes 60 s; 15 s was too little for a computer out of
    # memory, 2026-12-25)
    assert time.time() - t < 45 and "didn't have it all after" in s.log() and s.state()[1] == "error"
    (tmp_path / "bin/sync").unlink()
    assert s.run() == 0, s.out            # (and what still hangs holds none of the run's locks)
    assert s.state()[1] == "ok"


def test_flush_with_an_old_sync_and_on_other_filesystems(tmp_path):
    b = tmp_path / "bin"
    b.mkdir()
    log = tmp_path / "log"

    def put(name, body):
        (b / name).write_text("#!/bin/bash\n" + body)
        (b / name).chmod(0o755)

    def flush():
        log.write_text("")
        r = subprocess.run(["bash", "-c", BM.FLUSH_BASH + 'bm_flush "$1" || { echo "$BM_FLUSH_WHY"; exit 1; }', "x", str(tmp_path)], capture_output=True,
                           text=True, env={**os.environ, "PATH": f"{b}:{os.environ['PATH']}"}, timeout=60)
        return r.returncode, log.read_text().splitlines(), r.stdout
    put("sync", f'echo "$*" >> {log}; [[ "$1" == -f ]] && {{ echo "sync: invalid option -- \'f\'" >&2; exit 1; }}; exit 0')
    assert flush()[:2] == (0, [f"-f -- {tmp_path}", ""])
    put("findmnt", f'echo "$*" >> {log}.m; [[ "$*" == *--target* ]] && echo fuse.mergerfs || printf "/d1\\n/d\\\\x202\\n"')
    put("sync", f'echo "$*" >> {log}; exit 0')
    assert flush()[:2] == (0, ["-f -- /d1", "-f -- /d 2"])
    put("findmnt", "echo fuse.sshfs")
    assert flush()[:2] == (0, [])
    put("findmnt", "echo ext4")
    put("sync", 'echo "sync: error syncing \'x\': No space left on device" >&2; exit 1')
    rc, _, out = flush()
    assert rc == 1 and "No space left" in out
    # a share that knows no such thing for a folder: not "refused" (every tar archive to it failed)
    put("sync", f'echo "$*" >> {log}; [[ "$1" ]] && {{ echo "sync: error syncing \'x\': Invalid argument" >&2; exit 1; }}; exit 0')
    assert flush()[0] == 0


@pytest.mark.parametrize("what", ["file", "name"])
def test_a_tar_archive_the_disk_refused_is_none(tmp_path, monkeypatch, what):
    _needs("tar"), _needs("gzip")
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
    src, dest, other = tmp_path / "docs", tmp_path / "arch", tmp_path / "other"
    for d in (src, dest, other):
        d.mkdir()
    (src / "a").write_text("a")
    assert BM.ensure_sync_marker(str(src))[0]
    j = {"name": "t", "engine": "tar", "source": str(src), "sources": [str(src)], "repo": str(dest), "extra_repos": [{"repo": str(other)}], "compression": "gzip",
         "keep_last": 1, "schedule": "manual", "excludes": ""}
    BM.generate_engine_backup_files(j, {"restic_jobs": [], "backup_jobs": [j], "backrest_jobs": [], "syncs": []})
    script = BM.backup_script_path("tar", "t")
    run = lambda: subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=100, env={**os.environ, "PATH": f"{tmp_path}/bin:{os.environ['PATH']}"})        # noqa: E731
    assert run().returncode == 0
    old = {d: [p.name for p in d.glob("*.tar.gz")] for d in (dest, other)}
    assert all(len(x) == 1 for x in old.values())
    time.sleep(1.1)
    hit = '*.partial' if what == "file" else f'"-- {dest}"|"-- {other}"'
    _sync_tool(tmp_path, None, f'case "$*" in {hit}) echo "sync: error syncing: Input/output error" >&2; exit 1 ;; esac')
    r = run()
    assert r.returncode == 1 and "Input/output error" in r.stdout, r.stdout
    for d in (dest, other):
        assert set(old[d]) <= {p.name for p in d.iterdir()}, "an old archive went for one that isn't on the disk"
        assert what == "name" or not list(d.glob("*.partial")) and len(list(d.glob("*.tar.gz"))) == 1


def test_an_emptied_password_check_doesnt_stop_every_backup(tmp_path, monkeypatch):
    for t in ("tar", "gzip", "gpg"):
        _needs(t)
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
    src, dest = tmp_path / "docs", tmp_path / "arch"
    src.mkdir(), dest.mkdir()
    (src / "a").write_text("a")
    assert BM.ensure_sync_marker(str(src))[0]
    (tmp_path / "pw").write_text("pw\n")
    j = {"name": "tp", "engine": "tar", "source": str(src), "sources": [str(src)], "repo": str(dest), "compression": "gzip", "keep_last": 5, "schedule": "manual",
         "excludes": "", "encrypt": True, "password_file": str(tmp_path / "pw")}
    BM.generate_engine_backup_files(j, {"restic_jobs": [], "backup_jobs": [j], "backrest_jobs": [], "syncs": []})
    script = BM.backup_script_path("tar", "tp")
    run = lambda: subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=100)        # noqa: E731
    r = run()
    if r.returncode and "gpg" in r.stdout:
        pytest.skip("gpg can't run here")
    chk = dest / "tp.pwcheck.gpg"
    for lost in (b"", b"\0" * 90):
        assert chk.stat().st_size > 0
        chk.write_bytes(lost)
        time.sleep(1.1)
        r = run()
        assert r.returncode == 0 and chk.read_bytes().strip(b"\0"), r.stdout
    (tmp_path / "pw").write_text("another\n")
    time.sleep(1.1)
    assert run().returncode == 1            # (what it's there for)


def test_dumps_the_disk_refused_push_no_older_one_out(tmp_path):
    out = tmp_path / "dumps"
    out.mkdir()
    (out / "db-2020-01-01_000000.sql.gz").write_text("the good one")
    b = tmp_path / "bin"
    b.mkdir()
    (b / "docker").write_text("#!/bin/bash\necho dump\n")
    (b / "docker").chmod(0o755)
    hook = tmp_path / "h.pre.sh"
    hook.write_text(BM.pre_hook_script([{"type": "postgres", "container": "db", "folder": str(out), "keep": 1}], "docker"))
    run = lambda: subprocess.run(["bash", str(hook)], capture_output=True, text=True, timeout=60, env={**os.environ, "PATH": f"{b}:{os.environ['PATH']}"})        # noqa: E731
    _sync_tool(tmp_path, None, 'echo "sync: error syncing \'x\': Input/output error" >&2; exit 1')
    r = run()
    assert r.returncode == 1 and "FAILED" in r.stdout and [p.name for p in out.iterdir()] == ["db-2020-01-01_000000.sql.gz"], r.stdout + r.stderr
    log = _sync_tool(tmp_path, None, "")
    log.write_text("")
    r = run()
    assert r.returncode == 0, r.stdout + r.stderr
    assert len(list(out.iterdir())) == 1 and not (out / "db-2020-01-01_000000.sql.gz").exists()
    did = log.read_text().splitlines()
    assert did[0].endswith(".part") and did[1] == f"-- {out}/"


def test_a_config_backup_is_on_the_disk_before_an_older_one_goes(tmp_path, monkeypatch):
    src = tmp_path / "x.tar.gz"
    src.write_bytes(b"whole")
    seen = []
    real = os.fsync
    monkeypatch.setattr(BM.os, "fsync", lambda fd: (seen.append(os.readlink(f"/proc/self/fd/{fd}")), real(fd))[1])
    ok, err, where = BM.deliver_config_archive(src, "c.tar.gz", BM.LOCAL_SOURCE, str(tmp_path / "out"))
    assert ok and Path(where).read_bytes() == b"whole" and any(".c.tar.gz" in x for x in seen) and str(tmp_path / "out") in seen

    def bad(fd):
        raise OSError(5, "Input/output error")
    monkeypatch.setattr(BM.os, "fsync", bad)
    ok, err, where = BM.deliver_config_archive(src, "d.tar.gz", BM.LOCAL_SOURCE, str(tmp_path / "out"))
    assert not ok and "Input/output" in err and not list((tmp_path / "out").glob("*d.tar.gz*"))
    # (a filesystem that has no such thing)
    monkeypatch.setattr(BM.os, "fsync", lambda fd: (_ for _ in ()).throw(OSError(22, "Invalid argument")))
    assert BM.deliver_config_archive(src, "e.tar.gz", BM.LOCAL_SOURCE, str(tmp_path / "out"))[0]


def test_the_apps_restores_end_once_theyre_on_the_disk(tmp_path, monkeypatch):
    log = _sync_tool(tmp_path, None, f'[[ -e {tmp_path}/fail ]] && {{ echo "sync: error syncing: Input/output error" >&2; exit 1; }}')
    monkeypatch.setenv("PATH", f"{tmp_path}/bin:{os.environ['PATH']}")
    cmd = BM.restore_on_disk(["sh", "-c", f"echo back > '{tmp_path}/a b'; exit ${{R:-0}}"], [f"{tmp_path}/a b", f"{tmp_path}/not/there"])
    assert subprocess.run(cmd, timeout=60).returncode == 0 and (tmp_path / "a b").read_text() == "back\n"
    assert log.read_text().splitlines() == [f"-f -- {tmp_path}/a b"]            # (one filesystem, once)
    assert subprocess.run(cmd, timeout=60, env={**os.environ, "R": "3"}).returncode == 3
    (tmp_path / "fail").write_text("")
    r = subprocess.run(cmd, timeout=60, capture_output=True, text=True)
    assert r.returncode == 1 and "Input/output error" in r.stdout
    assert BM.on_disk_problem(str(tmp_path))
    (tmp_path / "fail").unlink()
    assert BM.on_disk_problem(str(tmp_path)) == ""
    root = BM.restore_on_disk(["sudo", "-n", "restic", "restore"], ["/"])
    assert root[:3] == ["sudo", "-n", "bash"] and root[-2:] == ["restic", "restore"] and root.count("sudo") == 1


@pytest.mark.parametrize("engine", ["tar", "restic"])
def test_a_scripts_own_restore_too(tmp_path, monkeypatch, engine):
    _needs(engine), _needs("gzip")
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
    src = tmp_path / "docs"
    src.mkdir()
    (src / "a").write_text("a")
    assert BM.ensure_sync_marker(str(src))[0]
    (tmp_path / "pw").write_text("pw\n")
    j = {"name": f"sr{engine}", "engine": engine, "source": str(src), "sources": [str(src)], "repo": str(tmp_path / "repo"), "compression": "gzip", "keep_last": 5,
         "schedule": "manual", "excludes": "", "password_file": str(tmp_path / "pw")}
    if engine == "restic":
        BM.generate_restic_backup_files(j, {"restic_jobs": [j], "backup_jobs": [], "backrest_jobs": [], "syncs": []})
        script = BM.SCRIPTS_DIR / f"restic-backup-{j['name']}.sh"
    else:
        BM.generate_engine_backup_files(j, {"restic_jobs": [], "backup_jobs": [j], "backrest_jobs": [], "syncs": []})
        script = BM.backup_script_path(engine, j["name"])
    env = {**os.environ, "PATH": f"{tmp_path}/bin:{os.environ['PATH']}"}
    run = lambda *a: subprocess.run(["bash", str(script), *a], capture_output=True, text=True, timeout=200, env=env)        # noqa: E731
    assert run().returncode == 0
    rid = "latest" if engine == "restic" else next((tmp_path / "repo").glob("*.tar.gz")).name
    log = _sync_tool(tmp_path, None, "")
    log.write_text("")
    r = run("--restore", rid, str(tmp_path / "back"))
    assert r.returncode == 0 and f"-f -- {tmp_path}/back" in log.read_text() and list((tmp_path / "back").rglob("a")), r.stdout + r.stderr
    _sync_tool(tmp_path, None, 'echo "sync: error syncing: Input/output error" >&2; exit 1')
    assert run("--restore", rid, str(tmp_path / "back2")).returncode == 1


def test_the_restore_script_says_back_once_its_on_the_disk(tmp_path):
    """Refused by the disk: not "brought back", and the note that says which files may be half stays."""
    _needs("tar")
    docs, src = tmp_path / "home/Docs", tmp_path / "old/Docs"
    src.mkdir(parents=True), (tmp_path / "repo").mkdir(), docs.mkdir(parents=True)
    (src / "a").write_text("a")
    subprocess.run(["tar", "-czf", tmp_path / "repo/j-2026-12-01_01-00-00.tar.gz", "-C", src.parent, "Docs"], check=True)
    D = _helper(tmp_path, {"backup_jobs": [{"name": "j", "engine": "tar", "repo": str(tmp_path / "repo"), "sources": [str(docs)]}], "syncs": []}, host="pc")
    assert D("check", "tar:j")[0] in ("part", "empty")
    stub = tmp_path / "sbin/sync"
    stub.write_text('#!/bin/bash\necho "sync: error syncing: Input/output error" >&2; exit 1\n')
    stub.chmod(0o755)
    with pytest.raises(AssertionError, match="refused them"):
        D("bring", "tar:j")
    notes = tmp_path / "home/.config/backupmanager/restoring"
    assert list(notes.glob("*.json"))
    stub.unlink()
    assert D("check", "tar:j")[0] in ("part", "ok")
    D("bring", "tar:j")
    assert (docs / "a").read_text() == "a"


def test_btrfs_replication_counts_what_is_on_the_other_disk(tmp_path):
    rep = repl.Rep(tmp_path)
    (tmp_path / "data").mkdir()
    text = rep.script("p", str(tmp_path / "data"))
    r = rep.run(text, 0)
    assert r.returncode == 0 and len(rep.copies()) == 1, r.stdout + r.stderr
    bad = text.replace("E=\\$(LC_ALL=C sync -f", "E=\\$(echo 'sync: error syncing: Input/output error' && false && sync -f")
    assert bad != text
    r = rep.run(bad, 3600)
    assert r.returncode == 1 and "couldn't say that it's on its disk" in r.stdout and "Input/output error" in r.stdout, r.stdout + r.stderr
    r = rep.run(text, 7200)
    assert r.returncode == 0 and "incremental: " in r.stdout, r.stdout + r.stderr


# ---------- Borg's cache ----------
def _borg(tmp_path, monkeypatch):
    _needs("borg")
    if not subprocess.run(["borg", "--version"], capture_output=True, text=True).stdout.startswith("borg 1."):
        pytest.skip("needs Borg 1.x")
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
    src = tmp_path / "docs"
    src.mkdir()
    (src / "a").write_bytes(os.urandom(50000))
    assert BM.ensure_sync_marker(str(src))[0]
    (tmp_path / "pw").write_text("pw\n")
    j = {"name": "bc", "engine": "borg", "source": str(src), "sources": [str(src)], "repo": str(tmp_path / "repo"), "schedule": "manual", "excludes": "",
         "password_file": str(tmp_path / "pw")}
    BM.generate_engine_backup_files(j, {"restic_jobs": [], "backup_jobs": [j], "backrest_jobs": [], "syncs": []})
    env = {k: v for k, v in os.environ.items() if not k.startswith("BORG_")} | {"HOME": str(tmp_path / "h"), "XDG_CACHE_HOME": str(tmp_path / "h/c a")}
    env.pop("XDG_CONFIG_HOME", None)

    def run(*a):
        return subprocess.run(["bash", str(BM.backup_script_path("borg", "bc")), *a], capture_output=True, text=True, timeout=200, env=env)
    r = run()
    assert r.returncode == 0, r.stdout + r.stderr
    cache = next(p for p in (tmp_path / "h/c a/borg").iterdir() if len(p.name) == 64)
    return run, cache, env


@pytest.mark.parametrize("lost", ["config", "chunks", "files", "cut/config", "cut/chunks"])
@pytest.mark.parametrize("what", [b"", b"\0", None])
def test_a_damaged_borg_cache_is_set_aside(tmp_path, monkeypatch, lost, what):
    run, cache, env = _borg(tmp_path, monkeypatch)
    sec = {p: p.read_bytes() for p in (tmp_path / "h/.config/borg/security").rglob("*") if p.is_file()}
    assert sec
    if lost.startswith("cut/"):      # (cut in the middle: Borg puts its own copy from before back - the copy is what's empty)
        shutil.copytree(cache, tmp_path / "act")
        (tmp_path / "act").rename(cache / "txn.active")
        f = cache / "txn.active" / lost[4:]
    else:
        f = cache / lost
    f.write_bytes(f.read_bytes()[:f.stat().st_size // 2] if what is None else what * f.stat().st_size)      # (None: only its first half)
    time.sleep(1.1)
    r = run()
    assert r.returncode == 0, r.stdout + r.stderr
    aside, own = list(cache.parent.glob("*.damaged-*")), what == b"\0" and "chunks" in lost
    # (own: Borg 1.4.4 makes those anew by itself, older ones crash and it's set aside. Either way the backup has to be whole)
    assert (own or bool(aside) == (lost != "files")) and "Unreachable" not in r.stdout
    c = subprocess.run(["borg", "check", "--verify-data", str(tmp_path / "repo")], capture_output=True, text=True, env={**env, "BORG_PASSPHRASE": "pw"})
    assert c.returncode == 0, c.stdout + c.stderr
    n = subprocess.run(["borg", "list", "--short", str(tmp_path / "repo")], capture_output=True, text=True, env={**env, "BORG_PASSPHRASE": "pw"})
    assert len(n.stdout.split()) == 2, n.stdout + n.stderr
    assert all(p.exists() for p in sec)
    time.sleep(1.1)
    assert run().returncode == 0 and len(list(cache.parent.glob("*.damaged-*"))) <= 1


def test_a_replaced_borg_repository_is_still_refused(tmp_path, monkeypatch):
    """An older copy of the repository put in its place: Borg's own warning - with its cache whole, and with it damaged."""
    run, cache, env = _borg(tmp_path, monkeypatch)
    shutil.copytree(tmp_path / "repo", tmp_path / "older")
    time.sleep(1.1)
    assert run().returncode == 0
    shutil.rmtree(tmp_path / "repo")
    (tmp_path / "older").rename(tmp_path / "repo")
    time.sleep(1.1)
    r = run()
    assert r.returncode == 1 and not list(cache.parent.glob("*.damaged-*")), r.stdout
    (cache / "config").write_bytes(b"")
    r = run()
    assert r.returncode == 1 and re.search("newer than repository|attack|replay", r.stdout, re.I), r.stdout


# ---------- the app ----------
async def test_the_question_after_a_cut_is_shown(tmp_path, monkeypatch):
    _two_way()
    s = Sync(tmp_path, monkeypatch, "bisync", files=3)
    h = Path(BM.sync_run_dirs(s.job)["status"]) / f"{s.job['id']}.held.{'0' * 12}"
    h.write_text(f"cutoff 4\n{s.b}\n")
    said = []
    monkeypatch.setattr(BM.BackupManagerApp, "_confirm", lambda self, title, text, *a, **k: said.append((title, text)))
    async with BM.BackupManagerApp().run_test(size=(160, 50)) as pilot:
        pilot.app._sync_hold_apply(s.job)
    assert said and "as they are" in said[0][0] and "4 file(s) differ" in said[0][1]
    h.unlink()


# ---------- looked at again: what still got through ----------
def _last(s: Sync, tmp_path, lines: list[str]) -> None:
    _went_off(s, tmp_path, "unknown")
    (tmp_path / "bin/last").write_text("#!/bin/bash\ncat <<'E'\n" + "\n".join(lines) + "\n\nwtmp begins\nE\n")


@pytest.mark.parametrize("old_lists", [True, False])
@pytest.mark.parametrize("side", ["a", "b"])
def test_two_way_files_a_side_never_got_arent_deletions(tmp_path, monkeypatch, side, old_lists):
    """rclone saves its lists first, the files reach the (slow) disk later: a new one that's gone, and an old version that's there again after
    the cut were taken for your deletion and your edit - and the good ones were deleted and replaced."""
    _two_way()
    s = Sync(tmp_path, monkeypatch, "bisync", files=30)
    assert s.run() == 0, s.out
    x, y = (s.a, s.b) if side == "a" else (s.b, s.a)
    old = (x / "d1/f0001").stat()
    (y / "d1/f0001").write_text("the new version")
    (y / "new").write_text("new")
    (y / "d3/f0003").unlink()
    _note(s)
    n = _note(s, "").read_text()
    _note(s, "").unlink()
    assert s.run() == 0 and (x / "new").exists(), s.out
    (x / "new").unlink()                                    # (what the disk of X has after the cut)
    (x / "d1/f0001").write_text("good 1")
    os.utime(x / "d1/f0001", ns=(old.st_atime_ns, old.st_mtime_ns))
    _note(s, "").write_text(n)
    (y / "d2/f0002").write_text("yours, since")
    if not old_lists:
        for f in (Path.home() / ".cache/rclone/bisync").glob("*-old"):
            f.unlink()
    rc = s.run()
    assert (y / "d1/f0001").read_text() == "the new version" and (y / "new").read_text() == "new", s.log()
    if old_lists:
        assert rc == 0 and tree(s.a) == tree(s.b) and (x / "new").exists() and (x / "d2/f0002").read_text() == "yours, since", s.log()
        assert "changed on both sides" not in s.log() and not (x / "d3/f0003").exists()
    else:
        assert rc == 7 and BM.sync_hold(s.job)["kind"] == "join"


@pytest.mark.parametrize("mode,tool", [("oneway", "rclone"), ("copy", "rsync"), ("bisync", "rclone")])
def test_a_drive_pulled_out_while_it_ran(tmp_path, monkeypatch, mode, tool):
    """The computer never went off, so the note was thrown away at the next run: the files the drive never got stayed zeros for good."""
    _two_way() if mode == "bisync" else _needs(tool)
    s = Sync(tmp_path, monkeypatch, mode, tool, files=30)
    assert s.run() == 0, s.out
    (s.a / "new").write_text("new")
    real = shutil.which(tool)
    _stand_in(tmp_path, s.script, tool, f'{shlex.quote(str(real))} "$@"; R=$?; case " $* " in *" -n "*|*--dry-run*|*" lsf "*|*" cat "*|*--version*|*--list-only*) ;; '
              f'*"{s.b}"*) [[ -e "{s.b}/new" && ! -e "{s.b}.disk" ]] && mv "{s.b}" "{s.b}.disk" && mkdir "{s.b}" ;; esac; exit $R')
    assert s.run() not in (0, 7), s.out
    s.b.rmdir() if not any(s.b.iterdir()) else shutil.rmtree(s.b)
    (tmp_path / "b.disk").rename(s.b)
    (tmp_path / "bin" / tool).unlink()
    _lose(s.b / "new")
    r = s.run()
    assert r == 0, s.out + s.log()
    assert (s.a / "new").read_text() == "new" == (s.b / "new").read_text(), s.log()
    assert not _note(s, "").exists()


def test_two_way_a_cut_and_then_a_proper_shutdown(tmp_path, monkeypatch):
    """The sync runs again only the next day: the last time the computer went off, it was shut down as it should be."""
    _two_way()
    s = Sync(tmp_path, monkeypatch, "bisync", files=30)
    assert s.run() == 0, s.out
    good = tree(s.a)
    iso = lambda ago: time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(time.time() - ago))        # noqa: E731
    _last(s, tmp_path, [f"reboot   system boot  6.1 {iso(5)}   still running", f"shutdown system down 6.1 {iso(10)} - {iso(5)}  (00:00)",
                        f"reboot   system boot  6.1 {iso(-30)} - {iso(10)} (00:10)", f"reboot   system boot  6.1 {iso(9000)} - {iso(-30)} (01:10)",
                        f"shutdown system down 6.1 {iso(9100)} - {iso(9000)}  (00:00)"])
    (s.a / "d1/f0001").write_bytes(b"")
    _note(s, ago=60)
    assert s.run(BM_BOOT_TIME=str(int(time.time()) + 5)) == 0, s.out + s.log()
    assert tree(s.a) == good == tree(s.b), s.log()


@pytest.mark.parametrize("side", ["a", "b"])
def test_two_way_half_a_file_is_no_second_version(tmp_path, monkeypatch, side):
    """The same date, shorter, and something else in it: rclone renamed BOTH (.conflict1, .conflict2)."""
    _two_way()
    s = Sync(tmp_path, monkeypatch, "bisync", files=30)
    (s.a / "doc").write_text("x" * 9000)
    old = time.time() - 9000
    os.utime(s.a / "doc", (old, old))
    assert s.run() == 0, s.out
    good = tree(s.a)
    x = getattr(s, side)
    (x / "doc").write_text("x" * 4000 + "?" * 96)
    os.utime(x / "doc", (old, old))
    _note(s, ago=0)
    s.run()
    assert not [n for n in {**tree(s.a), **tree(s.b)} if "conflict" in n], s.log()
    y = s.b if side == "a" else s.a
    assert tree(y) == good and (BM.sync_hold(s.job) or {}).get("kind") == "cutoff", s.log()


def _fat(s: Sync, tmp_path, side: Path, born: bool = True) -> None:
    """SIDE on a FAT / exFAT drive after a restart: the kernel gives a file's own date as its change time."""
    stat = shutil.which("stat")
    _stand_in(tmp_path, s.script, "stat", f'L="${{@: -1}}"; F=0; [[ "$L" == {side}* || "$PWD" == {side}* ]] && F=1\n'
              f'if (( F )); then [[ "$1 $2 $3" == "-f -c %T" ]] && {{ echo exfat; exit; }}\nA=(); for X in "$@"; do [[ "$X" == *%* && "$X" != /* && "$X" != ./* ]] && {{ X="${{X//%Z/%Y}}"; '
              + ("" if born else 'X="${X//%W/0}"; ') + '}; A+=("$X"); done; exec ' + f'{stat} "${{A[@]}}"; fi')
    _stand_in(tmp_path, s.script, "find", f'A=(); for X in "$@"; do [[ "$1" == {side}* ]] && X="${{X/#-newerct/-newermt}}" X="${{X/#-cmin/-mmin}}"; A+=("$X"); done; exec {shutil.which("find")} "${{A[@]}}"')


@pytest.mark.parametrize("born", [True, False])
@pytest.mark.parametrize("mode,tool", [*ONE_WAY, ("bisync", "rclone")])
def test_a_copy_on_a_usb_stick(tmp_path, monkeypatch, mode, tool, born):
    """FAT and exFAT keep no change time: after the restart an old document looked untouched, and its zeros were never found."""
    _two_way() if mode == "bisync" else _needs(tool)
    s = Sync(tmp_path, monkeypatch, mode, tool, files=30)
    old = time.time() - 90 * 86400
    for p in s.a.rglob("f*"):
        os.utime(p, (old, old))
    assert s.run() == 0, s.out
    good = tree(s.a)
    _lose(s.b / "d1/f0001")
    (s.b / "d2/f0002").write_text("g##d 2")                 # (what lay there before)
    os.utime(s.b / "d2/f0002", (old, old))
    _fat(s, tmp_path, s.b, born)
    _note(s)
    if mode == "bisync":
        (s.a / "d2/f0002").touch()                          # (looked at from the other side first or last: the stick's isn't the old, good one)
        os.utime(s.a / "d2/f0002", (old, old))
    r = s.run()
    assert tree(s.a) == good, s.log()
    if mode == "bisync":
        assert r == 7 and (s.b / "d2/f0002").read_text() == "g##d 2"
    else:
        assert r == 0 and tree(s.b) == good, s.log()


def test_a_clock_thats_behind_doesnt_cost_a_full_comparison(tmp_path, monkeypatch):
    """A small computer without a battery for its clock: the note and the last good run are "in the future"."""
    _needs("rsync")
    s = Sync(tmp_path, monkeypatch, "oneway", "rsync", files=30)
    assert s.run() == 0, s.out
    ok = Path(BM.sync_run_dirs(s.job)["status"]) / f"{s.job['id']}.ok"
    ok.write_text(str(int(time.time()) + 5 * 86400))
    n = _note(s)
    n.write_text(f"{int(time.time()) + 6 * 86400} another\n")
    _lose(s.b / "d1/f0001")                                 # (changed long before that run)
    assert s.run() == 0, s.out
    assert (s.b / "d1/f0001").read_bytes()[0] == 0 and not n.exists()


@pytest.mark.parametrize("mode,tool", [("oneway", "rclone"), ("oneway", "rsync"), ("bisync", "rclone")])
def test_what_a_sync_leaves_out_is_no_question_of_its(tmp_path, monkeypatch, mode, tool):
    _two_way() if mode == "bisync" else _needs(tool)
    s = Sync(tmp_path, monkeypatch, mode, tool, files=30, skip=["*.db"])
    assert s.run() == 0, s.out
    for n, a, b in (("x.db", b"\0" * 5, b"there"), ("y.db", b"mine!", b"other")):
        (s.a / n).write_bytes(a)
        (s.b / n).write_bytes(b)
        shutil.copystat(s.a / n, s.b / n)
    _note(s)
    assert s.run() == 0, s.out + s.log()
    assert "originals were damaged" not in s.log() and "nobody can tell" not in s.log()


def test_names_rclone_cant_be_given_are_said(tmp_path, monkeypatch):
    _needs("rclone")
    s = Sync(tmp_path, monkeypatch, "oneway", files=5)
    (s.a / "new\nline").write_text("good")
    bad = os.fsencode(s.a) + b"/b\xe9b\xe9"
    Path(os.fsdecode(bad)).write_text("good")
    assert s.run() == 0, s.out
    for p in (s.b / "new\nline", Path(os.fsdecode(os.fsencode(s.b) + b"/b\xe9b\xe9"))):
        if p.exists():
            _lose(p)
    _note(s)
    assert s.run() == 0, s.out
    assert "can't be given names like these" in s.log() and "new\\nline" in s.log(), s.log()


def test_a_name_that_ends_in_a_broken_letter_hides_no_other_file(tmp_path, monkeypatch):
    """bash 5.2 in a UTF-8 language: such a name swallowed the one after it in a list. That file stayed damaged, and nothing said so."""
    _needs("rclone")
    monkeypatch.setenv("LC_ALL", "C.UTF-8")
    s = Sync(tmp_path, monkeypatch, "oneway", files=30)
    for i in range(12):
        Path(os.fsdecode(os.fsencode(s.a) + b"/d%d/odd%d\xe9" % (i % 10, i))).write_text("good")
    assert s.run() == 0, s.out
    fine = [p for p in s.b.rglob("*") if p.is_file() and not p.name.startswith((".", "odd"))]
    assert len(fine) == 30
    for p in [*fine, *s.b.rglob("odd*")]:
        _lose(p)
    _note(s)
    assert s.run() == 0, s.out
    assert not [p.name for p in fine if p.read_bytes().strip(b"\0") == b""], s.log()[-3000:]


def test_the_light_look_at_very_many_files(tmp_path, monkeypatch):
    """After each restart that wasn't a clean one: never three programs for every file that changed."""
    _two_way()
    s = Sync(tmp_path, monkeypatch, "bisync", files=600)
    for n in ("-a b", "ü 'q' $x"):
        (s.a / n).write_text("good " + n)
    assert s.run() == 0, s.out
    good = tree(s.a)
    _lose(s.a / "-a b")
    (s.a / "ü 'q' $x").write_bytes(b"\0" * 900)
    (s.a / "d1/f0001").write_bytes(b"")
    _went_off(s, tmp_path, "crash")
    calls = tmp_path / "calls"
    _stand_in(tmp_path, s.script, "cmp", f"echo x >> {calls}")
    m = next(Path(BM.sync_run_dirs(s.job)["bisync"]).glob("*.init"))
    os.utime(m, (time.time() - 100, time.time() - 100))
    assert s.run(BM_BOOT_TIME=str(int(time.time()))) == 0, s.out + s.log()
    assert tree(s.a) == good == tree(s.b), s.log()
    assert len(calls.read_text().split()) < 40


def test_two_way_lists_are_on_the_disk_before_the_note_goes(tmp_path, monkeypatch):
    """rclone doesn't wait for the disk with its lists either: emptied, every edit since was held as "files differ"."""
    _two_way()
    (tmp_path / "x [1] y").mkdir()
    s = Sync(tmp_path / "x [1] y", monkeypatch, "bisync", files=5)
    assert s.run() == 0, s.out
    (s.a / "new").write_text("new")
    log = _sync_tool(tmp_path, s.script, f'[[ "$*" == *.path2.lst* ]] && ls "{_note(s, "").parent}" >> "{tmp_path}/sync.log"')
    assert s.run() == 0, s.out
    did = log.read_text()
    assert did.count(".path1.lst ") == 1 and did.count(".path2.lst-old") == 1 and _note(s, "").name in did.split(".path2.lst-old")[1], did


def test_a_folder_only_root_may_open_is_asked_as_root(tmp_path, monkeypatch):
    """A file root put back in a closed folder was "copied, but the disk refused it": the look at the disk was made as you."""
    asked = []
    monkeypatch.setitem(BM.on_disk_problem.__globals__, "_run_quiet", lambda cmd, timeout=60, **k: (asked.append(cmd), (0, ""))[1])
    assert BM.on_disk_problem("/closed/f", True) == "" and asked[-1][:3] == ["sudo", "-n", "bash"]
    assert BM.on_disk_problem("/mine/f") == "" and asked[-1][0] == "bash"
