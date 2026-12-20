# --- MODALS ---
class TickTable(DataTable):
    """A list with a box in its first column: Space, or a click on the box, ticks the row."""
    BINDINGS = [Binding("space", "tick", "Tick / untick", show=False)]

    def action_tick(self) -> None:
        self.app._prog_tick()

    async def _on_click(self, event: events.Click) -> None:
        if self.hover_coordinate.column == 0 and event.style.meta.get("row", -1) >= 0 and event.style.meta.get("column") == 0:
            self.move_cursor(row=event.style.meta["row"])
            event.stop()
            event.prevent_default()
            self.app._prog_tick()
            return
        await super()._on_click(event)


class EscModal(ModalScreen):
    """A window that Esc closes like its Cancel button — asking once when something in it was changed."""
    BINDINGS = [Binding("escape", "esc_cancel", "Cancel", show=False)]
    CANCEL_IDS = ("cancel", "close", "cp-cancel", "rd-close", "ns-close", "lm-cancel")

    def _esc_values(self) -> list:
        # (the folder lists are text areas; a job's steps and its ⚙️ Advanced choices are kept beside the form)
        return [w.value for w in self.query("Input, Select, Checkbox")] + [w.text for w in self.query(TextArea)] + \
            [json.dumps([getattr(self, "draft", None), getattr(self, "adv", None)], default=str)]

    def on_mount(self) -> None:      # (what was in it when it opened; a window's own on_mount runs as well)
        self._esc_start = self._esc_values()      # (at once: what's typed before the first refresh still counts)

    def action_esc_cancel(self) -> None:
        now = self._esc_values()
        if now != getattr(self, "_esc_start", now) and getattr(self, "_esc_asked", None) != now:
            self._esc_asked = now
            self.set_timer(4, lambda: setattr(self, "_esc_asked", None))
            self.app.notify("Press Esc again to close without saving.", timeout=4)
            return
        btn = next((b for b in self.query(Button) if b.id in self.CANCEL_IDS), None)
        if btn is not None:
            btn.press()


class ZfsCreateModal(EscModal):   # → dict | None
    def __init__(self, pool_names: list[str]):
        super().__init__()
        self.pool_names = pool_names

    def compose(self) -> ComposeResult:
        with Container(id="modal-box-wide"):
            yield Label("⚡ Create ZFS Dataset or Zvol", classes="modal-title")
            yield Label("Full Dataset / Volume Name (e.g. tank/db or tank/vm-disk0):")
            default_prefix = f"{self.pool_names[0]}/" if self.pool_names else "tank/"
            yield Input(value=default_prefix, placeholder="tank/dataset-name", id="zfs-c-name")

            yield Label("Type:")
            yield Select(
                [
                    ("Filesystem Dataset (zfs create)", "filesystem"),
                    ("Block Volume / Zvol (zfs create -V)", "volume"),
                ],
                value="filesystem",
                allow_blank=False,
                id="zfs-c-type",
            )

            yield Label("Volume Size (required for Zvol, e.g. 20G, 500M):")
            yield Input(value="20G", placeholder="20G", id="zfs-c-size")

            yield Label("Mountpoint (for filesystem dataset, e.g. /mnt/db or 'none'):")
            yield Input(value="", placeholder="Default ZFS inheritance (leave blank)", id="zfs-c-mp")

            yield Label("Compression:")
            yield Select(
                [
                    ("lz4 (Fast, recommended)", "lz4"),
                    ("zstd (High ratio)", "zstd"),
                    ("off", "off"),
                    ("Inherit / Default", "default"),
                ],
                value="lz4",
                allow_blank=False,
                id="zfs-c-comp",
            )

            with Horizontal(classes="modal-buttons"):
                yield Button("Create", variant="success", id="create")
                yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel":
            self.dismiss(None)
            return
        name = self.query_one("#zfs-c-name", Input).value.strip()
        kind_sel = self.query_one("#zfs-c-type", Select)
        kind = str(kind_sel.value) if not sel_empty(kind_sel.value) else "filesystem"
        size = self.query_one("#zfs-c-size", Input).value.strip()
        mp = self.query_one("#zfs-c-mp", Input).value.strip()
        comp_sel = self.query_one("#zfs-c-comp", Select)
        comp = str(comp_sel.value) if not sel_empty(comp_sel.value) else "lz4"
        if name:
            self.dismiss({
                "name": name,
                "kind": kind,
                "size": size,
                "mountpoint": mp,
                "compression": comp,
            })


class ZfsEditTuneModal(EscModal):   # → dict | None
    # Properties that don't exist on zvols, and ones fixed at creation time.
    FILESYSTEM_ONLY = {"recordsize", "atime", "mountpoint"}
    READ_ONLY_AFTER_CREATE = {"volblocksize"}

    def __init__(self, dataset_name: str, current_props: dict[str, str], is_volume: bool = False):
        super().__init__()
        self.dataset_name = dataset_name
        self.current_props = current_props
        self.is_volume = is_volume

    def compose(self) -> ComposeResult:
        p = self.current_props
        preset_opts = [(v["label"], k) for k, v in ZFS_TUNING_PRESETS.items()]
        with Container(id="modal-box-wide"):
            yield Label(f"🛠️ Edit ZFS Properties & Tuning: {self.dataset_name}", classes="modal-title")

            yield Label("Performance Tuning Preset (populates fields below):")
            yield Select(preset_opts, prompt="Select workload preset...", allow_blank=True, id="zfs-preset")

            yield Label("Mountpoint (e.g. /mnt/postgres, /tank/data, or 'none'):")
            yield Input(value=p.get("mountpoint", ""), id="zfs-p-mp")

            with Horizontal(classes="form-row"):
                with Vertical(classes="form-col"):
                    yield Label("Recordsize (e.g. 16K, 128K, 1M):")
                    yield Input(value=p.get("recordsize", "128K"), id="zfs-p-recsize")
                with Vertical(classes="form-col"):
                    yield Label("Compression (lz4, zstd, off):")
                    yield Input(value=p.get("compression", "lz4"), id="zfs-p-comp")
                with Vertical(classes="form-col"):
                    yield Label("Atime (on / off):")
                    yield Input(value=p.get("atime", "on"), id="zfs-p-atime")

            with Horizontal(classes="form-row"):
                with Vertical(classes="form-col"):
                    yield Label("Logbias (latency / throughput):")
                    yield Input(value=p.get("logbias", "latency"), id="zfs-p-logbias")
                with Vertical(classes="form-col"):
                    yield Label("Custom Extra Property (e.g. volblocksize=16K or sync=always):")
                    yield Input(value="", placeholder="prop=value", id="zfs-p-extra")

            with Horizontal(classes="modal-buttons"):
                yield Button("Apply ZFS Settings", variant="primary", id="save")
                yield Button("Cancel", id="cancel")

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id == "zfs-preset" and not sel_empty(event.value):
            preset = ZFS_TUNING_PRESETS.get(str(event.value))
            if preset:
                pr = preset["props"]
                if "recordsize" in pr:
                    self.query_one("#zfs-p-recsize", Input).value = pr["recordsize"]
                if "volblocksize" in pr:
                    self.query_one("#zfs-p-extra", Input).value = f"volblocksize={pr['volblocksize']}"
                if "compression" in pr:
                    self.query_one("#zfs-p-comp", Input).value = pr["compression"]
                if "atime" in pr:
                    self.query_one("#zfs-p-atime", Input).value = pr["atime"]
                if "logbias" in pr:
                    self.query_one("#zfs-p-logbias", Input).value = pr["logbias"]

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel":
            self.dismiss(None)
            return

        candidates: dict[str, str] = {}
        mp = self.query_one("#zfs-p-mp", Input).value.strip()
        if mp:
            candidates["mountpoint"] = os.path.expanduser(mp) if mp != "none" else "none"
        candidates["recordsize"] = self.query_one("#zfs-p-recsize", Input).value.strip()
        candidates["compression"] = self.query_one("#zfs-p-comp", Input).value.strip()
        candidates["atime"] = self.query_one("#zfs-p-atime", Input).value.strip()
        candidates["logbias"] = self.query_one("#zfs-p-logbias", Input).value.strip()
        extra = self.query_one("#zfs-p-extra", Input).value.strip()
        if extra and "=" in extra:
            ek, ev = extra.split("=", 1)
            candidates[ek.strip()] = ev.strip()

        props: dict[str, str] = {}
        skipped: list[str] = []
        for k, v in candidates.items():
            if not v or v == "-" or v == self.current_props.get(k):
                continue  # unchanged or not applicable ("-" is what zfs reports for N/A)
            if self.is_volume and k in self.FILESYSTEM_ONLY:
                skipped.append(k)
                continue
            if k in self.READ_ONLY_AFTER_CREATE:
                skipped.append(f"{k} (fixed at creation)")
                continue
            props[k] = v
        if skipped:
            self.app.notify(f"Skipped: {', '.join(skipped)}", severity="warning")
        self.dismiss(props)


class BtrfsCreateSubvolModal(EscModal):   # → dict | None
    def __init__(self, mount_roots: list[str]):
        super().__init__()
        self.mount_roots = mount_roots

    def compose(self) -> ComposeResult:
        default_root = self.mount_roots[0] if self.mount_roots else "/mnt/btrfs"
        with Container(id="modal-box-wide"):
            yield Label("🌿 Create Btrfs Subvolume", classes="modal-title")
            yield Label("Parent Btrfs Mount Root:")
            yield Input(value=default_root, id="bt-c-root")

            yield Label("Subvolume Name / Relative Path (e.g. @pgdata or apps/immich):")
            yield Input(value="", placeholder="@pgdata", id="bt-c-name")

            yield Label("Optional Mountpoint Path (mounts immediately after creation):")
            yield Input(value="", placeholder="/mnt/pgdata", id="bt-c-mp")

            with Horizontal(classes="modal-buttons"):
                yield Button("Create Subvolume", variant="success", id="create")
                yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel":
            self.dismiss(None)
            return
        root = os.path.expanduser(self.query_one("#bt-c-root", Input).value.strip())
        name = self.query_one("#bt-c-name", Input).value.strip()
        mp = self.query_one("#bt-c-mp", Input).value.strip()
        if root and name:
            self.dismiss({
                "root": root,
                "name": name,
                "mountpoint": os.path.expanduser(mp) if mp else "",
            })


class BtrfsEditTuneModal(EscModal):   # → dict | None
    def __init__(self, target_path: str):
        super().__init__()
        self.target_path = target_path

    def compose(self) -> ComposeResult:
        preset_opts = [(v["label"], k) for k, v in BTRFS_TUNING_PRESETS.items()]
        with Container(id="modal-box-wide"):
            yield Label(f"🛠️ Edit Btrfs Properties, Mountpoint & Tuning: {self.target_path}", classes="modal-title")

            yield Label("Workload Tuning Preset:")
            yield Select(preset_opts, prompt="Select workload preset...", allow_blank=True, id="bt-preset")

            yield Label("Btrfs Property (e.g. compression, ro, label):")
            yield Input(value="compression", id="bt-prop-key")

            yield Label("Property Value (e.g. zstd:3, lzo, zlib, true, false):")
            yield Input(value="zstd:3", id="bt-prop-val")

            yield Label("Mountpoint Path (leave blank to only apply property):")
            yield Input(value="", placeholder="/mnt/subvol-target", id="bt-mountpoint")

            yield Label("Mount Options (for mount/fstab):")
            yield Input(value="noatime,compress=zstd:3", id="bt-mount-opts")

            yield Checkbox("Persist mount entry in /etc/fstab", value=False, id="bt-fstab")
            yield Label("A backup copy is kept as /etc/fstab.bak-backupmanager-<date>.", classes="check-hint")

            with Horizontal(classes="modal-buttons"):
                yield Button("Apply Btrfs Settings", variant="primary", id="save")
                yield Button("Cancel", id="cancel")

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id == "bt-preset" and not sel_empty(event.value):
            preset = BTRFS_TUNING_PRESETS.get(str(event.value))
            if preset:
                self.query_one("#bt-mount-opts", Input).value = preset["mount_opts"]
                pr = preset["props"]
                if "nodatacow" in pr:
                    self.query_one("#bt-prop-key", Input).value = "nodatacow"
                    self.query_one("#bt-prop-val", Input).value = "true"
                elif "compression" in pr:
                    self.query_one("#bt-prop-key", Input).value = "compression"
                    self.query_one("#bt-prop-val", Input).value = pr["compression"]

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel":
            self.dismiss(None)
            return

        prop_key = self.query_one("#bt-prop-key", Input).value.strip()
        prop_val = self.query_one("#bt-prop-val", Input).value.strip()
        mp = self.query_one("#bt-mountpoint", Input).value.strip()
        m_opts = self.query_one("#bt-mount-opts", Input).value.strip() or "defaults"
        persist = self.query_one("#bt-fstab", Checkbox).value

        props: dict[str, str] = {}
        if prop_key and prop_val:
            props[prop_key] = prop_val

        self.dismiss({
            "props": props,
            "mountpoint": os.path.expanduser(mp) if mp else "",
            "mount_opts": m_opts,
            "persist_fstab": persist,
        })


class RemoteRemovalModal(EscModal):   # → str | None
    def __init__(self, deps: dict):
        super().__init__()
        self.deps = deps
        self.remote = deps["remote"]
        self.mounts = deps["mounts"]
        self.syncs = deps["syncs"]
        self.restic = deps.get("restic", [])
        self.backups = deps.get("backups", [])
        self.kept = [f"Backrest plan {j.get('plan_id') or j.get('name')}" for j in deps.get("backrest", [])] + \
            [f"config backup {j.get('name')}" for j in deps.get("cfgbak", [])]

    def compose(self) -> ComposeResult:
        with Container(id="modal-box-wide"):
            yield Label(f"🗑️ Remove Rclone Remote: {self.remote}", classes="modal-title")
            yield Label(
                f"This will delete [bold]{self.remote}[/bold] from your rclone configuration (`rclone config delete`)."
            )
            if self.kept:
                yield Label(f"\n[bold yellow]⚠️ These back up to {self.remote} and will fail from then on (they aren't "
                            "removed; give them another place first):[/bold yellow]\n" +
                            "\n".join(f"  • {k}" for k in self.kept))

            if self.mounts or self.syncs or self.restic or self.backups:
                yield Label(
                    f"\n[bold yellow]⚠️ Found Dependent Configurations Using {self.remote}:[/bold yellow]"
                )
                if self.mounts:
                    yield Label(f"[bold]Systemd Mount Services ({len(self.mounts)}):[/bold]")
                    for m in self.mounts:
                        svc = m.get("unit_name") or f"rclone-mount-{m['name']}.service"
                        yield Label(f"  • {svc} ({m['remote']} → {m['mount_point']})")

                if self.syncs:
                    yield Label(f"\n[bold]Sync jobs using it ({len(self.syncs)}):[/bold]")
                    for _, s in self.syncs:
                        lbl = f"[{s['label']}] " if s.get("label") else ""
                        arrow = "↔" if s.get("mode") == "bisync" else "→"
                        yield Label(f"  • {lbl}{s['source']} {arrow} {s['dest']}")

                if self.restic:
                    yield Label(f"\n[bold]Restic Backup Jobs ({len(self.restic)}):[/bold]")
                    for rj in self.restic:
                        yield Label(f"  • restic-backup-{rj['name']} ({rj['source']} → {rj['repo']})")

                if self.backups:
                    yield Label(f"\n[bold]Kopia / Tar Backup Jobs ({len(self.backups)}):[/bold]")
                    for bj in self.backups:
                        yield Label(f"  • {backup_unit_base(bj['engine'], bj['name'])} ({bj['source']} → {bj['repo']})")

                yield Label(
                    "\nWould you also like to remove these dependent mount services, sync mappings, and Restic jobs?"
                )
            elif not self.kept:
                yield Label(
                    "\n[green]No mount services, sync mappings, or Restic jobs reference this remote.[/green]"
                )

            with Horizontal(classes="modal-buttons"):
                if self.mounts or self.syncs or self.restic or self.backups:
                    yield Button(
                        "Remove Remote + Clean Dependents",
                        variant="error",
                        id="remove-cascade",
                    )
                    yield Button(
                        "Remove Remote Only",
                        variant="warning",
                        id="remove-only",
                    )
                else:
                    yield Button("Confirm Remove Remote", variant="error", id="remove-only")
                yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "remove-cascade":
            self.dismiss("cascade")
        elif event.button.id == "remove-only":
            self.dismiss("only")
        else:
            self.dismiss(None)


class SshKeyWizardModal(EscModal):   # → dict | None
    def __init__(self, existing_keys: list[dict], target: str = "", port: str = "22"):
        super().__init__()
        self.existing_keys = existing_keys
        self.target = target
        self.port = port

    def compose(self) -> ComposeResult:
        with Container(id="modal-box-wide"):
            yield Label("🔑 SSH Key & Remote Host Setup (for Rclone SFTP/SSH)", classes="modal-title")

            if self.existing_keys:
                yield Label(f"[bold green]✅ Found {len(self.existing_keys)} Local SSH Key Pair(s) in ~/.ssh:[/bold green]")
                options = [
                    (f"{k['name']} ({k['key_type']}) — {k['comment'] or k['pub_path']}", k["pub_path"])
                    for k in self.existing_keys
                ]
                yield Select(options, value=options[0][1], allow_blank=False, id="ssh-key-select")
                yield Checkbox(
                    "Generate a brand-new Ed25519 SSH key pair instead",
                    value=False,
                    id="ssh-gen-new",
                )
            else:
                yield Label(
                    "[bold yellow]⚠️ No SSH key pair found in ~/.ssh.[/bold yellow]\n"
                    "This wizard will generate a new Ed25519 key pair (`~/.ssh/id_ed25519`) first."
                )
                yield Checkbox(
                    "Generate new Ed25519 SSH key pair (~/.ssh/id_ed25519)",
                    value=True,
                    disabled=True,
                    id="ssh-gen-new",
                )

            yield Label("\nNew Key Filename (if generating new, inside ~/.ssh/):")
            yield Input(value="id_ed25519", placeholder="id_ed25519", id="ssh-key-name")

            yield Label("\nRemote SSH Target(s) — `user@host`, or several separated by commas "
                        "(`user@host:port` allowed; no user = your login name):")
            yield Input(value=self.target, placeholder="user@192.168.1.50", id="ssh-target")

            yield Label("Default SSH Port (for targets without :port):")
            yield Input(value=self.port, placeholder="22", id="ssh-port")

            yield Label("[dim]Once the key works you'll be asked whether to create an rclone remote for this host.[/dim]")

            with Horizontal(classes="modal-buttons"):
                yield Button("Run SSH Key Setup & Sync to Remote", variant="success", id="run-ssh")
                yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel":
            self.dismiss(None)
            return

        gen_new = self.query_one("#ssh-gen-new", Checkbox).value
        key_name = self.query_one("#ssh-key-name", Input).value.strip() or "id_ed25519"
        target = self.query_one("#ssh-target", Input).value.strip()
        port = self.query_one("#ssh-port", Input).value.strip() or "22"

        selected_pub = ""
        if self.existing_keys and not gen_new:
            sel = self.query_one("#ssh-key-select", Select)
            if not sel_empty(sel.value):
                selected_pub = str(sel.value)

        self.dismiss({
            "gen_new": gen_new,
            "key_name": key_name,
            "selected_pub": selected_pub,
            "target": target,
            "port": port,
        })


class ResticJobModal(EscModal):   # → dict | None
    SCHEDULE_PRESETS = [
        ("Daily at 2:00 AM (*-*-* 02:00:00)", "*-*-* 02:00:00"),
        ("Hourly (hourly)", "hourly"),
        ("Every 6 Hours (*-*-* 00/6:00:00)", "*-*-* 00/6:00:00"),
        ("Weekly — Sunday 3:00 AM (Sun *-*-* 03:00:00)", "Sun *-*-* 03:00:00"),
        ("Manual Only (no systemd timer)", "manual"),
        ("Custom OnCalendar expression (edit below)", "CUSTOM"),
    ]

    def __init__(self, existing: dict | None = None, prefill: dict | None = None, notice: str = ""):
        super().__init__()
        self.existing = existing
        self.prefill = prefill
        self.notice = notice
        src = prefill if (prefill and "pre_steps" in prefill) else (existing or {})
        self.draft = {"pre_steps": [dict(x) for x in src.get("pre_steps") or []],
                      "pre_strict": bool(src.get("pre_strict"))}
        self.adv = {k: src[k] for k in adv_keys(src, "restic") if k in src}     # (⚙️ Advanced…)
        self.known: dict[str, str] = dict(src.get("extra_known") or {})      # repository picked from 'already in use' → its password file

    def compose(self) -> ComposeResult:
        j = self.prefill or self.existing or {}
        cur_sched = j.get("schedule", "*-*-* 02:00:00")
        preset_values = {val for _, val in self.SCHEDULE_PRESETS if val != "CUSTOM"}
        initial_preset = cur_sched if cur_sched in preset_values else "CUSTOM"

        with Container(id="modal-box-wide"):
            yield Label(
                f"🛡️ Edit Restic Backup Job: {j.get('name')}" if self.existing
                else ("📥 Import Existing Restic Repository" if self.prefill and not self.prefill.get("_new")
                      else "🛡️ Create Restic Backup Job & Schedule"),
                classes="modal-title",
            )
            if self.notice:
                yield Label(f"[bold red]⚠️ {self.notice}[/bold red]")

            yield Label("Job Slug (e.g. documents):")
            yield Input(value=j.get("name", ""), placeholder="documents", id="r-name", disabled=bool(self.existing))

            yield Label("Folders to back up (one per line — all go into the same snapshot):")
            yield TextArea("\n".join(job_sources(j)), id="r-src", classes="form-paths")
            with Horizontal(classes="toolbar"):
                yield Button("📂 Browse & Add Folders…", variant="primary", id="r-src-add")
                yield Label("[dim]Each folder needs its own .sync marker (ticked below).[/dim]", classes="inline-chk")

            yield Label("Where to back up — press 📍 Choose… (a folder or USB drive, a cloud remote, an SSH server, "
                        "or a repository you already use); typing works too:")
            with Horizontal(classes="form-browse-row"):
                yield Input(value=j.get("repo", ""), placeholder="press 📍 Choose…  (or rclone:remote:path, "
                            "/mnt/usb/restic, sftp:user@host:/path)", id="r-repo")
                yield Button("📍 Choose…", variant="primary", id="r-repo-pick")
            if not self.existing:
                yield Label("Also back up to (optional — the same folders go to each place, every run; each keeps "
                            "its own history, and one that fails doesn't stop the others):")
                yield TextArea("\n".join(j.get("extra_new") or []), id="r-extra", classes="form-paths")
                with Horizontal(classes="toolbar"):
                    yield Button("➕ Add Another Destination…", id="r-extra-pick")
                    yield Label("[dim]One per line. More can be added later: 🗂️ Destinations.[/dim]",
                                classes="inline-chk")

            yield Label("Schedule Preset:")
            yield Select(
                self.SCHEDULE_PRESETS,
                value=initial_preset,
                allow_blank=False,
                id="r-sched-preset",
            )

            yield Label("Systemd OnCalendar Expression (or 'manual'):")
            yield Input(value=cur_sched, placeholder="*-*-* 02:00:00", id="r-sched-custom")
            yield Checkbox("▶ Run on this schedule (timer on) — untick to run it only by hand for now",
                           value=bool(j.get("timer_enabled", True)), id="r-timer")

            with Horizontal(classes="form-row"):
                with Vertical(classes="form-col"):
                    yield Label("Keep Daily Snapshots:")
                    yield Input(value=str(j.get("keep_daily", 7)), id="r-daily")
                with Vertical(classes="form-col"):
                    yield Label("Keep Weekly Snapshots:")
                    yield Input(value=str(j.get("keep_weekly", 4)), id="r-weekly")
                with Vertical(classes="form-col"):
                    yield Label("Keep Monthly Snapshots:")
                    yield Input(value=str(j.get("keep_monthly", 6)), id="r-monthly")
                with Vertical(classes="form-col"):
                    yield Label("Keep Yearly (0 = none):")
                    yield Input(value=str(j.get("keep_yearly", 0) or 0), id="r-yearly")
            if j.get("keep_hourly") or j.get("keep_last") or j.get("converted_from"):
                # (a job converted from a Backrest plan keeps its hourly / "last N" rules: shown so they can be seen
                # and changed — other jobs don't need them)
                with Horizontal(classes="form-row"):
                    with Vertical(classes="form-col"):
                        yield Label("Keep Hourly (0 = none):")
                        yield Input(value=str(j.get("keep_hourly", 0) or 0), id="r-hourly")
                    with Vertical(classes="form-col"):
                        yield Label("Keep the Last N (0 = none, -1 = every snapshot):")
                        yield Input(value=str(j.get("keep_last", 0) or 0), id="r-last")

            yield Label("Leave out (one per line — a name, a path or a pattern, e.g. *.tmp, node_modules, Downloads/*.iso):")
            yield TextArea("\n".join(excl_list(j.get("excludes", "*.tmp,*.part,*~"))), id="r-excludes",
                           classes="form-paths")

            yield Label("Repository Password File Path (leave blank to auto-generate in ~/.config/backupmanager/restic-secrets/):")
            yield Input(value=j.get("password_file", ""), placeholder="Auto-managed secure keyfile", id="r-passfile")

            yield Label("Repository Password (needed for an existing repository; blank = keep current, "
                        "or generate one for a brand-new repository):")
            yield Input(value="", password=True, placeholder="Leave blank unless setting a specific passphrase", id="r-rawpass")
            yield Label(PASSWORD_AGAIN_LABEL)
            yield Input(value="", password=True, placeholder="Not needed for an existing repository", id="r-rawpass2")

            yield Checkbox(
                "Existing repository — import it",
                value=bool(j.get("import_existing")),
                id="r-import",
            )
            yield Label("[dim]   Never initialises a new repository; enter the repository's existing password above.[/dim]")
            yield Checkbox("Ensure a .sync safety marker exists in every source folder", value=True, id="r-marker")
            yield Checkbox("🔓 Always remove stale locks before each backup, prune and check (safe: only locks whose "
                           "process is gone or that are older than 30 minutes) — on every destination",
                           value=bool((j.get("limits") or {}).get("auto_unlock")), id="r-unlock")

            if self.existing and len(restic_repos(self.existing)) > 1:
                yield Label("[bold]Destinations[/bold] — untick one to stop backing up there for now (its backups and "
                            "settings stay; tick it again any time). ✂️ Split (Enter on the job) makes one its own job.")
                was_on = (self.prefill or {}).get("dest_on")   # the form reopened after a problem: as you left it
                for i, r in enumerate(restic_repos(self.existing)):
                    yield Checkbox(f"{i + 1}. {r['repo']}" + (f"   (was '{r['merged_from']}')" if r.get("merged_from")
                                                             else "") + ("   — append-only" if r.get("append_only")
                                                                         else ""),
                                   value=(bool(was_on[i]) if was_on and i < len(was_on) else not r.get("disabled")),
                                   id=f"r-dest-{i}")

            yield Label("Before each backup (database dumps, commands):")
            with Horizontal(classes="toolbar"):
                yield Button("🗄️ Pre-backup Steps / Detect Databases…", variant="primary", id="r-presteps")
                yield Label(presteps_summary(self.draft["pre_steps"], self.draft["pre_strict"]), id="r-presteps-status",
                            classes="inline-chk")

            with Horizontal(classes="toolbar"):
                yield Button("⚙️ Advanced…", id="r-advanced")
                yield Label(adv_summary(self.adv, "restic", {}), id="r-adv-status", classes="inline-chk")

            with Horizontal(classes="modal-buttons"):
                yield Button("Save & Initialize Backup Job", variant="success", id="save")
                yield Button("Cancel", id="cancel")

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id == "r-sched-preset" and not sel_empty(event.value):
            val = str(event.value)
            if val != "CUSTOM":
                self.query_one("#r-sched-custom", Input).value = val

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "cancel":
            self.dismiss(None)
            return
        if event.button.id == "r-src-add":
            add_folder_to_textarea(self, self.query_one("#r-src", TextArea))
            return
        if event.button.id in ("r-repo-pick", "r-extra-pick"):
            main = event.button.id == "r-repo-pick"
            name = self.query_one("#r-name", Input).value.strip() or "backup"
            have = {self.query_one("#r-repo", Input).value.strip()} | (
                set() if self.existing else set(self.query_one("#r-extra", TextArea).text.split()))

            def picked(loc: str, known: dict | None) -> None:
                if known and known.get("password_file"):
                    self.known[loc] = known["password_file"]
                if main:
                    self.query_one("#r-repo", Input).value = loc
                    if known:       # a repository already in use: same password, never initialise it again
                        if known.get("password_file"):
                            self.query_one("#r-passfile", Input).value = known["password_file"]
                        self.query_one("#r-import", Checkbox).value = True
                else:
                    ta = self.query_one("#r-extra", TextArea)
                    ta.text = "\n".join([x for x in ta.text.splitlines() if x.strip()] + [loc])
            self.app._pick_backup_location("restic", name, picked, {x for x in have if x})  # type: ignore[attr-defined]
            return
        if event.button.id == "r-advanced":
            def chosen(v: dict | None) -> None:
                if v is not None:
                    self.adv.update(adv_from(v))
                    self.query_one("#r-adv-status", Label).update(adv_summary(self.adv, "restic", {}))
            self.app.push_screen(FormModal("⚙️ Advanced", adv_fields(self.adv, "restic", {}), "Use These", "primary", adv_problem), chosen)
            return
        if event.button.id == "r-presteps":
            draft = {"name": self.query_one("#r-name", Input).value.strip() or "new-job",
                     "sources": parse_source_lines(self.query_one("#r-src", TextArea).text), **self.draft}

            def changed() -> None:
                self.draft = {"pre_steps": draft["pre_steps"], "pre_strict": bool(draft.get("pre_strict"))}
                self.query_one("#r-presteps-status", Label).update(
                    presteps_summary(self.draft["pre_steps"], self.draft["pre_strict"]))
                src = self.query_one("#r-src", TextArea)     # a dump folder added to the job: show it here
                if draft.get("sources") and parse_source_lines(src.text) != draft["sources"]:
                    src.text = "\n".join(draft["sources"])

            self.app._presteps_dialog("restic", draft, changed)  # type: ignore[attr-defined]
            return
        if event.button.id != "save":
            return

        name = self.query_one("#r-name", Input).value.strip().replace(" ", "-")
        if not self.existing:
            # a new job: a name the scripts can use safely, and never one already taken — saving it would
            # silently turn the other job into this one
            name = sanitize_slug(name)
            if len(name) > 100:   # (its script, unit and log names add ~40: too long crashed the save)
                self.app.notify("That name is too long — 100 characters at most.", severity="error", timeout=8)
                return
            if name and name in taken_job_names(self.app.state):
                self.app.notify(name_taken_note(self.app.state, name), severity="error", timeout=12)
                return
        sources = parse_source_lines(self.query_one("#r-src", TextArea).text)
        problem = sources_problem(sources)
        if problem:
            self.app.notify(problem, severity="error", timeout=10)
            return
        source = sources[0]
        repo = self.query_one("#r-repo", Input).value.strip()
        if ":" not in repo:
            repo = os.path.expanduser(repo)
        schedule = self.query_one("#r-sched-custom", Input).value.strip() or "manual"
        if not name or not repo:
            self.app.notify("The job needs a name (letters or digits)." if not name else "Where should the backups go? "
                            "Fill in the repository.", severity="error", timeout=10)
            return
        more = [] if self.existing else [x.strip() for x in self.query_one("#r-extra", TextArea).text.splitlines()]
        # (an existing job's own address isn't refused: changing its schedule must stay possible — the Doctor says it)
        keys = [repo_key(x) for x in [repo, *more] if x]
        if len(set(keys)) < len(keys):
            self.app.notify("Two of the destinations are the same place (written another way).", severity="error", timeout=10)
            return
        news = [x for x in [repo, *more] if x and x != (self.existing or {}).get("repo")]
        why = next((w for w in map(dest_path_problem, news) if w), None) or oncalendar_problem(schedule)
        if why:
            self.app.notify(why, severity="error", timeout=12)
            return
        excludes = excl_text(self.query_one("#r-excludes", TextArea).text.splitlines())
        custom_pass_file = self.query_one("#r-passfile", Input).value.strip()
        raw_pass = self.query_one("#r-rawpass", Input).value
        why = password_file_problem(custom_pass_file) or \
            typed_password_problem(raw_pass, self.query_one("#r-import", Checkbox).value or bool(self.existing)) or \
            password_again_problem(raw_pass, self.query_one("#r-rawpass2", Input).value, self.query_one("#r-import", Checkbox).value)
        if why:
            self.app.notify(why, severity="error", timeout=12)
            return
        create_marker = self.query_one("#r-marker", Checkbox).value
        import_existing = self.query_one("#r-import", Checkbox).value

        if import_existing and not raw_pass:
            pf = custom_pass_file or (self.existing or {}).get("password_file", "")
            if pf and path_look(pf) == "?":
                self.app.notify(cant_look_text(pf) + ".", severity="error", timeout=8)
                return
            if not pf or not path_look(pf):
                self.app.notify("Importing an existing repository needs its password (or an existing password file).",
                                severity="error", timeout=8)
                return

        # (a typo must never quietly reset the others to defaults — the next run would delete what they kept)
        vals = {}
        extra = [("r-hourly", "Hourly", "0"), ("r-last", "the Last N", "0")] if self.query("#r-hourly") else []
        # ("what", never "name": that's the job's, saved below — every job came out called "Yearly")
        for fid, what, dflt in (("r-daily", "Daily", "7"), ("r-weekly", "Weekly", "4"), ("r-monthly", "Monthly", "6"),
                                ("r-yearly", "Yearly", "0"), *extra):
            raw = self.query_one(f"#{fid}", Input).value.strip() or dflt
            try:
                vals[fid] = int(raw)
            except ValueError:
                vals[fid] = None
            if vals[fid] is None or vals[fid] < -1:
                self.app.notify(f"Keep {what}: a whole number (0 = none, -1 = keep all) — nothing was saved.",
                                severity="error", timeout=10)
                return
        keep_daily, keep_weekly, keep_monthly, keep_yearly = (vals["r-daily"], vals["r-weekly"], vals["r-monthly"],
                                                              vals["r-yearly"])

        if not any(vals.values()):
            self.app.notify("Every keep number is 0, so there's no rule for which backups to keep. Set at least one — or "
                            "-1 to keep them all.", severity="error", timeout=10)
            return

        dest_on = None
        if self.existing and len(restic_repos(self.existing)) > 1:
            dest_on = [self.query_one(f"#r-dest-{i}", Checkbox).value for i in range(len(restic_repos(self.existing)))]
            if not any(dest_on):
                self.app.notify("Keep at least one destination switched on (or turn the job's timer off instead).",
                                severity="error", timeout=8)
                return
        if name and source and repo:
            self.dismiss({
                "dest_on": dest_on,
                "timer_enabled": self.query_one("#r-timer", Checkbox).value,
                "name": name,
                "source": source,
                "sources": sources,
                "repo": repo,
                "schedule": schedule,
                "keep_daily": keep_daily,
                "keep_weekly": keep_weekly,
                "keep_monthly": keep_monthly,
                "keep_yearly": keep_yearly,
                **({"keep_hourly": vals["r-hourly"], "keep_last": vals["r-last"]} if extra else {}),
                "excludes": excludes,
                "custom_pass_file": custom_pass_file,
                "raw_pass": raw_pass,
                "create_marker": create_marker,
                "import_existing": import_existing,
                "auto_unlock": self.query_one("#r-unlock", Checkbox).value,
                "pre_steps": self.draft["pre_steps"],
                "pre_strict": self.draft["pre_strict"],
                "adv": dict(self.adv),
                "extra_new": [] if self.existing else [
                    x.strip() if ":" in x else os.path.expanduser(x.strip())
                    for x in self.query_one("#r-extra", TextArea).text.splitlines() if x.strip() and x.strip() != repo],
                "extra_known": dict(self.known),
            })


class ResticDestinationsModal(EscModal):   # → dict | None
    """Lists a backup job's destinations (Restic/Borg/Kopia repositories or Tar folders/remotes).

    Returns {"action": "add"} / {"action": "remove", "index": i}.
    """

    def __init__(self, job: dict, kind: str = "restic"):
        super().__init__()
        self.job = job
        self.kind = kind
        self.repos = restic_repos(job)

    def compose(self) -> ComposeResult:
        with Container(id="modal-box-wide"):
            yield Label(f"🗂️ Backup Destinations — {self.job['name']}", classes="modal-title")
            if self.kind == "tar":
                yield Label("Every run writes a fresh archive of the same folders to each destination below, one "
                            "after another, and keeps the last N archives in each. One that fails doesn't stop the "
                            "others. The first one is the job's main destination (change it with Edit).")
            else:
                yield Label("Every run backs the same folders up to each repository below, one after another. "
                            "Each repository keeps its own password and its own history; one that fails doesn't "
                            "stop the others. The first one is the job's main repository (change it with Edit).")
            yield DataTable(id="rd-table")
            with Horizontal(classes="modal-buttons"):
                yield Button("+ Add Destination…", variant="success", id="rd-add")
                yield Button("- Remove Selected", variant="error", id="rd-remove")
                yield Button("Close", id="rd-close")

    def on_mount(self) -> None:
        t = self.query_one("#rd-table", DataTable)
        t.add_columns("#", "Repository", "Type", "Password file")
        t.cursor_type = "row"
        for i, r in enumerate(self.repos):
            kind = "main" if i == 0 else "extra"
            if self.kind != "tar":
                kind += " · existing" if r.get("import_existing") else " · created by this job"
            t.add_row(str(i + 1), r["repo"], kind, r.get("password_file") or "-")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        bid = event.button.id
        if bid == "rd-add":
            self.dismiss({"action": "add"})
        elif bid == "rd-remove":
            row = self.query_one("#rd-table", DataTable).cursor_row
            if row is None or row < 1 or row >= len(self.repos):
                self.app.notify("Select an extra destination (row 2 or later) — the main repository is changed "
                                "with Edit.", severity="warning")
                return
            self.dismiss({"action": "remove", "index": row})
        else:
            self.dismiss(None)





# --- ⚡ PAGES BUILT ON FIRST OPEN: start-up only mounts and styles the page you see ---
LAZY_PAGES = os.environ.get("BM_EAGER") != "1"     # BM_EAGER=1 builds every page at start-up (as before)


def _pending_kids(w) -> list:
    """A widget's children before it's mounted (the ones a `with` block in compose() gave it)."""
    return list(getattr(w, "_pending_children", None) or [])


def walk_unmounted(widgets) -> list:
    """Every widget in a composed-but-not-mounted tree, parents before children."""
    out, stack = [], list(widgets)[::-1]
    while stack:
        w = stack.pop()
        out.append(w)
        stack.extend(_pending_kids(w)[::-1])
    return out


class LazyPane(Vertical):
    """A page (view-pane). Its widgets are made at start-up like always, but mounted — and styled, the slow part
    — only the first time the page is shown. Until then app.query_one() still finds them (see the app's
    query_one), and whatever code sets on them (table rows, labels, values) shows up once the page is built."""

    def __init__(self, *children, eager: bool = False, **kw):
        super().__init__(*children, **kw)
        self.eager = eager or not LAZY_PAGES
        self._deferred: list | None = None     # widgets waiting to be mounted
        self.built = False                     # mounted (or being mounted)
        self.ready = False                     # mounted and composed

    async def mount_composed_widgets(self, widgets: list) -> None:
        app = self.app
        index = app.__dict__.setdefault("_lazy_index", {})
        for w in walk_unmounted(widgets):
            if w.id:
                index[w.id] = (w, self)
        if self.eager or self.id == getattr(app, "_first_view", "view-home"):
            self.built = True
            await super().mount_composed_widgets(widgets)
            self.ready = True
            return
        self._deferred = widgets
        try:
            app._compact_pane(self, widgets)    # ≡ Actions… set up now, on the unmounted buttons: no flicker later
        except Exception:  # noqa: BLE001
            pass

    def build(self) -> None:
        """Mount the page's widgets (once). They're in the DOM right away; composing them finishes shortly."""
        if self.built:
            return
        self.built = True
        widgets, self._deferred = self._deferred or [], None
        if not widgets:
            self.ready = True
            return
        done = self.mount_all(widgets)          # in the page now; their own children follow as they compose

        async def finish() -> None:
            await done
            self.ready = True
            self.app._run_mount_waiters()
        self.call_later(finish)

    def all_widgets(self) -> list:
        """The page's widgets, whether it's built yet or not."""
        return list(self.query("*")) if self.built else walk_unmounted(self._deferred or [])


class WorkingModal(ModalScreen[None]):
    """Something that has to finish before the next step, shown while it runs: what it is, how long it's been going,
    what it found so far — and ⏹ Cancel (on_cancel). Closed by the caller (close())."""

    def __init__(self, title: str, intro: str, on_cancel=None):
        super().__init__()
        self.title_text, self.intro, self.on_cancel = title, intro, on_cancel
        self.started = time.time()
        self.status = "Starting…"

    def compose(self) -> ComposeResult:
        with Container(id="modal-box-wide"):
            yield Label(self.title_text, classes="modal-title")
            yield Label(self.intro)
            yield ProgressBar(total=None, show_eta=False, show_percentage=False, id="wm-bar")
            yield Label(self.status, id="wm-status")
            with Horizontal(classes="modal-buttons"):
                yield Button("⏹ Cancel", variant="error", id="wm-cancel")

    def on_mount(self) -> None:
        self.set_interval(1, self._tick)

    def _tick(self) -> None:
        s = int(time.time() - self.started)
        try:
            self.query_one("#wm-status", Label).update(f"{self.status}   ·   {s // 60}:{s % 60:02d} so far")
        except Exception:
            pass

    def update_status(self, text: str) -> None:
        self.status = text
        self._tick()

    def close(self) -> None:
        self._done = True
        self._go()     # (something else is open on top — the command palette, a menu, help: closed as soon as it's back on top)

    def _go(self) -> None:
        # (once: work that's over in a moment closes it before the word that it's open has come, and that closed it again:
        # nothing of it was left, and the whole app stopped)
        if getattr(self, "_done", False) and not getattr(self, "_gone", False) and self.is_attached and self.app.screen is self:
            self._gone = True
            self.dismiss(None)

    def on_screen_resume(self) -> None:
        self._go()

    def on_unmount(self) -> None:
        # (the app closing while it runs: the work is stopped too — never left running behind a closed app)
        if not getattr(self, "_done", False) and self.on_cancel:
            self.on_cancel()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "wm-cancel":
            event.stop()
            event.button.disabled = True
            self.update_status("Cancelling…")
            if self.on_cancel:
                self.on_cancel()
