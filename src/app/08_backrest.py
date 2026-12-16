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
                yield Button("🔄 Convert to a Normal Job…", id="btn-br-convert")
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
        states = unit_states([f"restic-backup-{j['name']}.{x}" for j in self.state.get("restic_jobs", []) for x in ("timer", "service")])
        roots = unit_states([f"{br_unit_base(j)}.timer" for j in self.state.get("backrest_jobs", []) if j.get("schedule")], user=False)
        for rj in self.state.get("restic_jobs", []):
            if f"restic:{rj['name']}" in live:
                out.append(live[f"restic:{rj['name']}"])
                continue
            tstat = get_restic_timer_status(rj["name"], states)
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
                out.append("● active (root)" if (roots[u].get("ActiveState") == "active" if (u := f"{br_unit_base(j)}.timer") in roots else
                                                 run_systemctl_system_active(u)) else "○ off (root)")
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
                _no_login(rj["repo"]) + (f"  (+{n_repos - 1} more)" if n_repos > 1 else ""),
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
                        _no_login(j["uri"]) + (f"  (+{nd - 1} more)" if nd > 1 else ""),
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
            # (only its own: "media" showed the newest run of "media-photos")
            base = br_unit_base(job)
            logs = sorted(p for p in BR_LOG_DIR.glob(f"{base}-*.log") if job_log_name_ok(base, p.name))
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
            t.add_row(j["plan_id"], _no_login(j["uri"]), maps[:80] + ("…" if len(maps) > 80 else ""),
                      j.get("schedule") or "manual", ret, f"{j['host']} · {', '.join(j['tags'])}"[:50], timer, last)
        if not self._br_jobs():
            t.add_row("No migrated plans yet", "Press 🔍 Find Backrest & Import…", "", "", "", "", "", "")

    def _br_selected(self) -> dict | None:
        return self._table_row("br-table", self._br_jobs())
