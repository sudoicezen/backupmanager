"""Add-ons have their own versions (the owner, 2026-12-14): a fix to an add-on ships as that add-on's new version, not
a new backupmanager. The app's fingerprints are the baseline it was released with; a newer add-on is accepted when a
checkout lists it next to the script, or when you took it from ⬆ Check for Updates (checked against the add-on list,
and against the signed checksums when you trust a key)."""
import hashlib
import json
import subprocess
import sys

from conftest import load_bm

BM = load_bm()
ROOT = BM.Path(__file__).resolve().parents[1]


def test_the_build_keeps_the_index_and_baseline_in_step():
    assert subprocess.run([sys.executable, str(ROOT / "tools" / "build.py"), "--check"]).returncode == 0
    idx = json.loads((ROOT / "modules" / "index.json").read_text())
    vers = json.loads((ROOT / "modules" / "versions.json").read_text())["modules"]
    for mid, info in BM.MODULE_INDEX.items():
        e = idx["modules"][info["file"]]
        assert e["id"] == mid and e["version"] == vers[mid]["version"]
        assert e["sha256"] == hashlib.sha256((ROOT / "modules" / info["file"]).read_bytes()).hexdigest()
        assert BM.MODULE_BASE_VERSIONS[mid] <= e["version"]
        # (each file the repo has is accepted next to the script: its baseline, or listed in index.json)
        assert BM.module_accepts(mid, e["sha256"], ROOT / "modules") == e["version"]


def test_what_is_accepted(tmp_path, monkeypatch):
    mid = "docker"
    base = BM.MODULE_INDEX[mid]["sha256"]
    newer = "ab" * 32
    assert BM.module_accepts(mid, base) == BM.MODULE_BASE_VERSIONS[mid]
    assert BM.module_accepts(mid, newer) is None                              # (unknown bytes: never)
    # a checkout's own index next to the script — only in a real checkout (.git), yours alone; never the downloaded
    # modules folder's
    repo = tmp_path / "repo"
    mods = repo / "modules"
    mods.mkdir(parents=True)
    (mods / "index.json").write_text(json.dumps({"modules": {"docker.py": {"sha256": newer, "version": 9}}}))
    (mods / "docker.py").write_text("x")
    mods.chmod(0o755)
    (mods / "index.json").chmod(0o644)
    (mods / "docker.py").chmod(0o644)
    assert BM.module_accepts(mid, newer, mods) is None                        # (no .git: a script in /tmp, say)
    (repo / ".git").mkdir()
    assert BM.module_accepts(mid, newer, mods) == 9
    mods.chmod(0o755)
    (repo / ".git").mkdir(exist_ok=True)
    mods.chmod(0o777)                                                         # (others could plant files there)
    try:
        assert BM.module_accepts(mid, newer, mods) is None
    finally:
        mods.chmod(0o755)
    (mods / "index.json").chmod(0o666)
    assert BM.module_accepts(mid, newer, mods) is None
    (mods / "index.json").chmod(0o644)
    (mods / "index.json").write_text('{"modules": {"docker.py": {"sha256": "x", "version": "nine"}}}')
    assert BM.module_accepts(mid, newer, mods) is None                        # (bad values: never a crash)
    (mods / "index.json").write_text('{"modules": ["not", "a", "dict"]}')
    assert BM.module_accepts(mid, newer, mods) is None
    monkeypatch.setattr(BM, "MODULES_DIR", mods)
    (mods / "index.json").write_text(json.dumps({"modules": {"docker.py": {"sha256": newer, "version": 9}}}))
    assert BM.module_accepts(mid, newer, mods) is None
    # one you took from ⬆ Check for Updates (recorded in the settings)
    BM.set_addon_accepted({"addon_updates": {mid: {"version": 9, "sha256": newer}}})
    try:
        assert BM.module_accepts(mid, newer) == 9
        BM.set_addon_accepted({"addon_updates": {mid: {"version": BM.MODULE_BASE_VERSIONS[mid], "sha256": newer}}})
        assert BM.module_accepts(mid, newer) is None                          # (not newer than this version's own)
    finally:
        BM.set_addon_accepted({})


def test_add_on_updates_offered_and_installed(tmp_path, monkeypatch):
    mods = tmp_path / "mods"
    mods.mkdir()
    monkeypatch.setattr(BM, "MODULES_DIR", mods)
    base_file = mods / "docker.py"
    # this version's own docker.py installed
    data = None
    for c in BM.module_candidates("docker"):
        if c.is_file() and hashlib.sha256(c.read_bytes()).hexdigest() == BM.MODULE_INDEX["docker"]["sha256"]:
            data = c.read_bytes()
    if data is None:     # (the repo's copy is already a newer add-on: make a stand-in for the baseline)
        import pytest
        pytest.skip("no baseline copy of docker.py here")
    base_file.write_bytes(data)
    new = data + b"\n# a fix\n"
    sha = hashlib.sha256(new).hexdigest()
    listing = {"modules": {"docker.py": {"id": "docker", "version": BM.MODULE_BASE_VERSIONS["docker"] + 1,
                                         "sha256": sha, "core_min": BM.APP_VERSION, "notes": "a fix"},
                           "podman.py": {"id": "podman", "version": 99, "sha256": "cd" * 32,
                                         "core_min": "2099.1.1.1", "notes": "needs a newer app"}}}
    monkeypatch.setattr(BM, "_update_ref", lambda: "abc123")
    monkeypatch.setattr(BM, "_fetch_raw", lambda ref, path: json.dumps(listing).encode())
    st: dict = {}
    ups, err = BM.addon_updates(st, [])
    assert not err and [u["id"] for u in ups] == ["docker"] and ups[0]["notes"] == "a fix"   # (podman: needs newer app)
    monkeypatch.setattr(BM, "fetch_module_bytes", lambda file, want: (new, "") if want == sha else (None, "no"))
    ok, msg = BM.install_addon_update(st, ups[0], [])
    try:
        assert ok and base_file.read_bytes() == new and st["addon_updates"]["docker"]["sha256"] == sha
        assert BM.module_file("docker")[0] == base_file                      # (loaded from now on)
        # with a trusted key, an unsigned list offers nothing
        monkeypatch.setattr(BM, "verify_release", lambda *a, **k: ("bad", "No signed checksums"))
        ups2, err2 = BM.addon_updates(st, ["ssh-ed25519 AAAA key"])
        assert ups2 == [] and "isn't signed by a key you trust" in err2
    finally:
        BM.set_addon_accepted({})


def test_version_is_the_release_date():
    """Versions are YYYY.MM.DD.N with the real release date (2026-12-15): two-digit month and day (installed copies
    compare the numbers and read update notes only from four-part headings) and newer than the version before it."""
    import datetime, re
    v = BM.APP_VERSION
    assert re.fullmatch(r"\d{4}\.\d{2}\.\d{2}\.[1-9]\d*", v), v
    datetime.date(*map(int, v.split(".")[:3]))   # (a real date)
    heads = re.findall(r"^### (\d{4}\.\d{2}\.\d{2}\.\d+)\s*$", (ROOT / "CHANGELOG.md").read_text(), re.M)
    assert heads[0] == v and BM.version_tuple(v) > BM.version_tuple(heads[1]), heads[:2]
    if BM.version_tuple(v) > (2026, 12, 10, 254):   # (from the change on: not a date in the future)
        assert datetime.date(*map(int, v.split(".")[:3])) <= datetime.date.today() + datetime.timedelta(days=1)
