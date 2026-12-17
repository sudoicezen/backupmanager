"""A new password is typed twice wherever one is chosen (the owner, 2026-12-17): a typing mistake in a hidden box became the
backup's real password, and nobody knew before the day it was needed."""
import pytest
from test_screens import close_popups


NEW, TYPO = "correct horse battery", "correct hrose battery"


def test_the_rule(bm):
    ask = bm.password_again_problem
    assert ask(NEW, NEW) is None and ask("", "") is None, "left empty: one is made"
    assert "aren't the same" in ask(NEW, TYPO) and "second time" in ask(NEW, "") and "second password box" in ask("", NEW)
    assert ask(NEW, "", True) is None and ask(NEW, TYPO, True) is None, "an existing repository tells by itself"


@pytest.mark.parametrize("kind", ["borg", "kopia", "tar", "restic destination", "borg destination"])
async def test_the_forms_ask_twice(bm, tmp_path, kind):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 70)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        tool, _, dest = kind.partition(" ")
        if dest:
            app._add_destination(tool, {"name": "a", "engine": tool, "repo": "/r/one", "password_file": "/r/pw", "source": "/d"}, {})
        else:
            app._open_backup_job_modal(tool)
        await pilot.pause(0.3)
        form = app.screen
        assert form.query_one("#f-rawpass2", bm.Input).password, "hidden like the first"
        v = {"name": "x", "repo": str(tmp_path / "r"), "source": [str(bm.HOME)], "keep_daily": "7", "keep_last": "7", "encrypt": True,
             "passfile": "", "rawpass": NEW, "import": False}
        assert "aren't the same" in form.validate({**v, "rawpass2": TYPO}) and "second time" in form.validate({**v, "rawpass2": ""})
        assert not form.validate({**v, "rawpass2": NEW}) and not form.validate({**v, "rawpass": "", "rawpass2": ""})
        assert not form.validate({**v, "rawpass2": "", "import": True})


async def test_the_restic_window_asks_twice(bm, tmp_path):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 90)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        got, said = [], []
        app.notify = lambda t, **k: said.append(t)
        cls = next(c for c in vars(bm).values() if isinstance(c, type) and issubclass(c, bm.ModalScreen)
                   and "r-rawpass2" in str(c.compose.__code__.co_consts))
        win = cls()
        app.push_screen(win, got.append)
        await pilot.pause(0.5)
        win.query_one("#r-name", bm.Input).value = "x"
        win.query_one("#r-src", bm.TextArea).text = str(bm.HOME)
        win.query_one("#r-repo", bm.Input).value = str(tmp_path / "r")
        win.query_one("#r-rawpass", bm.Input).value = NEW
        for again, words in ((TYPO, "aren't the same"), ("", "second time")):
            win.query_one("#r-rawpass2", bm.Input).value = again
            win.query_one("#save", bm.Button).press()
            await pilot.pause(0.3)
            assert app.screen is win and not got and words in said[-1]
        win.query_one("#r-rawpass2", bm.Input).value = NEW
        win.query_one("#save", bm.Button).press()
        await pilot.pause(0.3)
        assert got and got[0]["raw_pass"] == NEW


async def test_an_encrypted_folder_asks_twice(bm, monkeypatch):
    monkeypatch.setattr(bm, "rclone_config_dump", lambda *a, **k: {})
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 70)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app._crypt_setup("nas")
        await pilot.pause(0.3)
        check = app.screen.validate
        v = {"name": "nas-crypt", "where": "folder", "folder": "encrypted", "pw": "mine", "pw1": NEW, "pw1b": NEW, "pw2": "", "pw2b": ""}
        assert not check(v) and not check({**v, "pw2": "s", "pw2b": "s"}) and not check({**v, "pw": "gen", "pw1": "", "pw1b": ""})
        assert "aren't the same" in check({**v, "pw1b": TYPO}) and "salt" in check({**v, "pw2": "s"})
