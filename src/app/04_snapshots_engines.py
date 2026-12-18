    # =========================================================================================
    # --- SNAPSHOTS, BORG / KOPIA / TAR, CLONEZILLA & BACKUP DISCOVERY (APP SIDE) ---
    # =========================================================================================
    EXTRA_BUTTON_VIEWS: list[tuple[str, str]] = [
        ("btn-borg-", "view-borg"), ("btn-kopia-", "view-kopia"), ("btn-tar-", "view-tar"),
        ("btn-cz-", "view-clonezilla"), ("btn-disc-", "view-discover"),
        ("btn-fs-", "view-fstab"), ("btn-disk-", "view-disks"), ("btn-perm-", "view-perms"), ("btn-wg-", "view-wg"), ("btn-br-", "view-backrest"),
        ("btn-health-", "view-health"), ("btn-smb-", "view-smbshares"), ("btn-nfs-", "view-nfsexports"),
        ("btn-rs-", "view-rsync"),
        ("btn-remote-find-backups", "view-discover"),
        ("btn-zsnap-", "view-zfs-snap"), ("btn-zsched-", "view-zfs-snap"),
        ("btn-bsnap-", "view-btrfs-snap"), ("btn-bsched-", "view-btrfs-snap"),
        ("btn-restic-restore", "view-restic"),
        ("btn-restic-dests", "view-restic"),
        ("btn-ssh-", "view-ssh"),
        ("btn-sshc-", "view-ssh-connect"),
        ("btn-cfgbak-", "view-cfgbak"),
    ]

    def _extra_button_view(self, bid: str) -> str | None:
        if bid.endswith(("-del", "-del-loc")):
            return None  # removing config must work even if the tool is gone
        for prefix, view in self.EXTRA_BUTTON_VIEWS:
            if bid.startswith(prefix):
                return view
        return None

    def require_dep_ids(self, dep_ids: list[str], context_label: str) -> bool:
        """Gate a single action on specific tools (e.g. zstd + rclone for 'Send to remote')."""
        missing = [d for d in scan_dependencies(dep_ids=dep_ids) if not d["installed"]]
        if not missing:
            return True
        self.check_utility_dependencies(
            silent_if_ok=True, force_prompt=True, dep_ids_override=dep_ids, label_override=context_label
        )
        return False

    def _confirm(self, title: str, body: str, confirm_label: str, on_yes, variant: str = "error",
                 footer: str | None = None, on_cancel=None) -> None:
        """Red (variant 'error') = can lose data: the "I agree" window (footer = what's lost / that it's restorable).
        Others: a plain yes / cancel. on_cancel: run when it's declined."""
        def run(ok) -> None:          # never hand Textual an awaitable (e.g. a dismiss) to await in a callback
            if ok:
                on_yes()
            elif on_cancel:
                on_cancel()
        if variant == "error":
            self.push_screen(AgreeModal(title, body, confirm_label, footer), run)
            return
        self.push_screen(FormModal(title, [{"kind": "note", "value": body}], confirm_label, variant),
                         lambda v: run(v is not None))

    def _table_row(self, table_id: str, items: list) -> object | None:
        t = self.query_one(f"#{table_id}", DataTable)
        if t.cursor_row is not None and 0 <= t.cursor_row < len(items):
            return items[t.cursor_row]
        self.set_status("Select a row first.")
        return None

    # --- compose / mount wiring ---
    def _compose_extra_panes(self) -> ComposeResult:
        for eng_id, eng in BACKUP_ENGINES.items():
            with LazyPane(id=eng["view"], classes="view-pane"):
                yield Label(eng["blurb"], classes="hint")
                with Horizontal(classes="toolbar"):
                    yield Button(f"+ Add {eng['label']} Job", variant="success", id=f"btn-{eng_id}-add")
                    yield Button("Edit", variant="primary", id=f"btn-{eng_id}-edit")
                    yield Button("Backup Now", variant="success", id=f"btn-{eng_id}-run")
                    yield Button("🔍 Find Existing Repos…", id=f"btn-{eng_id}-find")
                    yield Button(eng["list_label"], variant="primary", id=f"btn-{eng_id}-list")
                    yield Button("Restore…", variant="warning", id=f"btn-{eng_id}-restore")
                    yield Button("Prune Now", variant="warning", id=f"btn-{eng_id}-prune")
                    yield Button("🗂️ Destinations…", variant="primary", id=f"btn-{eng_id}-dests")
                    yield Button("🧷 .sync Markers of the Job…", id=f"btn-{eng_id}-markers")
                    yield Button("Toggle Timer", id=f"btn-{eng_id}-timer")
                    yield Button("- Remove", variant="error", id=f"btn-{eng_id}-del")
                    yield Button("↩ Bring Back a Removed Job…", id=f"btn-trash-open-{eng_id}")
                    yield Button("📈 Show Progress / Cancel", id=f"btn-{eng_id}-progress")
                    yield Button("🗄️ Pre-backup Steps (database dumps)…", id=f"btn-{eng_id}-presteps")
                    yield Button("🩺 Repository Check…", id=f"btn-{eng_id}-check")
                    yield Button("🚦 Limits & Conditions…", id=f"btn-{eng_id}-limits")
                    yield Button("🧪 Restore Drill…", id=f"btn-{eng_id}-drill")
                    if eng_id == "borg":
                        yield Button("🔓 Unlock Repository…", id=f"btn-{eng_id}-unlock")
                    yield Button("📏 Measure Repository Sizes", id=f"btn-{eng_id}-sizes")
                yield DataTable(id=f"{eng_id}-table")

        with LazyPane(id="view-clonezilla", classes="view-pane"):
            yield Label(
                "Clonezilla images whole disks/partitions. It can't image the disk you're booted from — use "
                "Clonezilla Live for that. While it runs, the selected location is mounted at /home/partimag "
                "(Clonezilla's image folder).", classes="hint",
            )
            with Horizontal(classes="toolbar"):
                yield Button("+ Add Image Location", variant="success", id="btn-cz-add-loc")
                yield Button("Rescan Images", variant="primary", id="btn-cz-rescan")
                yield Button("💽 Launch Clonezilla on Selected Location", variant="warning", id="btn-cz-launch")
                yield Button("- Remove Location", variant="error", id="btn-cz-del-loc")
            yield Label("Image Locations (local folders or rclone remote:path):", classes="section-header")
            yield DataTable(id="cz-locs-table")
            yield Label("Detected Clonezilla Images:", classes="section-header")
            yield DataTable(id="cz-images-table")

        with LazyPane(id="view-discover", classes="view-pane"):
            yield Label(
                "Scan an rclone remote (or a local path) for existing Restic, Borg, Kopia, Clonezilla and tar "
                "backups, then import them as jobs. Depth = how many folder levels deep to look.", classes="hint",
            )
            with Horizontal(classes="toolbar"):
                yield Label("Source:", classes="inline-chk")
                yield Select([], prompt="Local disk or remote…", allow_blank=True, id="disc-remote")
                yield Label("Folder:", classes="inline-chk")
                yield Input(placeholder="Pick a source first", id="disc-path")
                yield Button("📂 Browse…", variant="primary", id="btn-disc-browse")
            with Horizontal(classes="toolbar"):
                yield Label("Depth:", classes="inline-chk")
                yield Input(value="5", id="disc-depth")
                yield Button("🔎 Scan", variant="primary", id="btn-disc-scan")
                yield Button("Import Selected", variant="success", id="btn-disc-import")
                yield Label("Show:", classes="inline-chk")
                yield Select([("All kinds", "all"), ("Restic", "restic"), ("Borg", "borg"), ("Kopia", "kopia"),
                              ("Tar", "tar"), ("Clonezilla", "clonezilla")], value="all", allow_blank=False,
                             id="disc-filter")
                yield Label("", id="disc-target", classes="inline-chk")
            with Horizontal(id="disc-progress-row", classes="hidden"):
                yield ProgressBar(total=None, show_eta=False, show_percentage=False, id="disc-progress")
                yield Button("✖ Cancel Scan", variant="error", id="btn-disc-cancel")
            yield Label("", id="disc-progress-label", classes="hidden")
            yield DataTable(id="disc-table")

        for fs, label in (("z", "ZFS"), ("b", "Btrfs")):
            with LazyPane(id=f"view-{'zfs' if fs == 'z' else 'btrfs'}-snap", classes="view-pane"):
                with Horizontal(classes="toolbar"):
                    yield Button("+ Take Snapshot", variant="success", id=f"btn-{fs}snap-create")
                    if fs == "z":
                        yield Button("Rollback to Selected", variant="warning", id="btn-zsnap-rollback")
                        yield Button("Clone to Dataset", variant="primary", id="btn-zsnap-clone")
                    else:
                        yield Button("Restore as Writable Copy", variant="primary", id="btn-bsnap-copy")
                    yield Button("Send to File / Remote", variant="primary", id=f"btn-{fs}snap-send")
                    yield Button("🔁 Replicate to Another Machine…", variant="success", id=f"btn-{fs}rep-open")
                    yield Button("- Delete Selected", variant="error", id=f"btn-{fs}snap-destroy")
                    yield Button("Refresh", id=f"btn-{fs}snap-refresh")
                yield Label(f"{label} Snapshots:", classes="section-header")
                yield DataTable(id=f"{fs}snap-table")
                yield Label(f"Automatic {label} Snapshot Schedules (root systemd timers):", classes="section-header")
                with Horizontal(classes="toolbar"):
                    yield Button("+ Add Schedule", variant="success", id=f"btn-{fs}sched-add")
                    yield Button("✏️ Edit", variant="primary", id=f"btn-{fs}sched-edit")
                    yield Button("Run Now", variant="primary", id=f"btn-{fs}sched-run")
                    yield Button("🧹 Prune Now", id=f"btn-{fs}sched-prune")
                    yield Button("- Remove Schedule", variant="error", id=f"btn-{fs}sched-del")
                    yield Button("↩ Bring Back a Removed Job…", id=f"btn-trash-open-snapshot-{fs}")
                yield DataTable(id=f"{fs}sched-table")

    def _after_restore_script(self) -> None:
        """backupmanager-restore.sh ran here before: what it left for the app, and a restore of it that was cut off."""
        if any(not n["running"] for n in kit_restore_left()):
            self._result("♻️ A restore didn't finish", False, KIT_LEFT_TEXT)
        if (CONFIG_DIR / "restoring" / "needs-app").exists():
            self._in_background(kit_left_for_app, lambda said: [self.notify(x, timeout=15) for x in said])

    def _setup_extra_tables(self) -> None:
        os.environ["BM_INSIDE"] = "1"   # shells started from here don't auto-open another backupmanager
        os.environ["BACKUPMANAGER_RUNNING"] = "1"   # (the SSH-login block checks this one)
        if not SELF_TEST:      # (it only looks)
            self.set_timer(6, self._autostart_offer)
            self.set_timer(2, self._central_startup)
            self.run_worker(lambda: gen_seed(self.state), thread=True, group="gen-seed")
            self.set_timer(3, self._tasks_notice)   # a restore / repair from earlier (or another window) still going?
            if self.state.get("cfgbak_jobs") or CHECKIN_BIN.exists() or CFGBAK_JOB_BIN.exists() or timers_need_job_copy():
                install_job_script_copy()   # the timers run this copy; keep it current with the running version
            if not DEMO:
                self.set_timer(4, self._after_restore_script)
            install_alert_helper()   # (written only when missing or different: never from an archive — round 6)
        self.discovery_results: list[dict] = []
        self._disc_progress: dict = {}
        self._disc_cancel: threading.Event | None = None
        self._disc_timer = None
        self.cz_locations_view: list[str] = []
        self.cz_images: list[dict] = []
        self.zfs_snapshots: list[dict] = []
        self.btrfs_snapshots: list[dict] = []
        self.cfgbak_entries: list[dict] = []
        self.sync_marker_cache: dict = {}
        self.cfgbak_archives: list[dict] = []
        cols = {
            "tu-table": ("Tool", "Installed", "From", "Distro has", "Upstream", "Status"),
            "sc-table": ("Status", "Tool", "Package on this distro", "Used for", "Needed by"),
            "rs-table": ("Job", "Mode", "From", "To", "Runs", "Status", "Last Run", ".sync Markers (1 · 2)"),
            "fs-table": ("Status", "What", "Mount point", "Type", "Options"),
            "home-running": ("Job", "Started by", "Running for", "Progress", "Latest"),
            "home-health": ("", "Job", "Kind", "Last success", "Last run", "Repository check", "Size (growth)"),
            "home-syncs": ("", "Sync job", "Mode", "From", "To", "Runs", "Status", "Last run"),
            "mods-table": ("Plugin", "Status", "Programs it uses (installed?)", "Comes from"),
            "trash-table": ("Deleted", "What", "Name", "Files kept"),
            "fh-table": ("File", "What it is / used by", "Original (before backupmanager)", "Copies", "Last copy"),
            "act-table": ("When", "Area", "What changed", "Saved copy"),
            "doctor-table": ("", "Job", "Problem", "Fix"),
            "ff-table": ("Name", "Backed up", "Size", "Modified", "Job", "Folder"),
            "ex-table": ("Job", "Tool", "Backs up", "Could save", "Suggestions", "Also copied by"),
            "fleet-table": ("", "Computer", "Status", "backupmanager", "Jobs", "Failed", "Newest run", "Oldest run",
                            "Fullest disk"),
            "rec-table": ("", "Folder", "Copies", "Storage", "Off-site", "Newest backup", "Proven", "Protected by"),
            "rec-missing": ("Folder", "What it is", "Note"),
            "ransom-table": ("", "Job", "Tool", "Stored at", "Why"),
            "sec-table": ("", "Job", "Missing", "Fix"),
            "hub-table": ("", "Job", "Tool", "What", "Where", "When", "Last success"),
            "vm-table": ("", "VM", "State", "Disks", "Size", "Protected by / what's missing", "Last backup"),
            "up-table": ("", "Name", "Type", "Watching", "For", "Uptime (24 h)", "Last check"),
            "dr-table": ("", "Rehearsal", "From", "Last run", "Runs", "Folder"),
            "restic-repos-table": ("Repository", "Used by", "Runs as", "Last check (of the job)", "Notes"),
            "srv-table": ("What", "Where", "Data / folders", "Mode / schedule", "Used by"),
            "st-table": ("", "Name", "Folder / device ID", "Shared with / addresses", "Versioning"),
            "sched-table": ("", "Next run", "What", "Kind", "Schedule", "Usually takes", "Clash"),
            "dh-disks": ("", "Disk", "Model", "Temp", "Age (power-on)", "Last self-test", "Problems"),
            "dh-scrubs": ("", "Kind", "Pool / filesystem", "Last scrub", "Scheduled"),
            "br-table": ("Plan", "Repository", "Folders (snapshot ← this computer)", "Schedule", "Retention",
                         "Host / Tags", "Timer", "Last Run"),
            "wg-table": ("Tunnel", "Role", "Address", "Port / Endpoint", "Peers", "Routing", "State", "At Boot"),
            "fw-table": ("#", "Managed by", "Rule"),
            "scp-table": ("When", "Direction", "Host", "From", "To", "Result"),
            "wg-peers-table": ("Tunnel", "Peer / Device", "Allowed IPs", "Endpoint", "Public Key", "Deployed To"),
            "health-table": ("Host", "Status", "CPU", "Load", "Memory", "Fullest Disk", "Net ↓ / ↑", "GPU",
                             "Temp", "Updated"),
            "disks-table": ("Device (stable name)", "Kernel", "Size", "Type", "Filesystem", "Label", "Mounted at",
                            "Model / Notes"),
            "smb-table": ("Share", "Folder", "Who", "Mode", "Managed by"),
            "nfs-table": ("Folder", "Allowed machines", "Mode", "Users", "Managed by"),
            "cfgbak-files-table": ("What", "File", "Size", "Notes"),
            "cfgbak-archives-table": ("Backup", "Date", "Size", "Encrypted", "Schedule", "Stored in"),
            "cfgbak-sched-table": ("Job", "Destinations", "Schedule", "Rotation", "Encrypted", "Last Run", "Timer"),
            **{f"{e}-table": ("Job", "Source", "Repository / Destination", "Schedule", "Retention", "Timer", "Health",
                              "Size (growth)")
               for e in BACKUP_ENGINES},
            "cz-locs-table": ("Location", "Type", "Images"),
            "cz-images-table": ("Image", "Location", "Disk / Partitions"),
            "disc-table": ("Tool", "Location", "Details", "Importable"),
            "zsnap-table": ("Snapshot", "Used", "Refer", "Created"),
            "bsnap-table": ("ID", "Created", "Path on Disk", "Device"),
            "zsched-table": ("Job", "Dataset", "Recursive", "Schedule", "Rotation", "Timer"),
            "bsched-table": ("Job", "Subvolume", "Snapshot Folder", "Schedule", "Rotation", "Timer"),
        }
        for tid, columns in cols.items():
            t = self.query_one(f"#{tid}", DataTable)
            t.add_columns(*columns)
            t.cursor_type = "row"

    def _on_extra_view_opened(self, view_id: str) -> None:
        if view_id == "view-updates":
            self.refresh_updates_page()
        elif view_id == "view-home":
            self._home_running_tick()
            self._home_health_refresh()
        elif view_id == "view-notify":
            self._notify_show()
        elif view_id == "view-backrest":
            self.refresh_backrest_page()
        elif view_id == "view-wg":
            if self._ns_page_ready(view_id):
                self.refresh_wg_page()
        elif view_id == "view-firewall":
            if self._ns_page_ready(view_id):
                self.refresh_fw_page(prompt=False)
        elif view_id == "view-scp":
            self.refresh_scp_page()
        elif view_id == "view-health":
            if self._ns_page_ready(view_id):
                self._health_opened()
        elif view_id == "view-disks":
            self.refresh_disks_page()
        elif view_id == "view-perms":
            self._perm_show()
        elif view_id == "view-fstab":
            self.refresh_fstab_page()
        elif view_id == "view-syscheck":
            self.refresh_syscheck_page()
        elif view_id == "view-rsync":
            self.refresh_rsync_page()
        elif view_id == "view-osalerts":
            self.refresh_osalerts_page()
        elif view_id == "view-smbshares":
            if self._ns_page_ready(view_id):
                self.refresh_smbshares_page()
        elif view_id == "view-nfsexports":
            if self._ns_page_ready(view_id):
                self.refresh_nfsexports_page()
        elif view_id == "view-toolupdates":
            self.refresh_toolupdates_page()
            if not getattr(self, "tool_report", None) and not getattr(self, "tool_checking", False):
                self._start_tool_check(False)
        elif view_id == "view-syncs":
            self._check_sync_markers()
        elif view_id == "view-ssh-connect":
            self.refresh_ssh_connect()
        elif view_id == "view-cfgbak":
            self.refresh_cfgbak_page()
        elif view_id == "view-ssh":
            self.refresh_ssh_page()
        elif view_id in (e["view"] for e in BACKUP_ENGINES.values()):
            self.refresh_engine_tables()
        elif view_id == "view-clonezilla":
            self.refresh_clonezilla()
        elif view_id == "view-discover":
            self._refresh_discovery_remotes()
        elif view_id == "view-zfs-snap":
            self.refresh_zfs_snapshots()
        elif view_id == "view-btrfs-snap":
            self.refresh_btrfs_snapshots()

