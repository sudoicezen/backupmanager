    # =========================================================================================
    # --- BACKREST → RESTIC MIGRATION (page) ---
    # =========================================================================================
    def _compose_backrest_pane(self) -> ComposeResult:
        with LazyPane(id="view-backrest", classes="view-pane"):
            yield Label("Move your Backrest plans to plain restic, continuing the same repositories and snapshot "
                        "history — nothing is uploaded again.", classes="hint")
            with Horizontal(classes="toolbar"):
                yield Button("📥 Import Backrest config.json…", variant="success", id="btn-br-file")
                yield Button("🔍 Find Backrest Container…", variant="primary", id="btn-br-import")
                yield Button("▶ Run Now", variant="primary", id="btn-br-run")
                yield Button("🧪 Dry Run", id="btn-br-dry")
                yield Button("📜 Snapshots", id="btn-br-snaps")
                yield Button("♻️ Restore…", variant="warning", id="btn-br-restore")
            with Horizontal(classes="toolbar"):
                yield Button("✏️ Edit…", variant="primary", id="btn-br-edit")
                yield Button("⏯ Timer On / Off", id="btn-br-timer")
                yield Button("📄 Last Log", id="btn-br-log")
                yield Button("🔁 Switch to Real Paths…", id="btn-br-realpaths")
                yield Button("🔑 Password & Keys…", id="btn-br-key")
                yield Button("🗑 Remove…", variant="error", id="btn-br-del")
                yield Button("🔄 Refresh", id="btn-br-refresh")
            yield DataTable(id="br-table")

    @staticmethod
    def _live_text(pct: float | None, detail: str) -> str:
        if pct is None:
            return "⚡ backing up…"
        bar = "█" * int(pct / 10) + "░" * (10 - int(pct / 10))
        eta = re.search(r"ETA\s+([\d:]+)", detail or "")
        return f"⚡ {bar} {pct:.0f}%" + (f" · ETA {eta.group(1)}" if eta else "")

    def _restic_status_rows(self, units: list[dict] | None = None) -> list[str]:
        """Status column for every restic-table row: live progress while a backup runs (started here or by its
        timer), otherwise the timer state. Safe to call from a worker thread."""
        live: dict[str, str] = {}
        for r in list(getattr(self, "_running_jobs", [])):
            if r.get("job_key") and r.get("proc") is not None and r["proc"].returncode is None:
                live[r["job_key"]] = self._live_text(r.get("pct"), progress_detail(r.get("tail") or []))
        for u in units or []:
            key = (f"restic:{u['slug']}" if u["kind"] == "restic" else
                   next((f"br:{j['name']}" for j in self.state.get("backrest_jobs", []) if br_unit_base(j) == u["unit"][:-8]),
                        "") if u["kind"] == "restic (root)" else "")
            if key and key not in live:
                tail, _p = latest_log_tail(u["log_dir"], u["slug"], u["since"])
                live[key] = self._live_text(progress_percent(tail), progress_detail(tail))
        out = []
        for rj in self.state.get("restic_jobs", []):
            if f"restic:{rj['name']}" in live:
                out.append(live[f"restic:{rj['name']}"])
                continue
            tstat = get_restic_timer_status(rj["name"])
            if tstat["svc_active"] == "activating":
                out.append("⚡ backing up…")
            elif rj.get("schedule", "manual").lower() == "manual" or not tstat["installed"]:
                out.append("○ Manual only")
            elif tstat["timer_active"] == "active":
                out.append(f"● {tstat['timer_active']} ({tstat['timer_enabled']})")
            else:
                out.append(f"○ {tstat['timer_active']}")
        for j in self.state.get("backrest_jobs", []):
            if f"br:{j['name']}" in live:
                out.append(live[f"br:{j['name']}"])
            elif not j.get("schedule"):
                out.append("○ Manual only (root)")
            else:
                out.append("● active (root)" if run_systemctl_system_active(f"{br_unit_base(j)}.timer") else "○ off (root)")
        return out

    def _render_restic_table(self) -> None:
        rst = self.query_one("#restic-table", DataTable)
        cur = rst.cursor_row
        rst.clear()
        self._repos_show()
        status = self._restic_status_rows()
        health = getattr(self, "_restic_health_cache", {})
        i = 0
        for rj in self.state.get("restic_jobs", []):
            ret_str = f"{rj.get('keep_daily', 7)}d / {rj.get('keep_weekly', 4)}w / {rj.get('keep_monthly', 6)}m" + (
                f" / {rj['keep_yearly']}y" if rj.get("keep_yearly") else "")
            n_repos = len(restic_repos(rj))
            rst.add_row(
                rj["name"],
                sources_display(rj),
                rj["repo"] + (f"  (+{n_repos - 1} more)" if n_repos > 1 else ""),
                schedule_words(rj.get("schedule", "manual")),
                ret_str,
                status[i],
                *health.get(f"restic:{rj['name']}", ("…", "…")),
            )
            i += 1
        # Backrest plans migrated to plain restic (root jobs) are listed after your own restic jobs.
        for j in self.state.get("backrest_jobs", []):
            ret = " ".join(f"{k.replace('keep-', '')[0]}{v}" for k, v in j.get("retention", {}).items()) or "keep all"
            src = ", ".join(m["host"] for m in j.get("maps", [])) or ", ".join(j.get("paths") or [])
            nd = len(br_dests(j))
            rst.add_row(f"{j['name']} ⟵ Backrest", src[:60] + ("…" if len(src) > 60 else ""),
                        j["uri"] + (f"  (+{nd - 1} more)" if nd > 1 else ""),
                        schedule_words(j.get("schedule") or "manual"), ret, status[i], *health.get(f"backrest:{j['name']}", ("…", "…")))
            i += 1
        if cur is not None and rst.row_count:
            try:
                rst.move_cursor(row=min(cur, rst.row_count - 1))
            except Exception:
                pass
        self._restic_health_at = 0.0   # refresh the Health column now

    def _table_health_keys(self, table: str) -> list[str]:
        if table == "restic-table":
            return [f"restic:{j['name']}" for j in self.state.get("restic_jobs", [])] + \
                [f"backrest:{j['name']}" for j in self.state.get("backrest_jobs", [])]
        engine = table[:-len("-table")]
        return [f"{engine}:{j['name']}" for j in self._engine_jobs(engine)]

    def _apply_health_column(self, table: str, cells: dict[str, tuple[str, str]]) -> None:
        try:
            t = self.query_one(f"#{table}", DataTable)
        except Exception:
            return
        keys = self._table_health_keys(table)
        if t.row_count != len(keys):
            return
        for i, k in enumerate(keys):
            h, z = cells.get(k, ("—", "—"))
            try:
                t.update_cell_at(Coordinate(i, 6), h)
                t.update_cell_at(Coordinate(i, 7), z)
            except Exception:
                pass

    def _restic_live_tick(self) -> None:
        """Every few seconds on the restic page: refresh just the status column (keeps your selection)."""
        if getattr(self, "current_view", "") != "view-restic" or getattr(self, "_restic_tick_busy", False):
            return
        self._restic_tick_busy = True

        want_health = time.time() - getattr(self, "_restic_health_at", 0.0) > 20

        def work_() -> None:
            try:
                rows = self._restic_status_rows(running_backup_units(self.state))
            except Exception:
                rows = None
            self.call_from_thread(self._restic_live_apply, rows)
            if want_health:
                try:
                    cells = health_cells(self.state, ("restic", "backrest"))
                except Exception:
                    return
                self.call_from_thread(self._restic_health_apply, cells)

        self.run_worker(work_, thread=True, group="restic-live", exclusive=True)

    def _restic_health_apply(self, cells: dict[str, str]) -> None:
        self._restic_health_cache = cells
        self._restic_health_at = time.time()
        self._apply_health_column("restic-table", cells)

    def _restic_live_apply(self, rows: list[str] | None) -> None:
        self._restic_tick_busy = False
        if rows is None:
            return
        try:
            t = self.query_one("#restic-table", DataTable)
        except Exception:
            return
        if t.row_count != len(rows):
            return
        for i, txt in enumerate(rows):
            try:
                t.update_cell_at(Coordinate(i, 5), txt)
            except Exception:
                pass

    def _br_jobs(self) -> list[dict]:
        return self.state.setdefault("backrest_jobs", [])

    def _br_last_log(self, job: dict) -> Path | None:
        try:
            logs = sorted(BR_LOG_DIR.glob(f"{br_unit_base(job)}-*.log"))
        except OSError:
            return None
        return logs[-1] if logs else None

    def refresh_backrest_page(self) -> None:
        try:
            self._render_restic_table()
        except Exception:
            pass
        try:
            t = self.query_one("#br-table", DataTable)
        except Exception:
            return
        t.clear()
        for j in self._br_jobs():
            maps = ", ".join(f"{m['snap']} ← {m['host']}" for m in j.get("maps", [])) or ", ".join(j.get("paths") or [])
            ret = " ".join(f"{k.replace('keep-', '')} {v}" for k, v in j.get("retention", {}).items()) or "keep all"
            timer = "manual" if not j.get("schedule") else (
                "● on" if run_systemctl_system_active(f"{br_unit_base(j)}.timer") else "○ off")
            log = self._br_last_log(j)
            last = time.strftime("%m-%d %H:%M", time.localtime(log.stat().st_mtime)) if log else "never"
            t.add_row(j["plan_id"], j["uri"], maps[:80] + ("…" if len(maps) > 80 else ""),
                      j.get("schedule") or "manual", ret, f"{j['host']} · {', '.join(j['tags'])}"[:50], timer, last)
        if not self._br_jobs():
            t.add_row("No migrated plans yet", "Press 🔍 Find Backrest & Import…", "", "", "", "", "", "")

    def _br_selected(self) -> dict | None:
        return self._table_row("br-table", self._br_jobs())

    # ----- import wizard -----
    def _br_import(self) -> None:
        if not self.require_dep_ids(["restic", "sudo"], "Backrest migration") or not self._prime_sudo():
            return
        self.set_status("🔍 Looking for a Backrest container…")

        def work_() -> None:
            found, err = find_backrest_containers()
            self.call_from_thread(self._br_pick_source, found, err)

        self.run_worker(work_, thread=True, group="backrest")

    def _br_pick_source(self, found: list[dict], err: str) -> None:
        opts = [(f"🐳 {c['name']} ({c['image']}, {c['status']})", str(i)) for i, c in enumerate(found)]
        opts.append(("✍️ Enter the config.json path and folder mappings myself", "manual"))
        fields = [{"kind": "note", "value": (f"Found {len(found)} Backrest container(s)." if found else
                                             f"No Backrest container found{': ' + err if err else ''}.")},
                  {"kind": "select", "id": "src", "label": "Import from:", "options": opts, "value": opts[0][1]}]

        def go(v: dict | None) -> None:
            if not v:
                return
            if v["src"] == "manual":
                self._br_manual()
                return
            c = found[int(v["src"])]
            cpath = c["env"].get("BACKREST_CONFIG", "/config/config.json")
            host_cfg = map_to_host(cpath, c["mounts"])
            if not host_cfg:
                self._show_text("Config not on a mapped folder", f"Backrest's config ({cpath}) isn't on a folder mapped "
                                "into the container, so it can't be read from here. Use the manual option with a "
                                "copy of config.json (docker cp).")
                return
            self._br_load(host_cfg, c["mounts"], c["env"], f"container {c['name']}", c)

        self.push_screen(FormModal("🔍 Backrest → restic", fields, "Next ›", "primary"), go)

    def _br_import_file(self) -> None:
        if not self.require_dep_ids(["restic", "sudo"], "Backrest migration") or not self._prime_sudo():
            return
        fields = [
            {"kind": "input", "id": "cfg", "label": "Where is Backrest's config.json? (in Docker it's in the folder "
                                                    "you mapped to /config)",
             "value": str(HOME) + "/", "placeholder": "/path/to/backrest/config/config.json"},
            {"kind": "note", "value": "[dim]If Backrest runs in Docker / Podman, its folder mappings are read from the "
                                      "container automatically; otherwise you'll be asked for them.[/dim]"},
        ]

        def validate(v: dict) -> str | None:
            f = os.path.expanduser(v["cfg"].strip())
            if os.path.isdir(f):
                f = os.path.join(f, "config.json")
            text, err = read_root_file(f)
            if err:
                return err
            _c, err = load_backrest_config(text)
            return err or None

        def go(v: dict | None) -> None:
            if not v:
                return
            f = os.path.expanduser(v["cfg"].strip())
            if os.path.isdir(f):
                f = os.path.join(f, "config.json")
            self.set_status("🔍 Looking for the matching Backrest container…")

            def work_() -> None:
                found, _err = find_backrest_containers()
                real = os.path.realpath(f)
                match = None
                for c in found:
                    for m in c["mounts"]:
                        h = os.path.realpath(m["host"])
                        if real == h or real.startswith(h.rstrip("/") + "/"):
                            match = c
                            break
                    if match:
                        break
                self.call_from_thread(self._br_file_mappings, f, match)

            self.run_worker(work_, thread=True, group="backrest")

        self.push_screen(FormModal("📥 Import from Backrest", fields, "Next ›", "primary", validate), go)

    def _br_file_mappings(self, cfg_path: str, container: dict | None) -> None:
        if container:
            self.set_status(f"Using the folder mappings of container {container['name']}.")
            self._br_load(cfg_path, container["mounts"], container["env"], f"container {container['name']}", container)
            return
        text, _e = read_root_file(cfg_path)
        cfg, _e = load_backrest_config(text)
        needed: list[str] = []
        for pl in cfg.get("plans", []):
            for x in pl.get("paths", []):
                x = ("/" + x.lstrip("./")) if not x.startswith("/") else x
                x = x.rstrip("/") or "/"
                if x not in needed:
                    needed.append(x)
        lines = "\n".join(f"/folder/on/this/computer:{x}" for x in needed)
        fields = [
            {"kind": "note", "value": "No running Backrest container matches that config, so tell me which folder on "
                                      "this computer each Backrest path came from — the same lines as the volumes in "
                                      "your docker-compose / docker run (host:container). Replace the left side of "
                                      "each line; one container path can be split into several lines (e.g. "
                                      "/immich/core and /immich/upload)."},
            {"kind": "checkbox", "id": "native", "value": False,
             "label": "Backrest ran directly on this computer (not in a container) — no mappings needed"},
            {"kind": "textarea", "id": "maps", "label": "Mappings (host:container):", "value": lines},
        ]

        def validate(v: dict) -> str | None:
            if v.get("native"):
                return None
            maps, err = parse_mappings(v["maps"])
            if err:
                return err
            for m in maps:
                if m["host"].startswith("/folder/on/this/computer"):
                    return f"Replace /folder/on/this/computer with the real folder for {m['container']}."
                if not os.path.isdir(m["host"]) and _run_quiet(["sudo", "-n", "test", "-d", m["host"]], timeout=10)[0] != 0:
                    return f"{m['host']} doesn't exist on this computer."
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            maps, _ = parse_mappings("" if v.get("native") else v["maps"])
            self._br_load(cfg_path, maps, {}, "config file", None)

        self.push_screen(FormModal("🗺 Where did Backrest's folders come from?", fields, "Next ›", "primary", validate),
                         go)

    def _br_manual(self) -> None:
        fields = [
            {"kind": "input", "id": "cfg", "label": "Path to Backrest's config.json:",
             "value": str(HOME / ".config/backrest/config.json")},
            {"kind": "textarea", "id": "maps", "value": "",
             "label": "Folder mappings, one per line as host:container (from docker-compose / docker run -v). "
                      "Leave empty if Backrest ran directly on this computer:"},
        ]

        def validate(v: dict) -> str | None:
            _m, err = parse_mappings(v["maps"])
            return err or None

        def go(v: dict | None) -> None:
            if not v:
                return
            mounts, _ = parse_mappings(v["maps"])
            self._br_load(os.path.expanduser(v["cfg"].strip()), mounts, {}, "manual", None)

        self.push_screen(FormModal("✍️ Backrest config & mappings", fields, "Next ›", "primary", validate), go)

    def _br_load(self, cfg_path: str, mounts: list[dict], cenv: dict, label: str, container: dict | None) -> None:
        text, err = read_root_file(cfg_path)
        if err:
            self._show_text("Can't read Backrest's config", err)
            return
        cfg, err = load_backrest_config(text)
        if err:
            self._show_text("Can't read Backrest's config", err)
            return
        plans = [pl for pl in (cfg.get("plans") or []) if isinstance(pl, dict)] if isinstance(cfg.get("plans"), list) else []
        if not plans:
            self._show_text("No plans", "Backrest's config has no backup plans (or none that can be read).")
            return
        if not isinstance(cfg.get("repos"), list):
            cfg["repos"] = []
        cfg["repos"] = [r for r in cfg["repos"] if isinstance(r, dict)]
        views, unreadable = [], []
        for pl in plans:
            try:          # (one odd plan never takes the app down: it's named and left out)
                views.append(backrest_plan_view(cfg, pl, mounts, cenv))
            except Exception as e:  # noqa: BLE001
                unreadable.append(f"{pl.get('id', '?')}: {type(e).__name__}")
        if unreadable:
            self.notify("These plans couldn't be read and are left out: " + "; ".join(unreadable)[:300],
                        severity="warning", timeout=20)
        if not views:
            return
        # (already here: a job of its own — or a plan merged into another job, which runs as one of its destinations)
        done = {j["plan_id"] for j in self._br_jobs()} | \
            {m.get("plan_id") for j in self._br_jobs() for m in j.get("merged_plans") or []}
        fields: list[dict] = [{"kind": "note", "value": f"From {label}: {cfg_path}"
                                                        + (f" · {len(mounts)} folder mapping(s)" if mounts else
                                                           " · no mappings (Backrest ran on this computer)")}]
        need_pw: dict[str, str] = {}
        for i, v in enumerate(views):
            ret = ", ".join(f"{k.replace('keep-', '')} {n}" for k, n in v["retention"].items()) or "keep all"
            maps = "; ".join(f"{m['snap']} ← {m['host']}" for m in v["maps"]) if v["maps"] else ", ".join(v["paths"])
            fields.append({"kind": "checkbox", "id": f"p{i}", "value": v["plan_id"] not in done and not any(
                "refused" in x for x in v["problems"]),
                "label": f"Plan '{v['plan_id']}'" + (" (already migrated)" if v["plan_id"] in done else "")
                         + f" — {v['uri']} · {maps} · {v['schedule_note']} · keep {ret}"})
            for pr in v["problems"]:
                fields.append({"kind": "note", "value": f"   [yellow]⚠️ {pr}[/yellow]"})
            if not v["password"] and not v["pass_file_host"] and v["repo_id"] not in need_pw:
                need_pw[v["repo_id"]] = v["uri"]
        for rid, uri in need_pw.items():
            fields.append({"kind": "input", "id": f"pw-{rid}", "password": True,
                           "label": f"Password for repository '{rid}' ({uri}):", "value": ""})
        af = alert_fields(self.state, None, "these plans")
        if any(vw.get("webhook") for vw in views):
            af[0]["options"].insert(0, ("Keep each plan's own Discord webhook from Backrest",
                                        "_own"))
            af[0]["value"] = "_own"
        fields += af + [
            {"kind": "checkbox", "id": "prune", "value": True,
             "label": "Prune once a week (Sunday) — frees space after retention, like Backrest's prune schedule"},
            {"kind": "checkbox", "id": "timers", "value": True, "label": "Turn the schedules on now"},
            {"kind": "checkbox", "id": "userconf", "value": True,
             "label": "Use this computer's rclone config (recommended) — Backrest's remotes are copied into yours, so "
                      "the Remotes page manages them; Backrest's file isn't changed"},
        ]
        if container:
            fields.append({"kind": "checkbox", "id": "stop", "value": False,
                           "label": f"Stop the Backrest container '{container['name']}' afterwards — otherwise "
                                    "turn these plans off in Backrest so they don't run twice"})

        def validate(v: dict) -> str | None:
            chosen = [views[i] for i in range(len(views)) if v.get(f"p{i}")]
            if not chosen:
                return "Tick at least one plan."
            for c in chosen:
                if any("refused" in x for x in c["problems"]):
                    return f"Plan '{c['plan_id']}' can't be migrated as is (see the warning)."
                if not c["password"] and not c["pass_file_host"] and not v.get(f"pw-{c['repo_id']}"):
                    return f"Enter the password for repository '{c['repo_id']}'."
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            chosen = [views[i] for i in range(len(views)) if v.get(f"p{i}")]
            for c in chosen:
                if not c["password"] and c["pass_file_host"]:
                    t, e = read_root_file(c["pass_file_host"])
                    c["password"] = t.strip()
                if not c["password"]:
                    c["password"] = v.get(f"pw-{c['repo_id']}", "")
            opts = {"alert": v.get("alert", ""), "alert_extras": bool(v.get("alert_extras", True)), "prune": v.get("prune", True),
                    "timers": v.get("timers", True), "stop": v.get("stop", False),
                    "userconf": v.get("userconf", True)}
            self.set_status(f"🔐 Checking {len(chosen)} repositor{'y' if len(chosen) == 1 else 'ies'} as root…")

            def probe() -> None:
                results = [(c, br_probe(c, c["password"])) for c in chosen]
                self.call_from_thread(self._br_confirm, results, opts, container)

            self.run_worker(probe, thread=True, group="backrest")

        self.push_screen(FormModal("📋 Backrest plans to migrate", fields, "Check Repositories ›", "primary", validate),
                         go)

    def _br_confirm(self, results: list, opts: dict, container: dict | None) -> None:
        lines, ok_plans = [], []
        for view, res in results:
            if res.get("error"):
                lines.append(f"❌ {view['plan_id']}: {res['error']}")
                continue
            snap = res.get("snap")
            if snap:
                host, tags, paths = snap.get("hostname", ""), list(snap.get("tags") or []), snap.get("paths") or []
                # (this installation's tag, always — snapshots of an older Backrest have none: without it, retention
                # would pick by plan and host alone, and another computer's Backrest of the same name shares both)
                if view.get("instance") and not any(str(t).startswith("created-by:") for t in tags):
                    tags.append(f"created-by:{view['instance']}")
                same = sorted(p.rstrip("/") for p in paths) == sorted(view["paths"])
                lines.append(f"✅ {view['plan_id']}: {res['count']} Backrest snapshot(s); continues from "
                             f"{snap.get('short_id', '')} ({snap.get('time', '')[:16].replace('T', ' ')}), host "
                             f"'{host}', tags {', '.join(tags)}")
                if not same:
                    lines.append(f"   ⚠️ Its paths ({', '.join(paths)}) differ from the plan's "
                                 f"({', '.join(view['paths'])}) — the first run reads everything once (still no "
                                 "re-upload).")
            else:
                host = view["instance"] or socket.gethostname()
                tags = [f"plan:{view['plan_id']}"] + ([f"created-by:{view['instance']}"] if view["instance"] else [])
                lines.append(f"🆕 {view['plan_id']}: the repository works but has no snapshots of this plan yet — "
                             f"the first backup is a full one (host '{host}').")
            ok_plans.append((view, host, tags))
        if not ok_plans:
            self._show_text("Nothing can be migrated", "\n".join(lines))
            return
        lines += ["", "Each plan becomes a root backup job (systemd service + timer). Empty mount-point folders are "
                      "created for the container paths."]

        def go(v: dict | None) -> None:
            if v is None or not self._prime_sudo():
                return
            notes = []
            names = {j["name"] for j in self._br_jobs()}
            for view, host, tags in ok_plans:
                name = sanitize_slug(view["plan_id"]) or "plan"
                # (the same plan and repository: by address — or by Backrest's repository id, since a remote renamed
                # when your rclone setup was adopted ("NAME-backrest") no longer matches by address)
                same = (lambda d: d.get("plan_id") == view["plan_id"] and (
                    repo_key(d.get("uri", "")) == repo_key(view["uri"]) or
                    bool(d.get("repo_id")) and d.get("repo_id") == view.get("repo_id")))
                # (merged into another job: it already runs there as one of its destinations — importing it again
                # would back it up twice, with two timers fighting over one repository)
                host_job = next((j for j in self._br_jobs() for m in j.get("merged_plans") or [] if same(m)), None)
                if host_job:
                    notes.append(f"↪ {view['plan_id']}: already runs as part of '{host_job['name']}' (merged) — not "
                                 "imported again. To change it, split it off there first.")
                    continue
                old = next((j for j in self._br_jobs() if same(j)), None)
                if old:
                    name = old["name"]
                else:
                    base, i = name, 2
                    while name in names:
                        name, i = f"{base}-{i}", i + 1
                names.add(name)
                job = {k: view[k] for k in ("plan_id", "repo_id", "uri", "env", "rclone_conf", "paths", "maps",
                                            "excludes", "iexcludes", "flags", "repo_flags", "schedule", "retention",
                                            "max_unused", "check")}
                alert = opts["alert"]
                if alert == "_own":
                    own = view.get("webhook", "")
                    alert = next((c for c in discord_channels(self.state) if channel_url(c) == own), "") if own else ""
                    if own and not alert:
                        alert = save_channel(self.state, f"backrest-{view['plan_id']}", own)
                job.update({"name": name, "host": host, "tags": tags, "alert": alert,
                            "alert_extras": opts["alert_extras"],
                            "prune_weekly": opts["prune"], "timer_enabled": opts["timers"]})
                if old:
                    # (imported again: only where the plan's data lives and how to reach it is refreshed — everything
                    # you decide here stays: schedule (a merged one too), retention, timer on/off, alerts, excludes,
                    # check, tags, merged destinations, real folders, pre-backup steps, drill, limits, 📸. A re-import
                    # must never thin more history or stop a running timer.)
                    fresh = {k: job[k] for k in ("uri", "repo_id", "env", "rclone_conf", "paths", "maps", "repo_flags")
                             if k in job}
                    differs = [w for k, w in (("schedule", "schedule"), ("retention", "retention"),
                                              ("excludes", "excludes")) if job.get(k) != old.get(k)]
                    job = {**old, **fresh}
                    if differs:
                        notes.append(f"ℹ️ {view['plan_id']}: Backrest's {', '.join(differs)} differ from this job's — "
                                     "kept yours (change them on the plan here if you want Backrest's).")
                conf_note = ""
                prev = json.loads(json.dumps(job))
                adopted = False
                if opts.get("userconf", True) and job.get("rclone_conf") and not _uses_own_rclone_conf(job):
                    cok, cmsg = br_adopt_user_conf(job)
                    adopted = cok and _uses_own_rclone_conf(job)
                    conf_note = f" rclone: {cmsg}." if cok else f" ⚠️ kept Backrest's rclone config ({cmsg})."
                ok, msg = install_br_job(job, view["password"])
                if ok and adopted:
                    tok, tmsg = br_test_repo(job)
                    if tok:
                        conf_note += f" 🧪 {tmsg}."
                    else:
                        job.clear()
                        job.update(prev)
                        ok, msg = install_br_job(job, view["password"])
                        conf_note = (f" ⚠️ your rclone config failed the test, so it uses Backrest's ({tmsg.splitlines()[0]}).")
                msg += conf_note
                if ok and old:            # (replaced only once the new one is in place: a failed install keeps it)
                    self.state["backrest_jobs"] = [job if j is old else j for j in self._br_jobs()]
                elif old:
                    # (root's files may already be the new ones: put the old job's back, so what runs is what's shown)
                    rok, rmsg = install_br_job(old, None)
                    msg += (" The job's previous setup was put back." if rok else
                            f" ⚠️ Putting its previous setup back failed too ({rmsg}) — open it and save it again.")
                elif ok:
                    self._br_jobs().append(job)
                    if job["check"].get("enabled"):
                        cok, cmsg, _sc = install_check("backrest", job, self.state)
                        msg += f" Repository checks: {cmsg}"
                notes.append(("✅ " if ok else "❌ ") + f"{view['plan_id']}: {msg}")
            save_state(self.state)
            if opts.get("stop") and container:
                rc, out = _run_quiet(container["cli"] + ["stop", container["id"]], timeout=120)
                notes.append(f"Stopped container {container['name']}." if rc == 0 else f"⚠️ Couldn't stop it: {out[-200:]}")
            else:
                notes.append("Remember to turn these plans off in Backrest (or stop its container).")
            notes.append("The plans are now listed on Restic: Backups & Schedules (marked ⟵ Backrest).")
            self.refresh_backrest_page()
            self._show_text("Backrest → restic", "\n".join(notes))

        self.push_screen(FormModal("✅ Ready to migrate", [{"kind": "text", "value": "\n".join(lines)}],
                                   f"Create {len(ok_plans)} Job(s)", "success"), go)

