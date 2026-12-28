"""The home page's backups: a click on one says why it has its mark (❌ / ⚠️ / 💡 / ✅), and what you chose not to set up
(a restore drill, a check, an off-site copy…) can be 🔕 not reminded of. A failure or a late backup never can (2026-12-27)."""
import asyncio
import time

import pytest
from conftest import load_bm
from test_screens import close_popups

BM = load_bm()


def _job(tmp_path, **k):
    src = tmp_path / "photos"
    src.mkdir(exist_ok=True)
    return {"name": "photos", "repo": str(tmp_path / "repo"), "source": str(src), "sources": [str(src)], "schedule": "daily",
            "created": time.time() - 30 * 86400, **k}


def _state(job):
    return {"restic_jobs": [job], "backup_jobs": [], "backrest_jobs": [], "syncs": []}


@pytest.fixture
def ran(monkeypatch):
    """The job's last run, as its logs would say."""
    res = {"last_time": time.time() - 3600, "last_ok": True, "last_success": time.time() - 3600, "needs_repair": False, "warned": False}
    monkeypatch.setattr(BM, "last_backup_results", lambda kind, job: dict(res))
    return res


def _why(st):
    row = BM.backup_health(st)[0]
    return row, BM.health_reasons(row, BM.recovery_scorecard(st)[0], [])


def test_healthy_says_nothing_needs_you(tmp_path, monkeypatch, ran):
    """Healthy must look healthy: a job with its check and drill on, a good run, nothing to fix or look at."""
    monkeypatch.setattr(BM, "last_check_result", lambda kind, job: "✅ OK on 2026-12-26 03:00")
    monkeypatch.setattr(BM, "last_drill_result", lambda kind, job: "drill 12-20: ✅ 20 restored")
    j = _job(tmp_path, check={"enabled": True, "schedule": "weekly"}, drill={"enabled": True, "schedule": "monthly"},
             quiet=["offsite", "copies", "samedisk"])
    _row, why = _why(_state(j))
    assert not [x for x in why if x["level"] in ("bad", "look")], why
    assert not [x for x in why if x["level"] == "tip" and not x["silenced"]], why
    assert any(x["level"] == "ok" and "✅ OK" in x["text"] for x in why), why


def test_what_you_chose_not_to_set_up_is_a_tip_and_can_be_silenced(tmp_path, ran):
    j = _job(tmp_path)
    st = _state(j)
    _row, why = _why(st)
    tips = {x["key"]: x for x in why if x["level"] == "tip"}
    assert {"check", "drill", "offsite"} <= set(tips) and not any(x["silenced"] for x in tips.values()), why
    card = BM.recovery_scorecard(st)[0][0]
    assert "no off-site copy" in card["problems"] and "never proven restorable" in card["problems"] and card["grade"] == "🟡"
    j["quiet"] = list(BM.QUIET_KINDS)
    _row, why = _why(st)
    assert all(x["silenced"] for x in why if x["level"] == "tip"), why
    card = BM.recovery_scorecard(st)[0][0]
    assert card["grade"] == "✅" and not card["problems"], card
    assert {"no off-site copy", "never proven restorable"} <= set(card["silenced"]), card       # (still said where it's looked up)


def test_a_failure_or_a_late_backup_is_never_silenced(tmp_path, ran):
    """Even with every reminder off: a failed run, a damaged index and an overdue backup are said, and offer no 🔕."""
    j = _job(tmp_path, quiet=list(BM.QUIET_KINDS))
    st = _state(j)
    ran.update(last_ok=False, last_success=time.time() - 9 * 86400, needs_repair=True)
    row, why = _why(st)
    bad = [x for x in why if x["level"] in ("bad", "look")]
    assert row["stale"] and len(bad) >= 3 and not any(x["key"] for x in bad), why
    card = BM.recovery_scorecard(st)[0][0]
    assert "no recent successful backup" in card["problems"] and card["grade"] == "🔴"


def test_the_home_cell_says_a_check_isnt_set_up(tmp_path, ran):
    j = _job(tmp_path)
    row = BM.backup_health(_state(j))[0]
    assert BM.home_check_cell(row) == "not set up"
    j["quiet"] = ["check"]
    assert BM.home_check_cell(BM.backup_health(_state(j))[0]) == "not set up 🔕"


async def _menu(app, pilot, has: str, old=None):
    for _ in range(100):
        await pilot.pause(0.1)
        if isinstance(app.screen, BM.ActionMenuModal) and app.screen is not old and has in app.screen.title_text:
            return app.screen
        if len(app.screen_stack) > 1 and not isinstance(app.screen, BM.ActionMenuModal):
            app.pop_screen()     # (a window of the app's start, late on a slow computer, over ours)
    raise AssertionError(f"no window with {has!r}: {app.screen_stack}")


def test_click_a_backup_on_home_then_dont_remind_me_and_back(tmp_path, monkeypatch, ran):
    """The whole way: click the row, read why, choose 🔕, the window says it's not reminded and Home's mark follows; 🔔 brings it back."""
    j = _job(tmp_path, name="photos [b]")      # (a "[" in your own name is shown, not taken for markup)
    monkeypatch.setattr(BM, "save_state", lambda st: None)

    async def run():
        app = BM.BackupManagerApp()
        async with app.run_test(size=(150, 50)) as pilot:
            await close_popups(app, pilot)
            app.state.update(_state(j))
            app._switch_to_view("view-home")
            app._home_health_refresh()
            t = app.query_one("#home-health", BM.DataTable)
            for _ in range(100):
                await pilot.pause(0.1)
                if getattr(app, "home_rows", None) and t.row_count:
                    break
            assert t.get_row_at(0)[5] == "not set up"
            await close_popups(app, pilot)
            t.focus()
            t.move_cursor(row=0)
            t.action_select_cursor()
            box = await _menu(app, pilot, "Could be safer")
            assert "photos [b]" in str(box.query_one(".act-heading", BM.Label).render())
            labels = [lbl for lbl, _v in box.items]
            want = "🔕 Don't remind me: " + BM.QUIET_KINDS["drill"]
            assert want in labels and "🧪 Set up a restore drill…" in labels, labels
            assert not any("🔕" in lbl and "fail" in lbl for lbl in labels)
            box.dismiss(dict(box.items)[want])
            box = await _menu(app, pilot, "🔕 Not reminded", box)
            assert j["quiet"] == ["drill"]
            labels = [lbl for lbl, _v in box.items]
            assert "🧪 Set up a restore drill…" not in labels
            back = "🔔 Remind me again: " + BM.QUIET_KINDS["drill"]
            box.dismiss(dict(box.items)[back])
            box = await _menu(app, pilot, "Could be safer", box)
            assert "quiet" not in j and "🔕 Not reminded" not in box.title_text
    asyncio.run(run())
