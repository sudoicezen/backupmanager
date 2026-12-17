"""backupmanager module: disktools — the disk tools (partitioning, Wipe, NUKE; Format, the partition editor and the bootable USB stay core)

BUILT by tools/build.py from the src/ pieces listed under "@module disktools" in src/PARTS: edit those,
not this file. It runs inside backupmanager.py's own namespace, after its SHA-256 matched the one
that version of backupmanager.py expects; its page methods are added to BackupManagerApp."""
MODULE_KIND = "namespace"


# --- 🧩 PARTITIONING (the disktools add-on): partition names, free space, sizes ---
def partition_path(disk: str, n: int) -> str:
    """Kernel name of partition n: sda→sda1, nvme0n1→nvme0n1p1, zd0→zd0p1, /dev/zvol/x/y→/dev/zvol/x/y-part1."""
    if disk.startswith("/dev/zvol/") or disk.startswith("/dev/disk/"):
        return f"{disk}-part{n}"
    return f"{disk}p{n}" if disk[-1].isdecimal() else f"{disk}{n}"


def parted_free_space(disk: str) -> tuple[str, list[tuple[float, float]], list[dict], str]:
    """(table type, free regions [(start MiB, end MiB)], partitions, error) from parted."""
    rc, out = _run_quiet(["sudo", "-n", "parted", "-m", "-s", disk, "unit", "MiB", "print", "free"], timeout=30)
    if rc != 0 and "unrecognised disk label" not in out.lower() and "unrecognized disk label" not in out.lower():
        return "", [], [], out.strip()
    table, free, parts = "", [], []
    for line in out.splitlines():
        f = line.rstrip(";").split(":")
        if len(f) >= 6 and f[0].startswith("/dev/"):
            table = f[5]
        elif len(f) >= 5 and f[0].isdecimal():
            start, end = float(f[1].rstrip("MiB")), float(f[2].rstrip("MiB"))
            if f[4] == "free":
                if end - start >= 2:
                    free.append((start, end))
            else:
                parts.append({"number": int(f[0]), "start": start, "end": end, "fs": f[4],
                              "name": f[5] if len(f) > 5 else ""})
    if table in ("unknown", "loop"):
        table = ""
    return table, free, parts, ""


def parse_size_mib(text: str) -> float | None:
    """'20G', '500M', '1.5T', '100%' (= None meaning all) → MiB."""
    t = (text or "").strip().upper().replace("IB", "").replace("B", "")
    if t in ("", "100%", "ALL", "MAX"):
        return None
    m = re.match(r"^([0-9]*\.?[0-9]+)\s*([KMGT]?)$", t)
    if not m:
        return -1
    mult = {"K": 1 / 1024, "": 1, "M": 1, "G": 1024, "T": 1024 * 1024}[m.group(2)]
    return float(m.group(1)) * mult
class _ModuleAppMethods:     # (methods of BackupManagerApp — copied onto it when the module loads)
    # ----- 🧩 partitioning & secure wipe (the disktools add-on): partition tables, partitions, guided layouts, Wipe, NUKE -----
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
            # (the sudo password may have taken a while: still the same drive? — as Wipe and NUKE check)
            steps = [*wipe_all_steps(d), ["sudo", "parted", "-s", dev, "mklabel", v["table"]]]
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
                [*same_disk_guard(d),   # (the password prompt may have taken a while: still the same drive?)
                 ["sudo", "parted", "-s", "-a", "optimal", dev, "mkpart",
                  "primary" if table == "msdos" else "data", f"{int(start)}MiB", end],
                 ["sudo", "sh", "-c", "partprobe 2>/dev/null; udevadm settle 2>/dev/null; true"]],
                f"Adding a partition to {d['stable']} ({dev}).")
            if not ok:
                self.set_status("⚠️ Adding the partition failed — see the terminal output.")
                return
            _t, _f, now, _e = parted_free_space(dev)
            new = sorted({x["number"] for x in now} - before)
            # (exactly the one partition made here — anything else means the drive isn't the one it was: nothing is
            # formatted)
            if len(new) != 1:
                self._result("➕ Add a Partition", False, f"{dev} now has {len(new)} partition(s) that weren't there "
                             "before, not one — nothing was formatted. Check the drive on the Disks page.")
                self.refresh_disks_page()
                return
            part = partition_path(dev, new[0])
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

    def _disk_delete_partition(self, d: dict) -> None:
        num = partition_number(d["path"])
        if d["type"] == "part" and d["parent"] and num is None:
            self._result("🗑 Delete Partition", False, f"It's not clear which partition number {d['path']} has on "
                         f"{d['parent']} — nothing was changed. Use ✏️ the partition editor for this disk.")
            return
        if d["type"] != "part" or not d["parent"]:
            self._show_text("Pick a partition", "Select a partition (an indented row) to delete.")
            return
        if not self.require_dep_ids(["parted", "sudo"], "Delete a partition"):
            return

        def go(v: dict) -> None:
            if not self._prime_sudo():
                return
            ok = self._run_terminal_steps([*same_disk_guard(d), ["sudo", "parted", "-s", d["parent"], "rm", str(num)],
                                           ["sudo", "sh", "-c", "partprobe 2>/dev/null; udevadm settle 2>/dev/null; true"]],
                                          f"Deleting partition {num} of {d['parent']}.")
            self.set_status(f"✅ Deleted {d['path']}." if ok else "⚠️ Deleting failed — see the terminal output.")
            self.refresh_disks_page()

        what = "[bold red]Deletes this partition and everything on it.[/bold red]"
        if d.get("logicals"):      # (they have no entry of their own outside it: they all go)
            rows = {x["path"]: x for x in getattr(self, "disk_rows", [])}
            what = ("[bold red]Deletes this extended partition AND every partition inside it, with everything on them:[/bold red]\n" +
                    "\n".join("    • " + self._disk_label(rows[p]).replace("[", "\\[") for p in d["logicals"] if p in rows))
        self._disk_guarded(d, "🗑 Delete Partition", what, [], "Delete Partition", go, delete=True)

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
            steps = [*wipe_all_steps(d)]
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
                return ("msdos" if layout == "usb" and d["size"] < 2 << 40 else "gpt",      # (MBR ends at 2 TiB: it failed after the erase)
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
            steps = [*wipe_all_steps(d), ["sudo", "parted", "-s", dev, "mklabel", table]]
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
                ok = self._run_terminal_steps([*same_disk_guard(d)] + steps + mkfs,
                                              f"Guided partitioning of {d['stable']} ({dev}) — "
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

    def _disk_nuke(self, d: dict) -> None:
        block, warn = device_guard(d, getattr(self, "disk_rows", []), getattr(self, "disk_protected", {}))
        if block:
            self._show_text("That's an extended partition" if d.get("extended") else "Can't nuke a drive that's in use", block)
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
        inside = "\n".join(f"    • {x['path'].rsplit('/', 1)[-1]}: {human_size(x['size'])} {x['fstype'] or extended_text(x)} "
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
        mounts = fstab_lines_of(d, getattr(self, "disk_rows", []))
        if mounts:      # (its line left behind: without nofail the next start stops in emergency mode)
            fields[-1:-1] = self._fstab_off_fields(mounts)
        crypt = crypttab_note(d, getattr(self, "disk_rows", []))
        if crypt:
            fields[-1:-1] = [{"kind": "note", "value": "⚠️ " + crypt.replace("[", "\\[")}]

        def validate(v: dict) -> str | None:
            if not v.get("sure"):
                return "Tick the box to confirm you understand."
            return None if v.get("confirm", "").strip() == short else f"Type {short} exactly to confirm."

        def go(v: dict | None) -> None:
            if not v or not self._disk_still_same(d):
                return
            dev = d["path"]
            steps = [*wipe_all_steps(d)]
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
            if v.get("fstab_off"):
                self._fstab_off_if_gone(mounts)
            self.set_status(f"☢ {d['stable']} has been zeroed." if ok else "⚠️ Stopped — see the terminal output.")
            self.refresh_disks_page()

        self.push_screen(FormModal("☢ NUKE — zero a whole drive", fields, "☢ NUKE IT", "error", validate), go)

    # what each button works on: (title, which devices fit, action)

_attach_app_methods(_ModuleAppMethods)
