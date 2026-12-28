"""Round 9, area "containers and rehearsal": "couldn't ask" is an answer of its own; a container a job stopped is always started
again; the rehearsal never says more came back than did. Each test runs the thing, with a stand-in docker / virsh."""
import json
import os
import re
import shlex
import shutil
import subprocess
import time
import types
from pathlib import Path

import pytest
from conftest import load_bm
from test_round8_backrest_root import Run, plan_of
from test_round8_containers_plugins_monitor import CC, FakeApp
from test_round8_guide_vms_rehearsal import fake, inside, needs, step, vm_of

BM = load_bm()
ROOT = Path(__file__).resolve().parents[1]

# a docker that remembers: ct/NAME holds "Running Paused"; "down" = the service doesn't answer; "wait.NAME" = this stop takes until
# that file is gone (the container has stopped already); "gone.after.stop": the service goes away right after a stop
DOCKER = r"""D=@@; echo "$*" >> "$D/calls"
[[ -e "$D/down" ]] && { echo "Cannot connect to the Docker daemon" >&2; exit 1; }
n="${@: -1}"
case "$1" in
    ps) ls "$D/ct" ;;
    inspect) [[ -f "$D/ct/$n" ]] || { echo "Error: No such object: $n" >&2; exit 1; }; cat "$D/ct/$n" ;;
    stop) echo "false false" > "$D/ct/$n"; [[ -e "$D/gone.after.stop" ]] && mv "$D/gone.after.stop" "$D/down"
          for _ in $(seq 400); do [[ -e "$D/wait.$n" ]] || break; sleep 0.1; done ;;
    pause) echo "true true" > "$D/ct/$n" ;;
    unpause) [[ "$(cat "$D/ct/$n")" == "true true" ]] || { echo "not paused" >&2; exit 1; }; echo "true false" > "$D/ct/$n" ;;
    start) [[ -f "$D/ct/$n" ]] || exit 1
           # (needs.NAME: it runs inside that one's network — network_mode: service:X — and can't start while that one is down)
           if [[ -f "$D/needs.$n" ]] && [[ "$(cat "$D/ct/$(cat "$D/needs.$n")")" != "true false" ]]; then
               echo "Error response from daemon: cannot join network of a non running container" >&2; exit 1; fi
           echo "true false" > "$D/ct/$n" ;;
esac
"""


class World:
    """Jobs of any kind, made by the app's own generators, all in one throw-away folder, with that docker."""

    def __init__(self, tmp_path, monkeypatch) -> None:
        needs("flock", "awk")
        self.t = tmp_path
        for n in ("SCRIPTS_DIR", "SYSTEMD_USER_DIR", "RESTIC_LOGS_DIR", "HOOKS_DIR"):
            monkeypatch.setattr(BM, n, tmp_path / n)
            (tmp_path / n).mkdir()
        monkeypatch.setattr(BM, "SYNC_LOGS_DIR", tmp_path / "SYNC_LOGS_DIR")     # (its own: the shared one holds other tests' syncs, 2026-12-22)
        monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
        monkeypatch.setattr(BM, "container_cli_plain", lambda: "docker")
        (tmp_path / "ct").mkdir()
        fake(tmp_path / "bin", "docker", DOCKER.replace("@@", shlex.quote(str(tmp_path))))
        self.src = tmp_path / "data"
        self.src.mkdir()
        (self.src / "a.txt").write_text("one")
        assert BM.ensure_sync_marker(str(self.src))[0]
        (tmp_path / "pw").write_text("test-password\n")
        self.env = {**os.environ, "PATH": f"{tmp_path}/bin:{os.environ['PATH']}", "BM_RESUME_WAIT": "0", "BM_MANUAL": "1",
                    "BM_STOP_WAIT": "5", "XDG_CACHE_HOME": str(tmp_path / "cache")}
        self.hooks = tmp_path / "HOOKS_DIR"

    def ct(self, name: str, state: str = "") -> str:
        if state:
            (self.t / "ct" / name).write_text(state + "\n")
        return (self.t / "ct" / name).read_text().strip()

    def calls(self, verb: str) -> list:
        f = self.t / "calls"
        return [x for x in (f.read_text().splitlines() if f.exists() else []) if x.split()[0] == verb]

    def job(self, kind: str, name: str, *cts: str, mode: str = "stop") -> None:
        steps = [{"type": "quiesce", "mode": mode, "containers": list(cts), "label": "hold"}] if cts else []
        repo = self.t / f"repo-{name}"
        st = {"restic_jobs": [], "backup_jobs": [], "backrest_jobs": [], "syncs": [], "notify": {}}
        self.kind, self.name = kind, name
        if kind == "plan":
            run = Run(self.t, plan_of(name, str(repo), paths=[str(self.src)]))
            hook = run.pw.with_name(f"{name}.pre.sh")
            text = BM.pre_hook_script(steps, "docker", True).replace("/etc/backupmanager", str(self.t / "sys/etc/backupmanager"))
            self.cmd, self.penv = ["unshare", "-rm", "bash", str(run.script)], {**run.env, **self.env}
            hook.write_text(text)
            hook.chmod(0o700)
            self.note = run.pw.with_name(f"{name}.resume")
            return
        if kind == "sync":
            needs("rclone")
            dest = self.t / f"to-{name}"
            dest.mkdir()
            assert BM.ensure_sync_marker(str(dest))[0]
            j = {"id": name, "label": name, "source": str(self.src), "dest": str(dest), "mode": "oneway", "tool": "rclone",
                 "trigger": "manual", "pre_steps": steps}
            ok, err = BM.apply_sync_job({**st, "syncs": [j]}, j)
            assert ok, err
            script = Path(j["script_path"])
        else:
            needs({"tar": "tar"}.get(kind, kind))
            j = {"name": name, "source": str(self.src), "sources": [str(self.src)], "password_file": str(self.t / "pw"), "repo": str(repo),
                 "keep_daily": 7, "keep_weekly": 4, "keep_monthly": 6, "schedule": "manual", "pre_steps": steps, "create_marker": False}
            if kind == "restic":
                assert BM.generate_restic_backup_files(j, st)[0]
                script = BM.SCRIPTS_DIR / f"restic-backup-{name}.sh"
            else:
                j["engine"] = kind
                repo.mkdir()
                assert BM.generate_engine_backup_files(j, {**st, "backup_jobs": [j]})[0]
                script = BM.backup_script_path(kind, name)
        assert BM.install_pre_hook(kind, j)[0]
        t = script.read_text()
        script.write_text(t.replace('export PATH="', f'export PATH="{self.t}/bin:'))
        self.cmd, self.penv = ["bash", str(script)], self.env
        self.note = BM.pre_hook_path(kind, j).with_name(BM.pre_hook_path(kind, j).name.replace(".pre.sh", ".resume"))

    def start(self) -> subprocess.Popen:
        return subprocess.Popen(self.cmd, env=self.penv, stdout=open(self.t / f"out.{self.name}", "a"), stderr=subprocess.STDOUT)

    def run(self) -> int:
        return self.start().wait(timeout=120)

    def out(self) -> str:
        """What the last run said, on screen and in its logs."""
        logs = [p for p in self.t.rglob("*.log")] + (list(Path(BM.SYNC_LOGS_DIR).glob("*.log")) if self.kind == "sync" else []) + \
            (list(Path(BM.backup_logs_dir(self.kind)).glob(f"{self.name}-*.log")) if self.kind in ("borg", "kopia", "tar") else [])
        return (self.t / f"out.{self.name}").read_text() + "".join(p.read_text(errors="replace") for p in logs)


def until(cond, secs: float = 30) -> None:
    end = time.time() + secs
    while not cond():
        assert time.time() < end, "it never came"
        time.sleep(0.05)


KINDS = ["restic", "borg", "kopia", "tar", "sync", "plan"]


# ---------- a container that was stopped is started again
@pytest.mark.parametrize("kind", KINDS)
def test_a_container_that_couldnt_be_started_is_tried_again(tmp_path, monkeypatch, kind):
    """The service didn't answer as the job ended: the note was thrown away, and the app stayed down, every later run "fine"."""
    w = World(tmp_path, monkeypatch)
    w.ct("web", "true false")
    w.job(kind, f"again{kind}", "web")
    (tmp_path / "gone.after.stop").touch()
    w.run()
    assert w.ct("web") == "false false" and w.note.read_text() == "start docker web\n", w.out()[-2500:]
    (tmp_path / "down").unlink()
    assert w.run() == 0, w.out()[-2500:]
    assert w.ct("web") == "true false" and not w.note.exists(), w.out()[-2500:]
    n = len(w.calls("start"))
    assert w.run() == 0 and len(w.calls("start")) == n + 1 and w.ct("web") == "true false"      # (an ordinary run: once)
    assert not w.note.exists() and not w.note.with_suffix(".held").exists()


def test_a_container_that_wont_start_is_given_time_between_tries(tmp_path, monkeypatch):
    """A service that needs a moment gets it: 2, 5 and 10 seconds between the first tries, 2 and 5 after the others — never a
    wait after the last try, and never all tries at once (break-it check, 2026-12-22: no test noticed the waits gone)."""
    w = World(tmp_path, monkeypatch)
    w.env.pop("BM_RESUME_WAIT")
    fake(tmp_path / "bin", "sleep", f'echo "$1" >> {shlex.quote(str(tmp_path))}/slept\n')
    w.ct("web", "true false")
    w.job("sync", "slowsync", "web")
    (tmp_path / "gone.after.stop").touch()
    w.run()
    assert w.ct("web") == "false false", w.out()[-2500:]
    slept = (tmp_path / "slept").read_text().split() if (tmp_path / "slept").exists() else []
    assert " 2 5 10 2 5 " in f" {' '.join(slept)} ", (slept, w.out()[-2500:])


@pytest.mark.parametrize("order", [("traefik", "gerbil", "pangolin"), ("gerbil", "traefik", "pangolin")])
@pytest.mark.parametrize("kind", KINDS)
def test_a_container_inside_anothers_network_is_started_after_it(tmp_path, monkeypatch, kind, order):
    """2026-12-21, a Pangolin stack: traefik runs in gerbil's network (network_mode: service:gerbil). The job stopped traefik,
    gerbil, pangolin and started them again in that same order: traefik couldn't start while gerbil was down, and stayed down.
    The last one stopped is started first, and one that still won't start is tried again after the others — whatever order
    the step lists them in."""
    w = World(tmp_path, monkeypatch)
    for c in order:
        w.ct(c, "true false")
    (tmp_path / "needs.traefik").write_text("gerbil\n")
    w.job(kind, f"net{kind}", *order)
    assert w.run() == 0, w.out()[-2500:]
    assert [w.ct(c) for c in order] == ["true false"] * 3, w.out()[-2500:]
    assert not w.note.exists() and "start it by hand" not in w.out(), w.out()[-2500:]
    assert [x.split()[-1] for x in w.calls("start")][:1] == ["pangolin"]     # (the last one stopped, first)


@pytest.mark.parametrize("kind", KINDS)
def test_a_second_run_never_starts_what_the_first_one_stopped(tmp_path, monkeypatch, kind):
    """Run Now while the timer's run copies: the second, that did nothing, started the container under the first."""
    w = World(tmp_path, monkeypatch)
    w.ct("web", "true false")
    w.job(kind, f"twice{kind}", "web")
    (tmp_path / "wait.web").touch()
    first = w.start()
    until(lambda: w.ct("web") == "false false")
    assert w.run() == 4 and "already" in w.out().lower(), w.out()[-2500:]
    assert w.ct("web") == "false false" and not w.calls("start") and w.note.exists()
    (tmp_path / "wait.web").unlink()
    assert first.wait(timeout=120) == 0 and w.ct("web") == "true false", w.out()[-2500:]


@pytest.mark.parametrize("first, second", [("restic", "sync"), ("tar", "restic"), ("sync", "tar")])
@pytest.mark.parametrize("longer", ["first", "second"])
def test_two_jobs_that_stop_one_container(tmp_path, monkeypatch, first, second, longer):
    """The one that ended first started it while the other still copied its files."""
    w = World(tmp_path, monkeypatch)
    w.ct("web", "true false")
    w.ct("other", "true false")
    w.job(first, "jobone", "web")
    (tmp_path / "wait.web").touch()
    a = w.start()
    until(lambda: w.ct("web") == "false false")
    w.job(second, "jobtwo", "web", "other")
    if longer == "first":
        assert w.run() == 0, w.out()[-2500:]
        assert w.ct("web") == "false false" and w.ct("other") == "true false", w.out()[-2500:]      # (only what it alone needed)
        (tmp_path / "wait.web").unlink()
        assert a.wait(timeout=120) == 0
    else:
        (tmp_path / "wait.other").touch()
        b = w.start()
        until(lambda: w.ct("other") == "false false")
        (tmp_path / "wait.web").unlink()
        assert a.wait(timeout=120) == 0 and w.ct("web") == "false false", w.out()[-2500:]
        (tmp_path / "wait.other").unlink()
        assert b.wait(timeout=120) == 0
    assert w.ct("web") == "true false" and w.ct("other") == "true false", w.out()[-2500:]
    assert len(w.calls("start")) == 2 and not list(w.hooks.glob("*.resume")) and not list(w.hooks.glob("*.held"))


def test_a_job_killed_outright_leaves_its_container_to_the_next_one(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    w.ct("web", "true false")
    w.job("tar", "killed", "web")
    (tmp_path / "wait.web").touch()
    p = w.start()
    until(lambda: w.ct("web") == "false false")
    p.kill()
    p.wait()
    (tmp_path / "wait.web").unlink()
    time.sleep(0.5)
    assert [x["cmd"] for x in _left(monkeypatch, w)] == ["docker start web"]
    w.job("restic", "later", "web")
    assert w.run() == 0 and w.ct("web") == "true false", w.out()[-2000:]
    assert _left(monkeypatch, w) == []


def test_running_again_too_early_is_said(tmp_path, monkeypatch):
    """Someone (a job of root's, an update tool) started it while it was being copied: the run said all was well."""
    w = World(tmp_path, monkeypatch)
    w.ct("web", "true false")
    w.ct("other", "true false")
    w.job("tar", "early", "web", "other")
    (tmp_path / "wait.other").touch()
    p = w.start()
    until(lambda: w.ct("other") == "false false")
    w.ct("web", "true false")
    (tmp_path / "wait.other").unlink()
    assert p.wait(timeout=60) == 0 and "web was running again before this ended" in w.out(), w.out()[-2000:]
    assert "other was running again" not in w.out()
    assert w.run() == 0 and w.out().count("was running again before this ended") == w.out().count("web was running again before this ended")


def test_one_that_was_off_and_came_up_meanwhile_is_said(tmp_path, monkeypatch):
    """Root's jobs and yours don't see each other's notes: one of root's had stopped it, and started it again in the middle of yours."""
    w = World(tmp_path, monkeypatch)
    w.ct("web", "false false")
    w.ct("other", "true false")
    w.job("tar", "offone", "web", "other")
    (tmp_path / "wait.other").touch()
    p = w.start()
    until(lambda: w.ct("other") == "false false")
    w.ct("web", "true false")
    (tmp_path / "wait.other").unlink()
    assert p.wait(timeout=60) == 0 and "web wasn't running when this began, and was started" in w.out(), w.out()[-2000:]
    w.ct("web", "false false")
    n = w.out().count("was started before it ended")
    assert w.run() == 0 and w.ct("web") == "false false" and w.out().count("was started before it ended") == n
    assert not list(w.hooks.glob("*.held"))


def _resume(tmp_path, before: str, f: Path) -> str:
    """bm_resume_containers as a job calls it; what it alerts and logs."""
    w = f'export PATH={tmp_path}/bin:$PATH BM_RESUME_WAIT=0 BM_STOP_WAIT=6; notify_discord() {{ printf "ALERT %s\\n" "$3" >> {tmp_path}/said; }}\n'
    r = subprocess.run(["bash", "-c", BM.RESUME_BASH + w + before + f"\nbm_resume_containers {shlex.quote(str(f))}"], capture_output=True, text=True, timeout=60)
    return r.stdout + r.stderr


def test_giving_back_after_a_restart_a_late_stop_and_a_removed_container(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    f = tmp_path / "h.resume"
    # paused when the power went: it's simply off now, and "unpause" never works on it
    w.ct("web", "false false")
    f.write_text("unpause docker web\nunpause docker web\n")
    out = _resume(tmp_path, "", f)
    assert w.ct("web") == "true false" and not f.exists() and len(w.calls("start")) == 1, out
    # cut off while "stop" waited: Docker stops it all the same, a moment later
    f.write_text("start docker web\n")
    out = _resume(tmp_path, f'echo "$$ $(bm_ct_since $$)" > {tmp_path}/h.held; echo "stopping docker web" >> {tmp_path}/h.held; '
                            f'( sleep 2; echo "false false" > {tmp_path}/ct/web ) &', f)
    assert w.ct("web") == "true false" and len(w.calls("start")) == 2, out
    # not there any more: said once, never tried for ever
    f.write_text("start docker old\n-c bash echo undone >> " + str(tmp_path / "undone") + "\n")
    out = _resume(tmp_path, "", f)
    assert "isn't there any more" in (tmp_path / "said").read_text() and not f.exists() and (tmp_path / "undone").read_text() == "undone\n", out


def _left(monkeypatch, w) -> list:
    env = {"PATH": f"{w.t}/bin:{os.environ['PATH']}"}
    monkeypatch.setattr(BM, "ROOT_LIB_DIR", w.t / "none")

    def ask(cmd, timeout=0, **_k):
        r = subprocess.run(cmd, capture_output=True, text=True, env={**os.environ, **env})
        return r.returncode, r.stdout + r.stderr
    monkeypatch.setattr(BM, "_run_quiet", ask)
    return BM.left_stopped()


def test_the_doctor_and_the_daily_check_say_what_is_still_down(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    w.ct("web", "false false")
    (w.hooks / "tar-backup-x.resume").write_text("start docker web\n-c bash true\nstart docker gone\n")
    assert _left(monkeypatch, w) == [{"job": "tar-backup-x", "name": "web", "cmd": "docker start web", "asked": True}]
    rows = [r for r in BM.doctor_checks({"notify": {}}) if "web" in r["problem"]]
    assert len(rows) == 1 and rows[0]["sev"] == "❌" and "docker start web" in rows[0]["fix"]
    sent = []
    monkeypatch.setattr(BM, "load_state", lambda *a, **k: {"notify": {}})
    monkeypatch.setattr(BM, "send_overdue", lambda st, title, text, source="": sent.append(text) or True)
    for n in ("anomaly_alerts", "refresh_sizes", "limit_alerts", "write_prom_metrics", "save_measured"):
        monkeypatch.setattr(BM, n, lambda *a, **k: None)
    BM.run_health_alerts()
    assert any("docker start web" in t for t in sent)
    (tmp_path / "down").touch()
    assert not BM.left_stopped()[0]["asked"]
    (tmp_path / "down").unlink()
    # (a hook from an older version, whose run may be going on: nothing is said for a day)
    hook = w.hooks / "tar-backup-x.pre.sh"
    hook.write_text("docker stop web\n")
    assert BM.left_stopped() == []
    os.utime(w.hooks / "tar-backup-x.resume", (time.time() - 90000,) * 2)
    assert len(BM.left_stopped()) == 1
    hook.unlink()
    # (its run is going on: nothing is wrong; started meanwhile: nothing left to say)
    since = subprocess.run(["bash", "-c", BM.RESUME_BASH + f"bm_ct_since {os.getpid()}"], capture_output=True, text=True).stdout.strip()
    (w.hooks / "tar-backup-x.held").write_text(f"{os.getpid()} {since}\n")
    assert BM.left_stopped() == []
    (w.hooks / "tar-backup-x.held").unlink()
    w.ct("web", "true false")
    assert BM.left_stopped() == []


# ---------- couldn't ask
def _page(monkeypatch, tmp_path, body: str, name: str = "docker"):
    fake(tmp_path / "bin", name, body)
    monkeypatch.setenv("PATH", f"{tmp_path}/bin:{os.environ['PATH']}")
    monkeypatch.setattr(CC, "subprocess", subprocess)      # (the real one: only stand-ins are on its PATH first)
    p = CC.Page(FakeApp(), "view-docker", name)
    p.ready, p.eng.compose = True, ["docker", "compose"]
    return p


LISTS = """[[ -e "@@/down" ]] && { echo "Cannot connect to the Docker daemon" >&2; [[ $1 == inspect ]] && echo "[]"; exit 1; }
case "$1 $2" in
    "ps -a") echo '{"Names":"nc","Image":"nextcloud","State":"running","Status":"Up","Labels":"com.docker.compose.project=cloud"}' ;;
    "ps -q") echo 1 ;;
    "volume ls") [[ "$*" == *dangling* ]] || echo '{"Name":"nc_data","Driver":"local"}' ;;
    "network ls") [[ "$*" == *dangling* ]] || echo '{"Name":"net","Driver":"bridge"}' ;;
    "images "*) echo '{"Repository":"nextcloud","Tag":"1","ID":"abc","Size":"1MB"}' ;;
    "inspect "*|"network inspect") echo '[{"Name":"/nc","Mounts":[{"Type":"volume","Name":"nc_data","Source":"/var/lib/docker/volumes/nc_data/_data"}]}]' ;;
esac
"""


def test_every_list_tells_no_answer_from_nothing_there(tmp_path, monkeypatch):
    p = _page(monkeypatch, tmp_path, LISTS.replace("@@", str(tmp_path)))
    ask = [p.eng.containers, p.eng.images, p.eng.volumes, p.eng.networks, lambda: p.eng.inspect("nc")]
    assert [len(f()) for f in ask] == [1] * 5
    (tmp_path / "down").touch()
    assert [f() for f in ask] == [None] * 5 and "Cannot connect" in p.eng.failed
    (tmp_path / "down").unlink()
    fake(tmp_path / "bin", "docker", "exit 0\n")
    assert [f() for f in ask[:4]] == [[]] * 4 and p.eng.inspect("nc") is None


def test_the_page_says_when_docker_stops_answering_and_comes_back(tmp_path, monkeypatch):
    """It said "0 running of 0 containers" and its running stacks "down", and 🔄 Refresh never helped."""
    p = _page(monkeypatch, tmp_path, LISTS.replace("@@", str(tmp_path)))
    shown, problems, asked = [], [], []
    p._render = lambda cs, ims, vols: (setattr(p, "containers", cs), shown.append([c["name"] for c in cs]))
    p._show_problem = lambda: problems.append(p.eng.problem)
    p.app._prime_sudo = lambda: asked.append(1) or False
    p._load()
    assert shown == [["nc"]] and p.ready
    (tmp_path / "down").touch()
    fake(tmp_path / "bin", "sudo", "exit 1\n")
    p._load()                                     # (its own timed look: never asks for a password)
    p._load()
    assert len(shown) == 1 and p.containers and not p.ready and "Cannot connect" in problems[0] and "Refresh" in problems[1] and not asked
    p._load(True)                                 # (🔄 Refresh does)
    assert asked and not p.ready
    (tmp_path / "down").unlink()
    p._load()
    assert shown == [["nc"], ["nc"]] and p.ready


async def test_the_pages_own_screen_keeps_what_it_showed(bm, tmp_path, monkeypatch):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(0.3)
        while len(app.screen_stack) > 1:
            app.pop_screen()
        body = bm.Vertical(id="view-x-body")
        await app.screen.mount(body)
        p = CC.Page(app, "view-x", "docker")
        p.mount()
        await pilot.pause(0.2)
        c = {"name": "nc", "image": "n", "state": "running", "status": "Up", "ports": "", "labels": {}, "networks": []}
        p._unread = ["images"]
        p._render([c], [], [])
        assert "images couldn't be read" in str(app.query_one("#cm-docker-status", bm.Label).render())
        p.eng.problem = "docker doesn't answer [1]"
        p._show_problem()
        said = str(app.query_one("#cm-docker-status", bm.Label).render())
        assert "doesn't answer [1]" in said and "from before" in said and app.query_one("#cm-docker-ct", bm.DataTable).row_count == 1


def test_a_container_that_wasnt_asked_is_never_one_without_data(tmp_path, monkeypatch):
    """"It has no folders of its own - nothing to back up", a Podman move that found nothing in the way."""
    p = _page(monkeypatch, tmp_path, LISTS.replace("@@", str(tmp_path)))
    (tmp_path / "down").touch()
    c = {"name": "nc", "image": "nextcloud", "state": "running", "labels": {}}
    for fn in (p.backup_container, p.run_as_guide, p.to_compose):
        p.app.said.clear()
        fn(c)
        assert p.app.said and not p.app.said[0][0] and "Couldn't ask docker about" in p.app.said[0][1], (fn, p.app.said)
    plans = []
    p._podman_plan = lambda s, info, *_a: plans.append(info["blockers"])
    p.move_to_podman({"name": "cloud", "dir": str(tmp_path), "files": "", "containers": [c]})
    assert any("Couldn't ask docker about nc" in b for b in plans[0])
    (tmp_path / "down").unlink()
    p.move_to_podman({"name": "cloud", "dir": str(tmp_path), "files": "", "containers": [c, {**c, "name": "gone"}]})
    assert any("about gone" in b for b in plans[1])
    p.move_to_podman({"name": "cloud", "dir": str(tmp_path), "files": "", "containers": [c]})
    assert not any("Couldn't ask docker" in b for b in plans[2])


def test_the_apps_own_looks_tell_it_too(tmp_path, monkeypatch):
    """The database finder, the app's data folders, the app beside a database, the stacks of the rehearsal."""
    answers = {}
    monkeypatch.setattr(BM, "_container_cli", lambda: ["docker"])
    monkeypatch.setattr(BM, "container_cli_plain", lambda: "docker")
    monkeypatch.setattr(BM.shutil, "which", lambda n, *a, **k: "/x/docker" if n == "docker" else None)
    monkeypatch.setattr(BM, "_run_quiet", lambda cmd, timeout=0, **_k: answers["now"])
    answers["now"] = (1, "Cannot connect to the Docker daemon")
    assert BM.list_db_containers(["docker"]) is None and BM.compose_siblings(["docker"], "db") is None and BM.dr_host_stacks() is None
    assert "didn't answer" in " ".join(BM.detect_databases([str(tmp_path)])["notes"])
    item = {"name": "cloud", "dir": str(tmp_path)}
    assert BM.app_folders(item)["silent"] and BM.fb_kind_preset("app", item)[0] is None
    answers["now"] = (0, "")
    assert BM.list_db_containers(["docker"]) == [] and BM.compose_siblings(["docker"], "db") == [] and BM.dr_host_stacks() == []
    assert not BM.app_folders(item)["silent"] and BM.detect_databases([str(tmp_path)])["notes"] == []


# ---------- Immich
def _immich():
    m = types.ModuleType("immich")
    m.bm = BM
    exec((ROOT / "modules/plugin_immich.py").read_text(encoding="utf-8"), m.__dict__)
    return m


@pytest.mark.parametrize("inner", ["/data", "/usr/src/app/upload"])
def test_immich_folders_kept_elsewhere(tmp_path, inner):
    """Thumbnails and re-encoded videos on a fast disk were "external libraries": into the backup, or a warning for ever."""
    im = _immich()
    for d in ("app/photos/library", "ssd/thumbs", "ssd/encoded", "big/library", "ext", "app/cache/thumbs"):
        (tmp_path / d).mkdir(parents=True)
    m = lambda s, d: {"Type": "bind", "Source": str(tmp_path / s), "Destination": d}  # noqa: E731
    srv = {"mounts": [m("app/photos", inner), m("ssd/thumbs", f"{inner}/thumbs"), m("ssd/encoded", f"{inner}/encoded-video/"),
                      m("big/library", f"{inner}/library"), m("ext", "/mnt/photos")]}
    up, wd = str(tmp_path / "app/photos"), str(tmp_path / "app")
    assert im._external(srv, up, wd) == [str(tmp_path / "big/library"), str(tmp_path / "ext")]
    found = {"cli": "docker", "server": "s", "db": "pg", "dir": wd, "upload": up, "db_user": "p", "external": im._external(srv, up, wd),
             "remade": im._remade({"mounts": srv["mounts"] + [m("app/cache/thumbs", f"{inner}/thumbs")]})}
    p = im.backup_preset(BM, found)
    assert str(tmp_path / "app/cache/thumbs") in p["excludes"] and not any("ssd" in s for s in p["sources"] + p["excludes"])
    assert str(tmp_path / "big/library") in p["sources"] and "external librar" not in p["note"]


def test_immich_that_couldnt_be_looked_for_isnt_not_running(monkeypatch):
    im = _immich()
    monkeypatch.setattr(BM.shutil, "which", lambda n, *a, **k: "/x/docker" if n == "docker" else None)
    monkeypatch.setattr(BM, "_run_quiet", lambda *a, **k: (1, "permission denied"))
    app = FakeApp()
    im._protect_found(app, im.find_immich(BM))
    assert "Couldn't ask" in app.said[0][1] and "permission denied" in app.said[0][1]
    job = {"name": "immich", "sources": ["/p"], "pre_steps": [{"type": "postgres", "container": "pg", "label": "Immich's database"}]}
    assert im.doctor_rows({}) == [] and "Couldn't ask" in im.doctor_rows({"restic_jobs": [job]})[0]["problem"]
    asked = []
    monkeypatch.setattr(BM, "_run_quiet", lambda *a, **k: asked.append(1) or (0, ""))
    assert im.find_immich(BM) is None and not asked                # (a docker that hangs isn't waited for at each question…)
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now + 11)            # (… but asked again soon)
    assert im.find_immich(BM) is None and im.couldnt_ask() == "" and im.doctor_rows({"restic_jobs": [job]}) == []


# ---------- the rehearsal
def test_a_stack_of_only_backup_tools_is_left_alone(tmp_path):
    """No names for compose means all of them: it tried to start what it said it wouldn't, and the whole report was ⚠️."""
    m = inside(tmp_path)
    calls = []
    cfg = {"services": {"backrest": {"image": "garethgeorge/backrest"}}}
    m.run = lambda cmd, **_k: calls.append(cmd) or (0, json.dumps(cfg) if "config" in cmd else "", "")
    f = tmp_path / "compose.yml"
    f.write_text("x")
    for immich in (False, True):
        r = m.run_stack({"name": "b", "dir": str(tmp_path), "file": str(f), "immich": immich})
        assert r["ok"] and "not started on purpose" in r["notes"][0] and not any(x in c for c in calls for x in ("up", "create", "down"))


@pytest.mark.parametrize("extra, ok", [({}, False), ({"deploy": {"replicas": 0}}, True), ({"scale": 0}, True)])
def test_a_service_that_was_never_started_is_missing(tmp_path, extra, ok):
    """One service was never made: it isn't in compose's list, so the stack was ✅ without it."""
    m = inside(tmp_path)
    cfg = {"services": {"web": {"image": "nginx"}, "worker": {"image": "app", **extra}}}
    m.run = lambda cmd, **_k: (0, json.dumps(cfg), "") if "config" in cmd else \
        (0, json.dumps([{"Name": "web-1", "Service": "web", "State": "running"}]), "") if "ps" in cmd else (0, "", "")
    f = tmp_path / "compose.yml"
    f.write_text("x")
    r = m.run_stack({"name": "b", "dir": str(tmp_path), "file": str(f)})
    assert r["ok"] is ok and any("never started: worker" in n for n in r["notes"]) is not ok


def test_a_stack_that_cant_be_asked_is_not_fine_and_not_missing(tmp_path):
    m = inside(tmp_path)
    m.time = types.SimpleNamespace(time=iter(range(0, 10 ** 6, 100)).__next__, sleep=lambda _s: None, strftime=time.strftime)
    m.run = lambda cmd, **_k: (0, json.dumps({"services": {"web": {"image": "nginx"}}}), "") if "config" in cmd else (1, "", "no") if "ps" in cmd else (0, "", "")
    (tmp_path / "compose.yml").write_text("x")
    r = m.run_stack({"name": "b", "dir": str(tmp_path), "file": str(tmp_path / "compose.yml")})
    assert r["ok"] is False and r["notes"] == ["docker compose couldn't say what runs, so nothing is proven about this stack"]


def test_a_database_is_asked_where_its_first_start_doesnt_listen(tmp_path, monkeypatch):
    """The image's own set-up server answers on the socket only: asked there, the dump met a wrong password."""
    b = tmp_path / "bin"
    # (asked over TCP: not there yet; over the socket: yes)
    fake(b, "pg_isready", '[[ "$*" == *127.0.0.1* ]] && [[ ! -e "$READY" ]] && exit 2; exit 0\n')
    fake(b, "mysqladmin", '[[ "$*" == *--skip-ssl* && -n "$OLD" ]] && exit 7\n[[ "$*" == *127.0.0.1* && "$*" == *tcp* ]] && [[ ! -e "$READY" ]] && exit 1; exit 0\n')
    fake(b, "docker", '[[ "$1" == exec ]] && shift 2; "$@"\n')
    env = {**os.environ, "PATH": f"{b}:{os.environ['PATH']}", "READY": str(tmp_path / "ready"), "OLD": "1"}
    for k in ("PATH", "READY", "OLD"):
        monkeypatch.setenv(k, env[k])
    m = inside(tmp_path)
    m.time = types.SimpleNamespace(time=time.time, sleep=lambda _s: None)
    sh = lambda k: subprocess.run(["sh", "-c", BM.DB_READY_SH[k]], env=env, capture_output=True).returncode == 0  # noqa: E731
    assert not m.wait_db("c", "postgres", "u", 0.5) and not m.wait_db("c", "mysql", "", 0.5) and not sh("postgres") and not sh("mysql")
    (tmp_path / "ready").touch()
    assert m.wait_db("c", "postgres", "u", 5) and m.wait_db("c", "mysql", "", 5) and sh("postgres") and sh("mysql")


def _rehearse(tmp_path, name: str, env: dict):
    d = tmp_path / name
    d.mkdir(exist_ok=True)
    for f, t in BM.dr_files({"name": name, "stage": f"/var/tmp/bmdr-none-{name}", "items": [], "sources": [], "stacks": [],
                             "store": str(tmp_path / "store")}, str(tmp_path / "bin/py"), "/bm").items():
        (d / f).write_text(t)
    return subprocess.Popen(["bash", str(d / "rehearse.sh"), "all"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def test_one_rehearsal_at_a_time(tmp_path, monkeypatch):
    """Two monthly rehearsals start in the same minute, with one address for both: each month an alert about a good backup."""
    needs("flock")
    monkeypatch.setattr(BM, "CONFIG_DIR", tmp_path / "conf dir")
    b = tmp_path / "bin"
    fake(b, "virsh", f'case "$*" in *"list --all --name"*) [[ -e {tmp_path}/nolibvirt ]] && exit 1; cat {tmp_path}/vms 2>/dev/null; exit 0 ;; '
                     f'*dominfo*) exit 1 ;; *net-info*) echo build >> {tmp_path}/built; exit 0 ;; esac; exit 0\n')
    for t in ("virt-install", "virt-xml", "qemu-img", "scp", "ssh", "curl", "sudo", "virtiofsd"):
        fake(b, t, "exit 1\n")
    fake(b, "ssh-keygen", "exit 0\n")
    fake(b, "py", "exit 0\n")
    env = {**os.environ, "PATH": f"{b}:{os.environ['PATH']}", "BM_UNATTENDED": "1", "BM_DR_WAIT": "3", "BM_DR_TICK": "0.2"}
    built = tmp_path / "built"
    # another one's VM, also one that's off: named, nothing built
    (tmp_path / "vms").write_text("win11\nbmdr-other\nbmdr-one\n")
    p = _rehearse(tmp_path, "one", env)
    out = p.communicate(timeout=60)[0]
    assert p.returncode == 1 and "still there: bmdr-other." in out and "one network address" in out and not built.exists(), out
    assert "another rehearsal" in BM.dr_report_text(tmp_path / "one")[0]
    # … gone a moment later (that run was ending): it goes on
    p = _rehearse(tmp_path, "one", env)
    time.sleep(0.7)
    (tmp_path / "vms").write_text("bmdr-one\n")
    out = p.communicate(timeout=60)[0]
    assert built.exists() and "still there" not in out, out
    built.unlink()
    # another one working: the monthly run waits for it; one started by hand says so at once
    lock = tmp_path / "conf dir/rehearsal.lock"
    holder = subprocess.Popen(["flock", str(lock), "sleep", "1.5"])
    time.sleep(0.3)
    p = _rehearse(tmp_path, "one", {**env, "BM_UNATTENDED": "0"})
    out = p.communicate(timeout=60)[0]
    assert "another rehearsal is running" in out and not built.exists(), out
    p = _rehearse(tmp_path, "one", env)
    out = p.communicate(timeout=60)[0]
    holder.wait()
    assert built.exists(), out
    built.unlink()
    (tmp_path / "nolibvirt").touch()
    assert "doesn't answer" in _rehearse(tmp_path, "one", env).communicate(timeout=60)[0] and not built.exists()


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads every file")
async def test_a_stacks_unreadable_env_never_ends_the_app(bm, tmp_path, monkeypatch):
    """A root-only .env beside a readable compose file ended the whole app while a rehearsal was planned."""
    for n in ("secret", "fine"):
        (tmp_path / n).mkdir()
        (tmp_path / n / "compose.yml").write_text("services: {a: {image: b}}\n")
        (tmp_path / n / ".env").write_text("A=1\n")
    (tmp_path / "secret/.env").chmod(0)
    hosts = [{"name": n, "file": str(tmp_path / n / "compose.yml"), "dir": str(tmp_path / n)} for n in ("secret", "fine")]
    monkeypatch.setattr(bm, "dr_host_stacks", lambda: hosts)
    app = bm.BackupManagerApp()
    got = []
    v = {"threshold": "1", "name": "x", "ram": "2048", "store_kind": "dir", "store_where": "/v"}
    async with app.run_test() as pilot:
        await pilot.pause(0.2)
        app._dr_review = lambda _v, plan, problems: got.append((plan, problems))
        for want in ("secret", "None"):
            app._dr_scan(v, [])
            for _ in range(100):
                await pilot.pause(0.05)
                if got:
                    break
            plan, problems = got.pop()
            if want == "secret":
                assert [h["name"] for h in plan["host_files"]] == ["fine"] == [s["name"] for s in plan["stacks"]]
                assert len(problems) == 1 and "secret" in problems[0] and ".env can't be read" in problems[0]
                monkeypatch.setattr(bm, "dr_host_stacks", lambda: None)
            else:
                assert "couldn't list the compose stacks" in problems[0] and not plan["stacks"]


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads every file")
def test_a_file_that_cant_be_staged_is_a_note(tmp_path, monkeypatch):
    stage, work = Path(f"/var/tmp/bmdr-test-{os.getpid()}"), tmp_path / "r"
    work.mkdir()
    env = tmp_path / ".env"
    env.write_text("A=1")
    env.chmod(0)
    (work / "plan.json").write_text(json.dumps({"name": "x", "stage": str(stage), "items": [], "sources": [], "stacks": [], "syncs": [],
                                                "host_files": [{"name": "web", "files": [str(env)]}]}))
    try:
        BM.dr_stage(work)
        assert any(n.startswith("⚠️ web") and "couldn't be copied" in n for n in json.loads((work / "stage-notes.json").read_text()))
    finally:
        shutil.rmtree(stage, ignore_errors=True)


# ---------- virtual machines
def test_a_vm_being_backed_up_isnt_cut_off(tmp_path, monkeypatch):
    """The page said "merge it back" in the middle of every live-snapshot backup: that tears the copy being made."""
    for n in ("a.qcow2", "a.bm-backup"):
        (tmp_path / n).write_text("x")
    job = {"name": "vms", "source": str(tmp_path), "sources": [str(tmp_path)], "repo": "/r", "pre_steps": [step("w")]}
    st = {"restic_jobs": [job]}
    vm = vm_of("w", tmp_path / "a.bm-backup", backing=[str(tmp_path / "a.qcow2")])
    going = ["Restic job vms"]
    monkeypatch.setattr(BM, "vm_backup_running", lambda *_a: going[0])
    mark, why, _p = BM.vm_status(st, vm)
    assert mark == "✅" and "being backed up now" in why and "blockcommit" not in why
    monkeypatch.setattr(BM, "vm_inventory", lambda *a: [vm])
    assert BM.vm_unprotected(st) == []
    mark, why, _p = BM.vm_status(st, vm_of("w", tmp_path / "a.bm-backup", backing=["/elsewhere/a.qcow2"]))
    assert mark == "⚠️" and "aren't in the job's folders" in why
    assert "can't be seen until" in BM.vm_status(st, vm_of("w", tmp_path / "a.bm-backup"))[1]
    going[0] = ""
    mark, why, _p = BM.vm_status(st, vm)
    assert mark == "⚠️" and "If no backup of it is running now" in why and "blockcommit" in why


def test_the_stack_restore_waits_for_the_database_over_tcp(bm, tmp_path, monkeypatch):
    app = bm.BackupManagerApp()
    ran = []
    app._run_terminal_steps = lambda cmds, *_a, **_k: ran.append(cmds) or True
    app._result = lambda *a, **k: None
    app._confirm = lambda _t, body, _l, fn, *a, **k: (ran.append(body), fn())
    monkeypatch.setattr(bm, "log_activity", lambda *a, **k: None)
    ctx = {"kind": "restic", "repo": "/r", "pass_file": "/p", "env": {}, "flags": []}
    st = {"container": "maria", "type": "mysql", "user": "root"}
    app._stack_restore_confirm({"name": "web", "mounts_unread": ["maria"]}, ["docker"], ["docker", "compose", "-p", "web"], [str(tmp_path)], [],
                               "restic", ctx, {"id": "x", "time": "2026-01-01T00:00"}, [(st, "/d/maria.sql.gz", "db")])
    assert "Couldn't ask docker which folders" in ran[0] and "maria" in ran[0]
    sh = ran[1][0][2]
    b = tmp_path / "bin"
    fake(b, "docker", f'echo "$*" >> {tmp_path}/calls\n[[ "$*" == *"--protocol=tcp"* ]] && {{ N=$(grep -c tcp {tmp_path}/calls); (( N >= 3 )); exit; }}\n[[ "$*" == "exec -i"* ]] && cat >/dev/null\nexit 0\n')
    fake(b, "restic", '[[ "$*" == *dump* ]] && echo x | gzip\nexit 0\n')
    fake(b, "sleep", "exit 0\n")
    r = subprocess.run(["bash", "-c", sh], env={**os.environ, "PATH": f"{b}:{os.environ['PATH']}"}, capture_output=True, text=True, timeout=60)
    calls = (tmp_path / "calls").read_text()
    assert r.returncode == 0 and len(re.findall("protocol=tcp", calls.split("exec -i maria")[0])) >= 3, r.stdout + r.stderr + calls


# ---------- the second check
@pytest.mark.parametrize("kind", ["tar", "sync", "plan"])
def test_a_container_paused_by_podman_is_resumed(tmp_path, monkeypatch, kind):
    """Podman says Running=false Paused=true of a paused container, and refuses to "start" one: it stayed frozen after every backup."""
    w = World(tmp_path, monkeypatch)
    fake(tmp_path / "bin", "docker", DOCKER.replace("@@", shlex.quote(str(tmp_path))).replace('echo "true true"', 'echo "false true"').replace(
        '== "true true"', '== "false true"').replace("start) [[", 'start) [[ "$(cat "$D/ct/$n")" == "false true" ]] && { echo "must be in Created or Stopped state" >&2; exit 125; }; [['))
    w.ct("web", "true false")
    w.job(kind, f"podman{kind}", "web", mode="pause")
    assert w.run() == 0, w.out()[-2500:]
    assert len(w.calls("pause")) == 1 and w.ct("web") == "true false" and not w.note.exists(), w.out()[-2500:]
    # a run that was killed left it paused: the command that's shown is the one that works
    w.ct("web", "false true")
    (w.hooks / "x.resume").write_text("unpause docker web\n")
    assert [x["cmd"] for x in _left(monkeypatch, w)] == ["docker unpause web"]
    w.ct("web", "false false")
    assert [x["cmd"] for x in BM.left_stopped()] == ["docker start web"]


def test_one_container_noted_in_two_ways_is_no_false_alarm(tmp_path, monkeypatch):
    """Left by a run that was cut off as "unpause", held by this one as "stop": said to have run while it was copied."""
    w = World(tmp_path, monkeypatch)
    w.ct("web", "false false")
    f = tmp_path / "h.resume"
    f.write_text("unpause docker web\nstart docker web\n")
    out = _resume(tmp_path, f'echo "$$ $(bm_ct_since $$)" > {tmp_path}/h.held; echo "held docker web" >> {tmp_path}/h.held', f)
    assert w.ct("web") == "true false" and "WARNING" not in out and not (tmp_path / "said").exists(), out


def test_a_note_whose_containers_run_again_goes(tmp_path, monkeypatch):
    """Started by hand, its job deleted since: stopped on purpose months later, it was "couldn't be started again" for ever."""
    w = World(tmp_path, monkeypatch)
    w.ct("web", "true false")
    note = w.hooks / "tar-backup-gone.resume"
    note.write_text("start docker web\n")
    (tmp_path / "down").touch()
    assert _left(monkeypatch, w) and note.exists()                 # (couldn't ask: kept)
    (tmp_path / "down").unlink()
    holder = subprocess.Popen(["flock", "-o", str(w.hooks / ".containers.lock"), "sleep", "5"])
    try:
        until(lambda: (w.hooks / ".containers.lock").exists() and subprocess.run(["flock", "-n", str(w.hooks / ".containers.lock"), "true"]).returncode)
        assert BM.left_stopped() == [] and note.exists()           # (a job is writing its notes just now: kept)
    finally:
        holder.kill()
        holder.wait()
    until(lambda: BM.left_stopped() == [] and not note.exists())
    w.ct("web", "false false")
    assert BM.left_stopped() == []
    note.write_text("start docker gone\n-c bash true\n")
    assert BM.left_stopped() == [] and note.exists()               # (a VM's undo step waits for its next run)


@pytest.mark.parametrize("kind", ["sync", "plan"])
def test_from_a_snapshot_a_container_started_later_is_no_warning(kind):
    """What's copied is the snapshot: one that was off and is started hours later does no harm. Looked at right after the snapshot."""
    if kind == "plan":
        sh = BM.br_script(plan_of(snap_view=True))
    else:
        sh = BM.sync_view_vals({"id": "x"}, True)["RUN_ONCE"].replace('if ! bm_root_read_ok "$SOURCE"; then', "if false; then").replace("$EUID -eq 0", "1 -eq 1")
    part = sh[sh.index("if declare -F bm_resume_containers"):].split("\n        fi\n")[0] + "\nfi" if kind == "plan" else \
        sh[sh.index('if [[ -n "${PRE_HOOK:-}" ]]'):].split("\n                fi\n")[0] + "\nfi"
    r = subprocess.run(["bash", "-c", 'D=$(mktemp -d); PRE_HOOK="$D/a.pre.sh"; RESUME_F="$D/a.resume"; echo "1 2" > "$D/a.held"; log_msg() { echo "$*"; }\n'
                        'bm_resume_containers() { echo "ASKED ${1##*/}"; }\n' + part + '\nrm -rf "$D"'], capture_output=True, text=True)
    assert r.stdout.strip() == "ASKED a.resume" and not r.stderr, (r.stdout, r.stderr, part)


def test_no_compose_to_ask_isnt_couldnt_ask(monkeypatch):
    """Podman without a compose program (as Fedora brings it): every rehearsal and recovery sheet said the stacks "couldn't be listed"."""
    said = {"docker": {"compose": (1, "Cannot connect"), "ps": (1, "Cannot connect")}, "podman": {"compose": (125, "looking up compose provider failed"), "ps": (0, "")}}
    have = {"podman"}
    monkeypatch.setattr(BM.shutil, "which", lambda n, *a, **k: f"/x/{n}" if n in have else None)
    monkeypatch.setattr(BM, "_run_quiet", lambda cmd, timeout=0, **_k: said[cmd[0]][cmd[1]])
    assert BM.dr_host_stacks() == []
    have.add("docker")
    assert BM.dr_host_stacks() is None
    said["podman"]["compose"] = (0, "[]")
    assert BM.dr_host_stacks() is None                             # (podman's "none" says nothing about docker's)
    said["podman"]["compose"] = (0, '[{"Name": "a", "ConfigFiles": "/s/a/compose.yml"}]')
    assert [x["name"] for x in BM.dr_host_stacks()] == ["a"]
    said["docker"]["compose"] = (0, "[]")
    assert [x["name"] for x in BM.dr_host_stacks()] == ["a"]


def test_an_app_whose_databases_couldnt_be_asked_gets_no_backup(tmp_path, monkeypatch):
    """Its folders were told, then docker went away: the guide made the app's backup without its database's dump."""
    monkeypatch.setattr(BM, "_container_cli", lambda: ["docker"])
    monkeypatch.setattr(BM, "container_cli_plain", lambda: "docker")
    item, info = {"name": "cloud", "dir": str(tmp_path)}, {"dir": str(tmp_path), "extra": [], "refused": [], "vols": [], "silent": False}
    monkeypatch.setattr(BM, "_run_quiet", lambda *a, **k: (1, "Cannot connect to the Docker daemon"))
    preset, why = BM.fb_kind_preset("app", item, info=info)
    assert preset is None and "databases of cloud" in why
    monkeypatch.setattr(BM, "_run_quiet", lambda cmd, **k: (0, "db\tpostgres:16" if "--format" in cmd else "") if "ps" in cmd else (1, "gone"))
    assert BM.fb_kind_preset("app", item, info=info)[0] is None
    monkeypatch.setattr(BM, "_run_quiet", lambda *a, **k: (0, ""))
    assert BM.fb_kind_preset("app", item, info=info)[0]["sources"] == [str(tmp_path)]


def test_an_old_podman_and_a_removed_image(tmp_path, monkeypatch):
    """A filter it doesn't know took the whole networks list away; an image that was removed since said "try again" for ever."""
    p = _page(monkeypatch, tmp_path, '[[ "$*" == *dangling* ]] && { echo "Error: invalid filter \\"dangling\\"" >&2; exit 125; }\n'
              'case "$1 $2" in "network ls") echo \'{"Name":"net","Driver":"bridge"}\' ;; "inspect nc") echo \'[{"Name":"/nc","Image":"sha256:1","Config":{}}]\' ;;\n'
              '"inspect "*) echo "Error: No such object: $2" >&2; echo "[]"; exit 1 ;; esac\n')
    assert [(n["name"], n["unused"]) for n in p.eng.networks()] == [("net", False)]
    got = []
    p._to_compose_form = lambda c, info, img: got.append(img)
    p.to_compose({"name": "nc", "image": "nextcloud"})
    assert got == [{}] and not p.app.said


# ---------- r2-containers-9: a job whose Immich database dump was taken out doesn't count as protecting Immich
def test_only_a_database_dump_protects_immich():
    m = _immich()
    im = {"db": "immich_postgres"}
    version = {"type": "command", "label": "which Immich version made this backup", "command": "docker inspect immich_server > v"}
    dump = {"type": "postgres", "container": "immich_postgres", "label": "Immich's database (a full dump of its database server)"}
    old_cmd = {"type": "command", "label": "Immich database", "command": "docker exec -t immich_postgres pg_dumpall -U postgres > d.sql"}
    st = {"restic_jobs": [{"name": "only-version", "pre_steps": [version]},
                          {"name": "with-dump", "pre_steps": [dump, version]},
                          {"name": "old-command-dump", "pre_steps": [old_cmd]}]}
    assert [j["name"] for j in m._protecting_jobs(st, im)] == ["with-dump", "old-command-dump"]
