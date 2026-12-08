    # ----- 🧪 practice lab -----
    def _lab_dir(self) -> Path:
        return Path(os.path.expanduser((self.state.get("lab") or {}).get("dir") or str(LAB_DIR_DEFAULT)))

    def _lab_show(self) -> None:
        done = set(self.state.get("lab_done") or [])
        try:
            t = self.query_one("#lab-table", DataTable)
        except Exception:
            return
        t.clear()
        for i, e in enumerate(LAB_EXERCISES):
            t.add_row("✅" if e["id"] in done else "⬜", str(i + 1), e["title"], e["where"])
        d = self._lab_dir()
        built = (d / "lab-up.sh").exists()
        try:
            self.query_one("#lab-summary", Label).update(
                (f"Lab folder: {d}" if built else "No lab folder yet — 🏗 Create the Lab first.") +
                f"   ·   {len(done & {e['id'] for e in LAB_EXERCISES})} of {len(LAB_EXERCISES)} exercises done")
        except Exception:
            pass

    def _lab_create(self, build_after: bool = False) -> None:
        virt = all(shutil.which(t) for t in ("virsh", "virt-install", "qemu-img"))
        cur = self.state.get("lab") or {}
        fields = [
            {"kind": "note", "value": "Writes plain scripts into a folder: they build 3 throw-away VMs with libvirt/KVM "
                                      "(lab-main, lab-nas, lab-cloud with MinIO as a pretend S3 cloud), each with "
                                      "blank extra disks. Nothing on this computer's disks or cloud accounts is used. "
                                      + ("" if virt else "\n[yellow]libvirt isn't installed here — the folder's "
                                                         "README-LAB.md has the install line, and steps for "
                                                         "VirtualBox / Proxmox / others.[/yellow]")},
            {"kind": "input", "id": "dir", "label": "Lab folder:", "value": cur.get("dir") or str(LAB_DIR_DEFAULT)},
            {"kind": "select", "id": "distro", "label": "System in the VMs:", "value": cur.get("distro", "ubuntu"),
             "options": [(v[0], k) for k, v in LAB_IMAGES.items()]},
            {"kind": "select", "id": "ram", "label": "Memory per VM:", "value": str(cur.get("ram", 2048)),
             "options": [("1 GB (tight; no Docker exercise)", "1024"), ("2 GB", "2048"), ("4 GB", "4096")]},
            {"kind": "select", "id": "data", "label": "Size of each blank disk:", "value": str(cur.get("data", 5)),
             "options": [("2 GB", "2"), ("5 GB", "5"), ("10 GB", "10")]},
            {"kind": "checkbox", "id": "copy", "value": True, "label": "Copy this backupmanager into lab-main"},
        ]
        store_opts, store_fields = vm_store_fields(cur.get("store_kind", ""), cur.get("store", ""), "bmlab")
        if cur.get("store"):
            fields.append({"kind": "note", "value": f"[dim]Last time: {cur['store']} "
                                                    f"({ {'zvol': 'ZFS zvols', 'btrfs': 'Btrfs'}.get(cur.get('store_kind'), 'a folder')})"
                                                    "[/dim]"})
        fields += store_fields + [
            {"kind": "checkbox", "id": "desktop", "value": bool(cur.get("desktop")),
             "label": "Also a desktop client VM (lab-desktop: Xfce, its screen opens in its exercise — 3 GB more "
                      "memory, ~1 GB download inside it)"},
        ]

        def validate(v: dict) -> str | None:
            d = os.path.expanduser(v["dir"].strip())
            if not d.startswith("/"):
                return "Use a full path."
            if os.path.isdir(d) and os.listdir(d) and not os.path.exists(os.path.join(d, "lab-up.sh")):
                return "That folder has other things in it — pick an empty or new folder."
            if not str(v.get("store", "")).strip():
                return "Choose where the VMs' disks go: a ZFS pool, a Btrfs file system or a folder."
            sk, sw, free = vm_store_choice(store_opts, v)
            if not sw:
                return "Type the folder for the VMs' disks."
            if free is not None and free < 15 * 1024 ** 3:
                return f"Only {human_size(free)} free there — the lab wants at least 15 GB (its disks grow as used)."
            return vm_store_problem(sk, sw)

        def go(v: dict | None, moved_ok: bool = False) -> None:
            if not v:
                return
            d = Path(os.path.expanduser(v["dir"].strip()))
            sk, sw, _free = vm_store_choice(store_opts, v)
            if not moved_ok and cur.get("store") and (sk, sw) != (cur.get("store_kind"), cur.get("store")) and \
                    _run_quiet(lab_cmd(["virsh", "-c", "qemu:///system", "dominfo", "lab-main"]), timeout=20)[0] == 0:
                self._confirm("🧪 Your lab already exists somewhere else",
                              f"The lab you built has its VMs' disks in [bold]{cur['store']}[/bold]. The new scripts "
                              f"would use [bold]{sw}[/bold] — and then ./lab-down.sh no longer finds the old disks.\n\n"
                              "Best: 🧹 Remove the Lab first, then create it again in the new place. Or carry on — the "
                              f"old VMs stay until you remove them by hand (virsh undefine lab-… and the disks in "
                              f"{cur['store']}).", "Write the new scripts anyway", lambda: go(v, True), "warning")
                return
            files = lab_files(v["distro"], int(v["ram"]), 20, int(v["data"]),
                              str(running_script_path()) if v["copy"] else "", bool(v.get("desktop")), sk, sw)
            try:
                d.mkdir(parents=True, exist_ok=True)
                for name, text in files.items():
                    (d / name).write_text(text)
                    (d / name).chmod(0o755 if name.endswith(".sh") else 0o644)
            except OSError as e:
                self._result("🧪 Practice lab", False, f"Couldn't write {d}: {e.strerror or e}")
                return
            self.state["lab"] = {"dir": str(d), "distro": v["distro"], "ram": int(v["ram"]), "data": int(v["data"]),
                                 "desktop": bool(v.get("desktop")), "store_kind": sk, "store": sw}
            save_state(self.state)
            log_activity("Lab", f"Practice lab folder written: {d}")
            self._lab_show()
            if build_after:
                self._lab_build_now()
                return
            self._menu_fns(f"🧪 The lab's scripts are in {d}", [
                ("▶ Build the lab now (runs ./lab-up.sh here — asks for sudo)", self._lab_build_now),
                ("📖 Read the guide first", lambda: self._show_text("🧪 Practice lab", (d / "README-LAB.md").read_text())),
                ("Later — I'll run ./lab-up.sh myself", lambda: None)])
        self.push_screen(FormModal("🏗 Create the practice lab", fields, "Write the scripts", "success", validate), go)

    def _lab_preflight(self, then) -> None:
        """Before building: tools installed (offers to install them), libvirt running, you allowed to use it, KVM."""
        deps = ["libvirt", "virtinst", "qemu-img", "curl", "ssh"] + \
            (["virt-viewer"] if (self.state.get("lab") or {}).get("desktop") and graphical_session() else [])
        if not self.require_dep_ids(deps, "Building the practice lab"):
            return
        self._lab_preflight_check(then)

    @work(thread=True, exclusive=True, group="lab")
    def _lab_preflight_check(self, then) -> None:
        rc, out = _run_quiet(lab_cmd(["virsh", "-c", "qemu:///system", "list", "--all"]), timeout=30)
        kvm = os.path.exists("/dev/kvm")
        if rc == 0:
            if not kvm:
                self.call_from_thread(self._confirm, "🐢 No hardware virtualization",
                                      "/dev/kvm doesn't exist: virtualization is off in the BIOS/UEFI (Intel VT-x / "
                                      "AMD-V), or this is itself a VM without nested virtualization. The lab still "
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
            why.append(f"• add you ({user}) to the 'libvirt' group, so the lab runs without root — this applies "
                       "to new logins; this time the lab is started with it already (sg libvirt)")
        if not steps:
            self.call_from_thread(self._result, "🧪 Practice lab", False,
                                  f"libvirt is installed but doesn't answer:\n{out.strip()[-600:]}\n\nTry: "
                                  f"sudo systemctl restart {svc} — then build again.")
            return

        def go() -> None:
            self._run_terminal_steps(steps, "🧪 Getting libvirt ready for the practice lab")
            self._lab_preflight_check(then)   # check again (and build) once it answers
        self.call_from_thread(
            self._confirm, "🧪 libvirt needs two settings", "To run the lab's VMs, these system settings change:\n"
            + "\n".join(why) + "\n\nCommands:\n" + "\n".join("  " + shlex.join(c) for c in steps) +
            "\n\nUndo later: sudo gpasswd -d " + user + " libvirt ; sudo systemctl disable --now " + svc,
            "Do it", go, "warning")

    def _lab_built(self) -> bool:
        return _run_quiet(lab_cmd(["virsh", "-c", "qemu:///system", "dominfo", "lab-main"]), timeout=20)[0] == 0

    def _lab_up(self) -> None:
        """▶ Build / Start It: a lab that exists is just started; a new one first asks how and where (every time)."""
        d = self._lab_dir()
        if (d / "lab-up.sh").exists() and self._lab_built():
            self._lab_preflight(lambda: self._lab_up_run(start_only=True))
            return
        self._lab_create(build_after=True)

    def _lab_build_now(self) -> None:
        self._lab_preflight(self._lab_up_run)

    def _lab_up_run(self, start_only: bool = False) -> None:
        d = self._lab_dir()
        intro = ("🧪 Starting the practice lab's VMs (they were switched off)." if start_only else
                 "🧪 Building the practice lab — the first time downloads a cloud image and installs packages in "
                 "the VMs (5–15 minutes).")
        ok = self._run_terminal_steps([lab_cmd(["bash", str(d / "lab-up.sh")])], intro)
        self._lab_show()
        if not ok:
            self._result("🧪 Practice lab", False, "lab-up.sh stopped with an error — its output is in the terminal "
                         "above it. Fix that and press ▶ Build / Start It again: it carries on where it stopped.")
            return
        self._menu_fns("🧪 The lab is " + ("running" if start_only else "built and running"), [
            ("🖥 Open lab-main and the exercises", self._lab_open),
            ("Not now — 🖥 Open lab-main when you're ready", lambda: None)])

    def _lab_guide_start(self) -> tuple[Path, list | None]:
        """Open the instructions window (lab-guide.py) in a new terminal, unless it's open already.
        Returns the script's path and the window command (None = no graphical terminal here)."""
        d = self._lab_dir()
        guide = d / "lab-guide.py"
        if not guide.exists():   # labs made before the guide window existed
            guide.write_text(lab_guide_py())
            guide.chmod(0o755)
        win = term_cmd("🧪 Lab instructions", lab_cmd([sys.executable, str(guide)]))
        if win and not (getattr(self, "_lab_guide_proc", None) and self._lab_guide_proc.poll() is None):
            try:
                self._lab_guide_proc = subprocess.Popen(win, start_new_session=True, stdout=subprocess.DEVNULL,
                                                        stderr=subprocess.DEVNULL, cwd=str(d))
            except OSError:
                win = None
        return guide, win

    def _lab_guide_window(self) -> None:
        """🪟 Re-open the Instructions Window — for when it was closed (or never showed up)."""
        if not (self._lab_dir() / "id_lab").exists():
            self._result("🪟 Instructions window", False, "The lab hasn't been built yet — ▶ Build / Start It first.")
            return
        running = getattr(self, "_lab_guide_proc", None) and self._lab_guide_proc.poll() is None
        guide, win = self._lab_guide_start()
        if win:
            self._result("🪟 Instructions window", True,
                         ("It's already open — look for the window called '🧪 Lab instructions' (it may be behind "
                          "this one)." if running else "Opened the instructions window in a new terminal.") +
                         f"\n\nYou can also start it yourself in any terminal on this computer:\n\n"
                         f"    python3 {guide}")
        else:
            self._show_text("🪟 Instructions window", "No graphical terminal was found here, so open one yourself "
                            f"(a second terminal, tab or tmux pane) on this computer and run:\n\n    python3 {guide}"
                            "\n\nIt follows the step you're on in backupmanager-lab and shows the whole text.")

    def _lab_open(self) -> None:
        """Log in to lab-main and start backupmanager there (copying this version over first)."""
        d = self._lab_dir()
        if not (d / "id_lab").exists():
            self._result("🖥 Open lab-main", False, "The lab hasn't been built yet — ▶ Build / Start It first.")
            return
        ip = f"{LAB_NET}.{LAB_VMS[0][1]}"
        ssh = ["-i", str(d / "id_lab"), "-o", f"UserKnownHostsFile={d / 'known_hosts'}",
               "-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=8"]
        rc, _o = _run_quiet(["ssh", *ssh, "-o", "BatchMode=yes", f"lab@{ip}", "true"], timeout=30)
        if rc != 0:
            self._confirm("🖥 lab-main isn't answering", "It's probably switched off (after a reboot of this "
                          "computer, the lab VMs stay off). Start the lab now? (▶ Build / Start It — the VMs "
                          "that exist are just started.)", "▶ Start the lab", self._lab_up, "primary")
            return
        guide, win = self._lab_guide_start()
        steps = []
        me = running_script_path()
        if me.exists():
            steps.append(["scp", "-q", *ssh, str(me), f"lab@{ip}:backupmanager.py"])
            mod, _bad = module_file("vmlab")       # backupmanager-lab needs this module too (the exercises)
            if mod:
                steps.append(["ssh", *ssh, "-o", "BatchMode=yes", f"lab@{ip}", "mkdir -p ~/modules"])
                steps.append(["scp", "-q", *ssh, str(mod), f"lab@{ip}:modules/vmlab.py"])
        with self.suspend():
            if not win:
                print(f"\n📋 For the instructions window, open another terminal and run:\n     python3 {guide}\n",
                      flush=True)
            print(f"\n🧪 Connecting to lab-main ({ip}) and starting backupmanager-lab (the guided version) there.\n"
                  "   Quit it (q) or log out to come back here. The first start sets up its Python packages.\n",
                  flush=True)
            for c in steps:
                subprocess.run(c)
            pw = ""
            try:
                pw = (d / "lab-password").read_text().strip()
            except OSError:
                pass
            prep = ((f"[ -f {LAB_PW_FILE} ] || echo {shlex.quote(pw)} | sudo tee {LAB_PW_FILE} >/dev/null; "
                     if pw else "") + f"chmod +x ~/backupmanager.py; [ -f {LAB_MARKER} ] || echo lab-main | sudo tee {LAB_MARKER} "
                    ">/dev/null; [ -x /usr/local/bin/backupmanager-lab ] || printf '#!/bin/sh\\nexec \"$HOME/"
                    "backupmanager.py\" --lab \"$@\"\\n' | sudo tee /usr/local/bin/backupmanager-lab >/dev/null; "
                    "sudo chmod 755 /usr/local/bin/backupmanager-lab; backupmanager-lab; exec bash -l")
            subprocess.run(["ssh", "-t", *ssh, f"lab@{ip}", prep])
        self.refresh()

    def _lab_down(self) -> None:
        d = self._lab_dir()
        if not (d / "lab-down.sh").exists():
            self._result("🧪 Practice lab", False, "There's no lab folder to remove.")
            return
        self._confirm("🧹 Remove the practice lab?",
                      "Deletes the VMs lab-main, lab-nas and lab-cloud, their disks and snapshots, and the bmlab "
                      f"network. Only the lab — nothing else on this computer. The scripts in {d} stay.",
                      "🧹 Remove it", lambda: (self._run_terminal_steps([lab_cmd(["bash", str(d / "lab-down.sh")])]),
                                               self._lab_show()), variant="error")

    def _lab_info(self) -> None:
        d = self._lab_dir()
        pw = ""
        try:
            pw = (d / "lab-password").read_text().strip()
        except OSError:
            pass
        vms = LAB_VMS + ([LAB_DESKTOP] if (self.state.get("lab") or {}).get("desktop") else [])
        rows = "\n".join(f"  lab-{n:8} {LAB_NET}.{ip:<4}  ssh: {d}/lab-ssh.sh {n}" for n, ip, _x in vms)
        self._show_text("🔑 Lab connection details", f"{rows}\n\nUser: lab    Password: {pw or '(made by lab-up.sh)'}\n"
                        f"SSH key: {d}/id_lab\n\nPretend cloud (MinIO, S3):\n  endpoint  http://{LAB_NET}.12:9000\n"
                        f"  access key labadmin   secret: the password above\n  buckets   backups, locked "
                        f"(Object Lock — nothing can be deleted for 1 day)\n  console   http://{LAB_NET}.12:9001\n\n"
                        "These are lab-only throw-away credentials.")

    def _lab_row_menu(self) -> list:
        e = self._table_row("lab-table", LAB_EXERCISES)
        if not e:
            return []
        i = LAB_EXERCISES.index(e)
        done = set(self.state.get("lab_done") or [])

        def toggle() -> None:
            s = set(self.state.get("lab_done") or [])
            s ^= {e["id"]}
            self.state["lab_done"] = sorted(s)
            save_state(self.state)
            self._lab_show()
        return [("📖 Show the steps", lambda: self._show_text(f"🧪 {i + 1}. {e['title']}",
                                                             f"Where: {e['where']}\n\n{menu_paths_in(e['steps'])}")),
                (("⬜ Mark as not done" if e["id"] in done else "✅ Mark as done"), toggle)]

    # ----- 🧪 lab guide panel (backupmanager-lab only) -----
    def _tutor_break(self) -> None:
        def pick(a: str, title: str, desc: str) -> None:
            def run() -> None:
                def w() -> None:
                    ok, out = lab_fault_run(a)
                    log_activity("Lab", f"Simulated failure: {title}", out)
                    self.call_from_thread(self._result, f"💥 {title}", ok, out + (
                        "" if a == "heal" or not ok else "\n\n💥 › 🩹 Undo every simulated failure puts it right."))
                self.run_worker(w, thread=True, group="lab-fault")
            self._confirm(title, desc + "\n\nOnly lab-main's lab disks and its connections to the other lab VMs are "
                          "touched.", "Do it" if a != "heal" else "Undo them", run, "warning")
        self._menu_fns("💥 Simulate a failure on lab-main", [
            (f"{t}", (lambda a=a, t=t, d=d: pick(a, t, d))) for a, t, d in LAB_FAULTS] +
            [("📋 What's broken right now?", lambda: self.run_worker(
                lambda: self.call_from_thread(self._result, "💥 Simulated failures", True,
                                              lab_fault_run("status")[1] or "Nothing is broken."),
                thread=True, group="lab-fault"))])

    def action_toggle_tutor(self) -> None:
        if LAB_MODE:
            self._tutor_button("hide")

    def _tutor_pos(self) -> int:
        return max(0, min(int(self.state.get("lab_pos") or 0), len(LAB_EXERCISES) - 1))

    def _tutor_done(self, ex: dict, i: int) -> bool:
        cid = ex["tasks"][i][2]
        key = f"{ex['id']}:{i}"
        return key in (self.state.get("lab_ticks") or []) or (bool(cid) and key in getattr(self, "_tutor_auto", set()))

    def _tutor_current(self) -> tuple[dict, int | None]:
        ex = LAB_EXERCISES[self._tutor_pos()]
        return ex, next((i for i in range(len(ex["tasks"])) if not self._tutor_done(ex, i)), None)

    def _tutor_render(self) -> None:
        if not LAB_MODE:
            return
        ex, cur = self._tutor_current()
        pos = self._tutor_pos()
        lines = [f"[bold]🧪 Lab {pos + 1}/{len(LAB_EXERCISES)}: {ex['title']}[/bold]", f"[dim]{ex['where']}[/dim]", ""]
        if ex.get("intro"):
            lines += [f"[italic]{ex['intro']}[/italic]", ""]
        for i, (text, _v, cid) in enumerate(ex["tasks"]):
            text = lab_text(text)
            mark = "✅" if self._tutor_done(ex, i) else ("👉" if i == cur else "⬜")
            body = text if i == cur else (text[:70] + ("…" if len(text) > 70 else ""))
            lines.append(f"{mark} {body}" + ("" if cid or i != cur else "  [dim](tick ✔ when done)[/dim]"))
            lines.append("")
        no_desk = ex["id"] == "desktop" and not lab_has_desktop()
        if no_desk:
            lines.insert(2, "[yellow]This lab has no desktop VM (tick 'desktop client' when creating the lab). "
                            "▶▶ skips it.[/yellow]")
        if cur is None:
            lines.append("[green]All done here — ▶▶ for the next exercise.[/green]")
        win = {} if no_desk else LAB_PHASE_WINDOWS.get(ex["id"], {})
        prog = {"pos": pos, "total": len(LAB_EXERCISES), "title": ex["title"], "where": ex["where"],
                "intro": ex.get("intro", ""),
                "finished": cur is None, "terminals": [list(t) for t in win.get("terminals", [])],
                "gui": bool(win.get("gui")), "updated": time.time(),
                "steps": [{"text": lab_text(t), "done": self._tutor_done(ex, i), "current": i == cur}
                          for i, (t, _v, _c) in enumerate(ex["tasks"])]}
        try:
            LAB_PROGRESS.parent.mkdir(parents=True, exist_ok=True)
            tmp = LAB_PROGRESS.with_suffix(".tmp")
            tmp.write_text(json.dumps(prog))
            tmp.replace(LAB_PROGRESS)
        except OSError:
            pass
        self._tutor_popup(ex, cur)
        done = sum(e["id"] in (self.state.get("lab_done") or []) for e in LAB_EXERCISES)
        lines.append(f"[dim]{done} of {len(LAB_EXERCISES)} exercises finished · checks refresh by themselves[/dim]")
        try:
            self.query_one("#lab-tutor-text", Static).update("\n".join(lines))
        except Exception:
            pass

    @work(thread=True, exclusive=True, group="lab-tutor")
    def _tutor_check(self) -> None:
        ex = LAB_EXERCISES[self._tutor_pos()]
        if any("@@STID@@" in t[0] for t in ex["tasks"]) and not _LAB_STID["id"] and shutil.which("syncthing"):
            _LAB_STID["id"] = syncthing_status().get("id", "")
        auto = set(getattr(self, "_tutor_auto", set()))
        for i, (_t, _v, cid) in enumerate(ex["tasks"]):
            if cid and f"{ex['id']}:{i}" not in auto and lab_check(cid, self.state):
                auto.add(f"{ex['id']}:{i}")
        self._tutor_auto = auto

        def after() -> None:
            if all(self._tutor_done(ex, i) for i in range(len(ex["tasks"]))) and \
                    ex["id"] not in (self.state.get("lab_done") or []):
                self.state["lab_done"] = sorted(set(self.state.get("lab_done") or []) | {ex["id"]})
                save_state(self.state)
                self.notify(f"🧪 Exercise finished: {ex['title']}", timeout=8)
            self._tutor_render()      # (also shows a waiting step pop-up, once no dialog is open)
        self.call_from_thread(after)

    def _tutor_popup(self, ex: dict, cur: int | None) -> None:
        """A new step: show it in the middle of the screen (once), with a button to the right page."""
        key = (ex["id"], cur)
        if key == getattr(self, "_tutor_shown", None) or "PYTEST_CURRENT_TEST" in os.environ and \
                not getattr(self, "_tutor_popups_in_tests", False):
            return
        if len(self.screen_stack) > 1:      # a dialog is open: show it when that's closed
            return
        self._tutor_shown = key
        pos = LAB_EXERCISES.index(ex)
        if cur is None:
            body = f"✅ Exercise {pos + 1} — {ex['title']} — is finished.\n\n▶▶ in the guide panel for the next one."
            self.push_screen(FormModal("🧪 Well done", [{"kind": "note", "value": body}], "▶▶ Next exercise",
                                       "success"), lambda v: v is not None and self._tutor_button("next"))
            return
        text, view, cid = ex["tasks"][cur]
        text = lab_text(text)
        first = cur == 0
        body = ((f"[bold]Exercise {pos + 1}: {ex['title']}[/bold]\n[dim]{ex['where']}[/dim]\n\n"
                 + (f"{ex['intro']}\n\n" if ex.get("intro") else "") if first else "") +
                f"[bold]Step {cur + 1} of {len(ex['tasks'])}[/bold]\n\n{text}\n\n" +
                ("[dim]This step ticks itself once it's done.[/dim]" if cid else
                 "[dim]Tick ✔ in the guide panel when it's done.[/dim]"))
        self.push_screen(FormModal("🧪 Your next step", [{"kind": "note", "value": body}], "▶ Take me there",
                                   "primary"), lambda v: v is not None and self._switch_to_view(view))

    def _tutor_button(self, act: str) -> None:
        ex, cur = self._tutor_current()
        if act in ("prev", "next"):
            self.state["lab_pos"] = max(0, min(self._tutor_pos() + (1 if act == "next" else -1), len(LAB_EXERCISES) - 1))
            save_state(self.state)
            self._tutor_render()
            self._tutor_check()
        elif act == "go":
            if cur is None:
                self.set_status("This exercise is finished — ▶▶ for the next one.")
            else:
                self._switch_to_view(ex["tasks"][cur][1])
        elif act == "tick":
            if cur is None:
                return
            if ex["tasks"][cur][2]:
                self.set_status("Checking… (this step ticks itself when it's really done)")
                self._tutor_check()
                return
            ticks = set(self.state.get("lab_ticks") or [])
            ticks.add(f"{ex['id']}:{cur}")
            self.state["lab_ticks"] = sorted(ticks)
            save_state(self.state)
            self._tutor_check()
        elif act == "break":
            self._tutor_break()
        elif act == "hide":
            try:
                p = self.query_one("#lab-tutor")
                p.display = not p.display
            except Exception:
                pass
        elif act == "wider":     # 50 → 75 → 100 columns → back to 50
            try:
                p = self.query_one("#lab-tutor")
                if p.has_class("wider"):
                    p.remove_class("wider")
                elif p.has_class("wide"):
                    p.remove_class("wide")
                    p.add_class("wider")
                else:
                    p.add_class("wide")
            except Exception:
                pass
        elif act == "full":
            self._tutor_full()

    def _tutor_full(self) -> None:
        """📖 Read in full: the whole exercise in a big window, and how to get the instructions window back."""
        ex, cur = self._tutor_current()
        pos = self._tutor_pos()
        parts = [f"Lab {pos + 1}/{len(LAB_EXERCISES)}: {ex['title']}   ({ex['where']})", ""]
        if ex.get("intro"):
            parts += [ex["intro"], ""]
        for i, (text, _v, _c) in enumerate(ex["tasks"]):
            mark = "✅" if self._tutor_done(ex, i) else ("👉" if i == cur else "⬜")
            parts += [f"{mark} Step {i + 1} of {len(ex['tasks'])}", lab_text(text), ""]
        parts += ["─" * 40,
                  "Lost the instructions window on your own computer? On your computer: Practice Lab › 🪟 Re-open "
                  "the Instructions Window — or, in any terminal there, run:  python3 lab-guide.py  in the lab's "
                  "folder. (F2 hides / shows this panel; ⇔ Wider makes it wider.)"]
        self._show_text(f"🧪 Lab {pos + 1}: {ex['title']}", "\n".join(parts))

