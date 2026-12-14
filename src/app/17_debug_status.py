    # ----- 🐞 debug mode: its status line -----
    def _dbg_show(self) -> None:
        try:
            n = len(DEBUG_LOG.read_text(errors="replace").splitlines())
        except OSError:
            n = 0
        try:
            self.query_one("#dbg-status", Label).update(
                ("🔴 Debug mode is ON — every command the app runs is noted" if debug_on() else "⚪ Debug mode is off")
                + f"   ·   debug log: {n} line(s) ({DEBUG_LOG})")
        except Exception:
            pass

