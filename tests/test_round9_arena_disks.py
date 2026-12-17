"""Round 9 (2026-12-17): what the arena's disk crew found and reading the fixed code showed was still open. A drive that goes away between
the look at a job's folders and the backup; a mirror whose count of deletions couldn't be written because the system disk is full."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from conftest import load_bm
from test_round8_restic import box, holds, make, needs, run  # noqa: F401 (box: a fixture)
from test_round9_sync_run import Sync

BM = load_bm()


def put(d: Path, n: int) -> None:
    d.mkdir(exist_ok=True)
    for i in range(n):
        (d / f"{d.name}-{i}.txt").write_text(f"{d.name} {i}")


def goes_away(tmp: Path, script: Path, engine: str, drive: Path, bare: bool) -> Path:
    """The drive goes the moment the tool is started for the backup. Armed by making the returned file."""
    bins, armed = tmp / "goes", tmp / "armed"
    bins.mkdir()
    word = {"restic": "backup", "borg": "create", "kopia": "create", "tar": "--ignore-failed-read"}[engine]
    gone = f'mv "{drive}" "{drive}.disk"; mkdir "{drive}"' if bare else f'mkdir "{drive}.disk"; mv "{drive}"/*.txt "{drive}.disk/"'
    (bins / engine).write_text(f'#!/bin/bash\nfor a; do if [ "$a" = {word} ] && [ -e "{armed}" ]; then rm "{armed}"; {gone}; fi; done\n'
                               f'exec {shutil.which(engine)} "$@"\n')
    (bins / engine).chmod(0o755)
    s = script.read_text()
    assert s.startswith("#!")
    first, rest = s.split("\n", 1)
    script.write_text(f'{first}\n{rest}'.replace('export PATH="', f'export PATH="{bins}:'))
    if f"{bins}:" not in script.read_text():
        script.write_text(f'{first}\nexport PATH="{bins}:$PATH"\n{rest}')
    return armed


def back(drive: Path, bare: bool) -> None:
    if bare:
        shutil.rmtree(drive)
        Path(f"{drive}.disk").rename(drive)
    else:
        for f in Path(f"{drive}.disk").iterdir():
            f.rename(drive / f.name)
        Path(f"{drive}.disk").rmdir()


@pytest.mark.parametrize("engine", ["restic", "borg", "kopia", "tar"])
@pytest.mark.parametrize("bare", [True, False], ids=["drive", "emptied"])
@pytest.mark.parametrize("others", [False, True], ids=["alone", "beside-another"])
def test_a_drive_that_goes_just_before_its_read_never_costs_the_last_good_copy(engine, bare, others, box):  # noqa: F811
    tmp, src, _pw = box
    usb = tmp / "usb"
    put(usb, 5), put(src, 3)
    job, script = make(engine, f"late-{engine}-{bare:d}{others:d}", box, sources=[str(src), str(usb)] if others else [str(usb)])
    armed = goes_away(tmp, script, engine, usb, bare)
    run(script)
    assert holds(engine, job, "usb-3.txt")
    armed.touch()
    out = run(script, rc=0 if others else 1)
    assert not armed.exists() and "WENT AWAY" in out, out[-1500:]
    assert holds(engine, job, "usb-3.txt"), out[-1500:]
    out = run(script, rc=0 if others else 1) if bare else run(script)      # (still away: nothing goes then either, nor by hand)
    assert holds(engine, job, "usb-3.txt"), out[-1500:]
    if engine != "kopia":
        run(script, "--prune-only", rc=1)
    assert holds(engine, job, "usb-3.txt")
    back(usb, bare)
    out = run(script)
    assert holds(engine, job, "usb-3.txt") and (engine == "tar" or "are missing" not in out), out[-1500:]      # (tar can't compare: it always says so)
    run(script)
    if engine == "restic":      # (whole again: cleaned up as before, down to the one backup of today)
        env = {**os.environ, "RESTIC_REPOSITORY": job["repo"], "RESTIC_PASSWORD_FILE": job["password_file"]}
        assert "1 snapshots" in subprocess.run(["restic", "snapshots"], env=env, capture_output=True, text=True).stdout


def test_proxmox_looks_again_after_the_backup(tmp_path, monkeypatch):
    monkeypatch.setattr(BM, "CONFIG_DIR", tmp_path / "cfg")
    bins, usb = tmp_path / "bin", tmp_path / "usb"
    bins.mkdir()
    (bins / "proxmox-backup-client").write_text('#!/bin/bash\necho "$1" >> "$PBS_LOG"\n[ "$1" = backup ] && [ -n "$GOES" ] && mv "$GOES" "$GOES.disk" && mkdir "$GOES"\nexit 0\n')
    (bins / "findmnt").write_text("#!/bin/sh\nexit 0\n")
    for f in bins.iterdir():
        f.chmod(0o755)
    put(usb, 5), put(tmp_path / "docs", 2)
    job = {"name": "n", "sources": [str(tmp_path / "docs"), str(usb)], "repository": "u@pbs@h:d", "password_file": "/p", "keep": {"daily": 7}}

    def go(goes=""):
        (tmp_path / "log").write_text("")
        r = subprocess.run(["bash", "-c", BM.pbs_script(job)], capture_output=True, text=True, timeout=60,
                           env={**os.environ, "PATH": f"{bins}:{os.environ['PATH']}", "PBS_LOG": str(tmp_path / "log"), "GOES": goes})
        assert r.returncode == 0, r.stdout + r.stderr
        return r.stdout, (tmp_path / "log").read_text()
    assert "prune" in go()[1]
    out, did = go(str(usb))
    assert "went away" in out and "prune" not in did
    assert "prune" not in go()[1]
    back(usb, True)
    assert "prune" in go()[1]


# ── the system disk is full ───────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("tool", ["rclone", "rsync"])
@pytest.mark.parametrize("files", [12, 60])
def test_a_mirror_that_cant_write_down_its_count_deletes_nothing(tool, files, tmp_path, monkeypatch):
    needs(tool, "unshare")
    full = tmp_path / "full"
    full.mkdir()

    def on_full_disk(*cmd, room=0):
        # (a tiny disk of its own, really full, seen by this command alone)
        sh = (f'mount -t tmpfs -o size=256k x "{full}" && dd if=/dev/zero of="{full}/fill" bs=1k 2>/dev/null; truncate -s -{room} "{full}/fill"; '
              f'export TMPDIR="{full}"; exec "$@"')
        return subprocess.run(["unshare", "--map-current-user", "--keep-caps", "-m", "sh", "-c", sh, "sh", *cmd], capture_output=True, text=True,
                              errors="replace", timeout=200, env=s.env)
    s = Sync(tmp_path, monkeypatch, "oneway", tool, files=files)
    r = on_full_disk("sh", "-c", 'F=$(mktemp) && ! echo x > "$F"')
    if r.returncode != 0:
        pytest.skip("no disk of its own for a test here")
    assert s.run() == 0, s.out
    there = sorted(p.name for p in s.b.rglob("f*"))
    assert len(there) == files
    for p in s.a.rglob("f*"):
        p.unlink()
    r = on_full_disk("bash", str(s.script))
    assert r.returncode != 0, r.stdout + r.stderr
    assert sorted(p.name for p in s.b.rglob("f*") if ".backupmanager-kept" not in str(p)) == there, r.stdout + r.stderr
    assert "no space left" in s.log(), s.log()[-1500:]
    # with room again: held, as an emptied folder always is
    assert s.run() != 0 and "has no files left" in s.log()
    assert sorted(p.name for p in s.b.rglob("f*") if ".backupmanager-kept" not in str(p)) == there
