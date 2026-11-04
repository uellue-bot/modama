"""P4: sabre-forbidden. A refused entry in the back-end must not take the storage from the user.

In our deployment many folders of the central storage are private to other groups; the
back-end answers 403 for what a user may not enter (commit 75acc3f7: "it was unable to list
a folder that contains a private subfolder"). What a user needs, whatever the cause:

* the storage can be listed, and what is in it that the user may see is listed;
* the user's other files can be read;
* what is refused is not readable, and its content never comes from the back-end.

Every test asserts exactly that, in `check_storage_usable`. Each test is also about a
*situation* (a refused file met while Nextcloud scans a child folder, a refused folder met
at a cold cache, ...) in which stock Nextcloud 23 fails. Whether the back-end really was
asked what makes the situation is not part of the outcome: it is checked last, and if it
did not happen the test skips (inconclusive) instead of passing or failing, because then it
cannot tell anything about the patch part. Newer Nextcloud versions stopped asking.

Sabre's property collection (the patched hunk) sees the exception when Nextcloud computes the
quota properties of a child folder: its size is still unknown, so Nextcloud scans it, and the
back-end's refusal raises ForbiddenException. The refused folders have the shape of the real
back-end (`refuse_folder_like_wsgidav`, see real-backend/README.md): with it the case of the
issue, a private folder met at a cold cache, fails the listing of its parent on stock 23 and
the part fixes it, as does a folder that becomes private after the user has seen it. A
refused folder two levels down is handled by stock 23 already.
"""

import re
import uuid
from urllib.parse import unquote

import pytest

USER, PASSWORD = "sfuser", "Sf-pw-2026-xyz"
MOUNT = "SfStore"
ISSUE = (
    "a refused (403) entry in the back-end takes the storage from the user "
    "(sabre-forbidden, commit 75acc3f7 'Handle forbidden subfolders more gracefully')"
)
# Distinctive contents: "this content was not exposed" must not be satisfied by accident
# (a one-letter content is part of every error page)
CONTENT = {
    "/public/a.txt": "content-of-a-1f3k",
    "/private/secret.txt": "SECRET-7q9z-private",
    "/other.txt": "content-of-other-2b8m",
    "/x/ok.txt": "content-of-ok-4k1w",
    "/x/y/z/deep.txt": "SECRET-5m2d-deep",
    "/top.txt": "content-of-top-9d6c",
}
TREE = {p: CONTENT[p] for p in ("/public/a.txt", "/private/secret.txt", "/other.txt")}


def blobs(*paths):
    """{path: content as bytes}"""
    return {p: CONTENT[p].encode() for p in paths}


def propfind(nc, path="/", depth="1"):
    return nc.dav(
        USER,
        PASSWORD,
        "PROPFIND",
        f"/files/{USER}/{MOUNT}{path}",
        headers={"Depth": depth},
    )


def get(nc, path):
    return nc.dav(USER, PASSWORD, "GET", f"/files/{USER}/{MOUNT}{path}")


def entries(response):
    """Paths below the mount point of the hrefs of a multistatus, '/' for the mount itself."""
    prefix = f"/remote.php/dav/files/{USER}/{MOUNT}"
    result = []
    for href in re.findall(r"<d:href>([^<]*)</d:href>", response.text):
        href = unquote(href)
        assert href.startswith(prefix), href
        result.append(href[len(prefix) :] or "/")
    return result


def describe(nc, response, mark):
    """What a failing assertion should show: status, body and the exceptions in the log."""
    logged = [
        f"{e.get('app')}: {e.get('message')}"
        for e in nc.log_since(mark)
        if "Exception" in str(e.get("exception")) or e.get("level", 0) >= 3
    ]
    return f"status {response.status}, body {response.text[:300]!r}, log {logged[:3]}"


def check_storage_usable(nc, stub, *, listings, readable, forbidden):
    """What the user needs. listings: {folder: entries it must show}; readable and
    forbidden: {path: content}."""
    mark = nc.log_mark()
    for folder, expected in listings.items():
        response = propfind(nc, folder)
        assert response.status == 207, (
            f"{ISSUE}: listing {folder} answered {describe(nc, response, mark)}"
        )
        missing = expected - set(entries(response))
        assert not missing, (
            f"listing {folder} lacks {sorted(missing)}: {entries(response)}"
        )
    for path, content in readable.items():
        response = get(nc, path)
        assert (response.status, response.body) == (200, content), (
            f"{ISSUE}: reading {path} answered {describe(nc, response, mark)}"
        )
    for path, content in forbidden.items():
        response = get(nc, path)
        assert response.status >= 400 and content not in response.body, (
            f"refused content exposed: {path} answered {response.status} {response.body[:100]!r}"
        )
    leaked = [
        r["path"]
        for r in stub.requests()
        if r["method"] == "GET" and r["status"] == 200 and r["path"] in forbidden
    ]
    assert not leaked, f"refused content was fetched from the back-end: {leaked}"


def refuse_folder_like_wsgidav(stub, folder):
    """The shape of a folder the user may not enter, as the real back-end (WSGIDAV, which
    impersonates the user) answers it (real-backend/probe.py, 2026-11-04): the folder itself
    can be stat-ed (PROPFIND depth 0 answers 207) and is listed in its parent; listing it
    (depth 1) is refused with 403 text/plain; everything beneath it is 404, whatever the
    method, because the back-end cannot stat it."""
    # first match wins; "{folder}/?*" matches the children but not the folder itself
    # (a pattern "{folder}/*" would: the stub also matches the path with a trailing slash)
    stub.rule(
        method="PROPFIND",
        path=folder,
        depth="1",
        status=403,
        body=f"permission error while opening /var/wsgidav-root{folder}",
        headers={"Content-Type": "text/plain"},
    )
    stub.rule(method="*", path=f"{folder}/?*", status=404)


def require_situation(stub, mark, path, status=403):
    """Skip (inconclusive) unless the back-end really answered `status` for `path`."""
    if not any(
        r["path"] == path and r["status"] == status for r in stub.requests(mark)
    ):
        pytest.skip(
            f"the back-end was never asked for {path}: Nextcloud did not get into the "
            "situation this test is about, so it cannot tell whether the patch part matters"
        )


@pytest.fixture
def storage(nc, stub):
    nc.create_user(USER, PASSWORD)
    # a back-end user of its own: the cache of a storage outlives the test, and tests must
    # not see what an earlier test cached
    nc.backend_user = f"be_{uuid.uuid4().hex[:8]}"
    nc.add_storage(f"/{MOUNT}", config={"user": nc.backend_user, "password": "test"})
    return nc


@pytest.mark.part("sabre-forbidden")
def test_a_refused_file_met_while_scanning_a_child_folder(storage, stub):
    """A file whose properties the back-end refuses with 403. The real back-end (WSGIDAV)
    does not produce this shape: a file in a folder the user may not enter is 404, and a
    file the user may not read in a folder she may enter has readable properties. Kept as
    the stricter situation that reproduces the issue of commit 75acc3f7 on 23."""
    nc = storage
    stub.seed(TREE)
    stub.rule(method="PROPFIND", path="/private/secret.txt", status=403)
    smark = stub.mark()
    check_storage_usable(
        nc,
        stub,
        listings={"/": {"/public/", "/other.txt"}, "/public/": {"/public/a.txt"}},
        readable=blobs("/public/a.txt", "/other.txt"),
        forbidden=blobs("/private/secret.txt"),
    )
    require_situation(stub, smark, "/private/secret.txt")


@pytest.mark.part("sabre-forbidden")
def test_a_refused_folder_two_levels_down(storage, stub):
    nc = storage
    stub.seed({p: CONTENT[p] for p in ("/x/ok.txt", "/x/y/z/deep.txt", "/top.txt")})
    refuse_folder_like_wsgidav(stub, "/x/y/z")
    smark = stub.mark()
    # listing /x/ computes the properties of y, which is where the 403 of z shows up
    check_storage_usable(
        nc,
        stub,
        listings={"/": {"/x/", "/top.txt"}, "/x/": {"/x/ok.txt", "/x/y/"}},
        readable=blobs("/x/ok.txt", "/top.txt"),
        forbidden=blobs("/x/y/z/deep.txt"),
    )
    require_situation(stub, smark, "/x/y/z")


@pytest.mark.part("sabre-forbidden")
def test_a_refused_folder_itself_at_a_cold_cache(storage, stub):
    """The case of the issue text taken literally: the back-end refuses the private folder
    itself and Nextcloud has not scanned the storage yet. On 23 the scan of the parent fails
    in getNodeForPath(), outside the hunk of the part: the user gets nothing at all, not even
    the files next to the private folder. See expectations/sabre-forbidden.toml."""
    nc = storage
    stub.seed(TREE)
    refuse_folder_like_wsgidav(stub, "/private")
    smark = stub.mark()
    check_storage_usable(
        nc,
        stub,
        listings={"/": {"/public/", "/other.txt"}, "/public/": {"/public/a.txt"}},
        readable=blobs("/public/a.txt", "/other.txt"),
        forbidden=blobs("/private/secret.txt"),
    )
    require_situation(stub, smark, "/private")


@pytest.mark.part("sabre-forbidden")
def test_a_folder_that_becomes_refused_after_a_complete_scan(storage, stub):
    """A folder the user has seen becomes private (its permissions changed in the back-end)
    and its owner adds a file to it, so that Nextcloud's change check sees a changed folder
    and rescans it. The user opens it and is refused (403 with the part; 500 on stock 35),
    never gets the content, and the rest of the storage stays usable. Without the change
    of the folder Nextcloud serves the cached names (observed on 23 to 35: "ghost entries")
    and never meets the refusal."""
    nc = storage
    stub.seed(TREE)
    for path in ("/", "/public/", "/private/"):  # as the user would have used it
        assert propfind(nc, path).status == 207
    nc.occ("files:scan", USER)
    assert propfind(nc, "/").status == 207
    if nc.sql(
        "select path from oc_filecache where size < 0 and storage in "
        f"(select numeric_id from oc_storages where id like 'webdav::{nc.backend_user}@%')"
    ):
        pytest.skip("the cache of this test's storage is not completely scanned")
    refuse_folder_like_wsgidav(stub, "/private")
    stub.fs(
        {"op": "write", "path": "/private/new.txt", "content": "n"}
    )  # bob adds a file
    smark = stub.mark()
    opened = propfind(nc, "/private/")  # the user opens the folder that became private
    print(
        f"opening the folder that became private: {opened.status}, entries {entries(opened) if opened.status == 207 else '-'}"
    )
    check_storage_usable(
        nc,
        stub,
        listings={"/": {"/public/", "/other.txt"}, "/public/": {"/public/a.txt"}},
        readable=blobs("/public/a.txt", "/other.txt"),
        forbidden=blobs("/private/secret.txt"),
    )
    require_situation(stub, smark, "/private")
