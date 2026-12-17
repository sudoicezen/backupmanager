"""Round 9: a Backrest plan's folder that is a link is backed up as the place it leads to. The restore script finds it there on a computer
where the link isn't, puts the files where it led and makes the link again. Real snapshots, made by the plans' own scripts."""
import json
import os
import shutil
import socket
import subprocess

import pytest
from conftest import load_bm
from test_round8_backrest_root import Run, folder, plan_of
from test_round8_restore_kit import KIT, _Computer, _helper, _needs

BM = load_bm()


def _restic_here(tmp):
    """A restic that never gets the real / as its target: what's asked to go there goes through a folder of the test's own."""
    f = tmp / "sbin/restic"
    f.parent.mkdir(exist_ok=True)
    f.write_text(f"""#!/bin/bash
A=("$@"); S=0
for i in "${{!A[@]}}"; do [ "${{A[$i]}}" = --target ] && [ "${{A[$((i+1))]}}" = / ] && {{ A[$((i+1))]={tmp}/as-root; S=1; }}; done
{shutil.which('restic')} "${{A[@]}}"; R=$?
[ $S = 1 ] && {{ cp -a --no-clobber {tmp}/as-root{tmp}/. {tmp}/; rm -rf {tmp}/as-root; }}
exit $R
""")
    f.chmod(0o755)


def _secrets(tmp, *plans):
    d = tmp / "sys/backrest"
    d.mkdir(parents=True, exist_ok=True)
    for p in plans:
        (d / f"{p['name']}.pass").write_text("pw\n")
    return str(d)


def _kit(tmp, plan, **more):
    """The script's helper, for this plan, with root's password files in the test's folder."""
    D = _helper(tmp, {"backrest_jobs": [plan]}, **more)
    d = tmp / "w/d.py"
    d.write_text(d.read_text().replace("/etc/backupmanager/backrest", _secrets(tmp, *BM.br_dests(plan))))
    _restic_here(tmp)
    return D


def _snap(tmp, plan, *paths, when="2026-12-01 10:00:00"):
    """A snapshot as an earlier run of the plan made it."""
    env = {**os.environ, "HOME": str(tmp / "h"), "RESTIC_PASSWORD": "pw", "RESTIC_REPOSITORY": plan["uri"], "RESTIC_CACHE_DIR": str(tmp / "cache")}
    if not (BM.Path(plan["uri"]) / "config").exists():
        subprocess.run(["restic", "init"], env=env, check=True, capture_output=True)
    tags = [x for t in plan["tags"] for x in ("--tag", t)]
    subprocess.run(["restic", "backup", "--host", plan["host"], *tags, "--time", when, *map(str, paths)], env=env, check=True, capture_output=True)


def _linked(tmp):
    disk = folder(tmp / "disk/photos", "photo")
    folder(disk / "sub", "deep")
    link = tmp / "srv/photos"
    link.parent.mkdir()
    link.symlink_to(disk)
    return disk, link


# ---------- the plans' own scripts, then the new computer ----------
@pytest.mark.parametrize("second", [False, True])
@pytest.mark.parametrize("how", ["native", "real", "real-part", "container"])
def test_a_linked_folder_comes_back_where_it_led(tmp_path, how, second):
    disk, link = _linked(tmp_path)
    ct = tmp_path / "ct"
    more = {"native": {"paths": [str(link)], "maps": []},
            "real": {"paths": [str(ct / "p")], "maps": [{"host": str(link), "snap": str(ct / "p")}], "real_paths": True},
            "real-part": {"paths": [str(ct)], "maps": [{"host": str(link), "snap": str(ct / "p")}], "real_paths": True},
            "container": {"paths": [str(ct / "p")], "maps": [{"host": str(link), "snap": str(ct / "p")}]}}[how]
    plan = plan_of(uri=str(tmp_path / "repo"), **more)
    run = Run(tmp_path, plan, root="real" not in how)
    rc, out = run()
    assert rc == 0 and "only the link" not in out, out[-2000:]
    if second:        # (merged: the first destination's copy is older, and it calls the folder otherwise)
        x = tmp_path / "x"
        plan = {**plan_of(name="first", uri=str(tmp_path / "repo1"), paths=[str(x)], maps=[{"host": str(link), "snap": str(x)}]), "merged_plans": [plan]}
        folder(x, "old")
        _snap(tmp_path, plan, x)
    BM.br_note_links(plan)
    plan = json.loads(json.dumps(plan))                      # (as it's in the config backup)
    D = _kit(tmp_path, plan)
    key = f"backrest:{plan['name']}"
    assert D("check", key)[0] == "ok"
    link.unlink()
    (disk / "f").write_text("mine, newer")
    shutil.rmtree(disk / "sub")
    out = D("check", key)
    assert out[0] == "part" and str(disk) in out[1] and any(str(link) in x for x in out), out
    out = D("bring", key)
    assert (disk / "sub/f").read_text() == "deep" and (disk / "f").read_text() == "mine, newer", out
    assert link.is_symlink() and os.path.realpath(link) == str(disk) and any("made the link again" in x for x in out), out
    assert D("check", key)[0] == "ok"
    # gone as a whole, and its parent folder too
    shutil.rmtree(disk)
    shutil.rmtree(link.parent)
    assert D("check", key)[0] == "empty"
    D("bring", key)
    assert (link / "sub/f").read_text() == "deep" and (link / "f").read_text() == "photo" and link.is_symlink()


def test_older_snapshots_from_before_it_was_a_link(tmp_path):
    """The newest ones hold only the link: they were "the newest copy", and the old link alone came back."""
    _needs("restic")
    disk, link = _linked(tmp_path)
    plan = plan_of(uri=str(tmp_path / "repo"), paths=[str(link)])
    link.unlink()
    folder(link, "from before")
    _snap(tmp_path, plan, link)
    shutil.rmtree(link)
    link.symlink_to(disk)
    _snap(tmp_path, plan, link, when="2026-12-02 10:00:00")          # (an older version's run)
    BM.br_note_links(plan)
    D = _kit(tmp_path, plan)
    link.unlink()
    shutil.rmtree(disk)
    out = D("check", "backrest:p")
    assert out[0] == "empty" and "1 file(s)" in out[1] and any("newer backups hold nothing" in x for x in out), out
    D("bring", "backrest:p")
    assert (disk / "f").read_text() == "from before" and link.is_symlink() and os.path.realpath(link) == str(disk)
    # and a newer one that holds the place itself wins
    (disk / "f").write_text("now")
    _snap(tmp_path, plan, disk, when="2026-12-03 10:00:00")
    shutil.rmtree(disk)
    assert D("check", "backrest:p")[0] == "empty"
    D("bring", "backrest:p")
    assert (disk / "f").read_text() == "now"


def test_its_disk_isnt_connected(tmp_path, monkeypatch):
    disk, link = _linked(tmp_path)
    plan = plan_of(uri=str(tmp_path / "repo"), paths=[str(link)])
    _needs("restic")
    _snap(tmp_path, plan, disk)
    monkeypatch.setattr(BM, "_mount_of", lambda p: ("/dev/x", str(tmp_path / "disk"), "ext4"))
    BM.br_note_links(plan)
    monkeypatch.undo()
    was = json.loads(json.dumps(plan["links_seen"]))
    assert was[str(link)] == {"real": str(disk), "mount": str(tmp_path / "disk"), "links": [[str(link), str(disk)]], "name": str(disk)}
    link.unlink()
    shutil.rmtree(disk)                                              # (the bare mount point is left)
    D = _kit(tmp_path, plan)
    out = D("check", "backrest:p")
    assert out[0] == "away" and "isn't connected" in out[1] and str(tmp_path / "disk") in out[1], out
    D("bring", "backrest:p")
    assert os.listdir(tmp_path / "disk") == [] and not os.path.lexists(link)
    # its script is written again while the disk is away: what was noted holds
    link.symlink_to(disk)
    BM.br_note_links(plan)
    assert plan["links_seen"] == was


def test_settings_without_the_note_say_what_to_look_for(tmp_path):
    _needs("restic")
    disk, link = _linked(tmp_path)
    plan = plan_of(uri=str(tmp_path / "repo"), paths=[str(link)])
    _snap(tmp_path, plan, disk)
    link.unlink()
    shutil.rmtree(disk)
    D = _kit(tmp_path, plan)
    out = D("check", "backrest:p")
    assert out[0] == "nocopy" and str(disk) in out[1] and f"ln -s {disk} {link}" in out[1], out
    link.symlink_to(disk)                                            # (as it says)
    assert D("check", "backrest:p")[0] == "empty"
    D("bring", "backrest:p")
    assert (disk / "sub/f").read_text() == "deep" and link.is_symlink()
    # only the link was ever saved
    plan = plan_of(uri=str(tmp_path / "repo2"), paths=[str(link)])
    _snap(tmp_path, plan, link)
    link.unlink()
    out = _kit(tmp_path, plan)("check", "backrest:p")
    assert out[0] == "nocopy" and "only the link itself" in out[1], out


def test_a_plan_switched_to_real_paths_goes_by_them(tmp_path):
    """It was looked up, and would have been put back, under the container's paths. Settings without any note."""
    _needs("restic")
    a, b, ct = folder(tmp_path / "a", "a"), folder(tmp_path / "b", "b"), "/userdata"
    plan = plan_of(uri=str(tmp_path / "repo"), paths=[ct], maps=[{"host": str(a), "snap": ct}, {"host": str(b), "snap": f"{ct}/pics"},
                   {"host": str(tmp_path / "c"), "snap": f"{ct}/cache"}], excludes=["cache"], real_paths=True)
    _snap(tmp_path, plan, a, b)
    D = _kit(tmp_path, plan)
    out = D("check", "backrest:p")
    assert out[0] == "ok" and [x for x in out[1:] if x.startswith("whole")] == [f"whole: {a}", f"whole: {b}"], out
    shutil.rmtree(b)
    assert D("check", "backrest:p")[0] == "empty"
    D("bring", "backrest:p")
    assert (b / "f").read_text() == "b"


def test_a_disk_mounted_inside_goes_to_its_own_place(tmp_path):
    """Container paths /ct and /ct/in/pics, from two disks: pics' files were "missing" in the first one's folder too, and were put there."""
    _needs("restic")
    ct, a, b = tmp_path / "ct", tmp_path / "a", tmp_path / "b"
    folder(ct, "a")
    folder(ct / "in", "in")
    folder(ct / "in/pics", "pic")
    plan = plan_of(uri=str(tmp_path / "repo"), paths=[str(ct)], maps=[{"host": str(a), "snap": str(ct)}, {"host": str(b), "snap": str(ct / "in/pics")}])
    _snap(tmp_path, plan, ct)
    for how in ("bring", "whole"):
        D = _kit(tmp_path, plan)
        assert D("check", "backrest:p")[0] == "empty"
        D(how, "backrest:p")
        assert (a / "f").read_text() == "a" and (a / "in/f").read_text() == "in" and (b / "f").read_text() == "pic"
        assert os.listdir(a / "in/pics") == []                       # (what the plan's script mounts the other one on: without it every run failed)
        assert D("check", "backrest:p")[0] == "ok"
        shutil.rmtree(a)
        shutil.rmtree(b)


def test_links_into_a_home_under_another_user_name(tmp_path):
    """A plan's link that led into the old home folder, and a path of the plan in it: looked up as they were, put in the new one."""
    _needs("restic")
    old, new = tmp_path / "oldhome", tmp_path / "home"
    pics, docs, link = folder(old / "pics", "pic"), folder(old / "docs", "doc"), tmp_path / "srv"
    link.symlink_to(pics)
    plan = plan_of(uri=str(tmp_path / "repo"), paths=[str(link), str(docs)])
    _snap(tmp_path, plan, pics, docs)
    BM.br_note_links(plan)
    shutil.rmtree(old)
    link.unlink()
    plan = json.loads(json.dumps(plan).replace(str(old), str(new)))      # (what the script does to the settings)
    D = _kit(tmp_path, plan)
    man = tmp_path / "w/x/manifest.json"
    man.write_text(json.dumps({**json.loads(man.read_text()), "home": str(old)}))
    assert D("check", "backrest:p")[0] == "empty"
    D("bring", "backrest:p")
    assert (new / "pics/f").read_text() == "pic" and (new / "docs/f").read_text() == "doc" and os.path.realpath(link) == str(new / "pics")
    assert not old.exists() and D("check", "backrest:p")[0] == "ok"


def test_a_link_higher_up_that_leads_elsewhere_here(tmp_path):
    """/srv -> /disk on the old computer, a folder /srv on the new one: the job was turned on, and backed up what's in that one."""
    _needs("restic")
    disk, up = folder(tmp_path / "disk/photos", "photo"), tmp_path / "srv"
    up.symlink_to(tmp_path / "disk")
    plan = plan_of(uri=str(tmp_path / "repo"), paths=[str(up / "photos")])
    _snap(tmp_path, plan, up / "photos")
    BM.br_note_links(plan)
    up.unlink()
    folder(up / "photos", "another")
    D = _kit(tmp_path, plan)
    out = D("check", "backrest:p")
    assert out[0] == "elsewhere" and any(str(up) in x and "left as it is" in x for x in out), out
    (disk / "f").unlink()
    assert D("check", "backrest:p")[0] == "empty"                    # (its files come back first)
    D("bring", "backrest:p")
    assert D("check", "backrest:p")[0] == "elsewhere" and (disk / "f").read_text() == "photo" and (up / "photos/f").read_text() == "another"


@pytest.mark.parametrize("real", [False, True])
def test_without_the_note_an_old_copy_never_passes_for_the_newest(tmp_path, real):
    """Older snapshots hold the folder under its old name, the newest ones the place the link led to: a copy of years ago came back, "whole"."""
    _needs("restic")
    disk, link = _linked(tmp_path)
    ct = folder(tmp_path / "ct", "years ago")
    plan = plan_of(uri=str(tmp_path / "repo"), **({"paths": [str(ct)], "maps": [{"host": str(link), "snap": str(ct)}], "real_paths": True} if real else {"paths": [str(link)]}))
    if real:
        _snap(tmp_path, plan, ct, when="2020-12-01 10:00:00")
    else:
        link.unlink()
        _snap(tmp_path, plan, folder(link, "years ago"), when="2020-12-01 10:00:00")
        shutil.rmtree(link)
    _snap(tmp_path, plan, disk)
    link.unlink(missing_ok=True)
    shutil.rmtree(disk)
    D = _kit(tmp_path, plan)
    out = D("check", "backrest:p")
    assert out[0] == "unsure" and str(disk) in out[1] and f"ln -s {disk} {link}" in out[1], out
    link.symlink_to(disk)
    D("check", "backrest:p")
    D("bring", "backrest:p")
    assert (disk / "f").read_text() == "photo" and D("check", "backrest:p")[0] == "ok"


@pytest.mark.parametrize("now", ["link", "folder"])
def test_the_link_was_changed_and_no_backup_made_since(tmp_path, now):
    """The snapshots hold the place it led to before: the settings say so, and it goes where the plan reads now."""
    _needs("restic")
    disk, link = _linked(tmp_path)
    plan = plan_of(uri=str(tmp_path / "repo"), paths=[str(link)])
    _snap(tmp_path, plan, disk)
    BM.br_note_links(plan)
    link.unlink()
    BM.br_note_links(plan)                                           # (gone right now: what was seen holds)
    assert plan["links_seen"][str(link)]["real"] == str(disk)
    if now == "link":
        (tmp_path / "disk2").mkdir()
        link.symlink_to(tmp_path / "disk2")
    else:
        link.mkdir()
    to = tmp_path / "disk2" if now == "link" else link
    for _ in range(2):
        BM.br_note_links(plan)
        assert plan["links_seen"][str(link)]["real"] == str(to) and plan["links_seen"][str(link)]["was"] == [str(disk)], plan
    shutil.rmtree(disk)
    link.unlink() if now == "link" else link.rmdir()
    D = _kit(tmp_path, plan)
    assert D("check", "backrest:p")[0] == "empty"
    D("bring", "backrest:p")
    assert (to / "sub/f").read_text() == "deep" and link.is_symlink() == (now == "link") and not disk.exists() and D("check", "backrest:p")[0] == "ok"


def test_a_folder_mounted_from_the_same_disk_is_connected(tmp_path):
    """A bind mount of a folder of the same disk: "isn't connected", for ever."""
    _needs("restic")
    if not shutil.which("unshare") or subprocess.run(["unshare", "-rm", "true"], capture_output=True).returncode:
        pytest.skip("no private mounts here")
    disk, link = _linked(tmp_path)
    mnt = tmp_path / "disk"
    plan = plan_of(uri=str(tmp_path / "repo"), paths=[str(link)])
    _snap(tmp_path, plan, disk)
    plan["links_seen"] = {str(link): {"real": str(disk), "mount": str(mnt), "links": [[str(link), str(disk)]], "name": str(disk)}}
    D = _kit(tmp_path, plan)
    assert D("check", "backrest:p")[0] == "away"
    assert D("check", "backrest:p", pre=["unshare", "-rm", "bash", "-c", f'mount --bind "{mnt}" "{mnt}" && exec "$@"', "x"])[0] == "ok"


# ---------- every other engine ----------
def test_tar_with_two_folders_the_second_one_a_link_later(tmp_path):
    """Only the first folder's link was seen: the newest archive, with nothing but the second one's link in it, was "its copy"."""
    _needs("tar")
    a, b, repo = folder(tmp_path / "a", "a"), folder(tmp_path / "b", "b"), tmp_path / "repo"
    repo.mkdir()
    for day in (1, 2):
        subprocess.run(["tar", "-czf", repo / f"j-2026-12-0{day}_01-00-00.tar.gz", "-C", "/", str(a)[1:], str(b)[1:]], check=True)
        if day == 1:
            b.rename(tmp_path / "moved")
            b.symlink_to(tmp_path / "moved")
    b.unlink()
    (tmp_path / "pw").write_text("pw\n")
    D = _helper(tmp_path, {"backup_jobs": [{"name": "j", "engine": "tar", "repo": str(repo), "sources": [str(a), str(b)], "password_file": str(tmp_path / "pw")}]})
    assert D("check", "tar:j")[0] == "empty"
    D("bring", "tar:j")
    assert (b / "f").read_text() == "b" and not b.is_symlink()


@pytest.mark.parametrize("engine", ["restic", "borg", "tar"])
def test_the_other_engines_jobs(tmp_path, engine):
    """Their jobs are saved with what a link leads to: found there, also in another user name's home. And a folder that became a link later:
    the newest backup holds only the link, an older one the files."""
    _needs(engine)
    old, new = tmp_path / "oldhome", tmp_path / "home"
    docs, link, repo = folder(old / "data/docs", "doc"), tmp_path / "Documents", tmp_path / "repo"
    link.symlink_to(docs)
    src, _ex, _n = BM.resolve_link_sources([str(link)], "", engine)
    assert src == [str(docs)]
    env = {**os.environ, "HOME": str(tmp_path / "h"), "RESTIC_PASSWORD": "pw", "BORG_PASSPHRASE": "pw"}
    run = lambda *a: subprocess.run([str(x) for x in a], env=env, check=True, capture_output=True)        # noqa: E731

    def backup(day):
        if engine == "restic":
            run("restic", "-r", repo, "backup", "--tag", "j", "--host", "pc", "--time", f"2026-12-0{day} 01:00:00", docs)
        elif engine == "borg":
            run("borg", "create", "--timestamp", f"2026-12-0{day}T01:00:00", f"{repo}::j-2026-12-0{day}T01:00:00", docs)
        else:
            run("tar", "-czf", repo / f"j-2026-12-0{day}_01-00-00.tar.gz", "-C", docs.parent, docs.name)
    run("restic", "-r", repo, "init") if engine == "restic" else run("borg", "init", "-e", "repokey", repo) if engine == "borg" else repo.mkdir()
    backup(1)
    docs.rename(tmp_path / "moved")
    docs.symlink_to(tmp_path / "moved")
    backup(2)
    shutil.rmtree(old)
    (tmp_path / "pw").write_text("pw\n")
    job = {"name": "j", "engine": engine, "repo": str(repo), "sources": [src[0].replace(str(old), str(new))], "password_file": str(tmp_path / "pw")}
    D = _helper(tmp_path, {"restic_jobs" if engine == "restic" else "backup_jobs": [job]}, host=socket.gethostname() if engine == "borg" else "pc")
    man = tmp_path / "w/x/manifest.json"
    man.write_text(json.dumps({**json.loads(man.read_text()), "home": str(old)}))
    out = D("check", f"{engine}:j")
    assert out[0] == "empty" and any("newer backups hold nothing" in x for x in out), out
    D("bring", f"{engine}:j")
    assert (new / "data/docs/f").read_text() == "doc" and not (new / "data/docs").is_symlink() and not old.exists()


# ---------- the whole script ----------
def test_the_whole_script_says_what_it_did(tmp_path):
    _needs("restic")
    disk, link = _linked(tmp_path)
    plan = plan_of(uri=str(tmp_path / "repo"), paths=[str(link)], schedule="")
    _snap(tmp_path, plan, disk)
    BM.br_note_links(plan)
    link.unlink()
    shutil.rmtree(disk)
    c = _Computer(tmp_path, {"backrest_jobs": [plan]})
    c.kit.write_text(KIT.replace("/etc/fstab", str(c.fstab)).replace("/etc/backupmanager/backrest", _secrets(tmp_path, plan)))
    _restic_here(tmp_path)
    c.env["PATH"] = f"{tmp_path}/sbin:{c.env['PATH']}"
    r = c.run("--yes")
    assert "1 job(s) are PAUSED" in r.stdout and not os.path.lexists(link) and not disk.exists(), r.stdout[-3000:]
    r = c.run("--yes", "--data")
    assert f"made the link again: {link} -> {disk}" in r.stdout and "1 of 1 job(s)" in r.stdout, r.stdout[-3000:] + r.stderr
    assert (link / "sub/f").read_text() == "deep"
    # everything there, but the link: made when the job is turned on. One that leads elsewhere is yours
    link.unlink()
    assert "made the link again" in c.run("--yes").stdout and link.is_symlink()
    link.unlink()
    folder(link, "another")
    r = c.run("--yes")
    assert "left as it is" in r.stdout and (link / "f").read_text() == "another" and not link.is_symlink(), r.stdout[-3000:]
    # (the job would read that one, and call it a backup: paused, with what to do. The files behind the link come back all the same)
    assert "1 job(s) are PAUSED" in r.stdout and "left as it is" in r.stdout.split("PAUSED")[1], r.stdout[-3000:]
    (disk / "f").unlink()
    r = c.run("--yes", "--data")
    assert (disk / "f").read_text() == "photo" and "left as it is" in r.stdout.split("PAUSED")[1], r.stdout[-3000:]
    link.rename(tmp_path / "srv/photos.other")
    assert "1 of 1 job(s)" in c.run("--yes").stdout and link.is_symlink()


# ---------- the app's note ----------
def test_the_note_is_written_with_the_plans_script(tmp_path, monkeypatch):
    disk, link = _linked(tmp_path)
    up = tmp_path / "up"                                             # (a link higher up, then one to a link)
    up.symlink_to(tmp_path / "srv")
    plan = plan_of(paths=[str(tmp_path / "disk/"), str(up / "photos") + "/"], links_seen={"/old": {"real": "/x"}})
    plan["merged_plans"] = [plan_of(name="q", paths=["/x"], maps=[{"host": str(link), "snap": "/x"}]), plan_of(name="r", paths=[str(disk)])]
    monkeypatch.setattr(BM, "_sudo_install_file", lambda *a, **k: (True, ""))
    monkeypatch.setattr(BM, "_sudo_install_bytes", lambda *a, **k: (True, ""))
    before = BM.br_script(plan)
    BM._install_br_job(plan, None)
    p, q = plan["links_seen"], plan["merged_plans"][0]["links_seen"]
    assert list(p) == [str(up / "photos")] and p[str(up / "photos")]["links"] == [[str(up), str(tmp_path / "srv")], [str(link), str(disk)]], p
    assert p[str(up / "photos")]["real"] == str(disk) and list(q) == [str(link)] and q[str(link)]["real"] == str(disk), (p, q)
    assert "links_seen" not in plan["merged_plans"][1]
    assert BM.br_script(plan) == before                              # (it's only for the restore script)
    assert BM.state_changes({"backrest_jobs": [{k: v for k, v in plan.items() if k != "links_seen"}]}, {"backrest_jobs": [plan]}) == []
