"""backupmanager module: container_common — the shared Docker / Podman pages.

Loaded by backupmanager after its SHA-256 matches; `bm` is the main script (its widgets, windows and helpers).
Docker and Podman use (almost) the same command line, so both pages come from here; docker.py / podman.py only
switch a page on for their runtime.
"""
import json
import os
import re
import shlex
import shutil
import subprocess
import threading
import time

MODULE_VERSION = 1


# ---------------------------------------------------------------------------------------------------------------
# talking to the runtime
class Engine:
    def __init__(self, name: str):
        self.name = name              # "docker" or "podman"
        self.base = [name]            # becomes ["sudo", "-n", name] when the socket needs root
        self.compose: list[str] | None = None
        self.problem = ""

    def run(self, *args: str, timeout: int = 60) -> tuple[int, str]:
        try:
            r = subprocess.run(self.base + list(args), capture_output=True, text=True, timeout=timeout)
            return r.returncode, (r.stdout or "") + (r.stderr if r.returncode else "")
        except FileNotFoundError:
            return 127, f"{self.name} isn't installed"
        except subprocess.TimeoutExpired:
            return 124, f"{self.name} {' '.join(args[:2])} didn't answer within {timeout}s"

    def detect(self, app) -> bool:
        """Can we talk to it, and how (directly, or with sudo)? Also finds the compose command."""
        if not shutil.which(self.name):
            self.problem = f"{self.name} isn't installed on this computer."
            return False
        self.base = [self.name]
        rc, out = self.run("ps", "-q", timeout=20)
        if rc != 0 and re.search(r"permission denied|connect to the docker daemon|Cannot connect", out, re.I):
            if subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode != 0:
                ok = app.call_from_thread(app._prime_sudo)
                if not ok:
                    self.problem = (f"{self.name} needs root here (your user isn't in the '{self.name}' group) and "
                                    "no sudo password was given.")
                    return False
            self.base = ["sudo", "-n", self.name]
            rc, out = self.run("ps", "-q", timeout=20)
        if rc != 0:
            self.problem = out.strip().splitlines()[-1] if out.strip() else f"{self.name} ps failed"
            return False
        self.problem = ""
        if self.run("compose", "version", timeout=20)[0] == 0:
            self.compose = self.base + ["compose"]
        elif shutil.which(f"{self.name}-compose"):
            self.compose = (["sudo", "-n"] if self.base[0] == "sudo" else []) + [f"{self.name}-compose"]
        else:
            self.compose = None
        return True

    # -- lists, normalised between docker's one-JSON-per-line and podman's JSON arrays
    def _json_rows(self, out: str) -> list[dict]:
        out = out.strip()
        if not out:
            return []
        if out.startswith("["):
            try:
                return json.loads(out)
            except ValueError:
                return []
        rows = []
        for line in out.splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                pass
        return rows

    def containers(self) -> list[dict]:
        rc, out = self.run("ps", "-a", "--no-trunc", "--format", "json" if self.name == "podman" else "{{json .}}")
        rows = []
        for c in self._json_rows(out) if rc == 0 else []:
            names = c.get("Names")
            name = names[0] if isinstance(names, list) and names else (names or c.get("Name") or "")
            labels = c.get("Labels") or {}
            if isinstance(labels, str):
                labels = dict(kv.split("=", 1) for kv in labels.split(",") if "=" in kv)
            ports = c.get("Ports") or ""
            if isinstance(ports, list):
                ports = ", ".join(f"{p.get('host_port', '')}->{p.get('container_port', '')}/{p.get('protocol', 'tcp')}"
                                  if p.get("host_port") else f"{p.get('container_port', '')}/{p.get('protocol', 'tcp')}"
                                  for p in ports)
            status = c.get("Status") or ""
            state = (c.get("State") or "").lower()
            if isinstance(c.get("State"), dict):
                state = (c["State"].get("Status") or "").lower()
            rows.append({"id": c.get("ID") or c.get("Id") or "", "name": name, "image": c.get("Image") or "",
                         "state": state, "status": status, "ports": ports.replace("0.0.0.0:", "").replace(":::", ""),
                         "labels": labels or {}, "image_id": c.get("ImageID") or ""})
        return rows

    def stats(self) -> dict[str, tuple[str, str]]:
        rc, out = self.run("stats", "--no-stream", "--format", "json" if self.name == "podman" else "{{json .}}",
                           timeout=40)
        res = {}
        for s in self._json_rows(out) if rc == 0 else []:
            name = s.get("Name") or s.get("name") or ""
            res[name] = (s.get("CPUPerc") or s.get("cpu_percent") or s.get("CPU") or "",
                         (s.get("MemUsage") or s.get("mem_usage") or s.get("MemPerc") or "").split(" / ")[0])
        return res

    def images(self) -> list[dict]:
        rc, out = self.run("images", "--format", "json" if self.name == "podman" else "{{json .}}")
        rows = []
        for i in self._json_rows(out) if rc == 0 else []:
            if "Repository" in i:
                ref = f"{i.get('Repository')}:{i.get('Tag')}"
                size = i.get("Size") or ""
                created = i.get("CreatedSince") or i.get("CreatedAt") or ""
            else:
                names = i.get("Names") or i.get("RepoTags") or []
                ref = names[0] if names else "<none>:<none>"
                sz = i.get("Size") or 0
                size = bm.human_size(int(sz)) if isinstance(sz, (int, float)) else str(sz)
                created = i.get("CreatedSince") or i.get("CreatedAt") or ""
            rows.append({"id": (i.get("ID") or i.get("Id") or "").replace("sha256:", "")[:12], "ref": ref,
                         "size": size, "created": created, "dangling": ref.startswith("<none>")})
        return rows

    def volumes(self) -> list[dict]:
        rc, out = self.run("volume", "ls", "--format", "json" if self.name == "podman" else "{{json .}}")
        vols = [{"name": v.get("Name") or v.get("name") or "", "driver": v.get("Driver") or v.get("driver") or ""}
                for v in (self._json_rows(out) if rc == 0 else [])]
        rc, out = self.run("volume", "ls", "-q", "--filter", "dangling=true")
        unused = set(out.split()) if rc == 0 else set()
        for v in vols:
            v["unused"] = v["name"] in unused
        return vols

    def networks(self) -> list[dict]:
        rc, out = self.run("network", "ls", "--format", "json" if self.name == "podman" else "{{json .}}")
        nets = [{"name": n.get("Name") or n.get("name") or "", "driver": n.get("Driver") or n.get("driver") or ""}
                for n in (self._json_rows(out) if rc == 0 else [])]
        rc, out = self.run("network", "ls", "--filter", "dangling=true", "--format", "{{.Name}}")
        unused = set(out.split()) if rc == 0 else set()
        for n in nets:
            n["unused"] = n["name"] in unused and n["name"] not in ("bridge", "host", "none", "podman")
        return nets


def stacks_from(containers: list[dict]) -> list[dict]:
    """Compose projects, from the labels compose puts on its containers."""
    st: dict[str, dict] = {}
    for c in containers:
        lab = c["labels"]
        proj = lab.get("com.docker.compose.project") or lab.get("io.podman.compose.project")
        if not proj:
            continue
        s = st.setdefault(proj, {"name": proj, "dir": lab.get("com.docker.compose.project.working_dir", ""),
                                 "files": lab.get("com.docker.compose.project.config_files", ""),
                                 "containers": [], "running": 0})
        s["containers"].append(c)
        s["running"] += c["state"] == "running"
    return sorted(st.values(), key=lambda s: s["name"])


def health_flag(c: dict) -> str:
    st = c["status"].lower()
    if c["state"] == "running":
        if "unhealthy" in st:
            return "❌"
        if "restarting" in st:
            return "⚠️"
        return "✅"
    if c["state"] in ("restarting",):
        return "⚠️"
    if c["state"] in ("exited", "dead") and re.search(r"exited \((?!0\))", st):
        return "❌"
    return "○"


# ---------------------------------------------------------------------------------------------------------------
# the page
class Page:
    def __init__(self, app, view_id: str, engine_name: str):
        self.app, self.view, self.eng = app, view_id, Engine(engine_name)
        self.p = f"cm-{engine_name}"            # widget id prefix
        self.ready = False
        self.containers: list[dict] = []
        self.stacks: list[dict] = []
        self.images: list[dict] = []
        self.volumes: list[dict] = []
        self.networks: list[dict] = []
        self.updates: set[str] = set()          # container names whose image has a newer pull
        self._busy = False
        self._last = 0.0

    # -- building
    def mount(self) -> None:
        B, L, H, D = bm.Button, bm.Label, bm.Horizontal, bm.DataTable
        body = self.app.query_one(f"#{self.view}-body")
        body.remove_children()
        p = self.p
        cols = {"ct": ("", "Container", "Image", "State", "Ports", "CPU", "Memory", "Stack"),
                "st": ("", "Stack", "Running", "Folder"),
                "im": ("Image", "ID", "Size", "Created", "Used by"),
                "vo": ("Volume", "Driver", "In use")}
        tables = {}
        for k, c in cols.items():   # columns are set before mounting
            t = tables[k] = D(id=f"{p}-{k}")
            t.add_columns(*c)
            t.cursor_type = "row"
        body.mount(
            L(f"⏳ Connecting to {self.eng.name}…", id=f"{p}-status", classes="hint"),
            H(B("🔄 Refresh", id=f"{p}-refresh"), B("⬆ Check for Newer Images…", id=f"{p}-updates"),
              B("🧹 Clean Up…", variant="warning", id=f"{p}-cleanup"),
              B("📈 Live Resource Use", id=f"{p}-stats"), classes="toolbar"),
            L("📦 Containers — Enter on one for its actions", id=f"{p}-ct-label", classes="section-header"),
            tables["ct"],
            L("🧩 Compose stacks", id=f"{p}-st-label", classes="section-header"),
            tables["st"],
            L("🖼 Images", id=f"{p}-im-label", classes="section-header"),
            tables["im"],
            L("💾 Volumes", id=f"{p}-vo-label", classes="section-header"),
            tables["vo"],
        )
        mb = self.app.module_buttons = getattr(self.app, "module_buttons", {})
        mb[f"{p}-refresh"] = lambda: self.refresh(force=True)
        mb[f"{p}-updates"] = self.check_updates
        mb[f"{p}-cleanup"] = self.cleanup
        mb[f"{p}-stats"] = self.live_stats
        rm = self.app.module_row_menus = getattr(self.app, "module_row_menus", {})
        rm[f"{p}-ct"] = self.container_menu
        rm[f"{p}-st"] = self.stack_menu
        rm[f"{p}-im"] = self.image_menu
        rm[f"{p}-vo"] = self.volume_menu
        self.app.set_interval(15.0, lambda: self.refresh() if self.app.current_view == self.view else None)

    # -- data
    def refresh(self, force: bool = False) -> None:
        if self._busy or (not force and time.time() - self._last < 5):
            return
        self._busy = True
        self.app.run_worker(self._load, thread=True, group=f"{self.p}-load")

    def _load(self) -> None:
        try:
            if not self.ready:
                self.ready = self.eng.detect(self.app)
            if not self.ready:
                self.app.call_from_thread(self._show_problem)
                return
            cs = self.eng.containers()
            stats = self.eng.stats() if any(c["state"] == "running" for c in cs) else {}
            for c in cs:
                c["cpu"], c["mem"] = stats.get(c["name"], ("", ""))
            ims, vols = self.eng.images(), self.eng.volumes()
            self.app.call_from_thread(self._render, cs, ims, vols)
        finally:
            self._busy = False
            self._last = time.time()

    def _show_problem(self) -> None:
        self.app.query_one(f"#{self.p}-status", bm.Label).update(f"❌ {self.eng.problem}")

    def _render(self, cs, ims, vols) -> None:
        self.containers, self.images, self.volumes = cs, ims, vols
        self.stacks = stacks_from(cs)
        D = bm.DataTable
        t = self.app.query_one(f"#{self.p}-ct", D)
        cur = t.cursor_row
        t.clear()
        for c in cs:
            up = " ⬆" if c["name"] in self.updates else ""
            t.add_row(health_flag(c), c["name"] + up, c["image"][:48], c["status"][:34], c["ports"][:40],
                      c.get("cpu", ""), c.get("mem", ""), c["labels"].get("com.docker.compose.project", ""))
        if cur is not None and t.row_count:
            t.move_cursor(row=min(cur, t.row_count - 1))
        st = self.app.query_one(f"#{self.p}-st", D)
        st.clear()
        for s in self.stacks:
            n = len(s["containers"])
            st.add_row("✅" if s["running"] == n else ("○" if not s["running"] else "⚠️"), s["name"],
                       f"{s['running']} / {n}", s["dir"])
        used = {}
        for c in cs:
            used.setdefault(c["image"], []).append(c["name"])
        im = self.app.query_one(f"#{self.p}-im", D)
        im.clear()
        for i in ims:
            users = used.get(i["ref"], []) + used.get(i["ref"].split(":")[0] if i["ref"].endswith(":latest") else "", [])
            im.add_row(i["ref"][:60], i["id"], str(i["size"]), str(i["created"])[:24], ", ".join(users)[:50] or "—")
        vo = self.app.query_one(f"#{self.p}-vo", D)
        vo.clear()
        for v in vols:
            vo.add_row(v["name"][:64], v["driver"], "no" if v["unused"] else "yes")
        bad = sum(health_flag(c) in ("❌", "⚠️") for c in cs)
        running = sum(c["state"] == "running" for c in cs)
        via = " (via sudo)" if self.eng.base[0] == "sudo" else ""
        self.app.query_one(f"#{self.p}-status", bm.Label).update(
            f"{self.eng.name}{via}: {running} running of {len(cs)} containers, {len(self.stacks)} compose stack(s), "
            f"{len(ims)} images, {len(vols)} volumes" + (f" — [bold]{bad} need attention[/bold]" if bad else "")
            + ("" if self.eng.compose else (" — compose isn't installed (Debian / Ubuntu: sudo apt install "
                                            "docker-compose-v2, or docker-compose)" if self.eng.name == "docker"
                                            else " — compose isn't installed (podman-compose)")))
        self.app.query_one(f"#{self.p}-ct-label", bm.Label).update(
            f"📦 Containers ({len(cs)}) — Enter on one for its actions" + (f" — ⬆ {len(self.updates)} with a newer "
                                                                           "image pulled" if self.updates else ""))

    def _sel(self, key: str, rows: list) -> dict | None:
        try:
            r = self.app.query_one(f"#{self.p}-{key}", bm.DataTable).cursor_row
        except Exception:
            return None
        return rows[r] if r is not None and 0 <= r < len(rows) else None

    # -- running things
    def _run(self, title: str, args: list[str], refresh: bool = True, ok_msg: str = "") -> None:
        def work() -> None:
            rc, out = self.eng.run(*args, timeout=600)
            self.app.call_from_thread(self.app._result, title, rc == 0,
                                      (ok_msg or "Done.") if rc == 0 else out.strip()[-1500:] or f"exit {rc}")
            if refresh:
                self.app.call_from_thread(self.refresh, True)
        self.app.set_status(f"⏳ {title}…")
        self.app.run_worker(work, thread=True, group=f"{self.p}-op")

    def _progress(self, title: str, cmd: list[str]) -> None:
        self.app._engine_restore_run(title, cmd, dict(os.environ))
        self.app.set_timer(3.0, lambda: self.refresh(True))

    def _terminal(self, cmd: list[str], banner: str) -> None:
        with self.app.suspend():
            print("\033[2J\033[H" + banner, flush=True)
            try:
                subprocess.run(cmd)
            except KeyboardInterrupt:
                pass
            try:
                input("\nPress Enter to return to backupmanager… ")
            except (EOFError, KeyboardInterrupt):
                pass
        self.refresh(True)

    def _text(self, title: str, args: list[str], timeout: int = 60) -> None:
        def work() -> None:
            rc, out = self.eng.run(*args, timeout=timeout)
            self.app.call_from_thread(self.app._show_text, title, out.strip() or "(nothing)")
        self.app.run_worker(work, thread=True, group=f"{self.p}-text")

    def _compose(self, s: dict, *args: str) -> list[str] | None:
        if not self.eng.compose:
            self.app._result("Compose", False, f"Neither '{self.eng.name} compose' nor '{self.eng.name}-compose' is "
                                               "installed, so stacks can't be managed from here.")
            return None
        cmd = list(self.eng.compose) + ["-p", s["name"]]
        if s["dir"]:
            cmd += ["--project-directory", s["dir"]]
        for f in [x for x in s["files"].split(",") if x]:
            cmd += ["-f", f]
        return cmd + list(args)

    # -- container menu
    def container_menu(self) -> list:
        c = self._sel("ct", self.containers)
        if not c:
            return []
        n, running = c["name"], c["state"] == "running"
        items = []
        if running:
            items += [("⏹ Stop", lambda: self._run(f"Stop {n}", ["stop", n])),
                      ("🔁 Restart", lambda: self._run(f"Restart {n}", ["restart", n])),
                      ("🖥 Open a shell inside", lambda: self._terminal(
                          self.eng.base + ["exec", "-it", n, "sh", "-c",
                                           "command -v bash >/dev/null 2>&1 && exec bash || exec sh"],
                          f">>> Shell in {n} — type 'exit' to come back.\n"))]
        else:
            items.append(("▶ Start", lambda: self._run(f"Start {n}", ["start", n])))
        items += [("📜 Logs (last 300 lines)", lambda: self._text(f"📜 {n} — logs", ["logs", "--tail", "300", "-t", n])),
                  ("📡 Follow the logs live (Ctrl+C to stop)", lambda: self._terminal(
                      self.eng.base + ["logs", "-f", "--tail", "100", n], f">>> Live logs of {n} — Ctrl+C to stop.\n")),
                  ("🔍 Inspect (full settings)", lambda: self._text(f"🔍 {n}", ["inspect", n]))]
        proj = c["labels"].get("com.docker.compose.project")
        if n in self.updates and proj:
            svc = c["labels"].get("com.docker.compose.service", "")
            s = next((x for x in self.stacks if x["name"] == proj), None)
            if s and svc:
                items.append(("⬆ Recreate with the newer image", lambda: self._stack_cmd(
                    s, f"⬆ Updating {n}", "up", "-d", svc)))
        items.append(("🗑 Remove…", lambda: self._remove_container(c)))
        return items

    def _remove_container(self, c: dict) -> None:
        n = c["name"]
        proj = c["labels"].get("com.docker.compose.project")
        self.app._confirm(f"Remove container {n}?",
                          (f"It's running — it will be stopped first.\n" if c["state"] == "running" else "")
                          + "Its named volumes are kept (only the container goes)."
                          + (f"\n\n⚠️ It belongs to the compose stack '{proj}': 'up' on that stack will create it "
                             "again." if proj else ""), "Remove", lambda: self._run(f"Remove {n}", ["rm", "-f", n]))

    # -- stacks
    def stack_menu(self) -> list:
        s = self._sel("st", self.stacks)
        if not s:
            return []
        nm = s["name"]
        return [("▶ Up (start / create everything)", lambda: self._stack_cmd(s, f"▶ {nm} up", "up", "-d")),
                ("🔁 Restart", lambda: self._stack_cmd(s, f"🔁 Restarting {nm}", "restart")),
                ("⬆ Update: pull newer images & recreate", lambda: self._stack_update(s)),
                ("📜 Logs (last 200 lines per service)", lambda: self._stack_text(s, "logs", "--tail", "200", "-t")),
                ("📝 Show the compose file", lambda: self._show_compose(s)),
                ("⏹ Down (stop & remove its containers)…", lambda: self.app._confirm(
                    f"Take '{nm}' down?", "Stops and removes the stack's containers and networks. Volumes and the "
                    "compose files are kept, so ▶ Up brings it back.", "Down",
                    lambda: self._stack_cmd(s, f"⏹ {nm} down", "down")))]

    def _stack_cmd(self, s: dict, title: str, *args: str) -> None:
        cmd = self._compose(s, *args)
        if cmd:
            self._progress(title, cmd)

    def _stack_update(self, s: dict) -> None:
        pull, up = self._compose(s, "pull"), self._compose(s, "up", "-d")
        if pull and up:
            self._progress(f"⬆ Updating {s['name']}", ["bash", "-c", f"{shlex.join(pull)} && {shlex.join(up)}"])

    def _stack_text(self, s: dict, *args: str) -> None:
        cmd = self._compose(s, *args)
        if not cmd:
            return

        def work() -> None:
            try:
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
                out = (r.stdout or "") + (r.stderr or "")
            except subprocess.TimeoutExpired:
                out = "(timed out)"
            self.app.call_from_thread(self.app._show_text, f"🧩 {s['name']} — {' '.join(args[:1])}", out.strip()[-60000:])
        self.app.run_worker(work, thread=True, group=f"{self.p}-text")

    def _show_compose(self, s: dict) -> None:
        texts = []
        for f in [x for x in s["files"].split(",") if x] or [os.path.join(s["dir"], "docker-compose.yml")]:
            try:
                texts.append(f"# {f}\n" + open(f, encoding="utf-8", errors="replace").read())
            except OSError as e:
                texts.append(f"# {f}\n(can't read it: {e.strerror})")
        self.app._show_text(f"📝 {s['name']}", "\n\n".join(texts))

    # -- images / volumes
    def image_menu(self) -> list:
        i = self._sel("im", self.images)
        if not i:
            return []
        items = []
        if not i["dangling"]:
            items.append(("⬇ Pull the newest version", lambda: self._progress(
                f"⬇ Pulling {i['ref']}", self.eng.base + ["pull", i["ref"]])))
        items.append(("🗑 Remove this image…", lambda: self.app._confirm(
            f"Remove image {i['ref']}?", "Images still used by a container can't be removed (you'll see the error).",
            "Remove", lambda: self._run(f"Remove image {i['ref']}", ["rmi", i["id"] if i["dangling"] else i["ref"]]))))
        return items

    def volume_menu(self) -> list:
        v = self._sel("vo", self.volumes)
        if not v:
            return []
        items = [("🔍 Inspect (where its data lives)", lambda: self._text(f"💾 {v['name']}", ["volume", "inspect", v["name"]]))]
        if v["unused"]:
            items.append(("🗑 Delete this volume and its data…", lambda: self.app._confirm(
                f"Delete volume {v['name']}?", "⚠️ Its data is deleted for good. No container uses it right now.",
                "Delete", lambda: self._run(f"Delete volume {v['name']}", ["volume", "rm", v["name"]]))))
        return items

    # -- clean-up with a preview
    def cleanup(self) -> None:
        if not self.ready:
            self.refresh(True)
            return
        stopped = [c for c in self.containers if c["state"] in ("exited", "created", "dead")]
        dangling = [i for i in self.images if i["dangling"]]
        unused_v = [v for v in self.volumes if v["unused"]]

        def work() -> None:
            nets = [n for n in self.eng.networks() if n["unused"]]
            self.app.call_from_thread(self._cleanup_form, stopped, dangling, unused_v, nets)
        self.app.run_worker(work, thread=True, group=f"{self.p}-op")

    def _cleanup_form(self, stopped, dangling, unused_v, nets) -> None:
        def lst(xs, key):
            return ("\n".join(f"   • {x[key]}" for x in xs[:12]) + (f"\n   … and {len(xs) - 12} more" if len(xs) > 12 else "")
                    if xs else "   (none)")
        fields = [
            {"kind": "note", "value": "Nothing is deleted until you press Clean Up — tick what should go:"},
            {"kind": "checkbox", "id": "c", "value": bool(stopped), "label": f"Stopped containers ({len(stopped)}) — a compose stack's ones come back with ▶ Up"},
            {"kind": "note", "value": lst(stopped, "name")},
            {"kind": "checkbox", "id": "i", "value": bool(dangling), "label": f"Untagged (dangling) images ({len(dangling)})"},
            {"kind": "note", "value": lst(dangling, "id")},
            {"kind": "checkbox", "id": "n", "value": bool(nets), "label": f"Unused networks ({len(nets)})"},
            {"kind": "note", "value": lst(nets, "name")},
            {"kind": "checkbox", "id": "v", "value": False,
             "label": f"⚠️ Unused volumes — their DATA is deleted ({len(unused_v)}) — off by default"},
            {"kind": "note", "value": lst(unused_v, "name")},
        ]

        def go(v: dict | None) -> None:
            if not v:
                return
            steps = []
            if v.get("c") and stopped:
                steps.append(["rm"] + [c["name"] for c in stopped])
            if v.get("i") and dangling:
                steps.append(["rmi"] + [i["id"] for i in dangling])
            if v.get("n") and nets:
                steps.append(["network", "rm"] + [n["name"] for n in nets])
            if v.get("v") and unused_v:
                steps.append(["volume", "rm"] + [x["name"] for x in unused_v])
            if not steps:
                return

            def work() -> None:
                notes = []
                for st in steps:
                    rc, out = self.eng.run(*st, timeout=600)
                    notes.append(("✅ " if rc == 0 else "⚠️ ") + f"{' '.join(st[:2]) if st[0] in ('network', 'volume') else st[0]}"
                                 + f": {len(st) - (2 if st[0] in ('network', 'volume') else 1)} item(s)"
                                 + ("" if rc == 0 else f" — {out.strip()[-300:]}"))
                self.app.call_from_thread(self.app._result, f"{self.eng.name} clean-up",
                                          all(n.startswith("✅") for n in notes), "\n".join(notes))
                self.app.call_from_thread(self.refresh, True)
            self.app.run_worker(work, thread=True, group=f"{self.p}-op")

        self.app.push_screen(bm.FormModal(f"🧹 {self.eng.name} clean-up", fields, "Clean Up", "warning"), go)

    # -- newer images
    def check_updates(self) -> None:
        refs = sorted({c["image"] for c in self.containers if c["state"] == "running" and
                       not c["image"].startswith(("sha256:", "<none>")) and "@sha256:" not in c["image"]})
        if not refs:
            self.app._result("Newer images", True, "No running containers with a tagged image.")
            return
        self.app._confirm("⬆ Check for newer images?",
                          f"Pulls the newest version of {len(refs)} image(s) used by running containers "
                          "(downloads, but restarts nothing). Containers whose image got newer are marked ⬆; "
                          "recreate them from their own menu, or ⬆ Update their compose stack.\n\n"
                          + "\n".join(f"• {r}" for r in refs[:20]), "Check", lambda: self._pull_all(refs), "primary")

    def _pull_all(self, refs: list[str]) -> None:
        def work() -> None:
            notes = []
            for n, r in enumerate(refs, 1):
                self.app.call_from_thread(self.app.set_status, f"⬇ [{n}/{len(refs)}] {r}…")
                rc, out = self.eng.run("pull", r, timeout=1800)
                if rc != 0:
                    notes.append(f"⚠️ {r}: {out.strip().splitlines()[-1][-160:] if out.strip() else 'pull failed'}")
            newer = set()
            for c in self.containers:
                if c["state"] != "running" or c["image"] not in refs:
                    continue
                rc1, have = self.eng.run("inspect", "-f", "{{.Image}}", c["name"])
                rc2, want = self.eng.run("image", "inspect", "-f", "{{.Id}}", c["image"])
                if rc1 == 0 and rc2 == 0 and have.strip() and want.strip() and have.strip() != want.strip():
                    newer.add(c["name"])
            self.updates = newer
            msg = (f"{len(newer)} container(s) can be updated: {', '.join(sorted(newer))}." if newer else
                   "Everything is up to date.") + ("\n\n" + "\n".join(notes) if notes else "")
            self.app.call_from_thread(self.app._result, "Newer images", not notes, msg)
            self.app.call_from_thread(self.refresh, True)
        self.app.run_worker(work, thread=True, group=f"{self.p}-op")

    def live_stats(self) -> None:
        self._terminal(self.eng.base + ["stats"], f">>> {self.eng.name} stats — Ctrl+C to stop.\n")


# ---------------------------------------------------------------------------------------------------------------
_pages: dict[str, Page] = {}


def attach(app, view_id: str, engine_name: str) -> None:
    if view_id in _pages:
        return
    pg = _pages[view_id] = Page(app, view_id, engine_name)
    pg.mount()


def show(app, view_id: str) -> None:
    pg = _pages.get(view_id)
    if pg:
        pg.refresh(force=True)
