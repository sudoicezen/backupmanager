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
            assert want in labels and "🧪 Set up a restore drill…" in labels and "🔍 Set up a repository check…" in labels, labels
            assert "💡 No restore drill" in box.title_text and "Nothing here needs you." not in box.title_text
            assert not any("🔕" in lbl and "fail" in lbl for lbl in labels)
            box.dismiss(dict(box.items)[want])
            box = await _menu(app, pilot, "🔕 Not reminded", box)
            assert j["quiet"] == ["drill"]
            labels = [lbl for lbl, _v in box.items]
            assert "🧪 Set up a restore drill…" not in labels and "🔍 Set up a repository check…" in labels, labels
            assert "💡 No restore drill" not in box.title_text and "💡 No regular repository check" in box.title_text
            box.dismiss(dict(box.items)["🔕 Don't remind me: " + BM.QUIET_KINDS["check"]])     # (and the check: its entry goes too)
            box = await _menu(app, pilot, "no regular repository check", box)
            labels = [lbl for lbl, _v in box.items]
            assert "🔍 Set up a repository check…" not in labels and j["quiet"] == ["drill", "check"], labels
            box.dismiss(dict(box.items)["🔔 Remind me again: " + BM.QUIET_KINDS["check"]])
            box = await _menu(app, pilot, "🔕 Not reminded", box)
            labels = [lbl for lbl, _v in box.items]
            back = "🔔 Remind me again: " + BM.QUIET_KINDS["drill"]
            box.dismiss(dict(box.items)[back])
            box = await _menu(app, pilot, "Could be safer", box)
            assert "quiet" not in j and "🔕 Not reminded" not in box.title_text
    asyncio.run(run())


def _text(why, level=None, key=None):
    return " | ".join(x["text"] for x in why if (level is None or x["level"] == level) and (key is None or x["key"] == key))


def test_late_unfinished_and_failed_are_said_rightly(tmp_path, monkeypatch, ran):
    j = _job(tmp_path)
    st = _state(j)
    ran.update(last_ok=None, last_time=None, last_success=None)
    _row, why = _why(st)
    assert "No successful backup yet" in _text(why, "look"), why
    ran.update(last_ok=True, last_time=time.time() - 9 * 86400, last_success=time.time() - 9 * 86400)
    _row, why = _why(st)
    look = _text(why, "look")
    assert "No successful backup for " in look and "yet" not in look and "daily" in look, look
    monkeypatch.setattr(BM, "last_check_result", lambda kind, job: "⏳ unfinished check from 2026-12-20 03:00")
    monkeypatch.setattr(BM, "last_drill_result", lambda kind, job: "drill 12-20: unfinished")
    ran.update(last_time=time.time() - 3600, last_success=time.time() - 3600)
    _row, why = _why(st)
    look = _text(why, "look")
    assert "Repository check: ⏳ unfinished" in look and "Restore drill: drill 12-20: unfinished" in look, look
    assert not [x for x in why if x["level"] == "ok"], "a check that didn't finish isn't all fine"
    ran.update(last_ok=False)
    monkeypatch.setattr(BM, "last_check_result", lambda kind, job: "✅ OK on 2026-12-26 03:00")
    monkeypatch.setattr(BM, "last_drill_result", lambda kind, job: "")
    _row, why = _why(st)
    assert "last run failed" in _text(why, "bad") and not [x for x in why if x["level"] == "ok"], why


def test_a_jobs_tips_name_its_own_folders_and_count_the_rest(tmp_path, ran):
    """Another job's folders aren't this job's business; more than three are counted, not listed."""
    mine = [tmp_path / f"a{i}" for i in range(4)]
    for d in [*mine, tmp_path / "other"]:
        d.mkdir()
    a = _job(tmp_path, sources=[str(d) for d in mine], source=str(mine[0]))
    b = _job(tmp_path, name="other", sources=[str(tmp_path / "other")], source=str(tmp_path / "other"), repo=str(tmp_path / "r2"))
    st = {**_state(a), "restic_jobs": [a, b]}
    row = BM.backup_health(st)[0]
    tip = _text(BM.health_reasons(row, BM.recovery_scorecard(st)[0], []), "tip", "offsite")
    assert "a0" in tip and "and 1 more" in tip and "other" not in tip, tip
    assert "fewer than 3 copies" in _text(BM.health_reasons(row, BM.recovery_scorecard(st)[0], []), "tip", "copies")


def test_every_copy_on_one_disk_is_not_too_few_copies(tmp_path, monkeypatch, ran):
    monkeypatch.setattr(BM, "copy_place", lambda dest, src: "same-disk")
    a = _job(tmp_path)
    b = _job(tmp_path, name="second", repo=str(tmp_path / "r2"))
    st = {**_state(a), "restic_jobs": [a, b]}
    card = BM.recovery_scorecard(st)[0][0]
    assert card["total"] == 3 and "every copy is on the same disk" in card["problems"], card
    _row, why = _why(st)
    assert _text(why, "tip", "samedisk") and not _text(why, "tip", "copies"), why


def test_an_old_drill_is_said_as_old_not_as_never(tmp_path, monkeypatch, ran):
    when = {"drill": time.time() - 100 * 86400, "check": None}
    monkeypatch.setattr(BM, "_log_time", lambda kind, job, what: when[what])
    j = _job(tmp_path)
    card = BM.recovery_scorecard(_state(j))[0][0]
    assert "last restore drill over 90 days ago" in card["problems"] and "never proven restorable" not in card["problems"], card
    assert "only 2 copies (3 recommended)" in card["problems"], card
    j["quiet"] = ["drill"]
    card = BM.recovery_scorecard(_state(j))[0][0]
    assert "last restore drill over 90 days ago" in card["silenced"], card
    when["check"] = time.time() - 86400          # (a recent check proves it can be read: an old drill is no problem then)
    j.pop("quiet")
    card = BM.recovery_scorecard(_state(j))[0][0]
    assert not any("drill" in p or "proven" in p for p in card["problems"]), card


def test_the_cell_of_a_check_set_up_but_never_run(tmp_path, ran):
    j = _job(tmp_path, check={"enabled": True, "schedule": "weekly"})
    assert BM.home_check_cell(BM.backup_health(_state(j))[0]) == "never checked"


def test_a_healthy_backups_window_says_nothing_needs_you(tmp_path, monkeypatch, ran):
    monkeypatch.setattr(BM, "last_check_result", lambda kind, job: "✅ OK on 2026-12-26 03:00")
    monkeypatch.setattr(BM, "last_drill_result", lambda kind, job: "drill 12-20: ✅ 20 restored")
    j = _job(tmp_path, check={"enabled": True, "schedule": "weekly"}, drill={"enabled": True, "schedule": "monthly"},
             quiet=["offsite", "copies", "samedisk"])
    monkeypatch.setattr(BM, "sync_overdue", lambda st: [])      # (its check and drill ran in time: no logs in a test)

    async def run():
        app = BM.BackupManagerApp()
        async with app.run_test(size=(150, 50)) as pilot:
            await close_popups(app, pilot)
            app.state.update(_state(j))
            app._home_health_why(BM.backup_health(app.state)[0])
            box = await _menu(app, pilot, "Nothing here needs you.")
            labels = [lbl for lbl, _v in box.items]
            assert not any("Set up" in lbl for lbl in labels) and "Could be safer" not in box.title_text, (labels, box.title_text)
    asyncio.run(run())


def test_a_drill_set_up_later_is_never_silenced_by_the_old_choice(tmp_path, ran):
    """🔕 "no restore drill", then a drill was set up and never passed (failed or not run yet): the old choice no longer
    hides it, not on 🛟 Am I Protected? nor in the window (whose 🔔 couldn't undo it any more), and the same for a check."""
    j = _job(tmp_path, quiet=list(BM.QUIET_KINDS), drill={"enabled": True, "schedule": "monthly"},
             check={"enabled": True, "schedule": "weekly"})
    st = _state(j)
    assert BM.quiet_of(j) == {"offsite", "copies", "samedisk"}
    card = BM.recovery_scorecard(st)[0][0]
    assert "never proven restorable" in card["problems"] and "never proven restorable" not in card["silenced"], card
    assert card["grade"] != "✅", card
    _row, why = _why(st)
    assert not [x for x in why if x["key"] in ("drill", "check")], why
    j["drill"]["enabled"] = j["check"]["enabled"] = False       # switched off again: the choice made then counts again
    assert BM.quiet_of(j) == set(BM.QUIET_KINDS)


def test_one_jobs_silence_never_hides_another_jobs_reminder(tmp_path, ran):
    """Two backups of the same folder (and one of a folder inside it): a tip is silenced only when every one chose so."""
    a = _job(tmp_path, quiet=["offsite", "drill"])
    b = {**_job(tmp_path), "name": "photos-b", "repo": str(tmp_path / "repo-b")}
    st = {**_state(a), "restic_jobs": [a, b]}
    card = BM.recovery_scorecard(st)[0][0]
    assert {"no off-site copy", "never proven restorable"} <= set(card["problems"]) and not card["silenced"], card
    b["quiet"] = ["offsite"]
    card = BM.recovery_scorecard(st)[0][0]
    assert card["silenced"] == ["no off-site copy"] and "never proven restorable" in card["problems"], card
    sub = tmp_path / "photos" / "2026"
    sub.mkdir()
    c = {**_job(tmp_path), "name": "photos-2026", "repo": str(tmp_path / "repo-c"), "source": str(sub), "sources": [str(sub)]}
    st["restic_jobs"].append(c)
    inner = next(r for r in BM.recovery_scorecard(st)[0] if r["path"].endswith("2026"))
    assert "no off-site copy" in inner["problems"] and not inner["silenced"], inner


def test_a_folder_only_a_sync_covers_is_never_told_to_run_a_drill(tmp_path):
    """A sync has no restore drill (a user, 2026-12-28: "the doctor suggests a sync needs a restore drill, but I see nowhere
    to do one"): what's missing is a backup with history, and that's what 🛟 says, not "never proven restorable"."""
    src = tmp_path / "music"
    src.mkdir()
    st = {"restic_jobs": [], "backup_jobs": [], "backrest_jobs": [],
          "syncs": [{"id": "music", "source": str(src), "dest": "gd:music", "mode": "oneway"}]}
    card = BM.recovery_scorecard(st)[0][0]
    assert "only mirrored (no history)" in card["problems"] and card["versioned"] is False, card
    assert not [p for p in card["problems"] + card["silenced"] if "drill" in p or "restorable" in p], card
