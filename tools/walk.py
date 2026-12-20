#!/usr/bin/env python3
"""walk.py [--budget SECONDS] [--verbose] [PAGE …]: the demo's made-up home server, walked like somebody curious does. Every page is opened; each
button, row menu, menu entry, window, button inside that window, OK and typed "I agree" is pressed, window after window. Says each way that ended
the app or left an error, as the steps that lead there. (2026-12-20: 📂 Browse inside a window closed the app for 13 days: the tests opened
windows and closed them again.)

Nothing real is reached: every command gets the demo's canned answer, the home folder is a throw-away one, and there's no network. Tests run it
page by page (tests/test_walk_pages.py)."""
import argparse
import asyncio
import contextlib
import copy
import hashlib
import importlib.util
import os
import re
import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEEP = 7            # windows after each other
ROWS = 3            # rows of a table whose menu is opened
LEAVES = re.compile(r"^\W*(cancel|close|back|no|not now)\W*$", re.I)      # (the whole name: "Back Up…" isn't "Back"); pressed last
ENDS = re.compile(r"^\W*(quit|restart)\b", re.I)
WALKED: set = set()
NEVER = {"btn-quit", "btn-restart"}


def load(app: Path = ROOT / "backupmanager.py"):
    """The app as `--demo` starts it, in this process."""
    home = tempfile.mkdtemp(prefix="bm-walk-")
    os.environ.update(BM_DEMO="1", BM_DEMO_HOME=home, HOME=home, XDG_RUNTIME_DIR=home, CI="1", PYTEST_CURRENT_TEST="walk")
    sys.argv = ["backupmanager.py", "--demo"]
    spec = importlib.util.spec_from_file_location("bm_walk", app)
    bm = importlib.util.module_from_spec(spec)
    sys.modules["bm_walk"] = bm
    spec.loader.exec_module(bm)
    for mid in [m for m, i in bm.MODULE_INDEX.items() if i.get("kind") == "namespace"]:
        ok, why = bm.load_namespace_module(mid)
        assert ok, why
    h = Path(home)
    bm.BR_LOG_DIR, bm.BR_SECRET_DIR, bm.ROOT_LIB_DIR = h / "var-log-backupmanager", h / "etc-backupmanager", h / "usr-local-lib-backupmanager"
    bm.OUTBOX_BASE, bm.DISK_STATE_DIR = h / "var-lib-backupmanager-outbox", h / "var-lib-backupmanager"
    for d in ("Documents", "Pictures"):
        (h / d).mkdir()
        (h / d / "file.txt").write_text("x\n")
    bm.demo_seed()
    bm.install_demo_fakes()
    _shut_in(bm)
    return bm, home


def _shut_in(bm) -> None:
    import builtins
    import socket
    import webbrowser
    App = bm.BackupManagerApp

    @contextlib.contextmanager
    def no_suspend(_self):
        yield

    def nobody(*_a, **_k):
        raise EOFError

    def no_net(*_a, **_k):
        raise OSError("no network in the walk")
    App.suspend, App._prime_sudo, App._run_terminal_steps = no_suspend, (lambda _s: False), (lambda _s, _steps, intro="": False)
    builtins.input = nobody
    socket.socket.connect = socket.create_connection = socket.getaddrinfo = no_net
    webbrowser.open = lambda *_a, **_k: False


class Walk:
    def __init__(self, bm, page: str, budget: float, verbose: bool):
        self.bm, self.page, self.end, self.verbose = bm, page, time.monotonic() + budget, verbose
        self.done = WALKED              # (window, what was pressed in it): once each; a window several pages open, once in all
        self.found: dict[str, list[str]] = {}
        self.windows: set = set()
        self.slow: dict[str, int] = {}  # (workers still busy when the waiting was over)
        self.pressed = 0
        self.cut = False
        self.seed = copy.deepcopy(bm.load_state())

    # --- one app ---
    def _hurt(self) -> "BaseException | None":
        return getattr(self.app, "_exception", None)

    async def settle(self) -> None:
        """Until nothing moves: no worker that's busy, the same windows twice (a worker that waits for long isn't waited for)."""
        last = None
        for _ in range(30):
            await self.pilot.pause()
            await asyncio.sleep(0.02)
            if self._hurt() or self.app._exit:
                return
            now = tuple(map(id, self.app.screen_stack))
            busy = [w.name or w.group for w in self.app.workers if w.is_running and w.name != "run_log_workers"]      # (that one always runs)
            if now == last and not busy and self.app.screen.is_mounted:
                return
            last = now
        for b in busy:
            self.slow[b] = self.slow.get(b, 0) + 1

    async def home(self) -> None:
        """Back to the page, with the settings as they were."""
        for _ in range(15):
            if len(self.app.screen_stack) <= 1:
                break
            self.app.pop_screen()
            await self.pilot.pause()
        self.app.state.clear()
        self.app.state.update(copy.deepcopy(self.seed))
        self.bm.save_state(self.app.state)
        if self.app.current_view != self.page:
            self.app._switch_to_view(self.page)
        await self.settle()

    # --- what a window offers ---
    def name(self) -> str:
        s = self.app.screen
        if len(self.app.screen_stack) <= 1:
            return f"page {self.app.current_view}"
        t = str(getattr(s, "title_text", "") or getattr(s, "form_title", "") or getattr(s, "title", "") or "")
        return f"{type(s).__name__} “{t.splitlines()[0][:70] if t else ''}”"

    def offers(self) -> list[tuple]:
        bm, top = self.bm, self.app.screen
        root = self.app.query_one(f"#{self.page}") if len(self.app.screen_stack) <= 1 else top
        out: list[tuple] = []
        ok, leave = [], []
        for n, b in enumerate(root.query(bm.Button)):
            label = str(b.label)
            if b.id in NEVER or ENDS.match(label) or not b.is_mounted or (b.disabled and b.id != "agree-ok"):
                continue
            (leave if LEAVES.match(label) else ok if b.id in ("form-ok", "agree-ok") else out).append(("button", b.id or f"nr {n}", label, n))
        for n, t in enumerate(root.query(bm.DataTable)):
            if t.display and t.is_mounted:
                out += [("row", t.id or f"nr {n}", f"row {r + 1}", n) for r in range(min(ROWS, t.row_count))]
        return out + ok + leave

    async def press(self, what: tuple) -> bool:
        kind, _id, label, n = what
        bm, top = self.bm, self.app.screen
        root = self.app.query_one(f"#{self.page}") if len(self.app.screen_stack) <= 1 else top
        found = list(root.query(bm.Button if kind == "button" else bm.DataTable))
        if n >= len(found):
            return False
        w = found[n]
        if kind == "row":
            row = int(label.split()[1]) - 1
            if row >= w.row_count:
                return False
            w.focus()
            w.move_cursor(row=row)
            await self.pilot.pause()
            w.action_select_cursor()
        else:
            if str(w.label) != label and not w.id:
                return False
            if isinstance(top, bm.AgreeModal) and w.id == "agree-ok":
                top.query_one("#agree-input", bm.Input).value = "I agree"
                await self.pilot.pause()
            w.press()
        self.pressed += 1
        await self.settle()
        return True

    # --- the walk ---
    async def replay(self, path: list) -> bool:
        await self.home()
        for _name, what in path:
            if not await self.press(what) or self._hurt():
                return False
        return True

    async def explore(self, path: list) -> None:
        """What this window offers, each once; then the windows those open."""
        here, stack = self.name(), tuple(map(id, self.app.screen_stack))
        self.windows.add(here)
        for what in self.offers():
            key = (here, what[0], what[2] if what[0] == "button" else (what[1], what[2]))
            if key in self.done:
                continue
            if time.monotonic() > self.end:
                self.cut = True
                return
            self.done.add(key)
            while len(self.app.screen_stack) > len(stack) > 1 and tuple(map(id, self.app.screen_stack))[:len(stack)] == stack:
                self.app.pop_screen()               # (one step back, when this window is still there underneath)
                await self.pilot.pause()
            if len(stack) == 1:
                await self.home()
            if tuple(map(id, self.app.screen_stack)) != stack or self.name() != here:
                if not await self.replay(path) or self.name() != here:
                    self._check(path)
                    return
                stack = tuple(map(id, self.app.screen_stack))
            way = [*path, (here, what)]
            if self.verbose:
                print("  " * len(path) + f"{here} → {what[2]}", flush=True)
            await self.press(what)
            self._check(way)
            if self.name() != here and len(self.app.screen_stack) > 1 and len(way) < DEEP:
                await self.explore(way)

    def _check(self, way: list) -> None:
        e = self._hurt()
        if e or self.app._exit:
            last = traceback.extract_tb(e.__traceback__) if e else []
            at = next((f"{f.name}:{f.lineno}" for f in reversed(last) if "backupmanager" in f.filename), "")
            self.found.setdefault(f"{type(e).__name__}: {str(e)[:200]} ({at})" if e else "the app ended", [f"{n} → {w[2]}" for n, w in way])
            raise Ended

    async def run(self) -> None:
        for _ in range(40):                         # (a new app after each one that ended; what was pressed isn't pressed again)
            self.app = self.bm.BackupManagerApp()
            before = len(self.done)
            try:
                async with self.app.run_test(size=(200, 60)) as self.pilot:
                    await self.settle()
                    await self.home()
                    if self.app.current_view != self.page:
                        self.found[f"the page didn't open: {self.app.current_view} instead"] = [self.page]
                        return
                    await self.explore([])
                return
            except Ended:
                pass
            except Exception as e:  # noqa: BLE001 — (run_test raises what ended the app once more)
                if not self.found:
                    self.found[f"{type(e).__name__}: {str(e)[:300]}"] = ["(while the page was open) " + traceback.format_exc()[-1200:]]
            if len(self.done) == before:
                return


class Ended(Exception):
    """The app is over: the next one goes on where this one stopped."""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("pages", nargs="*")
    ap.add_argument("--budget", type=float, default=600, help="seconds per page at most (said when it was too short)")
    ap.add_argument("--app", type=Path, default=ROOT / "backupmanager.py", help="another copy of the app (its modules/ beside it)")
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()
    bm, home = load(a.app.resolve())
    bad = short = 0
    app = hashlib.sha256(a.app.read_bytes()).hexdigest()[:16]
    try:
        for page in a.pages or sorted(bm.VIEW_TO_CATEGORY):
            t = time.monotonic()
            w = Walk(bm, page, a.budget, a.verbose)
            asyncio.run(w.run())
            print(f"{'❌' if w.found else '⏳' if w.cut else '✅'} {page}: {w.pressed} presses, {len(w.windows)} windows, "
                  f"{time.monotonic() - t:.0f} s{' (time was up: not everything pressed)' if w.cut else ''}", flush=True)
            if a.verbose and w.slow:
                print(f"   still busy: {w.slow}")
            short += w.cut
            for what, way in w.found.items():
                bad += 1
                print(f"   {what}\n      " + "\n      ".join(way), flush=True)
    finally:
        shutil.rmtree(home, ignore_errors=True)
    print(f"{bad} problem(s)")
    if not (bad or short or a.pages or a.app != ap.get_default("app")):
        print(f"checked app {app}: walk")     # (tools/before-push.sh reads it)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
