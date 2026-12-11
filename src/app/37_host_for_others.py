    # ----- 🏠 Back Up Someone Else Here — RETIRED: only revoking the guests that are left -----
    def _hfo_revoke(self, g: dict) -> None:
        try:
            hfo_check(g)
        except ValueError as e:
            self._result("🚫 Revoke", False, f"This guest's settings look changed by hand ({e}) — nothing was run.")
            return
        where = g.get("path") or "its folder"

        def go() -> None:
            with tempfile.TemporaryDirectory(prefix="bm-guest-") as td:
                p = Path(td) / "revoke.sh"
                p.write_text(hfo_revoke_sh(g))
                ok = self._run_terminal_steps([["sudo", "bash", str(p)]], f"🚫 Revoking '{g['name']}':")
            if ok:
                self.state["guests"] = [x for x in self.state.get("guests", []) if x.get("name") != g["name"]]
                self.state["guests_revoked"] = sorted(set(self.state.get("guests_revoked") or []) | {g["name"]})
                save_state(self.state)
                log_activity("Guest", f"'{g['name']}' revoked (data kept in {where})")
                fn = getattr(self, "_doctor_run", None)
                if callable(fn):
                    fn()
            self._result(f"🚫 '{g['name']}'", ok, f"They can't push here any more. Their data stays in {where}."
                         if ok else "Revoking didn't finish — see the terminal output.")
        self._confirm(f"🚫 Revoke '{g['name']}'?", "Hosting other people's backups is retired. Their key stops working "
                      f"and their account here is locked. Their data stays in {where} — remove it yourself when you're "
                      "sure.", "Revoke", go, "warning")
