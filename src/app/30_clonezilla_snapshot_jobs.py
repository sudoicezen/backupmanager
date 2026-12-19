    # --- Clonezilla ---
    def _clonezilla_locations(self) -> list[str]:
        locs = list(self.state.get("clonezilla_locations", []))
        if Path("/home/partimag").is_dir() and "/home/partimag" not in locs:
            locs.insert(0, "/home/partimag")
        return locs

    def refresh_clonezilla(self) -> None:
        self.cz_locations_view = self._clonezilla_locations()
        lt = self.query_one("#cz-locs-table", DataTable)
        lt.clear()
        for loc in self.cz_locations_view:
            lt.add_row(loc, "rclone remote" if is_rclone_remote(loc) else "local folder", "scanning…")
        self.query_one("#cz-images-table", DataTable).clear()
        if self.cz_locations_view:
            self.clonezilla_scan_worker(list(self.cz_locations_view))

    @work(thread=True, exclusive=True, group="clonezilla")
    def clonezilla_scan_worker(self, locs: list[str]) -> None:
        results = {loc: scan_clonezilla_location(loc) for loc in locs}
        self.call_from_thread(self._show_clonezilla, results)

    def _show_clonezilla(self, results: dict) -> None:
        lt = self.query_one("#cz-locs-table", DataTable)
        it = self.query_one("#cz-images-table", DataTable)
        lt.clear()
        it.clear()
        self.cz_images = []
        for loc in self.cz_locations_view:
            images, err = results.get(loc, ([], ""))
            lt.add_row(loc, "rclone remote" if is_rclone_remote(loc) else "local folder",
                       f"⚠️ {err}" if err else str(len(images)))
            for img in images:
                self.cz_images.append(img)
                it.add_row(img["name"], img["location"], img["detail"] or "-")

    def _cz_add_location(self) -> None:
        def handle(v: dict | None) -> None:
            if not v or not v.get("loc"):
                return
            loc = v["loc"] if is_rclone_remote(v["loc"]) else os.path.expanduser(v["loc"])
            locs = self.state.setdefault("clonezilla_locations", [])
            if loc not in locs:
                locs.append(loc)
                save_state(self.state)
            self.refresh_clonezilla()
            if is_rclone_remote(loc):
                self.update_dependency_indicator()

        self.push_screen(FormModal("➕ Add Clonezilla Image Location", [
            {"kind": "note", "value": "The folder that CONTAINS image folders (like Clonezilla's /home/partimag)."},
            {"kind": "input", "browse": "location", "id": "loc", "label": "Local folder or rclone remote:path:",
             "placeholder": "/mnt/usb/partimag   or   nas:clonezilla"},
        ], "Add"), handle)

    def _cz_remove_location(self) -> None:
        loc = self._table_row("cz-locs-table", self.cz_locations_view)
        if not loc:
            return
        if loc not in self.state.get("clonezilla_locations", []):
            self.set_status("/home/partimag is Clonezilla's default folder and is always listed.")
            return
        self.state["clonezilla_locations"].remove(loc)
        save_state(self.state)
        self.refresh_clonezilla()
        self.set_status(f"Removed location {loc} (images were not touched).")

    def _cz_launch_selected(self) -> None:
        loc = self._table_row("cz-locs-table", self.cz_locations_view)
        if not loc:
            return
        if is_rclone_remote(loc) and not self.require_dep_ids(["rclone", "fuse"], "Clonezilla on a remote"):
            return
        self._confirm(
            "💽 Launch Clonezilla",
            f"Image location: [bold]{loc}[/bold] → mounted at /home/partimag for this session.\n\n"
            "• Saving: the disk/partitions you image must NOT be mounted. You can't image the running system "
            "disk from here — use Clonezilla Live for that.\n"
            "• Restoring OVERWRITES the target disk completely. Double-check the device name.\n"
            "• Choose 'device-image' and 'skip' (use existing /home/partimag) when Clonezilla asks.",
            "Launch Clonezilla", lambda: self._launch_clonezilla(loc), variant="warning",
        )

    def _launch_clonezilla(self, loc: str) -> None:
        ocs = "/home/partimag"
        q = shlex.quote
        lines = [f"sudo mkdir -p {ocs} || exit 1"]
        mounted = remote = False
        if loc.rstrip("/") != ocs:
            mounted = True
            lines.append(f'if findmnt -rn {ocs} >/dev/null; then echo "{ocs} is already a mount point — unmount it first."; exit 1; fi')
            if is_rclone_remote(loc):
                remote = True
                # (a copy of your rclone settings for root: rclone writes the file again when a login is refreshed, and yours
                # then belonged to root, closed to your own backups)
                lines += [f"RNAME={q(loc.split(':', 1)[0])}", f"CONF={q(str(rclone_config_path()))}", f"CACHE={CLONEZILLA_CACHE}",
                          "RC_DIR=$(sudo mktemp -d /run/bm-clonezilla.XXXXXX) || exit 1",
                          "trap 'sudo rm -rf -- \"$RC_DIR\"' EXIT",
                          'sudo install -m 600 "$CONF" "$RC_DIR/rclone.conf" && sudo cp "$RC_DIR/rclone.conf" "$RC_DIR/before" || exit 1',
                          'sudo install -d -m 700 "$CACHE" || exit 1',
                          f'sudo rclone mount {q(loc)} {ocs} --config "$RC_DIR/rclone.conf" --cache-dir "$CACHE" '
                          f"--vfs-cache-mode writes --daemon || {{ echo {q('Could not mount ' + loc)}; exit 1; }}"]
            else:
                lines.append(f"sudo mount --bind {q(loc)} {ocs} || {{ echo {q('Could not bind-mount ' + loc)}; exit 1; }}")
        lines += ["sudo clonezilla", "RC=$?"]
        if remote:
            lines.append(CLONEZILLA_UPLOAD_BASH)
        if mounted:
            lines.append(f"sudo umount {ocs} 2>/dev/null || sudo umount -l {ocs}")
        lines.append("exit $RC")
        with self.suspend():
            print(f"\n>>> Clonezilla with image location {loc}\n")
            res = subprocess.run(["bash", "-c", "\n".join(lines)])
            press_enter()
        self.set_status("✅ Clonezilla session ended." if res.returncode == 0 else
                        "⚠️ The image is NOT fully uploaded yet — it's still in /home/partimag; don't shut down before it's done."
                        if res.returncode == 75 else f"⚠️ Clonezilla exited with {res.returncode}.")
        self.refresh_clonezilla()

    # --- ZFS snapshots ---
    def refresh_zfs_snapshots(self) -> None:
        t = self.query_one("#zsnap-table", DataTable)
        t.clear()
        self.zfs_snapshots = scan_zfs_snapshots()
        for s in self.zfs_snapshots:
            t.add_row(s["name"], s["used"], s["refer"], s["creation"])
        if not self.zfs_snapshots:
            t.add_row("No ZFS snapshots found", "-", "-", "-")
        self._refresh_snapshot_schedules("zfs")

    def _zfs_dataset_names(self) -> list[str]:
        return [d["name"] for d in scan_zfs_pools_and_datasets()["datasets"]]

    def _zsnap_selected(self) -> dict | None:
        return self._table_row("zsnap-table", self.zfs_snapshots)

    def _zsnap_create(self) -> None:
        datasets = self._zfs_dataset_names()
        if not datasets:
            self.set_status("No ZFS datasets found.")
            return

        def handle(v: dict | None) -> None:
            if not v or not self._prime_sudo():
                return
            ok, msg = zfs_snapshot_create(v["dataset"], sanitize_slug(v["name"]) or "manual", bool(v.get("recursive")))
            self.refresh_zfs_snapshots()
            self.set_status(f"✅ {msg}" if ok else f"❌ {msg}")

        self.push_screen(FormModal("📸 Take ZFS Snapshot", [
            {"kind": "select", "id": "dataset", "label": "Dataset / Zvol:", "options": [(d, d) for d in datasets]},
            {"kind": "input", "id": "name", "label": "Snapshot name:",
             "value": f"manual-{datetime.now():%Y-%m-%d_%H%M%S}"},
            {"kind": "checkbox", "id": "recursive", "label": "Recursive (-r): include child datasets", "value": False},
        ], "Take Snapshot", "success"), handle)

    def _zsnap_destroy(self) -> None:
        s = self._zsnap_selected()
        if not s:
            return

        def go() -> None:
            if self._prime_sudo():
                ok, msg = zfs_snapshot_destroy(s["name"])
                self.refresh_zfs_snapshots()
                self.set_status(f"✅ {msg}" if ok else f"❌ {msg}")

        self._confirm("Destroy ZFS snapshot?", f"[bold]{s['name']}[/bold] will be permanently destroyed.",
                      "Destroy", go)

    def _zsnap_rollback(self) -> None:
        s = self._zsnap_selected()
        if not s:
            return
        same = [x for x in self.zfs_snapshots if x["dataset"] == s["dataset"]]
        newer = same[same.index(s) + 1:] if s in same else []
        body = (f"Roll [bold]{s['dataset']}[/bold] back to [bold]{s['name']}[/bold].\n\n"
                "[red]All changes made since that snapshot are lost.[/red]")
        if newer:
            body += f"\n[red]{len(newer)} newer snapshot(s) will also be destroyed:[/red] " + \
                    ", ".join(x["name"].split("@", 1)[1] for x in newer[:8]) + (" …" if len(newer) > 8 else "")

        def go() -> None:
            if self._prime_sudo():
                ok, msg = zfs_snapshot_rollback(s["name"])
                self.refresh_zfs_snapshots()
                self.set_status(f"✅ {msg}" if ok else f"❌ {msg}")

        self._confirm("⏪ Roll back ZFS dataset?", body, "Roll Back", go)

    def _zsnap_clone(self) -> None:
        s = self._zsnap_selected()
        if not s:
            return

        def handle(v: dict | None) -> None:
            if v and v.get("target") and self._prime_sudo():
                ok, msg = zfs_snapshot_clone(s["name"], v["target"])
                self.refresh_zfs_snapshots()
                self.set_status(f"✅ {msg}" if ok else f"❌ {msg}")

        self.push_screen(FormModal(f"🧬 Clone {s['name']}", [
            {"kind": "note", "value": "Creates a new writable dataset from the snapshot (the snapshot can't be "
                                      "destroyed while the clone exists)."},
            {"kind": "input", "id": "target", "label": "New dataset name:",
             "value": f"{s['dataset']}-restore-{datetime.now():%Y%m%d}"},
        ], "Clone", "primary"), handle)

    # --- Btrfs snapshots ---
    def refresh_btrfs_snapshots(self) -> None:
        if not self.btrfs_mounts:
            data = scan_btrfs_filesystems_and_subvolumes()
            self.btrfs_filesystems = data["filesystems"]
            self.btrfs_subvolumes = data["subvolumes"]
            self.btrfs_mounts = data.get("mounts", [])
        t = self.query_one("#bsnap-table", DataTable)
        t.clear()
        self.btrfs_snapshots = scan_btrfs_snapshots(self.btrfs_mounts)
        for s in self.btrfs_snapshots:
            disk_path = s["path"] if s.get("error") else self._btrfs_subvol_path(s)
            if not disk_path:
                s["error"] = True
                s["path"] = disk_path = f"{s['path']} — the subvolume it's in isn't mounted here, so nothing can be done with it"
            s["disk_path"] = disk_path
            t.add_row(s["id"], s["otime"], disk_path, s["device"])
        if not self.btrfs_snapshots:
            t.add_row("-", "-", "No Btrfs snapshots found" if self.btrfs_mounts else "No Btrfs filesystems mounted", "-")
        self._refresh_snapshot_schedules("btrfs")

    def _btrfs_snapshot_sources(self) -> list[str]:
        paths = [m["mountpoint"] for m in self.btrfs_mounts]
        for sv in self.btrfs_subvolumes:
            if not sv.get("error"):
                paths.append(self._btrfs_subvol_path(sv))
        snap_paths = {s.get("disk_path") for s in self.btrfs_snapshots}
        return [p for p in dict.fromkeys(paths) if p and "/.snapshots/" not in p and p not in snap_paths]

    def _bsnap_selected(self) -> dict | None:
        s = self._table_row("bsnap-table", self.btrfs_snapshots)
        if s and s.get("error"):
            self.set_status("Click Refresh to authenticate with sudo first.")
            return None
        return s

    def _bsnap_create(self) -> None:
        if not self.btrfs_mounts:
            self.refresh_btrfs_snapshots()
        sources = self._btrfs_snapshot_sources()
        if not sources:
            self.set_status("No Btrfs subvolumes found (click Refresh to authenticate with sudo).")
            return

        def handle(v: dict | None) -> None:
            if not v or not self._prime_sudo():
                return
            dest = os.path.expanduser(v.get("dest") or str(Path(v["source"]) / ".snapshots"))
            ok, msg = btrfs_snapshot_create(v["source"], dest, sanitize_slug(v["name"]) or "manual",
                                            bool(v.get("readonly")))
            self.refresh_btrfs_snapshots()
            self.set_status(f"✅ {msg}" if ok else f"❌ {msg}")

        self.push_screen(FormModal("📸 Take Btrfs Snapshot", [
            {"kind": "select", "id": "source", "label": "Subvolume to snapshot:", "options": [(p, p) for p in sources]},
            {"kind": "input", "browse": "folder", "id": "dest", "label": "Snapshot folder (blank = <subvolume>/.snapshots):", "value": ""},
            {"kind": "input", "id": "name", "label": "Snapshot name:",
             "value": f"manual-{datetime.now():%Y-%m-%d_%H%M%S}"},
            {"kind": "checkbox", "id": "readonly",
             "label": "Read-only — required for 'Send', and protects the snapshot from changes", "value": True},
        ], "Take Snapshot", "success"), handle)

    def _bsnap_destroy(self) -> None:
        s = self._bsnap_selected()
        if not s:
            return

        def go() -> None:
            if self._prime_sudo():
                ok, msg = btrfs_subvol_delete(s["disk_path"])
                self.refresh_btrfs_snapshots()
                self.set_status(f"✅ {msg}" if ok else f"❌ {msg}")

        self._confirm("Delete Btrfs snapshot?", f"[bold]{s['disk_path']}[/bold] will be permanently deleted.",
                      "Delete", go)

    def _bsnap_copy(self) -> None:
        s = self._bsnap_selected()
        if not s:
            return
        src = Path(s["disk_path"])

        def handle(v: dict | None) -> None:
            if v and v.get("dest") and self._prime_sudo():
                ok, msg = btrfs_snapshot_copy(str(src), os.path.expanduser(v["dest"]))
                self.refresh_btrfs_snapshots()
                self.set_status(f"✅ {msg}" if ok else f"❌ {msg}")

        self.push_screen(FormModal(f"♻️ Restore {src.name} as a Writable Copy", [
            {"kind": "note", "value": "Btrfs has no in-place rollback. This makes a writable subvolume from the "
                                      "snapshot; then swap it in (e.g. rename folders or change the subvol= mount "
                                      "option) when you're ready."},
            {"kind": "input", "id": "dest", "label": "New subvolume path:",
             "value": str(src.parent.parent / f"{src.name}-restored")},
        ], "Create Copy", "primary"), handle)

    # --- Send snapshot to a file or rclone remote ---
    def _snap_send(self, fs: str) -> None:
        if fs == "zfs":
            s = self._zsnap_selected()
            if not s:
                return
            snap_id, short = s["name"], s["name"].replace("/", "_").replace("@", "_")
            locked = zfs_is_encrypted(snap_id.split("@")[0])
            if locked is None:
                self._result(f"📤 Send {snap_id}", False, "Couldn't ask ZFS whether this dataset is encrypted, so nothing "
                             "was sent: an encrypted one would have landed there readable. Try again.")
                return
            src_cmd = f"zfs send {'-w' if locked else '-c'} {shlex.quote(snap_id)}"
            ext, restore_hint = "zfs.zst", "zstd -dc FILE | sudo zfs receive pool/new-dataset"
            if locked:
                restore_hint += (", then sudo zfs load-key pool/new-dataset\nThis dataset is encrypted, and so is the file: "
                                 "restoring it needs the dataset's passphrase (or key file). Keep that somewhere safe")
        else:
            s = self._bsnap_selected()
            if not s:
                return
            snap_id, short = s["disk_path"], Path(s["disk_path"]).name
            src_cmd = f"btrfs send {shlex.quote(snap_id)}"
            ext, restore_hint = "btrfs.zst", "zstd -dc FILE | sudo btrfs receive /path/to/dir"

        def handle(v: dict | None) -> None:
            if not v or not v.get("dest"):
                return
            dest = v["dest"]
            needs = ["zstd"] + (["rclone"] if is_rclone_remote(dest) else [])
            if not self.require_dep_ids(needs, "Send snapshot"):
                return
            def taken() -> None:
                self._result(f"📤 Send {snap_id}", False, f"{dest} exists already. Choose another name: it would be replaced.")

            def send() -> None:
                cmd = snap_send_script(f"sudo {src_cmd}", dest)
                with self.suspend():
                    print(f"\n>>> {cmd}\n")
                    rc = subprocess.run(["bash", "-c", cmd]).returncode
                    unsafe = on_disk_problem(dest) if rc == 0 and not is_rclone_remote(dest) else ""
                    print(f"\n❌ Sent, but {unsafe}" if unsafe else "\n✅ Sent." if rc == 0 else f"\n❌ Failed (exit {rc}).")
                    press_enter()
                self.set_status(f"❌ Sent {snap_id} to {dest}, but {unsafe}" if unsafe else f"✅ Sent {snap_id} to {dest}" if rc == 0 else "❌ Snapshot send failed." + (
                    f" What was sent of it may still be at {dest}.partial: delete that." if rc == 9 else ""))

            def looked(res: tuple[bool | None, str]) -> None:
                there, why = res
                if there is None:
                    self._result(f"📤 Send {snap_id}", False, f"Couldn't look whether {dest} exists already (it would be replaced), so "
                                 f"nothing was sent:\n\n{why}")
                else:
                    (taken if there else send)()

            if is_rclone_remote(dest):
                self._in_background(lambda: remote_file_there(dest), looked, f"⏳ Looking whether {dest} is there already…")
                return
            dest = os.path.expanduser(dest)
            if os.path.lexists(dest):
                taken()
                return
            try:
                Path(dest).parent.mkdir(parents=True, exist_ok=True)
            except OSError as e:
                self._result(f"📤 Send {snap_id}", False, f"Can't write there: {e.strerror or e}")
                return
            send()

        self.push_screen(FormModal(f"📤 Send {snap_id}", [
            {"kind": "note", "value": f"Streams a full send of the snapshot, compressed with zstd.\n"
                                      f"[dim]Restore later with: {restore_hint}[/dim]"},
            {"kind": "input", "browse": "location-file", "id": "dest",
             "label": "Destination file (local path or rclone remote:path/file):",
             "value": str(HOME / f"{short}.{ext}")},
        ], "Send", "primary"), handle)

    # --- Automatic snapshot schedules ---
    def _snapshot_jobs(self, fs: str) -> list[dict]:
        return [j for j in self.state.get("snapshot_jobs", []) if j.get("fs") == fs]

    def _refresh_snapshot_schedules(self, fs: str) -> None:
        t = self.query_one(f"#{'z' if fs == 'zfs' else 'b'}sched-table", DataTable)
        t.clear()
        for j in self._snapshot_jobs(fs):
            state = run_systemctl_system_status(f"{snapshot_unit_base(j)}.timer")
            third = ("yes" if j.get("recursive") else "no") if fs == "zfs" else j.get("dest_dir", "")
            tiers = snapshot_tiers(j)
            rot = (("tiered " + "/".join(f"{n}{u}" for n, u in zip(tiers.split(","), "hdwm"))) if tiers else
                   f"newest {j.get('keep')}" + (f" / ≤{j['max_days']}d" if j.get("max_days") else ""))
            t.add_row(j["name"], j["target"], third, j["schedule"], rot,
                      f"● {state}" if state == "active" else f"○ {state}")

    def _sched_add(self, fs: str, target: str = "") -> None:
        if fs == "zfs":
            targets = self._zfs_dataset_names()
        else:
            if not self.btrfs_mounts:
                self.refresh_btrfs_snapshots()
            targets = self._btrfs_snapshot_sources()
        if not targets:
            self.set_status(f"No {fs} datasets/subvolumes found.")
            return
        fields: list[dict] = [
            {"kind": "note", "value": "Runs as a root systemd timer and rotates its automatic snapshots — tiered "
                                      "(hourly / daily / weekly / monthly) or the newest N. Manual snapshots are "
                                      "never touched."},
            {"kind": "input", "id": "name", "label": "Schedule name (slug):", "value": ""},
            {"kind": "select", "id": "target", "label": "Dataset:" if fs == "zfs" else "Subvolume:",
             "options": [(x, x) for x in targets], **({"value": target} if target in targets else {})},
        ]
        if fs == "btrfs":
            fields.append({"kind": "input", "id": "dest", "label": "Snapshot folder (blank = <subvolume>/.snapshots):",
                           "value": ""})
        fields += [
            {"kind": "select", "id": "sched-preset", "label": "Schedule Preset:",
             "options": [o for o in SCHEDULE_PRESETS if o[1] != "manual"], "value": "hourly"},
            {"kind": "input", "id": "sched-custom", "label": "Systemd OnCalendar Expression:", "value": "hourly"},
            {"kind": "select", "id": "rotation", "label": "Rotation:", "value": "tiers", "options": [
                ("Tiered — the newest of each hour / day / week / month (recommended)", "tiers"),
                ("Keep the newest N", "count")]},
            {"kind": "input", "id": "tiers", "label": "Tiered: how many hourly, daily, weekly, monthly (e.g. 24,7,4,6 "
                                                      "reaches back half a year with ~40 snapshots):", "value": "24,7,4,6"},
            {"kind": "input", "id": "keep", "label": "Keep the newest N automatic snapshots:", "value": "24"},
            {"kind": "input", "id": "max_days", "label": "Rotation: also delete automatic snapshots older than N days "
                                                        "(0 = no age limit):", "value": "0"},
            {"kind": "note", "value": "[dim]Each run takes a snapshot, then rotates: the newest automatic snapshot "
                                      "always survives, manual ones are never touched.[/dim]"},
        ]
        if fs == "zfs":
            fields.append({"kind": "checkbox", "id": "recursive", "label": "Recursive (-r): include child datasets",
                           "value": False})
        existing = {j["name"] for j in self.state.get("snapshot_jobs", [])}

        def validate(v: dict) -> str | None:
            name = sanitize_slug(v.get("name", ""))
            if not name:
                return "Give the schedule a name."
            if name in existing:
                return f"A snapshot schedule named '{name}' already exists."
            if not v.get("sched-custom") or v["sched-custom"].lower() == "manual":
                return "Enter an OnCalendar schedule."
            if oncalendar_problem(v["sched-custom"]):
                return oncalendar_problem(v["sched-custom"])
            if v.get("rotation") == "tiers" and not snapshot_tiers({"tiers": v.get("tiers", "")}):
                return "Tiered: four whole numbers — hourly, daily, weekly, monthly — e.g. 24,7,4,6."
            try:
                if int(v.get("keep", "0")) < 1:
                    return "Keep must be at least 1."
                if int(v.get("max_days") or 0) < 0:
                    return "Days can't be negative."
            except ValueError:
                return "Keep and days must be whole numbers."
            return None

        def handle(v: dict | None) -> None:
            if not v or not self._prime_sudo():
                return
            job = {
                "name": sanitize_slug(v["name"]), "fs": fs, "target": v["target"],
                "schedule": v["sched-custom"], "keep": int(v["keep"]), "recursive": bool(v.get("recursive")),
                "max_days": int(v.get("max_days") or 0),
                "tiers": snapshot_tiers({"tiers": v.get("tiers", "")}) if v.get("rotation") == "tiers" else "",
            }
            if fs == "btrfs":
                # (.snapshots already there is usually snapper's (openSUSE, many Arch setups): never mixed with it)
                # (asked of root: a subvolume like /root is closed to you. Only a clear "not there" means it may be used)
                job["dest_dir"] = os.path.expanduser(v.get("dest") or "") or os.path.join(v["target"], (
                    ".snapshots" if _run_quiet(["sudo", "-n", "test", "!", "-e", os.path.join(v["target"], ".snapshots")], timeout=15)[0] == 0
                    else ".backupmanager-snapshots"))
            ok, msg = generate_snapshot_job(job)
            if ok:
                self.state.setdefault("snapshot_jobs", []).append(job)
                save_state(self.state)
            self._refresh_snapshot_schedules(fs)
            nested = btrfs_nested_mounts(v["target"]) if fs == "btrfs" and ok else []
            if nested:   # (a Btrfs snapshot doesn't include the subvolumes inside it)
                self._show_text("⚠️ Not in these snapshots",
                                f"Snapshots of {v['target']} don't include the separate subvolumes inside it — "
                                "these are mounted there and are NOT in them:\n  " + "\n  ".join(nested) +
                                "\n\nMake a schedule for each one you want snapshots of (often /home).")
            self.set_status(f"✅ {msg}" if ok else f"❌ {msg}")

        self.push_screen(FormModal(f"⏱️ New Automatic {fs.upper() if fs == 'zfs' else 'Btrfs'} Snapshot Schedule",
                                   fields, "Create Schedule", "success", validate), handle)

    def _sched_selected(self, fs: str) -> dict | None:
        return self._table_row(f"{'z' if fs == 'zfs' else 'b'}sched-table", self._snapshot_jobs(fs))

    def _sched_run(self, fs: str) -> None:
        j = self._sched_selected(fs)
        if not j or not self._prime_sudo():
            return
        res = subprocess.run(["sudo", "-n", "systemctl", "start", f"{snapshot_unit_base(j)}.service"],
                             capture_output=True, text=True)
        (self.refresh_zfs_snapshots if fs == "zfs" else self.refresh_btrfs_snapshots)()
        self.set_status(f"✅ Ran snapshot schedule '{j['name']}'." if res.returncode == 0
                        else f"❌ {(res.stderr or res.stdout).strip()}")

    def _sched_edit(self, fs: str) -> None:
        j = self._sched_selected(fs)
        if not j:
            return
        fields = [
            {"kind": "note", "value": f"[bold]{j['name']}[/bold] — {j['target']}"},
            {"kind": "select", "id": "sched-preset", "label": "Schedule Preset:",
             "options": [o for o in SCHEDULE_PRESETS if o[1] != "manual"], "value": "CUSTOM"},
            {"kind": "input", "id": "sched-custom", "label": "Systemd OnCalendar Expression:", "value": j["schedule"]},
            {"kind": "select", "id": "rotation", "label": "Rotation:", "value": "tiers" if snapshot_tiers(j) else "count",
             "options": [("Tiered — the newest of each hour / day / week / month", "tiers"),
                         ("Keep the newest N", "count")]},
            {"kind": "input", "id": "tiers", "label": "Tiered: how many hourly, daily, weekly, monthly:",
             "value": snapshot_tiers(j) or "24,7,4,6"},
            {"kind": "input", "id": "keep", "label": "Keep the newest N automatic snapshots:",
             "value": str(j.get("keep", 24))},
            {"kind": "input", "id": "max_days", "label": "Rotation: also delete automatic snapshots older than N days "
                                                        "(0 = no age limit):", "value": str(j.get("max_days", 0))},
            {"kind": "note", "value": "[dim]Lowering the limits deletes the extra snapshots on the next run — "
                                      "or now, with 🧹 Prune Now.[/dim]"},
        ]

        def validate(v: dict) -> str | None:
            if not v.get("sched-custom") or v["sched-custom"].lower() == "manual":
                return "Enter an OnCalendar schedule."
            if oncalendar_problem(v["sched-custom"]):
                return oncalendar_problem(v["sched-custom"])
            if v.get("rotation") == "tiers" and not snapshot_tiers({"tiers": v.get("tiers", "")}):
                return "Tiered: four whole numbers — hourly, daily, weekly, monthly — e.g. 24,7,4,6."
            try:
                if int(v["keep"]) < 1 or int(v.get("max_days") or 0) < 0:
                    return "Keep must be at least 1 and days 0 or more."
            except ValueError:
                return "Keep and days must be whole numbers."
            return None

        def apply(new: dict) -> None:
            if not self._prime_sudo():
                return
            was = copy.deepcopy(j)
            j.update(new)
            ok, msg = generate_snapshot_job(j)
            if not ok:       # (its script still has the old numbers: so does the list)
                j.clear()
                j.update(was)
            save_state(self.state)
            self._refresh_snapshot_schedules(fs)
            self.set_status(f"✅ {msg}" if ok else f"❌ {msg}")

        def go(v: dict | None) -> None:
            if not v:
                return
            new = {"schedule": v["sched-custom"].strip(), "keep": int(v["keep"]),
                   "max_days": int(v.get("max_days") or 0),
                   "tiers": snapshot_tiers({"tiers": v.get("tiers", "")}) if v.get("rotation") == "tiers" else ""}
            before, after = snapshot_rule_text(j), snapshot_rule_text({**j, **new})
            if before == after:
                apply(new)
                return
            self._confirm("Change how many snapshots are kept?",
                          f"Now: {before}.\nNew: {after}.\n\nAt its next run (or 🧹 Prune Now) every automatic "
                          "snapshot that doesn't fit the new rule is deleted — for good. The newest one always stays; "
                          "manual snapshots are never touched.", "Change It", lambda: apply(new), "error")

        self.push_screen(FormModal(f"✏️ Edit Snapshot Schedule '{j['name']}'", fields, "Save", "success", validate),
                         go)

    def _sched_prune(self, fs: str) -> None:
        j = self._sched_selected(fs)
        if not j:
            return
        rule = snapshot_rule_text(j)

        def go() -> None:
            if not self._prime_sudo():
                return
            ok, msg = generate_snapshot_job(j)   # older scripts don't know --prune-only yet
            if not ok:
                self.set_status(f"❌ {msg}")
                return
            script = _snapshot_lib_dir(snapshot_unit_base(j)) / f"{snapshot_unit_base(j)}.sh"
            self._in_background(lambda: _run_quiet(["sudo", "-n", str(script), "--prune-only"], timeout=3600), done,
                                f"⏳ Removing old snapshots of '{j['name']}'…")

        def done(res: tuple[int, str]) -> None:
            rc, out = res[0], res[1].strip()
            (self.refresh_zfs_snapshots if fs == "zfs" else self.refresh_btrfs_snapshots)()
            n = sum(1 for l in out.splitlines() if l.startswith(("Destroyed", "Delete subvolume")))
            self.set_status(f"✅ Pruned '{j['name']}': {n} snapshot(s) removed." if rc == 0
                            else f"❌ Prune failed: {out[-200:]}")
            if out:
                self._show_text(f"Prune '{j['name']}'", out)

        self._confirm(f"Prune automatic snapshots of '{j['name']}' now?",
                      f"Applies the rotation without taking a new snapshot: {rule}. Automatic snapshots that don't fit it "
                      "are deleted for good. Snapshots you took by hand aren't touched.", "Prune", go, "error")

    def _sched_remove(self, fs: str) -> None:
        j = self._sched_selected(fs)
        if not j:
            return

        def go() -> None:
            if not self._prime_sudo():
                return
            ok, msg = remove_snapshot_job(j)
            self.state["snapshot_jobs"] = [x for x in self.state.get("snapshot_jobs", []) if x is not j]
            save_state(self.state)
            self._refresh_snapshot_schedules(fs)
            self.set_status(f"✅ {msg}" if ok else f"⚠️ Removed from config, but cleanup reported: {msg}")

        self._confirm(f"Remove snapshot schedule '{j['name']}'?",
                      "The timer and script are removed. Snapshots already taken are kept.", "Remove", go, footer=AGREE_RESTORABLE)

    # --- Check the repository before saving a job (password safety) ---
    @work(thread=True, group="repo-probe")
    def _probe_worker(self, kind: str, repo: str, password: str | None, encrypt: bool, on_done, prefix: str = "") -> None:
        try:
            state, detail = probe_repository(kind, repo, password, encrypt, prefix)
        except Exception as e:  # noqa: BLE001  (an error here ended the app, and printed the password with it)
            state, detail = "error", f"{type(e).__name__}: {e}".replace(password or "\0", "…")[:200]
        self.call_from_thread(on_done, state, detail)

    @staticmethod
    def _probe_password(raw: str, *files: str) -> str | None:
        """The password to test with: what was typed, else the first password file that exists."""
        if raw:
            return raw
        for f in files:
            pw = read_password_file(f) if f else None
            if pw is not None:
                return pw
        return None

    def _check_repo_then(self, kind: str, label: str, repo: str, password: str | None, encrypt: bool,
                         import_ticked: bool, save, reopen, prefix: str = "") -> None:
        """Probe `repo`, then call save(mark_import, force_new) or reopen(notice).

        Outcomes:
          exists, password works  -> save as an import (never initialised)
          exists, no password     -> reopen the form asking for the existing password
          exists, wrong password  -> reopen the form saying so
          nothing there           -> save as new (or ask, if "import" was ticked)
          couldn't check          -> ask whether to save anyway
        """
        # (as shown on the screen: never with a login in it - rest:https://user:pw@host/x is checked as it is, shown as rest:https://host/x)
        shown = _strip_logins(repo)
        self.set_status(f"🔍 Checking for an existing {label} repository at {shown}…")

        def done(state: str, detail: str) -> None:
            detail = _strip_logins(detail)      # (restic's own words can name the address, login and all)
            if state == "ok":
                save(True, False)
            elif state == "exists":
                what = f" ({detail})" if detail else ""
                reopen(f"A {label} repository already exists at {shown}{what}. Enter its password — it will be "
                       "imported and used as-is, never re-created.")
            elif state == "badpass":
                reopen(f"That password doesn't unlock the {label} repository at {shown}. Check it and try again.")
            elif state == "missing":
                if not import_ticked:
                    if detail:
                        self.notify(f"{shown}: {detail} — this job's own will be added next to them.", timeout=10)
                    save(False, False)
                    return

                def answer(v: dict | None) -> None:
                    if v is None:
                        reopen(f"No {label} repository was found at {shown}. Check the location.")
                    else:
                        save(False, True)

                self.push_screen(FormModal(
                    "No repository found",
                    [{"kind": "note", "value": f"You marked this as an existing repository, but nothing was found at "
                                               f"[bold]{shown}[/bold]{' for this job: ' + detail if detail else ''}.\n\nCreate a new {label} repository there instead?"}],
                    "Create New Repository", "warning",
                ), answer)
            elif state == "error":
                def answer_err(v: dict | None) -> None:
                    if v is None:
                        reopen(f"Couldn't check {shown}: {detail}")
                    else:
                        save(import_ticked, False)

                self.push_screen(FormModal(
                    "Couldn't check the repository",
                    [{"kind": "note", "value": f"Checking [bold]{shown}[/bold] failed:\n{detail}\n\n"
                                               "Save the job anyway? (Backups will fail until the location and "
                                               "password are right.)"}],
                    "Save Anyway", "warning",
                ), answer_err)
            else:  # skipped
                if detail:
                    self.notify(f"Repository not checked: {detail}", severity="warning", timeout=6)
                save(import_ticked, False)

        self._probe_worker(kind, repo, password, encrypt, done, prefix)

    def _save_restic_entry(self, res: dict) -> None:
        existing = next((j for j in self.state.get("restic_jobs", []) if j["name"] == res["name"]), None)
        # (the editor fills the password-file field with the current main one's: that counts as "not changed")
        if existing and not res.get("raw_pass") and \
                res.get("custom_pass_file", "") in ("", existing.get("password_file", "")) and \
                repo_key(existing.get("repo", "")) != repo_key(res["repo"]):
            # the main location changed to one of the job's other destinations: that one's own password
            promoted = next((r for r in existing.get("extra_repos") or []
                             if repo_key(r.get("repo", "")) == repo_key(res["repo"])), None)
            if promoted and promoted.get("password_file"):
                res["custom_pass_file"] = promoted["password_file"]
        password = self._probe_password(
            res.get("raw_pass", ""),
            res.get("custom_pass_file", ""),
            (existing or {}).get("password_file", ""),
            str(RESTIC_SECRETS_DIR / f"{res['name']}.pass"),
        )

        def save(mark_import: bool, force_new: bool) -> None:
            res["import_existing"] = False if force_new else (mark_import or bool(res.get("import_existing")))
            self._commit_restic_entry(res)
            self._apply_draft_presteps("restic", res["name"], res)
            if existing is None:   # a new job that copies the same folders as another one, somewhere else?
                self.set_timer(1.0, lambda: self._offer_merge(res["name"]))
                self.set_timer(1.2, lambda: self._overlap_notice("restic", res["name"]))
                nj = next((j for j in self.state.get("restic_jobs", []) if j["name"] == res["name"]), None)
                if nj:
                    self.set_timer(2.0, lambda: self._crypt_offer_backup("restic", nj))

        def reopen(notice: str) -> None:
            job_like = {
                "name": res["name"], "source": res["source"], "sources": res.get("sources") or [res["source"]],
                "repo": res["repo"], "schedule": res["schedule"],
                "keep_daily": res["keep_daily"], "keep_weekly": res["keep_weekly"],
                "keep_monthly": res["keep_monthly"], "keep_yearly": res.get("keep_yearly", 0),
                "excludes": res["excludes"],
                "password_file": res.get("custom_pass_file", ""), "import_existing": True,
                "pre_steps": res.get("pre_steps") or [], "pre_strict": bool(res.get("pre_strict")),
                "limits": {"auto_unlock": bool(res.get("auto_unlock"))},
                # the timer and on/off switches as you set them (not "on" again for a paused job)
                "timer_enabled": res.get("timer_enabled", (existing or {}).get("timer_enabled", True)),
                "dest_on": res.get("dest_on"),
                # (the form opened again with "Also back up to" empty: saved like that, that place was never backed up)
                "extra_new": res.get("extra_new") or [], "extra_known": res.get("extra_known") or {},
                **{k: res.get(k, (existing or {}).get(k)) for k in ("keep_hourly", "keep_last", "converted_from")
                   if k in res or k in (existing or {})},
                **(res.get("adv") or {}),       # (⚙️ Advanced, as chosen — not back to "as recommended")
            }

            def handle(again: dict | None) -> None:
                if again:
                    self._save_restic_entry(again)

            self.push_screen(ResticJobModal(existing=existing, prefill=job_like, notice=notice), handle)
            self.set_status("⚠️ " + notice)

        why = ssh_policy_problem([res["repo"]])
        if why:
            reopen(why)
            return
        self._check_repo_then("restic", "Restic", res["repo"], password, False,
                              bool(res.get("import_existing")), save, reopen)

    def _save_backup_entry(self, engine: str, v: dict, existing: dict | None) -> None:
        eng = BACKUP_ENGINES[engine]
        v["excludes"] = excl_text(str(v.get("excludes", "")).splitlines())     # (one per line, as typed)
        srcs, v["excludes"], link_notes = resolve_link_sources(list(v.get("source") or []), v.get("excludes", ""), engine)
        v["source"] = srcs
        for n in link_notes:
            self.notify("🔗 " + n, timeout=12)
        name = sanitize_slug(v.get("name") or (existing or {}).get("name", ""))
        repo = v["repo"].strip()
        if engine == "kopia" and is_rclone_remote(repo):
            repo = f"rclone:{repo}"
        if not is_rclone_remote(repo) and not repo.startswith(("rclone:", "ssh://")):
            repo = os.path.expanduser(repo)
        encrypt = bool(v.get("encrypt"))
        needs_pass = eng["password"] or (engine == "tar" and encrypt)

        def save(mark_import: bool, force_new: bool) -> None:
            v["import"] = False if force_new else (mark_import or bool(v.get("import")))
            self._commit_backup_entry(engine, v, existing)
            self._apply_draft_presteps(engine, name, v)
            if existing is None and engine in ("borg", "tar"):
                self.set_timer(1.0, lambda: self._offer_merge(name, engine))
            if existing is None:
                self.set_timer(1.2, lambda: self._overlap_notice(engine, name))
            if existing is None and engine == "tar":
                nj = next((j for j in self.state.get("backup_jobs", []) if j["name"] == name and
                           j.get("engine") == "tar"), None)
                if nj:
                    self.set_timer(2.0, lambda: self._crypt_offer_backup("tar", nj))

        password = self._probe_password(
            v.get("rawpass", ""),
            v.get("passfile", ""),
            (existing or {}).get("password_file", ""),
            str(RESTIC_SECRETS_DIR / f"{engine}-{name}.pass"),
        )

        def reopen(notice: str, imported: bool = True) -> None:
            job_like = {
                "name": name, "sources": list(v.get("source") or []),
                "source": (list(v.get("source") or []) or [""])[0], "repo": v.get("repo", ""),
                "schedule": v.get("sched-custom") or "manual", "excludes": v.get("excludes", ""),
                "pre_steps": v.get("pre_steps") or [], "pre_strict": bool(v.get("pre_strict")),
                "password_file": v.get("passfile", ""), "import_existing": imported,
                "compression": v.get("compression", "zstd"), "encrypt": encrypt,
                "keep_extra": bool(v.get("keep_extra")),     # (the box came back unticked, and the job was saved without it)
                "limits": {"auto_unlock": bool(v.get("auto_unlock"))},
                **(v.get("adv") or {}),       # (⚙️ Advanced, as chosen)
            }
            for k in ("keep_daily", "keep_weekly", "keep_monthly", "keep_yearly", "keep_last"):
                if k in v:
                    job_like[k] = v[k]
            self._open_backup_job_modal(engine, existing=existing, prefill=job_like, notice=notice)
            self.set_status("⚠️ " + notice)

        why = ssh_policy_problem([repo])
        if why:
            reopen(why, bool(v.get("import")))      # (with everything as typed)
            return
        if not needs_pass:
            save(False, False)
            return

        # (a job that was renamed or merged keeps its archives' old name)
        self._check_repo_then(engine, eng["label"], repo, password, encrypt, bool(v.get("import")), save, reopen,
                              prefix=((existing or {}).get("tag") or name) if engine == "tar" else "")

