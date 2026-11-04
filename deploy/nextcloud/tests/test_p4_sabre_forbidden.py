"""P4: sabre-forbidden.

Only the first two tests carry the part marker: the expectation file gives one outcome per
variant for the whole part, and the other three pass (or, the last, fails) on every variant.
 A forbidden sub-folder must not make the listing of its parent fail.

In our deployment many folders of the central storage are private to other groups; the
back-end answers 403 for what the user may not enter. Nextcloud turns that into an
OCP\\Files\\ForbiddenException. Requirement: listing the parent still works for what the
user can see, and the private folder shows up as an entry (commit 75acc3f7).

What the stub showed (Nextcloud 23.0.3, filesystem_check_changes=1):

* The exception reaches sabre/dav's property collection (the patched hunk) when Nextcloud
  computes the properties of a child folder: the quota properties of a collection call
  getFileInfo() of the child, the child's size is still unknown (-1), so Nextcloud scans the
  child, and the scan stats the child's entries; one of them answers 403.
* If the forbidden entry is the child itself, the scan of the PARENT fails first, in
  getNodeForPath(), outside the patched hunk: see the last test.
* With a completely scanned cache nothing is asked of the forbidden folder that fails.
"""

import re
import uuid
from urllib.parse import unquote

import pytest

USER, PASSWORD = "sfuser", "Sf-pw-2026-xyz"
MOUNT = "SfStore"
ISSUE = (
    "a forbidden (403) sub-folder makes the listing of its parent fail "
    "(sabre-forbidden, commit 75acc3f7 'Handle forbidden subfolders more gracefully')"
)


def propfind(nc, path="/", depth="1"):
    return nc.dav(
        USER,
        PASSWORD,
        "PROPFIND",
        f"/files/{USER}/{MOUNT}{path}",
        headers={"Depth": depth},
    )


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


@pytest.fixture
def storage(nc, stub):
    nc.create_user(USER, PASSWORD)
    # a back-end user of its own: the cache of a storage outlives the test, and tests must
    # not see what an earlier test cached
    nc.backend_user = f"be_{uuid.uuid4().hex[:8]}"
    nc.add_storage(f"/{MOUNT}", config={"user": nc.backend_user, "password": "test"})
    return nc


@pytest.mark.part("sabre-forbidden")
def test_listing_survives_a_subfolder_whose_content_is_forbidden(storage, stub):
    nc = storage
    stub.seed({"/public/a.txt": "a", "/private/secret.txt": "s", "/other.txt": "o"})
    # the folder itself can be looked at, what is in it answers 403
    stub.rule(method="PROPFIND", path="/private/secret.txt", status=403)
    mark, smark = nc.log_mark(), stub.mark()

    listing = propfind(nc, "/")
    assert listing.status == 207, (
        f"{ISSUE}: listing the storage root answered {describe(nc, listing, mark)}"
    )
    found = entries(listing)
    assert {"/public/", "/other.txt", "/private/"} <= set(found), found
    assert not any("secret" in e for e in found), found
    # the back-end was asked: the 403 is what made the difference
    assert any(
        r["path"] == "/private/secret.txt" and r["status"] == 403
        for r in stub.requests(smark)
    ), stub.requests(smark)

    sub = propfind(nc, "/public/")
    assert sub.status == 207 and "/public/a.txt" in entries(sub), describe(
        nc, sub, mark
    )
    depth0 = propfind(nc, "/", depth="0")
    assert depth0.status == 207, describe(nc, depth0, mark)


@pytest.mark.part("sabre-forbidden")
def test_listing_survives_a_forbidden_folder_two_levels_down(storage, stub):
    nc = storage
    stub.seed({"/x/ok.txt": "ok", "/x/y/z/deep.txt": "d", "/top.txt": "t"})
    stub.rule(method="PROPFIND", path="/x/y/z", status=403)
    stub.rule(method="PROPFIND", path="/x/y/z/*", status=403)
    mark = nc.log_mark()

    top = propfind(nc, "/")
    assert top.status == 207 and {"/x/", "/top.txt"} <= set(entries(top)), (
        f"{ISSUE}: root: {describe(nc, top, mark)}"
    )
    # listing /x/ computes the properties of y, which is where the 403 of z shows up
    mid = propfind(nc, "/x/")
    assert mid.status == 207, f"{ISSUE}: listing /x/: {describe(nc, mid, mark)}"
    assert {"/x/ok.txt", "/x/y/"} <= set(entries(mid)), entries(mid)


def test_the_forbidden_folder_itself_stays_closed(storage, stub):
    nc = storage
    stub.seed({"/public/a.txt": "a", "/private/secret.txt": "s", "/other.txt": "o"})
    stub.rule(method="*", path="/private/secret.txt", status=403)
    mark = nc.log_mark()
    # a ghost entry in the parent listing is fine, but not access
    propfind(nc, "/")

    opened = propfind(nc, "/private/")
    assert opened.status >= 400, f"private folder opened: {describe(nc, opened, mark)}"
    assert "secret.txt" not in opened.text, opened.text[:300]
    secret = nc.dav(USER, PASSWORD, "GET", f"/files/{USER}/{MOUNT}/private/secret.txt")
    assert secret.status >= 400 and secret.body != b"s", (
        secret.status,
        secret.body[:100],
    )
    assert not any(
        r["method"] == "GET" and r["status"] == 200 and r["path"].startswith("/private")
        for r in stub.requests()
    ), "the content of the private folder was fetched from the back-end"


def test_listing_with_completely_scanned_cache_survives_a_new_forbidden_folder(
    storage, stub
):
    """The folder becomes private after Nextcloud scanned everything: Nextcloud's own
    handling copes without the patch, so this passes on every variant."""
    nc = storage
    stub.seed({"/public/a.txt": "a", "/private/secret.txt": "s", "/other.txt": "o"})
    # as the user would have used it, then scanned completely (sizes of all folders known)
    for path in ("/", "/public/", "/private/"):
        assert propfind(nc, path).status == 207
    nc.occ("files:scan", USER)
    assert propfind(nc, "/").status == 207
    assert not nc.sql(
        "select path from oc_filecache where size < 0 and storage in "
        f"(select numeric_id from oc_storages where id like 'webdav::{nc.backend_user}@%')"
    ), "the cache of this test's storage is not completely scanned"
    stub.rule(method="PROPFIND", path="/private", status=403)
    stub.rule(method="PROPFIND", path="/private/*", status=403)
    smark = stub.mark()

    listing = propfind(nc, "/")
    assert listing.status == 207, listing.text[:300]
    assert {"/public/", "/other.txt", "/private/"} <= set(entries(listing))
    assert any(
        r["path"] == "/private" and r["status"] == 403 for r in stub.requests(smark)
    ), "the forbidden folder was not even asked for"


@pytest.mark.xfail(
    strict=True,
    reason="finding: the part does not cover a 403 on the sub-folder itself while the "
    "parent is not scanned yet (the exception comes from getNodeForPath, not from "
    "getPropertiesByNode); fails on stock and with the part",
)
def test_listing_with_forbidden_subfolder_that_was_never_scanned(storage, stub):
    """The case of the issue text taken literally: the back-end answers 403 to PROPFIND of
    the sub-folder itself and Nextcloud has not scanned the storage yet. The scan of the
    parent fails in getNodeForPath(), outside the hunk of the part, so the part does not
    help (see expectations/sabre-forbidden.toml)."""
    nc = storage
    stub.seed({"/public/a.txt": "a", "/private/secret.txt": "s", "/other.txt": "o"})
    stub.rule(method="PROPFIND", path="/private", status=403)
    stub.rule(method="PROPFIND", path="/private/*", status=403)
    mark = nc.log_mark()

    listing = propfind(nc, "/")
    assert listing.status == 207, f"{ISSUE}: {describe(nc, listing, mark)}"
    found = entries(listing)
    assert {"/public/", "/other.txt", "/private/"} <= set(found), found
    sub = propfind(nc, "/public/")
    assert sub.status == 207, describe(nc, sub, mark)
