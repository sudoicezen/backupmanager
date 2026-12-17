    # =========================================================================================
    # --- NETWORK SHARES: fstab, SMB / NFS client mounts, Samba shares, NFS exports ---
    # =========================================================================================
    def _compose_shares_panes(self) -> ComposeResult:
        with LazyPane(id="view-fstab", classes="view-pane"):
            yield Label("Everything mounted at boot from /etc/fstab. Add network drives with the guided buttons; "
                        "every change is verified first and the previous fstab is kept.", classes="hint")
            with Horizontal(classes="toolbar"):
                yield Button("➕ Add Mount…", variant="success", id="btn-fs-add-mount")
                yield Button("➕ Other Entry…", id="btn-fs-add-raw")
                yield Button("🔄 Refresh", id="btn-fs-refresh")
            with Horizontal(classes="toolbar"):
                yield Button("✏️ Edit…", variant="primary", id="btn-fs-edit")
                yield Button("▶ Mount", id="btn-fs-mount")
                yield Button("⏏ Unmount", id="btn-fs-umount")
                yield Button("⏯ Enable / Disable", variant="warning", id="btn-fs-toggle")
                yield Button("🗑 Remove", variant="error", id="btn-fs-del")
                yield Button("🔍 Verify fstab", id="btn-fs-verify")
                yield Button("🕘 Backups / Restore…", id="btn-fs-restore")
            yield DataTable(id="fs-table")
        with LazyPane(id="view-smbshares", classes="view-pane"):
            yield Label("Share folders from this computer with Windows, macOS and Linux (Samba).", classes="hint")
            yield from self._ns_install_note("shares")
            yield Label("", id="smb-status", classes="ns-needs")
            with Horizontal(classes="toolbar ns-needs"):
                yield Button("➕ Share a Folder…", variant="success", id="btn-smb-add")
                yield Button("✏️ Edit…", variant="primary", id="btn-smb-edit")
                yield Button("🗑 Stop Sharing", variant="error", id="btn-smb-del")
                yield Button("👤 Samba Password…", id="btn-smb-pass")
                yield Button("🔗 How to Connect", id="btn-smb-info")
                yield Button("🔄 Refresh", id="btn-smb-refresh")
            yield DataTable(id="smb-table", classes="ns-needs")
        with LazyPane(id="view-nfsexports", classes="view-pane"):
            yield Label("Share folders from this computer with other Linux machines over NFS.", classes="hint")
            yield from self._ns_install_note("shares")
            yield Label("", id="nfs-status", classes="ns-needs")
            with Horizontal(classes="toolbar ns-needs"):
                yield Button("➕ Share a Folder…", variant="success", id="btn-nfs-add")
                yield Button("✏️ Edit…", variant="primary", id="btn-nfs-edit")
                yield Button("🗑 Stop Sharing", variant="error", id="btn-nfs-del")
                yield Button("🔗 How to Connect", id="btn-nfs-info")
                yield Button("🔄 Refresh", id="btn-nfs-refresh")
            yield DataTable(id="nfs-table", classes="ns-needs")

    def _run_terminal_steps(self, steps: list[list[str]], intro: str = "") -> bool:
        """Run root commands in the real terminal (the user sees output and can answer prompts)."""
        ok = True
        with self.suspend():
            if intro:
                print(f"\n{intro}\n", flush=True)
            ok = run_admin_steps(steps, ">>>")
            log_activity("Admin command", (intro.strip().splitlines() or [shlex.join(steps[0]) if steps else "commands"])[0][:100]
                         + ("" if ok else " (failed)"), "\n".join(shlex.join(c) for c in steps))
            self._wait_enter()
        return ok

    def _wait_enter(self) -> None:
        """"Press Enter to return", in the terminal: Ctrl+C and Ctrl+D count as Enter."""
        main = threading.current_thread() is threading.main_thread()
        old = signal.signal(signal.SIGINT, signal.default_int_handler) if main else None
        try:
            input("\nPress Enter to return to backupmanager… ")
        except (EOFError, KeyboardInterrupt):
            print()
        finally:
            if main:
                signal.signal(signal.SIGINT, old if old is not None else signal.SIG_DFL)

    def _show_text(self, title: str, text: str) -> None:
        self.push_screen(ResticSnapshotsModal(title, text))

    # ----- ZFS pools: a pool's own menu (Enter on it) -----
    def _zpool_row_menu(self) -> list:
        pool = self._table_row("zfs-pools-table", getattr(self, "zfs_pools", []) or [])
        if not pool:
            return []
        name = pool["name"]
        bad = pool["health"] != "ONLINE"
        status = ("🩺 Status (disks, errors, last scrub)", lambda: self._handle_zfs_pool_status(pool))
        replace = ("🔁 Replace a disk" + (" (one is failing / missing)" if bad else "") + "…",
                   lambda: self._zpool_replace(name))
        # the usual next step first: a sick pool → its repair; a healthy one → protecting it
        items = [status, replace] if bad else [status]
        if pool.get("locked"):
            items.append(("🔓 Unlock its encrypted data…", self._zfs_unlock))
        items += [("📸 Schedule automatic snapshots of it…", lambda: self._sched_add("zfs", target=name)),
                  ("📸 Its snapshots (roll back, clone, send)", lambda: self._switch_to_view("view-zfs-snap")),
                  ("🔁 Replicate it to another machine…", lambda: self._rep_new("zfs", source=name)),
                  ("🗓 Monthly scrub schedule (Disk Health)", lambda: self._switch_to_view("view-diskhealth")),
                  ("🏷 Use stable disk names (instead of /dev/sdb, /dev/vdb…)…", lambda: self._zpool_rename_disks(name)),
                  ("🧽 Scrub now — read every block, repair from the redundant copy", lambda: self._zpool_scrub(name))]
        if not bad:
            items.append(replace)
        items += [("🧹 Clear its error counts (after the cause is fixed)", lambda: self._zpool_clear(name)),
                  ("🧹 Remove this pool from this computer (keeps its data)…", lambda: self._zpool_remove(pool)),
                  ("💥 Destroy this pool — erase all its data…", lambda: self._zpool_destroy(pool))]
        return items

    # ----- ZFS datasets: a dataset's own menu (Enter on it) -----
    def _zds_row_menu(self) -> list:
        ds = self._table_row("zfs-datasets-table", getattr(self, "zfs_datasets", []) or [])
        if not ds:
            return []

        def press(bid: str) -> None:
            b = self.query_one(f"#{bid}", Button)
            b.post_message(Button.Pressed(b))
        name, vol = ds["name"], ds["type"] == "volume"
        mp = ds.get("mountpoint") or ""
        items: list = []
        vms = [v["name"] for v in getattr(self, "vm_items", []) or []
               if any(str(d.get("path", "")) == f"/dev/zvol/{name}" for d in v.get("disks", []) or [])]
        if vms:
            items.append((f"🖥 The disk of VM {', '.join(vms)} — open Virtual Machines (backs it up the right way)",
                          lambda: self._switch_to_view("view-vms")))
        items += [("📸 Schedule automatic snapshots of it…", lambda: self._sched_add("zfs", target=name)),
                  ("📸 Its snapshots (roll back, clone, send)", lambda: self._switch_to_view("view-zfs-snap")),
                  ("🔁 Replicate it to another machine…", lambda: self._rep_new("zfs", source=name))]
        if not vol and mp.startswith("/"):
            items.append(("🛟 Back up its files (restic / Borg / Kopia / tar)…",
                          lambda: self._offer_backup_for([mp], name.rsplit("/", 1)[-1])))
        items += [("✏️ Edit properties / mountpoint / tune…", lambda: press("btn-zfs-edit")),
                  ("📏 Space kept free for it (reservation)…" if vol else
                   "📏 Space limits (quota / reservation)…", lambda: self._zds_limits(ds))]
        if not vol:
            items.append(("🗄 SQL OLTP tuning preset", lambda: press("btn-zfs-tune-sql")))
        if "/" in ds["name"]:              # (a pool's own top dataset: that's the pool — Remove it from the pool row)
            items += [("✏️ Rename…", lambda: self._zds_rename(ds)), ("🗑 Delete…", lambda: self._zds_delete(ds))]
        return items

    # ----- Btrfs: a filesystem's / a subvolume's own menu (Enter on it) -----
    def _bfs_row_menu(self) -> list:
        fs = self._table_row("btrfs-fs-table", getattr(self, "btrfs_filesystems", []) or [])
        if not fs:
            return []

        def press(bid: str) -> None:
            b = self.query_one(f"#{bid}", Button)
            b.post_message(Button.Pressed(b))
        return [("📸 Snapshots & schedules", lambda: self._switch_to_view("view-btrfs-snap")),
                ("🗓 Monthly scrub schedule (Disk Health)", lambda: self._switch_to_view("view-diskhealth")),
                ("➕ Create a subvolume on it…", lambda: press("btn-btrfs-create")),
                ("💽 Add a disk to it (Disks & Partitions — Enter on a free disk)",
                 lambda: self._switch_to_view("view-disks"))]

    def _bsv_row_menu(self) -> list:
        sv = self._table_row("btrfs-subvols-table", getattr(self, "btrfs_subvolumes", []) or [])
        if not sv or sv.get("error"):
            return []

        def press(bid: str) -> None:
            b = self.query_one(f"#{bid}", Button)
            b.post_message(Button.Pressed(b))
        try:
            mp = self._btrfs_subvol_path(sv)      # (where it really is — most aren't mounted on their own)
        except Exception:  # noqa: BLE001
            mp = sv.get("mountpoint") or ""
        items: list = []
        if mp.startswith("/"):
            items += [("📸 Schedule automatic snapshots of it…", lambda: self._sched_add("btrfs", target=mp)),
                      ("🔁 Replicate it to another machine…", lambda: self._rep_new("btrfs", source=mp)),
                      ("🛟 Back up its files (restic / Borg / Kopia / tar)…",
                       lambda: self._offer_backup_for([mp], os.path.basename(mp.rstrip("/")) or "data"))]
        items += [("📸 Its snapshots", lambda: self._switch_to_view("view-btrfs-snap")),
                  ("✏️ Edit properties / mountpoint / tune…", lambda: press("btn-btrfs-edit")),
                  ("🗄 SQL OLTP tuning preset", lambda: press("btn-btrfs-tune-sql"))]
        return items

    def _zds_limits(self, ds: dict) -> None:
        name = ds["name"]
        cur = dict(ln.split("\t", 1) for ln in _quiet_out(["zfs", "get", "-H", "-o", "property,value",
                                                           "quota,reservation,used,available", name]).splitlines()
                   if "\t" in ln)
        vol = ds["type"] == "volume"              # (a volume has a fixed size: no quota, only a reservation)
        keys = ("reservation",) if vol else ("quota", "reservation")
        clean = lambda x: "none" if x in ("", "-") else x      # noqa: E731
        fields = [{"kind": "note", "value": (
            f"[bold]{name}[/bold] — uses {cur.get('used', '?')}, {cur.get('available', '?')} available.\n" +
            ("" if vol else "[bold]Quota[/bold]: the most it may use (its snapshots and child datasets included) — "
                            "e.g. so one folder can't fill the whole pool. ") +
            "[bold]Reservation[/bold]: space kept free for it, whatever else fills up. Sizes like 500G or 2T; "
            "none = no limit.")}]
        fields += [{"kind": "input", "id": k, "label": f"{k.capitalize()}:", "value": clean(cur.get(k, "none"))}
                   for k in keys]

        def validate(v: dict) -> str | None:
            for k in keys:
                if not ZFS_SIZE_RE.match(v[k].strip() or "none"):
                    return f"{k.capitalize()}: a size like 500G or 2T, or none."
            return None

        def go(v: dict | None) -> None:
            if not v or not self._prime_sudo():
                return
            new = {k: (v[k].strip() or "none") for k in keys}
            ok, msg = apply_zfs_properties(name, dict(zfs_limits_order(cur.get("quota", "none"), new)))
            self.refresh_zfs_tables()
            self._result("📏 Space limits", ok, msg)
        self.push_screen(FormModal(f"📏 Space limits of {name}", fields, "Apply", "primary", validate), go)

    def _zds_rename(self, ds: dict) -> None:
        name = ds["name"]
        pool = name.split("/", 1)[0]
        users = zfs_dataset_users(self.state, ds)
        fields = [{"kind": "note", "value": f"Renames [bold]{name}[/bold] (within the pool {pool}). If its folder "
                                            "comes from its name (the usual), the folder moves too."},
                  {"kind": "input", "id": "new", "label": "New name:", "value": name}]
        if users:
            fields.append({"kind": "note", "value": "[bold yellow]⚠️ In use by:[/bold yellow] " + ", ".join(users) +
                           ".\nJobs that use it [bold]by folder[/bold] keep looking in the old folder (a sync would make it "
                           "again on the disk underneath); those that use it [bold]by name[/bold] (snapshot schedules, "
                           "replications) fail until you edit them to the new name."})

        def validate(v: dict) -> str | None:
            new = v["new"].strip()
            if not new.startswith(pool + "/") or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/-]*", new) or \
                    "//" in new or new.endswith("/"):
                return f"Keep it in the pool: {pool}/… (letters, digits, _ . : - and / for children)."
            if new == name:
                return "That's its current name."
            return None

        def go(v: dict | None) -> None:
            if not v or not self._prime_sudo():
                return
            rc, out = _run_quiet(["sudo", "-n", "zfs", "rename", name, v["new"].strip()], timeout=60)
            self.refresh_zfs_tables()
            self._result("✏️ Rename", rc == 0, f"{name} is now {v['new'].strip()}." if rc == 0 else out.strip()[-500:])
        self.push_screen(FormModal(f"✏️ Rename {name}", fields, "Rename", "warning", validate), go)

    def _zds_delete(self, ds: dict) -> None:
        """Counted in the background (a pool with thousands of snapshots takes a while), then asked."""
        self.set_status(f"⏳ Looking at what deleting {ds['name']} would take with it…")

        def work() -> None:
            plan = zfs_destroy_plan(ds["name"])
            users = zfs_dataset_users(self.state, ds, plan["mounts"])
            self.call_from_thread(self._zds_delete_ask, ds, plan, users)
        self.run_worker(work, thread=True, group="zfs-delete")

    def _zds_delete_ask(self, ds: dict, plan: dict, users: list[str]) -> None:
        name = ds["name"]
        guards = [f"{m}: {g}" for m in plan["mounts"] for g in [path_guard(m)] if g]
        guard = "; ".join(guards) or None
        what = [f"[bold red]Deletes {name} for good[/bold red] — {ds.get('used', '?')} of data"
                + (f", {len(plan['children'])} dataset(s) inside it" if plan["children"] else "")
                + (f" and {plan['snapshots']} snapshot(s)" if plan["snapshots"] else "")
                + ("" if plan["counted"] else " (what's inside couldn't be counted — it all goes)") +
                ". There's no undo: only a backup brings it back."]
        if plan["children"]:
            what.append("Inside it: " + ", ".join(plan["children"][:8]) + (" …" if len(plan["children"]) > 8 else ""))
        if users:
            what.append("[bold yellow]⚠️ In use by:[/bold yellow] " + ", ".join(users))
        fields: list[dict] = [{"kind": "note", "value": "\n".join(what)}]
        if guard:
            fields += [{"kind": "note", "value": f"[bold red]🛡 PROTECTED: {guard}.[/bold red]"},
                       {"kind": "checkbox", "id": "override", "value": False,
                        "label": "Override the protection — I know what's in it and have a backup"}]
        fields.append({"kind": "input", "id": "confirm", "label": f"Type {name} to confirm:", "value": ""})

        def validate(v: dict) -> str | None:
            if guard and not v.get("override"):
                return "This dataset holds a protected folder — tick the override box if you really mean it."
            if v.get("confirm", "").strip() != name:
                return f"Type {name} exactly to confirm."
            return None

        def go(v: dict | None) -> None:
            if not v or not self._prime_sudo():
                return
            cmd = ["sudo", "zfs", "destroy"] + (["-r"] if plan["children"] or plan["snapshots"] or
                                                  not plan["counted"] else []) + [name]
            ok = self._run_terminal_steps([cmd], f"Deleting the ZFS dataset {name}.")
            log_activity("ZFS", f"Deleted dataset {name}", "" if ok else "failed")
            self.refresh_zfs_tables()
            self.set_status(f"🗑 {name} deleted." if ok else "⚠️ Stopped — see the terminal output. It may be PARTLY "
                            "deleted (snapshots and datasets inside go first): look at the table. Usual causes: a "
                            "clone made from one of its snapshots, a hold on a snapshot, or a folder still in use.")
        self.push_screen(FormModal(f"🗑 Delete {name}", fields, "Delete for Good", "error", validate), go)

    def _handle_zfs_pool_status(self, pool: dict) -> None:
        self._show_text(f"🩺 zpool status {pool['name']}", zpool_status_text(pool["name"]))

    def _zpool_scrub(self, name: str) -> None:
        if not self._prime_sudo():
            return
        rc, out = _run_quiet(["sudo", "-n", "zpool", "scrub", name], timeout=30)
        self._result("🧽 Scrub", rc == 0, f"Scrubbing {name} — it runs in the background (hours on big pools) and "
                     "slows the disks a little meanwhile. 🩺 Status shows its progress and what it repaired."
                     if rc == 0 else out.strip()[-500:])

    def _zpool_clear(self, name: str) -> None:
        def go() -> None:
            if not self._prime_sudo():
                return
            rc, out = _run_quiet(["sudo", "-n", "zpool", "clear", name], timeout=30)
            self._result("🧹 Clear errors", rc == 0, f"{name}'s error counts are back to 0 — if they come back, "
                         "the disk or its cable is failing." if rc == 0 else out.strip()[-500:])
        self._confirm(f"Clear {name}'s error counts?", "Resets the read / write / checksum error counts and lets "
                      "a device that was taken out after errors try again. Do it after you fixed the cause (a "
                      "loose cable, a replaced disk) — it doesn't repair anything itself.", "Clear", go, "warning")

    def _zpool_replace(self, name: str) -> None:
        """Swap one of the pool's disks for a new one: ZFS copies the data onto it (resilver) from the others."""
        if not self.require_dep_ids(["zfs", "sudo"], "Replace a ZFS disk") or not self._prime_sudo():
            return
        members = zpool_members(_quiet_out(["sudo", "-n", "zpool", "status", "-P", name]))
        if not members:
            self._show_text("No devices found", f"Couldn't read {name}'s disks (zpool status).")
            return
        redundant = {dev: red for dev, _st, red in members}
        opts = [(f"{'⚠️ ' if st != 'ONLINE' else ''}{dev.split('|')[-1].rsplit('/', 1)[-1]}  ({st})"
                 + ("" if red else "  — not mirrored"), dev) for dev, st, red in members]
        pools = _quiet_out(["sudo", "-n", "zpool", "list", "-H", "-o", "name"]).split()
        status_all = [_quiet_out(["sudo", "-n", "zpool", "status", "-P", p]) for p in pools]

        def old_chosen(v: dict | None) -> None:
            if not v:
                return
            old = v["old"]

            def fits(x: dict) -> bool:
                if x["type"] not in ("disk", "part") or x["mounts"] or x.get("extended") or x.get("fstype") == "zfs_member":
                    return False
                busy = zpool_member_disks(status_all, getattr(self, "disk_rows", []) or [])
                top = x
                rows = {d["path"]: d for d in getattr(self, "disk_rows", []) or []}
                while top.get("parent") and top["parent"] in rows:
                    top = rows[top["parent"]]
                return top["path"] not in busy        # (never a disk that holds any pool's data, nor a partition on it)

            def new_chosen(d: dict) -> None:
                def go(_v: dict) -> None:
                    if not self._prime_sudo():
                        return
                    # (the same-drive check right before the erase — a drive swapped while the password was typed is
                    # never the one erased; its partitions' old records go too)
                    steps = [*wipe_all_steps(d),
                             ["sudo", "zpool", "replace", name, old.split("|")[0], disk_target(d)]]
                    ok = self._run_terminal_steps(steps, f"Replacing a disk of '{name}': ZFS copies the data onto "
                                                         f"{d['stable'].rsplit('/', 1)[-1]} from the other disks.")
                    self._result("🔁 Replace a disk", ok, (
                        "Started. ZFS is copying the data onto the new disk (resilver) — hours on big disks. Keep the "
                        "other disks connected; 🩺 Status shows the progress. The old disk is let go when it's done."
                        if ok else "Stopped — see the terminal output. The pool is as it was; the new disk may "
                        "already have been erased (that step runs first)."))
                    self.refresh_zfs_tables()
                gone = old.split("|")[0].isdecimal() or dict((dv, st) for dv, st, _r in members)[old] != "ONLINE"
                if redundant.get(old):
                    how = ("ZFS copies its data onto the new disk from the pool's other disks. Until that's done the "
                           "pool has less redundancy — don't remove other disks.")
                elif gone:
                    how = ("[bold red]This disk isn't mirrored: its data exists nowhere else in the pool.[/bold red] "
                           "Replacing it brings the pool back, but what was on it can only come from a backup.")
                else:
                    how = ("This disk isn't mirrored: ZFS copies its data from the old disk onto the new one — keep the "
                           "old one connected until it's done.")
                self._disk_guarded(d, f"🔁 Replace a disk of {name}",
                                   f"[bold red]Erases {d['path'].rsplit('/', 1)[-1]}[/bold red] and puts it in {name} in "
                                   f"place of {old.split('|')[-1].rsplit('/', 1)[-1]}. It must be at least as big. "
                                   + how, [], "Erase & Replace", go)
            self._disk_pick("🔁 The NEW disk (it gets erased)?", fits, new_chosen)
        self.push_screen(FormModal(f"🔁 Replace a disk of {name}", [
            {"kind": "note", "value": "Which disk goes out? (failing / missing ones first). The new one is chosen "
                                      "next; ZFS then copies the data onto it from the pool's other disks."},
            {"kind": "select", "id": "old", "label": "Disk to replace:", "options": opts, "value": opts[0][1]}],
            "Next ›", "primary"), old_chosen)

    # ----- ZFS pools: remove stale / unwanted, import -----
    def _zpool_remove(self, pool: dict) -> None:
        name, health = pool["name"], pool["health"]
        block, warn = zpool_protection(name)
        if block:
            self._show_text("Can't remove this pool", block)
            return
        users = zpool_users(self.state, name)
        # still writable (a mirror with one disk gone is DEGRADED but in use): never forced first
        healthy = health in ("ONLINE", "DEGRADED")
        fields: list[dict] = [
            {"kind": "note", "value": f"[bold]{name}[/bold] — health [bold]{health}[/bold]"},
            {"kind": "note", "value": (
                "Its disks are missing. Removing it makes the system forget the pool (zpool export -f) "
                "— nothing can be written to the missing disks anyway. If the disk comes back you can bring the "
                "pool back with 📥 Import a Pool…." if not healthy else
                ("The pool is healthy. " if health == "ONLINE" else "The pool still works (a disk is missing, its "
                 "redundant copy carries on). ") + "Removing it [bold]unmounts all its datasets[/bold] and detaches it from this "
                "computer (zpool export) — [bold]nothing is erased[/bold]: the data stays on the disks and 📥 Import "
                "a Pool… brings it back (here or on another computer). Close programs using it first — if one still "
                "is, nothing is cut off: you're told, and asked whether to force it.")},
        ]
        if users["fstab"]:
            fields += [{"kind": "note", "value": "fstab entries using this pool:\n" + "\n".join(
                           f"  {e['spec']} → {e['file']}" for e in users["fstab"])},
                       {"kind": "checkbox", "id": "fstab", "value": True,
                        "label": "Disable those fstab entries (so boot doesn't wait for missing volumes)"}]
        if users["snapshots"]:
            fields += [{"kind": "note", "value": "Automatic snapshot schedules for this pool: "
                                                 + ", ".join(j["name"] for j in users["snapshots"])},
                       {"kind": "checkbox", "id": "snaps", "value": True,
                        "label": "Remove those snapshot schedules too"}]
        if warn:
            fields += [{"kind": "note", "value": f"[bold red]🛡 PROTECTED: {warn}.[/bold red]"},
                       {"kind": "checkbox", "id": "override", "value": False,
                        "label": "Override — I know what's on this pool and have closed everything using it"}]
        fields.append({"kind": "input", "id": "confirm", "label": f"Type {name} to confirm:", "value": ""})

        def validate(v: dict) -> str | None:
            if warn and not v.get("override"):
                return "This pool is protected — tick the override box if you really mean it."
            return None if v["confirm"].strip() == name else f"Type {name} exactly to confirm."

        def go(v: dict | None) -> None:
            if not v or not self._prime_sudo():
                return
            q = shlex.quote(name)
            if health == "SUSPENDED":
                # ZFS has frozen all I/O to this pool: every zpool command that touches it (export, clear,
                # set) blocks in the kernel until the disk comes back and can't be killed — so don't run any.
                self._show_text(f"{name} is SUSPENDED", "\n".join([
                    f"ZFS has frozen all I/O to '{name}' because its disk disappeared. While it's in this state",
                    "the kernel won't let any command remove it — they just hang (that's what you saw).",
                    "",
                    "Two ways out:",
                    "  1. Re-attach the disk (e.g. add the virtual disk back to the VM), then run",
                    f"       sudo zpool clear {name} && sudo zpool export {name}",
                    "     — or press 🧹 Remove again once the pool is no longer SUSPENDED.",
                    "  2. Reboot. A pool whose disk is gone isn't imported again at boot, so it simply disappears",
                    "     (you may see one failed import message in the boot log).",
                    "",
                    "The fstab / snapshot-schedule cleanup you ticked is shown below — once it's done, the reboot "
                    "is clean.",
                ]))
                ok = False
            elif healthy:
                # a healthy pool: a plain export — it refuses while a program still uses the pool (nothing is cut
                # off mid-write); forcing it is offered after that, with a typed confirmation
                ok = self._run_terminal_steps([["sudo", "zpool", "export", name]],
                                              f"Detaching ZFS pool {name} from this computer (zpool export). Nothing "
                                              "is erased — 📥 Import a Pool… brings it back.")
                if not ok:
                    self.refresh_zfs_tables()
                    if any(p["name"] == name for p in self.zfs_pools):
                        self._confirm(f"{name} is still in use", f"zpool export refused: a program (or a shell, "
                                      f"a file manager window, a container, an NFS/SMB share) is still using {name} — "
                                      "the terminal said which folder. Best: close it and try again. Forcing "
                                      "it unmounts the datasets anyway: whatever that program was writing is cut off "
                                      "(it may lose that work; the pool itself is fine).", "Force It",
                                      lambda: forced(v), variant="error")
                        self.set_status(f"⚠️ {name} wasn't detached: it's still in use. Nothing was changed.")
                        return
            else:
                # Run the export in the background and give up waiting after 90 s: a command stuck in the
                # kernel can't be killed, but at least backupmanager doesn't hang with it.
                ok = self._run_terminal_steps([
                    ["sudo", "sh", "-c",
                     f"zpool export -f {q} & P=$!; "
                     f"for i in $(seq 90); do kill -0 $P 2>/dev/null || {{ wait $P && echo 'Pool {name} removed.'; "
                     f"exit $?; }}; sleep 1; done; "
                     f"echo; echo 'zpool export is stuck (the pool is waiting for its missing disk).'; "
                     f"echo 'It will finish by itself if the disk comes back; otherwise the pool is gone after "
                     f"the next reboot.'; exit 2"]],
                    f"Removing ZFS pool {name} ({health}) — nothing is erased; the system just forgets it.")
            finish(ok, v)

        def forced(v: dict) -> None:
            if self._run_terminal_steps([["sudo", "zpool", "export", "-f", name]],
                                        f"Forcing ZFS pool {name} off this computer."):
                finish(True, v)
            else:
                self._result("🧹 Remove pool", False, f"Even the forced export of {name} failed — see the terminal "
                             "output. Nothing else was changed (its fstab entries and snapshot schedules stay).")

        def finish(ok: bool, v: dict) -> None:
            notes = self._zpool_forget_users(users, v)
            self.refresh_zfs_tables()
            still = any(p["name"] == name for p in self.zfs_pools)
            self.set_status(("⚠️ " if still else "✅ ") + (
                f"{name} is still listed — it will be gone after a reboot." if still else
                f"Detached pool {name} — its data is still on the disks (📥 Import a Pool… brings it back).")
                + (" " + " ".join(notes) if notes else ""))

        self.push_screen(FormModal(f"🧹 Remove ZFS pool '{name}'", fields, "Remove Pool", "error", validate), go)

    def _zpool_rename_disks(self, name: str) -> None:
        """A pool made with kernel names (/dev/sdb) shows — and is repaired — by those, which can point at another disk
        after a reboot or a new disk. Exporting it and importing it from /dev/disk/by-id (or by-path for disks without
        a serial number) makes ZFS remember the stable names. The data isn't touched."""
        rc, st = _run_quiet(["zpool", "status", "-P", name], timeout=20)     # (-P: the full device paths)
        if rc != 0:
            rc, st = _run_quiet(["sudo", "-n", "zpool", "status", "-P", name], timeout=20)
        if rc != 0:
            self._result("🏷 Stable disk names", False, f"Couldn't read {name}'s disks (zpool status): {st.strip()[-300:]}")
            return
        kern = sorted(set(re.findall(r"(?m)^\s+(/dev/(?:sd|vd|xvd|hd|nvme|mmcblk)[a-z0-9]+)\s", st)))
        if not kern:
            self._result("🏷 Stable disk names", True, f"{name} already uses stable names for its disks — nothing to "
                         "do.")
            return
        q = shlex.quote(name)

        def go() -> None:
            if not self._prime_sudo():
                return
            # -l: encrypted data asks for its passphrase again (else it stays locked); mount -a -t zfs: datasets fstab
            # mounts (mountpoint=legacy) come back too. Exit 3 = imported again, but with the old names.
            ok = self._run_terminal_steps([["sudo", "sh", "-c",
                                            f"zpool export {q} || exit 1; "
                                            f"if zpool import -l -d /dev/disk/by-id -d /dev/disk/by-path {q}; then "
                                            f"mount -a -t zfs; exit 0; fi; "
                                            f"echo 'Importing with stable names failed — importing it as before.'; "
                                            f"zpool import -l {q} && mount -a -t zfs; exit 3"],
                                           ["sudo", "zpool", "status", "-P", name]],
                                          f"Re-importing {name} with stable disk names.")
            self.refresh_zfs_tables()
            back = any(p["name"] == name for p in self.zfs_pools)
            rc2, st2 = _run_quiet(["sudo", "-n", "zpool", "status", "-P", name], timeout=20)
            left = re.findall(r"(?m)^\s+(/dev/(?:sd|vd|xvd|hd|nvme|mmcblk)[a-z0-9]+)\s", st2) if rc2 == 0 else kern
            done = ok and back and not left
            self._result("🏷 Stable disk names", done, f"{name} now uses stable disk names (see the terminal)."
                         if done else "⚠️ It didn't go through — see the terminal. " + (
                             f"The pool is back, still with {', '.join(left)}." if back else
                             f"{name} is exported: 📥 Import a Pool… brings it back."))
        self._confirm(f"🏷 Stable disk names for {name}?", f"{name} refers to "
                      + ", ".join(kern) + " — kernel names that can point at another disk after a reboot or when a "
                      "disk is added (ZFS itself still finds its disks by their labels, but 🩺 Status and 🔁 Replace "
                      "show these names, so the wrong disk could be pulled). This detaches the pool for a moment and "
                      "imports it again from /dev/disk/by-id (by-path for disks without a serial number). The data "
                      "isn't touched. Meanwhile its folders are unmounted — close programs using the pool first (if "
                      "one does, nothing happens) and don't run it during a backup. Encrypted data asks for its "
                      "passphrase again in the terminal.",
                      "Switch Names", go)

    # ----- 💥 Destroy a pool: everything on it goes (zpool destroy) -----
    def _zpool_destroy(self, pool: dict) -> None:
        name = pool["name"]
        if pool["health"] not in ("ONLINE", "DEGRADED"):
            self._show_text(f"💥 Destroy {name}", f"{name} is {pool['health']}: its disks are missing, so ZFS can't "
                            "write to them to destroy it (the command would hang). Instead:\n\n"
                            "  1. 🧹 Remove this pool from this computer (it forgets the pool).\n"
                            "  2. On 💽 Disks & Partitions, Enter on each of its disks that's still there → 🧨 Wipe "
                            "(or make a new pool on it — that erases it too).")
            return
        block, warn = zpool_protection(name)
        if block:
            self._show_text("Can't destroy this pool", block)
            return
        self.set_status(f"⏳ Looking at what destroying {name} would take with it…")

        def work() -> None:
            plan = zfs_destroy_plan(name)
            ds = next((d for d in getattr(self, "zfs_datasets", []) or [] if d["name"] == name), {"name": name})
            users = zfs_dataset_users(self.state, ds, plan["mounts"])
            self.call_from_thread(self._zpool_destroy_ask, pool, plan, users, zpool_users(self.state, name), warn)
        self.run_worker(work, thread=True, group="zfs-delete")

    def _zpool_destroy_ask(self, pool: dict, plan: dict, used_by: list[str], users: dict, warn: str | None) -> None:
        name = pool["name"]
        guards = [f"{m}: {g}" for m in plan["mounts"] for g in [path_guard(m)] if g] + ([warn] if warn else [])
        what = [f"[bold red]Destroys the pool {name} and ERASES EVERYTHING ON IT[/bold red] — "
                f"{pool.get('alloc', '?')} of data"
                + (f", {len(plan['children'])} dataset(s) / volume(s)" if plan["children"] else "")
                + (f" and {plan['snapshots']} snapshot(s)" if plan["snapshots"] else "")
                + ("" if plan["counted"] else " (what's inside couldn't be counted — it all goes)") +
                ". There's no undo: only a backup elsewhere brings it back. Its disks are free afterwards.",
                "[dim]Only want it off this computer (moving the disks, keeping the data)? Cancel, and use 🧹 Remove "
                "this pool instead.[/dim]"]
        if used_by:
            what.append("[bold yellow]⚠️ In use by:[/bold yellow] " + ", ".join(used_by) +
                        " — those jobs fail until you change or remove them.")
        fields: list[dict] = [{"kind": "note", "value": "\n".join(what)}]
        if users["fstab"]:
            fields += [{"kind": "note", "value": "fstab entries using this pool:\n" + "\n".join(
                           f"  {e['spec']} → {e['file']}" for e in users["fstab"])},
                       {"kind": "checkbox", "id": "fstab", "value": True,
                        "label": "Disable those fstab entries (so boot doesn't wait for them)"}]
        if users["snapshots"]:
            fields += [{"kind": "checkbox", "id": "snaps", "value": True,
                        "label": "Remove its snapshot schedules too: " + ", ".join(j["name"] for j in users["snapshots"])}]
        if guards:
            fields += [{"kind": "note", "value": "[bold red]🛡 PROTECTED: " + "; ".join(guards) + ".[/bold red]"},
                       {"kind": "checkbox", "id": "override", "value": False,
                        "label": "Override the protection — I know what's on it and have a backup"}]
        fields.append({"kind": "input", "id": "confirm", "label": f"Type DESTROY {name} to confirm:", "value": ""})

        def validate(v: dict) -> str | None:
            if guards and not v.get("override"):
                return "This pool holds a protected folder — tick the override box if you really mean it."
            if v.get("confirm", "").strip() != f"DESTROY {name}":
                return f"Type DESTROY {name} exactly to confirm."
            return None

        def done(v: dict) -> None:
            log_activity("ZFS", f"Destroyed pool {name}", "")
            notes = self._zpool_forget_users(users, v)
            self.refresh_zfs_tables()
            self.set_status(f"💥 Pool {name} destroyed — its disks are free to reuse."
                            + (" " + " ".join(notes) if notes else ""))

        def forced(v: dict) -> None:
            if self._run_terminal_steps([["sudo", "zpool", "destroy", "-f", name]], f"Forcing the destroy of {name}."):
                done(v)
            else:
                self._result("💥 Destroy pool", False, f"Even the forced destroy of {name} failed — see the "
                             "terminal output. Its fstab entries and snapshot schedules were left as they are.")

        def go(v: dict | None) -> None:
            if not v or not self._prime_sudo():
                return
            # a plain destroy first: it refuses while a program still uses the pool
            if self._run_terminal_steps([["sudo", "zpool", "destroy", name]],
                                        f"Destroying ZFS pool {name} — everything on it is erased."):
                done(v)
                return
            self.refresh_zfs_tables()
            if not any(p["name"] == name for p in self.zfs_pools):
                done(v)
                return
            self.set_status(f"⚠️ {name} wasn't destroyed: it's still in use. Nothing was changed.")
            self._confirm(f"{name} is still in use", "zpool destroy refused: a program (a shell, a file manager, a "
                          "container, a share) still uses it — the terminal said which folder. Best: close it and "
                          "try again. Forcing it erases the pool anyway and cuts that program off.", "Force It",
                          lambda: forced(v), variant="error")
        self.push_screen(FormModal(f"💥 Destroy ZFS pool '{name}'", fields, "Destroy Pool", "error", validate), go)

    def _zpool_forget_users(self, users: dict, v: dict) -> list[str]:
        """A pool that's gone: its fstab entries disabled, its snapshot schedules removed (as ticked)."""
        notes = []
        if v.get("fstab") and users["fstab"]:
            base = read_fstab()
            if base is None:
                notes.append("⚠️ fstab not changed: couldn't read /etc/fstab")
                good, msg = False, ""
            else:
                # the entries found again in the file as it is now (line numbers from when this dialog opened
                # could point at other lines if fstab changed meanwhile)
                want = {(e["spec"], e["file"]) for e in users["fstab"]}
                text = base
                found = [x for x in parse_fstab(base) if (x["spec"], x["file"]) in want and not x["disabled"]]
                for e in sorted(found, key=lambda x: x["line"], reverse=True):
                    text = fstab_with(text, None, e["line"], disabled=True)
                good, msg = apply_fstab(text, base) if found else (True, "")
        if v.get("fstab") and users["fstab"] and base is not None:
            notes.append(f"Disabled {len(found)} fstab entr{'y' if len(found) == 1 else 'ies'}."
                         if good else f"⚠️ fstab not changed: {msg[:200]}")
        if v.get("snaps") and users["snapshots"]:
            for j in users["snapshots"]:
                remove_snapshot_job(j)
            self.state["snapshot_jobs"] = [j for j in self.state.get("snapshot_jobs", [])
                                           if j not in users["snapshots"]]
            save_state(self.state)
            notes.append(f"Removed {len(users['snapshots'])} snapshot schedule(s).")
        return notes

    def _zfs_unlock(self) -> None:
        """🔓 Unlock encrypted ZFS data after a restart: its passphrase, typed in the terminal (never stored here)."""
        if not shutil.which("zfs"):
            self.check_utility_dependencies("view-zfs", silent_if_ok=False)
            return
        roots = zfs_locked_roots()
        if not roots:
            self._result("🔓 Unlock", True, "Nothing is locked: every encrypted dataset's key is loaded.")
            return

        def go(v: dict | None) -> None:
            if not v or not self._prime_sudo():
                return
            pick = [r for i, r in enumerate(roots) if v.get(f"r{i}")]
            if not pick:
                return
            ok = self._run_terminal_steps(zfs_unlock_steps(pick), "Unlocking " + ", ".join(pick) + " — type each "
                                          "passphrase when asked (it isn't shown or stored).")
            self.set_status("🔓 Unlocked and mounted." if ok else "⚠️ Not unlocked — see the terminal output.")
            self.refresh_zfs_tables()
        fields = [{"kind": "note", "value": "These hold encrypted data whose key isn't loaded (after a restart, ZFS "
                                            "asks for the passphrase before anything can read or write there — "
                                            "backups and snapshot schedules that use it fail until then):"}] + [
            {"kind": "checkbox", "id": f"r{i}", "value": True, "label": f"🔒 {r}"} for i, r in enumerate(roots)]
        self.push_screen(FormModal("🔓 Unlock encrypted ZFS data", fields, "Unlock", "primary"), go)

    def _zpool_import(self) -> None:
        if not self._prime_sudo():
            return
        self.set_status("🔍 Looking for pools that can be imported…")

        def work_() -> None:
            pools, err = zpool_importable()
            self.call_from_thread(self._zpool_import_form, pools, err)

        self.run_worker(work_, thread=True, group="zfs-import")

    def _zpool_import_form(self, pools: list[dict], err: str) -> None:
        if err or not pools:
            self._show_text("No pools to import", err or "No exported or foreign pools were found on the connected "
                                                         "disks.")
            return
        fields = [{"kind": "select", "id": "pool", "label": "Pool:", "value": pools[0]["id"] or pools[0]["name"],
                   "options": [(f"{p['name']}  ({p['state']}, id {p['id']})", p["id"] or p["name"]) for p in pools]},
                  {"kind": "text", "value": "\n".join(l for p in pools for l in p["detail"][:25])},
                  {"kind": "checkbox", "id": "force", "value": False,
                   "label": "Force (-f) — needed if the pool was last used by another computer"}]

        def go(v: dict | None) -> None:
            if not v or not self._prime_sudo():
                return
            name = next((p["name"] for p in pools if (p["id"] or p["name"]) == v["pool"]), v["pool"])
            imp = ["sudo", "zpool", "import", *(["-f"] if v["force"] else [])]

            def done(ok: bool) -> None:
                self.refresh_zfs_tables()
                self.set_status("✅ Pool imported." if ok else "⚠️ Import failed — see the terminal output (try Force).")
            # (first without mounting: an old system disk's /home or /var goes over this computer's, which then seems empty)
            if not self._run_terminal_steps([[*imp, "-N", "-o", "cachefile=none", v["pool"]]], "Importing the ZFS pool (nothing is mounted yet)."):
                done(False)
                return
            _rc, out = _run_quiet(["sudo", "-n", "zfs", "list", "-H", "-r", "-o", "mountpoint,canmount", name], timeout=30)
            self.refresh_zfs_tables()
            over = ["(its mount points couldn't be read)"] if _rc else sorted({f[0] for f in (ln.split("\t") for ln in out.splitlines()) if len(f) == 2 and f[1] == "on" and (
                f[0] == "/" or re.match(r"/(home|root|var|usr|etc|boot|opt|srv|tmp|lib|bin|sbin)(/|$)", f[0]))})
            out_again = ["sudo", "zpool", "export", name]
            if not over:
                done(self._run_terminal_steps([out_again, [*imp, v["pool"]]], "Importing it with its folders."))
                return
            self._menu_fns(f"⚠️ '{name}' wants to mount over this computer's own folders: {', '.join(over[:6])}. What was in them would seem "
                           "gone while it's there. Where should it go?", [
                               (f"Under /mnt/{name} (recommended)", lambda: done(self._run_terminal_steps(
                                   [out_again, [*imp, "-R", f"/mnt/{name}", v["pool"]]], f"Importing it under /mnt/{name} (until the next restart)."))),
                               ("Don't mount it (it's gone from here after the next restart: import it again then)", lambda: done(True)),
                               ("Where it says, over this computer's folders…", lambda: self._confirm(
                                   "Mount over this computer's folders?", ", ".join(over) + " are covered by the pool's while it's imported. Programs "
                                   "that use them may fail.", "Mount them there", lambda: done(self._run_terminal_steps(
                                       [out_again, [*imp, v["pool"]]], "Importing it with its folders."))))])

        self.push_screen(FormModal("📥 Import a ZFS pool", fields, "Import", "success"), go)

