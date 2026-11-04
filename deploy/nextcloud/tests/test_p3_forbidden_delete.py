"""P3: a delete that the back-end refuses (403) must not leave a stale trash entry
that hides the file. Part 30-forbidden-delete, tracker #28 and #119.

The trash bin is active for the external storage (files_trashbin `types` contains `dav`),
so a DELETE through Nextcloud first moves the file into the trash and then deletes the
original; if that fails with a 403, Nextcloud has to undo everything.
"""

import re

import pytest

PW = "Forbid-pw-2026-xyz"
MOUNT = "Sealed"
ISSUE = "#28/#119: a refused delete leaves a stale trash entry that masks the file"


def _hrefs(response):
    return [
        h.rstrip("/").rsplit("/", 1)[-1]
        for h in re.findall(r"<d:href>([^<]*)</d:href>", response.text)
    ]


def listing(nc, user, path):
    r = nc.dav(user, PW, "PROPFIND", path, headers={"Depth": "1"})
    assert r.status == 207, (path, r.status, r.text[:300])
    return _hrefs(r)[1:]  # the first entry is the collection itself


def names(nc, user, sub=""):
    return [n for n in listing(nc, user, f"/files/{user}/{MOUNT}/{sub}")]


def trash(nc, user):
    r = nc.dav(user, PW, "PROPFIND", f"/trashbin/{user}/trash", headers={"Depth": "1"})
    assert r.status == 207, (r.status, r.text[:300])
    return _hrefs(r)[1:]


def trash_rows(nc, user):
    return nc.sql(f"select id, location from oc_files_trash where \"user\" = '{user}'")


def filecache_paths(nc, user):
    """Paths below the user's files_trashbin and the mount's storage, from oc_filecache."""
    return [
        row[0]
        for row in nc.sql(
            "select fc.path from oc_filecache fc join oc_storages s on s.numeric_id = fc.storage "
            f"where s.id = 'home::{user}' and fc.path like 'files_trashbin/files/%'"
        )
    ]


@pytest.fixture
def user(nc, request):
    name = "forbid_" + request.node.name.split("[")[0].replace("test_", "")[:20]
    nc.create_user(name, PW)
    nc.add_storage("/" + MOUNT)
    return name


def refused_delete(nc, stub, user, path, kind):
    """Seed is done by the caller; returns the DELETE response of Nextcloud."""
    # Warm Nextcloud's view of the storage (as the web UI or the sync client would).
    before = names(nc, user)
    assert before, "the storage listing is empty"
    mark = stub.mark()
    mark_log = nc.log_mark()
    r = nc.dav(user, PW, "DELETE", f"/files/{user}/{MOUNT}{path}")
    seen = [(q["method"], q["path"]) for q in stub.requests(mark)]
    print("DELETE", path, "->", r.status, r.text[:300])
    print("stub saw:", seen)
    for entry in nc.log_since(mark_log):
        print(
            "log:",
            entry.get("level"),
            entry.get("app"),
            str(entry.get("message"))[:200],
        )
    return r


def assert_untouched(nc, stub, user, name, content=None):
    """The file is still there for Nextcloud and for the back-end, and nothing in the trash."""
    # the listing, directly and after Nextcloud has re-read the storage from the back-end
    assert name in names(nc, user), f"{ISSUE}: {name} vanished from the listing"
    nc.occ("files:scan", "--path", f"/{user}/files/{MOUNT}", "--shallow", check=False)
    assert name in names(nc, user), (
        f"{ISSUE}: {name} vanished from the listing after a rescan"
    )
    assert "/" + name in stub.tree(), f"the back-end lost {name}"
    problems = []
    t = trash(nc, user)
    if t:
        problems.append(f"the trash bin holds {t}")
    rows = trash_rows(nc, user)
    if rows:
        problems.append(f"oc_files_trash has {rows}")
    stale = filecache_paths(nc, user)
    if stale:
        problems.append(f"stale cache entries in the trash: {stale}")
    assert not problems, f"{ISSUE}: although the delete was refused, " + "; ".join(
        problems
    )
    if content is not None:
        r = nc.dav(user, PW, "GET", f"/files/{user}/{MOUNT}/{name}")
        assert (r.status, r.body) == (200, content), (
            f"{ISSUE}: content of {name}: {r.status} {r.body[:80]!r}"
        )


# no part marker: a control that has to pass on every variant
def test_trashbin_is_active_for_webdav(nc):
    assert (
        nc.occ("config:app:get", "files_trashbin", "types").stdout.strip()
        == "filesystem,dav"
    )


@pytest.mark.part("forbidden-delete")
def test_refused_file_delete_leaves_file_and_no_trash_entry(nc, stub, user):
    stub.seed({"/locked.txt": "sealed content", "/other.txt": "other"})
    stub.rule(method="DELETE", path="/locked.txt", status=403)
    r = refused_delete(nc, stub, user, "/locked.txt", "file")
    assert r.status >= 400, (
        f"{ISSUE}: DELETE answered {r.status}, the request succeeded silently"
    )
    assert_untouched(nc, stub, user, "locked.txt", b"sealed content")
    # the other file is not affected
    assert "other.txt" in names(nc, user)


@pytest.mark.part("forbidden-delete")
def test_refused_folder_delete_leaves_folder_and_no_trash_entry(nc, stub, user):
    stub.seed({"/sealed/": None, "/sealed/inner.txt": "inner", "/other.txt": "other"})
    stub.rule(method="DELETE", path="/sealed", status=403)
    stub.rule(method="DELETE", path="/sealed/*", status=403)
    r = refused_delete(nc, stub, user, "/sealed", "folder")
    assert r.status >= 400, (
        f"{ISSUE}: DELETE answered {r.status}, the request succeeded silently"
    )
    assert "sealed" in names(nc, user), f"{ISSUE}: folder vanished from the listing"
    assert "inner.txt" in names(nc, user, "sealed/"), (
        f"{ISSUE}: folder content vanished"
    )
    assert "/sealed/inner.txt" in stub.tree()
    assert trash(nc, user) == [], f"{ISSUE}: the trash bin holds the folder"
    assert trash_rows(nc, user) == [], f"{ISSUE}: oc_files_trash has a row"
    assert filecache_paths(nc, user) == [], f"{ISSUE}: stale cache entries in the trash"


@pytest.mark.part("forbidden-delete")
def test_move_to_home_with_refused_delete_leaves_no_copy(nc, stub, user):
    """Common::moveFromStorage: copy to the home succeeds, delete of the source is refused."""
    stub.seed({"/locked.txt": "sealed content"})
    stub.rule(method="DELETE", path="/locked.txt", status=403)
    names(nc, user)
    mark = stub.mark()
    r = nc.dav(
        user,
        PW,
        "MOVE",
        f"/files/{user}/{MOUNT}/locked.txt",
        headers={
            "Destination": f"http://localhost/remote.php/dav/files/{user}/moved.txt"
        },
    )
    print("MOVE ->", r.status, r.text[:300])
    print("stub saw:", [(q["method"], q["path"]) for q in stub.requests(mark)])
    ondisk = nc.compose(
        "exec", "-T", "nextcloud", "sh", "-c", f"ls -A /var/www/html/data/{user}/files"
    ).stdout.splitlines()
    print("on disk in the home:", ondisk)
    assert r.status >= 400, (
        f"{ISSUE}: MOVE answered {r.status} although the delete of the source was refused"
    )
    assert "moved.txt" not in ondisk, (
        f"a copy is left behind in the home folder on disk: {ondisk}"
    )
    # what is on disk shows up as soon as Nextcloud rescans the home folder
    nc.occ("files:scan", "--path", f"/{user}/files", "--shallow", check=False)
    home = [n for n in listing(nc, user, f"/files/{user}/")]
    assert "moved.txt" not in home, f"a copy is left behind in the home folder: {home}"
    assert "locked.txt" in names(nc, user), "the source vanished from the listing"
    assert "/locked.txt" in stub.tree()
    data = nc.dav(user, PW, "GET", f"/files/{user}/{MOUNT}/locked.txt")
    assert (data.status, data.body) == (200, b"sealed content")


# no part marker: a control that has to pass on every variant
def test_allowed_delete_still_works_and_goes_to_the_trash(nc, stub, user):
    stub.seed({"/free.txt": "free", "/locked.txt": "sealed"})
    stub.rule(method="DELETE", path="/locked.txt", status=403)
    names(nc, user)
    r = nc.dav(user, PW, "DELETE", f"/files/{user}/{MOUNT}/free.txt")
    assert r.status in (200, 204), (r.status, r.text[:300])
    assert "free.txt" not in names(nc, user)
    assert "/free.txt" not in stub.tree()
    assert [t for t in trash(nc, user) if t.startswith("free.txt")], (
        "not in the trash bin"
    )
    assert [r[0] for r in trash_rows(nc, user)] == ["free.txt"]
