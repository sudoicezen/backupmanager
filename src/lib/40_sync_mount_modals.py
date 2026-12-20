class SyncJobModal(EscModal):   # → dict | None
    """Add / edit a sync job: pick local or an rclone remote for each side, then type the path in it."""

    TRIGGER_HINTS = {
        "manual": "Runs only when you press ▶ Sync Selected Now (or run its script yourself).",
        "realtime": "A systemd user service syncs whenever the watched side(s) change, a few seconds after "
                    "changes settle, and once at start-up.",
        "cron-user": "Runs on the schedule below, as you, from a systemd timer: a run missed while the computer was "
                     "off happens soon after it starts again. It runs only while you're logged in unless lingering "
                     "is on (on a server: sudo loginctl enable-linger $USER). (A sync saved before 2026.12.10.229 "
                     "keeps running from your crontab until you move it: 🩺 Setup Doctor.)",
        "cron-root": "Runs on the schedule below as root, from a systemd timer — only for folders your user "
                     "can't read. Files it creates locally are owned by root. Its script is installed to "
                     "/usr/local/lib/backupmanager. You'll be asked for your sudo password.",
    }

    def __init__(self, existing: dict | None = None, remotes: list[dict] | None = None,
                 prefill: dict | None = None, validate=None):
        super().__init__()
        self.existing = existing
        self.remotes = remotes if remotes is not None else get_rclone_remotes_detailed()
        self.prefill = prefill or {}
        self.validate = validate
        src = {**self.prefill, **(existing or {})}
        self.draft = {"pre_steps": [dict(x) for x in src.get("pre_steps") or []],
                      "pre_strict": bool(src.get("pre_strict"))}
        self.adv = {k: src[k] for k in (*ADV_SYNC, "max_delete", "keep_extra") if k in src}     # (⚙️ Advanced…)
        # rclone jobs are added on the rclone page and rsync jobs on the rsync page: each only offers its own options
        self.tool = "rsync" if src.get("tool") == "rsync" else "rclone"

    def _kind_options(self, current: str) -> list[tuple[str, str]]:
        if self.tool == "rsync":
            opts = [("💻 Local folder", LOCAL_SOURCE), ("🖧 SSH host — user@host:/path", SSH_KIND)]
        else:
            opts = [("💻 Local folder", LOCAL_SOURCE)] + [
                (f"☁️ {r['name']}  ({r['type']})", r["name"]) for r in self.remotes]
        if current and current not in [v for _, v in opts]:
            opts.append((f"⚠️ {current}  (not in your rclone config)", current))
        return opts

    @staticmethod
    def _split(loc: str) -> tuple[str, str]:
        if not loc:
            return LOCAL_SOURCE, ""
        if is_ssh_location(loc):
            return SSH_KIND, loc
        if is_rclone_remote(loc):
            return split_remote_spec(loc)
        return LOCAL_SOURCE, loc

    def _side(self, key: str, title: str, loc: str) -> ComposeResult:
        kind, path = self._split(loc)
        self.__dict__.setdefault("_kind_was", {})[key] = kind
        yield Label(f"[bold]{title}[/bold]")
        with Horizontal(classes="form-row"):
            yield Select(self._kind_options(kind), value=kind, allow_blank=False, id=f"s-{key}-kind",
                         classes="sync-kind")
            yield Input(value=path, id=f"s-{key}-path", classes="sync-path")
            yield Button("📂 Browse…", id=f"s-{key}-browse", classes="sync-browse")
        yield Label("", id=f"s-{key}-hint", classes="hint")

    def compose(self) -> ComposeResult:
        s = {**self.prefill, **(self.existing or {})}
        dests = sync_dests(s)
        mode = s.get("mode", "oneway") if s.get("mode") in ("oneway", "bisync", "copy") else "oneway"
        trigger = s.get("trigger", "manual") if s.get("trigger") in dict(SYNC_TRIGGERS) else "manual"
        sched = s.get("schedule", "0 * * * *")
        sched_values = [v for _, v in SYNC_SCHEDULES]
        with Container(id="modal-box-wide"):
            what = "rsync Job" if self.tool == "rsync" else "rclone Sync Job"
            yield Label(f"Edit {what}: {s.get('label') or s.get('id')}" if self.existing else f"Add {what}",
                        classes="modal-title")
            with Horizontal(classes="form-row"):
                with Vertical(classes="form-col"):
                    yield Label("Name (optional):")
                    yield Input(value=s.get("label", ""), placeholder="e.g. Photos to NAS", id="s-label")
                modes = [m for m in SYNC_MODES if not (self.tool == "rsync" and m[1] == "bisync")]
                if self.tool == "rsync" and mode == "bisync":
                    mode = "oneway"
                with Vertical(classes="form-col"):
                    yield Label("Mode:")
                    yield Select(modes, value=mode, allow_blank=False, id="s-mode")
                with Vertical(classes="form-col hidden"):   # fixed by the page the job is added on
                    yield Label("Tool:")
                    yield Select([x for x in SYNC_TOOLS if x[1] == self.tool], value=self.tool,
                                 allow_blank=False, id="s-tool")
            yield from self._side("src", "Path 1 — from (source)", s.get("source", ""))
            yield from self._side("dst", "Path 2 — to (destination)", dests[0] if dests else "")
            yield Label("Also send Path 1 to (optional, one-way/copy only — full locations, comma-separated):")
            # (separated by commas — or by ; when one of them has a comma in its name)
            self._extra_text = "; ".join(dests[1:]) + ";" if any("," in d for d in dests[1:]) else ", ".join(dests[1:])
            yield Input(value=self._extra_text, id="s-extra",
                        placeholder="e.g. /mnt/usb/photos, me@nas:/backup/photos" if self.tool == "rsync"
                        else "e.g. gdrive:Backups/Photos, /mnt/usb/photos")
            yield Label("[bold]Skip these[/bold] — one per line: a name (node_modules), a path from the top of Path 1 "
                        "(/Videos/raw) or a pattern (*.iso); '# …' after it is a note. Skipped files are left "
                        "alone on both sides: never copied, never deleted. Network / cloud drives mounted inside "
                        "are always left out, and so are temporary files: *.tmp, *.part, *.partial, *.crdownload, names ending in ~, Office and "
                        "editor locks.", classes="hint")
            skip = TextArea("\n".join(s.get("skip") or []), id="s-skip")
            skip.styles.height = 6
            yield skip
            with Horizontal(classes="toolbar"):
                yield Button("🔍 Suggest What to Skip", id="s-skip-suggest")
            yield Label("\n[bold]When should it run?[/bold]")
            # SYNC_TRIGGERS is (id, label); a Select wants (label, value).
            yield Select([(label, tid) for tid, label in SYNC_TRIGGERS], value=trigger, allow_blank=False,
                         id="s-trigger")
            with Horizontal(classes="form-row", id="s-watch-row"):
                yield Label("Watch for changes in:", classes="inline-chk")
                yield Select(self._watch_options(mode), value=sync_watch_sides({**s, "mode": mode}),
                             allow_blank=False, id="s-watch")
            with Horizontal(classes="form-row", id="s-timing-row"):
                for key, label, ph in (
                        ("settle_seconds", "Wait after the last change", "settle"),
                        ("max_wait_seconds", "Sync anyway after (busy folder)", "maxwait"),
                        ("bisync_poll_seconds", "Check remote sides every", "poll")):
                    g = int(self._app_state().get(key, SYNC_TIMING_DEFAULTS[key]))
                    with Vertical(classes="form-col"):
                        yield Label(f"{label}:")
                        yield Input(value=fmt_duration(int(s[key])) if s.get(key) not in (None, "") else "",
                                    placeholder=f"default {fmt_duration(g)} (e.g. 10s, 2m, 1h)", id=f"s-{ph}")
            with Horizontal(classes="form-row", id="s-sched-row"):
                yield Select(SYNC_SCHEDULES + [("✏️ Custom cron schedule…", CUSTOM_CHOICE)],
                             value=sched if sched in sched_values else CUSTOM_CHOICE, allow_blank=False,
                             id="s-sched")
                yield Input(value=sched, placeholder="min hour day month weekday, e.g. 30 1 * * *", id="s-cron")
            yield Label("", id="s-trigger-hint", classes="hint")
            rs_hidden = " hidden" if self.tool == "rsync" else ""
            yield Checkbox("Two-way: compare files by checksum (slow)", value=bool(s.get("download_hash")),
                           id="s-dlhash", classes=rs_hidden.strip())
            yield Label("Downloads remote files to hash them, so it uses data on every run. Only needed for "
                        "remotes like Seafile that can't report modification times, where an edit that keeps "
                        "the file size would otherwise never be noticed.", classes="check-hint" + rs_hidden)
            with Horizontal(classes="form-row"):
                yield Label("Speed limit (MB/s, empty = none):")
                yield Input(value=str(s.get("bwlimit") or ""), placeholder="e.g. 20 — leaves room on a slow uplink",
                            id="s-bwlimit")
            with Horizontal(classes="form-row"):
                yield Label("Keep what it deletes or replaces:")
                kd = sync_keep_days(s)
                # (the list reports its first value as the form opens: only a change is your choice — or a saved one)
                self._keepdays_was, self._keepdays_chosen = str(kd), "keep_deleted_days" in s
                yield Select([("for 7 days", "7"), ("for 14 days", "14"), ("for 30 days", "30"), ("no — delete it", "0")]
                             + ([(f"for {kd} days", str(kd))] if kd not in (0, 7, 14, 30) else []),
                             value=str(kd), allow_blank=False, id="s-keepdays")
            yield Label("Moved into a dated folder (.backupmanager-kept — every sync leaves it alone; one-way / copy: "
                        "inside Path 2, two-way: beside each side): a source emptied by mistake or files encrypted by "
                        "ransomware can't take the other side's copies with them. Cleared after that many days, the oldest earlier when that "
                        "disk is getting full. On cloud storage they count towards what you pay for: a file replaced every day for "
                        "14 days is there 14 times.", classes="check-hint")
            yield Checkbox("📸 Sync from a snapshot (ZFS)", value=bool(s.get("snap_view")), id="s-snapview")
            yield Label("Root's schedule, one-way or copy, from a folder on ZFS: every file from one moment (the "
                        "snapshot is removed afterwards). If one can't be taken, the live files are synced and the "
                        "alert says why. To pause an app while it's taken: 🗄️ Pre-sync Steps below › ⏸ Pause "
                        "containers while it runs.", classes="check-hint")
            yield Label("Before each sync (database dumps…) — one-way / copy jobs that run by hand or at most "
                        f"every {SYNC_PRESTEP_MIN_HOURS} hours:")
            with Horizontal(classes="toolbar"):
                yield Button("🗄️ Pre-sync Steps / Detect Databases…", variant="primary", id="s-presteps")
                yield Label(presteps_summary(self.draft["pre_steps"], self.draft["pre_strict"]).replace(
                    "backup", "sync"), id="s-presteps-status", classes="inline-chk")
            af = alert_fields(_NOTIFY_STATE, s)
            yield Label(af[0]["label"])
            yield Select(af[0]["options"], value=af[0]["value"], allow_blank=False, id="s-alert")
            yield Checkbox("Also send to email / ntfy / other services", value=af[1]["value"], id="s-alert-extras")
            yield Label(af[2]["label"])
            yield Select(af[2]["options"], value=af[2]["value"], allow_blank=False, id="s-alert-repeat")
            yield Label("The ones set up on the Notifications page.", classes="check-hint")
            yield Label("\n[bold]How careful it is[/bold]")
            with Horizontal(classes="toolbar"):
                yield Button("⚙️ Advanced…", id="s-advanced")
                yield Label(adv_summary({**self.adv, "mode": mode, "tool": self.tool}, "sync", self._app_state()), id="s-adv-status", classes="inline-chk")
            yield Checkbox("Create the .sync safety markers now", value=True, id="s-marker")
            yield Label("Puts a .sync file in Path 1 and Path 2. A job only runs when BOTH sides have one — "
                        "this protects against syncing an unmounted drive or the wrong folder.", classes="check-hint")
            with Horizontal(classes="modal-buttons"):
                yield Button("Save Sync Job", variant="primary", id="save")
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        for key in ("src", "dst"):
            self._update_side_hint(key)
        self._update_trigger_ui()

    def _kind(self, key: str) -> str:
        v = self.query_one(f"#s-{key}-kind", Select).value
        return LOCAL_SOURCE if sel_empty(v) else str(v)

    def _update_side_hint(self, key: str) -> None:
        kind = self._kind(key)
        inp = self.query_one(f"#s-{key}-path", Input)
        hint = self.query_one(f"#s-{key}-hint", Label)
        if kind == LOCAL_SOURCE:
            inp.placeholder = "Full path, e.g. /home/you/Photos"
            hint.update("Type the full folder path on this computer (or Browse).")
        elif kind == SSH_KIND:
            inp.placeholder = "user@host:/full/path, e.g. me@nas.local:/srv/backup/photos"
            hint.update("rsync over SSH — needs an SSH key for that host (Remote & Security → SSH → Keys), since jobs run "
                        "unattended. Root-scheduled jobs use root's keys.")
        else:
            inp.placeholder = f"Path inside {kind}, e.g. Backups/Photos (blank = the whole remote)"
            hint.update(f"Type the folder inside [bold]{kind}[/bold] → {self._location(key) or kind}")

    def _location(self, key: str) -> str:
        kind = self._kind(key)
        raw = self.query_one(f"#s-{key}-path", Input).value.strip()
        if kind == SSH_KIND:
            return raw
        if kind == LOCAL_SOURCE:
            if is_remote_location(raw):
                return raw
            return os.path.expanduser(raw) if raw else ""
        if is_rclone_remote(raw):  # a full remote:path was pasted in
            return raw
        return kind + remote_path(raw)

    def _app_state(self) -> dict:
        return getattr(self.app, "state", None) or {}

    def _timing_value(self, key: str) -> int:
        """The value typed in the editor, else the global default."""
        ids = {"settle_seconds": "s-settle", "max_wait_seconds": "s-maxwait", "bisync_poll_seconds": "s-poll"}
        try:
            v = parse_duration(self.query_one(f"#{ids[key]}", Input).value)
        except Exception:
            v = None
        return v if v is not None else int(self._app_state().get(key, SYNC_TIMING_DEFAULTS[key]))

    @staticmethod
    def _watch_options(mode: str) -> list[tuple[str, str]]:
        if mode != "bisync":
            return [("Path 1 (the source) — one-way and copy jobs only send Path 1's changes", "path1")]
        return [("Both paths — recommended for two-way sync", "both"),
                ("Path 1 only", "path1"), ("Path 2 only", "path2")]

    def _watch_desc(self) -> str:
        """How each watched side is watched: local folders instantly, remotes on an interval."""
        wv = self.query_one("#s-watch", Select).value
        sides = "path1" if sel_empty(wv) else str(wv)
        poll = self._timing_value("bisync_poll_seconds")
        parts = []
        for key, label, want in (("src", "Path 1", sides != "path2"), ("dst", "Path 2", sides != "path1")):
            if not want:
                continue
            if self._kind(key) == LOCAL_SOURCE:
                parts.append(f"{label}: changes noticed instantly, synced {fmt_duration(self._timing_value('settle_seconds'))}"
                             f" after the last one (at most {fmt_duration(self._timing_value('max_wait_seconds'))} "
                             "while it keeps changing)")
            elif poll > 0:
                parts.append(f"{label}: a remote, checked every {fmt_duration(poll)}")
            else:
                parts.append(f"{label}: a remote — [red]never checked (remote check interval is 0)[/red]")
        return "\n".join(parts)

    def _update_trigger_ui(self) -> None:
        tv = self.query_one("#s-trigger", Select).value
        trig = "manual" if sel_empty(tv) else str(tv)
        row = self.query_one("#s-sched-row")
        if trig.startswith("cron-"):
            row.remove_class("hidden")
        else:
            row.add_class("hidden")
        custom = self.query_one("#s-sched", Select).value == CUSTOM_CHOICE
        cron_in = self.query_one("#s-cron", Input)
        if custom:
            cron_in.remove_class("hidden")
        else:
            cron_in.add_class("hidden")
        hint = self.TRIGGER_HINTS.get(trig, "")
        for rid in ("#s-watch-row", "#s-timing-row"):
            row = self.query_one(rid)
            if trig == "realtime":
                row.remove_class("hidden")
            else:
                row.add_class("hidden")
        if trig == "realtime":
            hint = f"{hint}\n{self._watch_desc()}"
        self.query_one("#s-trigger-hint", Label).update(hint)

    def on_select_changed(self, event: Select.Changed) -> None:
        event.stop()
        sid = event.select.id or ""
        if sid in ("s-src-kind", "s-dst-kind"):
            key = sid.split("-")[1]
            inp = self.query_one(f"#s-{key}-path", Input)
            # (only when YOU change it from this computer to a remote: the list also reports its first value as the form opens, and a
            # server's /srv/photos was wiped then — saving would have synced with the whole remote)
            kind, was = self._kind(key), self._kind_was.get(key)
            self._kind_was[key] = kind
            if was == LOCAL_SOURCE and kind != was and inp.value.startswith(("/", "~")):
                inp.value = ""
            self._update_side_hint(key)
            self._update_trigger_ui()
        elif sid == "s-mode":
            sel = self.query_one("#s-watch", Select)
            mode = str(event.value)
            cur = sel.value
            opts = self._watch_options(mode)
            with self.prevent(Select.Changed):
                sel.set_options(opts)
                sel.value = cur if cur in [v for _, v in opts] else opts[0][1]
                # (how long kept copies stay: that mode's own default — two-way 30 days, others 14 — unless you chose)
                if not getattr(self, "_keepdays_chosen", False):
                    with contextlib.suppress(Exception):   # (7 / 14 / 30 / off are always among the choices)
                        self._keepdays_was = str(sync_keep_days({"mode": mode}))
                        self.query_one("#s-keepdays", Select).value = self._keepdays_was
            self._update_trigger_ui()
        elif sid == "s-keepdays":
            if str(event.value) != getattr(self, "_keepdays_was", None):
                self._keepdays_was, self._keepdays_chosen = str(event.value), True
        elif sid == "s-tool":
            if str(event.value) == "rsync":
                mode_sel = self.query_one("#s-mode", Select)
                if mode_sel.value == "bisync":
                    mode_sel.value = "oneway"  # rsync has no two-way mode
                    self.app.notify("rsync can't do two-way sync — Mode switched to One-Way (mirror).", timeout=6)
                for key in ("src", "dst"):
                    if self._kind(key) not in (LOCAL_SOURCE, SSH_KIND):
                        self.query_one(f"#s-{key}-kind", Select).value = LOCAL_SOURCE
            for key in ("src", "dst"):
                self._update_side_hint(key)
        elif sid in ("s-trigger", "s-sched", "s-watch"):
            if sid == "s-sched" and not sel_empty(event.value) and event.value != CUSTOM_CHOICE:
                self.query_one("#s-cron", Input).value = str(event.value)
            self._update_trigger_ui()

    def _skip_lines(self) -> list[str]:
        return [ln.rstrip() for ln in self.query_one("#s-skip", TextArea).text.splitlines() if ln.strip()]

    def _suggest_skips(self, quiet: bool = False) -> None:
        """Add what to leave out (with the reasons) to the list — never removes a line you wrote."""
        src, dst = self._location("src"), self._location("dst")
        if not src:
            return
        have = self._skip_lines()
        keys = {ln.split("#", 1)[0].strip() for ln in have}
        try:
            new = [ln for ln in suggest_skips(self._app_state(), {"id": (self.existing or {}).get("id"),
                                                                  "source": src, "dest": dst})
                   if ln.split("#", 1)[0].strip() not in keys]
        except Exception:  # noqa: BLE001
            new = []
        if new:
            self._skip_auto_lines = getattr(self, "_skip_auto_lines", set()) | set(new)
            self.query_one("#s-skip", TextArea).text = "\n".join(have + new)
        elif not quiet:
            self.app.notify("Nothing to suggest: no mounted drives, other sync jobs' folders, caches or trash "
                            "inside the job's folders.", timeout=8)

    def on_input_changed(self, event: Input.Changed) -> None:
        event.stop()
        if event.input.id in ("s-src-path", "s-dst-path"):
            self._update_side_hint(event.input.id.split("-")[1])
            if self.existing is None:
                # a new job: the suggestions follow the folders you pick — only the lines it added itself are
                # swapped (anything you typed, or a suggestion you changed, stays)
                area = self.query_one("#s-skip", TextArea)
                auto = getattr(self, "_skip_auto_lines", set())
                area.text = "\n".join(ln for ln in self._skip_lines() if ln not in auto)
                self._skip_auto_lines = set()
                self._suggest_skips(quiet=True)
        elif event.input.id in ("s-settle", "s-maxwait", "s-poll"):
            self._update_trigger_ui()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        bid = event.button.id or ""
        if bid == "cancel":
            self.dismiss(None)
            return
        if bid == "s-skip-suggest":
            self._suggest_skips()
            return
        if bid == "s-advanced":
            mv = self.query_one("#s-mode", Select).value
            now = {**self.adv, "mode": "oneway" if sel_empty(mv) else str(mv), "tool": self.tool}
            if self.tool == "rsync" and not self.existing and "keep_extra" not in self.adv:
                ev = self.query_one("#s-extra", Input).value
                now["keep_extra"] = keeps_extra([self._location("src"), self._location("dst")] + [x.strip() for x in ev.split(",") if x.strip()])

            def chosen(v: dict | None) -> None:
                if v is not None:
                    vals = adv_from(v)
                    # (r2-modals-3: worked out from the folders as they were when ⚙️ was opened — maybe still empty: only kept when you
                    # changed it; else saving works it out from the folders you then fill in)
                    if "keep_extra" not in self.adv and "keep_extra" in now and vals.get("keep_extra") == bool(now["keep_extra"]):
                        vals.pop("keep_extra", None)
                    self.adv.update(vals)
                    self.query_one("#s-adv-status", Label).update(adv_summary({**now, **self.adv}, "sync", self._app_state()))
            self.app.push_screen(FormModal("⚙️ Advanced — how careful this sync is", adv_fields(now, "sync", self._app_state()), "Use These", "primary",
                                           adv_problem), chosen)
            return
        if bid == "s-presteps":
            mv, tv = self.query_one("#s-mode", Select).value, self.query_one("#s-trigger", Select).value
            sv = self.query_one("#s-sched", Select).value
            src = self._location("src")
            probe = {"mode": str(mv), "trigger": "manual" if sel_empty(tv) else str(tv), "source": src,
                     "schedule": self.query_one("#s-cron", Input).value.strip() if sv == CUSTOM_CHOICE else str(sv)}
            why = sync_presteps_problem(probe)
            if why and not self.draft["pre_steps"]:
                self.app.notify(why, severity="error", timeout=12)
                return
            if why:
                self.app.notify(why + " Remove the steps, or change the job's settings.", severity="warning",
                                timeout=12)
            work = {"id": (self.existing or {}).get("id") or "new-sync",
                    "name": self.query_one("#s-label", Input).value.strip() or "sync", "trigger": probe["trigger"],
                    "sources": [src] if src and not is_remote_location(src) else [], **self.draft}

            def changed() -> None:
                self.draft = {"pre_steps": work["pre_steps"], "pre_strict": bool(work.get("pre_strict"))}
                self.query_one("#s-presteps-status", Label).update(
                    presteps_summary(self.draft["pre_steps"], self.draft["pre_strict"]).replace("backup", "sync"))

            self.app._presteps_dialog("sync", work, changed)  # type: ignore[attr-defined]
            return
        if bid in ("s-src-browse", "s-dst-browse"):
            key = bid.split("-")[1]
            kind = self._kind(key)
            if kind == SSH_KIND:
                self.app.notify("Type the path on the SSH host as user@host:/path.", severity="warning")
                return
            inp = self.query_one(f"#s-{key}-path", Input)
            start = inp.value.strip()
            if kind == LOCAL_SOURCE and not start:
                start = str(HOME)

            def chosen(path: str | None) -> None:
                if path is not None:
                    inp.value = path

            self.app.push_screen(FolderBrowserModal(kind, "Local disk" if kind == LOCAL_SOURCE else kind, start,
                                                    title=f"📂 Choose {'Path 1' if key == 'src' else 'Path 2'}",
                                                    show_files=True),
                                 chosen)
            return
        if bid != "save":
            return

        src, dst = self._location("src"), self._location("dst")
        tool = str(self.query_one("#s-tool", Select).value)
        for name, loc, key in (("Path 1", src, "src"), ("Path 2", dst, "dst")):
            if self._kind(key) == SSH_KIND and not is_ssh_location(loc):
                self.app.notify(f"{name}: write the SSH location as user@host:/full/path.", severity="error")
                return
            if not loc or (not is_remote_location(loc) and not os.path.isabs(loc)):
                self.app.notify(f"{name}: type a full local path (starting with /) or pick a remote.", severity="error")
                return
        ev = self.query_one("#s-extra", Input).value
        extra = [x.strip() for x in ev.split(";" if ";" in ev else ",") if x.strip()]
        if self.existing and ev == self._extra_text:      # (not touched: as it is, also with a ; or , in a folder's name)
            extra = list(sync_dests(self.existing))[1:]
        extra = [x if is_remote_location(x) else os.path.expanduser(x) for x in extra]
        if any(not is_remote_location(x) and not os.path.isabs(x) for x in extra):
            self.app.notify("Extra destinations must be full paths (/…), remote:path or user@host:/path.", severity="error")
            return
        mode = str(self.query_one("#s-mode", Select).value)
        locs = [src, dst] + extra
        if tool == "rsync":
            if mode == "bisync":
                self.app.notify("rsync can't do two-way sync — choose One-Way (mirror) or Copy, or use rclone.",
                                severity="error", timeout=10)
                return
            if any(is_rclone_remote(x) for x in locs):
                self.app.notify("rsync works with local folders and SSH hosts (user@host:/path), not rclone remotes "
                                "— add this job on the Rclone: Real-Time Sync & Jobs page instead.", severity="error", timeout=10)
                return
            if is_ssh_location(src) and any(is_ssh_location(x) for x in [dst] + extra):
                self.app.notify("rsync can't copy from one SSH host straight to another — one side must be this "
                                "computer.", severity="error", timeout=10)
                return
        elif any(is_ssh_location(x) for x in locs):
            self.app.notify("user@host:/path locations are for rsync jobs (Rsync: Sync & Copy Jobs page) — or set up "
                            "an SFTP remote in rclone and pick it here.", severity="error", timeout=10)
            return
        if mode == "bisync" and extra:
            self.app.notify("Two-way sync works between exactly two places — remove the extra destinations "
                            "or use one-way / copy.", severity="error")
            return
        tv = self.query_one("#s-trigger", Select).value
        trigger = "manual" if sel_empty(tv) else str(tv)
        wv = self.query_one("#s-watch", Select).value
        watch = "path1" if sel_empty(wv) else str(wv)
        timing: dict = {}
        for key, iid, label in (("settle_seconds", "s-settle", "Wait after the last change"),
                                ("max_wait_seconds", "s-maxwait", "Sync anyway after"),
                                ("bisync_poll_seconds", "s-poll", "Check remote sides every")):
            raw = self.query_one(f"#{iid}", Input).value.strip()
            if not raw:
                timing[key] = ""  # use the global setting
                continue
            val = parse_duration(raw)
            if val is None:
                self.app.notify(f"{label}: '{raw}' isn't a duration — use e.g. 45, 45s, 2m or 1h.", severity="error")
                return
            timing[key] = val
        if trigger == "realtime":
            settle, maxw = self._timing_value("settle_seconds"), self._timing_value("max_wait_seconds")
            if settle < 1:
                self.app.notify("Wait after the last change must be at least 1 second.", severity="error")
                return
            if maxw < settle:
                self.app.notify("'Sync anyway after' must be at least as long as the wait after the last change.",
                                severity="error")
                return
            problem = realtime_watch_problem({"source": src, "dests": [dst] + extra, "dest": ",".join([dst] + extra),
                                              "mode": mode,
                                              "watch": watch}, self._timing_value("bisync_poll_seconds"))
            if not problem and tool == "rsync" and is_ssh_location(src):
                problem = ("Real-time rsync watches Path 1 for changes, so Path 1 must be on this computer — "
                           "use a schedule for pulling from an SSH host.")
            if problem:
                self.app.notify(problem, severity="error", timeout=12)
                return
        sv = self.query_one("#s-sched", Select).value
        schedule = self.query_one("#s-cron", Input).value.strip() if sv == CUSTOM_CHOICE else str(sv)
        if trigger.startswith("cron-") and not valid_cron_expr(schedule):
            self.app.notify(f"'{schedule}' isn't a valid cron schedule (5 fields: min hour day month weekday, "
                            "or @hourly / @daily / @weekly).", severity="error")
            return
        skip = self._skip_lines()
        why = skip_problem(skip)
        if why:
            self.app.notify(why, severity="error", timeout=12)
            return
        if self.existing and mode == "oneway":
            gone = [x for x in skip_patterns(self.existing, self.tool) if x not in skip_patterns({"skip": skip}, self.tool)]
            if gone:
                self.app.notify("No longer skipped: " + ", ".join(g for g in gone if not g.endswith("/**"))[:200] +
                                ". A mirror makes Path 2 match Path 1 — copies of those on Path 2 that aren't in Path 1 "
                                "will be deleted at its next run.", severity="warning", timeout=20)
        bw_raw = self.query_one("#s-bwlimit", Input).value.strip().replace(",", ".")
        try:
            bw = round(float(bw_raw), 1) if bw_raw else 0
        except ValueError:
            bw = -1
        import math
        if not math.isfinite(bw) or bw < 0 or bw > 100000 or 0 < bw < 0.1:
            self.app.notify("Speed limit: a number of MB/s from 0.1 up (like 20), or empty for none.", severity="error")
            return
        bw = int(bw) if bw == int(bw) else bw
        res = {
            "skip": skip,
            "label": self.query_one("#s-label", Input).value.strip(),
            "alert": str(self.query_one("#s-alert", Select).value),
            "alert_extras": self.query_one("#s-alert-extras", Checkbox).value,
            "alert_repeat": str(self.query_one("#s-alert-repeat", Select).value),
            "source": src if src == "/" or src.endswith(":/") else src.rstrip("/"),      # (nas:/ is the server's top, nas: your home there)
            # (the list is what counts — '~/Photos, 2024' is one place; "dest" is the same joined, for showing)
            "dests": [dst] + extra,
            "dest": ",".join([dst] + extra),
            "mode": mode,
            "tool": tool,
            "trigger": trigger,
            "schedule": schedule,
            "create_marker": self.query_one("#s-marker", Checkbox).value,
            "download_hash": mode == "bisync" and self.query_one("#s-dlhash", Checkbox).value,
            "snap_view": self.query_one("#s-snapview", Checkbox).value,
            "bwlimit": bw,
            "keep_deleted_days": int(str(self.query_one("#s-keepdays", Select).value or SYNC_KEEP_DAYS_DEFAULT)),
            "watch": watch if mode == "bisync" else "path1",
            **timing,
            "pre_steps": self.draft["pre_steps"],
            "pre_strict": self.draft["pre_strict"],
            **self.adv,
        }
        if tool == "rsync" and not self.existing and "keep_extra" not in self.adv:     # (a new job between two Linux disks keeps everything)
            res["keep_extra"] = keeps_extra(locs)
        if res["pre_steps"]:
            why = sync_presteps_problem(res)
            if why:
                self.app.notify(why + " Remove the pre-sync steps (🗄️ button) or change the job.", severity="error",
                                timeout=15)
                return
        if self.validate:
            err = self.validate(res)
            if err:
                self.app.notify(err, severity="error", timeout=15)
                return
        risky, risky_locs = [], []
        if mode in ("oneway", "bisync"):
            for loc in ([src] if mode == "bisync" else []) + [dst] + extra:
                why = sync_target_guard(loc)
                if why:
                    risky.append(f"• {loc}: {why}")
                    risky_locs.append(loc)
        res["protect_override"], unapproved = protect_override_split(self.existing, risky_locs)
        new_risky = [line for line, loc in zip(risky, risky_locs) if loc in unapproved]
        if new_risky:
            fields = [{"kind": "note", "value": "[bold red]🛡 This job can DELETE files in a protected place.[/bold red] "
                                                "A mirror / two-way sync removes anything there that isn't on the "
                                                "other side:\n" + "\n".join(new_risky)},
                      {"kind": "note", "value": "Use Copy mode (never deletes), or a subfolder, unless you're sure."},
                      {"kind": "checkbox", "id": "ok", "value": False,
                       "label": "Override the protection — I want this place mirrored"}]

            def decided(v: dict | None) -> None:
                if v is not None:
                    res["protect_override"] = sorted(set(risky_locs))
                    self.dismiss(res)

            self.app.push_screen(FormModal("🛡 Protected location", fields, "Save Anyway", "error",
                                           lambda v: None if v.get("ok") else "Tick the override box, or go back "
                                                                              "and change the job."), decided)
            return
        self.dismiss(res)


def protect_override_split(existing: dict | None, risky_locs: list[str]) -> tuple[list[str], list[str]]:
    """(protected places this job was already allowed to mirror into, ones it wasn't). The override counts only
    for the places it was given for: a new protected place asks again."""
    prev = (existing or {}).get("protect_override")
    if prev is True:     # older versions saved a plain yes: it covered the places the job had then
        ex = existing or {}
        prev = [x for x in ([ex.get("source", "")] if ex.get("mode") == "bisync" else []) + sync_dests(ex)
                if sync_target_guard(x)]
    approved = set(prev or [])
    return sorted(set(risky_locs) & approved), [x for x in risky_locs if x not in approved]


class NetworkScanModal(EscModal):   # → dict | None
    """Find SSH servers on the local network, or type a host; returns {"target", "port"}."""

    def __init__(self) -> None:
        super().__init__()
        self.networks = local_ipv4_networks()
        self.my_ips = {n["ip"] for n in self.networks}
        self.results: list[dict] = []
        self.checked: set[int] = set()
        self.progress: dict = {}
        self.cancel: threading.Event | None = None
        self.timer = None

    def compose(self) -> ComposeResult:
        default_cidr = self.networks[0]["cidr"] if self.networks else "192.168.1.0/24"
        with Container(id="modal-box-wide"):
            yield Label("🔍 Find SSH Hosts on Your Network", classes="modal-title")
            yield Label("[dim]Checks each address on the chosen network for an SSH server. Only scan networks "
                        "you own or manage.[/dim]")
            # One control per row so nothing has to squeeze. Typing boxes only appear for "Custom…".
            net_opts = [(f"{n['cidr']}  —  {n['iface']}, this computer is {n['ip']}{n['note']}", n["cidr"])
                        for n in self.networks] + [("✏️ Custom range…", CUSTOM_CHOICE)]
            with Horizontal(classes="ns-row"):
                yield Label("Network:", classes="ns-label")
                yield Select(net_opts, value=self.networks[0]["cidr"] if self.networks else CUSTOM_CHOICE,
                             allow_blank=False, id="ns-net")
            with Horizontal(classes="ns-row" + ("" if not self.networks else " hidden"), id="ns-custom-net-row"):
                yield Label("Range:", classes="ns-label")
                yield Input(value=default_cidr, placeholder="e.g. 192.168.1.0/24 or 10.0.5.0/24", id="ns-cidr")
            with Horizontal(classes="ns-row"):
                yield Label("SSH port:", classes="ns-label")
                yield Select(SSH_PORT_CHOICES, value="22", allow_blank=False, id="ns-port-choice")
            with Horizontal(classes="ns-row hidden", id="ns-custom-port-row"):
                yield Label("Port(s):", classes="ns-label")
                yield Input(value="22", placeholder="e.g. 22, 2222, 8022", id="ns-ports")
            with Horizontal(classes="modal-buttons ns-actions"):
                yield Button("🔍 Scan", variant="primary", id="ns-scan")
                yield Button("Stop", variant="error", id="ns-stop", disabled=True)
            yield ProgressBar(total=100, show_eta=False, id="ns-progress")
            yield Label("Press 🔍 Scan to search, or type a host below.", id="ns-status")
            with Horizontal(classes="toolbar"):
                yield Button("Select All", id="ns-all")
                yield Button("Clear Selection", id="ns-none")
                yield Label("[dim]Enter/click a row to tick or untick it — you can set up several hosts at once.[/dim]",
                            classes="inline-chk")
            yield DataTable(id="ns-table")
            yield Label("Hosts to set up — ticked rows above, plus any you type (comma-separated):",
                        classes="section-header")
            with Horizontal(classes="ns-row"):
                yield Label("Log in as:", classes="ns-label")
                yield Input(value=os.environ.get("USER", ""), placeholder="user name on the host(s)", id="ns-user")
            with Horizontal(classes="ns-row"):
                yield Label("Extra hosts:", classes="ns-label")
                yield Input(placeholder="optional: nas.local, 192.168.1.60:2222, pi@raspberrypi", id="ns-host")
            with Horizontal(classes="modal-buttons"):
                yield Button("Continue to Key Setup →", variant="success", id="ns-continue")
                yield Button("Close", id="ns-close")

    def on_mount(self) -> None:
        t = self.query_one("#ns-table", DataTable)
        t.add_columns("✓", "Address", "Host Name", "Port", "SSH Server")
        t.cursor_type = "row"
        self.timer = self.set_interval(0.3, self._tick, pause=True)

    def _selected_cidr(self) -> str:
        val = self.query_one("#ns-net", Select).value
        if val == CUSTOM_CHOICE or sel_empty(val):
            return self.query_one("#ns-cidr", Input).value.strip()
        return str(val)

    def _selected_ports(self) -> list[int]:
        val = self.query_one("#ns-port-choice", Select).value
        if val == CUSTOM_CHOICE or sel_empty(val):
            return parse_ports(self.query_one("#ns-ports", Input).value)
        return parse_ports(str(val))

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        if event.input.id in ("ns-cidr", "ns-ports"):
            self._start_scan()

    def on_select_changed(self, event: Select.Changed) -> None:
        event.stop()
        if event.select.id == "ns-net":
            custom = event.value == CUSTOM_CHOICE
            self.query_one("#ns-custom-net-row").set_class(not custom, "hidden")
            if custom:
                self.query_one("#ns-cidr", Input).focus()
        elif event.select.id == "ns-port-choice":
            custom = event.value == CUSTOM_CHOICE
            self.query_one("#ns-custom-port-row").set_class(not custom, "hidden")
            if custom:
                self.query_one("#ns-ports", Input).focus()

    def _start_scan(self) -> None:
        if self.cancel is not None:
            return
        cidr = self._selected_cidr()
        ports = self._selected_ports()
        self.results = []
        self.checked = set()
        self.query_one("#ns-table", DataTable).clear()
        self.progress = {"total": 1, "done": 0, "found": 0, "phase": "Starting…", "started": time.monotonic()}
        self.cancel = threading.Event()
        self.query_one("#ns-scan", Button).disabled = True
        self.query_one("#ns-stop", Button).disabled = False
        self.timer.resume()
        self._scan_worker(cidr, ports, self.progress, self.cancel)

    @work(thread=True, exclusive=True)
    def _scan_worker(self, cidr: str, ports: list[int], progress: dict, cancel: threading.Event) -> None:
        found, err = scan_network_for_ssh(cidr, ports, progress, cancel)
        self.app.call_from_thread(self._scan_done, found, err, cancel)

    def _tick(self) -> None:
        p = self.progress
        if not p:
            return
        self.query_one("#ns-progress", ProgressBar).update(total=max(1, p["total"]), progress=p["done"])
        elapsed = _format_elapsed(time.monotonic() - p["started"])
        self.query_one("#ns-status", Label).update(
            f"{p['phase']} — {p['done']}/{p['total']} checked, [green]{p['found']} SSH host(s)[/green] found · {elapsed}"
        )

    def _scan_done(self, found: list[dict], err: str, cancel: threading.Event) -> None:
        if not self.is_mounted:
            return
        self._tick()
        self.timer.pause()
        stopped = cancel.is_set()
        self.cancel = None
        self.query_one("#ns-scan", Button).disabled = False
        self.query_one("#ns-stop", Button).disabled = True
        self.results = found
        t = self.query_one("#ns-table", DataTable)
        t.clear()
        for r in found:
            me = " (this computer)" if r["ip"] in self.my_ips else ""
            t.add_row("☐", r["ip"] + me, r["name"] or "-", str(r["port"]), r["banner"][:60])
        status = self.query_one("#ns-status", Label)
        if err:
            status.update(f"[red]{err}[/red]")
        elif stopped:
            status.update(f"Stopped — {len(found)} SSH host(s) found before stopping.")
        elif found:
            status.update(f"[green]Found {len(found)} SSH host(s).[/green] Tick the ones to set up "
                          "(Enter/click, or Select All), then Continue.")
            t.focus()
        else:
            status.update("No SSH servers answered. Check the network/port, or type the host below.")

    def _render_checks(self) -> None:
        t = self.query_one("#ns-table", DataTable)
        for i in range(len(self.results)):
            t.update_cell_at(Coordinate(i, 0), "☑" if i in self.checked else "☐")
        n = len(self.checked)
        self.query_one("#ns-continue", Button).label = (
            f"Continue to Key Setup ({n} selected) →" if n else "Continue to Key Setup →")

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        event.stop()  # keep the app's copy-row handler out of this
        idx = event.cursor_row
        if 0 <= idx < len(self.results):
            self.checked ^= {idx}
            self._render_checks()

    def _chosen_targets(self) -> list[dict]:
        user = self.query_one("#ns-user", Input).value.strip()
        port = str(self._selected_ports()[0])  # typed hosts without :port use the chosen SSH port
        picked = []
        for i in sorted(self.checked):
            r = self.results[i]
            host = r["name"] if r["name"] and r["name"] != "localhost" else r["ip"]
            picked.append({"user": user, "host": host, "port": str(r["port"])})
        typed = parse_ssh_targets(self.query_one("#ns-host", Input).value, user, port)
        seen, out = set(), []
        for t in picked + typed:
            key = (t["user"], t["host"], t["port"])
            if key not in seen:
                seen.add(key)
                out.append(t)
        return out

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        bid = event.button.id
        if bid == "ns-scan":
            self._start_scan()
        elif bid == "ns-stop":
            if self.cancel is not None:
                self.cancel.set()
                self.query_one("#ns-status", Label).update("Stopping…")
        elif bid == "ns-close":
            if self.cancel is not None:
                self.cancel.set()
            self.dismiss(None)
        elif bid == "ns-all":
            self.checked = set(range(len(self.results)))
            self._render_checks()
        elif bid == "ns-none":
            self.checked = set()
            self._render_checks()
        elif bid == "ns-continue":
            targets = self._chosen_targets()
            if not targets:
                self.app.notify("Tick hosts in the list or type at least one host.", severity="error")
                return
            if any(not t["user"] for t in targets):
                self.app.notify("Enter the user name to log in as (or write user@host).", severity="error")
                return
            if self.cancel is not None:
                self.cancel.set()
            self.dismiss({"target": ", ".join(format_ssh_target(t) for t in targets), "port": "22",
                          "count": len(targets)})


class CopyModal(EscModal):   # → dict | None
    """Pick a source and a destination (local disk or any remote), each typed or browsed."""

    def __init__(self, remotes: list[dict], src: dict | None = None, dst: dict | None = None):
        super().__init__()
        self.remotes = remotes
        self.init = {"src": src or {"kind": LOCAL_SOURCE, "path": str(HOME)},
                     "dst": dst or {"kind": "", "path": ""}}

    def _kind_options(self) -> list[tuple[str, str]]:
        return [("💻 Local disk", LOCAL_SOURCE)] + [
            (f"☁️ {r['name']} ({r['type']})", r["name"]) for r in self.remotes
        ]

    def compose(self) -> ComposeResult:
        opts = self._kind_options()
        values = [v for _, v in opts]
        with Container(id="modal-box-wide"):
            yield Label("📋 Copy Files (rclone copy)", classes="modal-title")
            yield Label("[dim]Copies new and changed files from → to. Nothing is ever deleted at the destination. "
                        "Type a path or use 📂 Browse… for either side.[/dim]")
            for side, title in (("src", "From:"), ("dst", "To:")):
                cur = self.init[side]
                kind = cur["kind"] if cur["kind"] in values else (LOCAL_SOURCE if side == "src" else
                                                                     (values[1] if len(values) > 1 else LOCAL_SOURCE))
                self.__dict__.setdefault("_kind_was", {})[side] = kind
                with Horizontal(classes="ns-row"):
                    yield Label(title, classes="ns-label")
                    yield Select(opts, value=kind, allow_blank=False, id=f"cp-{side}-kind")
                with Horizontal(classes="ns-row"):
                    yield Label("", classes="ns-label")
                    yield Input(value=cur["path"] if cur["kind"] == kind else ("" if kind != LOCAL_SOURCE else str(HOME)),
                                placeholder=self._placeholder(kind), id=f"cp-{side}-path")
                    yield Button("📂 Browse…", id=f"cp-{side}-browse")
            yield Label("", id="cp-preview")
            yield Checkbox("Do a dry run first (lists what would be copied; changes nothing)", value=True, id="cp-dry")
            yield Checkbox("Don't overwrite files that are newer at the destination (--update)", value=False,
                           id="cp-update")
            yield Checkbox("Skip files that already exist at the destination (--ignore-existing)", value=False,
                           id="cp-ignore-existing")
            yield Checkbox("Also save as a Copy sync job", value=False, id="cp-save")
            yield Label("Opens the sync job editor afterwards so you can choose manual, real-time or scheduled.",
                        classes="check-hint")
            with Horizontal(classes="modal-buttons"):
                yield Button("Start Copy", variant="success", id="cp-start")
                yield Button("Cancel", id="cp-cancel")

    @staticmethod
    def _placeholder(kind: str) -> str:
        if kind == LOCAL_SOURCE:
            return "/path/on/this/computer"
        return f"folder inside {kind} (blank = its top level)"

    def on_mount(self) -> None:
        self._update_preview()

    def _side(self, side: str) -> tuple[str, str]:
        kind = self.query_one(f"#cp-{side}-kind", Select).value
        kind = LOCAL_SOURCE if sel_empty(kind) else str(kind)
        return kind, self.query_one(f"#cp-{side}-path", Input).value.strip()

    def _location(self, side: str) -> str:
        kind, path = self._side(side)
        if kind == LOCAL_SOURCE and not path:
            return ""
        return source_location(kind, path)

    def _update_preview(self) -> None:
        src, dst = self._location("src"), self._location("dst")
        esc = lambda x: (x or "?").replace("[", chr(92) + "[")
        self.query_one("#cp-preview", Label).update(f"Will run: [bold]rclone copy {esc(src)} → {esc(dst)}[/bold]")

    def on_select_changed(self, event: Select.Changed) -> None:
        event.stop()
        side = "src" if event.select.id == "cp-src-kind" else "dst" if event.select.id == "cp-dst-kind" else ""
        if not side:
            return
        kind = str(event.value)
        path_input = self.query_one(f"#cp-{side}-path", Input)
        path_input.placeholder = self._placeholder(kind)
        was, self._kind_was[side] = self._kind_was.get(side), kind
        if kind == was:      # (its first value, reported as the form opens: what's typed stays)
            pass
        elif kind == LOCAL_SOURCE:
            if not path_input.value.startswith(("/", "~")):
                path_input.value = str(HOME)
        elif was == LOCAL_SOURCE and path_input.value.startswith(("/", "~")):
            path_input.value = ""
        self._update_preview()

    def on_input_changed(self, event: Input.Changed) -> None:
        event.stop()
        if event.input.id in ("cp-src-path", "cp-dst-path"):
            self._update_preview()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        bid = event.button.id
        if bid in ("cp-src-browse", "cp-dst-browse"):
            side = bid.split("-")[1]
            kind, path = self._side(side)
            label = "Local disk" if kind == LOCAL_SOURCE else kind

            def chosen(p: str | None) -> None:
                if p is not None:
                    self.query_one(f"#cp-{side}-path", Input).value = p
                    self._update_preview()

            self.app.push_screen(FolderBrowserModal(kind, label, path), chosen)
        elif bid == "cp-cancel":
            self.dismiss(None)
        elif bid == "cp-start":
            src, dst = self._location("src"), self._location("dst")
            if not src or not dst:
                self.app.notify("Choose both a From and a To location.", severity="error")
                return
            if src.rstrip("/") == dst.rstrip("/"):
                self.app.notify("From and To are the same place.", severity="error")
                return
            save = self.query_one("#cp-save", Checkbox).value
            look = "dir" if is_rclone_remote(src) else path_look(src)
            if look in ("", "?"):
                self.app.notify(f"{src} doesn't exist." if not look else cant_look_text(src) + ".", severity="error")
                return
            flags = []
            if self.query_one("#cp-update", Checkbox).value:
                flags.append("--update")
            if self.query_one("#cp-ignore-existing", Checkbox).value:
                flags.append("--ignore-existing")
            self.dismiss({"src": src, "dst": dst, "flags": flags,
                          "dry": self.query_one("#cp-dry", Checkbox).value, "save": save})


class FolderBrowserModal(ModalScreen):
    """Browse folders on the local disk or an rclone remote; returns the chosen folder path.

    For a remote the result is relative to the remote ('' = its root); for local it's absolute.
    """

    BINDINGS = [Binding("space", "tick", "Tick / untick", show=False),
                Binding("escape", "close_browser", "Cancel", show=False)]

    def action_close_browser(self) -> None:
        if getattr(self, "ticked", None) and not getattr(self, "_esc_armed", False):   # (ticked folders: asked first)
            self._esc_armed = True
            self.app.notify("Press Esc again to close without the folders you ticked.", timeout=4)
            return
        self.dismiss(None)

    def __init__(self, source: str, source_label: str, start: str = "", title: str = "📂 Choose a Folder to Scan",
                 files: bool = False, browse_only: bool = False, show_files: bool = False, multi: bool = False,
                 rooted: bool = True):
        """rooted: on a remote, a folder starting with / is the server's own /srv/…, not one in your home folder there (False:
        where the place is always kept without it, like a config backup's). files: also list files, and picking returns a file (Enter on a folder opens it).
        browse_only: just look around (files and folders, with sizes) — nothing is picked.
        show_files: picks a folder, but lists the files in it too (dimmed, with sizes) — so you see what's there.
        multi: tick several folders (Space), even in different places — returns a list of them."""
        super().__init__()
        self.multi = multi
        self.show_files = show_files or multi
        self.ticked: list[str] = []
        self.title_text = title
        self.source = source
        self.source_label = source_label
        self.local = source == LOCAL_SOURCE
        self.rooted = rooted
        self.current = (os.path.expanduser(start) if start else str(HOME)) if self.local else self._far(start)
        self.folders: list[str] = []
        self.browse_only = browse_only
        self.files_mode = files or browse_only
        self.entries: list[tuple[str, bool, str]] = []    # (name, is a folder, size) in files mode

    def _far(self, path: str) -> str:
        return remote_path(path) if self.rooted else path.strip("/")

    def _shown(self, path: str) -> str:
        return path if self.local else source_location(self.source, path)

    def _child(self, name: str) -> str:
        return os.path.join(self.current, name) if self.local else remote_child(self.current, name)

    def _parent_path(self) -> str:
        if self.local:
            return str(Path(self.current).parent)
        up = self.current.rpartition("/")[0]
        return up or ("/" if self.current.startswith("/") else "")

    def compose(self) -> ComposeResult:
        with Container(id="modal-box-wide"):
            yield Label(f"{self.title_text} — {self.source_label}", classes="modal-title")
            if self.multi:
                yield Label("[dim]Enter opens a folder · [bold]Space ticks it[/bold] (tick as many as you like, in "
                            "any folder) · files are shown so you can see what's inside: a backup takes whole "
                            "folders — leave things out with its skip / exclude list.[/dim]")
                yield Label("", id="fb-ticked")
            yield Label("", id="fb-current")
            with Horizontal(classes="toolbar"):
                yield Button("⬆ Up", id="fb-up")
                yield Input(placeholder="Type a folder path and press Enter to jump there", id="fb-input")
            yield Label("", id="fb-status")
            yield DataTable(id="fb-table")
            with Horizontal(classes="modal-buttons"):
                if self.browse_only:
                    yield Button("Close", variant="primary", id="fb-cancel")
                elif self.multi:
                    yield Button("☑ Tick / Untick", id="fb-tick")
                    yield Button("✔ Add Ticked Folders", variant="success", id="fb-add-ticked")
                    yield Button("Add Current Folder", variant="primary", id="fb-select-current")
                    yield Button("Cancel", id="fb-cancel")
                else:
                    yield Button("✔ Select Highlighted " + ("File" if self.files_mode else "Folder"),
                                 variant="success", id="fb-select")
                    if not self.files_mode:
                        yield Button("Use Current Folder", variant="primary", id="fb-select-current")
                    yield Button("Cancel", id="fb-cancel")

    def on_mount(self) -> None:
        t = self.query_one("#fb-table", DataTable)
        if self.files_mode or self.show_files:
            t.add_columns("Name", "Size")
        else:
            t.add_columns("Folder")
        t.cursor_type = "row"
        self._load(self.current)

    def _load(self, path: str) -> None:
        self.current = path
        self.folders, self.entries = [], []      # (while it lists, the old folder's names aren't there to pick)
        self.query_one("#fb-current", Label).update(f"Current folder: [bold]{self._shown(path)}[/bold]")
        self.query_one("#fb-status", Label).update("⏳ Listing folders…" + ("" if self.local else " (asking rclone)"))
        self.query_one("#fb-table", DataTable).clear()
        self.query_one("#fb-up", Button).disabled = (path in ("", "/")) if not self.local else path == "/"
        self._update_select_buttons()
        self._list_worker(path)

    @work(thread=True, exclusive=True)
    def _list_worker(self, path: str) -> None:
        if self.show_files and not self.files_mode:
            entries, err = list_entries(self.source, path)
            self.app.call_from_thread(self._show_mixed, path, entries, err)
            return
        if self.files_mode:
            entries, err = list_entries(self.source, path)
            self.app.call_from_thread(self._show_entries, path, entries, err)
            return
        folders, err = list_subfolders(self.source, path)
        self.app.call_from_thread(self._show_folders, path, folders, err)

    def _show_entries(self, path: str, entries: list[tuple[str, bool, str]], err: str) -> None:
        if path != self.current or not self.is_mounted:
            return
        self.entries = entries
        self.folders = [n for n, d, _s in entries if d]
        t = self.query_one("#fb-table", DataTable)
        t.clear()
        for name, is_dir, size in entries:
            t.add_row(("📁 " if is_dir else "📄 ") + name, "" if is_dir else size)
        status = self.query_one("#fb-status", Label)
        if err:
            status.update(f"[red]Couldn't list this folder: {err}[/red]")
        elif not entries:
            status.update("[dim]This folder is empty.[/dim]")
        else:
            status.update(f"{len(self.folders)} folder(s), {len(entries) - len(self.folders)} file(s). Enter opens a "
                          "folder" + (" · ⬆ Up goes back." if self.browse_only else
                                      " · Enter (or ✔) on a file picks it · type a path above to jump."))
        t.focus()
        self._update_select_buttons()

    def _show_mixed(self, path: str, entries: list[tuple[str, bool, str]], err: str) -> None:
        """Folders to open / pick, and the files beside them (dimmed — just so you see what's there)."""
        if path != self.current or not self.is_mounted:
            return
        dirs = [e for e in entries if e[1]]
        files = [e for e in entries if not e[1]]
        self.folders = [n for n, _d, _s in dirs]
        self.entries = dirs + files
        t = self.query_one("#fb-table", DataTable)
        t.clear()
        for name in self.folders:
            mark = "☑ " if self._child(name) in self.ticked else ("☐ " if self.multi else "")
            t.add_row(f"{mark}📁 {name}", "")
        for name, _d, size in files[:300]:      # (a folder of thousands of files: the first 300 are enough to see)
            t.add_row(f"[dim]   📄 {name}[/dim]", f"[dim]{size}[/dim]")
        if len(files) > 300:
            t.add_row(f"[dim]   … {len(files) - 300} more files[/dim]", "")
        status = self.query_one("#fb-status", Label)
        if err:
            status.update(f"[red]Couldn't list this folder: {err}[/red]")
        elif not entries:
            status.update("[dim]This folder is empty.[/dim]")
        else:
            status.update(f"{len(dirs)} folder(s), {len(files)} file(s) here. Enter opens a folder"
                          + (" · Space ticks it." if self.multi else " · ✔ picks the highlighted folder."))
        t.focus()
        self._update_select_buttons()

    def _refresh_ticks(self) -> None:
        try:
            self.query_one("#fb-ticked", Label).update(
                f"[bold]Ticked ({len(self.ticked)}):[/bold] " + ", ".join(self.ticked[:6])
                + (" …" if len(self.ticked) > 6 else "") if self.ticked else "[dim]Nothing ticked yet.[/dim]")
            self.query_one("#fb-add-ticked", Button).label = f"✔ Add {len(self.ticked) or ''} Ticked Folder" + (
                "s" if len(self.ticked) != 1 else "")
            self.query_one("#fb-add-ticked", Button).disabled = not self.ticked
        except Exception:  # noqa: BLE001
            pass

    def action_tick(self) -> None:
        if not self.multi:
            return
        t = self.query_one("#fb-table", DataTable)
        idx = t.cursor_row
        if idx is None or not 0 <= idx < len(self.folders):
            self.app.notify("Tick a folder (📁) — a backup takes whole folders.", timeout=4)
            return
        p = self._child(self.folders[idx])
        if p in self.ticked:
            self.ticked.remove(p)
        else:
            self.ticked.append(p)
        mark = "☑ " if p in self.ticked else "☐ "
        t.update_cell_at((idx, 0), f"{mark}📁 {self.folders[idx]}")
        self._refresh_ticks()

    def _show_folders(self, path: str, folders: list[str], err: str) -> None:
        if path != self.current or not self.is_mounted:
            return  # the user already moved on to another folder
        self.folders = folders
        t = self.query_one("#fb-table", DataTable)
        t.clear()
        for name in folders:
            t.add_row(f"📁 {name}")
        status = self.query_one("#fb-status", Label)
        if err:
            status.update(f"[red]Couldn't list this folder: {err}[/red]")
        elif not folders:
            status.update("[dim]No subfolders here — 'Use Current Folder' picks this one.[/dim]")
        else:
            status.update(f"{len(folders)} folder(s). Arrow keys highlight · Enter/click opens · "
                          "✔ picks the highlighted folder · 'Use Current Folder' picks the one you're in.")
        t.focus()
        self._update_select_buttons()

    def _highlighted(self) -> str | None:
        t = self.query_one("#fb-table", DataTable)
        idx = t.cursor_row
        if self.files_mode:
            if idx is not None and 0 <= idx < len(self.entries):
                return self._child(self.entries[idx][0])
            return None
        if self.folders and idx is not None and 0 <= idx < len(self.folders):
            return self._child(self.folders[idx])
        return None

    def _highlighted_file(self) -> str | None:
        t = self.query_one("#fb-table", DataTable)
        idx = t.cursor_row
        if self.files_mode and idx is not None and 0 <= idx < len(self.entries) and not self.entries[idx][1]:
            return self._child(self.entries[idx][0])
        return None

    @staticmethod
    def _short(path: str) -> str:
        name = path.rstrip("/").rsplit("/", 1)[-1] or path
        return name if len(name) <= 28 else name[:25] + "…"

    def _update_select_buttons(self) -> None:
        if self.browse_only:
            return
        if self.multi:
            self._refresh_ticks()
            cur = self.current or (self.source if not self.local else "/")
            self.query_one("#fb-select-current", Button).label = f"Add Current Folder ('{self._short(cur)}')"
            return
        if self.files_mode:
            hl = self._highlighted_file()
            sel = self.query_one("#fb-select", Button)
            sel.disabled = hl is None
            sel.label = f"✔ Select '{self._short(hl)}'" if hl else "✔ Select Highlighted File"
            return
        hl = self._highlighted()
        sel = self.query_one("#fb-select", Button)
        sel.disabled = hl is None
        sel.label = f"✔ Select '{self._short(hl)}'" if hl else "✔ Select Highlighted Folder"
        cur = self.current or (self.source if not self.local else "/")
        self.query_one("#fb-select-current", Button).label = f"Use Current Folder ('{self._short(cur)}')"

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        event.stop()
        self._update_select_buttons()

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        event.stop()  # don't let the app's copy-row-to-clipboard handler see this
        idx = event.cursor_row
        if self.files_mode:
            if 0 <= idx < len(self.entries):
                name, is_dir, _size = self.entries[idx]
                if is_dir:
                    self._load(self._child(name))
                elif not self.browse_only:
                    self.dismiss(self._child(name))
            return
        if 0 <= idx < len(self.folders):
            self._load(self._child(self.folders[idx]))
        elif self.show_files and idx >= len(self.folders):
            self.app.notify("That's a file — pick a folder (📁)." if not self.multi else
                            "That's a file — a backup takes whole folders: tick the folder it's in (Space).",
                            timeout=4)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        val = event.value.strip()
        if not val:
            return
        if self.local:
            target = os.path.expanduser(val)
            self._load(target if os.path.isabs(target) else os.path.join(self.current, target))
        else:
            if val.startswith(self.source):
                val = val[len(self.source):]
            self._load(self._far(val))
        event.input.value = ""

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "fb-up":
            self._load(self._parent_path())
        elif event.button.id == "fb-select":
            if self.files_mode:
                f = self._highlighted_file()
                if f:
                    self.dismiss(f)
                return
            # The highlighted row — what people expect "Select" to mean (it used to return the
            # folder you were *in*, e.g. /home/you instead of the highlighted /home/you/Photos).
            self.dismiss(self._highlighted() or self.current)
        elif event.button.id == "fb-tick":
            self.action_tick()
        elif event.button.id == "fb-add-ticked":
            self.dismiss(list(self.ticked))
        elif event.button.id == "fb-select-current":
            self.dismiss(list(dict.fromkeys(self.ticked + [self.current])) if self.multi else self.current)
        elif event.button.id == "fb-cancel":
            self.dismiss(None)


def browse_on_remote(select_id: str):
    """A FormModal "browse" for a folder box that's ON the remote picked in another field (select_id): browses
    that remote's folders, starting at what's typed; fills in the folder (relative to the remote)."""
    def browse(modal, inp) -> None:
        remote = str(modal.collect().get(select_id) or "").strip()
        if not remote:
            modal.app.notify("Pick the remote first.", timeout=5)
            return
        remote = remote.rstrip(":") + ":"

        def chosen(path) -> None:
            if path is not None:
                inp.value = path
        modal.app.push_screen(FolderBrowserModal(remote, remote.rstrip(":"), inp.value.strip(),
                                                 title=f"☁️ Choose a folder on {remote.rstrip(':')}", show_files=True),
                              chosen)
    return browse


def browse_location(screen, inp, keep_name: bool = False) -> None:
    """📂 Browse for a field that takes a folder here OR on an rclone remote (remote:path): pick where, then the
    folder (its files are shown too, so you see what's there). Starts where the typed value points."""
    typed = inp.value.strip()
    # (rclone lists remotes as "nas:" — with the colon)
    remotes = [r["name"] if r["name"].endswith(":") else r["name"] + ":" for r in get_rclone_remotes_detailed()] \
        if shutil.which("rclone") else []
    bare = typed[len("rclone:"):] if typed.startswith("rclone:") else typed
    cur_remote = next((r for r in remotes if bare.startswith(r)), None)

    name = typed.rstrip("/").rsplit("/", 1)[-1].rsplit(":", 1)[-1] if keep_name else ""

    def on(src: str, start: str) -> None:
        def chosen(path) -> None:
            if path is not None:
                if name:                          # (a FILE box: the folder is browsed, the file name is kept)
                    path = os.path.join(path, name) if src == LOCAL_SOURCE else remote_child(path, name)
                inp.value = path if src == LOCAL_SOURCE else source_location(src, path)
        screen.app.push_screen(FolderBrowserModal(src, "This computer" if src == LOCAL_SOURCE else src, start,
                                                  title="📂 Choose a Folder", show_files=True), chosen)

    def local_start() -> str:
        t = os.path.expanduser(os.path.dirname(typed) if keep_name else typed)
        return t if t and os.path.isdir(t) else (os.path.dirname(t) if t and os.path.isdir(os.path.dirname(t))
                                                 else str(HOME))
    if not remotes:
        on(LOCAL_SOURCE, local_start())
        return
    items = [("💻 This computer (a folder, a second disk, a USB drive)", lambda: on(LOCAL_SOURCE, local_start()))]
    for r in remotes:
        far = remote_path(bare[len(r):]) if r == cur_remote else ""
        start = ((far.rpartition("/")[0] or ("/" if far.startswith("/") else "")) if keep_name else far)
        items.append((f"☁️ {r.rstrip(':')}" + ("  (where it points now)" if r == cur_remote else ""),
                      lambda r=r, start=start: on(r, start)))
    if cur_remote:                       # (where it points now first)
        items.insert(0, items.pop(next(i for i, x in enumerate(items) if "(where it points now)" in x[0])))
    screen.app._menu_fns("📂 Browse where?", items)


def add_folder_to_textarea(screen, area) -> None:
    """Browse this computer (files shown, with sizes) and tick the folders to back up; each becomes a line of
    `area`. Starts beside the last folder listed (its parent), so its neighbours are right there."""
    lines = parse_source_lines(area.text)
    last = lines[-1] if lines else ""
    start = (os.path.dirname(last.rstrip("/")) or "/") if last and os.path.isdir(last) else str(HOME)

    def chosen(paths) -> None:
        if not paths:
            return
        cur = parse_source_lines(area.text)
        for path in [paths] if isinstance(paths, str) else paths:
            if path not in cur:
                cur.append(path)
        area.load_text("\n".join(cur))

    screen.app.push_screen(FolderBrowserModal(LOCAL_SOURCE, "Local disk", start, title="📂 Folders to Back Up",
                                              multi=True), chosen)


def split_checkbox_label(text: str, limit: int = 70) -> tuple[str, str]:
    """Split a long checkbox label into (short label, explanation shown below it)."""
    if len(text) <= limit:
        return text, ""
    i = text.find(" — ")
    if 0 < i <= limit:
        rest = text[i + 3:].strip()
        return text[:i].rstrip(), rest[:1].upper() + rest[1:]
    if text.endswith(")"):
        i = text.rfind(" (")
        if 0 < i <= limit:
            rest = text[i + 2:-1].strip()
            return text[:i].rstrip(), rest[:1].upper() + rest[1:]
    cut = text.rfind(" ", 0, limit)
    return text[:cut] + "…", "…" + text[cut + 1:]


AGREE_LOSS = ("[bold red]This can't be undone. Data it removes or overwrites is lost — on this computer or the "
              "remote it works on.[/bold red]")
AGREE_RESTORABLE = ("[bold yellow]No files are deleted — not on this computer, not on the remote. Only this tool's "
                    "settings and the service / script files it made are removed, and a copy of them is kept: "
                    "↩ Bring Back a Removed Job puts it back exactly as it was.[/bold yellow]")


class AgreeModal(ModalScreen[bool]):
    """The last step before anything that can lose data (on this computer or a remote): what will happen, and a
    box where the user must type "I agree". Cancel (or Esc) backs out."""

    BINDINGS = [Binding("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    AgreeModal { align: center middle; }
    #agree-box { width: 84; max-width: 96%; height: auto; max-height: 90%; border: heavy $error;
                 background: $surface; padding: 1 2; }
    #agree-head { color: $error; text-style: bold; margin-bottom: 1; width: 100%; height: auto; }
    #agree-body { height: auto; max-height: 20; margin-bottom: 1; }
    #agree-body Label { width: 100%; }   /* (wrapped to the box: a long warning was cut off at its right edge) */
    #agree-buttons { height: auto; margin-top: 1; }
    #agree-buttons Button { margin-right: 2; }
    """

    def __init__(self, title: str, body: str, confirm_label: str = "Continue", footer: str | None = None):
        super().__init__()
        self.title_text, self.body, self.confirm_label = title, body, confirm_label
        self.footer = footer or AGREE_LOSS

    def compose(self) -> ComposeResult:
        with Vertical(id="agree-box"):
            yield Label(f"⚠️  {self.title_text}", id="agree-head")
            with VerticalScroll(id="agree-body"):
                yield Label(self.body + "\n\n" + self.footer)
            yield Label('Type [bold]I agree[/bold] to continue:')
            yield Input(placeholder="I agree", id="agree-input")
            with Horizontal(id="agree-buttons"):
                yield Button(self.confirm_label, variant="error", id="agree-ok", disabled=True)
                yield Button("Cancel", variant="primary", id="agree-cancel")

    def on_mount(self) -> None:
        try:
            self.query_one("#agree-input", Input).focus()
        except Exception:   # closed again before it finished opening
            pass

        self._fit()

    def on_resize(self) -> None:
        self._fit()

    def _fit(self) -> None:
        """On a small screen the text scrolls: the box to type in and the buttons always show."""
        def fit() -> None:
            with contextlib.suppress(Exception):     # (closed again meanwhile)
                head = self.query_one("#agree-head").outer_size.height
                self.query_one("#agree-body").styles.max_height = min(20, max(3, int(self.size.height * 0.9) - head - 15))
        self.call_after_refresh(fit)

    @staticmethod
    def _ok(text: str) -> bool:
        return re.sub(r"\s+", " ", (text or "").strip().strip('"').lower()) == "i agree"

    def on_input_changed(self, event: Input.Changed) -> None:
        event.stop()
        self.query_one("#agree-ok", Button).disabled = not self._ok(event.value)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        if self._ok(event.value):
            self.dismiss(True)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.dismiss(event.button.id == "agree-ok" and self._ok(self.query_one("#agree-input", Input).value))

    def action_cancel(self) -> None:
        self.dismiss(False)


class FormModal(ModalScreen[dict | None]):
    """Generic form used by the snapshot, Borg/Kopia/Tar, Clonezilla and restore dialogs.

    fields: list of dicts with "kind" in {input, select, checkbox, note, text}.
      input:    id, label, value, placeholder, password, disabled
      select:   id, label, options [(label, value)], value
      checkbox: id, label, value
      note:     value (markup line)          text: value (read-only scrollable box)
      button:   id, label (button text), status (text beside it), on_press(modal) — opens something
                without closing the form; modal.collect() gives the current values, set_status(id, text);
                "footer": True puts it in the bottom row, before OK (no status there)
      input "browse": "file" adds a 📂 Browse… button that picks a local file into it ("folder": a folder) (start: "browse_start",
                else the folder of the value typed, else home).
      select "fill": {option value: {field id: text}} — choosing that option types those values into the
                form's inputs (a pick-list that fills in a whole set of fields; the inputs stay editable).
    validate(values) -> error message or None. Returns {} when there are no fields.
    """

    # Esc closes it (as Cancel) — once you've typed something, the first Esc asks first: nothing typed is lost by a
    # stray key. Enter in a text box presses OK.
    BINDINGS = [Binding("escape", "esc", "Cancel", show=False)]
    AUTO_FOCUS = ""      # (on_mount does it: Textual's own scrolls to what it focuses, on a slow computer after we went to the top)

    def __init__(self, title: str, fields: list[dict], confirm_label: str = "OK",
                 confirm_variant: str = "primary", validate=None, agree=None, agree_footer=None,
                 esc_asks: bool = False):
        """esc_asks: Esc always asks first (a step of a guide: closing it ends the guide, and its earlier answers).
        agree: None = ask for "I agree" when the button is red (confirm_variant "error"); True / False to force;
        or a function of the values (e.g. only when a destructive option is chosen)."""
        super().__init__()
        self.title_text = title
        self.fields = fields
        self.confirm_label = confirm_label
        self.confirm_variant = confirm_variant
        self.validate = validate
        self.agree = (confirm_variant == "error") if agree is None else agree
        self.agree_footer = agree_footer      # text (or a function of the values) under the warning
        self.esc_asks = esc_asks

    def compose(self) -> ComposeResult:
        with Container(id="modal-box-wide"):
            yield Label(self.title_text, classes="modal-title")
            for f in self.fields:
                kind = f["kind"]
                if kind == "note":
                    yield Label(f["value"])
                elif kind == "text":
                    yield TextArea(f["value"], read_only=True, classes="form-text")
                elif kind == "input":
                    yield Label(f["label"])
                    inp = Input(
                        value=str(f.get("value", "")),
                        placeholder=f.get("placeholder", ""),
                        password=bool(f.get("password")),
                        disabled=bool(f.get("disabled")),
                        id=f"f-{f['id']}",
                    )
                    if f.get("browse"):
                        with Horizontal(classes="form-browse-row"):
                            yield inp
                            yield Button("📂 Browse…", id=f"f-{f['id']}-browse")
                    else:
                        yield inp
                elif kind == "select":
                    yield Label(f["label"])
                    opts = f["options"]
                    if not opts:
                        yield Label("[red]Nothing available to choose from.[/red]")
                        continue
                    values = [v for _, v in opts]
                    val = f.get("value") if f.get("value") in values else values[0]
                    yield Select(opts, value=val, allow_blank=False, id=f"f-{f['id']}")
                elif kind == "textarea":
                    yield Label(f["label"])
                    yield TextArea(f.get("value") or "", id=f"f-{f['id']}", classes="form-paths")
                elif kind == "paths":
                    yield Label(f["label"])
                    yield TextArea("\n".join(f.get("value") or []), id=f"f-{f['id']}", classes="form-paths")
                    with Horizontal(classes="toolbar"):
                        yield Button("📂 Browse & Add Folders…", variant="primary", id=f"f-{f['id']}-add")
                        yield Label("[dim]One folder per line — type paths or add them with the browser.[/dim]",
                                    classes="inline-chk")
                elif kind == "checkbox":
                    # Checkbox labels can't wrap: keep the box label short, explain underneath.
                    short, rest = split_checkbox_label(f["label"])
                    yield Checkbox(short, value=bool(f.get("value")), id=f"f-{f['id']}")
                    if rest:
                        yield Label(rest, classes="check-hint")
                elif kind == "button" and not f.get("footer"):
                    with Horizontal(classes="toolbar"):
                        yield Button(f["label"], variant="primary", id=f"f-{f['id']}")
                        yield Label(f.get("status", ""), id=f"f-{f['id']}-status", classes="inline-chk")
            with Horizontal(classes="modal-buttons"):
                for f in self.fields:     # ("footer": in the bottom row, before OK — ‹ Back, ❓ Explain)
                    if f.get("kind") == "button" and f.get("footer"):
                        yield Button(f["label"], id=f"f-{f['id']}")
                yield Button(self.confirm_label, variant=self.confirm_variant, id="form-ok")
                yield Button("Cancel", id="form-cancel")

    def on_select_changed(self, event: Select.Changed) -> None:
        event.stop()
        f = next((f for f in self.fields if f.get("kind") == "select" and event.select.id == f"f-{f.get('id')}"), None)
        if f and f.get("fill") and not sel_empty(event.value):
            for fid, val in (f["fill"].get(str(event.value)) or {}).items():
                try:
                    self.query_one(f"#f-{fid}", Input).value = str(val)
                except Exception:
                    pass
        if event.select.id == "f-sched-preset" and not sel_empty(event.value) and str(event.value) != "CUSTOM":
            try:
                self.query_one("#f-sched-custom", Input).value = str(event.value)
            except Exception:
                pass

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "form-cancel":
            self.dismiss(None)
            return
        bid = event.button.id or ""
        # (the form's own buttons first: one with the id "browse" was taken for the 📂 Browse beside a text box)
        btn = next((f for f in self.fields if f.get("kind") == "button" and bid == f"f-{f.get('id')}"), None)
        if btn:
            btn["on_press"](self)
            return
        if bid.startswith("f-") and bid.endswith("-add"):
            add_folder_to_textarea(self, self.query_one(f"#{bid[:-4]}", TextArea))
            return
        if bid.startswith("f-") and bid.endswith("-browse"):
            inp = self.query_one(f"#{bid[:-7]}", Input)
            f = next((f for f in self.fields if f"f-{f.get('id')}" == bid[:-7]), {})
            if f.get("browse") in ("location", "location-file"):
                browse_location(self, inp, keep_name=f.get("browse") == "location-file")
                return
            if callable(f.get("browse")):        # (where to browse depends on the form's other answers)
                f["browse"](self, inp)
                return
            typed = os.path.expanduser(inp.value.strip())
            folder = f.get("browse") == "folder"
            start = (typed if folder and typed and os.path.isdir(typed) else
                     os.path.dirname(typed) if typed and os.path.isdir(os.path.dirname(typed))
                     else os.path.expanduser(f.get("browse_start") or "~"))

            def chosen(path: str | None) -> None:
                if path:
                    home = str(HOME)
                    inp.value = path if folder else ("~" + path[len(home):] if path.startswith(home + "/") else path)
            self.app.push_screen(FolderBrowserModal(LOCAL_SOURCE, "Local disk", start,
                                                    title="📂 Choose a Folder" if folder else "📄 Choose a File",
                                                    files=not folder), chosen)
            return
        if bid != "form-ok":
            return
        values = self.collect()
        err = password_file_problem(values["passfile"]) if isinstance(values.get("passfile"), str) else None
        if err:
            self.app.notify(err, severity="error", timeout=12)
            return
        if self.validate:
            err = self.validate(values)
            if err:
                self.app.notify(err, severity="error", timeout=8)
                return
        need = self.agree(values) if callable(self.agree) else self.agree
        if need:
            notes = [bm_plain(f["value"]) for f in self.fields if f["kind"] == "note"][:6]
            body = "\n\n".join(n for n in notes if n.strip()) or self.title_text
            footer = self.agree_footer(values) if callable(self.agree_footer) else self.agree_footer

            def agreed(ok: bool | None) -> None:     # returns nothing: an awaited dismiss here raises ScreenError
                if ok:
                    self.dismiss(values)
            self.app.push_screen(AgreeModal(self.title_text, body, self.confirm_label, footer), agreed)
            return
        self.dismiss(values)

    def set_status(self, fid: str, text: str) -> None:
        try:
            self.query_one(f"#f-{fid}-status", Label).update(text)
        except Exception:
            pass

    def on_mount(self) -> None:
        first = next((w for w in self.query("*") if w.focusable), None)
        if first and self.focused is None:
            self.set_focus(first, scroll_visible=False)
        self._start_values = self.collect()      # (at once: typing that comes before the first refresh still counts)
        self._esc_armed = False
        self.call_after_refresh(self._remember_start)

    def _remember_start(self) -> None:
        if self.confirm_variant == "warning" and all(f["kind"] in ("note", "text") for f in self.fields):
            with contextlib.suppress(Exception):     # (a warning to read: Enter alone says no)
                self.query_one("#form-cancel", Button).focus(scroll_visible=False)
        with contextlib.suppress(Exception):         # (the button in focus scrolled a long question's first lines out of sight)
            self.call_after_refresh(self.query_one("#modal-box-wide").scroll_home, animate=False)
        # (the first thing focused is never a tick box: Enter there would untick it instead of going on)
        if isinstance(self.focused, Checkbox):
            try:
                self.query_one("#form-ok", Button).focus(scroll_visible=False)
            except Exception:  # noqa: BLE001
                pass

    def action_esc(self) -> None:
        changed = self.esc_asks or self.collect() != getattr(self, "_start_values", self.collect())
        if changed and not getattr(self, "_esc_armed", False):
            self._esc_armed = True
            self.app.notify("Press Esc again to close" + (" — this ends it." if self.esc_asks else
                                                          " without saving."), timeout=4)
            self.set_timer(4, lambda: setattr(self, "_esc_armed", False))      # (asked again later, not only the first time)
            return
        self.dismiss(None)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        try:
            self.query_one("#form-ok", Button).press()
        except Exception:  # noqa: BLE001
            pass

    def collect(self) -> dict:
        values: dict = {}
        for f in self.fields:
            if f["kind"] not in ("input", "select", "checkbox", "paths", "textarea"):
                continue
            try:
                w = self.query_one(f"#f-{f['id']}")
            except Exception:
                continue
            if isinstance(w, Input):
                values[f["id"]] = w.value if f.get("password") else w.value.strip()
            elif isinstance(w, Select):
                values[f["id"]] = "" if sel_empty(w.value) else str(w.value)
            elif isinstance(w, Checkbox):
                values[f["id"]] = bool(w.value)
            elif isinstance(w, TextArea):
                values[f["id"]] = w.text if f["kind"] == "textarea" else parse_source_lines(w.text)
        return values


