"""Round 9 (2026-12-16): the folders a Backrest plan names itself — a network share among them is never left out, and a link is
backed up as what it leads to, or the run says so and nothing is thinned. The plans' own scripts, run with the real restic."""
import os
import shutil
import subprocess

import pytest
from conftest import load_bm
from test_round8_backrest_root import Run, folder, plan_of

BM = load_bm()
HELD = "Old snapshots were NOT thinned"


class Shares(Run):
    """… with a findmnt that says these folders are mounted from a NAS (nothing is mounted for real)."""

    def __init__(self, tmp_path, plan: dict, *mounts, root: bool = True) -> None:
        super().__init__(tmp_path, plan, root)
        d = tmp_path / "bin"
        d.mkdir()
        (tmp_path / "mounts").write_text("".join(f"{m} {t}\n" for m, t in mounts))
        (d / "findmnt").write_text(f'#!/bin/bash\n[[ "$*" == *OPTIONS* ]] && x=" rw"\nwhile read -r l; do echo "$l$x"; done < "{tmp_path}/mounts"\n')
        (d / "findmnt").chmod(0o755)
        self.env["PATH"] = f"{d}:{self.env['PATH']}"

    def files(self) -> list[str]:
        return [x for x in self.restic("ls", "latest").splitlines() if x.startswith("/") and x.endswith("/f")]


def run_ok(run: Run) -> str:
    rc, out = run()
    assert rc == 0 and "REFUSED" not in out, out[-2500:]
    return out


# every way a plan names a folder that is on a share inside another of its folders
@pytest.mark.parametrize("fs, merged", [("nfs4", False), ("cifs", True), ("tmpfs", False)])
@pytest.mark.parametrize("how", ["container", "container-part", "real", "real-inside", "native", "native-real"])
def test_a_share_the_plan_names_itself_is_backed_up(tmp_path, how, fs, merged):
    ct, a, nas = tmp_path / "ct", folder(tmp_path / "a"), folder(tmp_path / "nas", "photo")
    real = "real" in how
    if how.startswith("native"):             # (Backrest ran on this computer: no mappings; both folders named)
        share = folder(a / "up", "photo")
        more, seen = {"paths": [str(a), str(share)], "maps": []}, share
    elif how == "real-inside":                # (mapped from inside the other mapped folder)
        share = folder(a / "up", "photo")
        more, seen = {"paths": [str(ct / "i")], "maps": [{"host": str(a), "snap": str(ct / "i")},
                                                        {"host": str(share), "snap": str(ct / "i/pics")}]}, share
    else:
        (a / "up").mkdir()
        more = {"paths": [str(ct / "i")] + ([str(ct / "i/up/sub")] if how == "container-part" else []),
                "maps": [{"host": str(a), "snap": str(ct / "i")}, {"host": str(nas), "snap": str(ct / "i/up")}]}
        seen = nas if real else ct / "i/up"
    below = folder(seen / "below") if real or how.startswith("native") else ct / "i/up/below"
    folder(nas / "below")
    folder(nas / "sub")
    if real:
        more["real_paths"] = True
    plan = plan_of(uri=str(tmp_path / "repo"), **more)
    if merged:
        plan = {**plan_of(uri=str(tmp_path / "repo"), name="off", disabled=True), "merged_plans": [plan], "name": "p"}
        plan["merged_plans"][0]["name"] = "p"
    run = Shares(tmp_path, plan, (seen, fs), (below, "nfs4"), root=not real)
    out = run_ok(run)
    assert str(seen / "f") in run.files() and HELD not in out, (run.files(), out[-2500:])
    # (a share of its own deeper in it isn't one the plan names: still left out, and said)
    assert str(below / "f") not in run.files() and f": {below}" in out, (run.files(), out[-2500:])


def test_a_share_no_one_named_stays_out(tmp_path):
    """The old rule holds: a drive mounted inside a folder isn't this computer's files — also where another mapping of the same
    container, outside the plan, leads to it, or the plan leaves it out itself."""
    ct, a = tmp_path / "ct", folder(tmp_path / "a")
    up = folder(a / "up")
    maps = [{"host": str(a), "snap": str(ct / "i")}, {"host": str(up), "snap": str(ct / "other")}]
    run = Shares(tmp_path, plan_of(uri=str(tmp_path / "repo"), paths=[str(ct / "i")], maps=maps, real_paths=True),
                 (up, "nfs4"), root=False)
    assert f": {up}" in run_ok(run) and run.files() == [str(a / "f")]
    (tmp_path / "2").mkdir()
    maps[1]["snap"] = str(ct / "i/pics")
    run = Shares(tmp_path / "2", plan_of(uri=str(tmp_path / "repo2"), paths=[str(ct / "i")], maps=maps, real_paths=True,
                                         excludes=["pics"]), (up, "nfs4"), root=False)
    assert f": {up}" in run_ok(run) and run.files() == [str(a / "f")]


@pytest.mark.parametrize("real", [False, True])
def test_a_folder_named_inside_a_share_that_stays_out(tmp_path, real):
    """restic leaves out everything in a folder that's left out, a folder named by itself too."""
    a = folder(tmp_path / "a")
    nas = folder(a / "nas [1]")
    keep = folder(nas / "x y/keep", "mine")
    folder(nas / "x y/other")
    folder(nas / "$big")
    run = Shares(tmp_path, plan_of(uri=str(tmp_path / "repo"), paths=[str(a), str(keep)], real_paths=real),
                 (str(nas).replace(" ", "\\x20"), "nfs4"), root=not real)
    out = run_ok(run)
    assert sorted(run.files()) == sorted([str(a / "f"), str(keep / "f")]), out[-2500:]


def test_a_named_share_that_goes_away_holds_the_old_snapshots(tmp_path):
    """A share mapped from inside another mapped folder: not mounted, it's an empty folder there."""
    ct, a = tmp_path / "ct", folder(tmp_path / "a")
    up = folder(a / "up")
    (a / "pics").mkdir()                                             # (Docker made the mount point)
    for real in (False, True):
        t = tmp_path / str(real)
        t.mkdir()
        run = Shares(t, plan_of(uri=str(t / "repo"), paths=[str(ct / "i")], real_paths=real, maps=[
            {"host": str(a), "snap": str(ct / "i")}, {"host": str(up), "snap": str(ct / "i/pics")}]), root=not real)
        run_ok(run)
        (up / "f").unlink()
        out = run_ok(run)
        assert HELD in out and f"{up} (empty now" in out and len(run.snaps()) == 2, out[-2500:]
        folder(up)


# ── links ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def linked(tmp_path):
    docs, disk = folder(tmp_path / "docs"), folder(tmp_path / "disk/photos", "photo")
    folder(disk / "cache")
    (tmp_path / "photos").symlink_to(disk)
    return docs, disk, tmp_path / "photos"


@pytest.mark.parametrize("how", ["native", "native-real", "mapped-real", "added", "mapped-inside"])
def test_a_link_is_backed_up_as_what_it_leads_to(tmp_path, how):
    docs, disk, link = linked(tmp_path)
    ct = tmp_path / "ct"
    more = {"native": {"paths": [str(docs), str(link)]},
            "native-real": {"paths": [str(docs), str(link) + "/"], "real_paths": True},
            "mapped-real": {"paths": [str(ct / "d"), str(ct / "p")], "real_paths": True, "maps": [
                {"host": str(docs), "snap": str(ct / "d")}, {"host": str(link), "snap": str(ct / "p")}]},
            "added": {"paths": [str(ct / "d"), str(link)], "added_paths": [str(link)], "real_paths": True,
                      "maps": [{"host": str(docs), "snap": str(ct / "d")}]},
            "mapped-inside": {"paths": [str(ct / "d")], "real_paths": True, "maps": [
                {"host": str(docs), "snap": str(ct / "d")}, {"host": str(docs / "ln"), "snap": str(ct / "d/p")}]}}[how]
    if how == "mapped-inside":
        (docs / "ln").symlink_to(disk)
        link = docs / "ln"
    top = {"mapped-real": ct / "p", "mapped-inside": ct / "d/p"}.get(how, link)
    plan = plan_of(uri=str(tmp_path / "repo"), excludes=[f"{top}/cache"], **more)
    # root's record of where each folder leads has the link: one into the system's folders is asked about first
    assert BM.br_places(plan)[[x for x in BM.br_places(plan) if x.rstrip("/") == str(link)][0]] == str(disk)
    run = Shares(tmp_path, plan, root=how == "native")
    out = run_ok(run)
    assert sorted(run.files()) == sorted([str(docs / "f"), str(disk / "f")]) and HELD not in out, (run.files(), out[-2500:])
    # its drive is away: the files are missed (a look at the link found none, ever: "meant to be empty")
    (disk / "f").rename(tmp_path / "f.away")
    shutil.rmtree(disk / "cache")
    out = run_ok(run)
    assert f"{disk} (empty now" in out and HELD in out and len(run.snaps()) == 2, out[-2500:]
    (tmp_path / "f.away").rename(disk / "f")
    assert HELD not in run_ok(run) and len(run.snaps()) == 1
    # it leads elsewhere now: never followed there by root, the place it was saved with is read, and it's said
    link.unlink()
    link.symlink_to(folder(tmp_path / "secret", "not yours"))
    out = run_ok(run)
    assert "a link that leads to" in out and HELD in out and "so skipped" not in out and str(disk / "f") in run.files(), out[-2500:]
    assert not [x for x in run.files() if "secret" in x] and len(run.snaps()) == 2


def test_a_link_to_a_folder_in_another_of_the_plans_folders(tmp_path):
    """Root's layer refuses a folder inside another: it comes along with that one."""
    docs = folder(tmp_path / "docs")
    folder(docs / "in", "three")
    (tmp_path / "l").symlink_to(docs / "in")
    plan = plan_of(uri=str(tmp_path / "repo"), paths=[str(tmp_path / "l"), str(docs)], real_paths=True)
    saved, inside, links = BM.br_reads(plan)
    assert saved == {str(docs): str(docs)} and inside == {str(docs / "in"): str(docs / "in")} and links == {str(tmp_path / "l"): str(docs / "in")}
    run = Shares(tmp_path, plan, root=False)
    assert HELD not in run_ok(run) and sorted(run.files()) == [str(docs / "f"), str(docs / "in/f")]


def test_a_folder_that_became_a_link_after_saving(tmp_path):
    """A plan without mappings: only the link would be saved. Said, nothing thinned; saved again, it's followed."""
    docs, pics = folder(tmp_path / "docs"), folder(tmp_path / "pics", "photo")
    plan = plan_of(uri=str(tmp_path / "repo"), paths=[str(docs), str(pics)])
    run = Shares(tmp_path, plan)
    run_ok(run)
    pics.rename(tmp_path / "moved")
    pics.symlink_to(tmp_path / "moved")
    out = run_ok(run)
    assert "only the link was saved" in out and HELD in out and "empty now" not in out and len(run.snaps()) == 2, out[-2500:]
    (tmp_path / "again").mkdir()
    again = Shares(tmp_path / "again", plan)
    assert HELD not in run_ok(again) and str(tmp_path / "moved/f") in again.files()


def test_a_link_inside_a_mapped_folder_is_said(tmp_path):
    """On container paths what the link leads to isn't in the container's folders: said, held — the real paths follow it."""
    ct, a, other = tmp_path / "ct", folder(tmp_path / "a"), folder(tmp_path / "other", "photo")
    (a / "ln").symlink_to(other)
    plan = plan_of(uri=str(tmp_path / "repo"), paths=[str(ct / "i"), str(ct / "i/ln")],
                   maps=[{"host": str(a), "snap": str(ct / "i")}])
    out = run_ok(Shares(tmp_path, plan))
    assert "Switch to Real Paths" in out and HELD in out, out[-2500:]
    (tmp_path / "real").mkdir()
    real = Shares(tmp_path / "real", {**plan, "real_paths": True}, root=False)
    assert HELD not in run_ok(real) and str(other / "f") in real.files()


def test_a_mapped_link_is_no_empty_folder(tmp_path):
    """On container paths a link is followed by its mapping — but the look for files found none in the link itself: every run
    said its folders were empty, and nothing was ever thinned."""
    _docs, disk, link = linked(tmp_path)
    run = Shares(tmp_path, plan_of(uri=str(tmp_path / "repo"), paths=[str(tmp_path / "ct")],
                                   maps=[{"host": str(link), "snap": str(tmp_path / "ct")}]))
    run_ok(run)
    out = run_ok(run)
    assert "NOT thinned" not in out and len(run.snaps()) == 1, out[-2500:]


def test_the_converted_job_reads_the_same_folders(tmp_path, monkeypatch):
    docs, disk, link = linked(tmp_path)
    (docs / "ln").symlink_to(disk)
    plan = plan_of(paths=["/d"], excludes=["/d/p/cache"], maps=[{"host": str(docs), "snap": "/d"}, {"host": str(docs / "ln"), "snap": "/d/p"}])
    assert BM.br_convert_sources(plan) == [str(docs), str(disk)] and BM.br_convert_excludes(plan) == [f"{disk}/cache"]
    plan["maps"][1]["host"] = str(folder(docs / "nas"))
    assert BM.br_convert_blockers(plan, {}) == []
    monkeypatch.setattr(BM.os.path, "ismount", lambda p: p == str(docs / "nas"))
    monkeypatch.setattr(BM, "_run_quiet", lambda a, **k: (0, "nfs4\n") if a[0] == "findmnt" else (1, ""))
    assert any("network share" in x for x in BM.br_convert_blockers(plan, {}))


def test_the_whole_computer_isnt_added_through_a_link(tmp_path):
    _docs, disk, link = linked(tmp_path)
    (tmp_path / "all").symlink_to("/")
    plan = plan_of(paths=["/x"], real_paths=True)
    assert BM.br_added_problem(plan, [str(link)]) is None
    assert "whole computer" in BM.br_added_problem(plan, [str(tmp_path / "all")])


def test_a_snapshot_never_hides_a_share_the_job_names(tmp_path):
    """From a snapshot: a share inside a ZFS folder is covered by the folder's snapshot. Asked for by name, the live files are
    read instead (and said) — not an empty folder."""
    d, pool = tmp_path / "bin", tmp_path / "pool"
    d.mkdir()
    (pool / "nas").mkdir(parents=True)
    (d / "zfs").write_text(f'#!/bin/bash\n[ "$1" = list ] && printf "pool\\t{pool}\\tyes\\n"\nexit 0\n')
    (d / "findmnt").write_text('#!/bin/bash\ncase "$*" in\n'
                               f'  -rn*) printf "{pool} zfs\\n{pool}/nas nfs4\\n" ;;\n'
                               f'  *FSTYPE*/nas) echo nfs4 ;; *FSTYPE*) echo zfs ;; *TARGET*) echo {pool} ;; *) echo pool ;;\nesac\n')
    for x in ("zfs", "findmnt"):
        (d / x).chmod(0o755)

    def start(*folders) -> str:
        return subprocess.run(["bash", "-c", BM.SNAPVIEW_BASH + '\n_bm_view_start t "$@"; echo "$? $BM_VIEW_WHY"; rm -f "$BM_VIEW_LIST"; '
                               'rmdir "${BM_VIEW_STAGE:-/nonexistent}" 2>/dev/null', "x", *map(str, folders)],
                              env={**os.environ, "PATH": f"{d}:{os.environ['PATH']}", "TMPDIR": str(tmp_path)},
                              capture_output=True, text=True, timeout=60).stdout.strip().splitlines()[-1]
    assert start(pool) == "0"
    assert start(pool, pool / "nas").startswith("1 ") and "network share" in start(pool, pool / "nas")
    # the plan's script names it there, also when it's mapped from inside the other folder
    sh = BM.br_script(plan_of(paths=["/i"], snap_view=True, maps=[{"host": str(pool), "snap": "/i"}, {"host": str(pool / "nas"), "snap": "/i/n"}]))
    line = next(x for x in sh.splitlines() if "&& bm_view_start" in x)
    assert line.split("bm_view_start", 1)[1].count(str(pool / "nas")) == 1


# ── the second look ────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("how", ["native", "mapped-real", "any-case"])
def test_an_exclude_by_name_never_drops_the_folder_a_link_leads_to(tmp_path, how):
    """restic looks for "cache" in the whole path: /mnt/cache/photos was left out altogether, with a ✅."""
    docs, real = folder(tmp_path / "docs"), folder(tmp_path / "cache/photos", "photo")
    folder(real / "cache")
    folder(real / "deep")
    folder(real / "deep/cache")
    folder(docs / "cache")
    (tmp_path / "photos").symlink_to(real)
    more = {"paths": [str(docs), str(tmp_path / "photos")]}
    if how == "mapped-real":
        more = {"paths": ["/d", "/p"], "real_paths": True,
                "maps": [{"host": str(docs), "snap": "/d"}, {"host": str(tmp_path / "photos"), "snap": "/p"}]}
    more["iexcludes" if how == "any-case" else "excludes"] = ["CACHE" if how == "any-case" else "cache"]
    plan = plan_of(uri=str(tmp_path / "repo"), **more)
    run = Shares(tmp_path, plan, root=how != "mapped-real")
    run_ok(run)
    assert sorted(run.files()) == sorted([str(docs / "f"), str(real / "f"), str(real / "deep/f")])
    if how == "mapped-real":
        assert BM.br_convert_excludes(plan) == [f"{docs}/**/cache", f"{real}/**/cache"]
    # (a name that isn't on the way to a folder stays as it was written)
    assert BM.br_only_inside("*.tmp", ["/mnt/cache/photos"]) == ["*.tmp"] and BM.br_only_inside("/x/cache", ["/x/cache/p"]) == ["/x/cache"]


@pytest.mark.parametrize("locale", ["C", "C.UTF-8"])
def test_the_rest_of_a_share_is_left_out_without_a_list_of_it(tmp_path, locale):
    """A share with many files made restic's command line too long: the whole plan failed at every run."""
    a = folder(tmp_path / "a")
    nas = folder(a / "nas")
    keep = [folder(nas / n) for n in ("keep", "ke/in er", "[a]-^b\\", "kö/ab")]
    for n in ("k", "kee", "keeps", "keep.old", ".hidden", "-x", "[a]-^", "[a]-^b\\c", "other", "ke/in", "ke/in er2", "zö", "k\nl"):
        folder(nas / n)
    for i in range(6000):
        (nas / f"IMG_2024-01-01_a-photo-with-quite-a-long-name-as-phones-and-cameras-give-them-{'x' * 250}"[:240 - 6].__add__(f"{i:06}")).touch()
    run = Shares(tmp_path, plan_of(uri=str(tmp_path / "repo"), paths=[str(a), *map(str, keep)]), (nas, "nfs4"))
    run.env["LC_ALL"] = locale
    run_ok(run)
    assert sorted(run.files()) == sorted([str(a / "f"), *(str(k / "f") for k in keep)])
    assert "IMG_" not in run.restic("ls", "latest")


def test_one_folder_away_whose_name_is_part_of_anothers(tmp_path):
    """It was looked for in all the names as one text: found there, the whole plan was refused."""
    a = folder(tmp_path / "x")
    b = folder(tmp_path / "y " / str(a).strip("/") / "z")
    b = b.rename(b.with_name(b.parent.name + " z"))
    plan = plan_of(uri=str(tmp_path / "repo"), paths=[str(a), str(b)], real_paths=True)
    run = Shares(tmp_path, plan, root=False)
    run_ok(run)
    shutil.rmtree(a)
    out = run_ok(run)
    assert "not there, so skipped" in out and HELD in out and run.files() == [str(b / "f")], out[-1500:]


@pytest.mark.parametrize("ex", ["cache/*", "*/cache/**", "CT/i/cache/*", "CT/i/c*", "**/cache"])
def test_a_folder_whose_files_are_all_excluded_is_never_missed(tmp_path, ex):
    """Emptying a cache that the plan leaves out anyway held the old snapshots for ever."""
    ct, a, c = tmp_path / "ct", folder(tmp_path / "a"), folder(tmp_path / "c")
    (a / "cache").mkdir()
    run = Shares(tmp_path, plan_of(uri=str(tmp_path / "repo"), paths=[str(ct / "i")], excludes=[ex.replace("CT", str(ct))], maps=[
        {"host": str(a), "snap": str(ct / "i")}, {"host": str(c), "snap": str(ct / "i/cache")}]))
    run_ok(run)
    (c / "f").unlink()
    assert HELD not in run_ok(run) and run.files() == [str(ct / "i/f")]


def test_what_an_exclude_means_for_a_mapped_folder():
    def out(e: str) -> bool:
        return BM.br_left_out("/i/pics", "/i", [e])
    assert all(map(out, ["pics", "/i/pics", "i/pics", "p*", "/i/*", "pics/**", "/**/pics", "/i"]))
    assert not any(map(out, ["/i/pics/*.jpg", "pics/sub", "*.tmp", "i", "/i/pics2", "/i/pics/a/*", "*/sub/*", "**/*.tmp"]))


def test_a_mapped_file_doesnt_stop_the_snapshot(tmp_path):
    """Docker maps single files too (./data/app.conf at /data/app.conf): it's in its folder's snapshot."""
    d, pool = tmp_path / "bin", folder(tmp_path / "pool")
    d.mkdir()
    (d / "zfs").write_text(f'#!/bin/bash\n[ "$1" = list ] && printf "pool\\t{pool}\\tyes\\n"\nexit 0\n')
    (d / "findmnt").write_text(f'#!/bin/bash\ncase "$*" in -rn*) echo "{pool} zfs" ;; *FSTYPE*) echo zfs ;; *TARGET*) echo {pool} ;; *) echo pool ;; esac\n')
    for x in ("zfs", "findmnt"):
        (d / x).chmod(0o755)
    r = subprocess.run(["bash", "-c", BM.SNAPVIEW_BASH + '\n_bm_view_start t "$@"; echo "$? $BM_VIEW_WHY"; cat "$BM_VIEW_LIST"; '
                        'rm -f "$BM_VIEW_LIST"; rmdir "$BM_VIEW_STAGE"', "x", str(pool), str(pool / "f")],
                       env={**os.environ, "PATH": f"{d}:{os.environ['PATH']}", "TMPDIR": str(tmp_path)}, capture_output=True, text=True, timeout=60)
    assert r.stdout.splitlines()[0].strip() == "0" and f"{pool}/f" not in r.stdout, r.stdout + r.stderr
