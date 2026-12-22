#!/usr/bin/env python3
"""The app's real sudo habits, on a throw-away VM, with sudo and with sudo-rs (Ubuntu 25.10 and newer: sudo-rs).

The test suite never runs a real sudo (tests/conftest.py puts stand-ins first). This runs the habits the app
relies on with a password-protected test user in a real terminal:

  - `sudo -n` refuses while no password is remembered, and never waits for one
  - `sudo -v` asks once in the terminal (_prime_sudo); after it, `sudo -n` works from the same program:
    plainly, from a thread, with stdin closed, wrapped in `timeout` (_run_quiet), as another user (-u)
  - sudo drops the caller's environment (the app passes what root needs with env X=Y)
  - `sudo -k` forgets it; a wrong password three times is refused
  - a rule like the one the replication setup tells you to write (`… NOPASSWD: btrfs receive *`) allows
    exactly those commands, with any arguments, and nothing else
  - a process in a new session (no terminal): only reported. The app never runs sudo from one (its long jobs
    check that: sudo remembers the password per terminal).

Only on a computer marked as throw-away: /etc/bm-throwaway-vm must exist (`sudo touch /etc/bm-throwaway-vm`).
It adds two users (bmsudo, bmrule) and /etc/sudoers.d/zz-bmrule, and removes them afterwards. The test
password is made up for each run, given to chpasswd and to the terminal on stdin, never saved or shown.

  python3 tools/real-sudo-check.py            every sudo found (sudo.ws, sudo-rs, or the one `sudo` is)
  python3 tools/real-sudo-check.py --prove    the check proves itself: a fake sudo that says yes to
                                              everything must fail it
"""
import json
import re
import os
import pty
import secrets
import select
import shutil
import subprocess
import sys
import tempfile
import time

USER, RULE_USER, RULE_FILE = "bmsudo", "bmrule", "/etc/sudoers.d/zz-bmrule"
MARK = "/etc/bm-throwaway-vm"
PROMPT = re.compile(rb"[Pp]assword(?: for [^:\n]*)?: ?$")

# Runs as the test user inside a fresh terminal (a pty it controls): one JSON line per step.
PROBE = r'''
import json, os, subprocess, sys, threading
def out(step, ok, note=""):
    print("@@" + json.dumps({"step": step, "ok": bool(ok), "note": note}), flush=True)
def rc(cmd, **k):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=60, **k)
r = rc(["sudo", "-n", "true"]);                        out("refuses-before-it-is-typed", r.returncode != 0)
print("@@ASK good", flush=True)
r = subprocess.run(["sudo", "-v"], timeout=120);        out("asks-once-in-the-terminal", r.returncode == 0)
r = rc(["sudo", "-n", "true"]);                        out("remembered-plain", r.returncode == 0)
box = []
t = threading.Thread(target=lambda: box.append(rc(["sudo", "-n", "true"]).returncode)); t.start(); t.join()
out("remembered-from-a-thread", box == [0])
r = rc(["sudo", "-n", "true"], stdin=subprocess.DEVNULL); out("remembered-stdin-closed", r.returncode == 0)
r = rc(["sudo", "-n", "timeout", "-k", "5", "10", "id", "-u"]); out("remembered-in-timeout", r.stdout.strip() == "0", r.stdout.strip())
r = rc(["sudo", "-n", "-u", "nobody", "id", "-un"]);   out("as-another-user", r.stdout.strip() == "nobody", r.stdout.strip())
r = rc(["sudo", "-n", "env"], env={**os.environ, "BM_PROBE_SECRETISH": "x"})
out("environment-dropped", r.returncode == 0 and "BM_PROBE_SECRETISH" not in r.stdout)
r = rc(["sudo", "-n", "true"], start_new_session=True)
out("info:new-session-without-terminal", True, "works" if r.returncode == 0 else "refused (the app never does this)")
rc(["sudo", "-k"])
r = rc(["sudo", "-n", "true"]);                        out("forgotten-after-k", r.returncode != 0)
print("@@ASK bad", flush=True)
r = subprocess.run(["sudo", "-v"], timeout=120);        out("a-wrong-one-is-refused", r.returncode != 0)
'''


def sh(cmd, inp=None, check=True):
    r = subprocess.run(cmd, input=inp, capture_output=True, text=True, timeout=120)
    if check and r.returncode != 0:
        raise SystemExit(f"failed: {' '.join(cmd)}\n{r.stdout}{r.stderr}")
    return r


def in_terminal(sudo_bin: str, password: str, wrong: str) -> list[dict]:
    """The probe as USER in a new terminal; types the password when sudo asks (the good one or a wrong one)."""
    d = tempfile.mkdtemp(prefix="bmsudo-")
    os.chmod(d, 0o755)
    os.symlink(sudo_bin, os.path.join(d, "sudo"))
    probe = os.path.join(d, "probe.py")
    with open(probe, "w") as f:
        f.write(PROBE)
    os.chmod(probe, 0o644)
    # the admin's own sudo starts the test user's shell; the test user's PATH finds the sudo under test first
    argv = ["/usr/bin/sudo.ws" if os.path.exists("/usr/bin/sudo.ws") else "sudo", "-n", "-u", USER, "-H",
            "env", f"PATH={d}:/usr/bin:/bin", "python3", "-I", probe]
    pid, fd = pty.fork()
    if pid == 0:
        os.execvp(argv[0], argv)
    buf, answer, steps, deadline = b"", password, [], time.time() + 300
    while time.time() < deadline:
        r, _, _ = select.select([fd], [], [], 1)
        if not r:
            continue
        try:
            chunk = os.read(fd, 4096)
        except OSError:
            break
        if not chunk:
            break
        buf += chunk
        while True:
            n = buf.find(b"\n")
            if n < 0:
                # sudo's question has no newline after it: only an unfinished line that ends like one is answered
                # ("[sudo] password for x: ", "[sudo: authenticate] Password: "), never a line that just says it
                if PROMPT.search(buf):
                    os.write(fd, (answer + "\n").encode())   # (on stdin of the terminal: never on a command line)
                    buf = b""
                break
            line, buf = buf[:n], buf[n + 1:]
            s = line.decode(errors="replace").strip()
            s = s[s.find("@@"):] if "@@" in s else s      # (the terminal can put its own codes before a line)
            if os.environ.get("BM_DEBUG"):
                print("   |", repr(s.replace(password, "<test-pw>").replace(wrong, "<wrong-pw>"))[:160])
            if s.startswith("@@ASK"):
                answer = password if s.endswith("good") else wrong
            elif s.startswith("@@{"):
                steps.append(json.loads(s[2:]))
    os.waitpid(pid, 0)
    shutil.rmtree(d, ignore_errors=True)
    return steps


def rule_steps(sudo_bin: str) -> list[dict]:
    """The replication rule's shape: `… NOPASSWD: X receive *, X subvolume delete *`, with echo for X."""
    def allowed(*args):
        r = sh(["sudo", "-n", "-u", RULE_USER, sudo_bin, "-n", "/usr/bin/echo", *args], check=False)
        return r.returncode == 0
    return [{"step": "rule-allows-its-commands", "ok": allowed("receive", "-u", "pool/x") and
             allowed("subvolume", "delete", "/mnt/a")},
            {"step": "rule-refuses-anything-else", "ok": not allowed("send", "pool/x") and not allowed("receive2")}]


def main() -> int:
    prove = "--prove" in sys.argv
    if not os.path.exists(MARK):
        print(f"refused: {MARK} doesn't exist — run this only on a throw-away VM", file=sys.stderr)
        return 2
    if sh(["sudo", "-n", "true"], check=False).returncode != 0:
        print("refused: needs a user whose sudo asks no password (the VM's own)", file=sys.stderr)
        return 2
    sudos = []
    for p in ("/usr/bin/sudo.ws", "/usr/lib/cargo/bin/sudo"):
        if os.path.exists(p):
            sudos.append(p)
    sudos = sudos or [os.path.realpath(shutil.which("sudo") or "/usr/bin/sudo")]
    fake = None
    if prove:   # a sudo that says yes to everything, without asking: the check has to fail it
        fake = tempfile.mkdtemp(prefix="bmfake-")
        os.chmod(fake, 0o755)
        with open(os.path.join(fake, "sudo"), "w") as f:
            f.write("#!/bin/sh\nwhile [ $# -gt 0 ]; do case $1 in -u) shift 2;; -*) shift;; *) break;; esac; done\n"
                    "[ $# -gt 0 ] && exec \"$@\"; exit 0\n")
        os.chmod(os.path.join(fake, "sudo"), 0o755)
        sudos = [os.path.join(fake, "sudo")]
    password = secrets.token_urlsafe(18)
    wrong = secrets.token_urlsafe(18)
    failed = 0
    try:
        for u in (USER, RULE_USER):
            sh(["sudo", "-n", "useradd", "-m", "-s", "/bin/bash", u], check=False)
        sh(["sudo", "-n", "chpasswd"], inp=f"{USER}:{password}\n")      # (on stdin)
        sh(["sudo", "-n", "usermod", "-aG", "sudo", USER])
        rule = f"{RULE_USER} ALL=(root) NOPASSWD: /usr/bin/echo receive *, /usr/bin/echo subvolume delete *\n"
        sh(["sudo", "-n", "tee", RULE_FILE], inp=rule)
        sh(["sudo", "-n", "chmod", "440", RULE_FILE])
        for sb in sudos:
            name = sh([sb, "--version"], check=False).stdout.splitlines()[:1] or [sb]
            steps = in_terminal(sb, password, wrong) + rule_steps(sb)
            want = {"refuses-before-it-is-typed", "asks-once-in-the-terminal", "remembered-plain",
                    "remembered-from-a-thread", "remembered-stdin-closed", "remembered-in-timeout",
                    "as-another-user", "environment-dropped", "forgotten-after-k", "a-wrong-one-is-refused",
                    "rule-allows-its-commands", "rule-refuses-anything-else"}
            seen = {s["step"] for s in steps}
            print(f"== {name[0]}  ({sb})")
            for s in steps:
                mark = "  " if s["step"].startswith("info:") else ("✅" if s["ok"] else "❌")
                print(f"  {mark} {s['step']}" + (f"  [{s['note']}]" if s.get("note") else ""))
                failed += 0 if s["ok"] else 1
            for m in sorted(want - seen):
                print(f"  ❌ {m}  (never ran)")
                failed += 1
            sh(["sudo", "-n", "-u", USER, sb, "-K"], check=False)
    finally:
        sh(["sudo", "-n", "rm", "-f", RULE_FILE], check=False)
        for u in (USER, RULE_USER):
            sh(["sudo", "-n", "pkill", "-u", u], check=False)
            sh(["sudo", "-n", "userdel", "-r", u], check=False)
        if fake:
            shutil.rmtree(fake, ignore_errors=True)
    if prove:
        print(f"prove: the fake sudo failed {failed} step(s) — " + ("good, the check sees it" if failed >= 3 else
                                                                    "BAD: the check missed a sudo that says yes to all"))
        return 0 if failed >= 3 else 1
    print(f"{'all good' if not failed else f'{failed} failed'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
