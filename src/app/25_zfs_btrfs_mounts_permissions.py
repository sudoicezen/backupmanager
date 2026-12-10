    # ----- ZFS -----
    def _disk_zfs_pool(self, d: dict) -> None:
        if not self.require_dep_ids(["zfs", "sudo"], "Create a ZFS pool"):
            return

        def with_extra(extra: list[dict]) -> None:
            devs = [d] + extra
            n = len(devs)
            layouts = [("Single disk — no redundancy", "single")] if n == 1 else \
                [("Stripe — all space, no redundancy (one failed disk loses everything)", "stripe")]
            if n >= 2:
                layouts.insert(0, (f"Mirror — {n} copies, survives {n - 1} failed disk(s)", "mirror"))
            if n >= 3:
                layouts.append(("RAID-Z1 — survives 1 failed disk", "raidz1"))
            if n >= 4:
                layouts.append(("RAID-Z2 — survives 2 failed disks", "raidz2"))
            if n >= 5:
                layouts.append(("RAID-Z3 — survives 3 failed disks", "raidz3"))
            weak = [x for x in devs if x.get("stable_kind") in ("by-path", "kernel")]
            fields = [
                {"kind": "note", "value": "The pool will use these names (they don't change when disks are added or "
                                          "reordered, unlike /dev/sdb or /dev/vdb):\n" +
                                          "\n".join(f"  {x['stable']}  ({x['path']})" for x in devs)},
                *([{"kind": "note", "value": "[yellow]⚠️ " + ", ".join(x["path"] for x in weak) + " has no serial "
                                             "number (usual for virtual disks), so " + (
                    "it's named by the port / slot it's on — stable as long as it stays there." if all(
                        x["stable_kind"] == "by-path" for x in weak) else "no stable name exists; the kernel name is "
                    "used.") + " ZFS still finds its disks by their own labels if names change — this only "
                    "affects how they're shown. For a VM: give each virtual disk a serial number (libvirt: "
                    "<serial>…</serial>) and it gets a /dev/disk/by-id name.[/yellow]"}] if weak else []),
                {"kind": "input", "id": "name", "label": "Pool name:", "value": "tank"},
                {"kind": "select", "id": "layout", "label": "Layout:", "options": layouts, "value": layouts[0][1]},
                {"kind": "input", "id": "mp", "label": "Mount it at (blank = /<pool name>):", "value": ""},
                {"kind": "select", "id": "comp", "label": "Compression:", "value": "lz4", "options": [
                    ("lz4 — fast, recommended", "lz4"), ("zstd — smaller, a bit more CPU", "zstd"), ("off", "off")]},
                {"kind": "checkbox", "id": "enc", "value": False,
                 "label": "Encrypt it (passphrase typed in the terminal; needed after every reboot)"},
            ]

            def check(v: dict) -> str | None:
                if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.:-]{0,60}", v["name"]) or \
                        v["name"] in ("mirror", "raidz", "raidz1", "raidz2", "raidz3", "spare", "log", "cache"):
                    return "Pool name: start with a letter; letters, digits, _ . : - (not mirror / raidz / spare…)."
                if v["mp"].strip() and not v["mp"].strip().startswith("/"):
                    return "The mount point must start with /."
                return None

            def go(v: dict) -> None:
                if not self._prime_sudo():
                    return
                paths = [x["stable"] for x in devs]
                cmd = ["sudo", "zpool", "create", "-f", "-o", "ashift=12", "-O", f"compression={v['comp']}",
                       "-O", "atime=off", "-O", "xattr=sa", "-O", "acltype=posixacl"]
                if v["enc"]:
                    cmd += ["-O", "encryption=aes-256-gcm", "-O", "keyformat=passphrase", "-O", "keylocation=prompt"]
                if v["mp"].strip():
                    cmd += ["-m", v["mp"].strip()]
                cmd.append(v["name"])
                if v["layout"] not in ("single", "stripe"):
                    cmd.append(v["layout"])
                cmd += paths
                steps = [["sudo", "wipefs", "-a", x["path"]] for x in devs] + [cmd]
                ok = self._run_terminal_steps(steps, f"Creating ZFS pool '{v['name']}' ({v['layout']}) on "
                                                     f"{len(devs)} device(s).")
                self.set_status(f"✅ ZFS pool {v['name']} created." if ok else "⚠️ Stopped — see the terminal output.")
                self.refresh_disks_page()

            self._disk_guarded(d, "🗄 Create a ZFS pool", "[bold red]Erases everything on "
                               + ("these devices" if n > 1 else "this device") + "[/bold red] and makes a ZFS pool. "
                               "One disk is fine (no redundancy: a failed disk loses the pool — scrubs still find "
                               "damage); 2+ make a mirror, 3+ / 4+ / 5+ RAID-Z1 / Z2 / Z3.",
                               fields, "Erase & Create Pool", go, validate_extra=check)

        self._disk_extra_devices(d, "🗄 More devices for this pool? (for a mirror or RAID-Z)", with_extra)

    def _disk_zfs_attach(self, d: dict) -> None:
        if not self.require_dep_ids(["zfs", "sudo"], "ZFS mirror") or not self._prime_sudo():
            return
        pools = _quiet_out(["sudo", "-n", "zpool", "list", "-H", "-o", "name"]).split()
        if not pools:
            self._show_text("No ZFS pools", "There's no imported ZFS pool to add it to.")
            return
        members = []
        for pl in pools:
            for line in _quiet_out(["sudo", "-n", "zpool", "status", "-P", pl]).splitlines():
                m = re.match(r"\s+(/dev/\S+)\s+(\S+)", line)
                if m:
                    members.append((f"{pl}: mirror {m.group(1).rsplit('/', 1)[-1]} ({m.group(2)})", f"{pl}|{m.group(1)}"))
        if not members:
            self._show_text("No devices found", "Couldn't read the pools' devices (zpool status).")
            return
        extra = [{"kind": "select", "id": "target", "label": "Make it a mirror (copy) of:", "options": members,
                  "value": members[0][1]},
                 {"kind": "note", "value": "[dim]It must be at least as big as that device. ZFS copies everything "
                                           "over in the background (resilvering) — 🩺 Pool Status shows progress. "
                                           "To add space instead, create a new pool or add a whole new mirror on the "
                                           "ZFS page.[/dim]"}]

        def go(v: dict) -> None:
            pool, dev = v["target"].split("|", 1)
            ok = self._run_terminal_steps([["sudo", "wipefs", "-a", d["path"]],
                                           ["sudo", "zpool", "attach", "-f", pool, dev, d["stable"]]],
                                          f"Adding {d['stable']} to {pool} as a mirror of {dev}.")
            self.set_status(f"✅ Added to {pool} — resilvering." if ok else "⚠️ Stopped — see the terminal output.")
            self.refresh_disks_page()

        self._disk_guarded(d, "🗄 Add to a ZFS pool as a mirror", "[bold red]Erases everything on this device"
                           "[/bold red] and makes it a mirror of a device already in a pool.", extra, "Erase & Attach", go)

    # ----- Btrfs -----
    def _disk_btrfs_new(self, d: dict) -> None:
        if not self.require_dep_ids(["btrfs", "sudo"], "Create a Btrfs filesystem"):
            return

        def with_extra(extra: list[dict]) -> None:
            devs = [d] + extra
            n = len(devs)
            profs = [("single — all space, no redundancy", "single")]
            if n >= 2:
                profs.insert(0, ("RAID1 — two copies of everything (survives 1 failed disk)", "raid1"))
            if n >= 3:
                profs.append(("RAID1C3 — three copies (survives 2 failed disks)", "raid1c3"))
            if n >= 4:
                profs.append(("RAID10 — striped mirrors", "raid10"))
            fields = [
                {"kind": "note", "value": "Devices: " + ", ".join(x["stable"].rsplit("/", 1)[-1] for x in devs)},
                {"kind": "input", "id": "label", "label": "Label:", "value": "data"},
                {"kind": "select", "id": "prof", "label": "Data layout:", "options": profs, "value": profs[0][1]},
                {"kind": "checkbox", "id": "mount", "value": True, "label": "Then add it to fstab and mount it"},
                {"kind": "note", "value": "[dim]Metadata is always kept twice (on two disks when there are two or "
                                          "more). RAID5/6 isn't offered — it's still not safe on Btrfs.[/dim]"},
            ]

            def go(v: dict) -> None:
                if not self._prime_sudo():
                    return
                meta = "raid1" if n >= 2 else "dup"
                steps = [["sudo", "wipefs", "-a", x["path"]] for x in devs] + [
                    ["sudo", "mkfs.btrfs", "-f", "-L", v["label"].strip()[:255] or "data", "-d", v["prof"],
                     "-m", meta] + [x["path"] for x in devs]]
                ok = self._run_terminal_steps(steps, f"Creating a Btrfs filesystem ({v['prof']}) on {n} device(s).")
                self.set_status("✅ Btrfs filesystem created." if ok else "⚠️ Stopped — see the terminal output.")
                self._disk_after(d.get("parent") or d["path"], ok and v["mount"], d["path"])

            self._disk_guarded(d, "🌳 Create a Btrfs filesystem", "[bold red]Erases everything on "
                               + ("these devices" if n > 1 else "this device") + "[/bold red].", fields,
                               "Erase & Create", go)

        self._disk_extra_devices(d, "🌳 More devices for this filesystem? (for RAID1)", with_extra)

    def _disk_btrfs_add(self, d: dict) -> None:
        if not self.require_dep_ids(["btrfs", "sudo"], "Add to Btrfs"):
            return
        mounts = sorted({l.split()[0] for l in _quiet_out(["findmnt", "-rn", "-t", "btrfs", "-o", "TARGET"]).splitlines()
                         if l.strip()})
        if not mounts:
            self._show_text("No Btrfs filesystem mounted", "Mount the Btrfs filesystem you want to grow first.")
            return
        extra = [{"kind": "select", "id": "mnt", "label": "Add it to the filesystem mounted at:",
                  "options": [(m, m) for m in mounts], "value": mounts[0]},
                 {"kind": "select", "id": "after", "label": "Then:", "value": "balance", "options": [
                     ("Spread the existing data over all devices (balance — runs in the background)", "balance"),
                     ("Turn it into RAID1 — two copies of everything (needs 2+ devices; takes a while)", "raid1"),
                     ("Nothing — new data uses the space as it comes", "none")]}]

        def go(v: dict) -> None:
            if not self._prime_sudo():
                return
            steps = [["sudo", "wipefs", "-a", d["path"]], ["sudo", "btrfs", "device", "add", "-f", d["path"], v["mnt"]]]
            if v["after"] == "balance":
                steps.append(["sudo", "btrfs", "balance", "start", "--bg", "--full-balance", v["mnt"]])
            elif v["after"] == "raid1":
                steps.append(["sudo", "btrfs", "balance", "start", "--bg", "-dconvert=raid1", "-mconvert=raid1",
                              v["mnt"]])
            ok = self._run_terminal_steps(steps, f"Adding {d['stable']} to the Btrfs filesystem at {v['mnt']}.")
            self.set_status(f"✅ Added to {v['mnt']}." if ok else "⚠️ Stopped — see the terminal output.")
            self.refresh_disks_page()

        self._disk_guarded(d, "🌳 Add to a Btrfs filesystem", "[bold red]Erases everything on this device"
                           "[/bold red] and adds its space to a mounted Btrfs filesystem.", extra, "Erase & Add", go)

    def _disk_luks_open(self, d: dict) -> None:
        if not self.require_dep_ids(["cryptsetup", "sudo"], "Unlock"):
            return

        def go(v: dict | None) -> None:
            if not v or not self._prime_sudo():
                return
            name = re.sub(r"[^A-Za-z0-9_-]", "", v["name"]) or "secure"
            ok = self._run_terminal_steps([["sudo", "cryptsetup", "open", d["path"], name]],
                                          f"Unlocking {d['stable']} as /dev/mapper/{name}.")
            self.set_status(f"🔓 Unlocked as /dev/mapper/{name}." if ok else "⚠️ Not unlocked.")
            self._disk_after(d["path"], ok, f"/dev/mapper/{name}")
        self.push_screen(FormModal("🔓 Unlock an encrypted device", [
            {"kind": "note", "value": self._disk_summary(d)},
            {"kind": "input", "id": "name", "label": "Name for the unlocked device (/dev/mapper/<name>):",
             "value": (d["label"] or "secure")}], "Unlock ›", "primary"), go)

    def _disk_prepare_new(self, path: str) -> None:
        """After a zvol is created: find it and offer the new-partition-table flow."""
        self.set_status(f"⏳ Waiting for {path}…")

        def wait() -> None:
            wait_for_device(path, 20)
            try:
                real = str(Path(path).resolve())
            except OSError:
                real = path
            devices, _err = list_block_devices()
            protected = protected_devices() if devices else {}
            self.call_from_thread(self._disk_prepare_found, path, real, devices, protected)

        self.run_worker(wait, thread=True, group="disks")

    def _disk_prepare_found(self, path: str, real: str, devices: list[dict], protected: dict) -> None:
        self.disk_rows, self.disk_protected = devices, protected
        d = next((x for x in devices if x["path"] == real or x["stable"] == path), None)
        if not d:
            self._show_text("Volume not found", f"{path} didn't appear as a block device. Open Disks & Partitions "
                                                "in a moment and partition it from there.")
            return
        self._disk_new_table(d)

    # ----- Add Mount (SMB / NFS / local) -----
    def _fs_add_mount(self) -> None:
        fields = [
            {"kind": "select", "id": "kind", "label": "What do you want to mount?", "value": "local",
             "options": [("💽 A drive, partition or ZFS volume in this computer (or USB)", "local"),
                         ("🗂 An SMB / Windows share (NAS, Windows PC, Samba)", "smb"),
                         ("🐧 An NFS share (Linux server, NAS)", "nfs")]},
        ]

        def go(v: dict | None) -> None:
            if not v:
                return
            if v["kind"] == "smb":
                self._fs_wizard_smb()
            elif v["kind"] == "nfs":
                self._fs_wizard_nfs()
            else:
                self._fs_wizard_local()

        self.push_screen(FormModal("➕ Add Mount", fields, "Next ›", "primary"), go)

    def _fs_wizard_local(self, preselect: str = "") -> None:
        self.set_status("🔍 Looking for drives…")
        self._disks_worker(lambda devs, prot: self._fs_local_form(devs, prot, preselect))

    def _fs_local_form(self, devices: list[dict], protected: dict, preselect: str = "") -> None:
        cands = [d for d in devices if d["fstype"] and d["fstype"] not in NOT_MOUNTABLE_FS]
        if not cands:
            self._show_text("Nothing to mount", "No drive with a filesystem was found. Format one first on "
                                                "Storage → Disks & Partitions.")
            return
        pre = next((d for d in cands if d["path"] == preselect or d["stable"] == preselect), None)
        if preselect and not pre:
            raw = next((d for d in devices if d["path"] == preselect), None)
            if raw and not raw["fstype"]:
                self._show_text("No filesystem", f"{raw['stable']} has no filesystem yet — format it first.")
                return
        pre = pre or cands[0]
        in_fstab = {}
        try:
            for e in parse_fstab(FSTAB_PATH.read_text()):
                in_fstab[e["file"]] = e
                in_fstab[e["spec"]] = e
        except OSError:
            pass

        def opt_label(d: dict) -> str:
            bits = [d["path"].rsplit("/", 1)[-1], human_size(d["size"]), d["fstype"]]
            if d["label"]:
                bits.append(f"'{d['label']}'")
            if d["mounts"]:
                bits.append("mounted at " + ", ".join(d["mounts"]))
            if d["path"] in protected:
                bits.append("🛡 system")
            return f"{d['stable']}  ({', '.join(bits)})"

        base = re.sub(r"[^A-Za-z0-9._-]+", "-", pre["label"] or pre["path"].rsplit("/", 1)[-1]).strip("-") or "disk"
        fields = [
            {"kind": "note", "value": "fstab gets a [bold]stable name[/bold] — /dev/zvol/… for ZFS volumes, "
                                      "/dev/disk/by-id/… for other drives, the filesystem's UUID for a drive without "
                                      "a serial number — because names like sda or vdb can change when a disk is "
                                      "added or removed. The kernel name and size are shown to help you pick the "
                                      "right one."},
            {"kind": "select", "id": "dev", "label": "Drive / partition:", "value": pre["path"],
             "options": [(opt_label(d), d["path"]) for d in cands]},
            {"kind": "select", "id": "refer", "label": "Refer to it in fstab by:", "value": "stable",
             "options": [("Stable name (by-id / zvol; no serial number: its UUID) — recommended", "stable"),
                         ("Filesystem UUID (UUID=…) — survives moving the data to another disk", "uuid"),
                         ("Kernel name (/dev/sdX) — not recommended, can change", "kernel")]},
            {"kind": "input", "id": "mp", "label": "Mount point (folder):", "value": f"/mnt/{base}"},
            {"kind": "input", "id": "type", "label": "Filesystem type (blank = detected):", "value": ""},
            {"kind": "input", "id": "options", "label": "Options (blank = sensible defaults incl. nofail):",
             "value": ""},
            {"kind": "checkbox", "id": "now", "value": True, "label": "Mount it now"},
            {"kind": "checkbox", "id": "override", "value": False,
             "label": "Override protection — mount over a system folder or my home folder"},
        ]
        by_path = {d["path"]: d for d in cands}

        def validate(v: dict) -> str | None:
            d = by_path.get(v["dev"])
            if not d:
                return "Pick a drive."
            mp = os.path.expanduser(v["mp"].strip()).rstrip("/") or "/"
            if not os.path.isabs(mp):
                return "The mount point must be a full path (starting with /)."
            if mp in in_fstab:
                return f"{mp} is already in fstab — edit that entry instead."
            spec_opts = {d["stable"], d["path"], f"UUID={d['uuid']}"}
            if spec_opts & set(in_fstab):
                return "That drive is already in fstab."
            guard = path_guard(mp)
            if guard and not v.get("override"):
                return f"Mounting there would hide what's in it: {guard}. Tick Override if you really mean it."
            if v["refer"] == "uuid" and not d["uuid"]:
                return "This filesystem has no UUID — use the stable device name."
            return None

        def confirm(v: dict | None) -> None:
            if not v:
                return
            d = by_path[v["dev"]]
            mp = os.path.expanduser(v["mp"].strip()).rstrip("/")
            fstype = v["type"].strip() or d["fstype"]
            # a drive without a serial number has no by-id name: its port name (by-path) would mount whatever disk is
            # plugged in there next — its filesystem's UUID is the stable name then
            weak = d.get("stable_kind") in ("by-path", "kernel") and d["uuid"]
            spec = {"stable": f"UUID={d['uuid']}" if weak else d["stable"], "uuid": f"UUID={d['uuid']}",
                    "kernel": d["path"]}[v["refer"]]
            entry = {"spec": spec, "file": mp, "type": fstype,
                     "options": v["options"].strip() or default_mount_options(fstype), "dump": "0",
                     "pass": "2" if fstype in ("ext4", "ext3", "ext2") else "0",
                     "label": f"{d['label'] or d['path'].rsplit('/', 1)[-1]} ({human_size(d['size'])}) — added by backupmanager"}
            notes = [f"{fstab_line(entry)}", "",
                     f"{d['stable']} = {d['path']}, {human_size(d['size'])}, {d['fstype']}"]
            if v["refer"] == "stable" and weak:
                notes.append("ℹ️ This drive has no serial number (no /dev/disk/by-id name), so its filesystem's "
                             "UUID is used.")
            elif v["refer"] == "stable" and d.get("stable_kind") in ("by-path", "kernel"):
                notes.append("⚠️ This device has no /dev/disk/by-id name and no UUID, so " + (
                    "its port name is used — it mounts whatever disk is plugged in there." if d["stable_kind"] ==
                    "by-path" else "the kernel name is used — it can change."))
            try:
                if os.path.isdir(mp) and not os.path.ismount(mp) and any(os.scandir(mp)):
                    notes.append(f"⚠️ {mp} isn't empty — its current contents will be hidden while the drive is "
                                 "mounted (not deleted).")
            except OSError:
                pass
            if d["mounts"]:
                notes.append(f"ℹ️ It's already mounted at {', '.join(d['mounts'])}; it will be mounted here too.")
            if path_guard(mp):
                notes.append(f"🛡 Override in use: {path_guard(mp)}.")

            def save(ok: dict | None) -> None:
                if ok is None:
                    return
                base = FSTAB_PATH.read_text()   # the file as it is now, never an older copy from the fstab page
                text = fstab_with(base, entry)
                self._mount_guard("fstab", entry["spec"], mp, None, lambda: self._fs_save(
                    text, f"Added {d['stable']} at {mp}.", mount_after=entry if v["now"] else None, based_on=base))

            self.push_screen(FormModal("💽 Check and save", [{"kind": "text", "value": "\n".join(notes)}],
                                       "Save to fstab" + (" & Mount" if v["now"] else ""), "success"), save)

        self.push_screen(FormModal("💽 Mount a drive, partition or ZFS volume", fields, "Next ›", "primary",
                                   validate), confirm)

    # ----- ownership & permissions -----
    def _perm_path(self) -> str:
        return os.path.expanduser(self.query_one("#perm-path", Input).value.strip() or str(HOME))

    def _perm_show(self) -> None:
        try:
            self.query_one("#perm-info", TextArea).text = describe_permissions(self._perm_path())
        except Exception:
            pass

    def _handle_perms_button(self, bid: str) -> bool:
        if not bid.startswith("btn-perm-"):
            return False
        if bid == "btn-perm-show":
            self._perm_show()
        elif bid == "btn-perm-browse":
            inp = self.query_one("#perm-path", Input)

            def chosen(path: str | None) -> None:
                if path:
                    inp.value = path
                    self._perm_show()

            self.push_screen(FolderBrowserModal(LOCAL_SOURCE, "Local disk", inp.value.strip(),
                                                title="📂 Choose a folder"), chosen)
        elif bid == "btn-perm-apply":
            self._perm_form("")
        elif bid == "btn-perm-mine":
            self._perm_form("mine")
        return True

    def _perm_form(self, quick: str) -> None:
        path = self._perm_path()
        if not os.path.lexists(path):
            self.set_status(f"{path} doesn't exist.")
            return
        import grp
        import pwd
        me = pwd.getpwuid(os.getuid()).pw_name
        try:
            my_group = grp.getgrgid(os.getgid()).gr_name
        except KeyError:
            my_group = str(os.getgid())
        is_dir = os.path.isdir(path) and not os.path.islink(path)
        presets = {p[0]: p for p in PERM_PRESETS}
        if quick == "mine":
            self._perm_preview(path, me, my_group, "", "", is_dir, False, "Make it mine")
            return
        fields = [
            {"kind": "note", "value": f"[bold]{path}[/bold] ({'folder' if is_dir else 'file'})"},
            {"kind": "select", "id": "preset", "label": "Preset:", "value": "personal",
             "options": [(p[1], p[0]) for p in PERM_PRESETS]},
            {"kind": "note", "value": "[dim]The fields below are filled from the preset when left blank. Owner/group "
                                      "blank = don't change; modes are octal (755, 2775…), blank = don't change.[/dim]"},
            {"kind": "input", "id": "user", "label": "Owner (user) — blank = preset / keep:", "value": ""},
            {"kind": "input", "id": "group", "label": "Group — blank = preset / keep:", "value": ""},
            {"kind": "input", "id": "dmode", "label": "Folder mode — blank = preset:", "value": ""},
            {"kind": "input", "id": "fmode", "label": "File mode — blank = preset:", "value": ""},
            {"kind": "checkbox", "id": "recursive", "value": is_dir,
             "label": "Apply to everything inside (recursive)"},
        ]

        def resolve(v: dict) -> tuple[str, str, str, str]:
            _id, _l, o, g, dm, fm = presets[v["preset"]]
            amap = {"me": me, "keep": "", "nobody": "nobody", "ask": "", "web": me}
            gmap = {"me": my_group, "keep": "", "web": web_server_group(), "nogroup": nobody_group(), "ask": ""}
            user = v["user"].strip() or amap.get(o, "")
            group = v["group"].strip() or gmap.get(g, "")
            return user, group, v["dmode"].strip() or dm, v["fmode"].strip() or fm

        def validate(v: dict) -> str | None:
            _id, _l, o, g, _dm, _fm = presets[v["preset"]]
            user, group, dm, fm = resolve(v)
            if o == "ask" and not v["user"].strip():
                return "This preset needs an owner — type the user (or UID) in Owner."
            if g == "ask" and not v["group"].strip():
                return "This preset needs a group — type it in Group (create the group first if needed)."
            for m in (dm, fm):
                if m and not re.match(r"^[0-7]{3,4}$", m):
                    return f"'{m}' isn't an octal mode (like 755 or 2775)."
            if v["preset"] == "custom" and not (user or group or dm or fm):
                return "Fill in at least one of owner, group or modes."
            return perm_owner_problem(user, group)

        def go(v: dict | None) -> None:
            if not v:
                return
            user, group, dm, fm = resolve(v)
            rec = bool(v["recursive"]) and is_dir and v["preset"] != "dropbox"
            self._perm_preview(path, user, group, dm, fm, rec, v["preset"] == "ssh", presets[v["preset"]][1])

        self.push_screen(FormModal("🔐 Ownership & Permissions", fields, "Preview ›", "primary", validate), go)

    def _perm_preview(self, path: str, user: str, group: str, dm: str, fm: str, rec: bool, ssh_fix: bool,
                      what: str) -> None:
        self.set_status("🔍 Counting files…")

        def survey() -> None:
            info = perm_survey(path) if (rec or ssh_fix) else {"files": 0, "dirs": 0, "others": 0, "mounts": [],
                                                                "truncated": False}
            self.call_from_thread(self._perm_confirm, path, user, group, dm, fm, rec, ssh_fix, what, info)

        self.run_worker(survey, thread=True, group="perms")

    def _perm_confirm(self, path: str, user: str, group: str, dm: str, fm: str, rec: bool, ssh_fix: bool,
                      what: str, info: dict) -> None:
        import pwd
        cmds = perm_commands(path, user, group, dm, fm, rec, ssh_fix)
        if not cmds:
            self.set_status("Nothing to change.")
            return
        me = pwd.getpwuid(os.getuid()).pw_name
        try:
            owner_is_me = os.lstat(path).st_uid == os.getuid()
        except OSError:
            owner_is_me = False
        need_sudo = bool(info["others"]) or not owner_is_me or (user and user not in (me, str(os.getuid()))) or \
            bool(group)
        guard = None if (ssh_fix and path.rstrip("/").endswith("/.ssh")) else path_guard(path)
        lines = [f"[bold]{what}[/bold] on {path}", ""]
        if rec or ssh_fix:
            lines.append(f"Touches {info['dirs'] + 1} folder(s) and {info['files']} file(s)"
                         + (" (stopped counting — it's huge)" if info["truncated"] else "")
                         + (f"; {info['others']} belong to someone else" if info["others"] else "") + ".")
            if info["mounts"]:
                lines.append(f"Skipped (other drives mounted inside): {', '.join(info['mounts'][:5])}")
        lines += ["", "Commands" + (" (with sudo)" if need_sudo else "") + ":"]
        lines += ["  " + shlex.join(c) for c in cmds]
        fields: list[dict] = [{"kind": "text", "value": "\n".join(lines).replace("[bold]", "").replace("[/bold]", "")}]
        short = os.path.basename(path.rstrip("/")) or "/"
        if guard:
            fields += [{"kind": "note", "value": f"[bold red]🛡 PROTECTED: {guard}.[/bold red] A wrong owner or mode "
                                                 "here can lock you out or stop the system from working."},
                       {"kind": "checkbox", "id": "override", "value": False,
                        "label": "Override the protection — I know what this changes"},
                       {"kind": "input", "id": "confirm", "label": f"Type {short} to confirm:", "value": ""}]

        def validate(v: dict) -> str | None:
            if guard and (not v.get("override") or v.get("confirm", "").strip() != short):
                return f"Tick the override box and type {short} to change a protected folder."
            return None

        def go(v: dict | None) -> None:
            if v is None:
                return
            steps = [(["sudo"] + c if need_sudo else c) for c in cmds]
            if need_sudo and not self._prime_sudo():
                return
            ok = self._run_terminal_steps(steps, f"{what}: {path}")
            self._perm_show()
            self.set_status(f"✅ Updated {path}." if ok else "⚠️ Some changes failed — see the terminal output.")

        self.push_screen(FormModal("🔐 Check and apply", fields, "Apply", "warning" if not guard else "error",
                                   validate), go)

