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
            # (the VM, its stage folder and its timer are named from the rehearsal's name: two names that come out the
            # same would share them — running one would take the other's VM down and delete its restored files)
            slug = dr_slug(v["name"].strip())
            recs = self.state.get("rehearsals") or []
            here = next((r for r in recs if os.path.realpath(r.get("dir", "")) == os.path.realpath(d)), None)
            twin = next((r for r in recs if r is not here and dr_slug(r.get("name", "")) == slug), None)
            if twin:
                return (f"The rehearsal '{twin.get('name')}' would use the same VM ({'bmdr-' + slug}) — pick a "
                        "different name.")
            if os.path.exists(os.path.join(d, "rehearse.sh")) and (not here or dr_slug(here.get("name", "")) != slug):
                # (re-planned into another rehearsal's folder: its VM, restored copies and timer would be left
                # behind with nothing pointing at them)
                return ("That folder holds another rehearsal's scripts — pick a new folder, or end and remove that "
                        "rehearsal first.")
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
                why = (err or "").strip()[-200:] or (no_snaps_why(ctx) if ctx else "")
                problems.append(f"❌ {src['label']}: no restore point found ({why})")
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
            if plan["mode"] == "scratch" and kind == "backrest":
                # (its repository is opened by root: the gateway can't serve it to the VM, and that only came out after the
                # VM was built)
                problems.append(f"ℹ️ {src['label']}: a Backrest plan can't be restored from scratch inside the VM yet - its files are "
                                "restored on this computer and copied in instead.")
            items = dr_plan_items(entries, src["paths"], skip, threshold,
                                  {os.path.dirname(dr_unmap(st["file"], maps)) for st in plan["stacks"]},
                                  # (with a newer restic the names go in a list, not on a command line)
                                  20000 if ctx["kind"] == "restic" and restic_version() >= (0, 17, 0) else 2000)
            for it in items:
                it.update(src=si, target=dr_target(it["path"], maps), overlay=True)
                if plan["mode"] == "full" and it["action"] == "share":
                    it["action"] = "restore"
                if plan["mode"] == "scratch" and kind == "restic" and it["action"] == "restore":
                    it["action"] = "scratch"
            plan["items"] += items
        dumps = [{"container": st_["container"], "type": st_["type"], "user": st_.get("user") or "",
                  # this container's own dated dumps only (never db-old's for db, never a before-restore copy)
                  "globs": [os.path.expanduser(st_["folder"]).rstrip("/") + f"/{dump_prefix(st_['container'])}-"
                            "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]_[0-9][0-9][0-9][0-9][0-9][0-9].sql.gz"]}
                 for _k, _j, st_ in dump_steps]
        for st in plan["stacks"]:
            st["dumps"] = dumps
        have_files = {st["file"] for st in plan["stacks"]}
        host = dr_host_stacks()
        if host is None:
            problems.append("⚠️ Docker / Podman couldn't list the compose stacks that run here: one whose compose file is in no backup isn't "
                            "named below.")
        for hs in host or []:
            if hs["file"] in have_files:
                continue
            files, envt = [hs["file"]], ""
            try:
                text = Path(hs["file"]).read_text(errors="replace")
                if os.path.lexists(hs["dir"] + "/.env"):
                    files.append(hs["dir"] + "/.env")
                    envt = Path(files[1]).read_text(errors="replace")
            except OSError as e:      # (root's: without it the stack would start as another one)
                problems.append(f"⚠️ {hs['name'] or hs['dir']} runs here and its compose file isn't in these backups. It can't be taken from "
                                f"this computer for the rehearsal either: {files[-1]} can't be read ({e.strerror or e}).")
                continue
            st = dr_stack(hs["file"], text, envt, [])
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
                                       plan["sources"][it["src"]]["kind"] == "restic" else []) +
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
            py = app_python()
            # (planned again with its disk somewhere else: only the OLD script knows where the first one's is — replaced first,
            # that disk stayed, with your restored files on it, and "End it" said it was gone)
            with contextlib.suppress(OSError, ValueError):
                old = json.loads((d / "plan.json").read_text())
                if (old.get("store"), old.get("store_kind")) != (plan.get("store"), plan.get("store_kind")) and \
                        (d / "rehearse.sh").is_file():
                    if not self._run_terminal_steps([lab_cmd(["bash", str(d / "rehearse.sh"), "down"])],
                                                    "🧹 Ending the earlier rehearsal first (its disk is in another place)."):
                        self._result("🚑 Recovery rehearsal", False, "The earlier rehearsal couldn't be ended, so nothing was changed. "
                                     "Choose 🧹 End it, then plan again.")
                        return
            try:
                d.mkdir(parents=True, exist_ok=True)
                os.chmod(d, 0o700)
                for name, text in dr_files(plan, py, str(running_script_path())).items():
                    (d / name).write_text(text)
                    (d / name).chmod(0o755 if name.endswith((".sh", ".py")) else 0o600)
            except OSError as e:
                self._result("🚑 Recovery rehearsal", False, f"Couldn't write {d}: {e.strerror or e}")
                return
            rs, olds = [], []
            for x in self.state.get("rehearsals") or []:
                (olds if os.path.realpath(x.get("dir", "")) == os.path.realpath(d) else rs).append(x)
            rec = {"name": plan["name"], "dir": str(d), "from": [s["label"] for s in plan["sources"]],
                   "created": time.time()}
            # (its monthly run goes on with the new plan, and the page says so — the last result doesn't: this plan isn't
            # proven yet. The timer is looked at too: a version before this one forgot it here while it kept running)
            said, unit = "", SYSTEMD_USER_DIR / dr_timer_unit(dr_slug(plan["name"]))
            with contextlib.suppress(OSError):      # (a rehearsal of the same name in another folder has a timer too: not this one's)
                if unit.with_name(unit.name + ".timer").exists() and \
                        f" --dr-auto {shlex.quote(str(d))}\n" in unit.with_name(unit.name + ".service").read_text():
                    rec["monthly"] = True
            if rec.get("monthly") or any(x.get("monthly") for x in olds):
                # (planned again under another name: the old name's timer would run on, and nothing here could stop it)
                moved = [x for x in olds if x.get("monthly") and dr_slug(x["name"]) != dr_slug(plan["name"])]
                for x in moved:
                    install_dr_timer(x, False)
                if plan["mode"] == "scratch":
                    if rec.pop("monthly", False) or len(moved) < sum(bool(x.get("monthly")) for x in olds):
                        install_dr_timer(rec, False)
                    said = " Its monthly run is turned off: a from-scratch rehearsal needs you."
                else:
                    good, why = install_dr_timer(rec, True) if moved else (True, "")
                    rec["monthly"] = good
                    said = " It still runs every month." if good else f" ⚠️ Its monthly run couldn't be turned on again: {why}"
            rs.append(rec)
            self.state["rehearsals"] = rs
            save_state(self.state)
            log_activity("Rehearsal", f"Recovery rehearsal planned: {plan['name']} ({d})")
            self._dr_show()
            self._menu_fns(f"🚑 {plan['name']} is planned — its scripts are in {d}.{said}", [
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
                              "it.", "Run it anyway", lambda: self._vm_preflight(lambda: go()), variant="error",
                              footer="Make room or re-plan with fewer folders copied instead.")
            else:
                self._vm_preflight(lambda: go())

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
        if not (Path(r["dir"]) / "rehearse.sh").is_file():
            self._result("🧹 End the rehearsal", False, self._dr_left_text(r) + "\n\nTo take it off the list: 🗑 Remove this rehearsal.")
            return
        self._confirm(f"🧹 End the rehearsal '{r['name']}'?",
                      "Removes the rehearsal VM and its disk, closes the read-only views of your backups and deletes the "
                      "restored copies on this computer (they hold copies of your passwords). Your backups, your real "
                      "folders and the plan stay — run it again any time.", "🧹 End it",
                      lambda: (self._run_terminal_steps([lab_cmd(["bash", str(Path(r["dir"]) / "rehearse.sh"), "down"])]),
                               self._dr_show()), variant="warning")

    def _dr_left_text(self, r: dict) -> str:
        """A rehearsal whose scripts were deleted by hand can't be ended from here: what may still be there, by name."""
        n = "bmdr-" + dr_slug(r.get("name", ""))
        return (f"Its scripts are gone ({r['dir']}/rehearse.sh), so it can't be ended from here. If it was running, these may "
                f"still be there — they hold copies of your data and passwords:\n\n  • the virtual machine {n} (virsh -c "
                f"qemu:///system list --all)\n  • its disks: files or ZFS volumes named {n} and {n}-data, where you chose to put "
                f"them\n  • the restored files in /var/tmp/{n}. First look for views of your backups still open in it (findmnt | grep "
                f"{n}) and close those (sudo umount <path>), then delete it")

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

        def forget() -> None:
            if (Path(r["dir"]) / "rehearse.sh").is_file():      # (else: not a rehearsal's folder any more — left alone)
                shutil.rmtree(r["dir"], ignore_errors=True)
            self.state["rehearsals"] = [x for x in self.state.get("rehearsals") or [] if x is not r]
            save_state(self.state)
            self._dr_show()

        def remove() -> None:
            if not (Path(r["dir"]) / "rehearse.sh").is_file():      # (deleted by hand: nothing here can end it any more)
                self._confirm(f"🗑 Take '{r['name']}' off the list?", self._dr_left_text(r) + ".\n\nTaking it off the list turns its "
                              "monthly run off and deletes nothing else.", "Take it off",
                              lambda: (install_dr_timer(r, False), forget()), variant="warning")
                return
            ok = self._run_terminal_steps([lab_cmd(["bash", str(Path(r["dir"]) / "rehearse.sh"), "down"])])
            was = r.pop("monthly", False)
            install_dr_timer(r, False)
            save_state(self.state)
            if not ok:   # (something's left — restored files, a disk: the folder and record stay to end it again)
                self._result("🧹 Remove the rehearsal", False, "Not everything could be removed (see the terminal "
                             "output). The rehearsal stays listed — choose 🧹 End it / Remove again once it can be." +
                             (" Its monthly run is turned off." if was else ""))
                self._dr_show()
                return
            forget()
        return [("▶ Run it now", lambda: self._dr_run(r)), ("📄 The last recovery report", lambda: self._dr_report(r)),
                ("🖥 Log in to the VM", lambda: self._dr_ssh(r)),
                ("🧹 End it (remove the VM and the restored files)", lambda: self._dr_down(r)),
                (("🗓 Stop the monthly rehearsal" if r.get("monthly") else "🗓 Rehearse every month…"), monthly),
                ("📖 What it does / its scripts", lambda: self._show_text("🚑 " + r["name"], (
                    Path(r["dir"]) / "README.md").read_text() if (Path(r["dir"]) / "README.md").exists() else "—")),
                ("🗑 Remove this rehearsal (VM, restored files and its folder)", lambda: self._confirm(
                    f"🗑 Remove '{r['name']}'?", f"Ends it if it's running and deletes {r['dir']}. Your backups aren't "
                    "touched.", "Remove", remove, variant="warning"))]

    def _vm_preflight(self, then) -> None:
        """Before a throw-away VM is built: tools installed (offers to install them), libvirt running, you allowed to use it, KVM."""
        deps = ["libvirt", "virtinst", "qemu-img", "curl", "ssh"]
        if not self.require_dep_ids(deps, "A throw-away VM for the recovery rehearsal"):
            return
        self._vm_preflight_check(then)

    @work(thread=True, exclusive=True, group="vm-preflight")
    def _vm_preflight_check(self, then) -> None:
        rc, out = _run_quiet(lab_cmd(["virsh", "-c", "qemu:///system", "list", "--all"]), timeout=30)
        kvm = os.path.exists("/dev/kvm")
        if rc == 0:
            if not kvm:
                self.call_from_thread(self._confirm, "🐢 No hardware virtualization",
                                      "/dev/kvm doesn't exist: virtualization is off in the BIOS/UEFI (Intel VT-x / "
                                      "AMD-V), or this is itself a VM without nested virtualization. It still "
                                      "works, but very slowly (software emulation).", "Build it anyway", then, "warning")
            else:
                self.call_from_thread(then)
            return
        user = getpass_user()
        groups = _run_quiet(["id", "-nG", user], timeout=10)[1].split()
        in_group = "libvirt" in groups or os.geteuid() == 0 or lab_cmd(["x"]) != ["x"]
        has_group = _run_quiet(["getent", "group", "libvirt"], timeout=10)[0] == 0
        svc = next((u for u in ("libvirtd", "virtqemud") if _run_quiet(
            ["systemctl", "list-unit-files", f"{u}.service"], timeout=10)[1].count(f"{u}.service")), "libvirtd")
        active = _run_quiet(["systemctl", "is-active", f"{svc}.service"], timeout=10)[1].strip() == "active" or \
            _run_quiet(["systemctl", "is-active", f"{svc}.socket"], timeout=10)[1].strip() == "active"
        steps: list[list[str]] = []
        why = []
        if not active:
            steps.append(["sudo", "systemctl", "enable", "--now", f"{svc}.socket" if svc == "virtqemud"
                          else f"{svc}.service"])
            why.append(f"• start the libvirt service ({svc}) and start it at boot")
        if has_group and not in_group:
            steps.append(["sudo", "usermod", "-aG", "libvirt", user])
            why.append(f"• add you ({user}) to the 'libvirt' group, so its VMs run without root — this applies "
                       "to new logins; this time it starts with it already (sg libvirt)")
        if not steps:
            self.call_from_thread(self._result, "🔁 Recovery rehearsal", False,
                                  f"libvirt is installed but doesn't answer:\n{out.strip()[-600:]}\n\nTry: "
                                  f"sudo systemctl restart {svc} — then try again.")
            return

        def go() -> None:
            self._run_terminal_steps(steps, "Getting libvirt ready for the recovery rehearsal")
            self._vm_preflight_check(then)   # check again (and build) once it answers
        self.call_from_thread(
            self._confirm, "libvirt needs two settings", "To run the rehearsal's VM, these system settings change:\n"
            + "\n".join(why) + "\n\nCommands:\n" + "\n".join("  " + shlex.join(c) for c in steps) +
            "\n\nUndo later: sudo gpasswd -d " + user + " libvirt ; sudo systemctl disable --now " + svc,
            "Do it", go, "warning")
