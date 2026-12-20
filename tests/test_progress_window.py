"""The progress window is told things while it isn't there yet, or not any more. (2026-12-20, found by tools/walk.py: pressing Hide in the moment
an update came ended the app; so did a file copy that finished after its window was hidden.)"""
import pytest
from conftest import load_bm

BM = load_bm()


async def _gone(app, pilot, modal):
    app.push_screen(modal)
    await pilot.pause(0.2)
    modal.action_hide()
    await pilot.pause(0.2)


@pytest.mark.parametrize("ok", [True, False])
async def test_told_after_it_was_hidden(bm, ok):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(0.3)
        modal = bm.BackupProgressModal("📁 Uploading")
        await _gone(app, pilot, modal)
        modal.set_progress(40, "40%", ["a line"])
        modal.finish(ok, "the end", fix=lambda: None)
        assert modal.done


@pytest.mark.parametrize("ok", [True, False])
async def test_told_before_it_is_drawn(bm, ok):
    """What was said is there once it shows."""
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(0.3)
        modal = bm.BackupProgressModal("📈 A job")
        app.push_screen(modal)
        modal.set_progress(40, "This kind of job has no live log", ["a line"])
        await pilot.pause(0.3)
        assert "no live log" in str(modal.query_one("#bp-status", bm.Label).render())
        assert modal.query_one("#bp-tail", bm.TextArea).text == "a line"
        early = bm.BackupProgressModal("📈 Another")
        app.push_screen(early)
        early.set_progress(None, "Starting", ["Fatal: wrong password or no key found"])
        early.finish(ok, "the end", fix=lambda: None)
        await pilot.pause(0.3)
        assert "the end" in str(early.query_one("#bp-status", bm.Label).render())
        assert str(early.query_one("#bp-hide", bm.Button).label) == "Close"
        assert early.query_one("#bp-gofix").display is (not ok)
        assert ("password doesn't open" in str(early.query_one("#bp-fix", bm.Label).render())) is (not ok)


def _browser(bm, hold, monkeypatch):
    monkeypatch.setattr(bm, "snap_list", lambda *a: hold([{"id": "a" * 64, "short_id": "aaaa", "time": "2026-12-01T10:00:00", "paths": ["/x"]}], ""))
    return bm.SnapshotBrowserModal({"label": "x", "kind": "restic", "repo": "/r"}), lambda m: None


def _folders(bm, hold, monkeypatch):
    monkeypatch.setattr(bm, "list_subfolders", lambda *a: hold(["one"], ""))
    return bm.FolderBrowserModal(bm.LOCAL_SOURCE, "here", "/"), lambda m: None


def _scan(bm, hold, monkeypatch):
    monkeypatch.setattr(bm, "scan_network_for_ssh", lambda *a: hold([], ""))
    return bm.NetworkScanModal(), lambda m: m._start_scan()


@pytest.mark.parametrize("which", [_browser, _folders, _scan], ids=["old backups", "folders", "network scan"])
async def test_closed_while_it_still_looks(bm, monkeypatch, which):
    """A slow repository, remote or network, and Esc before the answer came: the answer goes nowhere, the app goes on. (These were right: the
    work belongs to the window, and what it raises goes with it. The progress window is told things by the app's own work.)"""
    import asyncio
    import threading
    asked, go, answered = threading.Event(), threading.Event(), []

    def hold(*answer):
        asked.set()
        go.wait(20)
        answered.append(1)
        return answer
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(0.3)
        while len(app.screen_stack) > 1:
            app.pop_screen()
            await pilot.pause(0.1)
        modal, start = which(bm, hold, monkeypatch)
        app.push_screen(modal)
        await pilot.pause(0.3)
        start(modal)
        await asyncio.to_thread(asked.wait, 10)
        modal.dismiss(None)
        await pilot.pause(0.3)
        assert modal not in app.screen_stack
        go.set()
        for _ in range(100):
            await pilot.pause(0.05)
            if answered:
                break
        await pilot.pause(0.5)
        assert answered
