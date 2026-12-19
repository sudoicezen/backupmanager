"""Torture test 2026-12-19: the line to a cloud went dead in the middle of a two-way sync. The server kept the first part of a file under
its real name, dated now; the next run took it for the newer version and put it over the whole file. Real rclone, a real WebDAV server."""
import os
import socket
import subprocess
import time
from pathlib import Path

import pytest
from conftest import load_bm
from test_round9_sync_run import _stand_in, _two_way

BM = load_bm()


class _Dav:
    """A folder on this computer, and a WebDAV server's, two ways."""
    def __init__(self, tmp_path, monkeypatch, swapped: bool, vendor: str) -> None:
        monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
        self.tmp, self.a, self.b = tmp_path, tmp_path / "a", tmp_path / "cloud" / "my data"
        self.b.mkdir(parents=True)
        self.a.mkdir()
        for d in (self.a, self.b):
            assert BM.ensure_sync_marker(str(d))[0]
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.srv = subprocess.Popen(["rclone", "serve", "webdav", str(self.b.parent), "--addr", f"127.0.0.1:{port}", "--dir-cache-time", "0s"],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.name = f"halfsent{port}"
        self.conf = Path(os.environ["HOME"]) / ".config/rclone/rclone.conf"
        self.conf.parent.mkdir(parents=True, exist_ok=True)
        self.before = self.conf.read_text() if self.conf.exists() else None
        self.conf.write_text((self.before or "") + f"\n[{self.name}]\ntype = webdav\nurl = http://127.0.0.1:{port}\nvendor = {vendor}\n")
        for _ in range(50):
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.1)
        for i in range(12):
            (self.a / f"f{i:02}").write_bytes(os.urandom(3000))
        far = f"{self.name}:my data"
        self.job = {"id": self.name, "label": self.name, "source": far if swapped else str(self.a), "dest": str(self.a) if swapped else far,
                    "mode": "bisync", "trigger": "manual", "tool": "rclone"}
        ok, msg = BM.apply_sync_job({"syncs": [self.job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}, self.job)
        assert ok, msg
        # (the run that's cut off: what $TMP/cut does to the server's folder, then the end)
        _stand_in(tmp_path, Path(self.job["script_path"]), "rclone", f'[[ "$1" == bisync && -e "{tmp_path}/cut" ]] && {{ bash "{tmp_path}/cut"; exit 1; }}')

    def run(self) -> int:
        r = subprocess.run(["bash", self.job["script_path"]], capture_output=True, text=True, timeout=250,
                           env={**os.environ, "HUB_LOCK_SETTLE": "0", "HUB_LOCK_WAIT": "0", "BM_LOOK_WAIT": "0"})
        self.out = r.stdout + r.stderr
        return r.returncode

    def cut_run(self, what: str) -> None:
        (self.tmp / "cut").write_text(what)
        assert self.run() != 0, self.out[-1500:]
        (self.tmp / "cut").unlink()

    def names(self, side: Path) -> list[str]:
        return sorted(p.name for p in side.iterdir() if p.is_file() and not p.name.startswith("."))


@pytest.fixture()
def dav(tmp_path, monkeypatch, request):
    _two_way()
    d = _Dav(tmp_path, monkeypatch, *getattr(request, "param", (False, "rclone")))
    yield d
    d.srv.terminate()
    d.srv.wait(20)
    d.conf.write_text(d.before or "")


@pytest.mark.parametrize("dav", [(False, "rclone"), (True, "rclone"), (False, "other")], indirect=True)
@pytest.mark.parametrize("left", [100_000, 0])
def test_a_half_sent_file_never_wins_over_the_whole_one(dav, left):
    assert dav.run() == 0, dav.out[-2000:]
    time.sleep(1.1)
    whole, new = os.urandom(400_000), os.urandom(300_000)
    (dav.a / "f03").write_bytes(whole)
    (dav.a / "new [x] ü.bin").write_bytes(new)
    dav.cut_run(f'sleep 1.2; head -c {left} "{dav.a}/f03" > "{dav.b}/f03"; head -c {left} "{dav.a}/new [x] ü.bin" > "{dav.b}/new [x] ü.bin"')
    assert dav.run() == 0, dav.out[-2000:]
    for side in (dav.a, dav.b):
        assert (side / "f03").read_bytes() == whole and (side / "new [x] ü.bin").read_bytes() == new, side
        assert dav.names(side) == sorted([*(f"f{i:02}" for i in range(12)), "new [x] ü.bin"]), side


def test_what_somebody_changed_there_is_never_taken_for_half_a_file(dav):
    """Only the exact beginning of a file that changed HERE is one: another version stays."""
    assert dav.run() == 0, dav.out[-2000:]
    time.sleep(1.1)
    (dav.a / "f04").write_bytes(b"mine " * 900)
    dav.cut_run(f'sleep 1.2; printf theirs > "{dav.b}/f04"; printf "another" > "{dav.b}/f06"')
    assert dav.run() == 0, dav.out[-2000:]
    both = {(side / n).read_bytes() for side in (dav.a, dav.b) for n in dav.names(side) if n.startswith("f04")}
    assert both == {b"theirs", b"mine " * 900}, "both versions stay"
    assert (dav.a / "f06").read_bytes() == (dav.b / "f06").read_bytes() == b"another"
