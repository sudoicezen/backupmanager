    # ----- 🧩 your own plugins: approve a file once (its exact SHA-256), then its actions are here -----
    def _lp_menu(self) -> None:
        items = []
        for p in local_plugin_files():
            st, why = local_plugin_status(self.state, p)
            meta = plugin_meta(p.read_text(errors="replace")) if st != "refused" else {}
            title = meta.get("title") or p.stem
            mark = {"loaded": "✅", "approved": "✅", "new": "🆕", "changed": "⚠️", "refused": "⛔",
                    "outdated": "⬆️"}.get(st, "❔")
            if st == "outdated":
                items.append((f"⬆️ Update the official plugin {title} ({p.name}) to this version's",
                              lambda pid=p.stem: self._lp_install_official(pid)))
                continue
            items.append((f"{mark} {escape_markup(str(title))} ({p.name})" + (f" — {why}" if why else ""),
                          lambda p=p: self._lp_open(p)))
        for pid, info in OFFICIAL_PLUGINS.items():
            if not (LOCAL_PLUGINS_DIR / f"{pid}.py").exists():
                items.append((f"⬇️ Install the official plugin: {info['title']} — {info['about']}",
                              lambda pid=pid: self._lp_install_official(pid)))
        items.append(("📖 How to write your own (PLUGINS.md — point your LLM at it too)", self._lp_howto))
        items.append((f"📂 Where they go: {LOCAL_PLUGINS_DIR}", lambda: self._show_text(
            "🧩 Your plugins folder", f"Put a plugin's .py file in:\n\n  {LOCAL_PLUGINS_DIR}\n\nThen open 🧩 Your Own "
            "Plugins again and approve it. It loads only after that — and again only after you approve it when it "
            "changes.")))
        self._menu_fns("🧩 Your own plugins", items)

    def _lp_howto(self) -> None:
        doc = next((p for p in (Path(os.path.abspath(sys.argv[0] or __file__)).parent / "PLUGINS.md",
                                Path(os.path.abspath(__file__)).parent / "PLUGINS.md") if p.is_file()), None)
        self._show_text("📖 Writing a plugin", doc.read_text() if doc else
                        f"PLUGINS.md is in the project: https://github.com/{UPDATE_REPO}/blob/{UPDATE_BRANCH}/PLUGINS.md")

    def _lp_open(self, p: Path) -> None:
        st, why = local_plugin_status(self.state, p)
        if st == "loaded":
            mod = LOCAL_PLUGINS[p.name]
            acts = plugin_call(mod, "actions", self, default=[]) or []
            items = [(label, fn) for label, fn in acts if callable(fn)]
            items.append(("🚫 Stop trusting it (it won't load next time)", lambda: self._lp_untrust(p)))
            self._menu_fns(f"🧩 {mod.PLUGIN.get('title', p.stem)}", items)
            return
        if st == "approved":
            ok, why = load_local_plugin(self.state, p)
            if ok:
                self._lp_open(p)
            else:
                self._result(f"🧩 {p.name}", False, why)
            return
        if st == "refused":
            self._result(f"🧩 {p.name}", False, f"It isn't loaded: it {why}.")
            return
        data = p.read_bytes()                      # (one read: what's shown is what's approved)
        text, sha = data.decode("utf-8", "replace"), _sha256_bytes(data)
        meta = plugin_meta(text)
        if meta.get("error"):
            self._result(f"🧩 {p.name}", False, f"It can't be used: {meta['error']}.")
            return
        def approve() -> None:
            self.state.setdefault("local_plugins", {})[p.name] = sha
            self.state["plugins_distrusted"] = [x for x in self.state.get("plugins_distrusted") or [] if x != p.name]
            save_state(self.state)
            log_activity("Plugin", f"approved {p} (sha256 {sha[:16]}…)")
            ok, why2 = load_local_plugin(self.state, p)
            if ok:
                self._lp_open(p)
            else:
                self._result(f"🧩 {p.name}", False, why2)
        # (all of it shown, as plain text — nothing in it can style itself out of sight; then the question)
        self._confirm(f"🧩 Trust this plugin? — {escape_markup(str(meta.get('title', p.stem)))}",
                      ("⚠️ IT CHANGED since you approved it. " if st == "changed" else "") +
                      escape_markup(str(meta.get("about", ""))) +
                      f"\n\nFile: {escape_markup(str(p))} ({len(text.splitlines())} lines — the whole file was shown "
                      f"before this)\nSHA-256: {sha}\n\nA plugin is a program: it runs inside this app with YOUR "
                      "rights (your files, your backups' passwords, sudo when you give it). Approve only a file you "
                      "wrote, read, or got from someone you trust. It's approved as it is now — if it changes, you're "
                      "asked again.", "Trust & Load", approve, "error",
                      footer="It can be untrusted again later (🧩 Your Own Plugins › the plugin › Stop trusting it).")
        self._show_text(f"🧩 {p.name} — the whole file (read it, then close this)", text)

    def _lp_untrust(self, p: Path) -> None:
        (self.state.get("local_plugins") or {}).pop(p.name, None)
        d = self.state.setdefault("plugins_distrusted", [])   # (an official one too: it isn't loaded again)
        if p.name not in d:
            d.append(p.name)
        save_state(self.state)
        LOCAL_PLUGINS.pop(p.name, None)
        log_activity("Plugin", f"stopped trusting {p}")
        self.set_status(f"🧩 {p.name}: not trusted any more (its actions are gone; the file is still there).")

    def _lp_install_official(self, pid: str) -> None:
        ok, msg = install_official_plugin(pid)
        if not ok:
            self._result(f"🧩 {OFFICIAL_PLUGINS[pid]['title']}", False, msg)
            return
        p = Path(msg)
        LOCAL_PLUGINS.pop(p.name, None)   # (an update: the new file is loaded next time the app starts)
        self.state["plugins_distrusted"] = [x for x in self.state.get("plugins_distrusted") or [] if x != p.name]
        (self.state.get("local_plugins") or {}).pop(p.name, None)
        save_state(self.state)
        ok, why = load_local_plugin(self.state, p)
        if not ok:
            self._result(f"🧩 {OFFICIAL_PLUGINS[pid]['title']}", False, why)
            return
        log_activity("Plugin", f"installed the official plugin {pid} ({p})")
        self._lp_open(p)
