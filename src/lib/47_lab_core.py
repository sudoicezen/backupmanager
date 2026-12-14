# --- 🧭 Menu paths ("Backups › Restic"), and the retired practice lab's leftovers (found and removed) ---
def menu_path(view_id: str) -> str:
    """Where a page is in the menu right now, e.g. '🧰 Backup Tools › Restic' — so texts that point at a page
    (the lab's steps) follow the menu whenever it changes."""
    cats = dict((c, l) for l, c in MENU_CATEGORIES)
    for cat, items in CATEGORY_UTILITIES.items():
        for label, v in items:
            if v == view_id:
                return f"{cats.get(cat, cat)} › {label.split(':')[0].split(' (')[0]}"
    return SUB_VIEW_LABELS.get(view_id, view_id)


def menu_paths_in(text: str) -> str:
    return re.sub(r"@@MENU:(view-[a-z0-9-]+)@@", lambda m: menu_path(m.group(1)), text)




# ── The practice lab was retired (2026.12.10.242, the trim): what it set up on a computer is found and removed ──────
LAB_DIR_DEFAULT = Path.home() / "backupmanager-lab"


def lab_leftovers(state: dict) -> dict:
    """What a practice lab set up and left on this computer: {"dir": its folder ('' = none), "down": its own remove
    script ('' = none), "vms": [lab-… VMs], "net": the bmlab network is there}. Only reads (virsh as you)."""
    d = Path(os.path.expanduser((state.get("lab") or {}).get("dir") or str(LAB_DIR_DEFAULT)))
    out = {"dir": str(d) if d.is_dir() and (d / "lab-up.sh").exists() else "", "down": "", "vms": [], "net": False}
    if out["dir"] and (d / "lab-down.sh").is_file():
        out["down"] = str(d / "lab-down.sh")
    if shutil.which("virsh"):
        rc, names = _run_quiet(["virsh", "-c", "qemu:///system", "list", "--all", "--name"], timeout=15)
        if rc == 0:
            out["vms"] = [n.strip() for n in names.splitlines()
                          if n.strip() in ("lab-main", "lab-nas", "lab-cloud", "lab-desktop")]
        rc, _o = _run_quiet(["virsh", "-c", "qemu:///system", "net-info", "bmlab"], timeout=15)
        out["net"] = rc == 0
    return out


def lab_leftovers_text(lo: dict) -> str:
    """What's left and how to remove it by hand (the folder is never deleted for you: it's a folder you chose)."""
    v = "virsh -c qemu:///system"
    lines = ["The practice lab was retired (a separate learning project may carry it on). It left this behind:"]
    if lo["vms"]:
        lines.append("  • virtual machines: " + ", ".join(lo["vms"]))
    if lo["net"]:
        lines.append("  • the lab's network: bmlab")
    if lo["dir"]:
        lines.append(f"  • its folder: {lo['dir']} (scripts, keys, a downloaded system image)")
    lines += ["", "By hand:"]
    if lo["down"]:
        lines.append(f"  cd {shlex.quote(lo['dir'])} && ./lab-down.sh --all")
    else:
        lines += [f"  {v} destroy {n}; {v} undefine {n} --remove-all-storage --snapshots-metadata --nvram"
                  for n in lo["vms"]]
        if lo["net"]:
            lines.append(f"  {v} net-destroy bmlab; {v} net-undefine bmlab")
    if lo["dir"]:
        lines.append(f"  then, when you're sure nothing in it is yours: rm -r {shlex.quote(lo['dir'])}")
    return "\n".join(lines)
