    # ----- ZFS -----
    # layouts: (label, value, fewest disks, most disks or None)
    ZFS_LAYOUTS = [("Single disk — no redundancy (a failed disk loses the pool)", "single", 1, 1),
                   ("Mirror — every disk a full copy (survives all but one failing)", "mirror", 2, None),
                   ("RAID-Z1 — survives 1 failed disk (3+ disks)", "raidz1", 3, None),
                   ("RAID-Z2 — survives 2 failed disks (4+ disks)", "raidz2", 4, None),
                   ("RAID-Z3 — survives 3 failed disks (5+ disks)", "raidz3", 5, None),
                   ("Stripe — all the space, NO redundancy (any failed disk loses everything)", "stripe", 2, None)]
    BTRFS_LAYOUTS = [("single — all the space, no redundancy", "single", 1, None),
                     ("RAID1 — two copies of everything (survives 1 failed disk; 2+ disks)", "raid1", 2, None),
                     ("RAID1C3 — three copies (survives 2 failed disks; 3+ disks)", "raid1c3", 3, None),
                     ("RAID10 — striped mirrors (survives 1 failed disk; 4+ disks)", "raid10", 4, None)]

    def _disk_zfs_pool(self, d: dict | None = None) -> None:
        self._storage_new("zfs", d)

    def _disk_btrfs_new(self, d: dict | None = None) -> None:
        self._storage_new("btrfs", d)

    def _storage_new(self, kind: str, start: dict | None = None) -> None:
        """One form for a new ZFS pool / Btrfs filesystem: the layout (RAID level) and the disks together; the
        number of disks ticked must fit the layout. Only free devices are listed (nothing mounted, nothing in use);
        a protected one only when you started from it (then it needs the override)."""
        if not self.require_dep_ids([kind, "sudo"], "Create a ZFS pool" if kind == "zfs" else
                                    "Create a Btrfs filesystem"):
            return

        def show(rows: list[dict], prot: dict) -> None:
            def busy(x: dict) -> bool:
                return bool(x["mounts"]) or any(y["mounts"] for y in rows if y.get("parent") == x["path"])
            cands = []
            for x in rows:
                if x["type"] not in ("disk", "zvol", "part") or (x["type"] in ("disk", "zvol") and x["children"]):
                    continue
                if busy(x):
                    continue
                block, warn = device_guard(x, rows, prot)
                if block:
                    continue
                cands.append((x, warn))             # (a protected one is listed with 🛡: ticking it needs the override)
            if start and not any(x["path"] == start["path"] for x, _w in cands):
                block, _w = device_guard(start, rows, prot)
                self._show_text("Can't use that device", block or f"{start['path']} is in use (mounted), or has "
                                "partitions now — refresh 💽 Disks & Partitions and pick it again.")
                return
            if not cands:
                self._show_text("No free disks", "No device is free for this: every disk is mounted, in use or "
                                "holds the system. Add a disk, or free one on 💽 Disks & Partitions.")
                return
            self._storage_new_form(kind, start, cands)
        self._disks_worker(show)       # always fresh: nothing stale is offered

    def _storage_new_form(self, kind: str, start: dict | None, cands: list) -> None:
        zfs = kind == "zfs"
        layouts = self.ZFS_LAYOUTS if zfs else self.BTRFS_LAYOUTS
        protected = [(x, w) for x, w in cands if w]
        weak = [x for x, _w in cands if x.get("stable_kind") in ("by-path", "kernel")]

        def dev_label(x: dict) -> str:
            return (f"{x['path'].rsplit('/', 1)[-1]} — {human_size(x['size'])} {x['type']}"
                    + (f" · {x['model']}" if x["model"] else "") + (f" · {x['fstype']}" if x["fstype"] else "")
                    + (" · 🛡" if any(w and y is x for y, w in cands) else ""))[:70]
        fields: list[dict] = [
            {"kind": "note", "value": "[bold red]Erases everything on the disks you tick.[/bold red] Pick the "
                                      "layout, then tick its disks — "
                                      + ("1 for a single disk, 2+ for a mirror, 3+ / 4+ / 5+ for RAID-Z1 / Z2 / Z3."
                                         if zfs else "2+ for RAID1, 3+ for RAID1C3, 4+ for RAID10.")},
            {"kind": "select", "id": "layout", "label": "Layout:", "options": [(l, v) for l, v, _a, _b in layouts],
             "value": "single" if not zfs or start or len(cands) < 2 else "mirror"},
            {"kind": "note", "value": "Disks (only free ones are listed; the pool uses their stable names):"},
        ]
        fields += [{"kind": "checkbox", "id": f"d{i}", "label": dev_label(x),
                    "value": bool(start and x["path"] == start["path"])} for i, (x, _w) in enumerate(cands)]
        if weak:
            fields.append({"kind": "note", "value": "[yellow]⚠️ " + ", ".join(x["path"].rsplit("/", 1)[-1]
                                                                             for x in weak) +
                           ": no serial number (usual for virtual disks) — named by the port / slot it's on. "
                           + ("ZFS still finds its disks by their own labels. " if zfs else "") +
                           "For a VM: give each virtual disk a serial number (libvirt: <serial>…</serial>).[/yellow]"})
        if zfs:
            fields += [
                {"kind": "input", "id": "name", "label": "Pool name:", "value": "tank"},
                {"kind": "input", "id": "mp", "label": "Mount it at (blank = /<pool name>):", "value": ""},
                {"kind": "select", "id": "comp", "label": "Compression:", "value": "lz4", "options": [
                    ("lz4 — fast, recommended", "lz4"), ("zstd — smaller, a bit more CPU", "zstd"), ("off", "off")]},
                {"kind": "checkbox", "id": "enc", "value": False,
                 "label": "Encrypt it (passphrase typed in the terminal; needed after every reboot)"}]
        else:
            fields += [
                {"kind": "input", "id": "label", "label": "Label:", "value": "data"},
                {"kind": "checkbox", "id": "mount", "value": True, "label": "Then add it to fstab and mount it"},
                {"kind": "note", "value": "[dim]Metadata is always kept twice (on two disks when there are two or "
                                          "more). RAID5/6 isn't offered — it's still not safe on Btrfs.[/dim]"}]
        if protected:
            fields += [{"kind": "note", "value": "[bold red]🛡 PROTECTED: " + "; ".join(
                           f"{x['path'].rsplit('/', 1)[-1]}: {w}" for x, w in protected) + ".[/bold red] Ticking one "
                           "can make this computer unbootable or destroy your files."},
                       {"kind": "checkbox", "id": "override", "value": False,
                        "label": "Override the protection — I have a backup and accept the risk"}]

        def picked(v: dict) -> list[dict]:
            return [x for i, (x, _w) in enumerate(cands) if v.get(f"d{i}")]

        def validate(v: dict) -> str | None:
            devs = picked(v)
            lay = next(x for x in layouts if x[1] == v["layout"])
            label, _val, lo, hi = lay
            if len(devs) < lo:
                return f"{label.split(' —')[0]} needs at least {lo} disk{'s' if lo > 1 else ''} — {len(devs)} ticked."
            if hi and len(devs) > hi:
                return (f"{label.split(' —')[0]} is one disk — {len(devs)} ticked. Pick Mirror / RAID-Z for several "
                        "(or Stripe, with no redundancy)." if zfs else f"Tick at most {hi}.")
            if any(w for x, w in cands if w and x in devs) and not v.get("override"):
                return "A protected device is ticked — tick the override box if you really mean it."
            if zfs:
                if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.:-]{0,60}", v["name"]) or \
                        re.match(r"(mirror|raidz|draid|spare)", v["name"]) or v["name"] in ("log", "cache", "special", "dedup"):
                    return "Pool name: start with a letter; letters, digits, _ . : - (not mirror / raidz / spare…)."
                if v["name"] in _quiet_out(["zpool", "list", "-H", "-o", "name"]).split():      # (said before anything is erased)
                    return f"There's a pool called {v['name']} already: choose another name."
                if v["mp"].strip() and not v["mp"].strip().startswith("/"):
                    return "The mount point must start with /."
            parents = {x["path"]: x.get("parent") for x in devs}
            if any(p in parents for p in parents.values() if p):
                return "A disk and one of its own partitions are both ticked — pick one of them."
            return None

        def go(v: dict | None) -> None:
            if not v or not all(self._disk_still_same(x) for x in picked(v)) or not self._prime_sudo():
                return
            devs = picked(v)
            mounts = [e for x in devs for e in fstab_lines_of(x, [y for y, _w in cands])]
            n = len(devs)
            wipe = [s for x in devs for s in wipe_all_steps(x)]
            if zfs:
                cmd = ["sudo", "zpool", "create", "-f", "-o", "ashift=12", "-O", f"compression={v['comp']}",
                       "-O", "atime=off", "-O", "xattr=sa", "-O", "acltype=posixacl"]
                # (only the features OpenZFS 2.1 knows: a rescue USB or an older system (Ubuntu 22.04, Debian 12's
                # first releases) can still import the pool — the newest features stay off until you turn them on)
                if Path("/usr/share/zfs/compatibility.d/openzfs-2.1-linux").exists():
                    cmd += ["-o", "compatibility=openzfs-2.1-linux"]
                if v["enc"]:
                    cmd += ["-O", "encryption=aes-256-gcm", "-O", "keyformat=passphrase", "-O", "keylocation=prompt"]
                if v["mp"].strip():
                    cmd += ["-m", v["mp"].strip()]
                cmd.append(v["name"])
                if v["layout"] not in ("single", "stripe"):
                    cmd.append(v["layout"])
                cmd += [disk_target(x) for x in devs]      # (a name from what was ON it is gone after the erase)
                ok = self._run_terminal_steps(wipe + [cmd], f"Creating ZFS pool '{v['name']}' ({v['layout']}) on "
                                                            f"{n} disk(s).")
                self._fstab_off_if_gone(mounts)
                self.set_status(f"✅ ZFS pool {v['name']} created." if ok else "⚠️ Stopped — see the terminal output.")
                self.refresh_disks_page()
                try:
                    self.refresh_zfs_tables()
                except Exception:  # noqa: BLE001
                    pass
            else:
                # (the file system's own records: as many copies as the data — RAID1C3 with two copies of them would
                # lose everything when 2 disks fail, the very case it's chosen for)
                meta = "raid1c3" if v["layout"] == "raid1c3" else "raid1" if n >= 2 else "dup"
                cmd = ["sudo", "mkfs.btrfs", "-f", "-L", v["label"].strip()[:255] or "data", "-d", v["layout"],
                       "-m", meta] + [x["path"] for x in devs]
                ok = self._run_terminal_steps(wipe + [cmd], f"Creating a Btrfs filesystem ({v['layout']}) on {n} "
                                                            "disk(s).")
                self._fstab_off_if_gone(mounts)
                self.set_status("✅ Btrfs filesystem created." if ok else "⚠️ Stopped — see the terminal output.")
                first = devs[0]
                self._disk_after(first.get("parent") or first["path"], ok and v["mount"], first["path"])

        def footer(v: dict) -> str:       # (the "I agree" window names exactly what's erased)
            return "ERASES: " + ", ".join(f"{x['path']} = {x['stable']} ({human_size(x['size'])})"
                                          + (" 🛡 PROTECTED" if w else "") for i, (x, w) in enumerate(cands)
                                          if v.get(f"d{i}"))
        self.push_screen(FormModal("🗄 New ZFS pool" if zfs else "🌳 New Btrfs filesystem", fields,
                                   "Erase & Create Pool" if zfs else "Erase & Create", "error", validate,
                                   agree_footer=footer), go)

    def _disk_zfs_attach(self, d: dict) -> None:
        if not self.require_dep_ids(["zfs", "sudo"], "ZFS mirror") or not self._prime_sudo():
            return
        pools = _quiet_out(["sudo", "-n", "zpool", "list", "-H", "-o", "name"]).split()
        if not pools:
            self._show_text("No ZFS pools", "There's no imported ZFS pool to add it to.")
            return
        members = []
        for pl in pools:
            bad_at = None      # (a RAID-Z's, a cache's, a spare's disk can't be mirrored this way)
            for line in _quiet_out(["sudo", "-n", "zpool", "status", "-P", pl]).splitlines():
                ind = len(line) - len(line.lstrip())
                if bad_at is not None and line.strip() and ind <= bad_at:
                    bad_at = None
                if re.match(r"\s*(raidz|draid|cache|logs|spares|special|dedup)", line):
                    bad_at = ind
                m = re.match(r"\s+(/dev/\S+)\s+(\S+)", line)
                if m and bad_at is None:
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
            ok = self._run_terminal_steps([*wipe_all_steps(d),
                                           ["sudo", "zpool", "attach", "-f", pool, dev, disk_target(d)]],
                                          f"Adding {d['stable']} to {pool} as a mirror of {dev}.")
            self.set_status(f"✅ Added to {pool} — resilvering." if ok else "⚠️ Stopped — see the terminal output.")
            self.refresh_disks_page()

        self._disk_guarded(d, "🗄 Add to a ZFS pool as a mirror", "[bold red]Erases everything on this device"
                           "[/bold red] and makes it a mirror of a device already in a pool.", extra, "Erase & Attach", go)

    # ----- Btrfs -----
    def _disk_btrfs_add(self, d: dict) -> None:
        if not self.require_dep_ids(["btrfs", "sudo"], "Add to Btrfs"):
            return
        mounts = sorted({mp for mp, _src in btrfs_mount_points()})
        if not mounts:
            self._show_text("No Btrfs filesystem mounted", "Mount the Btrfs filesystem you want to grow first.")
            return
        extra = [{"kind": "select", "id": "mnt", "label": "Add it to the filesystem mounted at:",
                  "options": [(shown_path(m), m) for m in mounts], "value": mounts[0]},
                 {"kind": "select", "id": "after", "label": "Then:", "value": "balance", "options": [
                     ("Spread the existing data over all devices (balance — runs in the background)", "balance"),
                     ("Turn it into RAID1 — two copies of everything (needs 2+ devices; takes a while)", "raid1"),
                     ("Nothing — new data uses the space as it comes", "none")]}]

        def go(v: dict) -> None:
            if v["mnt"] not in {mp for mp, _src in btrfs_mount_points()}:     # (asked again: the next step erases the disk)
                self._result("🌳 Add to a Btrfs filesystem", False, f"{shown_path(v['mnt'])} isn't mounted any more, so nothing was erased "
                             "or added. Mount it, then try again.")
                return
            if not self._prime_sudo():
                return
            steps = [*wipe_all_steps(d), ["sudo", "btrfs", "device", "add", "-f", d["path"], v["mnt"]]]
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

    def _disk_luks_header(self, d: dict) -> None:
        """A copy of an encrypted disk's header (its key slots): if those first megabytes get damaged, the whole disk
        is unreadable even with the right password — the copy brings it back."""
        uid = (d.get("uuid") or Path(d["path"]).name).replace("/", "_")
        dest = LUKS_HEADER_DIR / f"{uid}-{time.strftime('%Y-%m-%d')}.img"
        text = (f"Saves a copy of {d['path']}'s encryption header (where its passwords' keys are kept) to\n"
                f"  {dest}\n\n"
                "If the start of the disk is ever damaged (a bad sector, a tool that wrote to the wrong disk), the "
                "data can't be opened even with the right password — this copy puts the header back:\n"
                f"  sudo cryptsetup luksHeaderRestore {d['path']} --header-backup-file FILE\n\n"
                "⚠ Treat it like a key: with it, any password the disk had when it was saved still opens the disk — "
                "even after you change or remove that password. After changing a password, save a new copy and "
                "delete the old one.\n\n"
                "It's kept with your passwords: a config backup carries it only when it includes passwords (keep "
                "those encrypted). Keep a copy off this disk too — on the disk itself it can't help.")
        if dest.exists():
            self._show_text("💾 Already saved today", f"{dest} exists — a copy from today is already there.")
            return

        def go() -> None:
            if not self.require_dep_ids(["cryptsetup", "sudo"], "Back up the encryption header") or \
                    not self._prime_sudo():
                return
            # root writes only into a folder of its own (never into yours: a link swapped in there could turn root's
            # write into one on any file); the copy is then read out and written here as you
            tmp = f"/run/backupmanager-luks-{secrets.token_hex(6)}"
            ok = self._run_terminal_steps(
                [["sudo", "install", "-d", "-m", "700", "-o", "root", "-g", "root", tmp],
                 ["sudo", "cryptsetup", "luksHeaderBackup", d["path"], "--header-backup-file", f"{tmp}/h.img"]],
                f"Saving the encryption header of {d['path']}.")
            err = ""
            if ok:
                r = subprocess.run(["sudo", "-n", "cat", f"{tmp}/h.img"], capture_output=True, timeout=60)
                if r.returncode != 0 or not r.stdout:
                    err = "couldn't read the saved copy"
                else:
                    try:
                        LUKS_HEADER_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
                        fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
                        with os.fdopen(fd, "wb") as fh:
                            fh.write(r.stdout)
                    except OSError as e:
                        err = str(e)
            subprocess.run(["sudo", "-n", "rm", "-rf", "--", tmp], capture_output=True)
            if ok and not err:
                log_activity("Disks", f"Encryption header of {d['path']} saved", str(dest))
                self.set_status(f"✅ Header saved: {dest} — keep a copy off this disk too")
            else:
                self.set_status(f"⚠️ Not saved{': ' + err if err else ' — see the terminal output'}.")
        self._confirm("💾 Back up the encryption header?", text, "Save It", go, variant="primary")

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
        if "disktools" in NS_LOADED:
            self._disk_new_table(d)
        else:   # (partitioning is the disk tools add-on: a volume can simply be formatted whole)
            self._disk_format(d)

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
        pre = next((d for d in cands if d["path"] == preselect or d["stable"] == preselect or
                    d["path"] == os.path.realpath(preselect or "/-")), None)
        if preselect and not pre:
            raw = next((d for d in devices if d["path"] == preselect), None)
            if raw and not raw["fstype"]:
                self._show_text("No filesystem", f"{raw['stable']} has no filesystem yet — format it first.")
                return
            # (never another one in its place: after unlocking a disk, the first partition of the list was offered instead)
            self._show_text("Not found yet", f"{preselect} has no filesystem this page can see yet. Refresh 💽 Disks & Partitions, then "
                                             "pick it there and mount it.")
            return
        pre = pre or cands[0]
        in_fstab = {}
        try:
            for e in parse_fstab(fstab_raw()):
                if not e["disabled"]:      # (one that's switched off mounts nothing: Format had just done so, then it was refused)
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
            {"kind": "input", "browse": "folder", "id": "mp", "label": "Mount point (folder):", "value": f"/mnt/{base}"},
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

            def old_lines(text: str) -> list[dict]:
                """Switched-off lines for this same folder: the new line takes their place (both could be switched on later)."""
                return [e for e in parse_fstab(text) if e["disabled"] and e["file"].rstrip("/") == mp]
            try:
                notes += [f"ℹ️ Takes the place of a switched-off line: {shown_text(fstab_line(e))}" for e in old_lines(fstab_raw())]
            except OSError:
                pass

            def save(ok: dict | None) -> None:
                if ok is None:
                    return
                base = read_fstab()   # the file as it is now, never an older copy from the fstab page
                if base is None:   # (unreadable: never written from an empty copy)
                    self._result("fstab", False, f"Couldn't read {FSTAB_PATH} — nothing was changed.")
                    return
                text = base
                for e in reversed(old_lines(base)):
                    text = fstab_with(text, None, e["line"], remove=True)
                text = fstab_with(text, entry)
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
            path = self._perm_path()
            real = os.path.realpath(path)
            lead = f"{path} is a link to {real}:\n\n" if os.path.islink(path) and os.path.exists(real) else ""
            self.query_one("#perm-info", TextArea).text = lead + describe_permissions(real if lead else path)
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
        # a link: what it leads to is changed, and said (chmod follows a link: the folder got a file's mode and nobody could
        # open it any more)
        link, path = path, os.path.realpath(path)
        if not os.path.lexists(path):
            self.set_status(f"{link} is a link to {path}, which doesn't exist.")
            return
        link = "" if os.path.abspath(link).replace("//", "/") == path else link      # ("/", "a/../b" and "a/" are no links)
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
            self._perm_preview(path, me, my_group, "", "", is_dir, False, "Make it mine", link)
            return
        fields = [
            {"kind": "note", "value": f"[bold]{path}[/bold] ({'folder' if is_dir else 'file'})"
                                      + (f"\n{link} is a link that leads there: the real one is changed." if link else "")},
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
            self._perm_preview(path, user, group, dm, fm, rec, v["preset"] == "ssh", presets[v["preset"]][1], link)

        self.push_screen(FormModal("🔐 Ownership & Permissions", fields, "Preview ›", "primary", validate), go)

    def _perm_preview(self, path: str, user: str, group: str, dm: str, fm: str, rec: bool, ssh_fix: bool,
                      what: str, link: str = "") -> None:
        self.set_status("🔍 Counting files…")

        def survey() -> None:
            info = perm_survey(path) if (rec or ssh_fix) else {"files": 0, "dirs": 0, "others": 0, "mounts": [],
                                                                "truncated": False}
            self.call_from_thread(self._perm_confirm, path, user, group, dm, fm, rec, ssh_fix, what, info, link)

        self.run_worker(survey, thread=True, group="perms")

    def _perm_confirm(self, path: str, user: str, group: str, dm: str, fm: str, rec: bool, ssh_fix: bool,
                      what: str, info: dict, link: str = "") -> None:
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
        if link:
            lines[1:1] = [f"({link} is a link that leads there: the real one is changed.)"]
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

