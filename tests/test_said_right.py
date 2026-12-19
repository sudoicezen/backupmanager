"""Things said wrong, or not at all: the weekly reminder of a sync that waits for you, folder names with brackets in them, and
a USB disk that's put away."""
import os
import time
from pathlib import Path

import pytest
from conftest import load_bm
from test_round9_sync_run import Sync, _needs

BM = load_bm()


def listen(s: Sync, to: Path) -> None:
    """Everything the script would send, through its own repeat rule (bm_gate), goes to a file."""
    t = s.script.read_text()
    assert t.count("\npost_to_discord() {") == 1
    s.script.write_text(t.replace("\npost_to_discord() {", f'\npost_to_discord() {{ echo SENT >> "{to}"; bm_gate_sent 0; }}\npost_to_discord_() {{'))


@pytest.mark.parametrize("repeat", ["once", "hourly"])
def test_a_sync_that_waits_reminds_you_whatever_the_repeat_rule(tmp_path, monkeypatch, repeat):
    """x-journeys-7: with "when it keeps failing: once", the weekly reminder was dropped, and marked as said."""
    _needs("rsync")
    s, said = Sync(tmp_path, monkeypatch, "oneway", tool="rsync", files=40, alert_repeat=repeat), tmp_path / "said"
    listen(s, said)

    def sent() -> int:
        n = said.read_text().count("SENT") if said.exists() else 0
        said.unlink(missing_ok=True)
        return n
    assert s.run() == 0, s.log()[-2000:]
    sent()
    for f in sorted(p for p in s.a.rglob("f*") if p.is_file())[:30]:
        f.unlink()
    assert s.run() == 7 and sent() == 1
    for _ in range(2):
        assert s.run() == 7 and sent() == 0, "not at every run"
    # (the newest: another test's job of the same name left its own)
    asked = max(Path(BM.sync_run_dirs(s.job)["status"]).glob(f"{s.job['id']}.asked.*"), key=lambda p: p.stat().st_mtime)
    for _ in range(2):
        os.utime(asked, (time.time() - 8 * 86400,) * 2)
        assert s.run() == 7 and sent() == 1, "a week later it's said again"
        assert s.run() == 7 and sent() == 0


def test_a_plain_failure_keeps_to_once(tmp_path, monkeypatch):
    """Only a question gets through: a run that keeps failing is still said once."""
    _needs("rsync")
    s, said = Sync(tmp_path, monkeypatch, "oneway", tool="rsync", files=5, alert_repeat="once"), tmp_path / "said"
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "rsync").write_text("#!/bin/bash\necho 'rsync: broken' >&2; exit 12\n")
    (tmp_path / "bin" / "rsync").chmod(0o755)
    listen(s, said)
    s.script.write_text(s.script.read_text().replace('export PATH="', f'export PATH="{tmp_path}/bin:'))
    for _ in range(3):
        assert s.run() not in (0, 7)
    assert said.read_text().count("SENT") == 1


@pytest.mark.parametrize("name", ["Batman [#404]", "Sale [50%]", "x [$HOME]", "Mix [auto]", "Photos [old]", "a [#12]", "b [#fff 10%]"])
def test_a_name_with_brackets_is_shown_whole(name):
    """r2-state-updates-1: "/srv/Comics/Batman [#404]" was shown as "/srv/Comics/Batman ", also where you type "I agree"."""
    from textual.content import Content
    assert Content.from_markup(f"  🗑 /srv/{name}\n[bold]sure?[/bold]").plain == f"  🗑 /srv/{name}\nsure?"


def test_styles_still_work():
    from textual.content import Content
    for tag in ("bold red", "$text-success", "$accent 50%", "on $primary-darken-2" if "on" in BM.BM_TAG_WORDS else "$primary-darken-2", "rgb(1,2,3)", "bold #ff00aa"):
        assert Content.from_markup(f"[{tag}]x[/]").plain == "x", tag


def test_a_usb_disk_put_away_isnt_the_same_disk(tmp_path, monkeypatch):
    """r2-alerts-core-3: unplugged after the backup, as advised, it counted as a copy on the system disk."""
    monkeypatch.setattr(BM, "_mount_of", lambda p: ("/dev/sda1", "/", "ext4"))
    monkeypatch.setattr(BM, "disks_of", lambda d: frozenset(["sda"]))
    monkeypatch.setattr(BM, "dest_not_mounted", lambda d: True)
    (tmp_path / "empty").mkdir()
    (tmp_path / "folder").mkdir()
    (tmp_path / "folder" / "config").write_text("x")
    assert BM.copy_place(str(tmp_path / "usb" / "backup"), "/home") == "other-disk"
    assert BM.copy_place(str(tmp_path / "empty"), "/home") == "other-disk"
    # a backup folder that's just on the system disk, /mnt/backup say, is never called another disk
    assert BM.copy_place(str(tmp_path / "folder"), "/home") == "same-disk"
    monkeypatch.setattr(BM, "dest_not_mounted", lambda d: False)
    assert BM.copy_place(str(tmp_path / "empty"), "/home") == "same-disk"
