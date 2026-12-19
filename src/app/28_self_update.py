    # =========================================================================================
    # --- UPDATES (APP SIDE) ---
    # =========================================================================================
    def _compose_updates_pane(self) -> ComposeResult:
        with LazyPane(id="view-updates", classes="view-pane"):
            yield Label(f"Looks for a newer backupmanager.py at github.com/{UPDATE_REPO} ({UPDATE_BRANCH} branch). "
                        "Installing keeps your current version next to it as backupmanager.py.bak-<version>; "
                        "your settings and jobs are untouched.", classes="hint")
            yield Label("", id="upd-status")
            with Horizontal(classes="toolbar"):
                yield Button("🔄 Check Now", variant="primary", id="btn-upd-check")
                yield Button("⬇ Download & Install", variant="success", id="btn-upd-install", disabled=True)
                yield Button("🧩 Update Add-ons", variant="success", id="btn-upd-addons", disabled=True)
                yield Button("Skip This Version", id="btn-upd-skip", disabled=True)
                yield Button("🔏 Signed Updates…", id="btn-upd-signing")
                yield Button("📌 `backupmanager` Command…", id="btn-upd-central")
                yield Button("🚀 Open Automatically…", id="btn-upd-autostart")
                yield Button("🧹 Uninstall…", variant="error", id="btn-upd-uninstall")
            yield Checkbox("Check for updates when backupmanager starts (at most once a day)",
                           value=bool(self.state.get("update_check", True)), id="upd-auto")
            yield Label("What's new:", classes="section-header")
            yield TextArea("", read_only=True, id="upd-changelog")

    def _update_status_text(self) -> str:
        info = getattr(self, "update_info", None) or {}
        last = self.state.get("last_update_check") or 0
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(last)) if last else "never"
        line = f"Installed: [bold]{APP_VERSION}[/bold]   ·   Last checked: {when}"
        if getattr(self, "update_checking", False):
            line += f"\n⏳ Checking github.com/{UPDATE_REPO}…"
        elif info.get("unversioned"):
            line += ("\n[yellow]The backupmanager.py on GitHub is older than this one (it's from before version "
                     "numbers were added), so there's nothing newer to install.[/yellow] Push this version to "
                     "GitHub; from then on, newer pushes show up here.")
        elif info.get("error"):
            line += f"\n[yellow]Couldn't check: {info['error']}[/yellow]"
        elif info.get("newer"):
            line += f"\n[bold green]Version {info['latest']} is available.[/bold green]"
        elif info.get("latest"):
            line += f"\n[green]You're up to date[/green] (GitHub has {info['latest']})."
        adds = info.get("addons") or []
        if adds:   # (add-ons have their own versions: updated without a new backupmanager)
            line += "\n[bold green]🧩 Add-on updates:[/bold green] " + ", ".join(
                f"{a['title']} {a['have']} → {a['version']}" for a in adds)
        elif info.get("addons_err"):
            line += f"\n[dim]Add-ons: {info['addons_err']}[/dim]"
        path = running_script_path()
        if (path.parent / ".git").exists():
            line += f"\n[dim]{path.parent} is a git checkout — 'git pull' there works too.[/dim]"
        return line

    def refresh_updates_page(self) -> None:
        info = getattr(self, "update_info", None) or {}
        self.query_one("#upd-status", Label).update(self._update_status_text())
        newer = bool(info.get("newer"))
        checking = getattr(self, "update_checking", False)
        self.query_one("#btn-upd-check", Button).disabled = checking
        self.query_one("#btn-upd-check", Button).label = "⏳ Checking…" if checking else "🔄 Check Now"
        inst = self.query_one("#btn-upd-install", Button)
        inst.disabled = not newer
        inst.label = f"⬇ Download & Install {info['latest']}" if newer else "⬇ Download & Install (no update found)"
        self.query_one("#btn-upd-skip", Button).disabled = not newer
        adds = info.get("addons") or []
        ab = self.query_one("#btn-upd-addons", Button)
        ab.disabled = not adds
        ab.label = f"🧩 Update Add-ons ({len(adds)})" if adds else "🧩 Update Add-ons"
        text = info.get("changelog") or ("" if not newer else "(No changelog entry found for this version.)")
        if adds:
            text = "\n".join(f"🧩 {a['title']} {a['version']}: {a['notes'] or '(no notes)'}" for a in adds) + \
                ("\n\n" + text if text else "")
        self.query_one("#upd-changelog", TextArea).load_text(text)

    def _maybe_auto_check_updates(self) -> None:
        if not self.state.get("update_check", True):
            return
        if 0 <= time.time() - float(self.state.get("last_update_check") or 0) < UPDATE_CHECK_INTERVAL:   # (a time still to come: the clock was wrong)
            return
        self._update_check_worker(False)

    @work(thread=True, exclusive=True, group="update-check")
    def _update_check_worker(self, manual: bool) -> None:
        info = check_for_update()
        try:     # (add-ons: their own versions — newer ones this backupmanager accepts)
            info["addons"], info["addons_err"] = addon_updates(self.state, release_signers(self.state))
        except Exception as e:  # noqa: BLE001
            info["addons"], info["addons_err"] = [], str(e)
        self.call_from_thread(self._update_checked, info, manual)

    def _update_checked(self, info: dict, manual: bool) -> None:
        self.update_info = info
        self.update_checking = False
        if not info.get("error"):  # includes "GitHub's copy is older/unversioned"
            self.state["last_update_check"] = int(time.time())
            save_state(self.state)
        btn = self.query_one("#btn-update-available", Button)
        show = info.get("newer") and (manual or info.get("latest") != self.state.get("update_skip"))
        if not show and info.get("addons"):
            btn.label = f"🧩 {len(info['addons'])} add-on update(s)"
            btn.remove_class("hidden")
        elif show:
            btn.label = f"⬆ Update {info['latest']}"
            btn.remove_class("hidden")
            if not manual:
                self.notify(f"backupmanager {info['latest']} is available (you have {APP_VERSION}). "
                            "Click ⬆ Update in the top bar to see what's new.", timeout=10)
        else:
            btn.add_class("hidden")
        if self.current_view == "view-updates":
            self.refresh_updates_page()
        if manual:
            if info.get("unversioned"):
                self.set_status("ℹ️ GitHub has an older, unversioned backupmanager.py — nothing newer to install.")
            elif info.get("error"):
                self.set_status(f"⚠️ Couldn't check for updates: {info['error']}")
            elif info.get("newer"):
                self.set_status(f"⬆ Version {info['latest']} is available.")
            else:
                self.set_status(f"✅ You're up to date ({APP_VERSION}).")

    def _addons_update(self) -> None:
        adds = (getattr(self, "update_info", None) or {}).get("addons") or []
        if not adds:
            self.set_status("No add-on updates found — 🔄 Check Now first.")
            return
        text = "\n".join(f"🧩 {a['title']}: {a['have']} → {a['version']}\n   {a['notes'] or '(no notes)'}"
                         for a in adds)

        def go() -> None:
            def work() -> None:
                signers = release_signers(self.state)
                done, bad, got = [], [], set()
                scratch: dict = {}          # (the settings are changed on the screen's thread, below)
                for a in adds:
                    ok, msg = install_addon_update(scratch, a, signers)
                    if ok:
                        done.append(msg)
                        got.add(a["id"])
                    else:
                        bad.append(f"{a['title']}: {msg}")

                def record() -> None:
                    self.state.setdefault("addon_updates", {}).update(scratch.get("addon_updates") or {})
                    set_addon_accepted(self.state)
                    save_state(self.state)
                    info = getattr(self, "update_info", None) or {}
                    info["addons"] = [a for a in adds if a["id"] not in got]
                    if not info["addons"] and not info.get("newer"):
                        self.query_one("#btn-update-available", Button).add_class("hidden")
                self.call_from_thread(record)
                if done:
                    log_activity("Update", "Add-ons updated: " + ", ".join(done))
                self.call_from_thread(self._result, "🧩 Add-on updates", not bad, (
                    ("✅ " + "\n✅ ".join(done) + "\n\nRestart backupmanager to use them (⟳ in the top bar, or quit and "
                     "start it again). Scheduled checks pick them up at their next run." if done else "") +
                    ("\n\n⚠️ " + "\n⚠️ ".join(bad) if bad else "")).strip())
                self.call_from_thread(self.refresh_updates_page)
            self.run_worker(work, thread=True, group="addon-update")
        self._confirm("🧩 Update add-ons?", text + "\n\nEach is checked against its fingerprint in the add-on list"
                      + (" and the signed checksums" if release_signers(self.state) else "") + " before it's kept. "
                      "Your settings and jobs aren't touched; jobs that run on their own never needed them.",
                      "Update", go, variant="primary")

    def _watch_script_file(self) -> None:
        """Every 30 s: has backupmanager.py been replaced by a newer version while this one runs? A running
        copy keeps its old code until restarted, which made new features look missing."""
        path = running_script_path()
        try:
            mtime = path.stat().st_mtime
        except OSError:
            return
        if getattr(self, "_script_mtime", None) is None:
            self._script_mtime = mtime
            return
        if mtime == self._script_mtime:
            return
        self._script_mtime = mtime
        try:
            with open(path, errors="replace") as fh:
                ver = _version_in(fh.read(16384))
        except OSError:
            return
        if not ver or version_tuple(ver) <= version_tuple(APP_VERSION) or ver == getattr(self, "newer_on_disk", ""):
            return
        self.newer_on_disk = ver
        btn = self.query_one("#btn-update-available", Button)
        btn.label = f"⟳ Restart for {ver}"
        btn.remove_class("hidden")
        self.notify(f"backupmanager {ver} was saved to {path.name}, but this window is still running {APP_VERSION}. "
                    "Click ⟳ Restart in the top bar (or quit and start it again) to use the new version.",
                    title="Newer version saved", severity="warning", timeout=30)

    def _handle_update_button(self, bid: str) -> bool:
        if bid == "btn-update-available" and getattr(self, "newer_on_disk", ""):
            ver = self.newer_on_disk

            def go() -> None:
                self.restart_after_exit = True
                self.exit()

            self._confirm(f"Restart into {ver}?", f"Closes this window ({APP_VERSION}) and starts the version saved in "
                          f"[bold]{running_script_path()}[/bold]. Your jobs, mounts and settings are not affected.",
                          "Restart Now", go, variant="primary")
        elif bid == "btn-update-available":
            self._switch_to_view("view-updates")
        elif bid == "btn-upd-check":
            self.update_checking = True
            self.refresh_updates_page()
            self.set_status("🔄 Checking GitHub for updates…")
            self._update_check_worker(True)
        elif bid == "btn-upd-skip":
            info = getattr(self, "update_info", None) or {}
            self.state["update_skip"] = info.get("latest", "")
            save_state(self.state)
            self.query_one("#btn-update-available", Button).add_class("hidden")
            self.set_status(f"Skipping {info.get('latest')} — you'll be told about the next version after it.")
        elif bid == "btn-upd-addons":
            self._addons_update()
        elif bid == "btn-upd-signing":
            self._update_signing()
        elif bid == "btn-upd-uninstall":
            self._uninstall()
        elif bid == "btn-upd-autostart":
            self._autostart_config()
        elif bid == "btn-upd-central":
            self._central_dialog()
        elif bid == "btn-upd-install":
            info = getattr(self, "update_info", None) or {}
            if not info.get("newer"):
                return True
            self._confirm(f"Install backupmanager {info['latest']}?",
                          f"Downloads backupmanager.py {info['latest']} from GitHub and replaces "
                          f"[bold]{running_script_path()}[/bold]. Your current version is kept as "
                          f"{running_script_path().name}.bak-{_script_version(running_script_path()) or APP_VERSION}, and your settings and jobs are untouched."
                          + ("\n\n🔏 It's only installed if it was signed by a key you trust."
                             if release_signers(self.state) else
                             "\n\n[dim]Signatures aren't checked (no trusted key — 🔏 Signed Updates…).[/dim]")
                          + "\n\nbackupmanager restarts afterwards.",
                          "Download & Install", lambda: self._update_install_worker(info["latest"]), variant="success")
        else:
            return False
        return True

    def _autostart_config(self) -> None:
        cur = autostart_status()
        script = str(CENTRAL_SCRIPT if CENTRAL_SCRIPT.is_file() else running_script_path())
        fields = [
            {"kind": "note", "value": (
                "backupmanager can open by itself when you open a terminal or log in over SSH — quit it (q) and "
                "you're at your normal prompt. It's a short block added to [bold]~/.bashrc[/bold]"
                + (" and [bold]~/.zshrc[/bold]" if len(autostart_rc_files()) > 1 else "") +
                ", so it works without backupmanager running and you can read or delete it any time.\n"
                "It never opens for scripts, scp / rsync / sftp, tmux / screen panes, or shells backupmanager "
                "starts itself. Skip it once with [bold]BM_NOAUTO=1[/bold].")
                + (f"\nNow: [bold]{AUTOSTART_MODES.get(cur['mode'], 'off')}[/bold]" + (" (asks first)" if cur["ask"]
                                                                                         else "")
                   if cur["mode"] != "off" else "\nNow: [bold]off[/bold]")},
            {"kind": "select", "id": "mode", "label": "Open backupmanager for:", "value": cur["mode"],
             "options": [("Off", "off"), ("Every new terminal and every SSH login", "all"),
                         ("SSH logins only (handy on a server)", "ssh"),
                         ("Terminals on this computer only", "local")]},
            {"kind": "checkbox", "id": "ask", "value": cur["ask"] or cur["mode"] == "off",
             "label": f"Ask first (\"Open backupmanager? [Y/n]\" — opens after {AUTOSTART_WAIT} s, or press n for "
                      "the prompt)"},
            {"kind": "note", "value": f"[dim]Runs: python3 {script}[/dim]"},
        ]

        def go(v: dict | None) -> None:
            if not v:
                return
            ok, msg = autostart_apply(v["mode"], bool(v["ask"]), script)
            if ok:
                self.state["autostart_offered"] = True
                save_state(self.state)
                log_activity("Settings", "Open automatically: " + (AUTOSTART_MODES.get(v["mode"]) or "off"), msg)
            self._result("🚀 Open automatically", ok, msg + ("\n\nThe previous file is kept as "
                                                           "~/.bashrc.bak-backupmanager." if ok and v["mode"] != "off"
                                                           else ""))
        self.push_screen(FormModal("🚀 Open backupmanager automatically", fields, "Save", "primary"), go)

    def _central_startup(self) -> None:
        """At start: keep the installed copy (the `backupmanager` command) current and autostart pointing at it;
        offer the command once if it isn't there yet."""
        if DEMO or os.environ.get("CI"):
            return

        def work() -> None:
            note = refresh_central()
            st = central_status()
            if st["installed"]:
                autostart_refresh(str(CENTRAL_SCRIPT))
            else:
                autostart_refresh(st["me"], keep_script=True)     # the wait time; the copy it opens stays
            if note:
                self.call_from_thread(self.notify, "📌 Also updated the `backupmanager` command: " + note,
                                      timeout=12)
            elif not st["installed"] and not self.state.get("central_offered") and sys.stdin.isatty():
                self.call_from_thread(self.set_timer, 12, self._central_offer)
        threading.Thread(target=work, daemon=True).start()

    def _central_offer(self) -> None:
        if self.state.get("central_offered") or central_status()["installed"]:
            return
        if isinstance(self.screen, ModalScreen):   # something else is on screen: ask a bit later
            self.set_timer(20, self._central_offer)
            return
        self.state["central_offered"] = True
        save_state(self.state)
        self._menu_fns(f"📌 Make a `backupmanager` command?\nbackupmanager is running from {running_script_path()}. "
                       f"It can put itself in {CENTRAL_SCRIPT} (the same place it uses when you install it on another "
                       "computer over SSH), so you can just type [bold]backupmanager[/bold] in any terminal, and "
                       "updates and 🚀 Open Automatically use that copy.", [
                           ("📌 Yes, install it as a command", self._central_install),
                           ("Not now (Check for Updates › 📌 `backupmanager` Command… any time)", lambda: None)])

    def _central_install(self) -> None:
        ok, msg = install_central()
        if ok:
            autostart_refresh(str(CENTRAL_SCRIPT))
            log_activity("Settings", "Installed the backupmanager command", msg)
            me = running_script_path()
            if me != Path(os.path.realpath(CENTRAL_SCRIPT)):
                msg += (f"\n\nFrom now on, type [bold]backupmanager[/bold]. The copy you started ({me}) isn't needed "
                        "any more — you can delete it (if you keep using it, it keeps the command up to date).")
            if not central_status()["on_path"]:
                msg += "\nOpen a new terminal for the command to work (this one started before it existed)."
        self._result("📌 `backupmanager` command", ok, msg)

    def _central_dialog(self) -> None:
        st = central_status()
        lines = [f"Running now: {st['me']} (version {APP_VERSION})",
                 f"Installed copy: {CENTRAL_SCRIPT} — " + (f"version {st['version'] or '?'}" if st["installed"]
                                                           else "not installed"),
                 "`backupmanager` command: " + ("✅ works" if st["cmd"] and st["on_path"] else
                                                ("made — open a new terminal" if st["cmd"] else
                                                 "a different file is in the way" if st["cmd_taken"] else "not made")),
                 "", "The installed copy is the one the command, 🚀 Open Automatically and 🛰️ Manage Remote System "
                 "use. Starting backupmanager from another copy that's newer updates it."]
        self._menu_fns("📌 The `backupmanager` command\n" + "\n".join(lines), [
            (("🔄 Reinstall it from this version" if st["installed"] else "📌 Install it as a command"),
             self._central_install), ("✖ Close", lambda: None)])

    def _autostart_offer(self) -> None:
        """Asked once, the first time this version starts at an interactive terminal."""
        if self.state.get("autostart_offered") or os.environ.get("CI") or not sys.stdin.isatty():
            return
        if isinstance(self.screen, ModalScreen):   # something else is on screen: ask a bit later
            self.set_timer(20, self._autostart_offer)
            return
        if autostart_status()["mode"] != "off":
            return
        self.state["autostart_offered"] = True
        save_state(self.state)
        remote = bool(os.environ.get("SSH_CONNECTION"))
        self._menu_fns("🚀 Open backupmanager automatically?\nIt can start by itself whenever you open a terminal"
                       + (" or log in over SSH" if not remote else " or log in over SSH (like now)") +
                       ". Quit it (q) and you're at your normal prompt.", [
                           ("🚀 Yes — choose when…", self._autostart_config),
                           ("Not now (it's under Check for Updates › 🚀 Open Automatically… any time)", lambda: None)])

    def _update_signing(self) -> None:
        cur = (self.state.get("update_signer") or "").strip()
        pubs = []
        for f in sorted((HOME / ".ssh").glob("*.pub")) if (HOME / ".ssh").is_dir() else []:
            try:
                line = f.read_text(errors="replace").strip().splitlines()[0]
            except (OSError, IndexError):
                continue
            if _SSH_PUBKEY_RE.match(line):
                pubs.append((f"{f.name}  ({line.split()[0]} …{line.split()[1][-12:]})", line))
        opts = [("Keep as it is" if cur else "Don't check signatures (accept any update)", "keep" if cur else "none")]
        if cur:
            opts.append(("Stop checking signatures (accept any update)", "none"))
        opts += [(f"Trust {lbl}", k) for lbl, k in pubs] + [("Paste a public key below", "paste")]
        fields = [
            {"kind": "note", "value": (
                "When a key is trusted, an update is installed only if [bold]SHA256SUMS[/bold] on GitHub is signed by "
                "that key and the download matches it. Whoever publishes the releases signs them with "
                "[bold]tools/sign-release.sh[/bold] (an ssh-keygen signature) and you trust their PUBLIC key here.\n"
                + (f"Trusted now: [bold]{cur.split()[0]} …{cur.split()[1][-16:]}[/bold]" if cur and len(cur.split()) > 1
                   else "[yellow]No key is trusted — updates are checked for a valid version and valid Python "
                        "only.[/yellow]")
                + ("\nAlso trusted (built in): " + ", ".join(k.split()[0] for k in RELEASE_SIGNERS)
                   if RELEASE_SIGNERS else ""))},
            {"kind": "select", "id": "pick", "label": "Signing key:", "options": opts, "value": opts[0][1]},
            {"kind": "input", "id": "key", "label": "…or paste a public key (ssh-ed25519 AAAA… comment):", "value": ""},
        ]

        def validate(v: dict) -> str | None:
            if v["pick"] == "paste" and not _SSH_PUBKEY_RE.match(v["key"].strip()):
                return "That doesn't look like an SSH public key (it starts with ssh-ed25519, ssh-rsa or ecdsa-…)."
            if v["pick"] == "paste" and "PRIVATE KEY" in v["key"]:
                return "That's a private key — never paste it anywhere. Use the .pub file."
            return None

        def go(v: dict | None) -> None:
            if not v or v["pick"] == "keep":
                return
            new = "" if v["pick"] == "none" else (v["key"].strip() if v["pick"] == "paste" else v["pick"])
            self.state["update_signer"] = new
            save_state(self.state)
            self._result("🔏 Signed updates", True,
                         "Updates must now be signed by that key (and match SHA256SUMS)." if new else
                         "Signatures are no longer checked.")
        self.push_screen(FormModal("🔏 Signed updates", fields, "Save", "primary", validate), go)

    @work(thread=True, exclusive=True, group="update-install")
    def _update_install_worker(self, version: str) -> None:
        self.call_from_thread(self.set_status, f"⬇ Downloading backupmanager {version}…")
        ok, msg, backup = install_update(version, release_signers(self.state))
        self.call_from_thread(self._update_installed, ok, msg, backup)

    def _update_installed(self, ok: bool, msg: str, backup: str) -> None:
        if not ok:
            self.set_status(f"⚠️ {msg}")
            self.push_screen(ResticSnapshotsModal("Update not installed", msg))
            return
        self.set_status(f"✅ {msg.splitlines()[0]}")

        def restart() -> None:
            self.restart_after_exit = True
            self.exit()

        self._confirm("Update installed", msg + (f"\nThe previous version was saved as {backup}." if backup else "") + "\n\n"
                      "Restart backupmanager now to use it?", "Restart Now", restart, variant="success")

    def action_open_menu(self) -> None:
        if isinstance(self.screen, NavMenuModal) or len(self.screen_stack) > 1:
            return  # not over another dialog

        def chosen(choice: str | None) -> None:
            if choice:
                cat, _, view_id = choice.partition("|")
                self.nav_cat = cat
                self._switch_to_view(view_id)
            else:
                self.call_after_refresh(self._focus_view_table, self.current_view)

        self.push_screen(NavMenuModal(self._menu_view(self.current_view), getattr(self, "nav_cat", None)), chosen)

    def _setup_themes(self) -> None:
        for t in make_custom_themes():
            try:
                self.register_theme(t)
            except Exception:
                pass
        self.bm_apply_theme(self.state.get("theme") or "textual-dark", save=False)

    def bm_theme_choices(self) -> list[tuple[str, str]]:
        available = set(getattr(self, "available_themes", {}) or {})
        out = [(n, l) for n, l in BUILTIN_THEME_LABELS[:2] if n in available]
        out += [(t["name"], t["label"]) for t in CUSTOM_THEMES if t["name"] in available]
        out += [(n, l) for n, l in BUILTIN_THEME_LABELS[2:] if n in available]
        return out

    def bm_apply_theme(self, name: str, save: bool = True) -> None:
        if Theme is None:
            return
        try:
            self.theme = name
        except Exception:
            self.theme = "textual-dark"
            name = "textual-dark"
        self.set_class(name == "win95", "-win95")
        if save and self.state.get("theme") != name:
            self.state["theme"] = name
            save_state(self.state)

    def action_pick_theme(self) -> None:
        if Theme is None:
            self.notify("Themes need a newer Textual (0.86+). Delete ~/.config/backupmanager/venv and restart "
                        "to get the latest.", severity="warning", timeout=10)
            return
        if len(self.screen_stack) > 1:
            return

        def chosen(name: str | None) -> None:
            if name:
                self.bm_apply_theme(name, save=True)
                label = dict(self.bm_theme_choices()).get(name, name)
                self.set_status(f"🎨 Theme: {label}")

        def pick() -> None:
            self.push_screen(ThemePickerModal(self.bm_theme_choices(), self.theme), chosen)

        def plain() -> None:
            global PLAIN_SYMBOLS
            PLAIN_SYMBOLS = not PLAIN_SYMBOLS
            self.state["plain_symbols"] = PLAIN_SYMBOLS
            save_state(self.state)
            self.refresh(layout=True)
            for scr in self.screen_stack:
                scr.refresh(layout=True)
            self.set_status("🔤 Plain symbols " + ("on — emoji drawn with plain characters." if PLAIN_SYMBOLS else "off."))
        self._menu_fns("🎨 How it looks", [
            ("🎨 Colour theme…", pick),
            (("🔤 Plain symbols: ON — switch off (show emoji)" if PLAIN_SYMBOLS else
              "🔤 Plain symbols: switch on (for terminals that draw emoji crooked or notched)"), plain)])

    def action_show_help(self) -> None:
        if len(self.screen_stack) > 1:
            return
        self.push_screen(HelpModal(self.current_view))

    def action_show_about(self) -> None:
        if len(self.screen_stack) > 1:
            return

        def done(v: str | None) -> None:
            if v == "updates":
                self._switch_to_view("view-updates")

        self.push_screen(AboutModal(), done)

    def _handle_extra_button(self, bid: str) -> bool:
        if bid in ("nav-menu", "btn-home-menu"):
            self.action_open_menu()
            return True
        if bid == "btn-help":
            self.action_show_help()
            return True
        if bid in ("btn-theme", "btn-home-theme"):
            self.action_pick_theme()
            return True
        if bid == "btn-about":
            self.action_show_about()
            return True
        if bid.startswith("btn-home-go-"):
            self._switch_to_view(bid[len("btn-home-go-"):])
            return True
        if self._handle_update_button(bid):
            return True
        if self._handle_toolupdates_button(bid):
            return True
        if self._handle_fstab_button(bid) or self._handle_share_button_or_offer(bid):
            return True
        if self._handle_syscheck_button(bid) or self._handle_rsync_button(bid) or self._handle_osalerts_button(bid):
            return True
        if self._handle_cfgbak_button(bid):
            return True
        if self._handle_disks_button(bid) or self._handle_perms_button(bid):
            return True
        if self._handle_scp_button(bid) or self._handle_fw_button_or_offer(bid) or self._handle_wg_button_or_offer(bid) or \
                (bid.startswith("btn-health-") and (self._handle_health_button(bid) if self._ns_offer("remotehealth")
                                                    else True)):
            return True
        if self._handle_backrest_button(bid):
            return True
        if self._handle_home_running_button(bid):
            return True
        if self._handle_sshc_button(bid):
            return True
        if self._handle_ssh_button(bid):
            return True
        if self._handle_engine_button(bid):
            return True
        handlers = {
            "btn-restic-restore": self._restic_browse_selected,
            "btn-restic-dests": self._restic_destinations_selected,
            "btn-restic-markers": lambda: self._job_markers_selected("restic"),
            "btn-copy-files": lambda: self.require_dep_ids(["rclone"], "Copy Files") and self._open_copy_dialog(),
            "btn-remote-find-backups": self._find_backups_on_selected_remote,
            "btn-remote-crypt": self._crypt_selected_remote,
            "btn-remote-browse": self._browse_selected_remote,
            "btn-disc-scan": self._discovery_scan_clicked,
            "btn-disc-import": self._discovery_import_selected,
            "btn-disc-cancel": self._discovery_cancel,
            "btn-disc-browse": self._discovery_browse,
            "btn-cz-add-loc": self._cz_add_location,
            "btn-cz-del-loc": self._cz_remove_location,
            "btn-cz-rescan": self.refresh_clonezilla,
            "btn-cz-launch": self._cz_launch_selected,
            "btn-zsnap-create": self._zsnap_create,
            "btn-zsnap-rollback": self._zsnap_rollback,
            "btn-zsnap-clone": self._zsnap_clone,
            "btn-zsnap-send": lambda: self._snap_send("zfs"),
            "btn-zsnap-destroy": self._zsnap_destroy,
            "btn-zsnap-refresh": self.refresh_zfs_snapshots,
            "btn-bsnap-create": self._bsnap_create,
            "btn-bsnap-copy": self._bsnap_copy,
            "btn-bsnap-send": lambda: self._snap_send("btrfs"),
            "btn-bsnap-destroy": self._bsnap_destroy,
            "btn-bsnap-refresh": lambda: (self._prime_sudo(), self.refresh_btrfs_snapshots()),
            "btn-zsched-add": lambda: self._sched_add("zfs"),
            "btn-zsched-run": lambda: self._sched_run("zfs"),
            "btn-zsched-edit": lambda: self._sched_edit("zfs"),
            "btn-zsched-prune": lambda: self._sched_prune("zfs"),
            "btn-zsched-del": lambda: self._sched_remove("zfs"),
            "btn-bsched-add": lambda: self._sched_add("btrfs"),
            "btn-bsched-run": lambda: self._sched_run("btrfs"),
            "btn-bsched-edit": lambda: self._sched_edit("btrfs"),
            "btn-bsched-prune": lambda: self._sched_prune("btrfs"),
            "btn-bsched-del": lambda: self._sched_remove("btrfs"),
        }
        fn = handlers.get(bid)
        if not fn:
            return False
        fn()
        return True

