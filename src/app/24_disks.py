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
                forget = Button("🗑 Forget This Disk…", id="btn-dh-forget")
                forget.display = False      # (only while a disk with an open warning isn't connected)
                yield forget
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
                          d["fstype"] or extended_text(d) or "—", d["label"], ", ".join(d["mounts"]), " · ".join(notes))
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
        bits = [human_size(d["size"]), d["type"], d["fstype"] or extended_text(d) or "no filesystem"]
        if d["label"]:
            bits.append(f"label '{d['label']}'")
        if d["model"]:
            bits.append(d["model"])
        return f"[bold]{d['stable']}[/bold]\n  = {d['path']} · " + " · ".join(bits)

    def _disk_guarded(self, d: dict, title: str, what: str, extra: list[dict], button: str, go,
                      typed: bool = True, validate_extra=None, delete: bool = False) -> None:
        erases = typed
        block, warn = device_guard(d, getattr(self, "disk_rows", []), getattr(self, "disk_protected", {}), delete)
        if block:
            self._show_text("That's an extended partition" if d.get("extended") and not delete else
                            "Can't change a device that's in use", block)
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
        mounts = fstab_lines_of(d, getattr(self, "disk_rows", [])) if erases else []
        if mounts:
            fields += self._fstab_off_fields(mounts)
        crypt = crypttab_note(d, getattr(self, "disk_rows", [])) if erases else ""
        if crypt:
            fields.append({"kind": "note", "value": "⚠️ " + crypt.replace("[", "\\[")})
        if typed:
            fields.append({"kind": "input", "id": "confirm", "label": f"Type {short} to confirm:", "value": ""})

        def validate(v: dict) -> str | None:
            if warn and not v.get("override"):
                return "This device is protected — tick the override box if you really mean it."
            if typed and v.get("confirm", "").strip() != short:
                return f"Type {short} exactly to confirm."
            return validate_extra(v) if validate_extra else None

        self.push_screen(FormModal(title, fields, button, "error", validate),
                         lambda v: self._disk_go(d, v, go, mounts, delete) if v else None)

    def _disk_go(self, d: dict, v: dict, go, mounts: list[dict], delete: bool = False) -> None:
        if not self._disk_still_same(d, delete):
            return
        go(v)
        if v.get("fstab_off"):
            self._fstab_off_if_gone(mounts)

    @staticmethod
    def _fstab_off_fields(mounts: list[dict]) -> list[dict]:
        hard = [e for e in mounts if not {"nofail", "noauto"} & set(e["options"].split(","))]
        return [{"kind": "note", "value": "[yellow]⚠️ /etc/fstab mounts this at " + ", ".join(e["file"] for e in mounts) + ".[/yellow] "
                 "Once it's erased, that line no longer fits what's on it" + (" — and the next start can stop in emergency mode, because the "
                                                                    "line doesn't say 'nofail'." if hard else ".")},
                {"kind": "checkbox", "id": "fstab_off", "value": True,
                 "label": "Switch that line off afterwards (kept in the file; 📌 fstab can switch it on again)"}]

    def _fstab_off_if_gone(self, mounts: list[dict]) -> None:
        """After an erase: the fstab lines of what's gone are switched off. Only what is really gone — an erase that failed or was
        stopped leaves its line alone."""
        rows, err = list_block_devices()
        if mounts and (err or not rows):      # (no answer isn't "gone": a good line was switched off, and the disk missing at the next start)
            self._result("📌 fstab", False, "Couldn't look at the disks afterwards, so /etc/fstab wasn't changed. If the erase worked, switch "
                         "off its line for " + ", ".join(e["file"] for e in mounts) + " before the next restart.")
            return
        ids = {x["path"]: x["uuid"] for x in rows}
        gone = [e for e in mounts if ids.get(e["dev"], "") != e["dev_uuid"]]
        base = read_fstab() if gone else None
        if base is None:
            if gone:
                self._result("📌 fstab", False, "/etc/fstab couldn't be read. Switch off its line for "
                             + ", ".join(e["file"] for e in gone) + " before the next restart.")
            return
        want, text = {(e["spec"], e["file"]) for e in gone}, base
        found = [x for x in parse_fstab(base) if (x["spec"], x["file"]) in want and not x["disabled"]]
        for e in sorted(found, key=lambda x: x["line"], reverse=True):
            text = fstab_with(text, None, e["line"], disabled=True)
        if found:
            ok, msg = apply_fstab(text, base)
            if not ok:
                self._result("📌 fstab", False, "Its line couldn't be switched off: " + msg[:400] + "\n\nDo it on 📌 fstab before the next "
                             "restart: " + ", ".join(e["file"] for e in found))
            else:
                log_activity("fstab", "Switched off after an erase: " + ", ".join(e["file"] for e in found))
                if getattr(self, "fstab_entries", None) is not None:
                    self.refresh_fstab_page()      # (its older copy still had the line on: mounting there again was refused)
                self.notify("Switched off in /etc/fstab (what it mounted is erased): " + ", ".join(e["file"] for e in found), timeout=12)

    def _disk_still_same(self, d: dict, delete: bool = False) -> bool:
        """Right before a disk tool changes anything: the disks are read again — is the kernel name still the SAME
        drive (a USB drive re-plugged while the form was open can get another one's name) and still not in use?
        Said and refused otherwise: nothing is done."""
        rows, _e = list_block_devices()
        now = next((x for x in rows if x["path"] == d["path"]), None)
        why = None
        if not now:
            why = f"{d['path']} isn't there any more."
        elif now["stable"] != d["stable"] or now["size"] != d["size"] or (d.get("seq") and now.get("seq") != d["seq"]):
            why = (f"{d['path']} is a different drive now ({now['stable']}, {human_size(now['size'])}) — was it "
                   "unplugged and another one plugged in?")
        elif (now.get("logicals") or []) != (d.get("logicals") or []):
            why = f"What {d['path']} holds changed meanwhile: {extended_text(now) or 'it is no extended partition now'}."
        else:
            block, _w = device_guard(now, rows, protected_devices(), delete)
            if block:
                why = block
        if why:
            self._show_text("Nothing was done", why + "\n\nOpen the action again to pick the drive afresh.")
            self.refresh_disks_page()
            return False
        return True

    def _fs_options(self) -> list[tuple[str, str]]:
        return [(lbl, t) for lbl, t, _ in MKFS_TYPES]

    def _disk_mkfs_steps(self, fstype: str, target, label: str) -> list[list[str]] | None:
        """target: the disk as listed (a dict: checked to be the same drive first), or a partition made earlier in the
        same steps (its path)."""
        if fstype == "none":
            return []
        if not self.require_dep_ids([FS_DEP.get(fstype, "e2fsprogs")], f"Format as {fstype}"):
            return None
        dev = target["path"] if isinstance(target, dict) else target
        return [*wipe_all_steps(target, fresh=not isinstance(target, dict)), ["sudo", *mkfs_command(fstype, dev, label)]]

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
            mk = self._disk_mkfs_steps(v["fs"], d, v["label"].strip())
            if not mk:
                return
            ok = self._run_terminal_steps(mk, f"Formatting {d['stable']} ({d['path']}) as {v['fs']}.")
            self.set_status(f"✅ Formatted {d['stable']}." if ok else "⚠️ Formatting failed — see the terminal output.")
            self._disk_after(d["parent"] or d["path"], ok and v["mount"], d["path"])

        self._disk_guarded(d, "🧹 Format", "[bold red]Erases everything on it[/bold red] and creates a new, empty "
                           "filesystem.", extra, "Erase & Format", go)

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
                                          f"'  '{shlex.quote(f)} | sha256sum -c - || {{ echo '❌ The image does not "
                                          "match the SHA-256 — download it again. Nothing was written.'; exit 1; }"])
            # (after the SHA-256 check, which can take minutes: still the same drive? — and written by its own name)
            steps += [*wipe_all_steps(d),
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
    def _disk_actions(self) -> dict:
        whole = lambda x: x["type"] in ("disk", "zvol")
        part = lambda x: x["type"] == "part"
        anyd = lambda x: x["type"] in ("disk", "zvol", "part")
        erasable = lambda x: anyd(x) and not x.get("extended")      # (that one can only be deleted, with all it holds)
        return {
            "btn-disk-mount": ("📂 Mount which partition?", lambda x: x["fstype"] and x["fstype"] not in
                               NOT_MOUNTABLE_FS and not x["mounts"],
                               lambda d: self._fs_local_form(self.disk_rows, self.disk_protected, d["path"])),
            "btn-disk-table": ("🧩 New partition table on which disk?", whole, lambda d: self._disk_new_table(d)),
            "btn-disk-addpart": ("➕ Add a partition to which disk?", whole, lambda d: self._disk_add_partition(d)),
            "btn-disk-format": ("🧹 Format which device?", lambda x: erasable(x) and not (whole(x) and x["children"]),
                                self._disk_format),
            "btn-disk-delpart": ("🗑 Delete which partition?", part, lambda d: self._disk_delete_partition(d)),
            "btn-disk-wipe": ("🧨 Wipe which device?", erasable, lambda d: self._disk_wipe(d)),
            "btn-disk-editor": ("🖥 Open the partition editor on which disk?", whole, self._disk_editor),
            "btn-disk-info": ("ℹ️ Details of which device?", anyd, self._disk_info),
            "btn-disk-guided": ("🧭 Guided partitioning — which disk?", whole, lambda d: self._disk_guided(d)),
            "btn-disk-usb": ("💿 Write the bootable image to which USB drive?", is_usb_drive, self._disk_bootable),
            "btn-disk-nuke": ("☢ Which drive should be zeroed?", erasable, lambda d: self._disk_nuke(d)),
            "btn-disk-zpool": ("🗄 Create a ZFS pool",
                               lambda x: erasable(x) and not (whole(x) and x["children"]), self._disk_zfs_pool),
            "btn-disk-mkbtrfs": ("🌳 Create a Btrfs filesystem",
                                 lambda x: erasable(x) and not (whole(x) and x["children"]), self._disk_btrfs_new),
        }

    def _disk_label(self, d: dict) -> str:
        prot = getattr(self, "disk_protected", {}).get(d["path"])
        bits = [human_size(d["size"]), d["type"], d["fstype"] or extended_text(d) or "empty"]
        if d["label"]:
            bits.append(f"“{d['label']}”")
        if d["model"]:
            bits.append(d["model"])
        if d["mounts"]:
            bits.append("in use: " + ", ".join(d["mounts"])[:40])
        return (("🛡 " if prot else "") + d["path"].rsplit("/", 1)[-1] + " — " + " · ".join(bits))[:110]

    def _disk_pick(self, title: str, fits, then) -> None:
        def show(devices: list[dict], protected: dict) -> None:
            cands = [d for d in devices if fits(d) and (title.startswith("ℹ️") or not device_busy(d, devices))]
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
        if bid in DISKTOOLS_BUTTONS and not self._ns_offer("disktools"):   # (partitioning & wipe: an add-on)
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
            f"Type:         {d['type']}", f"Filesystem:   {d['fstype'] or extended_text(d) or '—'}", f"Label:        {d['label']}",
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
        family_mounts = [m for x in rows if x["path"] == d["path"] or x.get("parent") == d["path"]
                         or x["path"] in (d.get("logicals") or []) for m in x["mounts"]]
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
        if d.get("extended"):      # (it holds other partitions, no files: nothing can be made on it or written over it)
            if "disktools" not in NS_LOADED:
                it.append(("🧩 Delete it with the partitions in it (the disk tools add-on)…", lambda: self._ns_offer("disktools")))
            elif not family_mounts:
                it.append(("🗑 Delete it, with every partition in it…", lambda: self._disk_delete_partition(d)))
        elif not family_mounts:
            blank = not fs and d["type"] != "zvol" and (part or (whole and not d["children"]))
            make = [("🗄 Create a ZFS pool on it…", lambda: self._disk_zfs_pool(d)),
                    ("🌳 Create a Btrfs filesystem on it…", lambda: self._disk_btrfs_new(d))]
            tools = "disktools" in NS_LOADED      # (partitioning & wipe: the disktools add-on)
            if blank:                     # an empty drive: what people usually make of it, first
                it += make + [("🧭 Guided partitioning…" if whole and tools else "🧹 Format…",
                               (lambda: self._disk_guided(d)) if whole and tools else (lambda: self._disk_format(d)))]
            if whole and tools:
                if not blank:
                    it.append(("🧭 Guided partitioning…", lambda: self._disk_guided(d)))
                it += [("🧩 New partition table…", lambda: self._disk_new_table(d)),
                       ("➕ Add a partition…", lambda: self._disk_add_partition(d))]
            if (part or (whole and not d["children"])) and not blank:
                it += [("🧹 Format…", lambda: self._disk_format(d))] + make
            elif blank and whole and tools:   # (without the add-on, Format is already the first offer above)
                it.append(("🧹 Format…", lambda: self._disk_format(d)))
            if whole or part:
                it += [("🗄 Add it to a ZFS pool as a mirror…", lambda: self._disk_zfs_attach(d)),
                       ("🌳 Add it to a mounted Btrfs filesystem…", lambda: self._disk_btrfs_add(d))]
            if is_usb_drive(d):
                it.append(("💿 Make it a bootable USB…", lambda: self._disk_bootable(d)))
            if whole:
                it.append(("🖥 Partition editor (terminal)…", lambda: self._disk_editor(d)))
            if not tools:
                it.append(("🧩 Partition, wipe or zero it (the disk tools add-on)…",
                           lambda: self._ns_offer("disktools")))
            else:
                if part:
                    it.append(("🗑 Delete this partition…", lambda: self._disk_delete_partition(d)))
                it.append(("🧨 Wipe…", lambda: self._disk_wipe(d)))
                if not prot:
                    it.append(("☢ NUKE — zero all of it…", lambda: self._disk_nuke(d)))
        return it
