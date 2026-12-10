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
            try:
                input("\nPress Enter to return to backupmanager… ")
            except EOFError:
                pass
        return ok

    def _show_text(self, title: str, text: str) -> None:
        self.push_screen(ResticSnapshotsModal(title, text))

    # ----- ZFS pools: remove stale / unwanted, import -----
    def _zpool_remove(self, pool: dict) -> None:
        name, health = pool["name"], pool["health"]
        block, warn = zpool_protection(name)
        if block:
            self._show_text("Can't remove this pool", block)
            return
        users = zpool_users(self.state, name)
        healthy = health == "ONLINE"
        fields: list[dict] = [
            {"kind": "note", "value": f"[bold]{name}[/bold] — health [bold]{health}[/bold]"},
            {"kind": "note", "value": (
                "Its disks are missing or failing. Removing it makes the system forget the pool (zpool export -f) "
                "— nothing can be written to the missing disks anyway. If the disk comes back you can bring the "
                "pool back with 📥 Import a Pool…." if not healthy else
                "The pool is healthy. Removing it [bold]unmounts all its datasets[/bold] and detaches it (zpool "
                "export) — the data stays on the disks and 📥 Import a Pool… brings it back. Programs using it "
                "must be closed first.")},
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
                    f"Removing ZFS pool {name} ({health}).")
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
            self.refresh_zfs_tables()
            still = any(p["name"] == name for p in self.zfs_pools)
            self.set_status(("⚠️ " if still else "✅ ") + (
                f"{name} is still listed — it will be gone after a reboot." if still else f"Removed pool {name}.")
                + (" " + " ".join(notes) if notes else ""))

        self.push_screen(FormModal(f"🧹 Remove ZFS pool '{name}'", fields, "Remove Pool", "error", validate), go)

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
            ok = self._run_terminal_steps([["sudo", "zpool", "import", *(["-f"] if v["force"] else []), v["pool"]]],
                                          "Importing ZFS pool.")
            self.refresh_zfs_tables()
            self.set_status("✅ Pool imported." if ok else "⚠️ Import failed — see the terminal output (try Force).")

        self.push_screen(FormModal("📥 Import a ZFS pool", fields, "Import", "success"), go)

