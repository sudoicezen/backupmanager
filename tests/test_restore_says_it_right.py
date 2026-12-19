"""What the app says while you look for a backup or put one back: the right time, what couldn't be read, what's left to do."""
import asyncio
import json
import os
import shutil
import time
import types

import pytest
from conftest import write_state
from test_round9_sync_settings import BM, app_like, job_of, world  # noqa: F401  (world: a fixture)


@pytest.fixture()
def zone(monkeypatch):
    def put(name):
        monkeypatch.setenv("TZ", name)
        time.tzset()
    yield put
    monkeypatch.undo()
    time.tzset()


def kopia_items():
    def it(i, t):
        return {"id": f"snap{i}", "startTime": t, "source": {"path": "/a", "host": "h", "userName": "u"}, "rootEntry": {"obj": f"k{i}"}}
    # (the first two: 01:30 twice in the night the clock goes back; the older one has the higher local offset)
    return [it(1, "2026-11-01T06:30:00.12345Z"), it(2, "2026-11-01T07:30:00Z"), it(3, "2026-12-16T21:48:10.5Z")]


def test_a_kopia_backup_is_shown_in_local_time(zone, monkeypatch):
    """Made at 15:48, it was offered as 21:48, also in the name of the folder it's restored to."""
    zone("America/Chicago")
    monkeypatch.setattr(BM.subprocess, "run", lambda *a, **k: types.SimpleNamespace(returncode=0, stdout=json.dumps(kopia_items()), stderr=""))
    snaps, err = BM.snap_list({"kind": "kopia", "script": "/x", "sources": ["/a"], "repo_index": 1})
    assert not err and [s["id"] for s in snaps] == ["snap3", "snap2", "snap1"]
    assert snaps[0]["time"][:16] == "2026-12-16T15:48"
    assert BM.snap_epoch(snaps[0]["time"]) == BM.snap_epoch("2026-12-16T21:48:10Z")        # (still the same moment for the drill)
    listing, newest = BM.format_kopia_listing(json.dumps(kopia_items()))
    assert "2026-12-16T15:48:10" in listing and "21:48" not in listing and newest == "k3"
    assert BM.local_stamp("") == "" and BM.local_stamp("odd") == "odd"


def test_a_scan_that_couldnt_read_everything_says_so(tmp_path):
    """One repository found, another folder closed: "Found 1 backup location(s)", as if that were all."""
    if not shutil.which("rclone") or os.geteuid() == 0:
        pytest.skip("needs rclone, and not root")
    (tmp_path / "good" / "keys").mkdir(parents=True)
    for f in ("config", "keys/abc"):
        (tmp_path / "good" / f).write_text("x")
    shut = tmp_path / "shut"
    shut.mkdir()
    found, err = BM.discover_backups(str(tmp_path), {}, 5)
    assert len(found) == 1 and err == ""
    shut.chmod(0)
    try:
        found, err = BM.discover_backups(str(tmp_path), {}, 5)
    finally:
        shut.chmod(0o755)
    assert len(found) == 1 and "may be missing" in err


def test_the_scan_page_shows_it_too():
    async def go():
        if "plugins_enabled" not in BM.load_state():      # (a first start's 🚀 Guided Setup window would open over it)
            write_state(BM)
        app = BM.BackupManagerApp()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause(0.5)
            app._switch_to_view("view-discover")
            await pilot.pause(0.5)
            app.discovery_all = [{"tool": "restic", "location": "/m/a", "detail": "Restic repository", "import": {}}]
            app._render_discovery_rows(["/m: not everything could be read"])
            t = app.query_one("#disc-table", BM.DataTable)
            assert t.row_count == 2 and "couldn't" not in str(t.get_row_at(0)) and "Not everything" in str(t.get_row_at(1))
            t.move_cursor(row=1)            # (that line isn't a backup: importing it does nothing)
            opened = []
            app.push_screen = lambda *a, **k: opened.append(a)
            app._discovery_import_selected()
            assert not opened
    asyncio.run(go())


def test_the_restore_report_puts_each_line_under_its_own_heading(world):  # noqa: F811
    """No tool was missing, and the timer was on: it said "Not turned on yet (missing tool)" all the same."""
    job = job_of(world, "root timer")
    assert BM.apply_sync_job({"syncs": [job]}, job)[0]
    before, a = {"syncs": [json.loads(json.dumps(job)), {**json.loads(json.dumps(job)), "id": "newer", "label": "newer one"}]}, app_like(world)
    load, BM.load_state = BM.load_state, lambda: {**json.loads(json.dumps(BM.DEFAULT_STATE)), "syncs": [job_of(world, "root timer")]}
    try:
        a._cfgbak_restored({"written": [BM._portable_path(BM.STATE_FILE)], "same": 0, "baks": 0, "failed": [], "refused": [], "reference": [],
                            "enabled": [], "skipped_enable": [], "enable_failed": []}, {"app"}, "", before)
    finally:
        BM.load_state = load
    said = "\n".join(t for _ok, t in a.said)
    assert "missing tool" not in said and "newer one" in said
    assert said.index("Jobs on this computer") < said.index("kept, because") < said.index("Still to do for the jobs root runs") < said.index("Edit and Save")


def test_edit_with_nothing_there_doesnt_open_the_form_for_a_new_one():
    async def go():
        if "plugins_enabled" not in BM.load_state():      # (a first start's 🚀 Guided Setup window would open over it)
            write_state(BM)
        app = BM.BackupManagerApp()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause(0.5)
            opened = []
            app._cfgbak_sched_selected = lambda: None
            app._cfgbak_sched_form = lambda *a, **k: opened.append(a)
            for b in ("btn-cfgbak-sched-edit", "btn-cfgbak-sched-add"):
                assert any(getattr(app, n)(b) for n in dir(app) if n.startswith("_handle_cfgbak")) is True
            assert opened == [(None,)]
    asyncio.run(go())
