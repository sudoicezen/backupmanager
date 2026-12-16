# --- 🧩 PARTITIONING (the disktools add-on): partition names, free space, sizes ---
def partition_path(disk: str, n: int) -> str:
    """Kernel name of partition n: sda→sda1, nvme0n1→nvme0n1p1, zd0→zd0p1, /dev/zvol/x/y→/dev/zvol/x/y-part1."""
    if disk.startswith("/dev/zvol/") or disk.startswith("/dev/disk/"):
        return f"{disk}-part{n}"
    return f"{disk}p{n}" if disk[-1].isdecimal() else f"{disk}{n}"


def parted_free_space(disk: str) -> tuple[str, list[tuple[float, float]], list[dict], str]:
    """(table type, free regions [(start MiB, end MiB)], partitions, error) from parted."""
    rc, out = _run_quiet(["sudo", "-n", "parted", "-m", "-s", disk, "unit", "MiB", "print", "free"], timeout=30)
    if rc != 0 and "unrecognised disk label" not in out.lower() and "unrecognized disk label" not in out.lower():
        return "", [], [], out.strip()
    table, free, parts = "", [], []
    for line in out.splitlines():
        f = line.rstrip(";").split(":")
        if len(f) >= 6 and f[0].startswith("/dev/"):
            table = f[5]
        elif len(f) >= 5 and f[0].isdecimal():
            start, end = float(f[1].rstrip("MiB")), float(f[2].rstrip("MiB"))
            if f[4] == "free":
                if end - start >= 2:
                    free.append((start, end))
            else:
                parts.append({"number": int(f[0]), "start": start, "end": end, "fs": f[4],
                              "name": f[5] if len(f) > 5 else ""})
    if table in ("unknown", "loop"):
        table = ""
    return table, free, parts, ""


def parse_size_mib(text: str) -> float | None:
    """'20G', '500M', '1.5T', '100%' (= None meaning all) → MiB."""
    t = (text or "").strip().upper().replace("IB", "").replace("B", "")
    if t in ("", "100%", "ALL", "MAX"):
        return None
    m = re.match(r"^([0-9]*\.?[0-9]+)\s*([KMGT]?)$", t)
    if not m:
        return -1
    mult = {"K": 1 / 1024, "": 1, "M": 1, "G": 1024, "T": 1024 * 1024}[m.group(2)]
    return float(m.group(1)) * mult
