    # ----- 🗂 changed files: originals & earlier versions -----
    def _fh_settings_sync(self) -> None:
        FH_SETTINGS.clear()
        FH_SETTINGS.update(self.state.get("file_history") or {})

    def _fh_startup(self) -> None:
        self._fh_settings_sync()
        if SELF_TEST:      # (clearing old copies and its daily timer: it only looks)
            return

        def work() -> None:
            fh_purge(self.state)
            s = fh_settings(self.state)
            if fh_dir(self.state).is_dir() and s["copies"] == "days" and \
                    not (SYSTEMD_USER_DIR / f"{FH_CLEAN_TIMER}.timer").exists():
                fh_install_timer(self.state)
        threading.Thread(target=work, daemon=True).start()

    def _fh_refresh(self) -> None:
        try:
            self.query_one("#fh-summary", Label).update("Looking at the files… " + fh_settings_text(self.state))
        except Exception:  # noqa: BLE001
            return

        def work() -> None:
            rows = fh_known_files(self.state)
            self.call_from_thread(self._fh_show, rows)
        self.run_worker(work, thread=True, group="fh-refresh", exclusive=True)

    def _fh_show(self, rows: list[dict]) -> None:
        self._fh_rows = rows
        t = self.query_one("#fh-table", DataTable)
        t.clear()
        for r in rows:
            rec = r["rec"]
            if rec.get("created"):
                orig = "made by backupmanager"
            elif rec.get("beside"):
                orig = "✅ " + os.path.basename(rec["beside"])
            elif any(v["kind"] == "original" for v in r["versions"]):
                orig = "✅ in the copies folder"
            elif rec:
                orig = "⚠ not kept"
            else:
                orig = "not changed yet"
            last = time.strftime("%Y-%m-%d %H:%M", time.localtime(r["last"])) if r["last"] else "-"
            t.add_row(fh_label(r["path"])[:70] + ("  (root)" if r["root"] else ""),
                      (r["owner"] or r["what"])[:50], orig, str(len(r["versions"])), last)
        if not rows:
            t.add_row("Nothing yet", "Files appear here once backupmanager changes or manages them", "", "", "")
        n_files = sum(1 for r in rows if r["versions"] or r["rec"])
        self.query_one("#fh-summary", Label).update(
            f"{len(rows)} config file(s), {n_files} with kept copies or originals. {fh_settings_text(self.state)}"
            + ("\n[bold red]⚠ Keeping originals and copies is turned OFF — backupmanager's changes can't be undone "
               "from here.[/bold red] (⚙ Keep Settings)" if fh_all_off(self.state) else ""))

    def _fh_selected(self) -> dict | None:
        rows = getattr(self, "_fh_rows", [])
        if not rows:
            self.set_status("Nothing to pick yet.")
            return None
        return self._table_row("fh-table", rows)

    def _fh_row_menu(self) -> list:
        r = self._fh_selected()
        if not r:
            return []
        p = r["path"]
        return [("👁 Show the file as it is now", lambda: self._fh_view_now(r)),
                ("📜 Versions: look, compare, put back, delete…", lambda: self._fh_versions(r)),
                ("♻ Put back the ORIGINAL (from before backupmanager)…",
                 lambda: self._fh_restore_original(r)),
                ("💾 Save a copy of it now", lambda: self._fh_save_now([r])),
                ("🗑 Delete copies / the original…", lambda: self._fh_delete_menu(r)),
                ("📋 Copy the path", lambda: self._copy_text_with_feedback(p, "path"))]

    def _handle_fh_button(self, bid: str) -> bool:
        if not bid.startswith("btn-fh-"):
            return False
        act = bid[len("btn-fh-"):]
        if act == "refresh":
            self._fh_refresh()
        elif act == "settings":
            self._fh_settings_form()
        elif act == "trash":
            self._trash_open(None)
        elif act == "saveall":
            self._fh_save_now(getattr(self, "_fh_rows", []))
        else:
            r = self._fh_selected()
            if r:
                {"versions": lambda: self._fh_versions(r), "restore": lambda: self._fh_versions(r),
                 "compare": lambda: self._fh_compare_pick(r), "save": lambda: self._fh_save_now([r]),
                 "delete": lambda: self._fh_delete_menu(r)}.get(act, lambda: None)()
        return True

    def _fh_view_now(self, r: dict) -> None:
        known, data = self._fh_read_now(r["path"])
        self._show_text(f"👁 {fh_label(r['path'])}", "(it couldn't be read: only root may, and that needs sudo)" if not known else
                        "(the file doesn't exist right now)" if data is None else data.decode(errors="replace"))

    def _fh_read_now(self, path: str) -> tuple[bool, bytes | None]:
        """(do we know?, the file as it is now — None: there's none). Asks for sudo only when it can't be read without."""
        data = fh_read(path)
        if data is not None or not _fh_unreadable(path):
            return True, data
        if not self._prime_sudo():
            return False, None
        data = fh_read(path)
        if data is not None or not _fh_unreadable(path):
            return True, data
        # (in a folder only root may open: root is asked whether it's there at all)
        return path not in FH_PSEUDO and subprocess.run(["sudo", "-n", "test", "-e", path], capture_output=True).returncode == 1, None

    def _fh_choices(self, r: dict) -> list[tuple[str, dict]]:
        """(label, {"data", "when", "v"}) for the original and every kept version, newest first."""
        idx = fh_load()
        p = r["path"]
        out = []
        data, where = fh_original_data(p, idx)
        rec = idx["files"].get(p) or {}
        if where == "created":
            out.append(("🟢 Original: no file — backupmanager created it (putting this back removes it)",
                        {"data": None, "when": rec.get("first"), "v": None, "original": True}))
        elif data is not None:
            out.append((f"🟢 Original, from before backupmanager ({where})",
                        {"data": data, "when": rec.get("first"), "v": None, "original": True, "mode": fh_original_mode(p, idx)}))
        for v in sorted((v for v in idx["versions"] if v["path"] == p and v["kind"] != "original"),
                        key=lambda v: -v["when"]):
            out.append((fh_version_line(v), {"data": None, "when": v["when"], "v": v, "original": False}))
        return out

    def _fh_versions(self, r: dict) -> None:
        ch = self._fh_choices(r)
        if not ch:
            self._result("🗂 Versions", False, f"No original or earlier version of {fh_label(r['path'])} is kept yet. "
                         "💾 Save a copy of it now to start, or change it with backupmanager.")
            return
        self._menu_fns(f"📜 {fh_label(r['path'])} — pick a version",
                       [(lbl, (lambda c=c, lbl=lbl: self._fh_version_menu(r, lbl, c))) for lbl, c in ch])

    def _fh_data(self, c: dict) -> bytes | None:
        return c["data"] if c["v"] is None else fh_version_data(c["v"])

    def _fh_version_menu(self, r: dict, lbl: str, c: dict) -> None:
        items = [("👁 Look at this version", lambda: self._show_text(lbl, (self._fh_data(c) or b"(no file)").decode(
                     errors="replace"))),
                 ("🔍 Compare it with the file as it is now", lambda: self._fh_compare(r, c)),
                 ("♻ Put this version back…", lambda: self._fh_restore(r, c, lbl))]
        if c["v"] is not None:
            items.append(("🗑 Delete this copy…", lambda: self._confirm(
                "🗑 Delete this copy?", f"{lbl}\nof {fh_label(r['path'])}\n\nThis copy can't be put back after it's "
                "deleted.", "Delete", lambda: (fh_delete_version(c["v"]), self._fh_refresh()), "error")))
        self._menu_fns(lbl[:70], items)

    def _fh_compare_pick(self, r: dict) -> None:
        ch = self._fh_choices(r)
        if not ch:
            self._result("🔍 Compare", False, "There's nothing kept to compare with yet.")
            return
        self._menu_fns("🔍 Compare which version with the file as it is now?",
                       [(lbl, (lambda c=c: self._fh_compare(r, c))) for lbl, c in ch])

    def _fh_compare(self, r: dict, c: dict) -> None:
        new = self._fh_data(c)
        if c["v"] is not None and new is None:
            self._result("🔍 Compare", False, "That copy is missing from the copies folder.")
            return
        known, cur = self._fh_read_now(r["path"])
        if not known:
            self._result("🔍 Compare", False, f"{fh_label(r['path'])} couldn't be read as it is now: only root may, and that needs sudo.")
            return
        info = fh_impact(self.state, r["path"], cur, new, c.get("when") if not c["original"] else None)
        self._show_text(f"🔍 {fh_label(r['path'])}: now → that version",
                        (info["diff"] or "No differences — that version is the same as the file now.")
                        + ("\n\n" + "\n".join("⚠ " + w for w in info["warnings"]) if info["warnings"] else ""))

    def _fh_restore_original(self, r: dict) -> None:
        orig = [c for _l, c in self._fh_choices(r) if c["original"]]
        if not orig:
            self._result("♻ Original", False, f"No original of {fh_label(r['path'])} is kept — backupmanager hasn't "
                         "changed it, or the original was deleted (⚙ Keep Settings).")
            return
        self._fh_restore(r, orig[0], "🟢 the original, from before backupmanager")

    def _fh_restore(self, r: dict, c: dict, lbl: str) -> None:
        path = r["path"]
        new = self._fh_data(c)
        if c["v"] is not None and new is None:
            self._result("♻ Put back", False, "That copy is missing from the copies folder.")
            return
        known, cur = self._fh_read_now(path)
        if not known:
            self._result("♻ Put back", False, f"{fh_label(path)} couldn't be read as it is now (only root may, and that needs sudo), so "
                         "there's nothing to compare with. Nothing was changed.")
            return
        self.set_status(f"🔍 Checking what putting back {fh_label(path)} would change…")

        def work() -> None:
            info = fh_impact(self.state, path, cur, new, c.get("when") if not c["original"] else None)
            self.call_from_thread(self._fh_restore_ask, r, c, lbl, cur, new, info)
        self.run_worker(work, thread=True, group="fh-impact", exclusive=True)

    def _fh_restore_ask(self, r: dict, c: dict, lbl: str, cur: bytes | None, new: bytes | None, info: dict) -> None:
        path = r["path"]
        if cur == new:
            self._result("♻ Put back", True, "That version is the same as the file now — nothing to do.")
            return
        diff = info["diff"].splitlines()
        shown = "\n".join(diff[:40]) + (f"\n… {len(diff) - 40} more lines (🔍 Compare shows them all)"
                                         if len(diff) > 40 else "")
        warn = "\n".join(f"⚠ {w}" for w in info["warnings"]) or "Nothing else was found that uses this file."
        fields: list[dict] = [
            {"kind": "note", "value": f"Put back [bold]{lbl}[/bold]\nof [bold]{fh_label(path)}[/bold]"
                                      + ("  (root file — the commands run in the terminal)" if r["root"] else "")},
            {"kind": "note", "value": "[bold]What happens, and what may break:[/bold]\n" + warn},
            {"kind": "note", "value": "[bold]The differences[/bold] (- now, + after):\n"
                                      + (shown.replace("[", "\\[") or "(none)")},
            {"kind": "note", "value": "The file as it is now is saved to the copies first, so you can undo this."
                                      if fh_settings(self.state)["copies"] != "none" else
                                      "[bold red]Copies are turned off: the file as it is now is NOT saved — this "
                                      "can't be undone.[/bold red]"}]
        if info["owner"] and new is not None:
            fields.append({"kind": "checkbox", "id": "pin", "value": True,
                           "label": f"Keep this version even when {info['owner']} is saved again (✋)"})
        if info["together"]:
            fields.append({"kind": "checkbox", "id": "together", "value": False,
                           "label": "Also put back the other files changed in the same step "
                                    f"({len({v['path'] for v in info['together']})})"})

        def go(v: dict | None) -> None:
            if v is None:
                return
            jobs = [(path, new, r["root"], (c["v"] or c).get("mode") or _fh_mode(path))]
            if v.get("together"):
                for tv in info["together"]:
                    data = fh_version_data(tv)
                    if data is None:      # (nothing is put back before you know: None would remove the file)
                        self._result("♻ Put back", False, f"The kept version of {fh_label(tv['path'])} can't be read, so nothing was "
                                     "changed. Put this file back without the others.")
                        return
                    jobs.append((tv["path"], data, _fh_is_root_path(tv["path"]), tv.get("mode") or _fh_mode(tv["path"])))
            self._fh_do_restore(jobs, lbl, bool(v.get("pin")))
        self.push_screen(FormModal("♻ Put an earlier version back?", fields, "Put It Back", "error"), go)

    def _fh_do_restore(self, jobs: list[tuple], lbl: str, pin: bool) -> None:
        notes, steps, tmps = [], [], []
        if any(root for _p, _d, root, _m in jobs) and not self._prime_sudo():
            self._result("♻ Put back", False, "Root files need sudo, and it wasn't given. Nothing was changed.")
            return
        for path, data, root, mode in jobs:
            if root:
                fh_keep(path, "before putting an earlier version back", data)
                s, tmp = fh_restore_steps(path, data, mode)
                steps += s
                if tmp:
                    tmps.append(tmp)
            else:
                ok, msg = fh_restore_user(path, data, mode)
                notes.append(("✅ " if ok else "❌ ") + msg)
        if steps:
            ok = self._run_terminal_steps(steps, f"Putting back {lbl}:\n" + "\n".join(
                f"  {fh_label(p)}" for p, _d, root, _m in jobs if root))
            notes.append(("✅ Root file(s) put back." if ok else "❌ A command failed — see the terminal output."))
            for t in tmps:
                Path(t).unlink(missing_ok=True)
        if pin:
            db = _gen_db()
            for path, data, _root, _m in jobs:
                if data is not None:
                    db.setdefault("pinned", {})[path] = True
            _gen_save(db)
            notes.append("✋ The job keeps this version when it's saved again (turn that off on the job's "
                         "📄 What this job made).")
        log_activity("Changed files", f"Put back {lbl} of {', '.join(fh_label(p) for p, *_x in jobs)}"[:200],
                     "\n".join(notes))
        self._fh_refresh()
        self._result("♻ Put back", all(n.startswith(("✅", "✋")) for n in notes),
                     "\n".join(notes) + "\n\nA service that was running keeps its old settings until it's restarted. "
                     "The version that was there before is in 📜 Versions, if you want it back.")

    def _say_fh_failed(self, quiet: bool = False) -> list[tuple[str, str]]:
        """Copies fh_keep couldn't keep since the last look: said once (the change itself went ahead). Returns them."""
        if not quiet and getattr(self, "_fh_saving", False):
            return []       # ("Save a copy now" says its own)
        got = list(FH_FAILED)
        del FH_FAILED[:len(got)]
        if got and not quiet:
            names = ", ".join(dict.fromkeys(fh_label(p) for p, _w in got))
            self.notify(f"No safety copy of {names} was kept: {got[-1][1]}. The change went ahead, so it can't be undone from 🗂 Changed "
                        "Files.", title="⚠️ Copy not kept", severity="warning", timeout=20)
        return got

    def _fh_save_now(self, rows: list[dict]) -> None:
        if not rows:
            self.set_status("Nothing to save.")
            return
        if fh_settings(self.state)["copies"] == "none":
            self._result("💾 Save a copy", False, "Copies are turned off (⚙ Keep Settings).")
            return
        skipped = 0
        if any(r["root"] for r in rows) and not self._prime_sudo():
            skipped = sum(1 for r in rows if r["root"])
            rows = [r for r in rows if not r["root"]]

        def work() -> None:
            n = 0
            self.call_from_thread(self._say_fh_failed)     # (older ones aren't this save's: said as usual, first)
            self._fh_saving = True
            try:
                for r in rows:
                    before = len(fh_load()["versions"])
                    fh_keep(r["path"], "saved by you", only_look=True)
                    n += len(fh_load()["versions"]) > before
                failed = self.call_from_thread(self._say_fh_failed, True)
            finally:
                self._fh_saving = False
            self.call_from_thread(self._fh_refresh)
            # (r2-app-b-11: "Saved 0 new copies (unchanged)" was said when none could be written, or root's were left out)
            bad = [f"{fh_label(p)}: {w}" for p, w in failed]
            same = len(rows) - n - len(bad)
            text = f"💾 Saved {n} new cop{'y' if n == 1 else 'ies'}" + (f"; {same} unchanged since their last copy" if same > 0 else "")
            if skipped:
                text += f"; {skipped} of root's file(s) left out: sudo wasn't allowed"
            if bad:
                self.call_from_thread(self._result, "💾 Save a copy", False, text + ".\n\nNot saved:\n" + "\n".join(bad))
            else:
                self.call_from_thread(self.set_status, text + ".")
        self.run_worker(work, thread=True, group="fh-save")

    def _fh_delete_menu(self, r: dict) -> None:
        p = r["path"]
        vers = r["versions"]
        items = []
        if vers:
            items.append((f"🗑 Delete one copy…", lambda: self._fh_versions(r)))
            items.append((f"🗑 Delete ALL {len(vers)} copies of this file…", lambda: self._confirm(
                "🗑 Delete all copies?", f"Every kept copy of {fh_label(p)} — {len(vers)} — including the copy of "
                "the original in the copies folder.", "Delete All",
                lambda: ([fh_delete_version(v) for v in vers], self._fh_refresh()), "error",
                footer="The file itself is not touched. Deleted copies can't be put back.")))
        if (r["rec"] or {}).get("beside"):
            b = r["rec"]["beside"]

            def drop() -> None:
                if r["root"] and not self._prime_sudo():
                    return
                ok, msg = fh_delete_beside(p)
                self._fh_refresh()
                self._result("🗑 Original", ok, msg)
            items.append((f"🗑 Delete the original kept next to it ({os.path.basename(b)})…", lambda: self._confirm(
                "🗑 Delete the original?", f"{b}\n\nThis is your file as it was BEFORE backupmanager changed it. Without "
                "it (and without its copy in the copies folder) you can't put your system back the way it was.",
                "Delete", drop, "error")))
        if not items:
            self._result("🗑 Delete", True, "Nothing is kept for this file.")
            return
        self._menu_fns(f"🗑 {fh_label(p)}", items)

    def _fh_settings_form(self) -> None:
        s = fh_settings(self.state)
        risk_text = ("[bold red]⚠ At your own risk:[/bold red] these copies are how you undo what backupmanager "
                     "changed — and how you put your computer back the way it was before you used it. Turning them "
                     "off (or keeping them only a short time) means a bad change can't be undone from here. "
                     "[bold]Keeping both is strongly recommended.[/bold]")

        def validate(v: dict) -> str | None:
            for k in ("orig_days", "copies_days"):
                if not v[k].strip().isdecimal() or not 1 <= int(v[k]) <= 36500:
                    return "Days must be a number from 1 to 36500."
            if (v["orig"] == "none" or v["copies"] == "none") and not v["risk"]:
                return "You chose not to keep something — tick 'I understand the risk' to go on."
            if not v["dir"].strip():
                return "Choose a folder for the copies."
            if not os.path.isabs(os.path.expanduser(v["dir"].strip())):
                return "The copies folder must be a full path: starting with / (or ~/ for a folder in your home folder)."
            return None

        def save(v: dict | None) -> None:
            if v is None:
                return
            new = {"orig": v["orig"], "orig_days": int(v["orig_days"]), "copies": v["copies"],
                   "copies_days": int(v["copies_days"]),
                   "dir": "" if os.path.expanduser(v["dir"].strip()) == str(FH_DIR_DEFAULT) else v["dir"].strip()}
            risky = new["orig"] == "none" or new["copies"] == "none"
            if risky:
                gone = []
                if new["orig"] == "none":
                    gone.append("every original kept next to a file (*.old-…) is DELETED now")
                if new["copies"] == "none":
                    gone.append("no more copies are made (the ones you have stay until you delete them)")
                self._confirm("⚠ Turn off the safety net?", risk_text + "\n\nWhat happens: " + "; ".join(gone) + ".",
                              "Turn It Off", lambda: self._fh_settings_apply(new), "error")
            else:
                self._fh_settings_apply(new)

        self.push_screen(FormModal("⚙ Changed files: what to keep, and for how long", [
            {"kind": "note", "value": "Before backupmanager changes one of your files it keeps:\n"
                                      "• the [bold]original[/bold] (the file as it was before backupmanager touched "
                                      "it) next to the file, as [bold]<name>.old-<date>[/bold], and\n"
                                      "• a [bold]copy of each version[/bold] in a separate folder (part of the "
                                      "config backup).\nDefaults: originals forever, copies 30 days."},
            {"kind": "select", "id": "orig", "label": "Originals (next to the file):", "value": s["orig"],
             "options": [(l, k) for k, l in FH_ORIG_MODES.items()]},
            {"kind": "input", "id": "orig_days", "label": "   …days, if kept for a number of days:",
             "value": str(s["orig_days"])},
            {"kind": "select", "id": "copies", "label": "Copies of each version (separate folder):",
             "value": s["copies"], "options": [(l, k) for k, l in FH_COPY_MODES.items()]},
            {"kind": "input", "id": "copies_days", "label": "   …days, if kept for a number of days:",
             "value": str(s["copies_days"])},
            {"kind": "input", "browse": "folder", "id": "dir", "label": "Copies folder:", "value": s["dir"]},
            {"kind": "note", "value": risk_text},
            {"kind": "checkbox", "id": "risk", "value": False,
             "label": "I understand the risk (needed only to turn something off)"},
        ], "Save", "primary", validate), save)

    def _fh_settings_apply(self, new: dict) -> None:
        old_dir, old_set = fh_dir(self.state), (self.state.get("file_history") or {}).get("dir") or ""
        want = Path(os.path.abspath(os.path.expanduser(new.get("dir") or str(FH_DIR_DEFAULT))))
        moved = ""
        if want != old_dir:
            try:
                new_dir = fh_dir_for(want)
                if new_dir != want:
                    moved = f"\n{want} already holds other files, so the copies have their own folder in it: {new_dir}"
                    new = {**new, "dir": str(new_dir)}
                if new_dir != old_dir:
                    moved += "\n" + fh_move_copies(old_dir, new_dir)
            except OSError as e:      # (the old folder stays the one in use: no original is ever lost sight of)
                moved = f"\n⚠ Couldn't move the copies to {want}: {e.strerror or e}. They stay in {old_dir}, and that folder is still used."
                new = {**new, "dir": old_set}
        self.state["file_history"] = new
        save_state(self.state)
        self._fh_settings_sync()
        gone = fh_purge(self.state, asked=True)
        ok, msg = fh_install_timer(self.state)
        log_activity("Changed files", "Changed what's kept: " + fh_settings_text(self.state).replace("[bold red]", "")
                     .replace("[/bold red]", ""))
        self._fh_refresh()
        self._result("⚙ Changed files", ok, fh_settings_text(self.state) + moved.rstrip()
                     + (f"\nCleared {gone} item(s) now past the limit." if gone else "") + "\n" + msg)
