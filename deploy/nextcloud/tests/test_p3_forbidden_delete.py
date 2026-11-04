"""P3: a delete (or a move) that the back-end refuses (403) must leave the user with
exactly what he had before. Part 30-forbidden-delete, tracker #28 and #119.

The trash bin is active for the external storage (files_trashbin `types` contains `dav`),
so a DELETE through Nextcloud first moves the file into the trash and then deletes the
original; if that fails with a 403, Nextcloud has to undo everything. A move from the
external storage into the home first copies and then deletes the source.

What the USER gets decides, in `check_unchanged`: the HTTP answer (403, not a 5xx), the
file in the listing (also after Nextcloud has re-read the storage), its content, the trash
bin as the user sees it over DAV, and that the file is still in the back-end. Database rows
and files on disk are not requirements: they are printed as evidence in the assertion
message. (Nextcloud 33 leaves a row in oc_files_trash that nothing shows to the user: see
the report of the second pass.)

Each test is also about a *situation* (the back-end refused a DELETE, a PUT, a MOVE). That
this really happened is checked right after the request, and if it did not happen the test
skips (inconclusive): without the refusal nothing else says anything about the patch part.
"""

import re

import pytest

PW = "Forbid-pw-2026-xyz"
MOUNT = "Sealed"
ISSUE = "#28/#119: a refused delete leaves a stale trash entry that masks the file"
ISSUE_MOVE = (
    "#28/#119: a refused move leaves a copy behind (and the source in a wrong state)"
)
LOCKED = "sealed content 8f3k-locked"
OTHER = "other content 2b7m-other"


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
    return listing(nc, user, f"/files/{user}/{MOUNT}/{sub}")


def home(nc, user):
    return listing(nc, user, f"/files/{user}/")


def trash(nc, user):
    r = nc.dav(user, PW, "PROPFIND", f"/trashbin/{user}/trash", headers={"Depth": "1"})
    assert r.status == 207, (r.status, r.text[:300])
    return _hrefs(r)[1:]


def rescan(nc, user, sub=""):
    nc.occ("files:scan", "--path", f"/{user}/files{sub}", "--shallow", check=False)


def evidence(nc, user):
    """Database rows and the home folder on disk, for the assertion message only."""
    try:
        rows = nc.sql(
            f"select id, location from oc_files_trash where \"user\" = '{user}'"
        )
        cached = [
            row[0]
            for row in nc.sql(
                "select fc.path from oc_filecache fc join oc_storages s "
                f"on s.numeric_id = fc.storage where s.id = 'home::{user}' "
                "and fc.path like 'files_trashbin/files/%'"
            )
        ]
        ondisk = nc.compose(
            "exec",
            "-T",
            "nextcloud",
            "sh",
            "-c",
            f"ls -A /var/www/html/data/{user}/files",
        ).stdout.splitlines()
        return f"[evidence: oc_files_trash {rows}, trash in oc_filecache {cached}, home on disk {ondisk}]"
    except Exception as e:  # diagnostics must never turn a verdict into a harness error
        return f"[evidence not available: {e!r}]"


@pytest.fixture
def user(nc, request):
    name = "forbid_" + request.node.name.split("[")[0].replace("test_", "")[:20]
    nc.create_user(name, PW)
    nc.add_storage("/" + MOUNT)
    return name


def require_refusal(stub, mark, method):
    """Skip (inconclusive) unless the back-end really answered 403 to `method`."""
    if not any(
        q["method"] == method and q["status"] == 403 for q in stub.requests(mark)
    ):
        pytest.skip(
            f"the back-end never refused a {method}: Nextcloud did not get into the "
            "situation this test is about, so it cannot tell whether the patch part matters"
        )


def delete_refused(nc, stub, user, path):
    """DELETE through Nextcloud; Nextcloud's view of the storage is warm, as in the web UI."""
    assert names(nc, user), "the storage listing is empty"
    mark = stub.mark()
    r = nc.dav(user, PW, "DELETE", f"/files/{user}/{MOUNT}{path}")
    require_refusal(stub, mark, "DELETE")
    return r


def check_unchanged(nc, stub, user, name, content, where=MOUNT, backend="/"):
    """What the user needs after a refused delete: the file is listed (also after
    Nextcloud has re-read the storage), has its content, is not in the trash bin, and is
    still in the back-end."""
    ev = evidence(nc, user)
    assert name in names(nc, user), f"{ISSUE}: {name} vanished from the listing {ev}"
    assert not [t for t in trash(nc, user) if t.startswith(name)], (
        f"{ISSUE}: the trash bin offers {name}, which was not deleted {trash(nc, user)} {ev}"
    )
    r = nc.dav(user, PW, "GET", f"/files/{user}/{MOUNT}/{name}")
    assert (r.status, r.body) == (200, content.encode()), (
        f"{ISSUE}: content of {name}: {r.status} {r.body[:80]!r} {ev}"
    )
    rescan(nc, user, f"/{MOUNT}")
    assert name in names(nc, user), (
        f"{ISSUE}: {name} vanished from the listing after Nextcloud re-read the storage {ev}"
    )
    assert f"{backend}{name}" in stub.tree(), f"the back-end lost {name}"


def other_still_deletable(nc, stub, user, name, content):
    """The refusal of one file does not affect the rest of the storage."""
    assert name in names(nc, user), f"{ISSUE}: {name} vanished from the listing"
    r = nc.dav(user, PW, "GET", f"/files/{user}/{MOUNT}/{name}")
    assert (r.status, r.body) == (200, content.encode()), (r.status, r.body[:80])
    r = nc.dav(user, PW, "DELETE", f"/files/{user}/{MOUNT}/{name}")
    assert r.status in (200, 204), f"{ISSUE}: deleting {name} answered {r.status}"
    assert name not in names(nc, user)
    assert f"/{name}" not in stub.tree()
    assert [t for t in trash(nc, user) if t.startswith(name)], (
        f"{name} not in the trash bin"
    )


# no part marker: a control that has to pass on every variant
def test_trashbin_is_active_for_webdav(nc):
    assert (
        nc.occ("config:app:get", "files_trashbin", "types").stdout.strip()
        == "filesystem,dav"
    )


@pytest.mark.part("forbidden-delete")
def test_refused_file_delete_leaves_the_file(nc, stub, user):
    stub.seed({"/locked.txt": LOCKED, "/other.txt": OTHER})
    stub.rule(method="DELETE", path="/locked.txt", status=403)
    r = delete_refused(nc, stub, user, "/locked.txt")
    assert r.status == 403, (
        f"{ISSUE}: DELETE answered {r.status} {r.text[:200]!r}, not 403 {evidence(nc, user)}"
    )
    check_unchanged(nc, stub, user, "locked.txt", LOCKED)


@pytest.mark.part("forbidden-delete")
def test_a_repeated_refused_delete_is_stable(nc, stub, user):
    stub.seed({"/locked.txt": LOCKED, "/other.txt": OTHER})
    stub.rule(method="DELETE", path="/locked.txt", status=403)
    for attempt in (1, 2, 3):
        r = delete_refused(nc, stub, user, "/locked.txt")
        assert r.status == 403, (
            f"{ISSUE}: DELETE number {attempt} answered {r.status} {r.text[:200]!r}, "
            f"not 403 {evidence(nc, user)}"
        )
        check_unchanged(nc, stub, user, "locked.txt", LOCKED)


@pytest.mark.part("forbidden-delete")
def test_other_files_stay_usable_after_a_refused_delete(nc, stub, user):
    stub.seed({"/locked.txt": LOCKED, "/other.txt": OTHER})
    stub.rule(method="DELETE", path="/locked.txt", status=403)
    delete_refused(nc, stub, user, "/locked.txt")
    other_still_deletable(nc, stub, user, "other.txt", OTHER)
    check_unchanged(nc, stub, user, "locked.txt", LOCKED)


@pytest.mark.part("forbidden-delete")
def test_refused_folder_delete_leaves_the_folder(nc, stub, user):
    inner = "inner content 5h2q-inner"
    stub.seed({"/sealed/": None, "/sealed/inner.txt": inner, "/other.txt": OTHER})
    stub.rule(method="DELETE", path="/sealed", status=403)
    stub.rule(method="DELETE", path="/sealed/*", status=403)
    r = delete_refused(nc, stub, user, "/sealed")
    ev = evidence(nc, user)
    assert r.status == 403, (
        f"{ISSUE}: DELETE answered {r.status} {r.text[:200]!r}, not 403 {ev}"
    )
    assert "sealed" in names(nc, user), (
        f"{ISSUE}: folder vanished from the listing {ev}"
    )
    assert "inner.txt" in names(nc, user, "sealed/"), (
        f"{ISSUE}: folder content vanished {ev}"
    )
    assert not [t for t in trash(nc, user) if t.startswith("sealed")], (
        f"{ISSUE}: the trash bin offers the folder {trash(nc, user)} {ev}"
    )
    g = nc.dav(user, PW, "GET", f"/files/{user}/{MOUNT}/sealed/inner.txt")
    assert (g.status, g.body) == (200, inner.encode()), (
        f"{ISSUE}: {g.status} {g.body[:80]!r} {ev}"
    )
    rescan(nc, user, f"/{MOUNT}")
    assert "sealed" in names(nc, user), f"{ISSUE}: folder vanished after a re-read {ev}"
    assert "inner.txt" in names(nc, user, "sealed/"), (
        f"{ISSUE}: folder content vanished after a re-read {ev}"
    )
    assert "/sealed/inner.txt" in stub.tree(), "the back-end lost the folder content"
    other_still_deletable(nc, stub, user, "other.txt", OTHER)


@pytest.mark.part("forbidden-delete")
def test_move_to_home_with_refused_delete_leaves_no_copy(nc, stub, user):
    """Common::moveFromStorage: copy to the home succeeds, delete of the source is refused.

    The requirement: the user was told 403, so after that the file exists once, at the
    source. The copy in the home is not in Nextcloud's cache, so a plain PROPFIND does not
    show it. It is a time bomb: the next scan of the home (`occ files:scan`, which is what
    an administrator runs after a restore or a migration, or any client that makes Nextcloud
    re-read the home) turns it into a second, visible file that takes the user's quota, and
    it makes the user's next move of that name collide. So the test asserts the listing and
    the quota after a scan of the home, and prints the copy on disk as evidence."""
    stub.seed({"/locked.txt": LOCKED})
    stub.rule(method="DELETE", path="/locked.txt", status=403)
    names(nc, user)
    used_before = quota_used(nc, user)
    mark = stub.mark()
    r = nc.dav(
        user,
        PW,
        "MOVE",
        f"/files/{user}/{MOUNT}/locked.txt",
        headers={
            "Destination": f"http://localhost:{nc.web_port}/remote.php/dav/files/{user}/moved.txt"
        },
    )
    require_refusal(stub, mark, "DELETE")
    ev = evidence(nc, user)
    assert r.status == 403, (
        f"{ISSUE_MOVE}: MOVE answered {r.status} {r.text[:200]!r}, not 403 {ev}"
    )
    assert "moved.txt" not in home(nc, user), f"{ISSUE_MOVE}: moved.txt is listed {ev}"
    assert "locked.txt" in names(nc, user), f"the source vanished from the listing {ev}"
    data = nc.dav(user, PW, "GET", f"/files/{user}/{MOUNT}/locked.txt")
    assert (data.status, data.body) == (200, LOCKED.encode()), (
        data.status,
        data.body[:80],
    )
    assert "/locked.txt" in stub.tree(), "the back-end lost the source"
    rescan(nc, user)
    assert "moved.txt" not in home(nc, user), (
        f"{ISSUE_MOVE}: after the next scan of the home a copy of the refused file is listed {ev}"
    )
    used_after = quota_used(nc, user)
    assert used_after == used_before, (
        f"{ISSUE_MOVE}: the copy takes quota after the next scan "
        f"({used_before} -> {used_after} bytes) {ev}"
    )


def quota_used(nc, user):
    r = nc.dav(
        user,
        PW,
        "PROPFIND",
        f"/files/{user}/",
        body=b'<?xml version="1.0"?><d:propfind xmlns:d="DAV:"><d:prop>'
        b"<d:quota-used-bytes/></d:prop></d:propfind>",
        headers={"Depth": "0"},
    )
    m = re.search(r"quota-used-bytes>(-?\d+)<", r.text)
    assert r.status == 207 and m, (r.status, r.text[:300])
    return int(m.group(1))


def put_home(nc, user, name, content):
    r = nc.dav(user, PW, "PUT", f"/files/{user}/{name}", body=content.encode())
    assert r.status in (201, 204), (name, r.status, r.text[:200])


# no part marker: Nextcloud 23 stock already copes (observed), so a control for every variant
def test_refused_put_when_moving_into_the_storage_keeps_the_source(nc, stub, user):
    stub.seed({"/other.txt": OTHER})
    stub.rule(method="PUT", path="/in.txt", status=403)
    put_home(nc, user, "in.txt", LOCKED)
    names(nc, user)
    mark = stub.mark()
    r = nc.dav(
        user,
        PW,
        "MOVE",
        f"/files/{user}/in.txt",
        headers={
            "Destination": f"http://localhost:{nc.web_port}/remote.php/dav/files/{user}/{MOUNT}/in.txt"
        },
    )
    require_refusal(stub, mark, "PUT")
    ev = evidence(nc, user)
    assert r.status == 403, (
        f"{ISSUE_MOVE}: MOVE answered {r.status} {r.text[:200]!r}, not 403 {ev}"
    )
    assert "in.txt" in home(nc, user), (
        f"{ISSUE_MOVE}: the source is gone from the home {ev}"
    )
    g = nc.dav(user, PW, "GET", f"/files/{user}/in.txt")
    assert (g.status, g.body) == (200, LOCKED.encode()), (
        f"{g.status} {g.body[:80]!r} {ev}"
    )
    assert "in.txt" not in names(nc, user), (
        f"{ISSUE_MOVE}: in.txt is listed in the storage {ev}"
    )
    assert "/in.txt" not in stub.tree()
    rescan(nc, user, f"/{MOUNT}")
    assert "in.txt" not in names(nc, user)
    assert "in.txt" in home(nc, user)


def refused_rename(nc, stub, user):
    stub.seed({"/locked.txt": LOCKED, "/other.txt": OTHER})
    stub.rule(method="MOVE", path="/locked.txt", status=403)
    names(nc, user)
    mark = stub.mark()
    r = nc.dav(
        user,
        PW,
        "MOVE",
        f"/files/{user}/{MOUNT}/locked.txt",
        headers={
            "Destination": f"http://localhost:{nc.web_port}/remote.php/dav/files/{user}/{MOUNT}/renamed.txt"
        },
    )
    require_refusal(stub, mark, "MOVE")
    return r


# no part marker: a control for every variant (a rename is not touched by the patch)
def test_refused_rename_within_the_storage_keeps_the_file(nc, stub, user):
    refused_rename(nc, stub, user)
    check_unchanged(nc, stub, user, "locked.txt", LOCKED)
    assert "renamed.txt" not in names(nc, user), (
        f"a refused rename is listed {evidence(nc, user)}"
    )
    assert "/renamed.txt" not in stub.tree()


@pytest.mark.part("forbidden-delete")
def test_refused_rename_is_answered_with_403(nc, stub, user):
    """Not fixed by the patch part (a rename in one storage does not go through
    Common::moveFromStorage): a refusal of the back-end reaches the client as a 500 with an
    exception page. See expectations/forbidden-delete.toml."""
    r = refused_rename(nc, stub, user)
    assert r.status == 403, (
        f"a refused rename within the storage answered {r.status} {r.text[:300]!r}, not 403"
    )


# no part marker: a control that has to pass on every variant
def test_allowed_delete_still_works_and_goes_to_the_trash(nc, stub, user):
    stub.seed({"/free.txt": "free content 3c9v", "/locked.txt": LOCKED})
    stub.rule(method="DELETE", path="/locked.txt", status=403)
    names(nc, user)
    r = nc.dav(user, PW, "DELETE", f"/files/{user}/{MOUNT}/free.txt")
    assert r.status in (200, 204), (r.status, r.text[:300])
    assert "free.txt" not in names(nc, user)
    assert "/free.txt" not in stub.tree()
    assert [t for t in trash(nc, user) if t.startswith("free.txt")], (
        "not in the trash bin"
    )
