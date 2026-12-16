# =========================================================================================
# --- 🖥 VIRTUAL MACHINES: which VMs there are, which job protects each, and how to get one back ---
# =========================================================================================
VM_URI = "qemu:///system"


def vm_inventory(uri: str = VM_URI) -> list[dict]:
    """Every libvirt VM: name, state and disks ({path, type file|block, target, size, readable})."""
    if not shutil.which("virsh"):
        return []
    rc, out = _run_quiet(["virsh", "-c", uri, "list", "--all", "--name"], timeout=20)
    if rc != 0:
        return []
    vms = []
    for name in [x.strip() for x in out.splitlines() if x.strip()]:     # (a name may have spaces)
        _rc, state = _run_quiet(["virsh", "-c", uri, "domstate", name], timeout=15)
        rc2, bl = _run_quiet(["virsh", "-c", uri, "domblklist", name, "--details"], timeout=20)
        bases = vm_backing_files(uri, name)
        disks = []
        for line in bl.splitlines()[2:] if rc2 == 0 else []:
            f = line.split(None, 3)   # (the path is the rest of the line: it may have spaces)
            if len(f) == 4 and f[1] == "disk" and f[0] in ("file", "block"):
                try:
                    size = os.stat(f[3]).st_size
                except OSError:
                    size = 34_359_738_368 if DEMO else None
                disks.append({"path": f[3], "type": f[0], "target": f[2], "size": size,
                              "readable": DEMO or os.access(f[3], os.R_OK),
                              "backing": bases.get(f[2], [])})
        vms.append({"name": name, "state": state.strip() or "?", "disks": disks, "uri": uri})
    return vms


def vm_backing_files(uri: str, name: str) -> dict[str, list[str]]:
    """{disk target: the base images it's layered on} — a qcow2 overlay (an external snapshot, a VM made from a cloud
    image): a backup without them can't start the VM again. From libvirt's own description of the VM (one call, and
    it works for system VMs whose image files only root can read)."""
    import xml.etree.ElementTree as ET
    rc, out = _run_quiet(["virsh", "-c", uri, "dumpxml", name], timeout=20)
    if rc != 0:
        return {}
    try:
        root = ET.fromstring(out)
    except ET.ParseError:
        return {}
    res: dict[str, list[str]] = {}
    for disk in root.iter("disk"):
        tgt = disk.find("target")
        files, bs = [], disk.find("backingStore")
        while bs is not None:
            src = bs.find("source")
            if src is not None and src.get("file"):
                files.append(src.get("file"))
            bs = bs.find("backingStore")
        top = disk.find("source")
        if not files and disk.find("backingStore") is None and top is not None and top.get("file"):
            files = _vm_chain_of(uri, top.get("file"))   # (a VM that's off: libvirt doesn't write the chain there)
        if tgt is not None and files:
            res[tgt.get("dev", "")] = files
    return res


def _vm_chain_of(uri: str, path: str) -> list[str]:
    """The base images under one disk file, read from the file itself: qemu-img (-U: fine while it's in use), or —
    for image files only root can read — libvirt's storage view of it, one layer at a time."""
    rc, out = _run_quiet(["qemu-img", "info", "--backing-chain", "-U", "--output=json", path], timeout=20)
    if rc == 0:
        try:
            return [i["filename"] for i in json.loads(out)[1:] if i.get("filename")]
        except (ValueError, TypeError, KeyError):
            pass
    import xml.etree.ElementTree as ET
    chain, cur = [], path
    for _ in range(16):
        rc, out = _run_quiet(["virsh", "-c", uri, "vol-dumpxml", cur], timeout=20)
        try:
            nxt = ET.fromstring(out).findtext("backingStore/path") if rc == 0 else None
        except ET.ParseError:
            nxt = None
        if not nxt or nxt in chain:
            break
        chain.append(nxt)
        cur = nxt
    return chain


def _vm_inside(p: str, folders: list[str]) -> bool:
    return any(p == f or p.startswith(f.rstrip("/") + "/") for f in folders if f)


def vm_job_folders(kind: str, job: dict) -> list[str]:
    if kind == "backrest":
        return [m["host"].rstrip("/") for m in job.get("maps", [])] or list(br_live_paths(job))
    return [x.rstrip("/") for x in job_sources(job)]


def vm_protection(state: dict, name: str) -> list[dict]:
    """The jobs that freeze this VM before their backup: {kind, job, step, folders}."""
    return [{"kind": k, "job": j, "step": st, "folders": vm_job_folders(k, j)}
            for k, j in all_jobs(state) if k in ("restic", "borg", "kopia", "tar", "backrest")
            for st in j.get("pre_steps") or [] if st.get("type") == "vm" and st.get("vm") == name]


def vm_status(state: dict, vm: dict) -> tuple[str, str, list[dict]]:
    """(mark, what's wrong or who protects it, the protecting jobs) — ❗ not backed up, ⚠️ half, ✅ protected."""
    prot = vm_protection(state, vm["name"])
    if not prot:
        return "❗", "not backed up", prot
    disks = vm["disks"]
    if not disks:      # (none known isn't "all of them are in the job")
        return "⚠️", "its disks aren't files this page can see (a storage pool volume, a network disk, or libvirt didn't " \
                     "answer): check that the job has them", prot
    if any(str(d["path"]).endswith(".bm-backup") for d in disks):
        return "⚠️", "it runs on the snapshot of a backup that was cut off: its newest data is in a *.bm-backup file, which " \
                     "backups leave out. Merge it back: virsh blockcommit (see the job's log)", prot
    if any(d["type"] == "block" for d in disks):
        return "⚠️", "a disk is a block device (zvol / LVM) — files-based backups can't read it; use ZFS " \
                     "snapshots + replication", prot
    full = [p for p in prot if all(_vm_inside(d["path"], p["folders"]) for d in disks)]
    if not full:
        return "⚠️", "frozen during the backup, but its disk files aren't in the job's folders", prot
    bases = [b for d in disks for b in d.get("backing") or []]
    whole = [p for p in full if all(_vm_inside(b, p["folders"]) for b in bases)]
    if not whole:
        return "⚠️", ("its disk is layered on a base image outside the job's folders (" +
                      ", ".join(b for b in bases if not any(_vm_inside(b, p["folders"]) for p in full))[:120] +
                      ") — without it a restored VM won't start"), prot
    full = whole
    if not any(p["kind"] == "backrest" for p in full) and any(not d["readable"] for d in disks):
        return "⚠️", "the job runs as you and can't read the disk files (only root can)", prot
    return "✅", ", ".join(job_title(p["kind"], p["job"]) for p in full), prot


def vm_rows(state: dict) -> list[dict]:
    out = []
    for vm in vm_inventory():
        mark, why, prot = vm_status(state, vm)
        last = None
        for p in prot:
            if p["kind"] in ("restic", "borg", "kopia", "tar"):
                t = last_backup_results(p["kind"], p["job"]).get("last_success")
                last = max(last or 0, t or 0) or last
        out.append({**vm, "mark": mark, "why": why, "prot": prot, "last": last})
    return out


def vm_backup_running(state: dict, vm: str) -> str:
    """A backup job with a step for this VM (it stops / pauses / snapshots it) that's running right now: its title
    ("" = none). Read from the jobs' own services, so every mode of the step counts."""
    try:
        return _vm_backup_running(state, vm)
    except Exception:  # noqa: BLE001  (it only decides whether to ask first)
        return ""


def _vm_backup_running(state: dict, vm: str) -> str:
    for kind, j in all_jobs(state):
        if kind == "sync" or not any(st.get("type") == "vm" and st.get("vm") == vm for st in j.get("pre_steps") or []):
            continue
        for x in job_artifacts(state, kind, j)["files"]:
            if x["unit"].endswith(".service") and not re.search(r"check|drill|verify|watch", x["unit"]):
                pre = ["systemctl"] + (["--user"] if x["scope"] == "user" else [])
                if _run_quiet(pre + ["is-active", x["unit"]], timeout=10)[1].strip() in ("active", "activating"):
                    return job_title(kind, j)
    return ""


def vm_unprotected(state: dict) -> list[dict]:
    """For the Recovery Scorecard: VMs no job protects properly."""
    return [{"path": f"🖥 VM {r['name']}", "why": "a virtual machine — " + r["why"], "partly": [],
             "holds_backups": [], "vm": r["name"]} for r in vm_rows(state) if r["mark"] != "✅"]


def vm_restore_script(vm: str, disks: list[str], xml: str, restored: str, uri: str = VM_URI,
                      fetch: list[str] | None = None, bases: list[str] | None = None) -> str:
    """A plain script that puts a VM back from restored files: it keeps the current disks (renamed .before-restore),
    copies the restored ones into place, re-creates the VM from its saved definition and starts it. It asks before
    every step that changes something."""
    q = shlex.quote
    L = ["#!/usr/bin/env bash", f"# backupmanager: put the virtual machine '{vm}' back from a backup.",
         "# Read it first. It asks before each step that changes something; nothing is deleted — the disks it",
         "# replaces are kept next to them as <disk>.before-restore.", "set -euo pipefail",
         f'V="env LC_ALL=C virsh -c {uri}"', f"VM={q(vm)}", f"R={q(restored.rstrip('/'))}   # where the backup's files were restored to",
         'ask() { read -r -p "$1 [y/N] " a; [[ "$a" == [yY]* ]]; }', ""]
    if fetch:
        L += ["# 1. Get the files out of the backup", *fetch, ""]
    else:
        L += ["# 1. The files must already be restored into $R (keeping their full paths), e.g. with",
              "#    the job's ♻️ Restore, into that folder.", ""]
    L += ["# 2. Check they're all there"]
    for d in disks:
        L.append(f'[[ -f "$R"{q(d)} ]] || {{ echo "Missing: $R{d} — restore it first."; exit 1; }}')
    for b in bases or []:   # (a base image: needed only where it's missing on this computer)
        L.append(f'[[ -f {q(b)} || -f "$R"{q(b)} ]] || {{ echo "Missing: {b} (a base image its disk is built on) — '
                 "it isn't here and isn't in the backup.\"; exit 1; }")
    L.append(f'[[ -f "$R"{q(xml)} ]] || {{ echo "Missing: $R{xml} (the VM definition) — restore it first."; exit 1; }}')
    L += ["", "# 3. The VM must be off",
          # (anything but "shut off" — running, paused, shutting down: its disks may still be written)
          # (no answer isn't "no such machine": its disk was replaced while it ran)
          'ALL=$($V list --all --name) || { echo "libvirt does not answer — nothing was changed."; exit 1; }',
          'ST=""; if grep -qxF -- "$VM" <<< "$ALL"; then',
          '    ST=$($V domstate "$VM") || { echo "Could not ask whether $VM is running — nothing was changed."; exit 1; }', "fi",
          'if [[ -n "$ST" && "$ST" != "shut off" ]]; then',
          '    ask "$VM is $ST. Shut it down now?" || exit 1',
          '    $V shutdown "$VM"; for i in $(seq 1 60); do [[ "$($V domstate "$VM")" == "shut off" ]] && break; sleep 3; done',
          '    [[ "$($V domstate "$VM")" == "shut off" ]] || { echo "It did not shut down — stop it yourself, then run this again."; exit 1; }',
          "fi", "", "# 4. Put the disks back (the current ones are kept as .before-restore)"]
    for d in disks:
        part = q(d + ".restore-part")
        L += [f'if ask {q("Replace " + d + " with the restored copy?")}; then',
              f"    sudo mkdir -p {q(os.path.dirname(d))}",
              # copied next to it first: a copy that fails (disk full…) never touches the current disk; the current
              # one is then kept under a name of its own for every restore (an older safety copy is never replaced)
              f'    if ! sudo cp --sparse=always "$R"{q(d)} {part}; then',
              "        echo " + q("Couldn't copy " + d + " — the current disk was not changed (delete the half copy " + d
                                  + ".restore-part when you're done).") + "; exit 1",
              "    fi",
              f'    if [[ -e {q(d)} ]]; then sudo mv -- {q(d)} {q(d + ".before-restore-")}"$(date +%Y%m%d-%H%M%S)"; fi',
              f"    sudo mv -- {part} {q(d)}", "fi"]
    if bases:
        L += ["", "# 4b. The base images its disks are built on: put back only where missing — one that's here is",
              "#     left alone (other VMs may share it; it never changes)"]
        for b in bases:
            L += [f"if [[ ! -e {q(b)} ]] && ask {q('Put back the base image ' + b + '?')}; then",
                  f'    sudo mkdir -p {q(os.path.dirname(b))} && sudo cp --sparse=always "$R"{q(b)} {q(b)}', "fi"]
    L += ["", "# 5. Re-create the VM from its saved definition, and start it",
          f'ask "Define $VM from the saved definition?" && $V define "$R"{q(xml)}',
          # (a machine that was suspended to disk goes on from its saved memory — over a disk that's now another one: damage)
          'if $V dominfo "$VM" 2>/dev/null | grep -qiE "^managed save: *yes"; then',
          '    echo "$VM was suspended: libvirt kept its memory from then, which does not fit the restored disk (it would damage it)."',
          '    ask "Throw that saved memory away, so it starts fresh?" || { echo "Not started. Before you start it: $V managedsave-remove $VM"; exit 1; }',
          '    $V managedsave-remove "$VM"', "fi",
          'ask "Start $VM now?" && $V start "$VM"',
          'echo "Done. When it works, delete the .before-restore-* files to free the space."', ""]
    return "\n".join(L)


