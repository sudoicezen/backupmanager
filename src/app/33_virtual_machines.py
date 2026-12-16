    # ----- 🖥 virtual machines -----
    def _vm_refresh(self) -> None:
        try:
            self.query_one("#vm-summary", Label).update("⏳ Looking for virtual machines…")
        except Exception:
            return
        self._vm_worker()

    @work(thread=True, exclusive=True, group="vms")
    def _vm_worker(self) -> None:
        rows = vm_rows(self.state)
        self.call_from_thread(self._vm_show, rows)

    def _vm_show(self, rows: list[dict]) -> None:
        self.vm_items = rows
        try:
            t = self.query_one("#vm-table", DataTable)
        except Exception:
            return
        t.clear()
        for r in rows:
            size = sum(d["size"] or 0 for d in r["disks"])
            kinds = {d["type"] for d in r["disks"]}
            t.add_row(r["mark"], r["name"], r["state"], f"{len(r['disks'])} " + ("zvol/LVM" if kinds == {"block"} else
                                                                              "file" if kinds == {"file"} else "mixed" if kinds else "files") +
                      (f" +{len(r['unseen'])} other" if r.get("unseen") else ""),
                      human_size(size) if size else "?", r["why"][:70],
                      fmt_age((time.time() - r["last"]) / 86400) if r["last"] else "—")
        if not shutil.which("virsh"):
            msg = "libvirt (virsh) isn't installed here — this page is for VMs run with libvirt / KVM (virt-manager)."
        elif not rows:
            msg = ("No virtual machines found in qemu:///system — or you can't ask libvirt as yourself (add yourself "
                   "to the libvirt group: sudo usermod -aG libvirt $USER, then log out and in).")
        else:
            n = {m: sum(r["mark"] == m for r in rows) for m in ("✅", "⚠️", "❗")}
            msg = f"✅ {n['✅']} protected · ⚠️ {n['⚠️']} half · ❗ {n['❗']} not backed up — Enter on one for what to do."
        self.query_one("#vm-summary", Label).update(msg)

    def _vm_selected(self) -> dict | None:
        return self._table_row("vm-table", getattr(self, "vm_items", []))

    def _vm_row_menu(self) -> list:
        r = self._vm_selected()
        if not r:
            return []
        st = r.get("state") or ""
        if st == "running":
            power = [("⏻ Shut it down (asks the system inside to stop)", lambda: self._vm_power(r, "shutdown")),
                     ("⛔ Force it off (like pulling the plug)…", lambda: self._vm_power(r, "destroy"))]
        elif st == "paused":
            power = [("▶ Resume it", lambda: self._vm_power(r, "resume")),
                     ("⛔ Force it off (like pulling the plug)…", lambda: self._vm_power(r, "destroy"))]
        elif st in ("shut off", "crashed"):
            power = [("▶ Start it", lambda: self._vm_power(r, "start"))]
        else:      # (in shutdown, suspended…: only a force-off can change it now)
            power = [("⛔ Force it off (like pulling the plug)…", lambda: self._vm_power(r, "destroy"))]
        auto = None
        if shutil.which("virsh"):
            mm = re.search(r"^Autostart:\s+(\w+)", _run_quiet(["virsh", "-c", VM_URI, "dominfo", r["name"]],
                                                              timeout=5)[1], re.M)
            auto = (mm.group(1).lower() == "enable") if mm else None
        if auto is not None:
            power.append(("🔁 Start it when the computer starts: " + ("on — turn off" if auto else "off — turn on"),
                          lambda: self._vm_power(r, "noautostart" if auto else "autostart")))
        return power + [("🛡 Back it up / fix its backup…", lambda: self._vm_protect(r)),
                        ("♻️ Restore it from a backup…", lambda: self._vm_restore(r)),
                        ("🔍 Details: disks and protecting jobs", lambda: self._vm_details(r))]

    def _vm_power(self, r: dict, what: str) -> None:
        """Start / resume / shut down / force off / autostart a VM with virsh (as you; with sudo if libvirt asks)."""
        name = r["name"]
        args = {"start": ["start", name], "resume": ["resume", name], "shutdown": ["shutdown", name],
                "destroy": ["destroy", name], "autostart": ["autostart", name],
                "noautostart": ["autostart", "--disable", name]}[what]
        done_text = {"start": "is starting", "resume": "runs again", "shutdown": "was asked to shut down (the system "
                     "inside does it — it can take a minute)", "destroy": "was switched off",
                     "autostart": "starts when the computer starts", "noautostart": "no longer starts with the computer"}

        def work(sudo: bool) -> None:
            rc, out = _run_quiet((["sudo", "-n"] if sudo else []) + ["virsh", "-c", VM_URI] + args, timeout=60)
            self.call_from_thread(after, rc, out, sudo)

        def run(sudo: bool = False) -> None:
            if not shutil.which("virsh"):
                self._result("⏻ VM", False, "virsh isn't installed (libvirt-clients).")
                return
            if sudo and not self._prime_sudo():
                return
            self.run_worker(lambda: work(sudo), thread=True, group="vm-power")

        def after(rc: int, out: str, sudo: bool) -> None:
            if rc != 0 and not sudo and re.search(r"permission|authenticat|access denied|polkit", out, re.I):
                run(sudo=True)                   # (libvirt wants root here: asks for your password, then again)
                return
            log_activity("VM", f"{name}: {' '.join(args[:-1])}", out.strip()[-200:])
            self._result("⏻ VM", rc == 0, f"{name} {done_text[what]}." if rc == 0 else out.strip()[-500:])
            self.set_timer(3, self._vm_refresh)

        def ask() -> None:
            if what == "destroy":
                self._confirm(f"Force {name} off?", "It stops at once, like pulling the plug: whatever the system "
                              "inside hasn't saved yet is lost, and its disks can be left in a messy state (usually "
                              "fine with a journaling filesystem, not always for databases). Prefer ⏻ Shut it down if "
                              "it still answers.", "Force It Off", run, variant="error")
            else:
                run()
        # a backup working on this VM right now? (its job's service is running — whichever way its step handles the
        # VM: a temporary disk layer, paused, or shut down for the copy)
        busy = vm_backup_running(self.state, name) if what in ("start", "resume", "shutdown", "destroy") else ""
        if not busy and what in ("start", "resume", "shutdown", "destroy") and shutil.which("virsh") and \
                ".bm-backup" in _run_quiet(["virsh", "-c", VM_URI, "domblklist", name], timeout=10)[1]:
            busy = "a backup"
        if busy:
            self._confirm(f"{busy} is backing up {name} right now", "The backup has stopped, paused or snapshotted "
                          "it for a consistent copy and puts it back when it's done. Starting or stopping it now can "
                          "make this copy inconsistent, or leave it on a temporary disk layer so its next backups "
                          "fail. Better: wait for the backup to finish.", "Do It Anyway", ask, variant="error")
        else:
            ask()

    def _vm_details(self, r: dict) -> None:
        lines = [f"{r['mark']} {r['name']}  ({r['state']})", "", "Disks:"]
        for d in r["disks"]:
            lines.append(f"  • {d['target']}: {d['path']}  ({d['type']}, {human_size(d['size']) if d['size'] else 'size ?'}"
                         + ("" if d["readable"] else ", only root can read it or look into its folder") + ")")
        if r.get("unseen"):
            lines.append(f"  ⚠️ not files, so this page can't follow them: {vm_unseen_text(r)}")
        lines += ["", "Backed up by:" if r["prot"] else "No backup job freezes and copies it."]
        for p in r["prot"]:
            covered = all(_vm_inside(d["path"], p["folders"]) for d in r["disks"])
            lines.append(f"  • {job_title(p['kind'], p['job'])} — {p['step'].get('label', '')}"
                         + ("" if covered else "  ⚠️ its disk files aren't in this job's folders") + "".join(
                             f"  ⚠️ it leaves out {d['path']}" for d in r["disks"]
                             if covered and job_leaves_out(p["kind"], p["job"], d["path"])))
        lines += ["", f"Status: {r['why']}"]
        self._show_text(f"🖥 {r['name']}", "\n".join(lines))

    def _vm_protect(self, r: dict | None = None) -> None:
        r = r or self._vm_selected()
        if not r:
            self.set_status("Select a virtual machine first (or there are none — see the line above the table).")
            return
        if any(d["type"] == "block" for d in r["disks"]):
            self._result(f"🖥 {r['name']}", False,
                         "A disk of this VM is a block device (a ZFS zvol or an LVM volume), not a file — a file "
                         "backup can't read it. The right tools for that:\n\n"
                         "  • ZFS zvol: 💾 Storage › ZFS: Snapshots & Schedules (instant, on the same pool), plus\n"
                         "    🧰 Backup Tools › 🏠 Own Servers, Providers & Replication › ZFS Replication (a copy on\n"
                         "    another machine)\n"
                         "  • LVM: shut the VM down and image the volume with Clonezilla, or back up from inside the VM.")
            return
        jobs = [(f"🛡 {job_title(k, j)} → {j.get('repo', '')}", f"{k}:{j['name']}") for k, j in all_jobs(self.state)
                if k in ("restic", "borg", "kopia", "tar")]
        opts = [("🆕 A new Restic job just for VMs (recommended)", "new:restic")] + jobs
        disks = [d["path"] for d in r["disks"]]
        # (with the base images they're built on, wherever those are: without them a restored VM doesn't start)
        files = list(dict.fromkeys(disks + [b for d in r["disks"] for b in d.get("backing") or []]))
        unread = [f for f in files if not vm_can_read(f)]
        defs = str(HOME / "vm-definitions")
        fields = [
            {"kind": "note", "value": f"[bold]{r['name']}[/bold] — disks: " + escape_markup(", ".join(files)) + (
                "\n\n⚠️ Not all of its disks are files, and this job won't have these: " + escape_markup(vm_unseen_text(r)) if r.get("unseen")
                else "") + "\n\nBefore each "
                                      "backup the VM is made still (so the copy boots), its definition is saved, and "
                                      "the disks are added to the job. The job's editor opens to check and Save."},
            {"kind": "select", "id": "job", "label": "Back it up with:", "value": opts[0][1], "options": opts},
            {"kind": "select", "id": "mode", "label": "How to keep it still:", "value": "snapshot", "options": [
                ("📸 Live snapshot — keeps running; the backup reads the frozen disks", "snapshot"),
                ("⏸ Pause it during the backup (seconds to minutes of standstill)", "pause"),
                ("⏹ Shut it down during the backup (the safest copy; started again after)", "shutdown")]},
            {"kind": "input", "id": "folder", "label": "Save its definition (XML) in:", "value": defs},
        ]
        if unread:
            fields.append({"kind": "note", "value": "[yellow]⚠️ Only root can read its disk files or look into their folder. Next you can "
                                                    "let your user read them (shown first), or skip that.[/yellow]"})

        def go(v: dict | None) -> None:
            if not v:
                return
            folder = os.path.expanduser(v["folder"].strip()).rstrip("/") or defs
            step = {"type": "vm", "vm": r["name"], "mode": v["mode"], "uri": r.get("uri") or VM_URI, "folder": folder,
                    "label": f"VM {r['name']}: " + dict(snapshot="live snapshot", pause="paused",
                                                         shutdown="shut down")[v["mode"]] + " during the backup"}
            dirs = sorted({os.path.dirname(d) for d in files})
            add = dirs + [folder]
            kind, name = v["job"].split(":", 1)

            def open_editor() -> None:
                if kind == "new":
                    pf = {"name": sanitize_slug(f"vm-{r['name']}") or "vms", "source": add[0], "sources": add,
                          "pre_steps": [step], "pre_strict": False, "_new": True}
                    self.push_screen(ResticJobModal(prefill=pf, notice=f"Prefilled for {r['name']} — pick where the "
                                                                       "backup goes, then Save."),
                                     lambda x: x and self._save_restic_entry(x))
                    return
                lst = self.state.get("restic_jobs", []) if kind == "restic" else self.state.get("backup_jobs", [])
                job = next((j for j in lst if j["name"] == name and (kind == "restic" or
                                                                    j.get("engine", "borg") == kind)), None)
                if not job:
                    return
                srcs = job_sources(job)
                new = srcs + [p for p in add if not _vm_inside(p, srcs)]
                steps = [s for s in job.get("pre_steps") or [] if not (s.get("type") == "vm" and s.get("vm") == r["name"])]
                # (a job the guide made for another VM leaves out every other file in that folder, by name: this one's too)
                excl = excl_list(job.get("excludes") or [])
                back = [e for e in excl if re.sub(r"\\(.)", r"\1", e).rstrip("/") in files]
                pf = dict(job, sources=new, source=new[0], pre_steps=steps + [step])
                if back:
                    pf["excludes"] = excl_text([e for e in excl if e not in back])
                note = f"Added {r['name']}: its disk folder(s) and the step that keeps it still — check and Save."
                if back:
                    note += " This job left its disk out until now — taken off the Leave out list: " + escape_markup(", ".join(back)) + "."
                still = [(f, e) for f in files if (e := job_leaves_out(kind, pf, f))]
                if still:
                    note += (f" Its disk would still NOT be backed up: the line {escape_markup(still[0][1])} under Leave out "
                             f"matches {escape_markup(still[0][0])} — take that line out.")
                if kind == "restic":
                    self.push_screen(ResticJobModal(existing=job, prefill=pf, notice=note),
                                     lambda x: x and self._save_restic_entry(x))
                else:
                    self._open_backup_job_modal(kind, existing=job, prefill=pf, notice=note)
            Path(folder).mkdir(parents=True, exist_ok=True) if folder.startswith(str(HOME)) else None
            if unread:
                self._vm_offer_read_access(r, files, open_editor)
            else:
                open_editor()
        self.push_screen(FormModal(f"🛡 Back up {r['name']}", fields, "Next ›", "success"), go)

    def _vm_offer_read_access(self, r: dict, files: list[str], then) -> None:
        user, dirs = getpass_user(), sorted({os.path.dirname(f) for f in files})
        cmds = [["sudo", "setfacl", "-m", f"u:{user}:rx", d] for d in dirs] + \
               [["sudo", "setfacl", "-d", "-m", f"u:{user}:r", d] for d in dirs] + \
               [["sudo", "setfacl", "-m", f"u:{user}:r", f] for f in files]
        body = (f"Your backup job runs as [bold]{user}[/bold], but only root can read {r['name']}'s disk files. This "
                "adds a read-only permission for you (an ACL) — it changes nothing else, and the VM keeps "
                "working:\n\n" + "\n".join("  " + shlex.join(c) for c in cmds) +
                "\n\nUndo any time: sudo setfacl -x u:" + user + " <file>.\n\nSkip it if you'd rather back the VM up "
                "with a job that runs as root (a Backrest plan) — the job is set up either way, and this page "
                "shows ⚠️ until the disks can be read.")

        def yes() -> None:
            if not shutil.which("setfacl"):
                self._result("🔓 Read access", False, "setfacl isn't installed (package: acl). Install it, then use "
                             "🛡 Back it up again — or skip this step.")
                then()
                return
            self._run_terminal_steps(cmds, f"Letting {user} read {r['name']}'s disk files:")
            then()
        self.push_screen(ActionMenuModal([("✅ Yes, add the read permission (uses sudo)", "yes"),
                                          ("⏭ Skip — set up the job anyway", "skip")], None,
                                         "🔓 Let your backup read the VM's disks?\n\n" + body),
                         lambda a: yes() if a == "yes" else (then() if a == "skip" else None))

    def _vm_restore(self, r: dict | None = None) -> None:
        r = r or self._vm_selected()
        if not r:
            self.set_status("Select a virtual machine first.")
            return
        prot = [p for p in r["prot"] if p["kind"] in ("restic", "borg", "kopia", "tar")] or r["prot"]
        if not prot:
            self._result(f"♻️ {r['name']}", False, "No backup job backs this VM up yet — nothing to restore from. "
                         "🛡 Back it up first.")
            return
        # (a disk on a backup snapshot left over: the disk under it is what's backed up and put back; the base
        # images a disk is built on — cloud images, linked clones — come along, put back only where they're missing)
        disks, bases = [], []
        for d in r["disks"]:
            chain = list(d.get("backing") or [])
            path = chain.pop(0) if d["path"].endswith(".bm-backup") and chain else d["path"]
            disks.append(path)
            bases += [b for b in chain if b not in bases and b not in disks]
        opts = [(job_title(p["kind"], p["job"]), str(i)) for i, p in enumerate(prot)]
        fields = [
            {"kind": "note", "value": "This writes a plain script that puts the VM back: it gets the disks and "
                                      "definition out of the backup into a folder, keeps the current disks (renamed "
                                      ".before-restore), copies the restored ones into place, re-creates the VM and "
                                      "starts it. It asks before every step that changes something. Read it, then "
                                      "run it in a terminal."},
            {"kind": "select", "id": "job", "label": "From:", "value": "0", "options": opts},
            {"kind": "input", "id": "snap", "label": "Which backup (restic: latest, or a snapshot ID):",
             "value": "latest"},
            {"kind": "input", "id": "into", "label": "Restore the files into (needs room for the disks):",
             "value": str(HOME / f"vm-restore-{r['name']}")},
        ]

        def go(v: dict | None) -> None:
            if not v:
                return
            p = prot[int(v["job"])]
            st, into = p["step"], os.path.expanduser(v["into"].strip()).rstrip("/")
            xml = f"{st.get('folder') or HOME / 'vm-definitions'}/{r['name']}.xml"
            fetch = None
            if p["kind"] == "restic":
                rep = next((x for x in restic_repos(p["job"]) if not x.get("disabled")), restic_repos(p["job"])[0])
                q = shlex.quote
                snap = v["snap"].strip() or "latest"
                # restic runs as you (only copying the disks back needs root); the login file comes after the
                # address, so a rest-server login in it is kept; 'latest' = this job's newest backup from here
                fetch = [f"mkdir -p \"$R\"",
                         f"export RESTIC_REPOSITORY={q(rep['repo'])} RESTIC_PASSWORD_FILE="
                         f"{q(rep.get('password_file') or p['job'].get('password_file', ''))}"]
                if rep.get("env_file"):
                    fetch.append(f"set -a; . {q(os.path.expanduser(rep['env_file']))}; set +a")
                filt = (f" --tag {q(rep.get('tag') or job_tag(p['job']))} --host " + (q(rep["host"]) if rep.get("host") else "\"$(hostname)\"")
                        if snap == "latest" else "")
                fetch += [f"restic restore {q(snap)}{filt} --target \"$R\" " +
                          " ".join(f"--include {q(restic_literal(x))}" for x in disks + bases + [xml])]
            text = vm_restore_script(r["name"], disks, xml, into, r.get("uri") or VM_URI, fetch, bases,
                                     vm_unseen_text(r))
            SCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
            path = SCRIPTS_DIR / f"restore-vm-{sanitize_slug(r['name']) or 'vm'}.sh"
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o700)   # (private from the start:
            os.fchmod(fd, 0o700)                                                                # its repository login)
            with os.fdopen(fd, "w") as fh:
                fh.write(text)
            log_activity("VM restore script", f"{r['name']} from {job_title(p['kind'], p['job'])}", str(path))
            how = "" if fetch else ("\n\nFirst restore these from the job into " + into + " (keep full paths — "
                                    "♻️ Restore on the job, into that folder):\n" + "\n".join(
                                        "  " + x for x in disks + bases + [xml]))
            self._show_text(f"♻️ Restore {r['name']}", f"Saved: {path}\nRun it in a terminal:  bash {path}{how}"
                                                       f"\n\n{text}")
        self.push_screen(FormModal(f"♻️ Restore {r['name']}", fields, "Write the Script", "primary"), go)

    def _handle_vm_button(self, bid: str) -> bool:
        if bid == "btn-vm-refresh":
            self._vm_refresh()
        elif bid == "btn-vm-protect":
            self._vm_protect()
        elif bid == "btn-vm-restore":
            self._vm_restore()
        else:
            return False
        return True

