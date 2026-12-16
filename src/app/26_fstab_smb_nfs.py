    # ---------------- fstab page ----------------
    def refresh_fstab_page(self) -> None:
        try:
            self.fstab_text = fstab_raw()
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
            t.add_row(st, *(shown_text(x) for x in (what, e["file"], e["type"], opts)))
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
            {"kind": "input", "browse": "folder", "id": "file", "label": "Mount point (folder):", "value": cur["file"]},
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
            if re.search(r"\s", v["type"].strip()):
                return "The filesystem type is one word (ext4, btrfs, cifs…)."
            if not v["dump"].isdecimal() or not v["pass"].isdecimal():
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
            {"kind": "input", "browse": "folder", "id": "target", "label": "Mount point (empty = /mnt/<server>-<folder>):"},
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
            ok, report = fstab_verify(getattr(self, "fstab_text", "") or read_fstab() or "")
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

                problem = None if off else fstab_source_problem(e)   # (switched back on: is its disk here?)
                if off and self._fs_is_system(e):
                    self._confirm("Disable a system entry?", f"[bold red]{e['file']}[/bold red] is a system mount; "
                                  "disabling it can stop the computer from booting.", "Disable", go_toggle, "warning")
                elif problem:
                    self._confirm("Turn it on anyway?", f"{problem}\n\nWith this entry on, the next start waits for "
                                  f"the disk and may stop in emergency mode. Plug it in first, or add [bold]nofail[/bold] "
                                  f"to its options (✏️ Edit).", "Turn It On", go_toggle, "error")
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
                text = Path(v["bak"]).read_text(errors="surrogateescape")
            except OSError as ex:
                self.set_status(f"⚠️ Can't read {v['bak']}: {ex.strerror or ex}")
                return
            self._fs_save(text, f"Restored {Path(v['bak']).name}.", whole_file=True)

        self.push_screen(FormModal("🕘 Restore an fstab backup", fields, "Restore", "warning", agree=True), go)
