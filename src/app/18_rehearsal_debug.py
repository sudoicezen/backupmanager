    # ----- 🚑 disaster-recovery rehearsal -----
    def _dr_show(self) -> None:
        rs = self.state.get("rehearsals") or []
        self.dr_items = rs
        try:
            t = self.query_one("#dr-table", DataTable)
        except Exception:
            return
        t.clear()
        for r in rs:
            icon = ("✅" if r.get("last_ok") else "⚠️") if r.get("last_run") else "○"
            t.add_row(icon, r["name"], ", ".join(r.get("from") or [])[:70],
                      time.strftime("%Y-%m-%d %H:%M", time.localtime(r["last_run"])) if r.get("last_run") else "never",
                      "monthly" if r.get("monthly") else "when you ask", r["dir"])
        if not rs:
            t.add_row("", "No rehearsal planned yet — ➕ Plan a Rehearsal", "", "", "", "")
        try:
            self.query_one("#dr-summary", Label).update(
                f"{len(rs)} rehearsal(s)" + ("" if os.path.exists("/dev/kvm") else
                                            "   ·   ⚠️ no /dev/kvm here: VMs would be very slow (virtualization off, or "
                                            "this is itself a VM without nested virtualization)"))
        except Exception:
            pass

    def _dr_pick(self) -> dict | None:
        r = self._table_row("dr-table", getattr(self, "dr_items", []))
        if not r:
            rs = self.state.get("rehearsals") or []
            r = rs[0] if len(rs) == 1 else None
        if not r:
            self.set_status("Pick a rehearsal in the table first (or ➕ Plan one).")
        return r

    def _dr_new(self) -> None:
        srcs = dr_sources(self.state)
        if not srcs:
            self._result("🚑 Recovery rehearsal", False, "There's nothing to restore from yet: it uses your restic, "
                         "Backrest, borg or kopia backups. (A sync job's copy can be added in the next step.)")
            return
        fields = [
            {"kind": "note", "value": "Rebuilds your setup from your backups in a throw-away VM that can't reach your "
                                      "network: configs and containers restored, databases loaded from their dumps, "
                                      "big folders read-only straight from the backup. Nothing on this computer or in "
                                      "your backups is changed. First: which backups? The newest restore point of each "
                                      "is used."},
            {"kind": "input", "id": "name", "label": "Name:", "value": "my-server"},
            {"kind": "input", "id": "dir", "label": "Folder for its scripts:", "value": str(DR_DIR_DEFAULT / "my-server")},
        ]
        for i, (kind, j, dests) in enumerate(srcs):
            fields.append({"kind": "select", "id": f"s{i}",
                           "label": f"{'restic (Backrest)' if kind == 'backrest' else kind}: {j.get('plan_id') or j['name']}",
                           "value": "-", "options": [("— not used", "-")] + [
                               (f"from {d[:60]}", str(k + 1)) for k, d in enumerate(dests)]})
        store_opts, store_fields = vm_store_fields("", "", "bmdr")
        fields += [
            {"kind": "select", "id": "mode", "label": "How much comes back:", "value": "light",
             "options": [("💡 Light — configs & app data copied; big folders read-only straight from the backup",
                          "light"),
                         ("📦 Full — really restore everything, onto a disk of its own (needs the space; downloads "
                          "the whole restore point)", "full"),
                         ("🔑 From scratch — YOU restore inside the VM with only the repository passwords, through a "
                          "read-only gateway (restic)", "scratch")]},
            {"kind": "select", "id": "threshold", "label": "Light: folders bigger than this are shared read-only:",
             "value": "2", "options": [("1 GB", "1"), ("2 GB", "2"), ("5 GB", "5"), ("20 GB", "20")]},
            {"kind": "select", "id": "ram", "label": "Memory for the VM:", "value": "4096",
             "options": [("2 GB", "2048"), ("4 GB", "4096"), ("8 GB (Immich with face recognition & search)", "8192"),
                         ("16 GB", "16384")]},
        ] + store_fields

        def validate(v: dict) -> str | None:
            if not v["name"].strip():
                return "Give it a name."
            if not os.path.expanduser(v["dir"].strip()).startswith("/"):
                return "Use a full path for the folder."
            if all(v.get(f"s{i}") in ("-", None) for i in range(len(srcs))):
                return "Pick at least one backup to restore from."
            d = os.path.expanduser(v["dir"].strip())
            if os.path.isdir(d) and os.listdir(d) and not os.path.exists(os.path.join(d, "rehearse.sh")):
                return "That folder has other things in it — pick an empty or new one."
            if not str(v.get("store", "")).strip():
                return "Choose where the VM's disks go: a ZFS pool, a Btrfs file system or a folder."
            sk, sw, _f = vm_store_choice(store_opts, v)
            if not sw:
                return "Type the folder for the VM's disks."
            return vm_store_problem(sk, sw)

        def go(v: dict | None) -> None:
            if not v:
                return
            chosen = [(kind, j, int(v[f"s{i}"])) for i, (kind, j, _d) in enumerate(srcs) if v.get(f"s{i}") not in ("-", None)]
            v["store_kind"], v["store_where"], _f = vm_store_choice(store_opts, v)
            if any(k == "backrest" for k, _j, _i in chosen) and not self._prime_sudo():
                return
            self.set_status("🚑 Looking through the backups (every file is listed once — big backups take a while)…")
            self._dr_scan(v, chosen)
        self.push_screen(FormModal("🚑 Plan a recovery rehearsal", fields, "Look through them", "success", validate), go)

    @work(thread=True, exclusive=True, group="dr-scan")
    def _dr_scan(self, v: dict, chosen: list) -> None:
        threshold = int(float(v["threshold"]) * 1024 ** 3)
        plan = {"name": v["name"].strip(), "sources": [], "items": [], "stacks": [], "syncs": [], "host_files": [],
                "ram": int(v["ram"]), "cpus": 2, "immich_ml": False, "mode": v.get("mode", "light"),
                "store_kind": v["store_kind"], "store": v["store_where"],
                "stage": f"/var/tmp/bmdr-{dr_slug(v['name'])}", "created": time.time()}
        problems, roots_real = [], []
        dump_steps = db_dump_steps(self.state)
        for kind, j, idx in chosen:
            src = {"kind": kind, "job": j["name"], "idx": idx,
                   "label": (j.get("plan_id") or j["name"]) + (" (Backrest)" if kind == "backrest" else f" ({kind})")}
            ctx = dr_ctx(self.state, src)
            snaps, err = snap_list(ctx) if ctx else (None, "job not found")
            if not snaps:
                problems.append(f"❌ {src['label']}: no restore point found ({(err or '').strip()[-200:]})")
                continue
            snap = snaps[0]
            src.update(snap_id=snap["id"], short_id=snap.get("short_id") or snap["id"][:8], time=snap.get("time", ""),
                       paths=snap.get("paths") or ctx.get("sources") or ["/"])
            self.call_from_thread(self.set_status, f"🚑 Listing {src['label']} ({src['time'][:16]})…")
            entries, err = dr_walk(ctx, snap)
            if not entries:
                problems.append(f"❌ {src['label']}: couldn't list its files ({err.strip()[-200:]})")
                continue
            si = len(plan["sources"])
            plan["sources"].append(src)
            maps = ctx.get("maps") or []
            roots_real += [dr_target(p, maps) for p in src["paths"]]
            have = {p for p, _t, _s in entries}
            skip = set()
            for cp in sorted(p for p, t, _s in entries if t == "file" and os.path.basename(p) in DR_COMPOSE_NAMES)[:12]:
                text = dr_read(ctx, snap, cp) or ""
                envp = os.path.dirname(cp) + "/.env"
                st = dr_stack(cp, text, (dr_read(ctx, snap, envp) or "") if envp in have else "", maps)
                if st["immich"]:
                    has_dump = any(p.startswith(st["upload_snap"] + "/backups/") and p.endswith(".sql.gz") for p in have)
                    if has_dump or dump_steps:
                        skip.add(st["dbdata_snap"])
                plan["stacks"].append(st)
            items = dr_plan_items(entries, src["paths"], skip, threshold,
                                  {os.path.dirname(dr_unmap(st["file"], maps)) for st in plan["stacks"]})
            for it in items:
                it.update(src=si, target=dr_target(it["path"], maps), overlay=True)
                if plan["mode"] == "full" and it["action"] == "share":
                    it["action"] = "restore"
                if plan["mode"] == "scratch" and kind in ("restic", "backrest") and it["action"] == "restore":
                    it["action"] = "scratch"
            plan["items"] += items
        dumps = [{"container": st_["container"], "type": st_["type"], "user": st_.get("user") or "",
                  "globs": [os.path.expanduser(st_["folder"]).rstrip("/") + f"/{dump_prefix(st_['container'])}-*.sql.gz"]}
                 for _k, _j, st_ in dump_steps]
        for st in plan["stacks"]:
            st["dumps"] = dumps
        have_files = {st["file"] for st in plan["stacks"]}
        for hs in dr_host_stacks():
            if hs["file"] in have_files:
                continue
            try:
                text = Path(hs["file"]).read_text(errors="replace")
            except OSError:
                continue
            files = [hs["file"]] + ([hs["dir"] + "/.env"] if os.path.exists(hs["dir"] + "/.env") else [])
            st = dr_stack(hs["file"], text, Path(files[1]).read_text(errors="replace") if len(files) > 1 else "", [])
            st.update(name=hs["name"] or st["name"], from_host=True, start=False, dumps=dumps)
            plan["stacks"].append(st)
            plan["host_files"].append({"name": st["name"], "files": files})
        for sj in self.state.get("syncs", []):
            dests = sync_dests(sj)
            srcp = str(sj.get("source", ""))
            if not dests or not srcp.startswith("/"):
                continue
            covered = any(srcp == r or srcp.startswith(r.rstrip("/") + "/") for r in roots_real)
            plan["syncs"].append({"name": sync_name(sj), "source": srcp, "dest": dests[0], "share": not covered})
        self.call_from_thread(self._dr_review, v, plan, problems)

    def _dr_review(self, v: dict, plan: dict, problems: list[str]) -> None:
        self.set_status("")
        if not plan["sources"]:
            self._result("🚑 Recovery rehearsal", False, "\n".join(problems) or "Nothing to restore from.")
            return
        items = sorted(plan["items"], key=lambda it: it["target"])[:90]
        rsz = sum(it["size"] for it in plan["items"] if it["action"] == "restore")
        ssz = sum(it["size"] for it in plan["items"] if it["action"] == "share")
        full = plan["mode"] == "full"
        if plan["mode"] == "scratch":
            scz = sum(it["size"] for it in plan["items"] if it["action"] == "scratch")
            problems.append(f"🔑 From scratch: you'll restore {human_size(scz)} yourself in the VM, with only the "
                            "repository passwords (have your password sheet ready). The VM reaches your real "
                            "repositories through a read-only gateway on this computer — it never gets your cloud or "
                            "ssh logins, and anything that would change a repository is refused. Borg and kopia jobs "
                            "are restored by this computer as in Light.")
        fields = [{"kind": "note", "value": (("\n".join(problems) + "\n\n") if problems else "") + (
                   f"📦 Full restore: {human_size(rsz)} is really restored, onto a disk of its own. You can still mark "
                   "folders 'share read-only' or 'leave out' to make it smaller." if full else
                   f"Suggested: copy {human_size(rsz)} into the VM, share {human_size(ssz)} read-only straight from the "
                   "backup. Shared folders get a throw-away writable layer, so apps that write next to them still work "
                   "and nothing of yours changes.")}]
        for k, it in enumerate(items):
            fields.append({"kind": "select", "id": f"i{k}", "value": it["action"],
                           "label": f"{it['target']}{' (its own files)' if it.get('files_only') else ''}  "
                                    f"{human_size(it['size'])}" + (f" — {it['why']}" if it.get("why") else ""),
                           "options": ([("🔑 you restore it in the VM", "scratch")] if plan["mode"] == "scratch" and
                                       plan["sources"][it["src"]]["kind"] in ("restic", "backrest") else []) +
                                      [("📥 copy into the VM", "restore"), ("👁 share read-only", "share"),
                                       ("✖ leave out", "skip")]})
        if len(plan["items"]) > len(items):
            fields.append({"kind": "note", "value": f"[dim]…and {len(plan['items']) - len(items)} more, as suggested.[/dim]"})
        if plan["stacks"]:
            fields.append({"kind": "note", "value": "[bold]Container stacks to start[/bold]"})
        for k, st in enumerate(plan["stacks"]):
            extra = (" — Immich: database from its dump, OAuth switched off, admin password reset, every photo's file "
                     "checked" if st["immich"] else "") + \
                ("  ⚠️ compose file NOT in your backups (would come from this computer)" if st.get("from_host") else "")
            fields.append({"kind": "checkbox", "id": f"st{k}", "value": st["start"], "label": f"▶ {st['name']}  "
                                                                                            f"({st['dir']}){extra}"})
        if any(st["immich"] for st in plan["stacks"]):
            fields.append({"kind": "checkbox", "id": "ml", "value": False,
                           "label": "   Also Immich's machine learning (face recognition, smart search) — big, needs 8 GB"})
        if plan["syncs"]:
            fields.append({"kind": "note", "value": "[bold]Sync jobs[/bold] — their copy can stand in for the source, "
                                                    "read-only (a sync isn't a backup: the report says what that means)"})
        for k, sy in enumerate(plan["syncs"]):
            fields.append({"kind": "checkbox", "id": f"sy{k}", "value": sy["share"],
                           "label": f"👁 {sy['name']}: share its copy {sy['dest']} as {sy['source']}"})
        fields.append({"kind": "note", "value": "[dim]Every backup job, sync and timer that comes back with the files is "
                                                "switched off in the VM; backup / sync / update containers aren't started.[/dim]"})

        def go(r: dict | None) -> None:
            if not r:
                return
            for k, it in enumerate(items):
                it["action"] = r.get(f"i{k}", it["action"])
            apply_rest(r)
            need, free, need_tmp, free_tmp = dr_space(plan)
            where = plan["store"] + (" (ZFS pool)" if plan["store_kind"] == "zvol" else "")
            body = (f"Space: about {human_size(need)} is needed where the VM's disks go ({where}); "
                    + (f"{human_size(free)} is free there." if free is not None else "free space unknown.")
                    + (f"\nThe light restore is staged in /var/tmp first: {human_size(need_tmp)} needed, "
                       f"{human_size(free_tmp or 0)} free." if need_tmp else ""))
            short = (free is not None and need > free) or (bool(need_tmp) and free_tmp is not None and need_tmp > free_tmp)
            if plan["mode"] == "full":
                body += ("\n\n📦 A full restore:\n"
                         f"• reads the whole restore point ({human_size(dr_restore_bytes(plan))}) from where it's stored. "
                         "From a cloud that takes time, and providers like B2, S3 or Wasabi may charge for downloads.\n"
                         "• only reads your backups (restic --no-lock, borg --bypass-lock): nothing in them changes. Your "
                         "passwords and cloud logins stay on this computer — the VM never gets them, so nothing in the "
                         "sandbox could ever change or delete a backup.\n"
                         "• writes it all onto a thin data disk in the place above, which grows as it fills.\n"
                         "• leaves a full copy of your data and passwords there until 🧹 End It.")
            if short:
                self._confirm("🚑 Not enough space for this rehearsal", body +
                              "\n\n❌ NOT ENOUGH SPACE: the restore would fill it up and stop half-way — and a full "
                              "disk disturbs everything else on it (a full ZFS pool or Btrfs file system especially). "
                              "Make room, pick another place, or 'share read-only' / 'leave out' more folders.",
                              "Plan it anyway", write, variant="error",
                              footer="Nothing is restored until you run it — the space is checked again then.")
            elif plan["mode"] == "full":
                self._confirm("📦 Plan a full restore?", body, "Plan it", write, variant="warning")
            else:
                write()

        def apply_rest(r: dict) -> None:
            for k, st in enumerate(plan["stacks"]):
                st["start"] = bool(r.get(f"st{k}"))
            plan["host_files"] = [h for h in plan["host_files"]
                                  if any(s["name"] == h["name"] and s["start"] for s in plan["stacks"])]
            for k, sy in enumerate(plan["syncs"]):
                sy["share"] = bool(r.get(f"sy{k}"))
            plan["immich_ml"] = bool(r.get("ml"))
            if plan["immich_ml"]:
                plan["ram"] = max(plan["ram"], 8192)

        def write() -> None:
            d = Path(os.path.expanduser(v["dir"].strip()))
            py = str(VENV_PYTHON) if VENV_PYTHON.exists() else (shutil.which("python3") or sys.executable)
            try:
                d.mkdir(parents=True, exist_ok=True)
                os.chmod(d, 0o700)
                for name, text in dr_files(plan, py, str(running_script_path())).items():
                    (d / name).write_text(text)
                    (d / name).chmod(0o755 if name.endswith((".sh", ".py")) else 0o600)
            except OSError as e:
                self._result("🚑 Recovery rehearsal", False, f"Couldn't write {d}: {e.strerror or e}")
                return
            rs = [x for x in self.state.get("rehearsals") or [] if x.get("dir") != str(d)]
            rec = {"name": plan["name"], "dir": str(d), "from": [s["label"] for s in plan["sources"]],
                   "created": time.time()}
            rs.append(rec)
            self.state["rehearsals"] = rs
            save_state(self.state)
            log_activity("Rehearsal", f"Recovery rehearsal planned: {plan['name']} ({d})")
            self._dr_show()
            self._menu_fns(f"🚑 {plan['name']} is planned — its scripts are in {d}", [
                ("▶ Run it now (builds the VM, restores, starts, checks — asks for sudo)", lambda: self._dr_run(rec)),
                ("📖 What it will do", lambda: self._show_text("🚑 " + plan["name"], (d / "README.md").read_text())),
                ("Later", lambda: None)])
        self.push_screen(FormModal(f"🚑 {plan['name']}: what comes back, and how", fields, "Write the plan", "success"), go)

    def _dr_run(self, r: dict | None = None) -> None:
        r = r or self._dr_pick()
        if not r:
            return
        d = Path(r["dir"])
        try:
            plan = json.loads((d / "plan.json").read_text())
        except (OSError, ValueError):
            self._result("🚑 Recovery rehearsal", False, f"Its plan is missing ({d}/plan.json).")
            return
        user_mounts = any(it["action"] == "share" and plan["sources"][it["src"]]["kind"] != "backrest"
                          for it in plan["items"]) or any(s.get("share") and not s["dest"].startswith(("/", "~"))
                                                           for s in plan.get("syncs") or [])
        try:
            fuse_ok = bool(re.search(r"^\s*user_allow_other", Path("/etc/fuse.conf").read_text(), re.M))
        except OSError:
            fuse_ok = False

        need, free, need_tmp, free_tmp = dr_space(plan)
        short = (free is not None and need > free) or (bool(need_tmp) and free_tmp is not None and need_tmp > free_tmp)

        def start() -> None:
            if short:
                self._confirm("🚑 Not enough space", f"This rehearsal needs about {human_size(need)} in {plan['store']} "
                              f"({human_size(free or 0)} free)" + (f" and {human_size(need_tmp)} in /var/tmp "
                                                                   f"({human_size(free_tmp or 0)} free)" if need_tmp else "")
                              + ". It would fill it up and stop half-way — and a full disk disturbs everything else on "
                              "it.", "Run it anyway", lambda: self._lab_preflight(lambda: go()), variant="error",
                              footer="Make room or re-plan with fewer folders copied instead.")
            else:
                self._lab_preflight(lambda: go())

        def go() -> None:
            ok = self._run_terminal_steps([lab_cmd(["bash", str(d / "rehearse.sh"), "all"])],
                                          f"🚑 Recovery rehearsal '{r['name']}' — build the VM, restore, start, check "
                                          "(the first time downloads Ubuntu; big restores take a while).")
            text, good = dr_report_text(d)
            if (d / "report.json").exists() or not ok:
                r.update(last_run=time.time(), last_ok=bool(good))
                save_state(self.state)
            self._dr_show()
            log_activity("Rehearsal", f"{r['name']}: " + ("everything came back" if good else "problems"))
            self._dr_after(r, ok)

        if user_mounts and not fuse_ok:
            self._confirm("🚑 Let the VM read the backup's read-only view?",
                          "The big folders are opened read-only straight from the backup (restic / borg / kopia / rclone "
                          "mount, as you). The program that hands them to the VM runs as root, and FUSE only lets it see "
                          "your mount when /etc/fuse.conf allows it — one line:\n\n    user_allow_other\n\n"
                          "It lets programs you start share their mounts with other users when they ask for it "
                          "(--allow-other); nothing else changes. Undo: delete the line.\n\n"
                          "Command: sudo sh -c \"grep -q '^user_allow_other' /etc/fuse.conf || echo user_allow_other >> "
                          "/etc/fuse.conf\"\n\nOr cancel, and choose 'copy' or 'leave out' for the big folders instead.",
                          "Add the line and run",
                          lambda: (self._run_terminal_steps([["sudo", "sh", "-c", "grep -q '^user_allow_other' "
                                                              "/etc/fuse.conf 2>/dev/null || echo user_allow_other >> "
                                                              "/etc/fuse.conf"]]), start()), variant="warning")
        else:
            start()

    def _dr_after(self, r: dict, ran: bool) -> None:
        d = Path(r["dir"])
        text, good = dr_report_text(d)
        self._menu_fns(("✅ " if good else "⚠️ ") + f"Rehearsal '{r['name']}' " +
                       ("finished" if ran else "stopped early") + " — the VM keeps running until you end it", [
                           ("📄 The recovery report", lambda: self._show_text("🚑 " + r["name"], text)),
                           ("🖥 Log in to the VM", lambda: self._dr_ssh(r)),
                           ("🧹 End it now (removes the VM and the restored files)", lambda: self._dr_down(r)),
                           ("Keep it running to try things", lambda: None)])

    def _dr_report(self, r: dict | None = None) -> None:
        r = r or self._dr_pick()
        if r:
            self._show_text("🚑 " + r["name"], dr_report_text(Path(r["dir"]))[0])

    def _dr_ssh(self, r: dict | None = None) -> None:
        r = r or self._dr_pick()
        if not r:
            return
        with self.suspend():
            print("\n🚑 Logging in to the rehearsal VM (user dr; sudo works). Leave with exit.\n", flush=True)
            subprocess.run(lab_cmd(["bash", str(Path(r["dir"]) / "rehearse.sh"), "ssh"]), cwd=r["dir"])
        self.refresh()

    def _dr_down(self, r: dict | None = None) -> None:
        r = r or self._dr_pick()
        if not r:
            return
        self._confirm(f"🧹 End the rehearsal '{r['name']}'?",
                      "Removes the rehearsal VM and its disk, closes the read-only views of your backups and deletes the "
                      "restored copies on this computer (they hold copies of your passwords). Your backups, your real "
                      "folders and the plan stay — run it again any time.", "🧹 End it",
                      lambda: (self._run_terminal_steps([lab_cmd(["bash", str(Path(r["dir"]) / "rehearse.sh"), "down"])]),
                               self._dr_show()), variant="warning")

    def _dr_row_menu(self) -> list:
        r = self._table_row("dr-table", getattr(self, "dr_items", []))
        if not r:
            return []

        def monthly() -> None:
            on = not r.get("monthly")
            try:
                if on and json.loads((Path(r["dir"]) / "plan.json").read_text()).get("mode") == "scratch":
                    self._result("🗓 Monthly rehearsal", False, "A from-scratch rehearsal needs you (you type the "
                                 "passwords and restore) — it can't run on its own. Plan a Light or Full one for the "
                                 "monthly check.")
                    return
            except (OSError, ValueError):
                pass

            def apply() -> None:
                ok, msg = install_dr_timer(r, on)
                if ok:
                    r["monthly"] = on
                    save_state(self.state)
                self._dr_show()
                self._result("🗓 Monthly rehearsal", ok, msg)
            if on:
                self._confirm("🗓 Rehearse every month?",
                              "On the first Sunday of each month at 03:23 it builds the VM, restores, starts and checks "
                              "everything, removes it all again, and sends the recovery report to 🔔 Notifications.\n\n"
                              "Unattended, it can't type a sudo password: it needs sudo without a password for the steps "
                              "that use it (the VM's disk, Backrest plans, read-only views of sync copies) — or it "
                              "stops and the report says where. Your user must be in the libvirt group.",
                              "Turn it on", apply, variant="primary")
            else:
                apply()

        def remove() -> None:
            self._run_terminal_steps([lab_cmd(["bash", str(Path(r["dir"]) / "rehearse.sh"), "down"])])
            install_dr_timer(r, False)
            shutil.rmtree(r["dir"], ignore_errors=True)
            self.state["rehearsals"] = [x for x in self.state.get("rehearsals") or [] if x is not r]
            save_state(self.state)
            self._dr_show()
        return [("▶ Run it now", lambda: self._dr_run(r)), ("📄 The last recovery report", lambda: self._dr_report(r)),
                ("🖥 Log in to the VM", lambda: self._dr_ssh(r)),
                ("🧹 End it (remove the VM and the restored files)", lambda: self._dr_down(r)),
                (("🗓 Stop the monthly rehearsal" if r.get("monthly") else "🗓 Rehearse every month…"), monthly),
                ("📖 What it does / its scripts", lambda: self._show_text("🚑 " + r["name"], (
                    Path(r["dir"]) / "README.md").read_text() if (Path(r["dir"]) / "README.md").exists() else "—")),
                ("🗑 Remove this rehearsal (VM, restored files and its folder)", lambda: self._confirm(
                    f"🗑 Remove '{r['name']}'?", f"Ends it if it's running and deletes {r['dir']}. Your backups aren't "
                    "touched.", "Remove", remove, variant="warning"))]

    # ----- 🐞 debug mode & report -----
    def _debug_menu(self) -> None:
        on = debug_on()

        def toggle() -> None:
            if on:
                DEBUG_FLAG.unlink(missing_ok=True)
            else:
                DEBUG_FLAG.parent.mkdir(parents=True, exist_ok=True)
                DEBUG_FLAG.write_text(time.strftime("%Y-%m-%d %H:%M"))
            log_activity("Debug", "Debug mode " + ("off" if on else "on"))
            self.set_status("🐞 Debug mode is " + ("off." if on else "on — commands the app runs are noted in "
                                                    f"{DEBUG_LOG}. Do what goes wrong, then 🐞 Make a Debug Report."))
        self._menu_fns("🐞 Debug" + (" — debug mode is ON" if on else ""), [
            ("📄 Make a debug report (personal details taken out)…", self._debug_report),
            (("⏹ Turn debug mode off" if on else "▶ Turn debug mode on — note every command the app runs"), toggle),
            ("🗑 Clear the debug log", lambda: (DEBUG_LOG.unlink(missing_ok=True), self.set_status("🐞 Cleared.")))])

    def _debug_report(self) -> None:
        fields = [
            {"kind": "note", "value": "Writes one text file with what's useful for finding a problem: versions, your "
                                      "jobs and their destinations, timers, the settings part of each job's script, "
                                      "the end of each job's last log, Setup Doctor, recent activity and the debug "
                                      "log. Your user name, home folder, host name, IP addresses, domains, bucket "
                                      "and remote names, e-mail addresses, webhooks and anything that looks like a "
                                      "password, token or key are replaced by placeholders (<ip-1>, <bucket-1>…). "
                                      "Password and key files are never read. You see it before you send it."},
            {"kind": "input", "id": "extra", "label": "Also hide these words (comma separated, e.g. a domain or a "
                                                      "server name):", "value": ""},
            {"kind": "checkbox", "id": "root", "value": True,
             "label": "Include migrated Backrest plans' scripts and logs (they belong to root — asks for sudo)"}]

        def go(v: dict | None) -> None:
            if not v:
                return
            root = bool(v["root"]) and bool(self.state.get("backrest_jobs")) and self._prime_sudo()
            extra = [w.strip() for w in v["extra"].split(",") if w.strip()]
            self.set_status("🐞 Writing the debug report…")

            def w() -> None:
                txt = debug_report(self.state, extra, root)
                f = Path.home() / f"backupmanager-debug-{time.strftime('%Y-%m-%d_%H%M')}.txt"
                fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "w") as fh:
                    fh.write(txt)
                self.call_from_thread(self._show_text, f"🐞 {f} — read it before sharing", txt)
                self.call_from_thread(self.set_status, f"🐞 Saved: {f} (only you can read it). Look it over, then "
                                                       "send it.")
            self.run_worker(w, thread=True, group="debug")
        self.push_screen(FormModal("🐞 Debug report", fields, "Make it", "primary"), go)

    # ----- 🧭 breadcrumbs: find moved sources / destinations -----
    def _unlock_after_kill(self, repos: set[str]) -> None:
        """A killed restic / borg leaves its lock behind: remove the stale ones for these repositories."""
        for kind, job in all_jobs(self.state):
            if kind in ("restic", "borg", "backrest") and job_repo_set(self.state, kind, job) & repos:
                try:
                    if kind == "borg":
                        for i in range(1, len(restic_repos(job)) + 1):
                            ctx = self._engine_ctx("borg", job, i)
                            if _norm_repo(ctx["repo"]) in repos:
                                _run_quiet(["env"] + [f"{k}={v}" for k, v in ctx["envd"].items()] +
                                           ["borg", "break-lock"], timeout=120)
                    else:
                        ctxs = [self._restic_ctx_for_br(job)] if kind == "backrest" else \
                            [self._restic_ctx_for_job(job, i) for i in range(1, len(restic_repos(job)) + 1)]
                        for c in ctxs:
                            if _norm_repo(c["repo"]) in repos:
                                _run_quiet(restic_ctx_cmd(c, "unlock"), timeout=120)
                except Exception:  # noqa: BLE001
                    continue

    def _crumb_find(self) -> None:
        self.set_status("🧭 Looking for breadcrumbs on every mounted disk (up to a minute and a half)…")
        self.notify("Looking on every mounted disk, pool and USB drive…", title="🧭 Breadcrumbs", timeout=6)
        self._crumb_worker()

    @work(thread=True, exclusive=True, group="crumbs")
    def _crumb_worker(self) -> None:
        probs = crumb_problems(self.state)
        found = crumb_scan() if probs else {}
        self.call_from_thread(self._crumb_show, probs, found)

    def _crumb_show(self, probs: list, found: dict) -> None:
        if not probs:
            self._result("🧭 Breadcrumbs", True, "Every source and local destination is where its jobs expect it "
                         "(or hasn't been given a breadcrumb yet).")
            return
        items, lost = [], []
        for c in probs:
            title = job_title(c["kind"], c["job"])
            cands = [f for f in found.get(c["id"], []) if os.path.normpath(f["path"]) != os.path.normpath(c["path"])]
            if not cands:
                lost.append(f"• {title}: {c['role']} {c['path']} — {c['why']}; not found on any mounted disk")
                continue
            for f in cands[:3]:
                fs = f["crumb"].get("fs") or {}
                what = fs.get("label") or fs.get("zfs_dataset") or fs.get("device") or ""
                items.append((f"📍 {title}: {c['role']} {c['path']}  →  now at {f['path']}" + (f"  ({what})" if what
                                                                                                else ""),
                              (lambda c=c, new=f["path"]: self._crumb_move(c["path"], new))))
        if lost:
            items.append(("❓ Not found: " + str(len(lost)) + " — plug the drive in / import the pool, then scan again",
                          lambda: self._show_text("🧭 Not found", "\n".join(lost))))
        items.append(("Close", lambda: None))
        self._menu_fns("🧭 Breadcrumbs: pick one to point its jobs at the new place", items)

    def _crumb_move(self, old: str, new: str) -> None:
        def go() -> None:
            notes = move_path_everywhere(self.state, old, new, self._prime_sudo())
            save_state(self.state)
            log_activity("Breadcrumbs", f"{old} → {new} (found by its breadcrumb)", "\n".join(notes))
            self.refresh_all()
            self._result("🧭 Updated", True, f"Every job now uses {new} instead of {old}:\n\n" +
                         ("\n".join(notes) or "(nothing referred to the old place)"))
            self._doctor_run()
        self._confirm(f"Point everything at {new}?",
                      f"Jobs, mounts and syncs using {old} are changed to {new}, and their scripts rewritten. The "
                      "breadcrumb there proves it's the same folder / drive.", "📍 Update", go, variant="primary")

