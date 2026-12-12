    # =========================================================================================
    # --- DISKS & PARTITIONS, local mounts, OWNERSHIP & PERMISSIONS ---
    # =========================================================================================
    def _compose_disks_panes(self) -> ComposeResult:
        with LazyPane(id="view-disks", classes="view-pane"):
            yield Label("Disks, partitions and ZFS volumes. 🛡 = holds the system, boot files or a home folder "
                        "(protected). [bold]Enter on a disk or partition[/bold] for everything you can do with it; the "
                        "buttons ask which device to use. You always see exactly what runs first.", classes="hint")
            with Horizontal(classes="toolbar"):
                yield Button("🔄 Refresh", id="btn-disk-refresh")
                yield Button("📂 Mount (fstab)…", variant="success", id="btn-disk-mount")
                yield Button("🧩 New Partition Table…", variant="warning", id="btn-disk-table")
                yield Button("➕ Add Partition…", variant="primary", id="btn-disk-addpart")
                yield Button("🧹 Format…", variant="warning", id="btn-disk-format")
            with Horizontal(classes="toolbar"):
                yield Button("🗑 Delete Partition…", variant="error", id="btn-disk-delpart")
                yield Button("🧨 Wipe…", variant="error", id="btn-disk-wipe")
                yield Button("🖥 Partition Editor (terminal)", id="btn-disk-editor")
                yield Button("ℹ️ Details", id="btn-disk-info")
            with Horizontal(classes="toolbar"):
                yield Button("🧭 Guided Partitioning…", variant="success", id="btn-disk-guided")
                yield Button("💿 Make a Bootable USB…", variant="primary", id="btn-disk-usb")
                yield Button("☢ NUKE: Zero a Whole Drive…", variant="error", id="btn-disk-nuke")
                yield Button("🗄 New ZFS Pool…", id="btn-disk-zpool")
                yield Button("🌳 New Btrfs Filesystem…", id="btn-disk-mkbtrfs")
            yield Label("", id="disks-summary")
            yield DataTable(id="disks-table")
        with LazyPane(id="view-diskhealth", classes="view-pane"):
            yield Label("Disk health from SMART (the drives' own self-monitoring), and ZFS / Btrfs scrubs (reading "
                        "everything back to find and repair silent corruption). Enter on a disk or pool for tests and "
                        "schedules.", classes="hint")
            yield Label("", id="dh-summary")
            with Horizontal(classes="toolbar"):
                yield Button("🔄 Refresh (sudo)", variant="primary", id="btn-dh-refresh")
                yield Button("🔔 Daily Check & Alerts…", variant="success", id="btn-dh-alerts")
            yield Label("Disks (SMART):", classes="section-header")
            yield DataTable(id="dh-disks")
            yield Label("Scrubs (ZFS pools, Btrfs filesystems):", classes="section-header")
            yield DataTable(id="dh-scrubs")
        with LazyPane(id="view-perms", classes="view-pane"):
            yield Label("Change who owns a file or folder and who may read or change it, with presets for common "
                        "uses. You'll see the commands and how many files they touch before anything changes.",
                        classes="hint")
            with Horizontal(classes="toolbar"):
                yield Label("Path:", classes="inline-chk")
                yield Input(value=str(HOME), placeholder="/path/to/folder or file", id="perm-path")
                yield Button("📂 Browse…", variant="primary", id="btn-perm-browse")
                yield Button("🔍 Show", id="btn-perm-show")
            with Horizontal(classes="toolbar"):
                yield Button("🔐 Apply a Preset…", variant="success", id="btn-perm-apply")
                yield Button("🙋 Make It Mine", variant="primary", id="btn-perm-mine")
            yield TextArea("", id="perm-info", read_only=True)

    # ----- disks page -----
    def refresh_disks_page(self) -> None:
        try:
            self.query_one("#disks-summary", Label).update("⏳ Reading disks…")
        except Exception:
            return
        self._disks_worker(None)

    @work(thread=True, exclusive=True, group="disks")
    def _disks_worker(self, then) -> None:
        devices, err = list_block_devices()
        protected = protected_devices() if devices else {}
        self.call_from_thread(self._disks_loaded, devices, protected, err, then)

    def _disks_loaded(self, devices: list[dict], protected: dict, err: str, then) -> None:
        self.disk_rows, self.disk_protected = devices, protected
        try:
            t = self.query_one("#disks-table", DataTable)
            t.clear()
            for d in devices:
                notes = []
                if d["path"] in protected:
                    notes.append(f"🛡 {protected[d['path']]}")
                if d["stable_kind"] == "kernel" and d["type"] not in ("part",):
                    notes.append("no stable id")
                elif d["stable_kind"] == "by-path" and d["type"] not in ("part",):
                    notes.append("no serial: named by its slot")
                if d["removable"]:
                    notes.append("removable")
                if d["model"]:
                    notes.insert(0, d["model"])
                indent = ("  " * (d["depth"] - 1) + "└ ") if d["depth"] else ""
                t.add_row(indent + d["stable"], d["path"].rsplit("/", 1)[-1], human_size(d["size"]), d["type"],
                          d["fstype"] or "—", d["label"], ", ".join(d["mounts"]), " · ".join(notes))
            msg = err or (f"{len(devices)} device(s); {len({k for k in protected})} protected. Stable names "
                          "(/dev/disk/by-id, /dev/zvol) don't change when disks are added or reordered.")
            self.query_one("#disks-summary", Label).update(msg)
        except Exception:
            pass
        if then:
            then(devices, protected)

    def _disk_selected(self) -> dict | None:
        d = self._table_row("disks-table", getattr(self, "disk_rows", []))
        if not d:
            self.set_status("Select a device first.")
        return d

    @staticmethod
    def _disk_summary(d: dict) -> str:
        bits = [human_size(d["size"]), d["type"], d["fstype"] or "no filesystem"]
        if d["label"]:
            bits.append(f"label '{d['label']}'")
        if d["model"]:
            bits.append(d["model"])
        return f"[bold]{d['stable']}[/bold]\n  = {d['path']} · " + " · ".join(bits)

    def _disk_guarded(self, d: dict, title: str, what: str, extra: list[dict], button: str, go,
                      typed: bool = True, validate_extra=None) -> None:
        block, warn = device_guard(d, getattr(self, "disk_rows", []), getattr(self, "disk_protected", {}))
        if block:
            self._show_text("Can't change a device that's in use", block)
            return
        short = d["path"].rsplit("/", 1)[-1]
        fields: list[dict] = [{"kind": "note", "value": self._disk_summary(d)},
                              {"kind": "note", "value": what}] + extra
        if warn:
            fields += [
                {"kind": "note", "value": f"[bold red]🛡 PROTECTED: {warn}.[/bold red] Going ahead can make this "
                                          "computer unbootable or destroy your files."},
                {"kind": "checkbox", "id": "override", "value": False,
                 "label": "Override the protection — I have a backup and accept the risk"},
            ]
        if typed:
            fields.append({"kind": "input", "id": "confirm", "label": f"Type {short} to confirm:", "value": ""})

        def validate(v: dict) -> str | None:
            if warn and not v.get("override"):
                return "This device is protected — tick the override box if you really mean it."
            if typed and v.get("confirm", "").strip() != short:
                return f"Type {short} exactly to confirm."
            return validate_extra(v) if validate_extra else None

        self.push_screen(FormModal(title, fields, button, "error", validate),
                         lambda v: (go(v) if self._disk_still_same(d) else None) if v else None)

    def _disk_still_same(self, d: dict) -> bool:
        """Right before a disk tool changes anything: the disks are read again — is the kernel name still the SAME
        drive (a USB drive re-plugged while the form was open can get another one's name) and still not in use?
        Said and refused otherwise: nothing is done."""
        rows, _e = list_block_devices()
        now = next((x for x in rows if x["path"] == d["path"]), None)
        why = None
        if not now:
            why = f"{d['path']} isn't there any more."
        elif now["stable"] != d["stable"] or now["size"] != d["size"]:
            why = (f"{d['path']} is a different drive now ({now['stable']}, {human_size(now['size'])}) — was it "
                   "unplugged and another one plugged in?")
        else:
            block, _w = device_guard(now, rows, protected_devices())
            if block:
                why = block
        if why:
            self._show_text("Nothing was done", why + "\n\nOpen the action again to pick the drive afresh.")
            self.refresh_disks_page()
            return False
        return True

    def _fs_options(self) -> list[tuple[str, str]]:
        return [(lbl, t) for lbl, t, _ in MKFS_TYPES]

    def _disk_mkfs_steps(self, fstype: str, dev: str, label: str) -> list[list[str]] | None:
        if fstype == "none":
            return []
        if not self.require_dep_ids([FS_DEP.get(fstype, "e2fsprogs")], f"Format as {fstype}"):
            return None
        return [*wipe_all_steps(dev), ["sudo", *mkfs_command(fstype, dev, label)]]

    @staticmethod
    def _settle_step(dev: str) -> list[str]:
        q = shlex.quote(dev)
        return ["sudo", "sh", "-c", f"partprobe 2>/dev/null; udevadm settle 2>/dev/null; for i in $(seq 40); do "
                                    f"[ -b {q} ] && exit 0; sleep 0.25; done; echo 'The new partition {dev} did not "
                                    "appear.'; exit 1"]

    def _disk_after(self, disk_path: str, want_mount: bool, part_hint: str = "") -> None:
        """Refresh, then offer to mount the new partition (or the formatted device)."""
        def then(devices: list[dict], protected: dict) -> None:
            if not want_mount:
                return
            target = part_hint
            if not target:
                kids = [d for d in devices if d["parent"] == disk_path and d["fstype"]]
                target = kids[-1]["path"] if kids else disk_path
            self._fs_local_form(devices, protected, target)

        self._disks_worker(then)

    def _disk_new_table(self, d: dict) -> None:
        if d["type"] not in ("disk", "zvol"):
            self._show_text("Pick a whole disk", "A partition table goes on a whole disk or ZFS volume, not on "
                                                 f"{d['path']} ({d['type']}).")
            return
        if not self.require_dep_ids(["parted", "sudo"], "Create a partition table"):
            return
        extra = [
            {"kind": "select", "id": "table", "label": "Partition table:", "value": "gpt",
             "options": [("GPT — modern, any size (recommended)", "gpt"),
                         ("MBR / msdos — old BIOS systems, disks under 2 TiB", "msdos")]},
            {"kind": "checkbox", "id": "one", "value": True,
             "label": "Create one partition using the whole disk"},
            {"kind": "select", "id": "fs", "label": "Format that partition as:", "value": "ext4",
             "options": self._fs_options() + [("Don't format", "none")]},
            {"kind": "input", "id": "label", "label": "Filesystem label (optional):", "value": ""},
            {"kind": "checkbox", "id": "mount", "value": True, "label": "Then add it to fstab and mount it"},
        ]

        def go(v: dict) -> None:
            if not self._prime_sudo():
                return
            dev = d["path"]
            steps = [*wipe_all_steps(dev), ["sudo", "parted", "-s", dev, "mklabel", v["table"]]]
            part = ""
            if v["one"]:
                part = partition_path(dev, 1)
                steps += [["sudo", "parted", "-s", "-a", "optimal", dev, "mkpart",
                           "primary" if v["table"] == "msdos" else "data", "1MiB", "100%"],
                          self._settle_step(part)]
                mk = self._disk_mkfs_steps(v["fs"], part, v["label"].strip())
                if mk is None:
                    return
                steps += mk
            ok = self._run_terminal_steps(steps, f"New {v['table'].upper()} partition table on {d['stable']} "
                                                 f"({dev}). Everything on it is erased.")
            self.set_status(f"✅ Partitioned {d['stable']}." if ok else "⚠️ Partitioning stopped — see the terminal output.")
            self._disk_after(dev, ok and v["one"] and v["fs"] != "none" and v["mount"], part)

        self._disk_guarded(d, "🧩 New Partition Table", "[bold red]Erases everything on this device[/bold red] and "
                           "starts a new, empty partition table.", extra, "Erase & Partition", go)

    def _disk_add_partition(self, d: dict) -> None:
        if d["type"] not in ("disk", "zvol"):
            self._show_text("Pick a whole disk", "Select the disk (or ZFS volume) to add a partition to.")
            return
        if not self.require_dep_ids(["parted", "sudo"], "Add a partition") or not self._prime_sudo():
            return
        table, free, parts, err = parted_free_space(d["path"])
        if err:
            self._show_text("Couldn't read the partition table", err)
            return
        if not table:
            self._show_text("No partition table", f"{d['stable']} has no partition table yet — use 🧩 New "
                                                  "Partition Table… first.")
            return
        if not free:
            self._show_text("No free space", f"There's no unpartitioned space left on {d['stable']}.")
            return
        free.sort(key=lambda r: r[1] - r[0], reverse=True)
        opts = [(f"{human_size((b - a) * 1048576)} free, starting at {human_size(a * 1048576)}", str(i))
                for i, (a, b) in enumerate(free)]
        extra = [
            {"kind": "note", "value": f"Partition table: {table.upper()} · {len(parts)} partition(s) now."},
            {"kind": "select", "id": "region", "label": "Free space to use:", "options": opts, "value": "0"},
            {"kind": "input", "id": "size", "label": "Size (e.g. 20G, 512M, or 100% for all of that space):",
             "value": "100%"},
            {"kind": "select", "id": "fs", "label": "Format it as:", "value": "ext4",
             "options": self._fs_options() + [("Don't format", "none")]},
            {"kind": "input", "id": "label", "label": "Filesystem label (optional):", "value": ""},
            {"kind": "checkbox", "id": "mount", "value": True, "label": "Then add it to fstab and mount it"},
        ]

        def check(v: dict) -> str | None:
            size = parse_size_mib(v["size"])
            if size == -1:
                return "Size: use a number with G, M or T (20G, 512M) or 100%."
            a, b = free[int(v["region"])]
            if size is not None and size > (b - a) + 1:
                return f"That's more than the {human_size((b - a) * 1048576)} available there."
            return None

        def go(v: dict) -> None:
            a, b = free[int(v["region"])]
            start = max(1.0, float(int(a + 0.999)))
            size = parse_size_mib(v["size"])
            end = f"{int(start + size)}MiB" if size else f"{b}MiB" if b < float(d["size"]) / 1048576 - 1 else "100%"
            dev = d["path"]
            before = {x["number"] for x in parts}
            ok = self._run_terminal_steps(
                [["sudo", "parted", "-s", "-a", "optimal", dev, "mkpart",
                  "primary" if table == "msdos" else "data", f"{int(start)}MiB", end],
                 ["sudo", "sh", "-c", "partprobe 2>/dev/null; udevadm settle 2>/dev/null; true"]],
                f"Adding a partition to {d['stable']} ({dev}).")
            if not ok:
                self.set_status("⚠️ Adding the partition failed — see the terminal output.")
                return
            _t, _f, now, _e = parted_free_space(dev)
            new = sorted({x["number"] for x in now} - before)
            part = partition_path(dev, new[0]) if new else ""
            if part and v["fs"] != "none":
                mk = self._disk_mkfs_steps(v["fs"], part, v["label"].strip())
                if mk is None:
                    return
                ok = self._run_terminal_steps([self._settle_step(part)] + mk, f"Formatting {part} as {v['fs']}.")
            self.set_status(f"✅ Added {part or 'the partition'}." if ok else "⚠️ Formatting failed.")
            self._disk_after(dev, ok and bool(part) and v["fs"] != "none" and v["mount"], part)

        self._disk_guarded(d, "➕ Add a Partition", "Creates a new partition in unpartitioned space. Existing "
                           "partitions aren't touched.", extra, "Add Partition", go, typed=False,
                           validate_extra=check)

    def _disk_format(self, d: dict) -> None:
        if d["type"] in ("disk", "zvol") and d["children"]:
            self._show_text("This disk has partitions", f"{d['stable']} is partitioned — select the partition to "
                            "format, or use 🧩 New Partition Table… to start over.")
            return
        extra = [
            {"kind": "select", "id": "fs", "label": "Filesystem:", "value": "ext4", "options": self._fs_options()},
            {"kind": "input", "id": "label", "label": "Label (optional):", "value": d["label"]},
            {"kind": "checkbox", "id": "mount", "value": True, "label": "Then add it to fstab and mount it"},
        ]

        def go(v: dict) -> None:
            if not self._prime_sudo():
                return
            mk = self._disk_mkfs_steps(v["fs"], d["path"], v["label"].strip())
            if not mk:
                return
            ok = self._run_terminal_steps(mk, f"Formatting {d['stable']} ({d['path']}) as {v['fs']}.")
            self.set_status(f"✅ Formatted {d['stable']}." if ok else "⚠️ Formatting failed — see the terminal output.")
            self._disk_after(d["parent"] or d["path"], ok and v["mount"], d["path"])

        self._disk_guarded(d, "🧹 Format", "[bold red]Erases everything on it[/bold red] and creates a new, empty "
                           "filesystem.", extra, "Erase & Format", go)

    def _disk_delete_partition(self, d: dict) -> None:
        m = re.search(r"(\d+)$", d["path"])
        if d["type"] != "part" or not d["parent"] or not m:
            self._show_text("Pick a partition", "Select a partition (an indented row) to delete.")
            return
        if not self.require_dep_ids(["parted", "sudo"], "Delete a partition"):
            return

        def go(v: dict) -> None:
            if not self._prime_sudo():
                return
            ok = self._run_terminal_steps([["sudo", "parted", "-s", d["parent"], "rm", m.group(1)],
                                           ["sudo", "sh", "-c", "partprobe 2>/dev/null; udevadm settle 2>/dev/null; true"]],
                                          f"Deleting partition {m.group(1)} of {d['parent']}.")
            self.set_status(f"✅ Deleted {d['path']}." if ok else "⚠️ Deleting failed — see the terminal output.")
            self.refresh_disks_page()

        self._disk_guarded(d, "🗑 Delete Partition", "[bold red]Deletes this partition and everything on it.[/bold red]",
                           [], "Delete Partition", go)

    def _disk_wipe(self, d: dict) -> None:
        mib = d["size"] // 1048576
        extra = [{"kind": "select", "id": "how", "label": "How:", "value": "sig",
                  "options": [("Erase filesystem / partition-table signatures (wipefs — seconds)", "sig"),
                              ("Signatures + zero the first 10 MiB (dd — seconds)", "head"),
                              (f"Zero the whole device with dd ({human_size(d['size'])} — can take hours)", "all")]},
                 {"kind": "note", "value": "[dim]Zeroing makes the old data unrecoverable by normal tools; it is not "
                                           "a certified secure erase for SSDs.[/dim]"}]

        def go(v: dict) -> None:
            if not self._prime_sudo():
                return
            dev = d["path"]
            steps = [*same_disk_guard(d), *wipe_all_steps(dev)]
            if v["how"] == "head":
                steps.append(["sudo", "dd", "if=/dev/zero", f"of={disk_target(d)}", "bs=1M", f"count={min(10, max(1, mib))}",
                              "conv=fsync,nocreat", "status=progress"])
            elif v["how"] == "all":
                steps.append(["sudo", "dd", "if=/dev/zero", f"of={disk_target(d)}", "bs=4M", f"count={d['size']}",
                              "iflag=count_bytes", "conv=fsync,nocreat", "status=progress"])
            ok = self._run_terminal_steps(steps, f"Wiping {d['stable']} ({dev}).")
            self.set_status(f"✅ Wiped {d['stable']}." if ok else "⚠️ Wiping stopped — see the terminal output.")
            self.refresh_disks_page()

        self._disk_guarded(d, "🧨 Wipe", "[bold red]Destroys everything on this device.[/bold red]", extra,
                           "Wipe", go)

    def _disk_editor(self, d: dict) -> None:
        if not self._prime_sudo():
            return
        disk = d["path"] if d["type"] in ("disk", "zvol") else (d["parent"] or d["path"])
        tool = ["sudo", "cfdisk", disk] if shutil.which("cfdisk") else ["sudo", "parted", disk]
        target = next((x for x in getattr(self, "disk_rows", []) if x["path"] == disk), d)

        def go(v: dict) -> None:
            self._run_terminal_steps([tool], f"Opening {tool[1]} on {disk}. Changes are only written when you "
                                             "choose Write (cfdisk) / as you type them (parted).")
            self.refresh_disks_page()

        self._disk_guarded(target, "🖥 Partition Editor", f"Opens [bold]{tool[1]}[/bold] in the terminal for "
                           "anything the buttons don't cover.", [], "Open Editor", go, typed=False)

    # ----- 🧭 guided partitioning -----
    GUIDED_LAYOUTS = [
        ("💾 Data disk — one partition for files (most common)", "data"),
        ("🔌 USB stick / drive shared with Windows & macOS — one exFAT partition", "usb"),
        ("✂️ Several partitions — choose sizes and filesystems", "split"),
        ("🐧 Linux system disk — EFI boot + swap + root (to install or restore a system onto)", "linux"),
        ("🔒 Encrypted data disk — LUKS2 with a passphrase", "crypt"),
    ]

    def _disk_guided(self, d: dict) -> None:
        if d["type"] not in ("disk", "zvol"):
            self._show_text("Pick a whole disk", "Guided partitioning lays out a whole disk — select the disk (not one of "
                                                 f"its partitions; {d['path']} is a {d['type']}).")
            return
        if not self.require_dep_ids(["parted", "sudo"], "Guided partitioning"):
            return
        self.push_screen(FormModal("🧭 Guided Partitioning", [
            {"kind": "note", "value": self._disk_summary(d)},
            {"kind": "select", "id": "layout", "label": "What is this disk for?", "options": self.GUIDED_LAYOUTS,
             "value": "data"},
            {"kind": "note", "value": "[dim]Next you'll pick the details and see the exact plan before anything is "
                                      "written.[/dim]"}], "Next ›", "primary"),
            lambda v: v and self._disk_guided_details(d, v["layout"]))

    def _disk_guided_details(self, d: dict, layout: str) -> None:
        size_g = d["size"] / 1073741824
        fs_opts = self._fs_options()
        linux_fs = [o for o in fs_opts if o[1] in ("ext4", "xfs", "btrfs")]
        fields: list[dict] = []
        if layout == "data":
            fields = [{"kind": "select", "id": "fs", "label": "Filesystem:", "value": "ext4", "options": fs_opts},
                      {"kind": "input", "id": "label", "label": "Label:", "value": "data"},
                      {"kind": "checkbox", "id": "mount", "value": True, "label": "Then add it to fstab and mount it"}]
        elif layout == "usb":
            fields = [{"kind": "select", "id": "fs", "label": "Filesystem:", "value": "exfat", "options": [
                ("exFAT — files of any size; Windows, macOS and Linux", "exfat"),
                ("FAT32 — also very old devices (TVs, car stereos); files up to 4 GB", "vfat")]},
                {"kind": "input", "id": "label", "label": "Label:", "value": "USB"},
                {"kind": "checkbox", "id": "mount", "value": False, "label": "Then add it to fstab and mount it"}]
        elif layout == "split":
            fields = [{"kind": "note", "value": f"The disk is {size_g:.1f} GB. One partition per line: "
                                                "[bold]size filesystem label[/bold] — size like 200G, 512M or "
                                                "[bold]rest[/bold] (only on the last line). Filesystems: ext4, xfs, "
                                                "btrfs, exfat, vfat, ntfs, swap, none."},
                      {"kind": "textarea", "id": "parts", "label": "Partitions:",
                       "value": f"{max(1, int(size_g * 0.5))}G ext4 data\nrest exfat share"},
                      {"kind": "select", "id": "table", "label": "Partition table:", "value": "gpt",
                       "options": [("GPT (recommended)", "gpt"), ("MBR / msdos — old BIOS systems, max 4 partitions",
                                                                  "msdos")]}]
        elif layout == "linux":
            fields = [{"kind": "input", "id": "esp", "label": "EFI boot partition size:", "value": "1G"},
                      {"kind": "input", "id": "swap", "label": "Swap size (0 = no swap partition):",
                       "value": "8G" if size_g > 120 else "2G"},
                      {"kind": "select", "id": "fs", "label": "Root filesystem:", "value": "ext4", "options": linux_fs},
                      {"kind": "note", "value": "[dim]Makes the layout only — install or restore the system onto it "
                                                "afterwards (e.g. with Clonezilla or your distro's installer).[/dim]"}]
        elif layout == "crypt":
            if not self.require_dep_ids(["cryptsetup"], "Encrypted partition"):
                return
            fields = [{"kind": "select", "id": "fs", "label": "Filesystem inside:", "value": "ext4",
                       "options": linux_fs},
                      {"kind": "input", "id": "label", "label": "Name (used for /dev/mapper/<name>):", "value": "secure"},
                      {"kind": "note", "value": "You'll type the passphrase in the terminal (twice to set it, once to "
                                                "unlock for formatting). [bold red]Lose it and the data is gone — there "
                                                "is no recovery.[/bold red]"}]

        def plan_of(v: dict) -> tuple[str, list[tuple[float | None, str, str, str]]] | str:
            """(table, [(size MiB or None = rest, fs, label, flag)]) or an error."""
            if layout in ("data", "usb", "crypt"):
                fs = v["fs"]
                return ("msdos" if layout == "usb" else "gpt",
                        [(None, "luks:" + fs if layout == "crypt" else fs, v.get("label", "").strip(), "")])
            if layout == "linux":
                esp, swap = parse_size_mib(v["esp"]), parse_size_mib(v["swap"]) if v["swap"].strip() != "0" else 0
                if not esp or esp == -1 or swap == -1:
                    return "Sizes look like 1G or 512M."
                parts = [(esp, "vfat", "EFI", "esp")]
                if swap:
                    parts.append((swap, "swap", "swap", ""))
                parts.append((None, v["fs"], "root", ""))
                return "gpt", parts
            parts = []
            lines = [x.split() for x in (v.get("parts") or "").splitlines() if x.strip()]
            for i, bits in enumerate(lines):
                if len(bits) < 2:
                    return f"Line {i + 1}: write size, filesystem and (optional) label."
                size = None if bits[0].lower() in ("rest", "100%") else parse_size_mib(bits[0])
                if size == -1 or (size is None and i != len(lines) - 1):
                    return f"Line {i + 1}: size like 200G / 512M, or 'rest' on the last line only."
                if bits[1] not in {t for _l, t in fs_opts} | {"swap", "none"}:
                    return f"Line {i + 1}: '{bits[1]}' isn't one of ext4, xfs, btrfs, exfat, vfat, ntfs, swap, none."
                parts.append((size, bits[1], " ".join(bits[2:])[:16], ""))
            if not parts:
                return "Add at least one partition."
            if v["table"] == "msdos" and len(parts) > 4:
                return "MBR allows at most 4 partitions — use GPT."
            return v["table"], parts

        def validate(v: dict) -> str | None:
            r = plan_of(v)
            if isinstance(r, str):
                return r
            used = sum(x[0] or 0 for x in r[1]) + 2
            if used > d["size"] / 1048576:
                return f"That adds up to {used / 1024:.1f} GB — more than the {size_g:.1f} GB disk."
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            table, parts = plan_of(v)
            need = {FS_DEP.get(fs.split(":")[-1], "") for _s, fs, _l, _f in parts} - {""}
            if need and not self.require_dep_ids(sorted(need), "Formatting"):
                return
            dev = d["path"]
            steps = [*wipe_all_steps(dev), ["sudo", "parted", "-s", dev, "mklabel", table]]
            plan_txt, start, mkfs = [], 1.0, []
            for n, (size, fs, label, flag) in enumerate(parts, 1):
                end = f"{int(start + size)}MiB" if size else "100%"
                name = "primary" if table == "msdos" else (label or f"part{n}").replace(" ", "_")
                # the type hint makes Windows / macOS recognise FAT / exFAT / NTFS partitions
                hint = {"swap": "linux-swap", "vfat": "fat32", "exfat": "ntfs", "ntfs": "ntfs"}.get(fs, "")
                steps.append(["sudo", "parted", "-s", "-a", "optimal", dev, "mkpart", name,
                              *([hint] if hint else []), f"{int(start)}MiB", end])
                if flag:
                    steps.append(["sudo", "parted", "-s", dev, "set", str(n), flag, "on"])
                part = partition_path(dev, n)
                mkfs.append(self._settle_step(part))
                if fs == "swap":
                    mkfs.append(["sudo", "mkswap", "-L", label or "swap", part])
                elif fs.startswith("luks:"):
                    mapper = re.sub(r"[^A-Za-z0-9_-]", "", label) or "secure"
                    mkfs += [["sudo", "cryptsetup", "luksFormat", "--type", "luks2", part],
                             ["sudo", "cryptsetup", "open", part, mapper],
                             ["sudo", *mkfs_command(fs[5:], f"/dev/mapper/{mapper}", mapper)],
                             ["sudo", "cryptsetup", "close", mapper]]
                elif fs != "none":
                    mkfs.append(["sudo", *mkfs_command(fs, part, label)])
                plan_txt.append(f"  {n}. {human_size(size * 1048576) if size else 'the rest':>10}  "
                                f"{fs.replace('luks:', 'encrypted (LUKS2) + '):<22} {label}"
                                + (" (EFI boot)" if flag == "esp" else ""))
                start += size or 0
            one = len(parts) == 1 and not parts[0][1].startswith("luks:") and parts[0][1] not in ("swap", "none")

            def run(v2: dict) -> None:
                if not self._prime_sudo():
                    return
                ok = self._run_terminal_steps(steps + mkfs, f"Guided partitioning of {d['stable']} ({dev}) — "
                                                            "everything on it is erased.")
                note = ""
                if any(fs.startswith("luks:") for _s, fs, _l, _f in parts):
                    m = re.sub(r"[^A-Za-z0-9_-]", "", parts[0][2]) or "secure"
                    note = (f" Unlock it with: sudo cryptsetup open {partition_path(dev, 1)} {m} — then mount "
                            f"/dev/mapper/{m}.")
                self.set_status((f"✅ Partitioned {d['stable']}." + note) if ok else
                                "⚠️ Stopped — see the terminal output.")
                self._disk_after(dev, ok and one and bool(v.get("mount")), partition_path(dev, 1))

            self._disk_guarded(d, "🧭 Guided Partitioning — the plan",
                               f"[bold red]Erases everything on this disk[/bold red] and creates a new "
                               f"{table.upper()} table:\n" + "\n".join(plan_txt), [], "Erase & Partition", run)

        self.push_screen(FormModal("🧭 " + dict((v, l) for l, v in self.GUIDED_LAYOUTS)[layout].split(" — ")[0],
                                   [{"kind": "note", "value": self._disk_summary(d)}] + fields, "Show the Plan ›",
                                   "primary", validate), go)

    # ----- 💿 bootable USB -----
    def _disk_bootable(self, d: dict) -> None:
        if not is_usb_drive(d):
            self._show_text("Only USB drives", f"{d['stable']} isn't a whole USB drive ({d['type']}, connected via "
                            f"{d.get('tran') or 'an internal bus'}). Bootable images are only written to USB drives, so "
                            "an internal disk can't be overwritten by mistake.")
            return
        isos = []
        for folder in (HOME / "Downloads", HOME, HOME / "ISOs", HOME / "isos", HOME / "Images"):
            try:
                for f in sorted(folder.iterdir()):
                    if f.is_file() and f.suffix.lower() in (".iso", ".img") and str(f) not in isos:
                        isos.append(str(f))
            except OSError:
                pass
        opts = [(f"{Path(f).name} ({human_size(Path(f).stat().st_size)})", f) for f in isos[:40]] + \
               [("Another file (type its path below)", "")]
        extra = [
            {"kind": "select", "id": "iso", "label": "Image to write (.iso / .img found in Downloads and your home):",
             "options": opts, "value": opts[0][1]},
            {"kind": "input", "id": "other", "label": "…or the full path of the image:", "value": ""},
            {"kind": "input", "id": "sha", "label": "SHA-256 from the download page (optional — checked before "
                                                    "writing):", "value": ""},
            {"kind": "checkbox", "id": "verify", "value": True, "label": "Read the USB back afterwards and compare it "
                                                                        "with the image"},
            {"kind": "note", "value": "[dim]Linux and most other .iso images boot when written like this. Windows "
                                      "installer ISOs don't — use Ventoy or WoeUSB for those.[/dim]"},
        ]

        def check(v: dict) -> str | None:
            f = os.path.expanduser(v["other"].strip() or v["iso"])
            if not f or not os.path.isfile(f):
                return "Choose an image file (or type its full path)."
            if os.path.getsize(f) > d["size"]:
                return f"The image ({human_size(os.path.getsize(f))}) is bigger than the drive ({human_size(d['size'])})."
            if v.get("sha", "").strip() and not re.fullmatch(r"[0-9a-fA-F]{64}", v["sha"].strip()):
                return "A SHA-256 is 64 hexadecimal characters."
            return None

        def go(v: dict) -> None:
            if not self._prime_sudo():
                return
            f = os.path.realpath(os.path.expanduser(v["other"].strip() or v["iso"]))
            dev, size = d["path"], os.path.getsize(f)
            steps = []
            if v.get("sha", "").strip():
                steps.append(["sh", "-c", f"echo '>>> Checking the SHA-256…'; echo {shlex.quote(v['sha'].strip().lower())}"
                                          f"'  '{shlex.quote(f)} | sha256sum -c - || {{ echo '❌ The image doesn't "
                                          "match the SHA-256 — download it again. Nothing was written.'; exit 1; }"])
            # (after the SHA-256 check, which can take minutes: still the same drive? — and written by its own name)
            steps += [*same_disk_guard(d), *wipe_all_steps(dev),
                      ["sudo", "dd", f"if={f}", f"of={disk_target(d)}", "bs=4M", "conv=fsync,nocreat", "oflag=direct",
                       "status=progress"],
                      ["sync"]]
            if v.get("verify"):
                steps.append(["sudo", "sh", "-c", f"echo '>>> Verifying…'; cmp -n {size} {shlex.quote(f)} "
                                                  f"{shlex.quote(dev)} && echo '✅ The USB matches the image.'"])
            ok = self._run_terminal_steps(steps, f"Writing {Path(f).name} to {d['stable']} ({dev}).")
            self.set_status(f"✅ {d['stable']} is ready to boot from." if ok else "⚠️ Stopped — see the terminal output.")
            self.refresh_disks_page()

        self._disk_guarded(d, "💿 Make a Bootable USB", "[bold red]Erases everything on this drive[/bold red] and "
                           "writes the image to it.", extra, "Erase & Write", go, validate_extra=check)

    # ----- ☢ nuke -----
    def _disk_nuke(self, d: dict) -> None:
        block, warn = device_guard(d, getattr(self, "disk_rows", []), getattr(self, "disk_protected", {}))
        if block:
            self._show_text("Can't nuke a drive that's in use", block)
            return
        if warn:
            self._show_text("☢ Refused", f"{warn}.\n\nNUKE never touches a drive that holds this system, its boot "
                            "files or a home folder. (🧨 Wipe… can, with an override, if you really must.)")
            return
        if d["type"] not in ("disk", "zvol", "part"):
            self._show_text("Pick a drive", "Select a drive (or a partition) to zero.")
            return
        short = d["path"].rsplit("/", 1)[-1]
        kids = [x for x in getattr(self, "disk_rows", []) if x.get("parent") == d["path"]]
        inside = "\n".join(f"    • {x['path'].rsplit('/', 1)[-1]}: {human_size(x['size'])} {x['fstype'] or ''} "
                           f"{('“' + x['label'] + '”') if x['label'] else ''}" for x in kids) or \
            (f"    • {d['fstype'] or 'no filesystem'} {d['label']}")
        hours = d["size"] / (150 * 1048576) / 3600
        fields = [
            {"kind": "note", "value": "[bold red on default]☢☢☢  DANGER — THIS DESTROYS EVERYTHING ON THE DRIVE  ☢☢☢"
                                      "[/bold red on default]"},
            {"kind": "note", "value": self._disk_summary(d)},
            {"kind": "note", "value": f"[bold]What's on it now — all of this will be gone for good:[/bold]\n{inside}"},
            {"kind": "note", "value": "[bold red]There is no undo, no recycle bin and no recovery — not with this tool, "
                                      "not with recovery software, not by a data-recovery company.[/bold red]"},
            {"kind": "select", "id": "how", "label": "Method:", "value": "zero", "options": [
                (f"Zeros, one pass (about {max(hours, 0.02):.1f} h at 150 MB/s) — enough for any normal disk", "zero"),
                (f"Random data, then zeros (about {max(2 * hours, 0.04):.1f} h)", "rand"),
                ("SSD / NVMe: discard every block (blkdiscard — seconds; the drive's own erase)", "discard"),
                ("SSD / NVMe: secure discard (blkdiscard --secure — if the drive supports it)", "secure")]},
            {"kind": "checkbox", "id": "verify", "value": False,
             "label": "Read the whole drive back afterwards to prove it's all zeros (takes as long again)"},
            {"kind": "checkbox", "id": "sure", "value": False,
             "label": f"I understand every file on {d['stable']} ({short}) will be destroyed forever"},
            {"kind": "input", "id": "confirm", "label": f"Type {short} to confirm:", "value": ""},
        ]

        def validate(v: dict) -> str | None:
            if not v.get("sure"):
                return "Tick the box to confirm you understand."
            return None if v.get("confirm", "").strip() == short else f"Type {short} exactly to confirm."

        def go(v: dict | None) -> None:
            if not v or not self._disk_still_same(d):
                return
            dev = d["path"]
            steps = [*same_disk_guard(d), *wipe_all_steps(dev)]
            if v["how"] == "rand":
                steps.append(["sudo", "dd", "if=/dev/urandom", f"of={disk_target(d)}", "bs=4M", f"count={d['size']}",
                              "iflag=count_bytes", "conv=fsync,nocreat", "status=progress"])
            if v["how"] in ("zero", "rand"):
                steps.append(["sudo", "dd", "if=/dev/zero", f"of={disk_target(d)}", "bs=4M", f"count={d['size']}",
                              "iflag=count_bytes", "conv=fsync,nocreat", "status=progress"])
            else:
                steps.append(["sudo", "blkdiscard", "-f"] + (["--secure"] if v["how"] == "secure" else []) + [dev])
            if v.get("verify"):
                steps.append(["sudo", "sh", "-c", f"echo '>>> Verifying…'; cmp -n {d['size']} /dev/zero "
                                                  f"{shlex.quote(dev)} && echo '✅ Every byte is zero.'"])

            if not self._prime_sudo():
                return
            ok = self._run_terminal_steps(steps, f"☢ NUKING {d['stable']} ({dev}). Ctrl+C stops it (whatever "
                                                 "was already overwritten stays gone).")
            self.set_status(f"☢ {d['stable']} has been zeroed." if ok else "⚠️ Stopped — see the terminal output.")
            self.refresh_disks_page()

        self.push_screen(FormModal("☢ NUKE — zero a whole drive", fields, "☢ NUKE IT", "error", validate), go)

    # what each button works on: (title, which devices fit, action)
    def _disk_actions(self) -> dict:
        whole = lambda x: x["type"] in ("disk", "zvol")
        part = lambda x: x["type"] == "part"
        anyd = lambda x: x["type"] in ("disk", "zvol", "part")
        return {
            "btn-disk-mount": ("📂 Mount which partition?", lambda x: x["fstype"] and x["fstype"] not in
                               NOT_MOUNTABLE_FS and not x["mounts"],
                               lambda d: self._fs_local_form(self.disk_rows, self.disk_protected, d["path"])),
            "btn-disk-table": ("🧩 New partition table on which disk?", whole, self._disk_new_table),
            "btn-disk-addpart": ("➕ Add a partition to which disk?", whole, self._disk_add_partition),
            "btn-disk-format": ("🧹 Format which device?", lambda x: part(x) or (whole(x) and not x["children"]),
                                self._disk_format),
            "btn-disk-delpart": ("🗑 Delete which partition?", part, self._disk_delete_partition),
            "btn-disk-wipe": ("🧨 Wipe which device?", anyd, self._disk_wipe),
            "btn-disk-editor": ("🖥 Open the partition editor on which disk?", whole, self._disk_editor),
            "btn-disk-info": ("ℹ️ Details of which device?", anyd, self._disk_info),
            "btn-disk-guided": ("🧭 Guided partitioning — which disk?", whole, self._disk_guided),
            "btn-disk-usb": ("💿 Write the bootable image to which USB drive?", is_usb_drive, self._disk_bootable),
            "btn-disk-nuke": ("☢ Which drive should be zeroed?", anyd, self._disk_nuke),
            "btn-disk-zpool": ("🗄 Create a ZFS pool",
                               lambda x: anyd(x) and not (whole(x) and x["children"]), self._disk_zfs_pool),
            "btn-disk-mkbtrfs": ("🌳 Create a Btrfs filesystem",
                                 lambda x: anyd(x) and not (whole(x) and x["children"]), self._disk_btrfs_new),
        }

    def _disk_label(self, d: dict) -> str:
        prot = getattr(self, "disk_protected", {}).get(d["path"])
        bits = [human_size(d["size"]), d["type"], d["fstype"] or "empty"]
        if d["label"]:
            bits.append(f"“{d['label']}”")
        if d["model"]:
            bits.append(d["model"])
        if d["mounts"]:
            bits.append("in use: " + ", ".join(d["mounts"])[:40])
        return (("🛡 " if prot else "") + d["path"].rsplit("/", 1)[-1] + " — " + " · ".join(bits))[:110]

    def _disk_pick(self, title: str, fits, then) -> None:
        def show(devices: list[dict], protected: dict) -> None:
            def busy(x: dict) -> bool:      # mounted, or a disk with a mounted partition
                return bool(x["mounts"]) or any(y["mounts"] for y in devices if y.get("parent") == x["path"])
            cands = [d for d in devices if fits(d) and (title.startswith("ℹ️") or not busy(d))]
            if not cands:
                self._show_text(title.rstrip("?"), "No device fits that action right now.")
                return
            opts = [(self._disk_label(d), d["path"]) for d in cands]
            self.push_screen(FormModal(title, [
                {"kind": "note", "value": "[dim]🛡 = holds the system, boot files or a home folder.[/dim]"},
                {"kind": "select", "id": "dev", "label": "Device:", "options": opts, "value": opts[0][1]}],
                "Next ›", "primary"),
                lambda v: v and then(next(d for d in cands if d["path"] == v["dev"])))
        self._disks_worker(show)      # always fresh, so nothing stale is offered

    def _handle_disks_button(self, bid: str) -> bool:
        if not bid.startswith("btn-disk-"):
            return False
        if bid == "btn-disk-refresh":
            self.refresh_disks_page()
            return True
        if bid in ("btn-disk-zpool", "btn-disk-mkbtrfs"):      # one form: the layout and its disks together
            self._storage_new("zfs" if bid == "btn-disk-zpool" else "btrfs")
            return True
        act = self._disk_actions().get(bid)
        if act:
            self._disk_pick(*act)
        return True

    def _disk_info(self, d: dict) -> None:
        p = getattr(self, "disk_protected", {}).get(d["path"])
        self._show_text(d["stable"], "\n".join(filter(None, [
            f"Stable name:  {d['stable']}" + ("  (no by-id name exists — the kernel name can change!)"
                                              if d["stable_kind"] == "kernel" else
                                              "  (no serial number, so named by the port / slot it's on: stable "
                                              "unless it's moved to another one)" if d["stable_kind"] == "by-path"
                                              else ""),
            f"Kernel name:  {d['path']}", f"Size:         {human_size(d['size'])} ({d['size']} bytes)",
            f"Type:         {d['type']}", f"Filesystem:   {d['fstype'] or '—'}", f"Label:        {d['label']}",
            f"UUID:         {d['uuid']}", f"Model:        {d['model']}", f"Serial:       {d['serial']}",
            f"Connection:   {d['tran']}" if d["tran"] else "", f"Mounted at:   {', '.join(d['mounts']) or '—'}",
            f"🛡 Protected:  {p}" if p else "",
        ])))

    # ----- Enter on a device: everything that fits it -----
    def _disk_row_menu(self) -> list:
        d = self._table_row("disks-table", getattr(self, "disk_rows", []))
        if not d:
            return []
        whole, part = d["type"] in ("disk", "zvol"), d["type"] == "part"
        rows = getattr(self, "disk_rows", [])
        family_mounts = [m for x in rows if x["path"] == d["path"] or x.get("parent") == d["path"] for m in x["mounts"]]
        prot = getattr(self, "disk_protected", {}).get(d["path"])
        fs = d["fstype"] or ""
        it: list = []
        # what it already is comes first: its home page (pool, Btrfs, VM disk, encrypted) — then setting it up,
        # then the destructive tools last
        if fs == "zfs_member":
            it.append(("🗄 It's part of a ZFS pool — open ZFS Pools", lambda: self._switch_to_view("view-zfs")))
        if d["type"] == "zvol":
            it.append(("🗄 It's a ZFS volume — open ZFS datasets (snapshots, replicate, limits)",
                       lambda: self._switch_to_view("view-zfs")))
        if fs == "btrfs":
            it.append(("🌳 It's Btrfs — open Btrfs (snapshots, subvolumes)", lambda: self._switch_to_view("view-btrfs")))
        if fs == "crypto_LUKS":
            it.append(("🔓 Unlock it (encrypted — asks for the passphrase)…", lambda: self._disk_luks_open(d)))
            it.append(("💾 Back up its encryption header…", lambda: self._disk_luks_header(d)))
        it.append(("ℹ️ Details", lambda: self._disk_info(d)))
        if fs and fs not in NOT_MOUNTABLE_FS and not d["mounts"]:
            it.append(("📂 Mount it (fstab)…", lambda: self._fs_local_form(rows, self.disk_protected, d["path"])))
        if family_mounts:
            it.append((f"⏏ In use ({', '.join(family_mounts)[:50]}) — unmount it on the fstab page",
                       lambda: self._switch_to_view("view-fstab")))
        if not family_mounts:
            blank = not fs and d["type"] != "zvol" and (part or (whole and not d["children"]))
            make = [("🗄 Create a ZFS pool on it…", lambda: self._disk_zfs_pool(d)),
                    ("🌳 Create a Btrfs filesystem on it…", lambda: self._disk_btrfs_new(d))]
            if blank:                     # an empty drive: what people usually make of it, first
                it += make + [("🧭 Guided partitioning…" if whole else "🧹 Format…",
                               (lambda: self._disk_guided(d)) if whole else (lambda: self._disk_format(d)))]
            if whole:
                if not blank:
                    it.append(("🧭 Guided partitioning…", lambda: self._disk_guided(d)))
                it += [("🧩 New partition table…", lambda: self._disk_new_table(d)),
                       ("➕ Add a partition…", lambda: self._disk_add_partition(d))]
            if (part or (whole and not d["children"])) and not blank:
                it += [("🧹 Format…", lambda: self._disk_format(d))] + make
            elif blank and whole:
                it.append(("🧹 Format…", lambda: self._disk_format(d)))
            if whole or part:
                it += [("🗄 Add it to a ZFS pool as a mirror…", lambda: self._disk_zfs_attach(d)),
                       ("🌳 Add it to a mounted Btrfs filesystem…", lambda: self._disk_btrfs_add(d))]
            if is_usb_drive(d):
                it.append(("💿 Make it a bootable USB…", lambda: self._disk_bootable(d)))
            if whole:
                it.append(("🖥 Partition editor (terminal)…", lambda: self._disk_editor(d)))
            if part:
                it.append(("🗑 Delete this partition…", lambda: self._disk_delete_partition(d)))
            it.append(("🧨 Wipe…", lambda: self._disk_wipe(d)))
            if not prot:
                it.append(("☢ NUKE — zero all of it…", lambda: self._disk_nuke(d)))
        return it
