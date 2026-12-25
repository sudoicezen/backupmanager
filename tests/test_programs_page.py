"""One page for every program the app works with (the owner, 2026-12-19): the packages page and Tool Updates had become two."""
import asyncio

import pytest
from conftest import load_bm
from test_screens import close_popups

BM = load_bm()


def _dep(i, installed=True, outdated=False):
    return {"id": i, "installed": installed, "outdated": outdated, "package": f"{i}-pkg", "version": "1.0", "pm_note": ""}


def _tool(i, update="", blocked=False, severity=0, notes=(), status="", kind="pkg"):
    return {"id": i, "label": i, "installed": "1.0", "repo": "2.0" if update else "1.0", "upstream": "2.0", "update": update or None, "pkg": f"{i}-pkg",
            "blocked": blocked, "severity": severity, "notes": list(notes), "status": status, "kind": kind, "source": "", "running": "", "path": f"/usr/bin/{i}"}


SCAN = [_dep("restic", installed=False), _dep("kopia", installed=False), _dep("rclone"), _dep("borg"), _dep("zfs"), _dep("gpg")]
REPORT = {"rows": [_tool("rclone", "pkg"), _tool("borg", "pkg", blocked=True, severity=2, notes=[("block", "Borg 2 can't read it")]),
                   _tool("zfs", "pkg", notes=[("warn", "restart after it")]), _tool("gpg")],
          "family": "debian", "pm": "apt", "distro": "x", "checked": 1_790_000_000, "lists_age": None}


def _rows():
    return {r["id"]: r for r in BM.program_rows(SCAN, REPORT, {"restic", "rclone", "borg"}, {})}


def test_what_each_program_needs():
    r = _rows()
    assert list(r)[0] == "restic" and list(r)[-1] == "kopia", "a program your jobs need first, one you don't need last"
    assert [(i, r[i]["do"], r[i]["tick"]) for i in ("restic", "kopia", "rclone", "borg", "zfs", "gpg")] == [
        ("restic", "install", True), ("kopia", "install", False), ("rclone", "update", True),
        ("borg", "", False),            # (would break the jobs: not even offered)
        ("zfs", "update", False),       # (something to read first: never ticked for you)
        ("gpg", "", False)]
    assert r["rclone"]["version"] == "1.0 → 2.0" and r["zfs"]["status"].startswith("⚠️")


def test_one_run_installs_and_updates(monkeypatch):
    monkeypatch.setattr(BM, "detect_package_manager", lambda: ("apt", ["sudo", "apt-get", "install", "-y"]))
    monkeypatch.setattr(BM, "apt_lists_fresh", lambda: False)
    monkeypatch.setattr(BM, "platform_issue", lambda: None)
    r = _rows()
    steps, _ = BM.program_plan([r["restic"], r["rclone"]], REPORT, "debian", "apt")
    assert steps == [["sudo", "apt-get", "update"], ["sudo", "apt-get", "install", "-y", "restic-pkg"],
                     ["sudo", "apt-get", "install", "--only-upgrade", "-y", "rclone-pkg"]], "the lists are fetched once"


@pytest.mark.parametrize("ids", [["restic"], ["restic", "rclone"], ["rclone"]])
def test_on_arch_the_whole_system_goes_once_and_what_breaks_jobs_is_held(monkeypatch, ids):
    monkeypatch.setattr(BM, "detect_package_manager", lambda: ("pacman", ["sudo", "pacman", "-S", "--needed", "--noconfirm"]))
    monkeypatch.setattr(BM, "platform_issue", lambda: None)
    r = _rows()
    steps, notes = BM.program_plan([r[i] for i in ids], {**REPORT, "pm": "pacman", "family": "arch"}, "arch", "pacman")
    assert len(steps) == 1 and steps[0][:3] == ["sudo", "pacman", "-Syu"], steps
    assert steps[0][steps[0].index("--ignore") + 1] == "borg-pkg" and ("restic-pkg" in steps[0]) is ("restic" in ids)
    assert any("whole system" in n or "full `pacman" in n for n in notes)


def test_tick_several_and_press_one_button(monkeypatch):
    async def go():
        monkeypatch.setattr(BM, "scan_dependencies", lambda ids=None, **k: [d for d in SCAN if ids is None or d["id"] in ids])
        monkeypatch.setattr(BM, "tool_update_report", lambda *a, **k: REPORT)
        monkeypatch.setattr(BM, "detect_package_manager", lambda: ("apt", ["sudo", "apt-get", "install", "-y"]))
        monkeypatch.setattr(BM, "platform_issue", lambda: None)
        app = BM.BackupManagerApp()
        async with app.run_test(size=(150, 50)) as pilot:
            await close_popups(app, pilot)
            app.tool_report = REPORT
            app._programs_needed = lambda: {"restic", "rclone", "borg"}
            app._switch_to_view("view-toolupdates")       # (a ⭐ from before: leads to the one page)
            await pilot.pause()
            assert app.current_view == "view-syscheck"
            t = app.query_one("#prog-table")
            names = [str(t.get_row_at(i)[1]) for i in range(t.row_count)]
            assert names[0] == "restic" and "kopia" not in names, names
            go_btn = app.query_one("#btn-prog-go")
            assert go_btn.disabled
            t.focus()
            t.move_cursor(row=0)
            await pilot.press("space")
            for _ in range(30):        # (a slow computer draws the tick a moment later: GitHub, Python 3.10, 2026-12-25)
                if str(t.get_row_at(0)[0]) == "☑" and not go_btn.disabled:
                    break
                await pilot.pause(0.1)
            assert str(t.get_row_at(0)[0]) == "☑" and not go_btn.disabled and "(1)" in str(go_btn.label), (
                app.screen, [str(x.render())[:200] for x in app.screen.query("Label")][:2])
            t.move_cursor(row=names.index("borg"))
            await pilot.press("space")
            assert app.prog_ticked == {"restic"}, "one that would break your jobs can't be ticked"
            app._handle_syscheck_button("btn-prog-none")
            app._handle_syscheck_button("btn-prog-safe")
            assert app.prog_ticked == {"restic", "rclone"}
            asked = []
            app._confirm = lambda title, body, *a, **k: asked.append(body)
            app._handle_syscheck_button("btn-prog-go")
            assert "restic-pkg" in asked[0] and "rclone-pkg" in asked[0] and "sudo apt-get" in asked[0]
            monkeypatch.setattr(BM, "platform_issue", lambda: ("nosystemd", "no systemd here"))
            app._handle_syscheck_button("btn-prog-go")
            assert "Not possible from here:[/bold] restic" in asked[1] and "restic-pkg" not in asked[1] and "no systemd here" in asked[1]
            monkeypatch.setattr(BM, "platform_issue", lambda: None)
            # a click on the box ticks too, one on the name opens its menu
            app._handle_syscheck_button("btn-prog-none")
            await pilot.pause()
            await pilot.click("#prog-table", offset=(2, 1))
            assert app.prog_ticked == {"restic"}, app.prog_ticked
            app.query_one("#prog-all").value = True
            await pilot.pause()
            assert "Kopia" in [str(t.get_row_at(i)[1]).title() for i in range(t.row_count)]
    asyncio.run(go())
