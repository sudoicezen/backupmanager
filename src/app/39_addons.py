    # ----- 🧩 add-ons: their menu entries, and the page an add-on describes (drawn here, the app's own way) -----
    def _addon_keys(self) -> list[str]:
        return sorted(LOCAL_PLUGINS, key=lambda k: str(getattr(LOCAL_PLUGINS[k], "PLUGIN", {}).get("title", k)).lower())

    def _addon_title(self, key: str) -> str:
        mod = LOCAL_PLUGINS.get(key)
        return str((getattr(mod, "PLUGIN", {}) or {}).get("title") or key) if mod else key

    def _menu_view(self, view_id: str) -> str:
        """The menu's name for a page: an add-on's page is that add-on's entry (★, ●, the top bar)."""
        key = getattr(self, "_addon_key", "")
        return f"addon:{key}" if view_id == "view-addon" and key in LOCAL_PLUGINS else view_id

    def _addon_guard(self, key: str, fn):
        """An add-on's function as a menu entry: run only while that add-on is still on, its mistakes caught."""
        def run():
            if key not in LOCAL_PLUGINS:
                self._result("🧩 Add-on", False, "That add-on isn't on any more — nothing was run.")
                return
            try:
                fn()
            except (Exception, SystemExit) as e:  # noqa: BLE001 — sys.exit() in an add-on never closes the app
                log_activity("Plugin", f"{key}: an action failed: {type(e).__name__}: {e}")
                self._result("🧩 " + self._addon_title(key), False, f"That didn't work: {type(e).__name__}: {e}\n"
                             "(the add-on's mistake — 📜 Activity has it)")
        return run

    def _addon_where(self, view: str, from_row: bool, table_id: str = "") -> dict:
        """What an add-on's contributes(app, where) is told about the menu being opened (copies: it can't change
        the app's own settings through it)."""
        w = {"place": "row" if from_row else "page", "view": view, "table": table_id if from_row else "",
             "cells": [], "job": None, "job_kind": ""}
        if from_row and table_id:
            try:
                t = self.query_one(f"#{table_id}", DataTable)
                w["cells"] = [str(getattr(x, "plain", x)) for x in t.get_row_at(t.cursor_row)]
            except Exception:  # noqa: BLE001
                pass
            try:
                made = self._row_job(table_id)
            except Exception:  # noqa: BLE001
                made = None
            if made:
                try:
                    w["job_kind"], w["job"] = made[0], copy.deepcopy(made[1])
                except Exception:  # noqa: BLE001
                    pass
        return w

    def _addon_entries(self, where: dict) -> list:
        """What the add-ons that are on add to this menu: "🧩 <add-on>: …", at most 8 each, guarded (run only while
        that add-on is still on, its mistakes caught)."""
        out = []
        for key in self._addon_keys():
            mod = LOCAL_PLUGINS.get(key)
            if not callable(getattr(mod, "contributes", None)):
                continue
            got = plugin_call(mod, "contributes", self, copy.deepcopy(where), default=[]) or []
            if not isinstance(got, (list, tuple)):
                continue
            title = self._addon_title(key)
            for it in list(got)[:8]:
                if isinstance(it, (list, tuple)) and len(it) == 2 and callable(it[1]):
                    out.append((f"🧩 {escape_markup(title)}: {escape_markup(str(it[0])[:80])}",
                                self._addon_guard(key, it[1])))
        return out

    def _addon_items(self, key: str, acts) -> list:
        """An add-on's (label, function) list, made safe: only well-formed pairs, labels shown as written, each run
        only while it's on, its mistakes caught. Every menu of an add-on's actions goes through here."""
        if not isinstance(acts, (list, tuple)):
            return []
        return [(escape_markup(str(a[0])[:120]), self._addon_guard(key, a[1])) for a in list(acts)[:40]
                if isinstance(a, (list, tuple)) and len(a) == 2 and callable(a[1])]

    def refresh_addon_menu(self) -> None:
        """🧩 Add-ons in the menu: one entry per add-on that's on (none on: the section isn't there)."""
        keys = self._addon_keys()
        CATEGORY_UTILITIES["cat-addons"] = ([(f"🧩 {escape_markup(self._addon_title(k))}", f"addon:{k}") for k in keys] +
                                            [("Manage add-ons (install, turn on / off, your own)", "view-modules")]
                                            ) if keys else []
        for v in [v for v in VIEW_TO_CATEGORY if v.startswith("addon:")]:
            del VIEW_TO_CATEGORY[v]
        VIEW_TO_CATEGORY.update({f"addon:{k}": "cat-addons" for k in keys})
        if getattr(self, "_addon_key", "") and self._addon_key not in LOCAL_PLUGINS:
            self._addon_gone()

    def _addon_gone(self) -> None:
        """The add-on whose page is open was turned off (or untrusted): its page and its functions go with it."""
        self._addon_spec = None
        try:
            self.query_one("#addon-intro", Label).update("This add-on isn't on any more (🧩 Plugins › Manage "
                                                         "add-ons) — nothing of it runs from here.")
            t = self.query_one("#addon-table", DataTable)
            self._when_mounted(t, lambda: t.clear(columns=True))
        except Exception:  # noqa: BLE001
            pass

    def _addon_open(self, key: str) -> None:
        """An add-on from the menu: its page when it has one, else its actions."""
        mod = LOCAL_PLUGINS.get(key)
        if not mod:
            self._result("🧩 Add-on", False, "That add-on isn't on any more (🧩 Plugins › Manage add-ons).")
            return
        if callable(getattr(mod, "page", None)):
            self._addon_key = key
            self._switch_to_view("view-addon")
            self._addon_refresh()
            return
        self._addon_actions_menu(key)

    def _addon_actions_menu(self, key: str) -> None:
        mod = LOCAL_PLUGINS.get(key)
        acts = plugin_call(mod, "actions", self, default=[]) or []
        items = self._addon_items(key, acts)
        if not items:
            self.set_status(f"🧩 {self._addon_title(key)} has no actions.")
            return
        self._menu_fns(f"🧩 {escape_markup(self._addon_title(key))}", items)

    def _addon_refresh(self) -> None:
        key = getattr(self, "_addon_key", "")
        if key not in LOCAL_PLUGINS:
            self._addon_gone()
            self.set_status("🧩 That add-on isn't on any more.")
            return
        self._addon_spec = None          # (until the new answer is in: nothing of the old page runs)
        self.set_status(f"🧩 {self._addon_title(key)}: looking…")
        self._addon_load(key)

    @work(thread=True, exclusive=True, group="addon-page")
    def _addon_load(self, key: str) -> None:
        spec = plugin_call(LOCAL_PLUGINS[key], "page", self, default=None)   # (may run commands: off the screen)
        self.call_from_thread(self._addon_render, key, addon_page_spec(spec))

    def _addon_render(self, key: str, spec: dict) -> None:
        if key != getattr(self, "_addon_key", "") or key not in LOCAL_PLUGINS:
            return                      # (a late answer for an add-on that isn't the one open any more)
        self._addon_spec = spec
        self.query_one("#addon-head", Label).update(f"[bold]🧩 {escape_markup(spec['title'] or self._addon_title(key))}"
                                                    "[/bold]")
        self.query_one("#addon-intro", Label).update(escape_markup(spec["intro"]))
        t = self.query_one("#addon-table", DataTable)

        def fill() -> None:
            from rich.text import Text
            t.clear(columns=True)
            for c in spec["columns"]:
                t.add_column(Text(c))
            for r in spec["rows"]:
                t.add_row(*(Text(x) for x in r))        # (Text: shown as written — never read as markup)
        self._when_mounted(t, fill)
        self.set_status(spec.get("error") or f"🧩 {self._addon_title(key)} — Enter on a row for what can be done with it.")

    def _addon_row_menu(self) -> list:
        key, spec = getattr(self, "_addon_key", ""), getattr(self, "_addon_spec", None)
        if key not in LOCAL_PLUGINS or not spec:
            return []
        try:
            r = self.query_one("#addon-table", DataTable).cursor_row
        except Exception:  # noqa: BLE001
            return []
        if r is None or not (0 <= r < len(spec["rows"])):
            return []
        fn = spec.get("row_actions")
        acts = plugin_call(types.SimpleNamespace(f=fn, __file__=key), "f", r, default=[]) if callable(fn) else []
        return self._addon_items(key, acts)      # (checked, escaped, guarded — a bad answer never crashes the app)

    def _handle_addon_button(self, bid: str) -> bool:
        if bid == "btn-addon-actions":
            key, spec = getattr(self, "_addon_key", ""), getattr(self, "_addon_spec", None) or {}
            if key not in LOCAL_PLUGINS:
                self._addon_gone()
                self.set_status("🧩 That add-on isn't on any more — nothing was run.")
                return True
            items = self._addon_items(key, spec.get("actions") or [])
            if items:
                self._menu_fns(f"🧩 {escape_markup(self._addon_title(key))}", items)
            else:
                self._addon_actions_menu(key)
            return True
        if bid == "btn-addon-refresh":
            self._addon_refresh()
            return True
        return False
