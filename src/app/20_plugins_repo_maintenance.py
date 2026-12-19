    # ----- plugins -----
    def _plugins_startup(self) -> None:
        """First start: the guided setup asks what this computer is for (things it finds here are pre-ticked).
        Later starts: older setups keep every page they had, and programs installed since are offered once."""
        if "plugins_enabled" not in self.state:
            self.state["plugins_enabled"] = sorted(plugins_in_use(self.state))
            self.state["plugins_known"] = list(PLUGINS)
            self.state["addons_moved"] = ["uptime", "disktools"]   # (a new setup: nothing to move — its choices are its own)
            save_state(self.state)
            refresh_hidden_views(self.state)
            if not DEMO:
                self._welcome_pending = True
                self._guided_setup(first=True)
            return
        known = self.state.setdefault("plugins_known", [])
        if not known:
            known += list(LEGACY_PLUGINS)       # what existed before plugins were tracked
        for pid in NEW_PLUGINS_ON:
            if pid not in known:
                known.append(pid)
                if pid not in self.state.setdefault("plugins_enabled", []):
                    self.state["plugins_enabled"].append(pid)
        # (built in before, an add-on now: whoever uses it keeps it on — downloaded quietly — with a one-time note)
        kept = [pid for pid, used in (("backrestimport", bool(self.state.get("backrest_jobs"))),
                                      ("health", bool((self.state.get("health") or {}).get("hosts"))))
                if pid not in known and used]
        for pid in PLUGINS:
            if pid not in known:
                known.append(pid)
        # (a page that was always there, an add-on now — the trim: in use → kept on; never used → out of the menu
        # until it's turned on. Its timer keeps working either way: the checked file is fetched now, and the
        # every-minute run loads it from this computer)
        moved = self.state.setdefault("addons_moved", [])
        for pid, used in (("uptime", bool(self.state.get("monitors"))
                           or bool((self.state.get("status_web") or {}).get("enabled"))),):
            if pid in moved:
                continue
            moved.append(pid)
            en = self.state.setdefault("plugins_enabled", [])
            if used:
                if pid in en:
                    kept.append(pid)
                else:     # (its page turned off by you: stays off — only the file its timer needs is fetched)
                    mid = PLUGINS[pid]["module"]
                    if mid not in self.state.setdefault("modules_enabled", []):
                        self.state["modules_enabled"].append(mid)
                    kept.append(pid)
            elif pid in en:
                en.remove(pid)
        if "disktools" not in moved:   # (nothing marks having used them: off, said once)
            moved.append("disktools")
            if not DEMO and "PYTEST_CURRENT_TEST" not in os.environ:
                self.notify("🧩 Partitioning, Wipe and NUKE are an add-on now: their buttons on the Disks page offer "
                            "to turn it on. Format, the partition editor and the bootable USB are still built in.",
                            timeout=15)
        for pid in kept:
            if pid not in self.state.setdefault("plugins_enabled", []) and pid not in moved:
                self.state["plugins_enabled"].append(pid)
            mid = PLUGINS[pid]["module"]
            if mid not in self.state.setdefault("modules_enabled", []):
                self.state["modules_enabled"].append(mid)
        save_state(self.state)
        refresh_hidden_views(self.state)
        if kept and not DEMO:
            self._addons_kept_on(kept)
        if not DEMO and "PYTEST_CURRENT_TEST" not in os.environ:
            self._plugins_offer_found()

    @work(thread=True, group="addons-kept")
    def _addons_kept_on(self, pids: list[str]) -> None:
        """Parts that became add-ons, kept on for this setup: fetch their checked file now and say so, once."""
        for pid in pids:
            mid = PLUGINS[pid]["module"]
            ok, err = True, ""
            if module_state(self.state, mid) in ("available", "mismatch") and "PYTEST_CURRENT_TEST" not in os.environ:
                ok, err = download_module(mid)
            if ok:
                self.call_from_thread(self._module_activate, mid, True)
            self.call_from_thread(
                self.notify, f"🧩 {PLUGINS[pid]['title']}: now an add-on, kept on for you"
                + ("." if ok else f" — its file couldn't be fetched yet ({err[:100]}); 🧩 Plugins can retry.")
                + (" Your imported plans never needed it: they run as before." if pid == "backrestimport" else
                   " Your monitors keep running." if pid == "uptime" else ""),
                severity="information" if ok else "warning", timeout=15)

    @work(thread=True, exclusive=True, group="plugin-detect")
    def _plugins_offer_found(self) -> None:
        """A program installed since last time (Docker, ZFS, Syncthing…) — offer its pages, once."""
        found = plugin_detect(self.state)
        on = set(self.state.get("plugins_enabled") or [])
        offered = set(self.state.get("plugins_offered") or [])
        new = [pid for pid in PLUGINS if pid in found and pid not in on and pid not in offered]
        if not new:
            return

        def ask() -> None:
            self.state["plugins_offered"] = sorted(offered | set(new))
            save_state(self.state)
            self.push_screen(JobChecklistModal(
                "🧩 Found on this computer", [(f"{PLUGINS[p]['goal']}  — {found[p]}", p) for p in new], set(),
                "These programs are installed here, but their pages are off. Add them to the menu? (Asked once — "
                "🧩 Plugins in the menu any time. A plugin only adds pages; it never installs programs.)",
                "✅ Add Selected", None), lambda chosen: self._plugin_picked(chosen))
        self.call_from_thread(ask)

    def _guided_setup(self, first: bool = False) -> None:
        """🚀 Guided setup: what do you want this program for? Only what you pick goes in the menu."""
        def work_() -> None:
            found = plugin_detect(self.state)
            found.update({f"official:{k}": v for k, v in official_detect().items()})
            self.call_from_thread(show, found)

        def show(found: dict[str, str]) -> None:
            on = set(self.state.get("plugins_enabled") or [])
            items = [(f"{p['group']} · {p['goal']}" + (f"  — ✔ {found[pid]}" if pid in found else ""), pid)
                     for pid, p in sorted(PLUGINS.items(), key=lambda kv: list(dict.fromkeys(
                         x["group"] for x in PLUGINS.values())).index(kv[1]["group"]))]
            items += [(f"{o['group']} · {o['goal']}" + (f"  — ✔ {found['official:' + k]}" if f"official:{k}" in found
                                                       else ""), f"official:{k}") for k, o in OFFICIAL_PLUGINS.items()]
            on |= {f"official:{k}" for k in OFFICIAL_PLUGINS if official_plugin_state(self.state, k) in ("on", "ready")}
            # (one you turned off isn't ticked again just because its program runs)
            pre = on | {f for f in found if not (f.startswith("official:") and f[9:] in (self.state.get("official_off")
                                                                                         or []))}
            if first and not pre & {"restic", "borg", "kopia", "tar", "rclone", "rsync"}:
                pre.add("restic")      # everybody needs a backup: the recommended one is pre-ticked
            if first:
                self.state["plugins_offered"] = sorted(set(found))
                save_state(self.state)
            hint = ("👋 Welcome! Tick what you want to use backupmanager for — only those pages go in the menu, so it "
                    "stays simple. ✔ marks what was found on this computer (pre-ticked). Change it any time: "
                    "🧩 Plugins › 🚀 Guided Setup.\n"
                    "No programs are installed now: each page checks for its programs when you open it and asks "
                    "first. Docker and Podman pages and official plugins (Immich) are a small download, checked "
                    "against this version's fingerprints.") \
                if first else ("Tick what you want in the menu. ✔ marks what was found on this computer. Unticking "
                               "only hides pages — nothing they set up (jobs, timers, mounts) is changed.")
            self.push_screen(JobChecklistModal("🚀 Guided Setup — what's this computer for?", items, pre, hint,
                                               "✅ Set Up My Menu", None),
                             lambda chosen: self._guided_done(chosen, first))
        threading.Thread(target=work_, daemon=True).start()

    def _guided_done(self, chosen: list[str] | None, first: bool) -> None:
        self._welcome_pending = False
        if chosen is None:
            if first:
                self._result("🚀 Guided Setup", True, "Skipped — the menu has the core pages (All My Backups, "
                             "Restore, Scorecard, Logs…). Add more any time: 🧩 Plugins › 🚀 Guided Setup.")
            return
        official = [c[9:] for c in chosen if c.startswith("official:")]
        chosen = [c for c in chosen if not c.startswith("official:")]
        for k in OFFICIAL_PLUGINS:   # (official plugins: on when ticked; unticked ones are turned off, not removed)
            if k in official:
                self._official_on(k, quiet=True)
            elif not first and official_plugin_state(self.state, k) in ("on", "ready"):
                self._official_button(k, "btn-mod-disable")
        was = set(self.state.get("plugins_enabled") or [])
        for pid in [p for p in was if p not in chosen and not first]:
            self.state["plugins_enabled"] = [x for x in self.state["plugins_enabled"] if x != pid]
            self._module_unused_off(pid)
        if first:
            self.state["plugins_enabled"] = []
        save_state(self.state)
        for pid in chosen:
            self._plugin_on(pid, quiet=True)
        refresh_hidden_views(self.state)
        self._modules_refresh()
        if self.current_view in HIDDEN_VIEWS:
            self._switch_to_view("view-home")
        if first and "restic" in chosen:
            self._firstrun_maybe_offer()
        elif not first:
            self._result("🚀 Guided Setup", True, "Your menu now has:\n" + "\n".join(
                [f"  • {PLUGINS[p]['title']}" for p in chosen] + [f"  • {OFFICIAL_PLUGINS[k]['title']} (🧩 Plugins › "
                                                                   "its row › ✅ opens it)" for k in official]) +
                "\n\nHidden pages keep everything they set up.")

    def _plugin_picker(self, first: bool = False, preselect: set | None = None) -> None:
        self._guided_setup(first)

    def _plugin_picked(self, chosen: list[str] | None) -> None:
        if not chosen:
            return
        for pid in chosen:
            self._plugin_on(pid, quiet=True)
        self._result("🧩 Plugins", True, "Turned on:\n" + "\n".join(f"  • {PLUGINS[p]['title']}" for p in chosen)
                     + "\n\nThese are the app's pages only — each page offers to install the programs it needs "
                       "when you open it, and only does it if you say yes.")

    def _plugin_on(self, pid: str, then_open: str = "", quiet: bool = False) -> None:
        p = PLUGINS[pid]
        if p.get("module") and module_state(self.state, p["module"]) in ("available", "mismatch"):
            self._module_install(p["module"], pid)   # download first (asks); it turns the plugin on when done
            return
        on = self.state.setdefault("plugins_enabled", [])
        if pid not in on:
            on.append(pid)
        if p.get("module"):
            en = self.state.setdefault("modules_enabled", [])
            if p["module"] not in en:
                en.append(p["module"])
            if p["module"] not in getattr(self, "loaded_modules", {}) and p["module"] not in NS_LOADED:
                self._module_activate(p["module"])
        save_state(self.state)
        refresh_hidden_views(self.state)
        self._modules_refresh()
        if then_open:
            self._switch_to_view(then_open)
        elif not quiet:
            self._result("🧩 " + p["title"], True, "Turned on — it's in the menu now. Its page checks for "
                         + (", ".join(p["tools"]) if p["tools"] else "what it needs")
                         + " when you open it and offers to install anything missing (only if you say yes).")

    def _module_unused_off(self, pid: str) -> None:
        """A plugin was turned off: its module too, unless another plugin that's still on uses it."""
        mid = PLUGINS[pid].get("module")
        on = set(self.state.get("plugins_enabled") or [])
        if mid == "uptime" and (self.state.get("monitors") or status_cfg(self.state).get("enabled")):
            return   # (its timer / status page still run from this file: kept, so updates keep it in step)
        if mid and not any(PLUGINS[q].get("module") == mid for q in on):
            self.state["modules_enabled"] = [m for m in self.state.get("modules_enabled", []) if m != mid]

    def _plugin_off(self, pid: str) -> None:
        self.state["plugins_enabled"] = [x for x in self.state.get("plugins_enabled", []) if x != pid]
        self._module_unused_off(pid)
        save_state(self.state)
        refresh_hidden_views(self.state)
        if self.current_view in PLUGINS[pid]["views"]:
            self._switch_to_view("view-home")
        self._modules_refresh()
        self._result("🧩 " + PLUGINS[pid]["title"], True, "Turned off — its pages are gone from the menu. Nothing it "
                     "set up (jobs, timers, mounts) is changed or removed; turn it on again to manage them.")

    # ----- optional modules -----
    def _modules_startup(self) -> None:
        self.module_row_menus: dict = getattr(self, "module_row_menus", {})
        self.loaded_modules: dict = getattr(self, "loaded_modules", {})
        stale = []
        if no_plugins_asked():
            return
        for mid in list(self.state.get("modules_enabled", [])):
            if not MODULE_INDEX.get(mid, {}).get("view") and MODULE_INDEX.get(mid, {}).get("kind") != "namespace":
                continue
            need = [d for d in MODULE_INDEX[mid]["requires"] + [mid]
                    if module_state(self.state, d) in ("available", "mismatch")]
            if need:
                stale.append((mid, need))      # this version expects newer plugin files: fetch them quietly
            else:
                self._module_activate(mid, quiet=True)
        if stale and running_is_older():
            self.notify("This is an older copy of backupmanager than the one your timers run — its plugin files "
                        "weren't fetched (they'd replace the newer ones). Open the newer copy.", severity="warning",
                        timeout=15)
            stale = []
        if stale:
            def work() -> None:
                for mid, need in stale:
                    errs = [e for d in need for ok, e in [download_module(d)] if not ok]
                    if errs:
                        self.call_from_thread(self.notify, f"Couldn't update the {MODULE_INDEX[mid]['title']} plugin "
                                              f"files ({errs[0][:120]}) — 🧩 Plugins can retry.", severity="warning",
                                              timeout=12)
                    else:
                        self.call_from_thread(self._module_activate, mid, True)
            self.run_worker(work, thread=True, group="mod-update")

    def _module_activate(self, mid: str, quiet: bool = False) -> bool:
        info = MODULE_INDEX[mid]
        module_keep_copy(mid)
        if info.get("kind") == "namespace":
            ok, why = load_namespace_module(mid)
            if not ok:
                (self.notify(f"Module {info['title']} is off: {why}", severity="warning", timeout=10) if quiet
                 else self._result(f"Module {info['title']}", False, f"Couldn't start it: {why}"))
            elif self.current_view in {v for p in info.get("plugins", []) for v in PLUGINS[p]["views"]}:
                self._switch_to_view(self.current_view)     # show its buttons now (not the install note) and fill it
            if ok and mid == "uptime" and status_cfg(self.state).get("enabled"):
                # (its service stopped while the file was missing: back now — the timer simply runs next minute)
                run_systemctl_user("restart", f"{STATUS_UNIT}.service")
            return ok
        try:
            for dep in info["requires"]:
                if dep not in self.loaded_modules:
                    self.loaded_modules[dep] = load_module(dep)
            if mid not in self.loaded_modules:
                self.loaded_modules[mid] = load_module(mid)
            self.loaded_modules[mid].register(self, info["view"])
            return True
        except Exception as e:  # noqa: BLE001
            if not quiet:
                self._result(f"Module {info['title']}", False, f"Couldn't start it: {e}")
            else:
                self.notify(f"Module {info['title']} is off: {e}", severity="warning", timeout=10)
            return False

    def _module_install(self, mid: str, pid: str = "") -> None:
        info = MODULE_INDEX[mid]
        need = [d for d in info["requires"] + [mid] if module_state(self.state, d) in ("available", "mismatch")]
        if not need:
            self._module_enable(mid, "", pid)
            return
        what = (f"[bold]This adds the app's {info['title']} pages only.[/bold] The programs they use (libvirt, "
                "QEMU) are installed only if you say yes when a page asks." if info.get("kind") == "namespace" else
                f"[bold]This installs the app's pages only[/bold] — not {mid} itself. Its "
                "page checks for it and offers to install it, only if you say yes.")
        files = ", ".join(MODULE_INDEX[d]["file"] for d in need)
        self._confirm(f"📦 Install the {info['title']} module?",
                      f"Downloads {files} from github.com/{UPDATE_REPO} (modules/ folder) into {MODULES_DIR}, and "
                      "checks each file's SHA-256 fingerprint against the one this version of backupmanager "
                      "expects. A file that doesn't match is refused and never run.\n\n"
                      f"{info['about']}\n\n{what}",
                      "Download & Install", lambda: self._module_download_worker(mid, need, pid),
                      "success")

    @work(thread=True, exclusive=True, group="module-download")
    def _module_download_worker(self, mid: str, need: list[str], pid: str = "") -> None:
        notes, ok_all = [], True
        for d in need:
            self.call_from_thread(self.set_status, f"📦 Downloading {MODULE_INDEX[d]['file']}…")
            ok, msg = download_module(d)
            notes.append(("✅ " if ok else "❌ ") + msg)
            ok_all = ok_all and ok
        self.call_from_thread(self._module_downloaded, mid, ok_all, notes, pid)

    def _module_downloaded(self, mid: str, ok: bool, notes: list[str], pid: str = "") -> None:
        if ok:
            self._module_enable(mid, "\n".join(notes), pid)
        else:
            self._result(f"Module {MODULE_INDEX[mid]['title']}", False, "\n".join(notes))
        self._modules_refresh()

    def _module_enable(self, mid: str, note: str = "", pid: str = "") -> None:
        en = self.state.setdefault("modules_enabled", [])
        if mid not in en:
            en.append(mid)
        pid = pid or (mid if mid in PLUGINS else "")
        if pid:
            pe = self.state.setdefault("plugins_enabled", [])
            if pid not in pe:
                pe.append(pid)
            refresh_hidden_views(self.state)
        save_state(self.state)
        if self._module_activate(mid):
            info = MODULE_INDEX[mid]
            where = (menu_path(PLUGINS[pid]["views"][0]) if pid and PLUGINS[pid]["views"] else "the menu")
            self._result(f"Plugin {info['title']}", True,
                         (f"Installed and turned on — open it under {where}. The programs it uses are installed only "
                          "if you say yes when its page asks." if info.get("kind") == "namespace" else
                          f"Installed and turned on — open it under {where}. This added the app's pages only: "
                          f"{mid} itself is installed only if you say yes when its page asks.")
                         + f"\n\n{note}".rstrip())
            if self.current_view == MODULE_INDEX[mid]["view"]:
                self._module_view_opened(MODULE_INDEX[mid]["view"])
        self._modules_refresh()

    def _module_view_opened(self, view_id: str) -> None:
        for mid, info in MODULE_INDEX.items():
            if info["view"] == view_id and mid in getattr(self, "loaded_modules", {}) and \
                    mid in self.state.get("modules_enabled", []):
                try:
                    self.loaded_modules[mid].on_show(self, view_id)
                except Exception as e:  # noqa: BLE001
                    self.set_status(f"❌ {info['title']}: {e}")
        if view_id == "view-modules":
            self._modules_refresh()
        if view_id == "view-trash":
            self._trash_refresh()
        if view_id == "view-files":
            self._fh_refresh()
        if view_id == "view-recovery":
            self._rec_refresh()
        if view_id == "view-activity":
            self._act_refresh()
        if view_id == "view-doctor":      # (at every opening: an old list offered fixes for jobs as they were then)
            self._doctor_run()
        if view_id == "view-findfile":
            self._ff_show()
        if view_id == "view-exclude":
            self._ex_show()
        if view_id == "view-fleet" and not getattr(self, "_fleet_rows", None):
            self._fleet_refresh()
        if view_id == "view-ransom":
            self._ransom_refresh()
        if view_id == "view-seccheck":
            self._sec_refresh()
        if view_id == "view-backups":
            self._hub_refresh()
        if view_id == "view-uptime" and self._ns_page_ready(view_id):
            self._up_refresh()
        if view_id == "view-vms":
            self._vm_refresh()
        if view_id == "view-rehearsal" and self._ns_page_ready(view_id):
            self._dr_show()
        if view_id == "view-debug":
            self._dbg_show()
        if view_id == "view-servers":
            self._srv_show()
        if view_id == "view-syncthing":
            self._st_refresh()
        if view_id == "view-schedule":
            self._sched_refresh()
        if view_id == "view-diskhealth":
            self._dh_refresh(prompt=False)

    def _ns_page_ready(self, view_id: str) -> bool:
        """A page whose code is in a module: its buttons and table when the module is loaded, otherwise a short
        note and a button that installs it."""
        mid = PLUGINS.get(PLUGIN_OF_VIEW.get(view_id, ""), {}).get("module", "")
        ready = not mid or MODULE_INDEX[mid].get("kind") != "namespace" or mid in NS_LOADED
        try:
            pane = self.query_one(f"#{view_id}")
            for w in pane.query(".ns-needs"):
                kids = list(w.children)
                if ready and kids and all(isinstance(c, Button) and (not c.display or c.has_class("hidden"))
                                          for c in kids):
                    continue        # a toolbar row ≡ Actions emptied: it stays hidden
                w.display = ready
            for w in pane.query(".ns-install"):
                w.display = not ready
        except Exception:
            pass
        return ready

    def _handle_wg_button_or_offer(self, bid: str) -> bool:
        """WireGuard buttons: handled by the WireGuard module, or an offer to install it."""
        if not bid.startswith("btn-wg-"):
            return False
        return self._handle_wg_button(bid) if self._ns_offer("wireguard") else True

    def _handle_fw_button_or_offer(self, bid: str) -> bool:
        """Firewall buttons: handled by the firewall module, or an offer to install it."""
        if not bid.startswith("btn-fw-"):
            return False
        return self._handle_fw_button(bid) if self._ns_offer("firewall") else True

    def _handle_share_button_or_offer(self, bid: str) -> bool:
        """Samba / NFS sharing buttons: handled by the sharing module, or an offer to install it."""
        if not bid.startswith(("btn-smb-", "btn-nfs-")):
            return False
        if not self._ns_offer("sharing"):
            return True
        return self._handle_smb_button(bid) or self._handle_nfs_button(bid)

    def _ns_offer(self, mid: str) -> bool:
        """True if the module is loaded; otherwise offer to install it."""
        if mid in NS_LOADED:
            return True
        pid = next((p for p in MODULE_INDEX[mid].get("plugins", []) if PLUGIN_OF_VIEW.get(self.current_view) == p),
                   (MODULE_INDEX[mid].get("plugins") or [""])[0])
        self._plugin_on(pid) if pid else self._module_install(mid)
        return False

    def _modules_refresh(self) -> None:
        try:
            t = self.query_one("#mods-table", DataTable)
        except Exception:
            return
        t.clear()
        self._mods_rows = list(PLUGINS) + [f"official:{pid}" for pid in OFFICIAL_PLUGINS]
        on = set(self.state.get("plugins_enabled") or [])
        for pid in self._mods_rows:
            if pid.startswith("official:"):   # (an official plugin: maintained with backupmanager, pinned per version)
                o = OFFICIAL_PLUGINS[pid[9:]]
                st = {"on": "✅ on", "ready": "✅ on (next start)", "off": "⏸ installed, off",
                      "outdated": "⚠️ older copy — update", "missing": "○ not installed (download)"}[
                    official_plugin_state(self.state, pid[9:])]
                tools = ", ".join(f"{d} {'✓' if dep_installed(d) else '✗'}" for d in o.get("tools", [])) or "—"
                t.add_row(o["title"], st, tools, "official plugin (checked)")
                continue
            p = PLUGINS[pid]
            if p.get("module"):
                ms = module_state(self.state, p["module"])
                st = ("✅ on" if pid in on and ms in ("enabled", "installed") else
                      "⏸ installed, off" if ms in ("enabled", "installed") else
                      "⚠️ wrong version — update" if ms == "mismatch" else "○ not installed (download)")
                src = "download (checked)"
            else:
                st, src = ("✅ on" if pid in on else "⏸ off"), "built in"
            tools = ", ".join(f"{d} {'✓' if dep_installed(d) else '✗'}" for d in p["tools"]) or "—"
            t.add_row(p["title"], st, tools, src)

    def _module_selected(self) -> str | None:
        rows = getattr(self, "_mods_rows", [])
        try:
            r = self.query_one("#mods-table", DataTable).cursor_row
        except Exception:
            return None
        return rows[r] if r is not None and 0 <= r < len(rows) else None

    def _handle_module_button(self, bid: str) -> bool:
        if bid.startswith("btn-mod-install-"):
            mid = bid[len("btn-mod-install-"):]
            self._plugin_on(mid)
            return True
        if bid == "btn-mod-guided":
            self._guided_setup()
            return True
        if bid == "btn-mod-local":
            self._lp_menu()
            return True
        if bid == "btn-mod-refresh":
            self._modules_refresh()
            return True
        return False

    def _mods_row_menu(self) -> list:
        """Enter / a click on a plugin: what can be done with THAT plugin (page-wide things stay in ≡ Actions)."""
        pid = self._module_selected()
        if not pid:
            return []
        if pid.startswith("official:"):
            k = pid[9:]
            o, st = OFFICIAL_PLUGINS[k], official_plugin_state(self.state, k)
            it: list = []
            if st == "on":
                mod = LOCAL_PLUGINS.get(f"official:{k}")
                it += self._addon_items(f"official:{k}", plugin_call(mod, "actions", self, default=[]) or [])
                it.append(("⏸ Turn it off (it won't load; what it set up stays)",
                           lambda: self._official_button(k, "btn-mod-disable")))
            else:
                it.append({"missing": ("⬇️ Install it (official — a small download, checked against this version)",
                                       lambda: self._official_on(k)),
                           "outdated": ("⬆️ Update it to this version's copy, and turn it on",
                                        lambda: self._official_on(k)),
                           "ready": ("✅ Turn it on now", lambda: self._official_on(k)),
                           "off": ("✅ Turn it on", lambda: self._official_on(k))}[st])
            if st != "missing":
                it.append(("🗑 Remove it (backup jobs it set up stay)", lambda: self._official_button(k, "btn-mod-remove")))
            it.append(("❓ What it's for", lambda: self._show_text(f"📸 {o['title']}", o["about"])))
            return it
        p = PLUGINS[pid]
        on = pid in (self.state.get("plugins_enabled") or [])
        ms = module_state(self.state, p["module"]) if p.get("module") else ""
        it = []
        if on:
            titles = {v: label for items in CATEGORY_UTILITIES.values() for label, v in items}
            for v in p.get("views", [])[:4]:
                it.append((f"📂 Open {titles.get(v, v)}", lambda v=v: self._switch_to_view(v)))
            it.append(("⏸ Turn it off (hides its pages — nothing it set up changes)",
                       lambda: self._module_do(pid, "off")))
        elif p.get("module") and ms not in ("enabled", "installed"):
            it.append(("⬆️ Update it (its file is from another version)" if ms == "mismatch" else
                       "⬇️ Install it (a small download, checked against this version) and turn it on",
                       lambda: self._module_do(pid, "on")))
        else:
            it.append(("✅ Turn it on (adds its pages to the menu)", lambda: self._module_do(pid, "on")))
        if p.get("module") and ms in ("enabled", "installed", "mismatch"):
            it.append(("🗑 Remove its downloaded file", lambda: self._module_do(pid, "remove")))
        it.append(("❓ What it's for", lambda: self._show_text(p["title"], p.get("goal", p["title"]) + (
            "\nPrograms it works with: " + ", ".join(p["tools"]) if p.get("tools") else ""))))
        return it

    def _module_do(self, pid: str, what: str) -> None:
        p = PLUGINS[pid]
        if what == "on":
            self._plugin_on(pid)
            self._modules_refresh()
        elif what == "off":
            self._plugin_off(pid)
            self._modules_refresh()
        elif not p.get("module"):
            self._result(p["title"], True, "This plugin is built in — there's nothing to remove; ⏸ Turn Off hides it.")
        else:
            info = MODULE_INDEX[p["module"]]

            def go() -> None:
                self._plugin_off(pid)
                (MODULES_DIR / info["file"]).unlink(missing_ok=True)
                if not any(PLUGINS[x].get("module") and x in self.state.get("plugins_enabled", []) for x in PLUGINS):
                    for d in info["requires"]:
                        (MODULES_DIR / MODULE_INDEX[d]["file"]).unlink(missing_ok=True)
                self._modules_refresh()
                self._result(p["title"], True, f"Removed its file from {MODULES_DIR}. Your containers aren't touched. "
                             "(A copy in a modules/ folder next to the script, e.g. a git clone, stays.)")
            self._confirm(f"Remove the {p['title']} plugin?", f"Deletes its downloaded file from {MODULES_DIR}. "
                          "Your containers and the programs themselves aren't touched.", "Remove", go, "warning")

    def _official_on(self, pid: str, quiet: bool = False) -> bool:
        """Install (or update) and load an official plugin; already on → its actions."""
        title = OFFICIAL_PLUGINS[pid]["title"]
        if official_plugin_state(self.state, pid) in ("missing", "outdated"):
            if official_local_copy(pid) is None:
                # (a download — up to a minute on a slow line, more when older versions are tried: in the background,
                # never freezing the screen; it carries on here when it's done — one at a time)
                busy = self.__dict__.setdefault("_official_fetching", set())
                if pid in busy:
                    self.set_status(f"⬇️ {title} is still downloading…")
                    return False
                busy.add(pid)
                self.set_status(f"⬇️ Downloading {title}…")

                def fetch() -> None:
                    try:
                        ok, msg = install_official_plugin(pid)
                    except Exception as e:  # noqa: BLE001 — a full disk, a folder you can't write: said, not lost
                        ok, msg = False, f"Couldn't install it: {e}"
                    busy.discard(pid)
                    try:      # (the app may have been closed meanwhile)
                        self.call_from_thread(lambda: (self.set_status(f"✅ {title} is installed."),
                                                       self._official_on(pid, quiet)) if ok else
                                              (self.set_status(""), self._result(f"🧩 {title}", False, msg)))
                    except Exception:  # noqa: BLE001
                        pass
                threading.Thread(target=fetch, name=f"official-{pid}", daemon=True).start()
                return False
            ok, msg = install_official_plugin(pid)
            if not ok:
                self._result(f"🧩 {title}", False, msg)
                return False
        self.state["official_off"] = [x for x in self.state.get("official_off") or [] if x != pid]
        save_state(self.state)
        ok, why = load_official_plugin(self.state, pid)
        self.refresh_addon_menu()
        if not ok:
            self._result(f"🧩 {title}", False, why)
            return False
        log_activity("Plugin", f"official plugin {pid} on")
        self._modules_refresh()
        if not quiet:
            self._official_actions(pid)
        return True

    def _official_actions(self, pid: str) -> None:
        mod = LOCAL_PLUGINS.get(f"official:{pid}")
        if not mod:
            return
        acts = plugin_call(mod, "actions", self, default=[]) or []
        items = self._addon_items(f"official:{pid}", acts)
        items.append(("⏸ Turn it off (it won't load; what it set up stays)", lambda: self._official_button(
            pid, "btn-mod-disable")))
        self._menu_fns(f"📸 {OFFICIAL_PLUGINS[pid]['title']}", items)

    def _official_button(self, pid: str, bid: str) -> None:
        o, path = OFFICIAL_PLUGINS[pid], official_path(pid)

        def off() -> None:
            LOCAL_PLUGINS.pop(f"official:{pid}", None)
            self.refresh_addon_menu()
            if pid not in (self.state.setdefault("official_off", [])):
                self.state["official_off"].append(pid)
            save_state(self.state)
            log_activity("Plugin", f"official plugin {pid} off")
        if bid == "btn-mod-install":
            self._official_on(pid)
        elif bid == "btn-mod-disable":
            off()
            self._modules_refresh()
            self._result(o["title"], True, "Off — it won't load (what it set up, like a backup job, stays and keeps "
                         "running). ✅ Install / Turn On brings it back.")
        else:
            def go() -> None:
                off()
                path.unlink(missing_ok=True)
                self._modules_refresh()
                self._result(o["title"], True, f"Removed {path}. Backup jobs it set up stay (they're ordinary jobs).")
            self._confirm(f"Remove the {o['title']} plugin?", f"Deletes {path}. Backup jobs it set up are ordinary "
                          "jobs: they stay and keep running.", "Remove", go, "warning")

    # ----- restic repository repair -----
    def _offer_repair_from_output(self, text: str, key: str) -> None:
        """A failed restic run whose output says the index is damaged or out of date: offer the repair."""
        if not text or not RESTIC_REPAIR_RE.search(text) or ":" not in key:
            return
        kind, name = key.split(":", 1)
        if kind == "br":
            kind, job = "backrest", next((j for j in self.state.get("backrest_jobs", []) if j["name"] == name), None)
        elif kind == "restic":
            job = next((j for j in self.state.get("restic_jobs", []) if j["name"] == name), None)
        else:
            return
        if not job:
            return
        hit = RESTIC_REPAIR_RE.search(text)
        line = next((ln.strip() for ln in text.splitlines() if hit and hit.group(0) in ln), "")[:200]
        self._confirm("🛠 The repository needs a repair",
                      f"[bold]{job.get('plan_id') or job['name']}[/bold]: restic reports that the repository's index "
                      f"(its table of contents) is damaged or out of date:\n\n[dim]{line}[/dim]\n\n"
                      "Repairing the index rebuilds it from the data that's actually stored. Your backed-up data "
                      "isn't changed. Open the repair options (pros and cons of each are shown)?", "🛠 Repair…",
                      lambda: self._repair_dialog(kind, job), "warning")

    REPAIR_STEPS = {
        1: ("🛠 Step 1 — Repair the index",
            "Rebuilds the repository's table of contents from the files that are actually stored.",
            ["Fast — usually minutes", "Safe — nothing is deleted, your backed-up data isn't touched",
             "Fixes most 'index' errors (e.g. after an interrupted backup or prune)"],
            ["Trusts each stored file's header: it can't help if stored files themselves are damaged or missing"]),
        2: ("🛠 Step 2 — Repair the index, reading every stored file",
            "Same as step 1, but downloads and verifies every stored file while rebuilding.",
            ["Finds damaged stored files that step 1 can't see and leaves them out of the index",
             "Still deletes none of your backed-up data"],
            ["Downloads the WHOLE repository — can take hours on a cloud remote and use a lot of bandwidth",
             "Some providers charge for downloads (e.g. Backblaze B2 beyond its free daily allowance)"]),
        3: ("⚠️ Step 3 — Repair the snapshots (last resort)",
            "Rewrites the affected snapshots without the files whose data is gone, so the repository is "
            "consistent again.",
            ["Backups, prunes and checks work again", "Every file whose data still exists stays restorable",
             "Only touches snapshots that reference missing data"],
            ["PERMANENT: files whose data is lost are dropped from those snapshots (they couldn't be restored "
             "anyway, but the record of them is gone)",
             "The original snapshots are replaced by rewritten ones (new IDs)",
             "Run a backup right afterwards so current versions of the missing files are uploaded again"]),
    }

    def _repair_pros_cons(self, step: int) -> str:
        title, what, pros, cons = self.REPAIR_STEPS[step]
        return (f"[bold]{title}[/bold]\n{what}\n"
                + "".join(f"  [green]+[/green] {p}\n" for p in pros)
                + "".join(f"  [red]−[/red] {c}\n" for c in cons))

    def _repair_dialog(self, kind: str, job: dict, step: int = 0, failed_text: str = "") -> None:
        """Choose a repair step (step=0), or — after a step failed — offer the next one."""
        name = job.get("plan_id") or job["name"]
        if step:
            intro = (f"[bold]{name}[/bold] — {failed_text or 'the previous step did not fix the repository.'}\n"
                     f"The next step is below. Weigh it before going on:")
            fields = [{"kind": "note", "value": intro},
                      {"kind": "note", "value": self._repair_pros_cons(step)},
                      {"kind": "checkbox", "id": "check", "value": True,
                       "label": "Run a check afterwards (needed to tell whether it worked)"}]
            label, variant = ("Run step 3" if step == 3 else f"Run step {step}"), ("error" if step == 3 else "warning")
        else:
            fields = [{"kind": "note", "value": f"[bold]{name}[/bold] — fixes errors like 'pack … not found in index', "
                                                "'unable to load index', or check telling you to run 'repair index'. "
                                                "Start with step 1; if it doesn't fix things, you'll be offered the "
                                                "next step."}]
            fields += [{"kind": "note", "value": self._repair_pros_cons(i)} for i in (1, 2, 3)]
            fields += [{"kind": "select", "id": "step", "label": "Run:", "value": "1",
                        "options": [(self.REPAIR_STEPS[i][0], str(i)) for i in (1, 2, 3)]},
                       {"kind": "checkbox", "id": "check", "value": True,
                        "label": "Run a check afterwards (needed to tell whether it worked)"}]
            label, variant = "Repair", "warning"
        fields.append({"kind": "note", "value": "[dim]Stale locks are removed first. Don't run this while a backup, "
                                                "prune or check is using the repository from another computer.[/dim]"})

        def go(v: dict | None) -> None:
            if not v:
                return
            if kind == "backrest" and not self._prime_sudo():
                return
            self._repair_run(kind, job, step or int(v["step"]), bool(v["check"]))

        # (step 3 rewrites snapshots for good: the typed "I agree" — also when it's picked from the list straight away)
        self.push_screen(FormModal("🛠 Repair Repository", fields, label, variant,
                                   agree=(step == 3) if step else (lambda v: v.get("step") == "3")), go)

    def _switched_on_ctxs(self, kind: str, job: dict) -> tuple[list[dict], list[str]]:
        """What to repair or unlock: a job's destinations that are switched on, and the names of the others (a drive that's gone
        made every repair end with "problems remain", and the next, harsher step offered for a healthy repository)."""
        dests = br_dests(job) if kind == "backrest" else restic_repos(job)
        off = [_no_login(d["uri"] if kind == "backrest" else d["repo"]) for d in dests if d.get("disabled")]
        on = [(i, d) for i, d in enumerate(dests, 1) if not d.get("disabled")]
        return [self._restic_ctx_for_br(d) if kind == "backrest" else self._engine_ctx("borg", job, i) if kind == "borg"
                else self._restic_ctx_for_job(job, i) for i, d in on], off

    @work(group="repo-repair")
    async def _repair_run(self, kind: str, job: dict, step: int, do_check: bool) -> None:
        # (a merged plan: each of its repositories — only the first was repaired, and "the check passed" said for all)
        name = job.get("plan_id") or job["name"]
        ctxs, off = self._switched_on_ctxs(kind, job)
        if not ctxs:
            self._result("🛠 Repair Repository", False, f"Every destination of {name} is switched off: nothing to repair.")
            return
        if step == 3:
            args = ["repair", "snapshots", "--forget"]
        else:
            args = (["repair", "index"] if restic_version() >= (0, 16, 0) else ["rebuild-index"]) + \
                (["--read-all-packs"] if step == 2 else [])
        q = shlex.join
        parts = ["RC=0"] + [f"echo {shlex.quote('=== ' + x + ': switched off - not repaired ===')}" for x in off]
        as_root = all(c.get("sudo") for c in ctxs)
        if as_root:   # one root script instead of sudo inside it: it can then run on its own (survives closing)
            cmd = _root_restic_cmd
        else:
            cmd = restic_ctx_cmd
        for ctx in ctxs:
            parts += [f"echo {shlex.quote('=== ' + _no_login(ctx['repo']) + ' ===')}",
                      f"{q(cmd(ctx, 'unlock'))} 2>&1 | tail -n 2",
                      f"echo '>>> restic {' '.join(args)}'",
                      f"{q(cmd(ctx, *args))} || RC=1"]
            if do_check:
                parts += ["echo '>>> restic check'", f"{q(cmd(ctx, 'check'))} || RC=1"]
        parts += ['[ $RC = 0 ] && echo "=== Repair finished — the repository is OK. ===" || '
                  'echo "=== Problems remain — see above. ==="', "exit $RC"]
        rc, out = await self._run_backup_with_progress(
            f"🛠 Repairing {name} — step {step}",
            (["sudo", "-n", "bash", "-c"] if as_root else ["bash", "-c"]) + ["\n".join(parts)], dict(os.environ),
            RESTIC_LOGS_DIR, "no-log-for-restores", False)
        if self._left_alone(out, name):
            return
        if rc == 0:
            self.set_status(f"✅ {name}: repaired (step {step})" + (" and the check passed." if do_check else "."))
            if step == 3:
                self.notify("Run a backup of this job now so current versions of any lost files are uploaded again.",
                            title="Next: back up", timeout=15)
            self._home_health_refresh()
            return
        if rc == 130:
            self.set_status(f"⏹ {name}: repair cancelled.")
            return
        if step < 3:
            self._repair_dialog(kind, job, step + 1,
                                f"step {step} finished but the repository still has problems"
                                + ("" if do_check else " (or the repair command failed)") + ".")
            return
        self._show_text("🛠 Repair — all steps tried",
                        f"{name}: the repository still reports problems after all three repair steps.\n\n"
                        "What's left:\n"
                        "  • Run a new backup — it re-uploads anything that's missing for the current files.\n"
                        "  • Restore what you need from the snapshots that still work (View Snapshots).\n"
                        "  • If the storage itself is failing, start a fresh repository for this job and keep the "
                        "old one read-only until you no longer need its history.\n"
                        "  • The restic forum (forum.restic.net) helps with unusual cases — include the check "
                        "output from the window.")

    # ----- unlock repositories -----
    def _unlock_dialog(self, kind: str, job: dict) -> None:
        lim = job.setdefault("limits", {})
        borg = kind == "borg"
        auto = bool(lim.get("auto_unlock"))
        if borg:
            about = ("Borg locks a repository while it works. If borg was killed (reboot, power loss, Cancel), the lock "
                     "stays and the next backups fail with 'Failed to create/acquire the lock'. Breaking the lock is "
                     "only safe when no borg is using this repository — on this computer or any other.")
            opts = [("🔓 Break the lock now (nothing is using this repository)", "now"),
                    (("⏸ Stop" if auto else "🔁 Always") + " breaking a leftover lock before each backup, prune and check"
                     + ("" if auto else " (only when no other borg runs on this computer)"), "auto")]
        else:
            about = ("restic locks a repository while it works. If a backup was killed (reboot, power loss, Cancel), "
                     "the lock can stay behind and later backups, prunes or checks fail with 'repository is already "
                     "locked'. Removing stale locks — ones whose process is gone, or older than 30 minutes — is safe. "
                     "Prune and Check started from the app always do this first.")
            opts = [("🔓 Remove stale locks now (safe)", "now"),
                    ("⚠️ Remove ALL locks now — only if no backup, prune or check is running on this repository "
                     "from any computer", "all"),
                    (("⏸ Stop" if auto else "🔁 Always") + " removing stale locks before each backup, prune and check",
                     "auto")]
        fields = [
            {"kind": "note", "value": f"[bold]{job.get('plan_id') or job['name']}[/bold] — automatic unlocking is "
                                      f"[bold]{'on' if auto else 'off'}[/bold]."},
            {"kind": "note", "value": about},
            {"kind": "select", "id": "action", "label": "What do you want to do?", "options": opts, "value": "now"},
        ]

        def go(v: dict | None) -> None:
            if not v:
                return
            if kind == "backrest" and not self._prime_sudo():
                return
            if v["action"] in ("all", "now") and not v.get("_force"):
                busy = repo_activity(self.state, job_repo_set(self.state, kind, job))
                if busy and (v["action"] == "all" or borg):
                    watch = next((b for b in busy if b.get("task") or b.get("unit")), None)

                    def stop_then_unlock(hard: bool) -> None:
                        def work_() -> None:
                            stop_busy(self.state, busy, hard)
                            still = True
                            for _ in range(12):
                                if not repo_activity(self.state, job_repo_set(self.state, kind, job)):
                                    still = False
                                    break
                                time.sleep(5)
                            if still:   # it hasn't stopped (yet): never pull the lock from under a running job
                                self.call_from_thread(anyway)
                                return
                            self.call_from_thread(go, {**v, "_force": True, "_agreed": True})
                        self.set_status("⏹ Stopping it, then breaking the lock…" if not hard else
                                        "💥 Killing it, then breaking the lock…")
                        threading.Thread(target=work_, daemon=True).start()

                    def anyway() -> None:
                        self._confirm("Break the lock while it's running?",
                                      "The job above keeps running without its lock. If it writes to the repository "
                                      "(backup, prune, repair) at the same time as something else, the repository can "
                                      "be damaged; a check just fails. Usually stopping it first is better.",
                                      "🔓 Break it anyway", lambda: go({**v, "_force": True, "_agreed": True}))
                    self._menu_fns("🔒 Stopped first — the lock is in use right now:\n" + busy_text(busy) +
                                   "\n\nBreaking it would pull it out from under that job. What do you want to do?", (
                                       [("👀 Watch it first", (lambda: self._attach_task(*watch["task"])
                                                              if watch.get("task") else self._watch_unit(watch["unit"])))]
                                       if watch else []) + [
                                       ("⏹ Stop that job cleanly, then break the lock", lambda: stop_then_unlock(False)),
                                       ("💥 It's stuck — kill it, then break the lock", lambda: self._confirm(
                                           "Kill it?", "Killed instantly, with no chance to clean up: whatever it was "
                                           "doing is lost (a backup just hasn't happened; the repository itself is "
                                           "fine — restic and borg only commit finished work). Then the lock is "
                                           "broken.", "💥 Kill it", lambda: stop_then_unlock(True))),
                                       ("🔓 Break the lock anyway, leave it running", anyway),
                                       ("✖ Cancel", lambda: None)])
                    return
                if v["action"] == "all" and not v.get("_agreed"):
                    def agreed() -> None:
                        go({**v, "_agreed": True})
                    self._confirm("Remove ALL locks?", "Nothing on this computer is using the repository right now. "
                                  "But a backup, prune or check running from ANOTHER computer would break if its lock "
                                  "is removed. Only continue if you're sure nothing else is using it.", "🔓 Remove all",
                                  agreed)
                    return
            if v["action"] == "auto":
                lim["auto_unlock"] = not auto
                ok, msg = install_limits(kind, job)
                ok2, msg2 = self._regenerate_job(kind, job)
                if not ok2:
                    ok, msg = False, (("" if ok else msg + " ") + f"But writing the job's files again didn't end well: {msg2}").strip()
                save_state(self.state)
                self.set_status(("✅ " if ok else "❌ ") + (
                    "Stale locks are now removed before each backup, prune and check." if lim["auto_unlock"] and not borg else
                    "A leftover lock is now broken before each backup, prune and check (when no other borg runs here)."
                    if lim["auto_unlock"] else "Automatic unlocking is off.") + ("" if ok else f" {msg}"))
                return
            q = shlex.join
            ctxs, off = self._switched_on_ctxs(kind, job)
            if not ctxs:
                self.set_status("Every destination of this job is switched off: nothing to unlock.")
                return
            parts = ["RC=0"] + [f"echo {shlex.quote('=== ' + x + ': switched off - not unlocked ===')}" for x in off]
            if borg:
                for ctx in ctxs:
                    env = ["env"] + [f"{k}={val}" for k, val in ctx["envd"].items()]
                    parts += [f"echo {shlex.quote('=== ' + _no_login(ctx['repo']) + ' ===')}",
                              f"{q(env + ['borg', 'break-lock'])} && echo 'Lock broken (or there was none).' || RC=1",
                              f"{q(env + ['borg', 'info'])} >/dev/null 2>&1 && echo 'The repository opens fine now.' "
                              "|| echo 'borg info still fails — see the error above.'"]
            else:
                extra = ["--remove-all"] if v["action"] == "all" else []
                for ctx in ctxs:
                    lst = q(restic_ctx_cmd(ctx, "list", "locks", "--no-lock"))
                    parts += [f"echo {shlex.quote('=== ' + _no_login(ctx['repo']) + ' ===')}",
                              f'echo "Locks before: $({lst} 2>/dev/null | grep -c .)"',
                              f"{q(restic_ctx_cmd(ctx, 'unlock', *extra))} || RC=1",
                              f'echo "Locks after:  $({lst} 2>/dev/null | grep -c .)"']
            parts.append("exit $RC")
            self._engine_restore_run(f"🔓 Unlocking {job.get('plan_id') or job['name']}",
                                     ["bash", "-c", "\n".join(parts)], dict(os.environ))

        self.push_screen(FormModal("🔓 Unlock Repository", fields, "Go", "primary"), go)

    # ----- restore drills -----
    def _drill_dialog(self, kind: str, job: dict) -> None:
        d = job.setdefault("drill", {})
        fields = [
            {"kind": "note", "value": f"[bold]{job.get('plan_id') or job['name']}[/bold] — last drill: "
                                      f"{last_drill_result(kind, job) or 'never'}."},
            {"kind": "note", "value": "A restore drill restores some random files from the newest backup into a "
                                      "temporary folder and compares them with the files on this computer — the only "
                                      "real proof that you can get your data back. Files changed since the backup "
                                      "are expected to differ; nothing on this computer is touched."},
            {"kind": "select", "id": "action", "label": "What do you want to do?", "value": "run",
             "options": [("▶ Run a drill now", "run"), ("⏱ Run drills on a schedule", "schedule"),
                         ("⏸ Turn scheduled drills off", "off")]},
            {"kind": "select", "id": "sched-preset", "label": "Schedule:", "value": "CUSTOM", "options": SCHEDULE_PRESETS},
            {"kind": "input", "id": "sched-custom", "label": "Systemd OnCalendar:", "value": d.get("schedule") or "*-*-15 04:10:00"},
        ]
        n_dest = len(br_dests(job)) if kind == "backrest" else len(restic_repos(job))
        if n_dest > 1:
            fields.append({"kind": "checkbox", "id": "all_dests", "value": bool(d.get("all_dests", True)),
                           "label": f"Test every destination ({n_dest}) — each restores its own sample of files. "
                                    "Untick to test only the first one (less downloading from paid cloud storage)."})

        def go(v: dict | None) -> None:
            if not v:
                return
            if kind == "backrest" and not self._prime_sudo():
                return
            if "all_dests" in v and bool(v["all_dests"]) != bool(d.get("all_dests", True)):
                d["all_dests"] = bool(v["all_dests"])
                save_state(self.state)
            if v["action"] == "schedule":
                d["enabled"], d["schedule"] = True, v["sched-custom"].strip()
            elif v["action"] == "off":
                d["enabled"] = False
            if v["action"] != "run":
                ok, msg = install_drill_timer(kind, job)
                save_state(self.state)
                self.set_status(("✅ " if ok else "❌ ") + msg)
                return
            log_dir = BR_LOG_DIR if kind == "backrest" else (RESTIC_LOGS_DIR if kind == "restic" else backup_logs_dir(kind))
            if kind == "backrest":
                # root runs the plan's own root-owned drill script with the system's python3 — never your copy of
                # backupmanager or your Python (anything running as you could change those)
                if not self._prime_sudo():
                    return
                if bad := br_plan_problem(job):      # (as for a scheduled one: root's script is written from these settings)
                    self.set_status(f"❌ {bad}")
                    return
                br_ensure_root_files(job)
                close_root_logs()
                install_outbox()
                drill_py = ROOT_LIB_DIR / f"{drill_unit_base(kind, job)}.py"
                ok, err = _sudo_install_file(br_drill_script(job), drill_py, "0700")
                if not ok:
                    self.set_status(f"❌ Couldn't install {drill_py}: {err}")
                    return
                inner = shlex.join([root_python(), "-I", str(drill_py)])
            else:
                ok, err = install_job_script_copy()
                if not ok:
                    self.set_status(f"❌ {err}")
                    return
                py = app_python()
                inner = shlex.join([py, str(CFGBAK_JOB_BIN), "--restore-drill", kind, job["name"]])
            line = (f"mkdir -p {shlex.quote(str(log_dir))} && {inner} 2>&1 | tee "
                    f"{shlex.quote(str(log_dir))}/drill-{job_stem(kind, job)}-$(date +%Y-%m-%d_%H-%M-%S).log; "
                    "exit ${PIPESTATUS[0]}")
            cmd = (["sudo", "-n", "bash", "-c", line] if kind == "backrest" else ["bash", "-c", line])
            self._check_run(f"🧪 Restore drill — {job.get('plan_id') or job['name']}", cmd, Path(tempfile.gettempdir()),
                            "no-log-for-drills", "restored correctly")

        self.push_screen(FormModal(
            "🧪 Restore Drill", fields, "Go", "primary",
            lambda v: timer_schedule_problem(v["sched-custom"]) if v["action"] == "schedule" else None), go)

    # ----- repository checks -----
    def _check_dialog(self, kind: str, job: dict) -> None:
        c = job.setdefault("check", {})
        last = last_check_result(kind, job)
        fields = [
            {"kind": "note", "value": f"[bold]{job.get('plan_id') or job['name']}[/bold] — last check: {last or 'never'}. "
                                      f"Scheduled checks are {'ON (' + c.get('schedule', '') + ')' if c.get('enabled') else 'off'}."},
            {"kind": "note", "value": "A check confirms the repository is intact and can be restored from — it "
                                      "catches damaged or missing data on the remote before you need it."},
            {"kind": "select", "id": "action", "label": "What do you want to do?", "value": "run",
             "options": [("▶ Check now", "run"), ("⏱ Check on a schedule", "schedule"),
                         ("⏸ Turn scheduled checks off", "off")]},
        ]
        if kind in ("restic", "backrest", "kopia"):
            fields.append({"kind": "input", "id": "percent", "value": str(c.get("percent", 5)),
                           "label": "Also download and verify this % of the stored data (0 = structure only; "
                                    "more = slower, uses download quota):"})
        if kind == "borg":
            fields.append({"kind": "checkbox", "id": "thorough", "value": bool(c.get("thorough")),
                           "label": "Thorough — read and verify all data (slow on big repositories)"})
        if kind == "tar":
            fields.append({"kind": "note", "value": "[dim]Tar: the newest archive is read whole (downloaded, "
                                                    "decrypted, unpacked to nowhere) to prove it's readable: it "
                                                    "needs no free space.[/dim]"})
        fields += [
            {"kind": "select", "id": "sched-preset", "label": "Schedule (for 'on a schedule'):", "value": "CUSTOM",
             "options": SCHEDULE_PRESETS},
            {"kind": "input", "id": "sched-custom", "label": "Systemd OnCalendar:",
             "value": c.get("schedule") or CHECK_DEFAULT_SCHEDULE},
        ]

        def validate(v: dict) -> str | None:
            if "percent" in v and (not v["percent"].strip().isdecimal() or int(v["percent"]) > 100):
                return "Use a percentage from 0 to 100."
            return timer_schedule_problem(v["sched-custom"]) if v["action"] == "schedule" else None

        def go(v: dict | None) -> None:
            if not v:
                return
            if kind == "backrest" and not self._prime_sudo():
                return
            if "percent" in v:
                c["percent"] = int(v["percent"])
            if "thorough" in v:
                c["thorough"] = bool(v["thorough"])
            if v["action"] == "schedule":
                c["enabled"], c["schedule"] = True, v["sched-custom"].strip()
            elif v["action"] == "off":
                c["enabled"] = False
            elif c.get("enabled") and v["sched-custom"].strip() not in ("", c.get("schedule") or CHECK_DEFAULT_SCHEDULE):
                self.notify("The check starts now. Its new schedule was NOT saved: choose 'on a schedule' for that.",
                            severity="warning", timeout=10)
            ok, msg, script = install_check(kind, job, self.state)
            save_state(self.state)
            if v["action"] != "run":
                self.set_status(("✅ " if ok else "❌ ") + msg)
                return
            if not ok:
                self.set_status(f"❌ {msg}")
                return
            log_dir = BR_LOG_DIR if kind == "backrest" else (RESTIC_LOGS_DIR if kind == "restic" else backup_logs_dir(kind))
            cmd = ["sudo", "-n", "env", "BM_UNLOCK=1", str(script)] if kind == "backrest" else \
                ["env", "BM_UNLOCK=1", str(script)]
            self._check_run(f"🩺 Checking {job.get('plan_id') or job['name']}", cmd, log_dir,
                            f"check-{job_stem(kind, job)}", repair_key=(
                                f"restic:{job['name']}" if kind == "restic" else
                                f"br:{job['name']}" if kind == "backrest" else ""))

        self.push_screen(FormModal("🩺 Repository Check", fields, "Go", "primary", validate), go)

    @work(group="repo-check")
    async def _check_run(self, title: str, cmd: list[str], log_dir: Path, slug: str,
                         ok_text: str = "all repositories OK", repair_key: str = "") -> None:
        rc, out = await self._run_backup_with_progress(title, cmd, dict(os.environ), log_dir, slug, False,
                                                       repair_key=repair_key)
        if self._left_alone(out, title):
            return
        self.set_status(f"{title}: {check_outcome(out)}." if rc == 0 and check_outcome(out or "") else f"✅ {title}: {ok_text}." if rc == 0 else f"❌ {title}: problems found — see the window.")
        self._home_health_refresh()

    # ----- restic repository password / key -----
    def _restic_key_dialog(self, what: str, places: list[dict]) -> None:
        if not places:
            self.set_status("This job has no stored repository password.")
            return
        if any(p["sudo"] for p in places) and not self._prime_sudo():
            return
        fields = [
            {"kind": "select", "id": "place", "label": "Repository:", "value": "0",
             "options": [(p["label"], str(i)) for i, p in enumerate(places)]},
            {"kind": "select", "id": "action", "label": "What do you want to change?", "value": "passwd",
             "options": [("🔑 The password only (same key, new password)", "passwd"),
                         ("♻️ Both: a new key with a new password, and the old key removed", "rotate"),
                         ("➕ Add a second key with its own password (the old one keeps working too)", "add"),
                         ("📋 Nothing — just list the repository's keys", "list")]},
            {"kind": "note", "value": "[dim]The password opens a key; the key unlocks the data. Changing only the "
                                      "password keeps the key; 'both' also retires the old key — use it if the old "
                                      "password or a copy of the key may have leaked.[/dim]"},
            {"kind": "select", "id": "how", "label": "New password:", "value": "generate",
             "options": [("Generate a strong random one (shown once so you can save it)", "generate"),
                         ("I'll type it", "type")]},
            {"kind": "input", "id": "pw1", "label": "New password (if typing):", "password": True, "value": ""},
            {"kind": "input", "id": "pw2", "label": "New password again:", "password": True, "value": ""},
            {"kind": "note", "value": "[yellow]⚠️ restic can't recover a lost password: without a working password "
                                      "the backups are unreadable. Save the new one somewhere safe. Anything else that "
                                      "opens this repository (another computer, Backrest) needs the new password "
                                      "too.[/yellow]"},
        ]

        def validate(v: dict) -> str | None:
            if v["action"] != "list" and v["how"] == "type":
                if len(v["pw1"]) < 8:
                    return "Use at least 8 characters."
                if v["pw1"] != v["pw2"]:
                    return "The two passwords don't match."
                return typed_password_problem(v["pw1"])
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            pl = places[int(v["place"])]
            action = v["action"]
            new_pw = ""
            if action != "list":
                new_pw = secrets.token_urlsafe(24) if v["how"] == "generate" else v["pw1"]
            self._repo_password_start("restic", lambda: pl, action, new_pw, what)

        self.push_screen(FormModal(f"🔑 Repository password / key — {what}", fields, "Continue", "warning", validate),
                         go)

    def _repo_password_start(self, kind: str, place, action: str, new_pw: str, what: str, note: str = "") -> None:
        """Both password windows end here. place(): the repository, its password file and how it's opened (asked off the screen's thread)."""
        if self.__dict__.get("_key_change"):      # (two at once on one repository: each takes the other's key away)
            self._result("🔑 Repository password / key", False, "A password change is still running. Wait until it's done.")
            return
        self.set_status("🔑 Working on the repository's password…")
        self._key_change, self._quit_anyway = action != "list", False

        def work_() -> None:
            try:
                pl = place()
                if pl.get("br_job"):
                    br_ensure_root_files(pl["br_job"])   # root's own rclone copy (a plan from an older version)
                # (stored by this thread itself, not by the window below: closing the app meanwhile lost the new password)
                res = repo_password_change(self.state, kind, pl, action, new_pw, what)
            except Exception as e:  # noqa: BLE001 — (the new password is in the window, and on the disk when the repository may have it)
                res = {"ok": False, "log": [f"Stopped: {e}", "", f"If the repository was changed already, the new password is also in {RESTIC_SECRETS_DIR}"
                                            "/new-password-…"], "keys": [], "kept": str(RESTIC_SECRETS_DIR), "failed": []}
            finally:
                self._key_change = False
            self.call_from_thread(self._repo_password_done, action, new_pw, res, note)

        self.run_worker(work_, thread=True, group="restic-key")

    def _repo_password_done(self, action: str, new_pw: str, res: dict, note: str) -> None:
        if any(f[2] for f in res["failed"]) and res["ok"] and self._prime_sudo():
            # (root's files may need your sudo password again by now. Off the screen's thread: it may open the repository once more)
            self._key_change = True

            def again() -> None:
                try:
                    store_repo_password(self.state, res, new_pw)
                except Exception as e:  # noqa: BLE001
                    res["log"].append(f"⚠️ Stopped: {e}")
                finally:
                    self._key_change = False
                self.call_from_thread(self._repo_password_show, action, new_pw, res, note)
            self.run_worker(again, thread=True, group="restic-key")
            return
        self._repo_password_show(action, new_pw, res, note)

    def _repo_password_show(self, action: str, new_pw: str, res: dict, note: str) -> None:
        ok, lines, keys = res["ok"], res["log"][:], res["keys"]
        if action == "list" or not ok:
            if keys:
                lines += ["", "Keys in this repository:"] + [
                    f"  {'→' if k.get('current') else ' '} {k.get('id', '')[:8]}  {k.get('userName', '')}@"
                    f"{k.get('hostName', '')}  created {str(k.get('created', ''))[:16].replace('T', ' ')}"
                    for k in keys] + ["  (→ = the key backupmanager's stored password opens)"]
            if res["kept"]:
                lines += ["", "The new password (save it too):", "", f"    {new_pw}"]
            self._show_text("🔑 Repository keys" if ok else "❌ It isn't known whether the password changed" if res["kept"]
                            else "❌ Nothing was changed", "\n".join(lines))
            self.set_status("" if ok else "❌ The password / key change failed.")
            return
        lines += ["", "Updated the stored password of: " + (", ".join(dict.fromkeys(x[0] for x in res["updated"])) or "—")]
        if res["failed"]:
            lines.append("⚠️ Couldn't update: " + "; ".join(f"{d} ({p}): {err}" for d, p, _r, err in res["failed"]) +
                         f". The new password is also kept in {res['kept']}: put it there yourself, then delete that file.")
        if action == "add":
            lines.append("The old password still works too (📋 list the keys to see both).")
        if res["copies"]:
            lines += ["", "The old password is kept (backups copied or exported earlier may still need it) in:"] + [f"    {c}" for c in res["copies"].values()]
        lines += ["", "New password (save it now — it isn't shown again):", "", f"    {new_pw}", "",
                  note or "If another computer or Backrest still uses this repository, give it the new password.",
                  "Make a new 🧾 Disaster-Recovery Sheet if you keep a printed one."]
        self.set_status("⚠️ Password changed, but not stored everywhere: see the window." if res["failed"] else "✅ Repository password changed.")
        self._show_text("⚠️ Changed, but not stored everywhere" if res["failed"] else "🔑 Done", "\n".join(lines))

