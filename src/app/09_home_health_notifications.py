    # ----- backup health on the home page -----
    def _home_health_refresh(self) -> None:
        def work_() -> None:
            try:
                rows = backup_health(self.state)
            except Exception:
                rows = []
            try:
                rec, _rd = recovery_scorecard(self.state)
                self.rec_home = (sum(r["grade"] == "✅" for r in rec), sum(r["grade"] == "🟡" for r in rec),
                                 sum(r["grade"] == "🔴" for r in rec))
            except Exception:
                self.rec_home = None
            self.call_from_thread(self._home_health_render, rows)
            syncs = []
            for j in self.state.get("syncs", []):
                try:
                    status, last = sync_job_status(j), sync_last_run(j)
                except Exception:
                    status, last = "?", "—"
                syncs.append((j, status, last))
            self.call_from_thread(self._home_syncs_render, syncs)

        self.run_worker(work_, thread=True, group="home-health", exclusive=True)

    def _home_health_render(self, rows: list[dict]) -> None:
        try:
            t = self.query_one("#home-health", DataTable)
            lbl = self.query_one("#home-health-label", Label)
        except Exception:
            return
        t.clear()
        self.home_rows = rows      # (a click on one: 🩺 why it has its mark)
        nbad = 0
        nok = 0
        for r in rows:
            flag = health_flag(r)
            nbad += flag in ("❌", "⚠️")
            nok += flag == "✅"
            last_run = ("—" if r["last_time"] is None else
                        ("partly " if r["last_ok"] and r.get("warned") else "ok " if r["last_ok"] else
                         "FAILED " if r["last_ok"] is False else "") +
                        time.strftime("%m-%d %H:%M", time.localtime(r["last_time"])))
            size = (human_size(r["size"]) + (f" ({r['growth']})" if r["growth"] else "")) if r["size"] else "—"
            t.add_row(flag, r["name"], r["kind"], "just created — first run to come" if r.get("new") else
                      fmt_age(r["age"]) + (" — overdue" if r["stale"] else ""), last_run,
                      home_check_cell(r), size)
        t.display = bool(rows)
        rec = getattr(self, "rec_home", None)
        # (one plain story: "all fine" only when nothing is red anywhere — the jobs ran fine is a different thing
        # from "you're protected", which the scorecard says)
        red = rec[2] if rec else 0
        if not rows:
            head = "📋 Backups — none yet: 🚀 Set Up a Backup (below)"
        elif nbad:
            head = f"📋 Backups — {len(rows)} job(s), [bold]{nbad} need attention[/bold]"
        elif nok == len(rows):
            head = f"📋 Backups — {len(rows)} job(s) ran fine"
        else:      # (jobs not run yet, or switched off: never "ran fine")
            head = f"📋 Backups — {len(rows)} job(s): {nok} ran fine, {len(rows) - nok} not run yet or switched off"
        if red:
            head += f"   ·   🔴 {red} thing(s) not protected yet — 🛟 Am I Protected? (below)"
        elif rec and rec[1]:
            head += f"   ·   🟡 {rec[1]} could be safer — 🛟 Am I Protected? (below)"
        elif rows and not nbad and nok == len(rows) and rec and any(rec):
            head += "   ·   🛟 protected"
        lbl.update(head)

    def _home_health_why(self, r: dict) -> None:
        """Why this backup has its mark, in plain words: ❌ fix it, ⚠️ have a look, 💡 could be safer (fine if you chose it: 🔕 don't
        remind me), ✅ fine. Opened by a click on its row on the home page."""
        self.set_status(f"🩺 Looking at {r['name']}…")

        def work_() -> None:
            try:
                card, _rd = recovery_scorecard(self.state)
            except Exception as e:  # noqa: BLE001
                debug_swallowed("home why: scorecard")
                card = []
                self.call_from_thread(self.set_status, f"⚠️ The folders' copies couldn't be looked at: {e}")
            try:
                late = sync_overdue({**self.state, "syncs": []})
            except Exception:  # noqa: BLE001
                debug_swallowed("home why: overdue")
                late = []
            self.call_from_thread(self._home_health_why_show, r, health_reasons(r, card, late))
        self.run_worker(work_, thread=True, group="home-why", exclusive=True)

    def _home_health_why_show(self, r: dict, reasons: list[dict]) -> None:
        j, kind = r["job"], r["kind_raw"]
        heads = {"bad": "Fix this:", "look": "Have a look:", "tip": "Could be safer (fine if you chose it):", "info": "", "ok": ""}
        lines = [f"{health_flag(r)} {r['name']} ({r['kind']})"]
        for level in ("bad", "look", "info", "ok", "tip"):
            mine = [x for x in reasons if x["level"] == level and not x["silenced"]]
            if mine:
                lines += [""] + ([heads[level]] if heads[level] else []) + [f"  {x['text']}" for x in mine]
        hushed = [x for x in reasons if x["silenced"]]
        if hushed:
            lines += ["", "🔕 Not reminded (you chose that):"] + [f"  {QUIET_KINDS[x['key']]}" for x in hushed]
        if not any(x["level"] in ("bad", "look", "tip") and not x["silenced"] for x in reasons):
            lines += ["", "Nothing here needs you."]
        items = []
        if any(x["key"] == "drill" and not x["silenced"] for x in reasons):
            items.append(("🧪 Set up a restore drill…", lambda: self._drill_dialog(kind, j)))
        if any(x["key"] == "check" and not x["silenced"] for x in reasons):
            items.append(("🔍 Set up a repository check…", lambda: self._check_dialog(kind, j)))

        def hush(key: str, on: bool) -> None:
            q = [k for k in j.get("quiet") or [] if k != key] + ([key] if on else [])
            if q:
                j["quiet"] = q
            else:
                j.pop("quiet", None)
            save_state(self.state)
            self.set_status(f"🔕 {r['name']}: no more reminders about {QUIET_KINDS[key]}." if on else
                            f"🔔 {r['name']}: reminders about {QUIET_KINDS[key]} are back.")
            self._home_health_refresh()
            self._home_health_why(r)
        seen = set()
        for x in reasons:
            if x["key"] and x["key"] not in seen:
                seen.add(x["key"])
                items.append((f"🔔 Remind me again: {QUIET_KINDS[x['key']]}" if x["silenced"] else
                              f"🔕 Don't remind me: {QUIET_KINDS[x['key']]}",
                              lambda k=x["key"], on=not x["silenced"]: hush(k, on)))
        items.append(("🛟 Am I Protected? (every folder)", lambda: self._switch_to_view("view-recovery")))
        self.set_status("")
        import textwrap
        # (your own names and folders shown as they are: a "[" in one is no markup; long lines wrapped to a readable width)
        self._menu_fns("\n".join(shown_exactly(w) for ln in lines for w in (textwrap.wrap(ln, 88, subsequent_indent="    ") or [""])), items)

    def _home_syncs_render(self, syncs: list) -> None:
        try:
            t = self.query_one("#home-syncs", DataTable)
            lbl = self.query_one("#home-syncs-label", Label)
        except Exception:
            return
        t.clear()
        nbad = 0
        for j, status, last in syncs:
            trig = j.get("trigger", "manual")
            if last.startswith(("❌", "🛑")) or (trig != "manual" and status.startswith("○")):
                flag = "❌"                       # last run failed / was skipped, or its service / timer isn't set up
            elif last.startswith("⏳"):
                flag = "⚡"
            elif last.startswith("✅"):
                flag = "✅"
            else:
                flag = "○"                        # never run
            nbad += flag == "❌"
            mode = {"bisync": "↔ Two-way", "copy": "⇢ Copy"}.get(j.get("mode"), "→ One-way")
            runs = SYNC_TRIGGER_SHORT.get(j.get("trigger", "manual"), "▶️ Manual")
            t.add_row(flag, j.get("label") or j["id"], mode, j["source"], j["dest"], runs, status, last)
        t.display = bool(syncs)
        lbl.update(f"🔁 Sync jobs — {len(syncs)}" + (f", [bold]{nbad} need attention[/bold]" if nbad else ", all fine")
                   if syncs else "🔁 Sync jobs — none yet")

    def _measure_sizes(self, kinds: tuple[str, ...] | None = None) -> None:
        jobs = [("restic", j) for j in self.state.get("restic_jobs", [])] + \
            [(j.get("engine", "borg"), j) for j in self.state.get("backup_jobs", [])] + \
            [("backrest", j) for j in self.state.get("backrest_jobs", [])]
        if kinds:
            jobs = [(k, j) for k, j in jobs if k in kinds]
        if not jobs:
            self.set_status("No backup jobs yet.")
            return
        if any(k == "backrest" for k, _ in jobs) and not self._prime_sudo():
            return
        self.set_status(f"📏 Measuring {len(jobs)} repositor{'y' if len(jobs) == 1 else 'ies'} (can take a few minutes)…")

        def work_() -> None:
            done = 0
            for n, (kind, j) in enumerate(jobs, 1):
                self.call_from_thread(self.set_status, f"📏 [{n}/{len(jobs)}] {j.get('plan_id') or j['name']}…")
                size = measure_repo_size(kind, j)
                if size is not None:
                    record_repo_size(self.state, f"{kind}:{j['name']}", size)
                    done += 1
            self.call_from_thread(save_state, self.state)
            self.call_from_thread(self.set_status, f"📏 Measured {done} of {len(jobs)} repositories.")
            self.call_from_thread(self._home_health_refresh)
            self._restic_health_at = self._engine_health_at = 0.0   # the pages' Size column refreshes too

        self.run_worker(work_, thread=True, group="sizes", exclusive=True)

    # ----- notifications page -----
    def _notify_show(self) -> None:
        cfg, sec = notify_cfg(self.state), notify_secrets()
        chans = discord_channels(self.state)
        dflt = default_channel(self.state)
        lines = [
            "Discord webhooks:     " + (", ".join(("⭐ " if c == dflt else "") + c for c in chans) if chans else
                                        "— (add one with 💬 Discord Webhooks)")
            + f" — sends: {', '.join(cfg['discord_levels']) or 'nothing'}",
            f"Desktop notification: {'on' if cfg.get('desktop') else '—'}",
            f"ntfy:                 {cfg['ntfy_url'] or '—'}" + (" (token set)" if sec.get("ntfy_token") else ""),
            f"Gotify:               {cfg['gotify_url'] or '—'}" + (" (token set)" if sec.get("gotify_token") else ""),
            f"Email:                {cfg['email_to'] or '—'}" + (f" via {cfg['smtp_host']}:{cfg['smtp_port']}" if cfg['smtp_host'] else ""),
            f"Apprise:              {len(sec.get('apprise_urls', '').split())} service(s)" + (
                "" if not sec.get("apprise_urls") or shutil.which("apprise") else " — ⚠️ apprise isn't installed"),
            f"Webhook (n8n…):       {'set' if sec.get('webhook_url') else '—'}",
            f"Prometheus metrics:   {(cfg.get('prom_path') or PROM_FILE) if cfg.get('prometheus') else 'off'}",
            "",
            f"Successful backups:   {'notify' if cfg['on_success'] else 'only failures are sent'} (ntfy / Gotify / email)",
            f"Overdue alerts:       {'on — daily at 09:07' if cfg['stale_alerts'] else 'off'} (allowed slack: {cfg['stale_days']} day(s))",
            f"Weekly summary:       {'on — ' + cfg['digest_day'] if cfg['digest'] else 'off'}",
            "",
            "Who alerts where (📋 Who Alerts Where to change it):",
        ] + [f"  {label + ':':16}{(j.get('label') or j.get('name') or j.get('id') or label)[:30]:32}"
             f"{alert_choice_label(self.state, j)}" for _k, label, j in alert_targets(self.state)] + [""]
        try:
            text, _n = health_report(self.state)
            lines += ["Current summary:", text]
        except Exception:
            pass
        try:
            self.query_one("#notify-info", TextArea).text = "\n".join(lines)
        except Exception:
            pass

    def _checkin_config(self) -> None:
        c = checkin_cfg()
        fields = [
            {"kind": "note", "value": (
                "Alerts can't come from a computer that's off, broken or stolen. A [bold]check-in[/bold] service "
                "turns that around: every backup reports in when it finishes, and the service warns you (email, "
                "phone, Discord…) when one [italic]doesn't[/italic] report in on time.\n"
                "• [bold]Healthchecks.io[/bold] (free tier, or self-hosted): paste your project's [bold]ping key[/bold] "
                "(Settings › API Access › Ping key). A check is created automatically for every job and for this "
                "computer — then set each one's period / grace on their site.\n"
                "• [bold]Uptime Kuma or any URL[/bold]: one push URL; {job} in it is replaced by the job's name.")},
            {"kind": "select", "id": "kind", "label": "Service:", "value": c["kind"],
             "options": [("Off", "off"), ("Healthchecks.io (or self-hosted Healthchecks)", "hc"),
                         ("Uptime Kuma push URL / any URL", "url")]},
            {"kind": "input", "id": "base", "label": "Healthchecks address:", "value": c["base"]},
            {"kind": "input", "id": "key", "label": "Healthchecks ping key:", "value": c["key"], "password": True},
            {"kind": "input", "id": "url_ok", "label": "URL to call when a job succeeds:", "value": c["url_ok"],
             "placeholder": "https://kuma.example/api/push/AbCd?status=up&msg={job}"},
            {"kind": "input", "id": "url_fail", "label": "URL to call when a job fails (optional):",
             "value": c["url_fail"], "placeholder": "https://kuma.example/api/push/AbCd?status=down&msg={job}"},
            {"kind": "checkbox", "id": "heartbeat", "value": c["heartbeat"],
             "label": "Also send a heartbeat for this computer (so you hear when it's off or offline)"},
            {"kind": "input", "id": "minutes", "label": "Heartbeat every (minutes):", "value": str(c["minutes"])},
            {"kind": "note", "value": "[dim]Restic, Borg, Kopia and tar jobs report in right away; sync jobs and "
                                      "Backrest plans after 🔄 Apply (offered after Save). Nothing but the job's name "
                                      "and this computer's name is sent.[/dim]"},
        ]

        def validate(v: dict) -> str | None:
            if v["kind"] == "hc":
                if not re.match(r"^https?://\S+$", v["base"].strip()):
                    return "The Healthchecks address should look like https://hc-ping.com"
                if not re.match(r"^[A-Za-z0-9_-]{8,}$", v["key"].strip()):
                    return "Paste the project's ping key (letters, digits, - and _) — not a check's URL."
            if v["kind"] == "url":
                for k in ("url_ok", "url_fail"):
                    if v[k].strip() and not re.match(r"^https?://\S+$", v[k].strip()):
                        return "URLs start with https:// (or http://)."
                if not v["url_ok"].strip():
                    return "Give at least the URL to call on success."
            if not v["minutes"].strip().isdecimal() or not 1 <= int(v["minutes"]) <= 1440:
                return "Heartbeat: 1 to 1440 minutes."
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            new = {"kind": v["kind"], "base": v["base"].strip().rstrip("/") or "https://hc-ping.com",
                   "key": v["key"].strip(), "url_ok": v["url_ok"].strip(), "url_fail": v["url_fail"].strip(),
                   "heartbeat": bool(v["heartbeat"]), "minutes": int(v["minutes"])}
            sec = notify_secrets()
            sec["checkin"] = new
            if not self._saved_to_disk("📡 Check-ins", lambda: save_notify_secrets(sec)):
                return
            ok, msg = checkin_install(new)
            if new["kind"] != "off":
                install_job_script_copy()
            log_activity("Notifications", f"Check-ins: {dict(off='off', hc='Healthchecks', url='own URL')[new['kind']]}"
                         + (f", heartbeat every {new['minutes']} min" if new["kind"] != "off" and new["heartbeat"] else ""))
            if not ok or new["kind"] == "off":
                self._result("📡 Check-ins", ok, msg)
                return

            def test() -> None:
                def work_() -> None:
                    ok_t = checkin_send("ok", "backupmanager", "test", test=True)
                    self.call_from_thread(self._result, "🧪 Test check-in", ok_t, (
                        "The service took it, as '" + checkin_slug(socket.gethostname().split(".")[0], "backupmanager", "test") + "'.") if ok_t else
                        "The service didn't take it, so no job's check-in would arrive either. Check the " +
                        ("address and the ping key" if new["kind"] == "hc" else "address") + " (📡 Check-ins), and that this computer is online.")
                self.set_status("📡 Sending a test check-in…")
                self.run_worker(work_, thread=True, group="notify")
            self._menu_fns(f"📡 {msg}", [
                ("🔄 Update sync jobs and Backrest plans so they report in too", self._checkin_apply),
                ("🧪 Send a test check-in now", test),
                ("✅ Done", lambda: None)])
        self.push_screen(FormModal("📡 Check-ins (dead-man's switch)", fields, "Save", "primary", validate), go)

    def _checkin_apply(self) -> None:
        notes = []
        for j in self.state.get("syncs", []):
            try:
                ok, m = apply_sync_job(self.state, j)
            except Exception as e:  # noqa: BLE001
                ok, m = False, str(e)
            if not ok:
                notes.append(f"⚠️ sync {j.get('label') or j['id']}: {m}")
        n_sync = len(self.state.get("syncs", [])) - len(notes)
        n_br = 0
        if self.state.get("backrest_jobs") and not self._prime_sudo():
            notes.append("⚠️ The Backrest plans weren't updated: that needs your sudo password. They don't report in yet.")
        elif self.state.get("backrest_jobs"):
            for bj in self.state.get("backrest_jobs", []):    # (written again by today's generator)
                ok_br, m_br = install_br_job(bj, None)
                n_br += ok_br
                if not ok_br:
                    notes.append(f"⚠️ Backrest plan {bj.get('plan_id') or bj.get('name')}: {m_br}")
            save_state(self.state)      # (where its linked folders lead, noted as its script is written)
        self._result("📡 Check-ins", not notes,
                     f"Updated {n_sync} sync job(s) and {n_br} Backrest plan(s)." +
                     ("\n" + "\n".join(notes) if notes else ""))

    def _notify_advanced(self, adv: dict) -> None:
        """⚙️ Advanced…, from Notifications › Configure: the recommended choices are already set; each other one with what it
        costs. Kept with the form: nothing is saved until you save that."""
        def keep(v: dict | None) -> None:
            if v:
                adv.update(warn_repeat=v["warn_repeat"], off_overdue=v["off_overdue"] == "yes", space_repeat=v["space_repeat"])
                self.set_status("⚙️ Advanced: changed here — saved with the form.")
        self.push_screen(FormModal("⚙️ Advanced — how often you're told", [
            {"kind": "select", "id": "warn_repeat", "label": "A warning that keeps coming back (a sync's drive isn't plugged in, "
             "old snapshots can't be removed…):", "options": WARN_REPEATS,
             "value": adv.get("warn_repeat") if adv.get("warn_repeat") in {v for _l, v in WARN_REPEATS} else "daily"},
            {"kind": "note", "value": "[dim]At every run: an hourly job can send 24 a day. Once: you could forget that it's still "
                                      "there. Failures aren't warnings: each job has its own 'When it keeps failing'.[/dim]"},
            {"kind": "select", "id": "off_overdue", "label": "A job whose alerts are 'Off' stops running altogether:",
             "options": [("Tell me all the same (recommended)", "yes"), ("Say nothing at all", "no")],
             "value": "yes" if adv.get("off_overdue", True) else "no"},
            {"kind": "note", "value": "[dim]Nothing at all: if its timer or script goes, nobody tells you that it isn't backed up "
                                      "any more.[/dim]"},
            {"kind": "select", "id": "space_repeat", "label": "A disk that's nearly full, or fills up soon:",
             "options": SPACE_REPEATS, "value": "daily" if adv.get("space_repeat") == "daily" else "worse"},
        ], "Keep These", "primary"), keep)

    def _notify_config(self) -> None:
        cfg, sec = notify_cfg(self.state), notify_secrets()
        adv = {x: cfg.get(x) for x in ("warn_repeat", "off_overdue", "space_repeat")}
        days = [("Monday", "Mon"), ("Tuesday", "Tue"), ("Wednesday", "Wed"), ("Thursday", "Thu"), ("Friday", "Fri"),
                ("Saturday", "Sat"), ("Sunday", "Sun")]
        fields = [
            {"kind": "checkbox", "id": "desktop", "value": bool(cfg.get("desktop")),
             "label": "🖥 Desktop notification on this computer — nothing to set up (shows while you're logged in)"
                      + ("" if shutil.which("notify-send") else " — ⚠️ needs notify-send: install libnotify-bin "
                         "(Debian/Ubuntu) or libnotify")},
            {"kind": "note", "value": "[bold]ntfy[/bold] — e.g. https://ntfy.sh/my-secret-topic (pick a hard-to-guess "
                                      "topic), or your own server."},
            {"kind": "input", "id": "ntfy_url", "label": "ntfy topic URL:", "value": cfg["ntfy_url"]},
            {"kind": "input", "id": "ntfy_token", "label": "ntfy access token (optional; blank = keep):", "value": "",
             "password": True},
            {"kind": "note", "value": "[bold]Apprise[/bold] — one URL per service, separated by spaces: Telegram, "
                                      "Pushover, Slack, Matrix, Signal, Teams… (100+; see the Apprise wiki for the "
                                      "URL of each). Needs the apprise program."},
            {"kind": "input", "id": "apprise_urls", "label": "Apprise URLs (blank = keep; 'off' = remove):",
             "value": "", "password": True},
            {"kind": "note", "value": "[bold]Webhook[/bold] — n8n, Home Assistant, Node-RED, Zapier, Make…: every "
                                      "alert is sent as JSON (title, text, ok, source, host, time) to this address."},
            {"kind": "input", "id": "webhook_url", "label": "Webhook URL (blank = keep; 'off' = remove):", "value": "",
             "password": True},
            {"kind": "checkbox", "id": "prometheus", "value": bool(cfg.get("prometheus")),
             "label": "📈 Write Prometheus metrics (for node_exporter's textfile collector) after every backup"},
            {"kind": "input", "id": "prom_path", "label": "   metrics file:", "value": cfg.get("prom_path") or str(PROM_FILE)},
            {"kind": "note", "value": "[bold]Gotify[/bold]"},
            {"kind": "input", "id": "gotify_url", "label": "Gotify server URL:", "value": cfg["gotify_url"]},
            {"kind": "input", "id": "gotify_token", "label": "Gotify app token (blank = keep):", "value": "",
             "password": True},
            {"kind": "note", "value": "[bold]Email[/bold]"},
            {"kind": "input", "id": "email_to", "label": "Send to:", "value": cfg["email_to"]},
            {"kind": "input", "id": "email_from", "label": "From (blank = the SMTP user):", "value": cfg["email_from"]},
            {"kind": "input", "id": "smtp_host", "label": "SMTP server:", "value": cfg["smtp_host"]},
            {"kind": "input", "id": "smtp_port", "label": "SMTP port:", "value": str(cfg["smtp_port"])},
            {"kind": "select", "id": "smtp_security", "label": "Security:", "value": cfg["smtp_security"],
             "options": [("STARTTLS (port 587)", "starttls"), ("SSL/TLS (port 465)", "ssl"), ("None", "none")]},
            {"kind": "checkbox", "id": "smtp_verify", "value": cfg.get("smtp_verify", True) is not False,
             "label": "Check the mail server's certificate (untick only for a self-signed one you trust — Proton Mail "
                      "Bridge, a home mail relay: without the check, anyone in between could read your password)"},
            {"kind": "input", "id": "smtp_user", "label": "SMTP user:", "value": cfg["smtp_user"]},
            {"kind": "input", "id": "smtp_pass", "label": "SMTP password (blank = keep):", "value": "", "password": True},
            {"kind": "note", "value": "[bold]Discord[/bold] — webhooks are added on 💬 Discord Webhooks; every job uses the "
                                      "universal one unless it's switched off or given its own (📋 Who Alerts Where)."},
            {"kind": "select", "id": "default_channel", "label": "Universal webhook (every job that has no webhook of its own, "
                                                                 "health checks, disk checks, tests):",
             "value": default_channel(self.state),
             "options": [("None — only jobs given their own webhook send to Discord", "")]
             + [(c, c) for c in discord_channels(self.state)]},
            {"kind": "note", "value": "[dim]Every alert says which system sent it: on Discord the sender reads "
                                      "'backupmanager · Restic backup' (or Sync job, Backrest plan, OS error alerts…) "
                                      "with the job and computer above the message; email / ntfy / Gotify put "
                                      "[system] in front of the subject.[/dim]"},
            {"kind": "note", "value": "Which messages the backup scripts send to Discord:"},
            {"kind": "checkbox", "id": "dl_error", "value": "error" in cfg["discord_levels"],
             "label": "❌ Failures (backup failed, repository unreachable…)"},
            {"kind": "checkbox", "id": "dl_warning", "value": "warning" in cfg["discord_levels"],
             "label": "⚠️ Warnings (finished with unreadable files, pre-backup step or prune failed, .sync marker abort)"},
            {"kind": "checkbox", "id": "dl_success", "value": "success" in cfg["discord_levels"],
             "label": "✅ Successes (every completed backup, with a short summary)"},
            {"kind": "note", "value": "[bold]What to send[/bold] (ntfy / Gotify / email)"},
            {"kind": "checkbox", "id": "on_success", "value": cfg["on_success"],
             "label": "Also tell me about successful backups (to ntfy / Gotify / email)"},
            {"kind": "checkbox", "id": "stale_alerts", "value": cfg["stale_alerts"],
             "label": "Overdue-backup alerts — once a day, report scheduled jobs that haven't succeeded in time"},
            {"kind": "input", "id": "stale_days", "label": "Extra days allowed before a daily job counts as overdue:",
             "value": str(cfg["stale_days"])},
            {"kind": "checkbox", "id": "anomaly_alerts", "value": bool(cfg.get("anomaly_alerts", True)),
             "label": "🧐 Unusual-backup alerts — far more changed files or data than usual, or far fewer files "
                      "(a ransomware or missing-drive hint)"},
            {"kind": "input", "id": "anomaly_factor", "label": "   'Far more' means at least this many times the usual:",
             "value": str(cfg.get("anomaly_factor", 5))},
            {"kind": "checkbox", "id": "digest", "value": cfg["digest"], "label": "Weekly summary of all jobs"},
            {"kind": "select", "id": "digest_day", "label": "Summary day:", "value": cfg["digest_day"], "options": days},
            {"kind": "checkbox", "id": "monthly", "value": bool(cfg.get("monthly")),
             "label": "Monthly report on the 1st (runs, failures, sizes, drills per job)"},
            {"kind": "note", "value": "[dim]How often a warning repeats, what 'Off' means for a job, and when a disk that's getting "
                                      "full is said: ⚙️ Advanced… at the bottom.[/dim]"},
            {"kind": "button", "id": "adv", "label": "⚙️ Advanced…", "footer": True,
             "on_press": lambda m: self._notify_advanced(adv)},
        ]

        def validate(v: dict) -> str | None:
            wu = v.get("webhook_url", "").strip()
            if wu and wu.lower() != "off" and not wu.startswith(("https://", "http://")):
                return "The webhook URL must start with https:// or http://"
            for k in ("ntfy_url", "gotify_url"):
                if v[k].strip() and not v[k].strip().startswith(("https://", "http://")):
                    return f"{k.split('_')[0]} URL must start with https:// or http://"
            if not v["smtp_port"].strip().isdecimal() or not v["stale_days"].strip().isdecimal():
                return "Port and days must be numbers."
            if not re.match(r"^\d+(\.\d+)?$", v.get("anomaly_factor", "5").strip()) or float(v["anomaly_factor"]) < 2:
                return "'Far more' is a number, at least 2."
            # (no encryption + a login to a server elsewhere: the password would cross the network readable — refused
            # when sending, so said here, where it can be put right)
            if v.get("smtp_security") not in ("ssl", "starttls") and v.get("smtp_user", "").strip() and \
                    v.get("smtp_host", "").strip() and not smtp_host_is_local(v["smtp_host"]):
                return ("Email: with Security 'None' your mail login would cross the network unencrypted — choose "
                        "STARTTLS or SSL (or a mail relay on this computer).")
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            new = {k: v[k].strip() for k in ("ntfy_url", "gotify_url", "email_to", "email_from", "smtp_host", "smtp_user")}
            new.update(desktop=bool(v.get("desktop")),
                       smtp_port=int(v["smtp_port"]), smtp_security=v["smtp_security"], on_success=bool(v["on_success"]),
                       smtp_verify=bool(v.get("smtp_verify", True)),
                       stale_alerts=bool(v["stale_alerts"]), stale_days=int(v["stale_days"]), digest=bool(v["digest"]),
                       digest_day=v["digest_day"], monthly=bool(v.get("monthly")),
                       prometheus=bool(v.get("prometheus")), prom_path=v.get("prom_path", "").strip(),
                       discord_levels=[x for x in DISCORD_LEVELS if v.get(f"dl_{x}")],
                       anomaly_alerts=bool(v.get("anomaly_alerts")),
                       anomaly_factor=float(v.get("anomaly_factor") or 5),
                       channels=discord_channels(self.state), default_channel=v.get("default_channel", ""), **adv)
            sec2 = dict(sec)
            for k in ("ntfy_token", "gotify_token", "smtp_pass"):
                if v[k]:
                    sec2[k] = v[k]
            if v.get("webhook_url", "").strip().lower() == "off":
                sec2.pop("webhook_url", None)
            elif v.get("webhook_url", "").strip():
                sec2["webhook_url"] = v["webhook_url"].strip()
            if v.get("apprise_urls", "").strip().lower() == "off":
                sec2.pop("apprise_urls", None)
            elif v.get("apprise_urls", "").strip():
                sec2["apprise_urls"] = v["apprise_urls"].strip()

            def write() -> None:
                save_notify_secrets(sec2)     # (first: can't it be written, nothing of the form is taken over)
                self.state["notify"] = {**(self.state.get("notify") or {}), **new}
                _remember_state(self.state)
                write_default_channel_file(self.state)     # jobs on 'the default' read it: no script rewrite needed
                write_discord_levels(new["discord_levels"])
                write_warn_repeat(str(new.get("warn_repeat") or "daily"))
                save_state(self.state)
            if not self._saved_to_disk("🔔 Notifications", write):
                return
            write_prom_metrics(self.state)
            ok, msg = install_health_timer(self.state)
            self._notify_show()
            self.set_status(("✅ Saved. " if ok else "⚠️ Saved, but: ") + msg)

        self.push_screen(FormModal("🔔 Notifications & Alerts", fields, "Save", "success", validate), go)

    def _saved_to_disk(self, title: str, write) -> bool:
        """Run write() (it saves settings files); a file that can't be written is said, not a crash."""
        try:
            write()
            return True
        except OSError as e:
            self._result(title, False, f"Couldn't save: {e.strerror or e}. The passwords and addresses saved before are still "
                                       "there. Is the disk full? Make some room, then save again.")
            return False

    def _notify_apply_all(self, prefix: str = "") -> None:
        """Rewrite every job's script so the webhook choice and the source headers take effect."""
        root = state_has_root_jobs(self.state)
        root_ok = self._prime_sudo() if root else False
        self.set_status("🔄 Applying the notification settings to every job…")

        def work_() -> None:
            notes = rewrite_all_job_files(self.state, root_ok)
            save_state(self.state)
            ok = (root_ok or not root) and not any(x.startswith("⚠️") for x in notes)
            self.call_from_thread(self._result, "🔔 Notifications", ok, prefix + " ".join(notes) + "\n\n" + (
                "Every job now sends to the webhook chosen on 📋 Who Alerts Where." if ok else
                "Not every job could be changed: those still send where they did before. Put right what's said above, "
                "then 🩺 Setup Doctor › 🔄 Rewrite All Job Files."))
        self._root_commands_first(root_ok, lambda: self.run_worker(work_, thread=True, group="notify-apply"))

    def _doctor_rewrite_all(self) -> None:
        """🩺 Setup Doctor › 🔄 Rewrite All Job Files."""
        def go() -> None:
            root = rewrite_needs_root(self.state)
            root_ok = self._prime_sudo() if root else False
            self.set_status("🔄 Rewriting every job's files…")

            def work_() -> None:
                notes = rewrite_all_job_files(self.state, root_ok)
                if (root_ok or not root) and not any(x.startswith("⚠️") for x in notes):
                    self.state["settings_format"] = SETTINGS_FORMAT   # (done here too: not asked again at the next start)
                save_state(self.state)
                self.call_from_thread(self._result, "🔄 Rewrite All Job Files",
                                      not any(x.startswith("⚠️") for x in notes), " ".join(notes))
                self.call_from_thread(self._doctor_run)
            self._root_commands_first(root_ok, lambda: self.run_worker(work_, thread=True, group="doctor-rewrite"))
        self._confirm("🔄 Rewrite all job files?",
                      "Writes every job's script, timer, check, restore-drill timer and limits file again from its "
                      "current settings. Do this after updating backupmanager (so fixes reach your existing jobs) or "
                      "when the doctor finds something out of date. It also removes leftovers, like the check and "
                      "drill timers of Backrest plans merged into another one.\n\n"
                      "Your backups aren't touched. A file you edited by hand is kept as a copy next to it "
                      "(*.hand-edited-<date>), or put back if you chose to keep your version. Backrest plans and "
                      "root syncs need your sudo password.", "🔄 Rewrite Them", go, variant="primary")

    # ----- 💬 Discord webhooks & 📋 who alerts where -----
    def _discord_channels(self) -> None:
        """One place for Discord: each webhook has a short name (a Discord webhook posts to one channel)."""
        dflt = default_channel(self.state)
        items = [(("⭐ " if c == dflt else "💬 ") + c + ("  (the universal one)" if c == dflt else ""),
                  (lambda c=c: self._discord_channel_menu(c))) for c in discord_channels(self.state)]
        self._menu_fns("💬 Discord Webhooks — the ⭐ universal one is used by every job; a job can get its own "
                       "on 📋 Who Alerts Where",
                       items + [("➕ Add a webhook…", self._discord_channel_add),
                                ("📋 Who alerts where…", self._alerts_who_where)])

    def _discord_channel_form(self, name: str = "") -> None:
        fields = [
            {"kind": "note", "value": "In Discord: the channel's ⚙ Edit Channel › Integrations › Webhooks › New "
                                      "Webhook › Copy Webhook URL (a webhook always posts to that one channel). The URL is kept in a private file only you can "
                                      "read; the backup scripts read it from there when they run."},
            {"kind": "input", "id": "name", "label": "A short name for this webhook (e.g. backups, urgent, family):",
             "value": name, "disabled": bool(name)},
            {"kind": "input", "id": "url", "label": "Webhook URL" + (" (blank = keep the current one):" if name else ":"),
             "value": "", "password": True, "placeholder": "https://discord.com/api/webhooks/…"},
        ]
        if not name:
            fields.append({"kind": "checkbox", "id": "make_default", "value": not default_channel(self.state),
                           "label": "⭐ Make it the universal webhook (every job without its own sends here)"})

        def validate(v: dict) -> str | None:
            nm = name or channel_slug(v.get("name", ""))
            if not nm:
                return "Give the webhook a name (letters, digits, - or _)."
            if not name and nm in discord_channels(self.state):
                return f"There's already a webhook called '{nm}'."
            url = v.get("url", "").strip()
            if not url and not name:
                return "Paste the webhook URL."
            return webhook_problem(url)

        def go(v: dict | None) -> None:
            if not v:
                return
            url = v.get("url", "").strip() or channel_url(name)
            nm = name or channel_slug(v["name"])

            def write() -> None:     # (unticked: not the universal one, also when it's the first)
                save_channel(self.state, nm, url, None if name else bool(v.get("make_default")))
                save_state(self.state)
            if not self._saved_to_disk("💬 Discord webhook", write):
                return
            none = "" if default_channel(self.state) else \
                " — no webhook is the universal one: jobs without their own send nothing to Discord"
            log_activity("Notifications", f"Discord webhook '{nm}' {'changed' if name else 'added'}")
            if notify_cfg(self.state).get("stale_alerts"):   # (the page says "daily": its timer, now)
                threading.Thread(target=install_health_timer, args=(self.state,), daemon=True).start()
            self._notify_show()
            self._menu_fns(f"💬 Webhook '{nm}' saved{none}", [("🧪 Send a test message to it", lambda: self._discord_channel_test(nm)),
                                               ("📋 Choose which jobs send to it…", self._alerts_who_where),
                                               ("✅ Done", lambda: None)])
        self.push_screen(FormModal("💬 " + (f"Change webhook '{name}'" if name else "Add a Discord webhook"), fields, "Save",
                                   "success", validate), go)

    def _discord_channel_add(self) -> None:
        self._discord_channel_form()

    def _discord_channel_menu(self, name: str) -> None:
        users = [j.get("label") or j.get("name") or j.get("id") or k for k, _l, j in alert_targets(self.state)
                 if j.get("alert") == name]
        items = [("🧪 Send a test message", lambda: self._discord_channel_test(name)),
                 ("✏️ Change its webhook URL…", lambda: self._discord_channel_form(name))]
        if name != default_channel(self.state):
            def make_default() -> None:
                def write() -> None:
                    self.state["notify"]["default_channel"] = name
                    write_default_channel_file(self.state)
                    _remember_state(self.state)
                    save_state(self.state)
                if not self._saved_to_disk("💬 Discord webhook", write):
                    return
                self._notify_show()
                self.set_status(f"⭐ '{name}' is the universal webhook now.")
            items.append(("⭐ Make it the universal webhook", make_default))

        items.append(("🗑 Remove this webhook…", lambda: self._discord_channel_remove(name, users)))
        n = len(users) + len(channel_followers(self.state, name))
        self._menu_fns(f"💬 Webhook '{name}'" + (f" — used by {n} job(s)" if n else ""), items)

    def _discord_channel_remove(self, name: str, users: list[str]) -> None:
        """Ask before a webhook is forgotten: which jobs send to it, and where those send afterwards."""
        universal = name == default_channel(self.state)
        others = [c for c in discord_channels(self.state) if c != name]
        everyone = users + channel_followers(self.state, name)      # (the universal one: every job without its own too)
        named = ", ".join(everyone[:12]) + (f" and {len(everyone) - 12} more" if len(everyone) > 12 else "")

        def remove(then: str = "") -> None:
            moved = [0]

            def write() -> None:
                moved[0] = remove_channel(self.state, name, then)
                save_state(self.state)
            if not self._saved_to_disk("💬 Discord webhook", write):
                return
            log_activity("Notifications", f"Discord webhook '{name}' removed")
            self._notify_show()
            now = default_channel(self.state)
            goes = f"the universal webhook ('{now}')" if now else "no Discord webhook: none is the universal one now"
            if moved[0]:
                self._notify_apply_all(f"'{name}' removed: {moved[0]} job(s) that had it as their own now use {goes}. ")
            else:
                self.set_status(f"🗑 Webhook '{name}' removed." + (f" Jobs without their own now use {goes}." if universal else ""))

        def ask(then: str = "") -> None:
            after = then or ("" if universal else default_channel(self.state))
            self._confirm(
                f"🗑 Remove webhook '{name}'?", "backupmanager forgets this webhook (the channel in Discord stays). "
                + ((f"These send to it now: {named}. " + (f"They will send to '{after}' instead." if after else
                    "They will send nothing to Discord any more (other services, like email or ntfy, still get their alerts).")) if everyone
                   else "No job sends to it.")
                + ("" if not universal else f" The overdue alerts and summaries go to '{after}' too." if after else
                   " The overdue alerts and summaries won't reach Discord either."), "Remove", lambda: remove(then), "warning")
        if not universal or not others:
            ask()
            return
        self._menu_fns(f"🗑 '{name}' is the universal webhook: {len(everyone)} job(s) send to it. Which one takes its place?",
                       [(f"⭐ '{c}' becomes the universal webhook", lambda c=c: ask(c)) for c in others] +
                       [("🔕 None: jobs without their own send nothing to Discord", ask)])

    def _discord_channel_test(self, name: str) -> None:
        url = channel_url(name)

        def work_() -> None:
            err = _post_discord(url, f"🧪 Test from backupmanager on {socket.gethostname()}",
                                f"If you can read this, alerts sent to webhook '{name}' arrive here.", True,
                                source="Test")
            self.call_from_thread(self.set_status, f"⚠️ The test to webhook '{name}' didn't go: {err}" if err else
                                  f"🧪 Test sent to webhook '{name}' — check its channel in Discord.")
        self.run_worker(work_, thread=True, group="notify")

    def _alerts_who_where(self) -> None:
        """Every job on one form: which Discord webhook it alerts, and whether email / ntfy… get it too."""
        targets = alert_targets(self.state)
        if not targets:
            self._result("📋 Who Alerts Where", False, "There are no jobs yet.")
            return
        fields = [{"kind": "note", "value": "For each job: where its alerts go. 'Use the universal webhook' follows the "
                                            "universal webhook (⚙️ Configure), so changing that later moves them all. "
                                            "'Off' silences the job completely, whatever the global settings say. "
                                            "Untick 'other services' to keep a job off email / ntfy / Apprise."}]
        for i, (_k, label, j) in enumerate(targets):
            af = alert_fields(self.state, j)
            nm = j.get("label") or j.get("name") or j.get("id") or label
            fields += [{**af[0], "id": f"a{i}", "label": f"{label}: {nm}"},
                       {**af[1], "id": f"x{i}", "label": "   also send to email / ntfy / other services"},
                       {**af[2], "id": f"r{i}", "label": "   when it keeps failing:"}]

        def go(v: dict | None) -> None:
            if not v:
                return
            changed = 0
            for i, (_k, _label, j) in enumerate(targets):
                new = (str(v.get(f"a{i}") or ""), bool(v.get(f"x{i}", True)), str(v.get(f"r{i}") or "hourly"))
                if new != (j.get("alert", ""), j.get("alert_extras", True) is not False, j.get("alert_repeat", "hourly")):
                    apply_alert_values(j, {"alert": new[0], "alert_extras": new[1], "alert_repeat": new[2]})
                    changed += 1
            save_state(self.state)
            self._notify_show()
            if changed:
                log_activity("Notifications", f"Alert routing changed for {changed} job(s)")
                self._notify_apply_all(f"Changed {changed} job(s). ")
        self.push_screen(FormModal("📋 Who Alerts Where", fields, "Save & Apply", "success"), go)

    def _alerts_scripts_update(self) -> None:
        """After the move to named channels: rewrite the scripts so no webhook URL is left inside them."""
        n = self.state.get("notify") or {}
        if not n.get("scripts_need_update") or DEMO:
            return
        n.pop("scripts_need_update", None)
        save_state(self.state)

        def work_() -> None:
            try:
                notes = regenerate_alert_scripts(self.state, False)
            except Exception as e:  # noqa: BLE001
                notes = [f"⚠️ {e}"]
            self.call_from_thread(self.set_status, "💬 Discord webhooks now live under 🔔 Notifications › 💬 Discord Webhooks. "
                                  + " ".join(notes))
        self.run_worker(work_, thread=True, group="notify-apply")

    def _notify_test(self) -> None:
        self.set_status("🧪 Sending a test everywhere alerts go…")

        def work_() -> None:
            # (every webhook by its name, and what isn't complete: "Sent to every configured webhook and service" was also said when
            # nothing was set up)
            lines, sent = [], 0
            title = f"🧪 Test from backupmanager on {socket.gethostname()}"
            chans = discord_channels(self.state)
            for c in chans:
                rep: dict = {}
                errs = send_notifications(self.state, title, f"If you can read this, the Discord webhook '{c}' works.", ok=True,
                                          source="Test", webhook=channel_url(c), extras=False, report=rep)
                sent += rep.get("sent", 0)
                lines.append(f"{'✅' if rep.get('sent') and not errs else '❌'} Discord '{c}'" + (": " + "; ".join(errs) if errs else
                             "" if rep.get("sent") else ": it has no address"))
            rep = {}
            errs = send_notifications(self.state, title, "If you can read this, notifications work.", ok=True, source="Test", discord=False,
                                      report=rep)
            sent += rep.get("sent", 0)
            if rep.get("sent"):
                lines.append(f"✅ {rep['sent']} other service(s): check that each of them got it")
            lines += ["❌ " + e for e in errs]
            cfg, sec = notify_cfg(self.state), notify_secrets()
            if bool(cfg.get("email_to")) != bool(cfg.get("smtp_host")):
                lines.append("⚠️ Email isn't complete: it needs both the address to send to and the mail server. Nothing was sent by email.")
            if bool(cfg.get("gotify_url")) != bool(sec.get("gotify_token")):
                lines.append("⚠️ Gotify isn't complete: it needs both its address and an app token. Nothing was sent there.")
            if not sent and not lines:
                lines.append("⚠️ Nothing is set up yet, so no alert can reach you. Add a Discord webhook, ntfy, email… on this page.")
            self.call_from_thread(self._show_text, "🧪 Test notifications", "\n".join(lines))

        self.run_worker(work_, thread=True, group="notify")

    @work(thread=True, exclusive=True, group="notify")
    def _notify_monthly(self) -> None:
        self.call_from_thread(self.set_status, "🗓 Putting the monthly report together…")
        text, nbad = monthly_report(self.state)
        title = f"🗓 Monthly backup report — {socket.gethostname()}" + (f" ({nbad} need attention)" if nbad else "")
        on = bool(notify_cfg(self.state).get("monthly"))
        note = ("\n\n— This is sent automatically on the 1st of each month." if on else
                "\n\n— Turn on 'Monthly report' in ⚙️ Configure… to get this on the 1st of each month.")

        def after(_r=None) -> None:
            def send() -> None:
                def w() -> None:
                    errs = send_notifications(self.state, title, text, ok=not nbad, source="Monthly report")
                    self.call_from_thread(self.set_status, "🗓 Report sent." if not errs else "⚠️ " + "; ".join(errs))
                self.run_worker(w, thread=True, group="notify")
            self._menu_fns("🗓 Monthly report", [("📤 Send it to my notifications now", send),
                                                ("Close", lambda: None)])
        self.call_from_thread(self.push_screen, ResticSnapshotsModal(title, text + note), after)

    def _notify_digest(self) -> None:
        def work_() -> None:
            text, nbad = health_report(self.state)
            look = needs_a_look(self.state)
            if look:
                text, nbad = text + "\n\nAlso needs a look:\n" + "\n".join(f"⚠️ {x}" for x in look), nbad + len(look)
            errs = send_notifications(self.state, f"📰 Backup summary — {socket.gethostname()}" +
                                      (f" ({nbad} need attention)" if nbad else ""), text, ok=not nbad, source="Backup summary")
            self.call_from_thread(self.set_status, "📰 Summary sent." if not errs else "⚠️ " + "; ".join(errs))

        self.run_worker(work_, thread=True, group="notify")

    # ----- home page: what's running now -----
    def _home_running_tick(self) -> None:
        if getattr(self, "current_view", "") != "view-home" or getattr(self, "_home_busy", False):
            return
        self._home_busy = True

        def work_() -> None:
            try:
                units = running_backup_units(self.state) + self._manual_sync_units()
                procs = get_active_sync_jobs() if any(u["kind"] == "sync" for u in units) else []
                for u in units:
                    if u["kind"] == "sync":        # (rclone's live numbers: a sync's log is written when it ends)
                        u["pct"], line = sync_live_text(sync_live(self.state, u["sync_id"], procs), u.get("tool", ""))
                        u["latest"] = line[:70]
                        continue
                    tail, _p = latest_log_tail(u["log_dir"], u["slug"], u["since"])
                    u["pct"] = progress_percent(tail) if u["restic"] else None
                    u["latest"] = (progress_detail(tail) or (tail[-1] if tail else ""))[:70]
                for d, m in self._foreign_tasks():
                    try:
                        with open(Path(d) / "log", "rb") as fh:
                            fh.seek(max(0, (Path(d) / "log").stat().st_size - 16384))
                            tail = [ln for ln in re.split(r"[\r\n]", fh.read().decode("utf-8", "replace")) if ln.strip()]
                    except OSError:
                        tail = []
                    units.append({"task": (d, m), "label": m.get("title", "Task"), "since": m.get("start"),
                                  "pct": progress_percent(tail), "latest": (progress_detail(tail) or
                                                                           (tail[-1] if tail else ""))[:70]})
            except Exception:
                units = []
            self.call_from_thread(self._home_running_render, units)

        self.run_worker(work_, thread=True, group="home-running", exclusive=True)

    def _home_running_render(self, units: list[dict]) -> None:
        self._home_busy = False
        rows: list[dict] = []
        for r in getattr(self, "_running_jobs", []):
            if r.get("proc") is not None and r["proc"].returncode is None:
                rows.append({"label": r["title"], "source": "this window", "since": r.get("start"), "pct": r.get("pct"),
                             "latest": str(r.get("status", ""))[:70], "run": r})
        for u in units:
            if "task" in u:
                rows.append({"label": u["label"], "source": "started earlier / other window", "since": u["since"],
                             "pct": u.get("pct"), "latest": u.get("latest", ""), "task": u["task"]})
                continue
            rows.append({"label": u["label"], "source": "this window" if u.get("manual") else "timer / systemd",
                         "since": u["since"], "pct": u.get("pct"),
                         "latest": u.get("latest", ""), "unit": u})
        self.home_running = rows
        try:
            t = self.query_one("#home-running", DataTable)
            lbl = self.query_one("#home-running-label", Label)
        except Exception:
            return
        cur = t.cursor_row
        t.clear()
        for r in rows:
            el = fmt_duration(int(time.time() - r["since"])) if r.get("since") else "?"
            pct = r.get("pct")
            bar = ("█" * int(pct / 10) + "░" * (10 - int(pct / 10)) + f" {pct:.0f}%") if pct is not None else "running…"
            t.add_row(r["label"], r["source"], el, bar, r["latest"])
        lbl.update(f"⚡ Running now: {len(rows)} job(s) — select one, then 📈 Show Progress" if rows else
                   "⚡ Running now: nothing")
        t.display = lbl.display = bool(rows)   # (Home: only while something runs)
        try:
            self.query_one("#home-running-bar").display = bool(rows)
        except Exception:
            pass
        if rows and cur is not None:
            try:
                t.move_cursor(row=min(cur, len(rows) - 1))
            except Exception:
                pass

    def _home_selected_running(self) -> dict | None:
        rows = getattr(self, "home_running", [])
        try:
            i = self.query_one("#home-running", DataTable).cursor_row
        except Exception:
            return None
        if i is not None and 0 <= i < len(rows):
            return rows[i]
        self.set_status("Nothing selected — no job is running.")
        return None

    def _stop_unit(self, u: dict) -> None:
        if u.get("manual"):      # (a sync ▶ started here: its whole process group, as systemd stops a timer's run)
            m = getattr(self, "_manual_syncs", {}).get(u["sync_id"])
            if m and m["proc"].returncode is None:
                if m.get("root") and not self._prime_sudo():     # (asked for like a timer's run: a long sync outlives sudo's 15 minutes)
                    return
                self._stopped_units = getattr(self, "_stopped_units", set()) | {f"manual:{u['sync_id']}"}
                self.set_status(f"⏹ Stopping {u['label']}…")
                self._stop_manual_sync(m)
            return
        # --no-block: systemd sends the stop signal and returns; restic then shuts down cleanly in the background
        if u["system"]:
            if not self._prime_sudo():
                return
            rc, out = _run_quiet(["sudo", "-n", "systemctl", "stop", "--no-block", u["unit"]], timeout=30)
        else:
            rc, out = _run_quiet(["systemctl", "--user", "stop", "--no-block", u["unit"]], timeout=30)
        if rc == 0:
            self._stopped_units = getattr(self, "_stopped_units", set()) | {u["unit"]}
        self.set_status(f"⏹ Stopping {u['label']}…" if rc == 0 else f"❌ Couldn't stop it: {out.strip()[-200:]}")
        self._home_running_tick()

    @work(group="stop-sync")
    async def _stop_manual_sync(self, m: dict) -> None:
        """SIGINT to the run's process group (rclone finishes the file it's on and stops, the script writes its
        status), SIGTERM after 20 s if anything is still there. A root run is a unit: systemctl signals all of it.
        Also when the script itself has ended: a step it ran in the background ignores SIGINT (bash does that to "&"
        jobs) and would go on to the real sync — whatever is left in its group gets SIGTERM at once."""
        pgid = m["proc"].pid          # (its own session: the group id is the script's pid)

        async def send(sig) -> bool:
            if m.get("root"):
                if not await asyncio.to_thread(self._prime_sudo_quiet):
                    self.set_status("❌ A sync run as root can only be stopped with your sudo password — open the "
                                    "Syncs page's ⚡ Active Running Sync Jobs, or stop it in a terminal.")
                    return False
                for _ in range(10):      # (pressed right after ▶: the unit may not be there yet)
                    rc, _out = await asyncio.to_thread(
                        _run_quiet, ["sudo", "-n", "systemctl", "kill", f"--signal={sig.name}", m["unit"]], timeout=15)
                    if rc == 0 or m["proc"].returncode is not None:
                        break
                    await asyncio.sleep(0.5)
            else:
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.killpg(pgid, sig)
            return True

        if m["proc"].returncode is not None or not await send(signal.SIGINT):
            return
        for _ in range(40):
            if m["proc"].returncode is not None:
                break
            await asyncio.sleep(0.5)
        await send(signal.SIGTERM)    # (what's still running: the script after 20 s, or a step it left behind)

    def _prime_sudo_quiet(self) -> bool:
        return subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode == 0

    @work(group="watch-unit")
    async def _watch_unit(self, u: dict) -> None:
        """Progress window for a backup systemd is running: follows its log until it finishes."""
        title = f"📈 {u['label']}"
        modal = BackupProgressModal(title, lambda: self._stop_unit(u))
        self.push_screen(modal)
        sync = u.get("kind") == "sync"
        seen: list[str] = []
        if not u["log_dir"] and not sync:
            modal.set_progress(None, "Running — this kind of job has no live log to follow.", [])
        mproc = (getattr(self, "_manual_syncs", {}).get(u.get("sync_id", "")) or {}).get("proc") \
            if u.get("manual") else None
        while True:
            state = "inactive"
            if u.get("manual"):
                state = "active" if mproc is not None and mproc.returncode is None else "inactive"
            else:
                cmd = ["systemctl"] + ([] if u["system"] else ["--user"]) + ["is-active", u["unit"]]
                try:
                    proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE,
                                                                stderr=asyncio.subprocess.DEVNULL)
                    state = (await proc.communicate())[0].decode().strip()
                except Exception:
                    pass
            el = fmt_duration(int(time.time() - u["since"])) if u.get("since") else "?"
            if sync:      # (rclone's own numbers while it runs; the lines below: what it's copying, as it goes)
                live = await asyncio.to_thread(sync_live, self.state, u["sync_id"])
                pct, detail = sync_live_text(live, u.get("tool", ""))
                act = (live or {}).get("activity") or ""
                if act and (not seen or seen[-1] != act):
                    seen.append(act)
                tail = seen[-40:]
            else:
                tail, _p = latest_log_tail(u["log_dir"], u["slug"], u["since"])
                pct = progress_percent(tail) if u["restic"] else None
                detail = progress_detail(tail)
            if modal.is_attached:
                modal.set_progress(pct, (f"{pct:.1f}% · " if pct is not None else "") +
                                   (f"{detail} · " if detail else "") + f"running for {el}", tail)
            if state not in ("activating", "active", "deactivating"):
                break
            if state == "deactivating" and modal.is_attached:
                modal.set_progress(pct, "⏹ Stopping…", tail)
            if not modal.is_attached:
                return
            await asyncio.sleep(2)
        if modal.is_attached and u.get("manual"):
            rc = mproc.returncode if mproc is not None else None
            stopped = f"manual:{u['sync_id']}" in getattr(self, "_stopped_units", set())
            modal.finish(rc == 0, "✅ Finished." if rc == 0 else "⏹ Stopped." if stopped else
                         f"❌ Finished with exit {rc} — the status line and 📜 Logs say why.")
        elif modal.is_attached:
            rc, out = _run_quiet(["systemctl"] + ([] if u["system"] else ["--user"]) +
                                 ["show", u["unit"], "-p", "Result", "--value"], timeout=10)
            res = out.strip()
            ok = res in ("success", "")
            modal.finish(ok, "✅ Finished." if ok else
                         ("⏹ Stopped. A sync stopped part-way does the rest on its next run." if u.get("kind") == "sync"
                          else "⏹ Stopped. Nothing half-finished is kept — the next run carries on.")
                         if res in ("signal", "exit-code")
                         and getattr(self, "_stopped_units", set()) & {u["unit"]} else
                         f"❌ Finished with result '{res}' — see the log.")
        self._home_running_tick()

    def _handle_home_running_button(self, bid: str) -> bool:
        if bid == "btn-restic-sizes":
            self._measure_sizes(("restic", "backrest"))
            return True
        m = re.match(r"^btn-(borg|kopia|tar)-sizes$", bid)
        if m:
            self._measure_sizes((m.group(1),))
            return True
        if bid == "btn-home-firstrun":
            self._firstrun_guide()
            return True
        if bid == "btn-home-restore":    # (find it by name in every backup; or a backup by date from there)
            self._switch_to_view("view-findfile")
            return True
        if bid == "btn-home-protected":
            self._switch_to_view("view-recovery")
            return True
        if bid == "btn-notify-apply":
            self._notify_apply_all()
            return True
        if bid == "btn-notify-channels":
            self._discord_channels()
            return True
        if bid == "btn-notify-routes":
            self._alerts_who_where()
            return True
        if bid == "btn-notify-checkin":
            self._checkin_config()
            return True
        if bid == "btn-notify-monthly":
            self._notify_monthly()
            return True
        if bid in ("btn-notify-config", "btn-notify-test", "btn-notify-digest"):
            {"btn-notify-config": self._notify_config, "btn-notify-test": self._notify_test,
             "btn-notify-digest": self._notify_digest}[bid]()
            return True
        if bid not in ("btn-home-progress", "btn-home-stop"):
            return False
        r = self._home_selected_running()
        if not r:
            return True
        if bid == "btn-home-progress":
            if "run" in r:
                if not r["run"]["modal"].is_attached:
                    self.action_show_progress_for(r["run"])
            elif "task" in r:
                self._attach_task(*r["task"])
            else:
                self._watch_unit(r["unit"])
        else:
            if "task" in r:
                d, m = r["task"]

                def stop_task() -> None:
                    pid = TaskProc(d, m.get("start")).pid
                    if m.get("sudo") and not self._prime_sudo():
                        return
                    if pid:
                        threading.Thread(target=cancel_process_tree, args=(pid,), daemon=True).start()
                    elif m.get("unit"):
                        _run_quiet((["sudo", "-n", "systemctl"] if m.get("sudo") else ["systemctl", "--user"]) +
                                   ["stop", m["unit"]], timeout=30)
                    self.set_status(f"⏹ Stopping {r['label']}…")
                self._confirm(f"Stop {r['label']}?", "It stops cleanly (restic / borg release their locks); the next "
                              "run carries on.", "Stop", stop_task, "warning")
            elif "run" in r:
                self._confirm(f"Stop {r['label']}?", "The backup stops cleanly; the next run carries on.", "Stop",
                              r["run"]["cancel"], "warning")
            else:
                self._confirm(f"Stop {r['label']}?", "The backup stops cleanly; the next run carries on.", "Stop",
                              lambda: self._stop_unit(r["unit"]), "warning")
        return True

