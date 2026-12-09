    # ---------------- fstab page ----------------
    def refresh_fstab_page(self) -> None:
        try:
            self.fstab_text = FSTAB_PATH.read_text()
        except OSError as e:
            self.fstab_text = ""   # (shown empty; a save is refused — apply_fstab reads it again itself)
            self.set_status(f"⚠️ Can't read /etc/fstab: {e.strerror or e} — changes here are refused until it can be read")
        self.fstab_entries = parse_fstab(self.fstab_text)
        mounted = mounted_targets()
        t = self.query_one("#fs-table", DataTable)
        prev = t.cursor_row
        t.clear()
        for e in self.fstab_entries:
            fs = mounted.get(e["file"])
            if e["disabled"]:
                st = "⏸ disabled"
            elif fs and fs != "autofs":
                st = "✅ mounted"
            elif fs == "autofs":
                st = "💤 on access"
            elif e["type"] == "swap":
                st = "↔ swap"
            else:
                st = "○ not mounted"
            what = e["spec"] + (f"  ({e['label']})" if e["label"] else "")
            opts = e["options"] if len(e["options"]) <= 60 else e["options"][:57] + "…"
            t.add_row(st, what, e["file"], e["type"], opts)
        if prev is not None and 0 <= prev < t.row_count:
            t.move_cursor(row=prev)

    def _fs_selected(self) -> dict | None:
        t = self.query_one("#fs-table", DataTable)
        ents = getattr(self, "fstab_entries", [])
        if ents and t.cursor_row is not None and 0 <= t.cursor_row < len(ents):
            return ents[t.cursor_row]
        self.set_status("Select an fstab entry first.")
        return None

    @staticmethod
    def _fs_is_system(e: dict) -> bool:
        return e["file"] in SYSTEM_MOUNTPOINTS or e["type"] == "swap"

    def _fs_save(self, new_text: str, done_msg: str, mount_after: dict | None = None,
                 based_on: str | None = None, after=None, whole_file: bool = False) -> None:
        """based_on: the fstab text the edit was made from (default: what this page last read). after: run once this
        very save went through (never by a later one: a cancelled step mustn't happen on the next save)."""
        if not self._prime_sudo():
            self.set_status("Changing /etc/fstab needs sudo; nothing was changed.")
            return
        self.set_status("⏳ Checking and saving /etc/fstab…")
        if based_on is None:
            based_on = getattr(self, "fstab_text", None) or None
        self._fs_save_worker(new_text, done_msg, mount_after, based_on, after, whole_file)

    @work(thread=True, group="fstab")
    def _fs_save_worker(self, new_text: str, done_msg: str, mount_after: dict | None,
                        based_on: str | None = None, after=None, whole_file: bool = False) -> None:
        ok, msg = apply_fstab(new_text, based_on, whole_file)
        mmsg = ""
        if ok and mount_after:
            mok, mmsg = mount_entry_now(mount_after)
            mmsg = ("✅ " if mok else "⚠️ Saved, but mounting failed: ") + mmsg
        self.call_from_thread(self._fs_saved, ok, msg, done_msg, mmsg, after)

    def _fs_saved(self, ok: bool, msg: str, done_msg: str, mmsg: str, after=None) -> None:
        self.refresh_fstab_page()
        if ok and after:
            after()
        if ok:
            self.set_status(f"✅ {done_msg} {mmsg}".strip())
            if mmsg.startswith("⚠️"):
                self._show_text("Mount failed", mmsg)
        else:
            self.set_status("❌ /etc/fstab was not changed.")
            self._show_text("fstab not changed", msg)

    def _fs_moved(self, e: dict, entry: dict, text: str, base: str | None = None) -> None:
        """The mount point changed: offer to move the jobs that use it, and to remount it there now."""
        old, new = e["file"].rstrip("/"), entry["file"].rstrip("/")
        users = path_users(self.state, old)
        mounted_now = any(mp == old for _s, mp, _t in _proc_mounts())
        fields = [{"kind": "note", "value": f"The mount point changes from [bold]{old}[/bold] to [bold]{new}[/bold]."}]
        if users:
            fields += [
                {"kind": "note", "value": f"These use folders in {old}:\n" + "\n".join(f"  • {u}" for u in users[:25])
                                          + (f"\n  … and {len(users) - 25} more" if len(users) > 25 else "")},
                {"kind": "checkbox", "id": "carry", "value": True,
                 "label": f"Update them to {new} too (settings and scripts; their .sync safety markers keep them "
                          "from running against an empty folder in between)"}]
        else:
            fields.append({"kind": "note", "value": "No mounts, jobs, schedules, stacks or shares use it."})
        if mounted_now:
            fields.append({"kind": "checkbox", "id": "remount", "value": True,
                           "label": f"Move it now — unmount {old} and mount it at {new} (fails safely if something "
                                    "is using it; otherwise it moves at the next reboot)"})

        def go(v: dict | None) -> None:
            if v is None:
                return

            def finish(notes: list[str]) -> None:
                if v.get("carry") and users:
                    notes += move_path_everywhere(self.state, old, new, True)
                    self.refresh_all()
                self._result(f"Mount point moved to {new}", not any(n.startswith("❌") for n in notes),
                             "\n".join(notes) or "fstab updated.")

            def remount() -> None:   # in the background: unmounting / mounting a network share can take a minute
                notes = []
                rc, out = _run_quiet(["sudo", "-n", "umount", old], timeout=60)
                if rc == 0:
                    mok, mmsg = mount_entry_now(entry)
                    notes.append(("✅ " if mok else "⚠️ ") + (f"Now mounted at {new}." if mok else mmsg))
                else:
                    notes.append(f"⚠️ {old} is busy, so it stays there until a reboot or until you ⏏ Unmount and "
                                 f"▶ Mount it: {out.strip()[-160:]}")
                self.call_from_thread(finish, notes)

            def after() -> None:
                if v.get("remount"):
                    self.set_status(f"⏳ Moving the mount from {old} to {new}…")
                    self.run_worker(remount, thread=True, group="fstab-move")
                else:
                    finish([])
            self._fs_save(text, f"Updated {new} (was {old}).", based_on=base, after=after)

        self.push_screen(FormModal("📂 Mount point changed", fields, "Save", "primary"), go)

    def _fs_raw_editor(self, e: dict | None) -> None:
        base = self.fstab_text   # what the edit is made from (e's line number belongs to this text)
        cur = e or {"spec": "", "file": "", "type": "", "options": "defaults", "dump": "0", "pass": "0", "label": ""}
        system = bool(e) and self._fs_is_system(e)
        fields = []
        if system:
            fields.append({"kind": "note", "value": "[bold red]This is a system entry.[/bold red] A mistake here can "
                                                   "stop the computer from booting. The previous fstab is kept."})
        fields += [
            {"kind": "input", "id": "label", "label": "Description (optional, shown above the entry):",
             "value": cur.get("label", "")},
            {"kind": "input", "id": "spec", "label": "What to mount (device, UUID=…, //server/share, server:/path):",
             "value": cur["spec"]},
            {"kind": "input", "id": "file", "label": "Mount point (folder):", "value": cur["file"]},
            {"kind": "input", "id": "type", "label": "Filesystem type (ext4, btrfs, xfs, cifs, nfs, …):",
             "value": cur["type"]},
            {"kind": "input", "id": "options", "label": "Options (comma separated):", "value": cur["options"]},
            {"kind": "input", "id": "dump", "label": "Dump (usually 0):", "value": str(cur["dump"])},
            {"kind": "input", "id": "pass", "label": "fsck order (0 = never, 1 = root, 2 = others):",
             "value": str(cur["pass"])},
        ]
        if system:
            fields.append({"kind": "checkbox", "id": "sure", "label": "I understand this is a system entry", "value": False})

        def validate(v: dict) -> str | None:
            if not v["spec"] or not v["file"] or not v["type"]:
                return "What to mount, mount point and type are all required."
            if not (v["file"].startswith("/") or v["file"] in ("none", "swap")):
                return "The mount point must be an absolute path (or 'none' for swap)."
            if not v["dump"].isdigit() or not v["pass"].isdigit():
                return "Dump and fsck order are numbers."
            if system and not v.get("sure"):
                return "Tick the confirmation box to change a system entry."
            for o in getattr(self, "fstab_entries", []):
                if o["file"] == v["file"] and (not e or o["line"] != e["line"]) and v["file"] not in ("none", "swap"):
                    return f"{v['file']} is already used by another entry."
            changed = not e or (v["spec"], v["options"]) != (e["spec"], e["options"])
            return fstab_source_problem(v) if changed else None

        def handle(v: dict | None) -> None:
            if not v:
                return
            entry = {k: v[k] for k in ("spec", "file", "type", "options", "dump", "pass", "label")}
            text = fstab_with(base, entry, e["line"] if e else None)
            if entry["file"] in ("none", "swap"):
                self._fs_save(text, f"{'Updated' if e else 'Added'} {entry['file']}.", based_on=base)
                return
            moved = bool(e) and e["file"] not in ("none", "swap") and \
                e["file"].rstrip("/") != entry["file"].rstrip("/")
            self._mount_guard("fstab", entry["spec"], entry["file"], e,
                              lambda: self._fs_moved(e, entry, text, base) if moved else
                              self._fs_save(text, f"{'Updated' if e else 'Added'} {entry['file']}.", based_on=base))

        self.push_screen(FormModal("✏️ Edit fstab entry" if e else "➕ New fstab entry", fields,
                                   "Save", "primary", validate), handle)

    # ----- guided SMB mount -----
    def _fs_wizard_smb(self) -> None:
        if not self.require_dep_ids(["cifs", "sudo"], "Connect an SMB share"):
            return
        fields = [
            {"kind": "note", "value": "Step 1 of 3 — the server. Use its name (nas.local) or IP address."},
            {"kind": "input", "id": "server", "label": "Server:", "placeholder": "nas.local or 192.168.1.20"},
            {"kind": "checkbox", "id": "guest", "label": "No password (guest access)", "value": False},
            {"kind": "input", "id": "user", "label": "Username on the server:", "value": ""},
            {"kind": "input", "id": "password", "label": "Password:", "password": True},
            {"kind": "input", "id": "domain", "label": "Domain / workgroup (usually leave empty):"},
        ]

        def validate(v):
            if not re.match(r"^[A-Za-z0-9._:-]+$", v["server"] or ""):
                return "Enter the server's name or IP address (no slashes)."
            if not v["guest"] and not v["user"]:
                return "Enter a username, or tick 'No password'."
            return None

        def step1(v):
            if v:
                self.set_status(f"🔍 Asking {v['server']} for its shares…")
                self._smb_list_worker(v)

        self.push_screen(FormModal("🗂 Connect an SMB / Windows share", fields, "Next ›", "primary", validate), step1)

    @work(thread=True, group="share-list")
    def _smb_list_worker(self, v: dict) -> None:
        shares, err = list_smb_shares(v["server"], v["user"], v["password"], v["domain"], v["guest"])
        self.call_from_thread(self._fs_wizard_smb2, v, shares, err)

    def _fs_wizard_smb2(self, v: dict, shares: list[str], err: str) -> None:
        self.set_status(f"Found {len(shares)} share(s) on {v['server']}." if shares else f"ℹ️ {err}")
        users = local_users() or [(os.environ.get("USER", "root"), os.getuid(), os.getgid())]
        fields = [{"kind": "note", "value": f"Step 2 of 3 — which share on [bold]{v['server']}[/bold], and where it "
                                            "appears on this computer."}]
        if shares:
            fields.append({"kind": "select", "id": "share", "label": "Share:", "options": [(x, x) for x in shares]})
        else:
            fields.append({"kind": "note", "value": f"[yellow]Couldn't list shares: {err}[/yellow]"})
            fields.append({"kind": "input", "id": "share", "label": "Share name:", "placeholder": "media"})
        fields += [
            {"kind": "input", "id": "target", "label": "Mount point (empty = /mnt/<server>/<share>):"},
            {"kind": "select", "id": "owner", "label": "Files appear owned by (local user):",
             "options": [(f"{n} (uid {u})", f"{u}:{g}") for n, u, g in users]},
            {"kind": "select", "id": "when", "label": "Mount it:", "options": [
                ("On first access (recommended: never slows booting)", "automount"),
                ("At boot", "boot"), ("Only when I press Mount", "manual")]},
            {"kind": "select", "id": "vers", "label": "SMB version:", "options": [
                ("Automatic (recommended)", "auto"), ("3.1.1", "3.1.1"), ("3.0", "3.0"), ("2.1", "2.1"),
                ("1.0 — very old NAS only (insecure)", "1.0")]},
            {"kind": "checkbox", "id": "readonly", "label": "Read-only", "value": False},
            {"kind": "checkbox", "id": "test", "label": "Test the connection before saving", "value": True},
        ]
        used = {e["file"] for e in getattr(self, "fstab_entries", [])}

        def validate(x):
            if not re.match(r"^[^/\\]+$", x["share"] or ""):
                return "Enter the share name (just the name, no slashes)."
            tgt = x["target"] or f"/mnt/{v['server']}/{x['share']}"
            if not tgt.startswith("/") or tgt.rstrip("/") in SYSTEM_MOUNTPOINTS:
                return "Pick an absolute folder that isn't a system folder (e.g. /mnt/nas/media)."
            if tgt in used:
                return f"{tgt} is already used in fstab."
            return None

        def step2(x):
            if not x:
                return
            uid, gid = (int(n) for n in x["owner"].split(":"))
            spec = {**v, **x, "uid": uid, "gid": gid,
                    "target": (x["target"] or f"/mnt/{v['server']}/{x['share']}").rstrip("/")}
            self._fs_wizard_smb3(spec)

        self.push_screen(FormModal("🗂 Connect an SMB / Windows share", fields, "Next ›", "primary", validate), step2)

    def _fs_wizard_smb3(self, x: dict) -> None:
        cred = cred_file_for(x["server"], x["share"])
        opts = cifs_options(x, str(cred))
        entry = {"spec": f"//{x['server']}/{x['share']}", "file": x["target"], "type": "cifs", "options": opts,
                 "dump": "0", "pass": "0", "label": f"SMB share {x['share']} on {x['server']}"}
        summary = (f"This line is added to /etc/fstab:\n\n{fstab_line(entry)}\n\n"
                   + ("Guest access: no credentials file.\n" if x["guest"] else
                      f"Your username and password go in {cred}\n(readable by root only — fstab itself is "
                      "readable by every user, so passwords never go there).\n")
                   + f"\nThe folder {x['target']} is created if needed."
                   + ("\nThe connection is tested first; nothing is saved if it fails." if x["test"] else ""))
        fields = [{"kind": "note", "value": "Step 3 of 3 — check and save."}, {"kind": "text", "value": summary}]

        def go(v):
            if v is None:
                return
            if not self._prime_sudo():
                self.set_status("Saving needs sudo; nothing was changed.")
                return
            self._mount_guard("fstab", entry["spec"], entry["file"], None, lambda: (
                self.set_status("⏳ Connecting…" if x["test"] else "⏳ Saving…"),
                self._fs_netmount_worker(entry, x, None if x["guest"] else cred)))

        self.push_screen(FormModal("🗂 Connect an SMB / Windows share", fields, "Save & Mount", "success"), go)

    @work(thread=True, group="fstab")
    def _fs_netmount_worker(self, entry: dict, x: dict, cred: Path | None) -> None:
        test_opts = entry["options"]
        tcred = None
        if cred is not None:
            data = cifs_credentials_text(x["user"], x["password"], x.get("domain", "")).encode()
            try:
                in_use = str(cred) in (read_fstab() or "")
            except OSError:
                in_use = False
            if in_use:   # another mount already uses this login file: changing it would change that one's login
                cred = cred.with_name(f"{cred.stem}-{secrets.token_hex(3)}.cred")
                entry = {**entry, "options": cifs_options(x, str(cred))}
            if x.get("test"):   # tested with a login file of its own: a typo never touches a saved one
                tcred = cred.with_name(f".test-{secrets.token_hex(4)}.cred")
                ok, err = _sudo_install_bytes(data, tcred, 0o600)
                if not ok:
                    self.call_from_thread(self._fs_saved, False, f"Couldn't write {tcred}: {err}", "", "")
                    return
                test_opts = cifs_options(x, str(tcred))
        if x.get("test"):
            try:
                ok, msg = test_mount(entry["spec"], entry["type"], test_opts)
            finally:
                if tcred is not None:
                    subprocess.run(["sudo", "-n", "rm", "-f", "--", str(tcred)], capture_output=True)
            if not ok:
                self.call_from_thread(self._fs_saved, False,
                                      f"The test connection failed, so fstab wasn't changed:\n\n{msg}", "", "")
                return
        if cred is not None:
            ok, err = _sudo_install_bytes(data, cred, 0o600)
            if not ok:
                self.call_from_thread(self._fs_saved, False, f"Couldn't write {cred}: {err}", "", "")
                return
        base = read_fstab()
        if base is None:
            self.call_from_thread(self._fs_saved, False, "Couldn't read /etc/fstab — nothing was changed.", "", "")
            return
        text = fstab_with(base, entry)
        ok, msg = apply_fstab(text, base)
        mmsg = ""
        if ok and x.get("when") != "manual":
            mok, mmsg = mount_entry_now({**entry})
            mmsg = ("✅ " if mok else "⚠️ Saved, but mounting failed: ") + mmsg
        self.call_from_thread(self._fs_saved, ok, msg, f"Added {entry['spec']} → {entry['file']}.", mmsg)

    # ----- guided NFS mount -----
    def _fs_wizard_nfs(self) -> None:
        if not self.require_dep_ids(["nfs-client", "sudo"], "Connect an NFS share"):
            return
        fields = [
            {"kind": "note", "value": "Step 1 of 3 — the NFS server's name or IP address."},
            {"kind": "input", "id": "server", "label": "Server:", "placeholder": "nas.local or 192.168.1.20"},
        ]

        def validate(v):
            return None if re.match(r"^[A-Za-z0-9._:-]+$", v["server"] or "") else \
                "Enter the server's name or IP address."

        def step1(v):
            if v:
                self.set_status(f"🔍 Asking {v['server']} for its exports…")
                self._nfs_list_worker(v)

        self.push_screen(FormModal("🗂 Connect an NFS share", fields, "Next ›", "primary", validate), step1)

    @work(thread=True, group="share-list")
    def _nfs_list_worker(self, v: dict) -> None:
        exports, err = list_nfs_exports(v["server"])
        self.call_from_thread(self._fs_wizard_nfs2, v, exports, err)

    def _fs_wizard_nfs2(self, v: dict, exports: list[str], err: str) -> None:
        self.set_status(f"Found {len(exports)} export(s) on {v['server']}." if exports else f"ℹ️ {err}")
        fields = [{"kind": "note", "value": f"Step 2 of 3 — which export on [bold]{v['server']}[/bold], and where it "
                                            "appears on this computer."}]
        if exports:
            fields.append({"kind": "select", "id": "export", "label": "Export:", "options": [(x, x) for x in exports]})
        else:
            fields.append({"kind": "note", "value": f"[yellow]{err}[/yellow]"})
            fields.append({"kind": "input", "id": "export", "label": "Export path on the server:",
                           "placeholder": "/srv/share"})
        fields += [
            {"kind": "input", "id": "target", "label": "Mount point (empty = /mnt/<server>-<folder>):"},
            {"kind": "select", "id": "when", "label": "Mount it:", "options": [
                ("On first access (recommended: never slows booting)", "automount"),
                ("At boot", "boot"), ("Only when I press Mount", "manual")]},
            {"kind": "select", "id": "vers", "label": "NFS version:", "options": [
                ("Automatic (recommended)", "auto"), ("4.2", "4.2"), ("4.1", "4.1"), ("4", "4"), ("3", "3")]},
            {"kind": "checkbox", "id": "readonly", "label": "Read-only", "value": False},
            {"kind": "checkbox", "id": "soft",
             "label": "Don't freeze programs if the server disappears (soft) — but writes in progress can fail",
             "value": False},
            {"kind": "checkbox", "id": "test", "label": "Test the connection before saving", "value": True},
        ]
        used = {e["file"] for e in getattr(self, "fstab_entries", [])}

        def validate(x):
            if not (x["export"] or "").startswith("/"):
                return "The export path starts with / (e.g. /srv/share)."
            base = os.path.basename(x["export"].rstrip("/")) or "root"
            tgt = x["target"] or f"/mnt/{v['server']}-{base}"
            if not tgt.startswith("/") or tgt.rstrip("/") in SYSTEM_MOUNTPOINTS:
                return "Pick an absolute folder that isn't a system folder."
            if tgt in used:
                return f"{tgt} is already used in fstab."
            return None

        def step2(x):
            if not x:
                return
            base = os.path.basename(x["export"].rstrip("/")) or "root"
            spec = {**v, **x, "target": (x["target"] or f"/mnt/{v['server']}-{base}").rstrip("/")}
            entry = {"spec": f"{v['server']}:{x['export']}", "file": spec["target"], "type": "nfs",
                     "options": nfs_options(spec), "dump": "0", "pass": "0",
                     "label": f"NFS export {x['export']} on {v['server']}"}
            summary = (f"This line is added to /etc/fstab:\n\n{fstab_line(entry)}\n\nThe folder {entry['file']} is "
                       "created if needed." + ("\nThe connection is tested first; nothing is saved if it fails."
                                               if x["test"] else ""))

            def go(ok):
                if ok is None:
                    return
                if not self._prime_sudo():
                    self.set_status("Saving needs sudo; nothing was changed.")
                    return
                self._mount_guard("fstab", entry["spec"], entry["file"], None, lambda: (
                    self.set_status("⏳ Connecting…" if x["test"] else "⏳ Saving…"),
                    self._fs_netmount_worker(entry, spec, None)))

            self.push_screen(FormModal("🗂 Connect an NFS share",
                                       [{"kind": "note", "value": "Step 3 of 3 — check and save."},
                                        {"kind": "text", "value": summary}], "Save & Mount", "success"), go)

        self.push_screen(FormModal("🗂 Connect an NFS share", fields, "Next ›", "primary", validate), step2)

    def _handle_fstab_button(self, bid: str) -> bool:
        if not bid.startswith("btn-fs-"):
            return False
        if bid == "btn-fs-refresh":
            self.refresh_fstab_page()
            self.set_status("fstab reloaded.")
        elif bid == "btn-fs-add-mount":
            self._fs_add_mount()
        elif bid == "btn-fs-add-smb":
            self._fs_wizard_smb()
        elif bid == "btn-fs-add-nfs":
            self._fs_wizard_nfs()
        elif bid == "btn-fs-add-raw":
            self._fs_raw_editor(None)
        elif bid == "btn-fs-verify":
            ok, report = fstab_verify(getattr(self, "fstab_text", "") or FSTAB_PATH.read_text())
            self._show_text("✅ fstab looks valid" if ok else "❌ fstab has errors", report or "No problems found.")
        elif bid == "btn-fs-restore":
            self._fs_restore()
        else:
            e = self._fs_selected()
            if not e:
                return True
            if bid == "btn-fs-edit":
                self._fs_raw_editor(e)
            elif bid in ("btn-fs-mount", "btn-fs-umount"):
                if not self._prime_sudo():
                    return True
                self._fs_mount_worker(e, bid == "btn-fs-mount")
            elif bid == "btn-fs-toggle":
                off = not e["disabled"]
                base = self.fstab_text
                text = fstab_with(base, None, e["line"], disabled=off)

                def go_toggle() -> None:
                    self._fs_save(text, f"{'Disabled' if off else 'Enabled'} {e['file']}.", based_on=base)

                if off and self._fs_is_system(e):
                    self._confirm("Disable a system entry?", f"[bold red]{e['file']}[/bold red] is a system mount; "
                                  "disabling it can stop the computer from booting.", "Disable", go_toggle, "warning")
                else:
                    go_toggle()
            elif bid == "btn-fs-del":
                base = self.fstab_text
                text = fstab_with(base, None, e["line"], remove=True)
                body = (f"Removes [bold]{e['spec']}[/bold] → {e['file']} from /etc/fstab (it stays mounted until "
                        "you unmount or reboot; the previous fstab is kept as a backup).")
                if self._fs_is_system(e):
                    body = "[bold red]This is a system entry — removing it can stop the computer from booting.[/bold red]\n\n" + body
                if e["type"] in ("cifs", "smb3") and "credentials=" in e["options"]:
                    body += "\n\nThe credentials file it uses is left in place."
                self._confirm("Remove fstab entry?", body, "Remove",
                              lambda: self._fs_save(text, f"Removed {e['file']}.", based_on=base))
        return True

    @work(thread=True, group="fstab")
    def _fs_mount_worker(self, e: dict, mount: bool) -> None:
        ok, msg = mount_entry_now(e) if mount else unmount_entry_now(e)
        self.call_from_thread(self._fs_mounted, ok, msg)

    def _fs_mounted(self, ok: bool, msg: str) -> None:
        self.refresh_fstab_page()
        self.set_status(("✅ " if ok else "⚠️ ") + msg)

    def _fs_restore(self) -> None:
        baks = fstab_backups()
        if not baks:
            self.set_status("No fstab backups from backupmanager yet (one is made before every change).")
            return
        fields = [{"kind": "note", "value": "Puts an earlier /etc/fstab back (the current one is backed up too)."},
                  {"kind": "select", "id": "bak", "label": "Backup:",
                   "options": [(f"{b.name[len('fstab.bak-backupmanager-'):]}", str(b)) for b in baks]}]

        def go(v):
            if not v:
                return
            try:
                text = Path(v["bak"]).read_text()
            except OSError as ex:
                self.set_status(f"⚠️ Can't read {v['bak']}: {ex.strerror or ex}")
                return
            self._fs_save(text, f"Restored {Path(v['bak']).name}.", whole_file=True)

        self.push_screen(FormModal("🕘 Restore an fstab backup", fields, "Restore", "warning", agree=True), go)

    # ---------------- SMB shares (server) ----------------
    def refresh_smbshares_page(self) -> None:
        mine = self.state.setdefault("smb_shares", [])
        svc = smb_service()
        active = run_systemctl_system_active(svc)
        fw = firewall_kind()
        line = (f"Samba service ({svc}): {'[green]running[/green]' if active else '[yellow]not running[/yellow]'}"
                f" · firewall: {fw or 'none detected'}"
                + (" · SELinux: enforcing" if selinux_enforcing() else ""))
        if not shutil.which("smbd"):
            line = "[yellow]Samba isn't installed — Share a Folder… offers to install it.[/yellow]"
        self.query_one("#smb-status", Label).update(line)
        t = self.query_one("#smb-table", DataTable)
        t.clear()
        names = {s["name"].lower() for s in mine}
        self.smb_rows = []
        for sh in mine:
            names = ", ".join(sh.get("users", []))
            if sh.get("guest"):
                access = "⚠️ anonymous read & write" + (f" + {names}" if names else "")
            elif sh.get("anon_ro"):
                access = (names + " + " if names else "") + "⚠️ anonymous read-only"
            else:
                access = names or "?"
            t.add_row(sh["name"], sh["path"], access, "read-only" if sh.get("readonly") else "read-write",
                      "✅ backupmanager")
            self.smb_rows.append(sh)
        for sh in smb_existing_shares() if shutil.which("testparm") else []:
            if sh["name"].lower() not in names and sh["name"].lower() not in ("homes", "printers", "print$"):
                t.add_row(sh["name"], sh["path"], "—", "—", "other (smb.conf)")
                self.smb_rows.append({**sh, "external": True})

    def _smb_selected(self) -> dict | None:
        t = self.query_one("#smb-table", DataTable)
        rows = getattr(self, "smb_rows", [])
        if rows and t.cursor_row is not None and 0 <= t.cursor_row < len(rows):
            r = rows[t.cursor_row]
            if r.get("external"):
                self.set_status(f"'{r['name']}' is defined in your own smb.conf — edit it there.")
                return None
            return r
        self.set_status("Select a share first.")
        return None

    def _smb_wizard(self, existing: dict | None = None) -> None:
        if not self.require_dep_ids(["samba", "sudo"], "Share a folder over SMB"):
            return
        cur = existing or {}
        others = {s["name"].lower() for s in self.state.get("smb_shares", []) if s is not existing}
        fields = [
            {"kind": "note", "value": "Step 1 of 3 — the folder and the name other computers see."},
            {"kind": "paths", "id": "path", "label": "Folder to share (one):", "value": [cur["path"]] if cur else []},
            {"kind": "input", "id": "name", "label": "Share name (what others see):", "value": cur.get("name", "")},
            {"kind": "input", "id": "comment", "label": "Description (optional):", "value": cur.get("comment", "")},
            {"kind": "checkbox", "id": "readonly", "label": "Read-only (others can't change files)",
             "value": cur.get("readonly", False)},
            {"kind": "select", "id": "anon", "label": "Anonymous access (no password needed):",
             "value": "rw" if cur.get("guest") else ("ro" if cur.get("anon_ro") else "off"),
             "options": [("Off — only named users with a Samba password (recommended)", "off"),
                         ("Read-only — anyone can read; named users log in to change files", "ro"),
                         ("Read and write — anyone can read, change and delete files", "rw")]},
            {"kind": "note", "value": "[dim]Both anonymous choices show a security warning you must confirm before "
                                      "anything is applied.[/dim]"},
            {"kind": "checkbox", "id": "browseable", "label": "Visible when browsing the network",
             "value": cur.get("browseable", True)},
        ]

        def validate(v):
            if len(v["path"]) != 1:
                return "Choose exactly one folder."
            if v["path"][0] in ("/", "/etc", "/root", "/boot", "/usr", "/var"):
                return "Don't share a system folder."
            name = v["name"] or os.path.basename(v["path"][0])
            if not re.match(r"^[A-Za-z0-9][A-Za-z0-9 _.-]{0,79}$", name):
                return "Share names use letters, digits, spaces, _ . - (max 80)."
            if name.lower() in others | {"global", "homes", "printers", "print$", "ipc$"}:
                return f"A share called '{name}' already exists."
            return None

        def step1(v):
            if not v:
                return
            self._smb_wizard2({**v, "path": v["path"][0], "name": v["name"] or os.path.basename(v["path"][0])},
                              existing)

        self.push_screen(FormModal("📤 Share a folder (SMB)", fields, "Next ›", "primary", validate), step1)

    def _smb_wizard2(self, v: dict, existing: dict | None) -> None:
        cur = existing or {}
        me = os.environ.get("USER", "")
        fw, se = firewall_kind(), selinux_enforcing()
        subnet = default_subnet()
        fields = [
            {"kind": "note", "value": "Step 2 of 3 — who may connect."},
            {"kind": "note", "value": {
                "off": "[dim]Anonymous access: off — only the named users below can connect.[/dim]",
                "ro": "[bold yellow]Anonymous access: READ-ONLY[/bold yellow] (chosen on the previous screen) — named "
                      "users below log in to change files (optional).",
                "rw": "[bold red]Anonymous access: READ AND WRITE[/bold red] (chosen on the previous screen) — anyone "
                      "can change files; named users below are optional.",
            }[v.get("anon", "off")]},
            {"kind": "input", "id": "users",
             "label": "Named users (space separated, must exist on this computer)"
                      + (":" if v.get("anon", "off") == "off" else " — optional:"),
             "value": " ".join(cur.get("users", [me] if me else []))},
            {"kind": "input", "id": "hosts", "label": f"Only allow this network (optional, e.g. {subnet or '192.168.1.0/24'}):",
             "value": cur.get("hosts_allow", "")},
        ]
        perm_probs = guest_access_problems(v["path"])
        if perm_probs:
            fields.append({"kind": "note", "value": "[yellow]If you choose a password-less option:[/yellow] anonymous "
                                                    "visitors read files as the 'nobody' user, and right now "
                                                    + "; ".join(perm_probs) + "."})
            fields.append({"kind": "checkbox", "id": "chmod",
                           "label": f"Let everyone read files in {v['path']} (chmod -R o+rX) — optional, changes permissions",
                           "value": False})
        fields += firewall_fields(fw, "Samba", "TCP 445 and 139")
        if se:
            fields.append({"kind": "checkbox", "id": "se",
                           "label": "Label the folder for Samba (SELinux samba_share_t — required on Fedora/RHEL)",
                           "value": True})
        known = {u[0] for u in local_users()} | {"root"}

        def validate(x):
            us = x["users"].split()
            if v.get("anon", "off") == "off" and not us:
                return "Name at least one user, or go back and allow anonymous access."
            bad = [u for u in us if u not in known]
            if bad:
                return f"No such local user: {', '.join(bad)}."
            if x["hosts"] and not re.match(r"^[0-9A-Fa-f.:/ ]+$", x["hosts"]):
                return "Networks look like 192.168.1.0/24 (space separated)."
            return None

        def step2(x):
            if not x:
                return
            try:
                owner = Path(v["path"]).owner() if Path(v["path"]).exists() else me
            except (KeyError, OSError):
                owner = me
            anon = v.get("anon", "off")
            share = {"name": v["name"], "path": v["path"], "comment": v["comment"], "readonly": v["readonly"],
                     "browseable": v["browseable"],
                     # "guest" = anonymous read & write; "anon_ro" = anonymous read-only (named users may write).
                     "guest": anon == "rw", "anon_ro": anon == "ro",
                     "users": x["users"].split(),
                     # Anonymous writers act as the folder's owner, so their files are usable afterwards.
                     "force_user": owner if anon == "rw" else "", "hosts_allow": x["hosts"].strip()}
            self._smb_review(share, existing, bool(x.get("fw")), bool(x.get("se")), fw, bool(x.get("chmod")))

        self.push_screen(FormModal("📤 Share a folder (SMB)", fields, "Next ›", "primary", validate), step2)

    def _smb_apply_plan(self, shares: list[dict], new_share: dict | None, open_fw: bool, label_se: bool,
                        fw: str, chmod: bool = False) -> tuple[list[list[str]], list[str], str]:
        """(steps, temp files to delete afterwards, error). Validates with testparm first."""
        try:
            cur_conf = SMB_CONF.read_text() if SMB_CONF.exists() else None
        except OSError:
            cur_conf = None
        need_guest = any(sh.get("guest") or sh.get("anon_ro") for sh in shares)
        new_conf = smb_conf_with_include(cur_conf, need_guest)
        shares_text = smb_shares_conf(shares)
        ok, report = smb_validate(new_conf, shares_text)
        if not ok:
            return [], [], f"testparm rejected the new configuration, so nothing was changed:\n\n{report}"
        tmps = []
        steps: list[list[str]] = []
        stamp = time.strftime("%Y%m%d-%H%M%S")
        if new_share and not Path(new_share["path"]).exists():
            steps.append(["sudo", "mkdir", "-p", new_share["path"]])
        if new_conf != (cur_conf or ""):
            tmp = write_temp(new_conf)
            tmps.append(tmp)
            if cur_conf is not None:
                steps.append(["sudo", "cp", "-p", str(SMB_CONF), f"{SMB_CONF}.bak-backupmanager-{stamp}"])
            steps.append(["sudo", "install", "-D", "-m", "644", tmp, str(SMB_CONF)])
        tmp = write_temp(shares_text)
        tmps.append(tmp)
        steps.append(["sudo", "install", "-D", "-m", "644", tmp, str(SMB_SHARES_CONF)])
        if shutil.which("restorecon"):
            steps.append(["sudo", "restorecon", str(SMB_CONF), str(SMB_SHARES_CONF)])
        if new_share and label_se:
            steps += selinux_label_steps(new_share["path"], "samba_share_t")
        if new_share and chmod and (new_share.get("guest") or new_share.get("anon_ro")):
            steps.append(["sudo", "chmod", "-R", "o+rX", new_share["path"]])
        if new_share and open_fw:
            # one rule per allowed network (only networks: a name or '*' would mean opening it to everyone)
            steps += share_firewall_steps(fw, "samba", ["445/tcp", "139/tcp"], new_share.get("hosts_allow", ""))
        svc = smb_service()
        steps += [["sudo", "systemctl", "enable", "--now", svc], ["sudo", "systemctl", "reload-or-restart", svc]]
        if new_share and new_share.get("users"):
            # Samba keeps its own passwords: ask only for users who don't have one yet.
            loop = "; ".join(f"sudo pdbedit -L -u {shlex.quote(u)} >/dev/null 2>&1 || "
                             f"{{ echo; echo \"Set a Samba password for {u}:\"; sudo smbpasswd -a {shlex.quote(u)}; }}"
                             for u in new_share["users"])
            steps.append(["bash", "-c", loop])
        return steps, tmps, ""

    def _smb_review(self, share: dict, existing: dict | None, open_fw: bool, label_se: bool, fw: str,
                    chmod: bool = False) -> None:
        shares = [s for s in self.state.get("smb_shares", []) if s is not existing] + [share]
        steps, tmps, err = self._smb_apply_plan(shares, share, open_fw, label_se, fw, chmod)
        if err:
            self._show_text("SMB share not created", err)
            return
        text = ("Share definition (in /etc/samba/backupmanager-shares.conf):\n\n" + smb_share_section(share)
                + "\nThese commands run in the terminal (you'll be asked for passwords there):\n\n"
                + "\n".join(shlex.join(c) for c in steps))
        if share.get("guest") and not share.get("readonly"):
            text += ("\n\n⚠️ Anyone on your network can change and delete files in this folder. Files they create "
                     f"belong to {share.get('force_user') or 'the folder owner'}.")
        text += firewall_review_text(fw, open_fw, steps, "Samba", "TCP 445 and 139")
        anonymous = share.get("guest") or share.get("anon_ro")
        fields = []
        if anonymous:
            where = f" from {share['hosts_allow']}" if share.get("hosts_allow") else " on your network (or beyond, if this port is reachable from the internet)"
            warn = ANON_WARNING.format(where=where)
            if share.get("guest") and not share.get("readonly"):
                warn += ("\nREAD AND WRITE: they can also CHANGE, OVERWRITE and DELETE every file — including by "
                         "accident, a virus or ransomware on any machine on your network. Keep backups of this folder "
                         "and use it only for scratch / drop-box files.")
            if not share.get("hosts_allow"):
                warn += "\nYou left 'Only allow this network' empty — consider going back and setting it."
            try:
                cur_conf = SMB_CONF.read_text() if SMB_CONF.exists() else ""
            except OSError:
                cur_conf = ""
            mtg = smb_map_to_guest(cur_conf)
            if mtg and mtg not in ("bad user", "bad password"):
                warn += (f"\nYour smb.conf sets 'map to guest = {mtg}', which backupmanager leaves alone; with it, "
                         "visitors without an account may be refused.")
            elif not mtg:
                text += "\n\n[global] gets 'map to guest = bad user' so visitors without an account become the guest user."
            probs = guest_access_problems(share["path"])
            if probs and not chmod:
                warn += "\nAnonymous visitors probably can't read it yet: " + "; ".join(probs) + "."
            fields.append({"kind": "note", "value": f"[bold red]{warn}[/bold red]"})
            fields.append({"kind": "checkbox", "id": "ack",
                           "label": ("I understand anyone can read, change and delete files in this share without a "
                                     "password" if share.get("guest") and not share.get("readonly") else
                                     "I understand anyone can read this share without a password"), "value": False})
        fields.append({"kind": "text", "value": text})

        def validate(v):
            return None if not anonymous or v.get("ack") else \
                "Tick the box to confirm you understand the security warning (or Cancel)."

        def go(v):
            for_cleanup = list(tmps)
            if v is None:
                for t in for_cleanup:
                    os.unlink(t)
                return
            ok = self._run_terminal_steps(steps, f"Setting up the SMB share '{share['name']}'…")
            for t in for_cleanup:
                os.unlink(t)
            if ok:
                self.state["smb_shares"] = shares
                save_state(self.state)
                self.set_status(f"✅ Sharing {share['path']} as '{share['name']}'. Use 🔗 How to Connect for the address.")
            else:
                self.set_status("⚠️ Setup stopped early — see the terminal output; the share list wasn't changed.")
            self.refresh_smbshares_page()

        self.push_screen(FormModal("📤 Share a folder (SMB) — Step 3 of 3", fields,
                                   "Apply", "warning" if anonymous else "success", validate), go)

    def _smb_remove(self, share: dict) -> None:
        shares = [s for s in self.state.get("smb_shares", []) if s is not share]
        steps, tmps, err = self._smb_apply_plan(shares, None, False, False, "")
        if err:
            self._show_text("Not changed", err)
            return

        def go() -> None:
            ok = self._run_terminal_steps(steps, f"Removing the SMB share '{share['name']}'…")
            for t in tmps:
                os.unlink(t)
            if ok:
                self.state["smb_shares"] = shares
                save_state(self.state)
            self.set_status(f"✅ Stopped sharing '{share['name']}' (the folder and its files are untouched)."
                            if ok else "⚠️ Didn't finish — see the terminal output.")
            self.refresh_smbshares_page()

        self._confirm("Stop sharing?", f"Removes the share [bold]{share['name']}[/bold] ({share['path']}). The folder "
                      "and its files stay. Firewall rules and Samba passwords are left as they are.", "Stop Sharing", go, "warning")

    def _connect_info(self, kind: str) -> None:
        rc, out = _run_quiet(["hostname", "-I"], timeout=5)
        ips = [ip for ip in out.split() if "." in ip] or ["<this-computer's-IP>"]
        host = socket.gethostname()
        if kind == "smb":
            items = self.state.get("smb_shares", [])
            if not items:
                self.set_status("No shares yet.")
                return
            lines = []
            for sh in items:
                lines.append(f"[{sh['name']}]  ({sh['path']})")
                for addr in [host] + ips:
                    lines.append(f"   Windows Explorer:  \\\\{addr}\\{sh['name']}")
                    lines.append(f"   macOS Finder (⌘K) / Linux file manager:  smb://{addr}/{sh['name']}")
                lines.append("   Another Linux PC with backupmanager: fstab → Add Mount → SMB")
                lines.append("   Log in with: " + ("no password (guest)" if sh.get("guest") else
                                                   f"{' or '.join(sh.get('users', []))} + their Samba password"))
                if sh.get("anon_ro"):
                    lines.append("   Or read-only without a password: connect as guest / anonymous "
                                 "(Linux: mount -o guest; Windows 11 Pro blocks this by default)")
                lines.append("")
            self._show_text("How to connect (SMB)", "\n".join(lines))
        else:
            items = self.state.get("nfs_exports", [])
            if not items:
                self.set_status("No exports yet.")
                return
            lines = []
            for ex in items:
                lines.append(f"{ex['path']}  (allowed: {ex['clients']})")
                for addr in ips:
                    lines.append(f"   sudo mount -t nfs {addr}:{ex['path']} /mnt/somewhere")
                lines.append("   Another Linux PC with backupmanager: fstab → Add Mount → NFS "
                             f"(server {ips[0]}, export {ex['path']})")
                lines.append("")
            self._show_text("How to connect (NFS)", "\n".join(lines))

    def _handle_smb_button(self, bid: str) -> bool:
        if not bid.startswith("btn-smb-"):
            return False
        if bid == "btn-smb-refresh":
            self.refresh_smbshares_page()
        elif bid == "btn-smb-add":
            self._smb_wizard()
        elif bid == "btn-smb-info":
            self._connect_info("smb")
        elif bid == "btn-smb-pass":
            users = [u[0] for u in local_users()]
            if not users:
                self.set_status("No regular users found.")
                return True

            def go(v):
                if v:
                    self._run_terminal_steps([["sudo", "smbpasswd", "-a", v["user"]]],
                                             f"Set the Samba password for {v['user']} (separate from the login password):")
                    self.set_status(f"Samba password for {v['user']} updated (if it was accepted in the terminal).")

            self.push_screen(FormModal("👤 Samba password", [
                {"kind": "note", "value": "Samba keeps its own passwords. Pick a user; you type the password in the "
                                          "terminal."},
                {"kind": "select", "id": "user", "label": "User:", "options": [(u, u) for u in users]}],
                "Set Password…", "primary"), go)
        elif bid in ("btn-smb-edit", "btn-smb-del"):
            sh = self._smb_selected()
            if sh:
                if bid == "btn-smb-edit":
                    self._smb_wizard(sh)
                else:
                    self._smb_remove(sh)
        return True

    # ---------------- NFS exports (server) ----------------
    def refresh_nfsexports_page(self) -> None:
        mine = self.state.setdefault("nfs_exports", [])
        svc = nfs_server_service()
        active = run_systemctl_system_active(svc)
        fw = firewall_kind()
        line = (f"NFS server ({svc}): {'[green]running[/green]' if active else '[yellow]not running[/yellow]'}"
                f" · firewall: {fw or 'none detected'}")
        if not shutil.which("exportfs"):
            line = "[yellow]The NFS server isn't installed — Share a Folder… offers to install it.[/yellow]"
        self.query_one("#nfs-status", Label).update(line)
        t = self.query_one("#nfs-table", DataTable)
        t.clear()
        self.nfs_rows = []
        squash = {"root": "remote root → nobody", "all": "⚠️ anonymous read & write (as owner)",
                  "anon_ro": "anonymous read-only (as nobody)", "none": "remote root trusted"}
        for ex in mine:
            t.add_row(ex["path"], ex["clients"], "read-only" if ex.get("readonly") else "read-write",
                      squash.get(ex.get("squash", "root"), "?"), "✅ backupmanager")
            self.nfs_rows.append(ex)
        files = [Path("/etc/exports")] + sorted(Path("/etc/exports.d").glob("*.exports"))
        for f in files:
            if f == NFS_EXPORTS_FILE:
                continue
            try:
                for line_ in f.read_text().splitlines():
                    s_ = line_.strip()
                    if s_ and not s_.startswith("#"):
                        parts = s_.split(None, 1)
                        t.add_row(parts[0], parts[1] if len(parts) > 1 else "", "—", "—", f"other ({f.name})")
                        self.nfs_rows.append({"path": parts[0], "external": True, "file": str(f)})
            except OSError:
                continue

    def _nfs_selected(self) -> dict | None:
        t = self.query_one("#nfs-table", DataTable)
        rows = getattr(self, "nfs_rows", [])
        if rows and t.cursor_row is not None and 0 <= t.cursor_row < len(rows):
            r = rows[t.cursor_row]
            if r.get("external"):
                self.set_status(f"That export is in {r['file']} — edit it there.")
                return None
            return r
        self.set_status("Select an export first.")
        return None

    def _nfs_wizard(self, existing: dict | None = None) -> None:
        if not self.require_dep_ids(["nfs-server", "sudo"], "Share a folder over NFS"):
            return
        cur = existing or {}
        subnet = default_subnet()
        fw = firewall_kind()
        fields = [
            {"kind": "note", "value": "Step 1 of 2 — the folder and who may connect."},
            {"kind": "paths", "id": "path", "label": "Folder to share (one):", "value": [cur["path"]] if cur else []},
            {"kind": "input", "id": "clients",
             "label": "Allowed machines (network like 192.168.1.0/24, IPs or names; space separated; * = anyone):",
             "value": cur.get("clients", subnet or "")},
            {"kind": "checkbox", "id": "readonly", "label": "Read-only", "value": cur.get("readonly", False)},
            {"kind": "select", "id": "squash", "label": "How remote users map to users here:",
             "value": cur.get("squash", "root"), "options": [
                 ("Remote root becomes 'nobody' (default, safest)", "root"),
                 ("Anonymous READ-ONLY: everyone acts as 'nobody' and can only read", "anon_ro"),
                 ("Anonymous READ & WRITE: everyone acts as this folder's owner (simplest on a home network)", "all"),
                 ("Trust remote root (no_root_squash) — only for machines you fully trust", "none")]},
        ]
        fields += firewall_fields(fw, "NFS", "TCP 2049")
        others = {e["path"] for e in self.state.get("nfs_exports", []) if e is not existing}

        def validate(v):
            if len(v["path"]) != 1:
                return "Choose exactly one folder."
            if v["path"][0] in ("/", "/etc", "/root", "/boot", "/usr", "/var"):
                return "Don't export a system folder."
            if v["path"][0] in others:
                return "That folder is already exported."
            if not v["clients"].strip():
                return "Say which machines may connect (* for anyone)."
            if not re.match(r"^[A-Za-z0-9.:/*_ -]+$", v["clients"]):
                return "Machines look like 192.168.1.0/24, 192.168.1.20 or pc.local."
            return None

        def step1(v):
            if not v:
                return
            path = v["path"][0]
            try:
                st_ = os.stat(path)
                uid, gid = st_.st_uid, st_.st_gid
            except OSError:
                uid, gid = os.getuid(), os.getgid()
            ex = {"path": path, "clients": " ".join(v["clients"].split()),
                  "readonly": v["readonly"] or v["squash"] == "anon_ro",
                  "squash": v["squash"], "anonuid": uid, "anongid": gid}
            self._nfs_review(ex, existing, bool(v.get("fw")), fw)

        self.push_screen(FormModal("📤 Share a folder (NFS)", fields, "Next ›", "primary", validate), step1)

    def _nfs_apply_plan(self, exports: list[dict], new_ex: dict | None, open_fw: bool,
                        fw: str) -> tuple[list[list[str]], list[str]]:
        tmp = write_temp(nfs_exports_text(exports), ".exports")
        steps: list[list[str]] = []
        if new_ex and not Path(new_ex["path"]).exists():
            steps.append(["sudo", "mkdir", "-p", new_ex["path"]])
        svc = nfs_server_service()
        f = str(NFS_EXPORTS_FILE)
        # Install, apply; if exportfs rejects it, put the previous file back and re-apply.
        steps.append(["bash", "-c",
                      f"set -e; sudo mkdir -p /etc/exports.d; "
                      f"[ -f {f} ] && sudo cp -p {f} {f}.prev || sudo rm -f {f}.prev; "
                      f"sudo install -m 644 {shlex.quote(tmp)} {f}; "
                      f"command -v restorecon >/dev/null && sudo restorecon {f} || true; "
                      f"sudo systemctl enable --now {svc}; "
                      f"if ! sudo exportfs -ra; then echo 'exportfs rejected it — restoring the previous exports'; "
                      f"if [ -f {f}.prev ]; then sudo mv -f {f}.prev {f}; else sudo rm -f {f}; fi; "
                      f"sudo exportfs -ra; exit 1; fi; sudo rm -f {f}.prev; echo; sudo exportfs -v"])
        if new_ex and open_fw:
            steps += share_firewall_steps(fw, "nfs", ["2049/tcp"], new_ex["clients"])
        return steps, [tmp]

    def _nfs_review(self, ex: dict, existing: dict | None, open_fw: bool, fw: str) -> None:
        exports = [e for e in self.state.get("nfs_exports", []) if e is not existing] + [ex]
        steps, tmps = self._nfs_apply_plan(exports, ex, open_fw, fw)
        text = (f"Export line (in {NFS_EXPORTS_FILE}):\n\n{nfs_export_line(ex)}\n\n"
                "These commands run in the terminal:\n\n" + "\n".join(shlex.join(c) for c in steps))
        if ex["squash"] == "none":
            text += "\n\n⚠️ no_root_squash: root on an allowed machine can read and change everything in this folder."
        if ex["clients"] == "*":
            text += "\n\n⚠️ '*' lets any machine that can reach this computer mount the folder."
        text += firewall_review_text(fw, open_fw, steps, "NFS", "TCP 2049")
        fields = []
        anon_rw = ex["squash"] == "all" and not ex.get("readonly")
        if anon_rw or ex["squash"] == "anon_ro":
            where = "any machine" if ex["clients"] == "*" else f"any machine in {ex['clients']}"
            warn = (f"⚠️ SECURITY — anonymous access: NFS has no passwords, so {where} can mount this folder and "
                    + ("READ, CHANGE, OVERWRITE and DELETE every file in it (all as this folder's owner) — including "
                       "by accident, a virus or ransomware. Keep backups and use it only for files you can lose."
                       if anon_rw else "read every file in it. Only share files you'd be happy for those machines to have."))
            fields += [{"kind": "note", "value": f"[bold red]{warn}[/bold red]"},
                       {"kind": "checkbox", "id": "ack", "value": False,
                        "label": "I understand these machines get anonymous " + ("read & write" if anon_rw else "read") +
                                 " access"}]
        fields.append({"kind": "text", "value": text})

        needs_ack = len(fields) > 1

        def validate(v):
            if needs_ack and not v.get("ack"):
                return "Tick the box to confirm you understand the security warning (or Cancel)."
            return None

        def go(v):
            if v is None:
                for t in tmps:
                    os.unlink(t)
                return
            ok = self._run_terminal_steps(steps, f"Exporting {ex['path']} over NFS…")
            for t in tmps:
                os.unlink(t)
            if ok:
                self.state["nfs_exports"] = exports
                save_state(self.state)
                self.set_status(f"✅ {ex['path']} is shared over NFS. 🔗 How to Connect shows the mount command.")
            else:
                self.set_status("⚠️ Didn't finish — see the terminal output; the export list wasn't changed.")
            self.refresh_nfsexports_page()

        self.push_screen(FormModal("📤 Share a folder (NFS) — Step 2 of 2", fields,
                                   "Apply", "warning" if len(fields) > 1 else "success", validate), go)

    def _handle_nfs_button(self, bid: str) -> bool:
        if not bid.startswith("btn-nfs-"):
            return False
        if bid == "btn-nfs-refresh":
            self.refresh_nfsexports_page()
        elif bid == "btn-nfs-add":
            self._nfs_wizard()
        elif bid == "btn-nfs-info":
            self._connect_info("nfs")
        elif bid in ("btn-nfs-edit", "btn-nfs-del"):
            ex = self._nfs_selected()
            if not ex:
                return True
            if bid == "btn-nfs-edit":
                self._nfs_wizard(ex)
            else:
                exports = [e for e in self.state.get("nfs_exports", []) if e is not ex]
                steps, tmps = self._nfs_apply_plan(exports, None, False, "")

                def go() -> None:
                    ok = self._run_terminal_steps(steps, f"Removing the NFS export {ex['path']}…")
                    for t in tmps:
                        os.unlink(t)
                    if ok:
                        self.state["nfs_exports"] = exports
                        save_state(self.state)
                    self.set_status(f"✅ Stopped exporting {ex['path']} (files untouched)." if ok
                                    else "⚠️ Didn't finish — see the terminal output.")
                    self.refresh_nfsexports_page()

                self._confirm("Stop sharing?", f"Stops exporting [bold]{ex['path']}[/bold]. Machines that have it "
                              "mounted lose access; the folder and files stay.", "Stop Sharing", go, "warning")
        return True

