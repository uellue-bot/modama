"""P8: changes made behind Nextcloud's back reach the user within seconds.

The external storage shows a file system that other programs write to (instruments, other
protocols, other users through the back-end). Nextcloud keeps its own cache of what it saw.
Requirement (docs/requirements/nextcloud-upgrade.md, 2.6): the user, in the browser and in
the sync clients, sees such a change within seconds at most, ideally at once.

Two views of the same storage:

* the WEB VIEW: the user lists a folder or downloads a file and expects what is there now;
* a SYNC CLIENT: it asks for the root's listing, compares the etag of every entry with what
  it knew, and descends only where an etag changed. A change it cannot see in the etags is a
  change it never learns about, however long it waits.

The tests change the back-end directly (the stub's /fs control, which behaves like a POSIX
file system: adding, removing or renaming an entry changes the folder it is in, and only that
folder; changing a file in place changes no folder), then poll the way a user or client does
and measure how long it takes. A change that is not seen within SECONDS fails the test; the
tests keep looking up to LIMIT seconds so that the message says how long it took, or that it
did not come at all. Tests that fail today are expected to fail (see
expectations/propagation.toml): they stay as the specification of what has to be fixed.

The mount option `filesystem_check_changes` is 1 ("once per direct access"), as in production.
"""

import re
import time
import uuid
from urllib.parse import unquote

import pytest

USER, PASSWORD = "pgu", "Pg-pw-2026-xyz"
MOUNT = "PgStore"
SECONDS = 5  # what the user is promised
LIMIT = 8  # how long the test keeps looking, to be able to report how long it takes
TREE = {
    "/a.txt": "A-v1",
    "/top.txt": "T-v1",
    "/dir1/f1.txt": "F1-v1",
    "/dir1/f2.txt": "F2-v1",
    "/dir2/deep/x.txt": "X-v1",
}


class View:
    """What the user (web view) and the sync client get from Nextcloud's WebDAV."""

    def __init__(self, nc):
        self.nc = nc

    def ls(self, path="/", depth="1"):
        """{path: etag} of a PROPFIND."""
        prefix = f"/remote.php/dav/files/{USER}/{MOUNT}"
        r = self.nc.dav(
            USER,
            PASSWORD,
            "PROPFIND",
            f"/files/{USER}/{MOUNT}{path}",
            headers={"Depth": depth},
        )
        assert r.status == 207, f"listing {path} answered {r.status} {r.text[:200]}"
        items = {}
        for chunk in r.text.split("<d:response>")[1:]:
            href = unquote(re.search(r"<d:href>([^<]*)</d:href>", chunk).group(1))
            etag = re.search(
                r"<d:getetag>(?:&quot;|\")?([^<&\"]*)(?:&quot;|\")?</d:getetag>", chunk
            )
            size = re.search(r"<d:getcontentlength>(\d+)</d:getcontentlength>", chunk)
            items[href[len(prefix) :] or "/"] = (
                etag.group(1) if etag else None,
                size.group(1) if size else None,
            )
        return items

    def names(self, path="/"):
        return set(self.ls(path))

    def etag(self, path, listed_in):
        return self.ls(listed_in)[path][0]

    def get(self, path):
        r = self.nc.dav(USER, PASSWORD, "GET", f"/files/{USER}/{MOUNT}{path}")
        return r.status, r.body.decode(errors="replace")


def seconds_until(condition):
    """How long until condition() is true: seconds, or None if not within LIMIT."""
    started = time.time()
    while time.time() - started < LIMIT:
        try:
            if condition():
                return round(time.time() - started, 1)
        except AssertionError:
            pass  # the listing failed this time: keep looking
        time.sleep(0.4)
    return None


def within(seconds, what):
    when = f"not within {LIMIT} s" if seconds is None else f"after {seconds} s"
    assert seconds is not None and seconds <= SECONDS, (
        f"a change behind Nextcloud's back must reach the user within {SECONDS} s: {what}: {when}"
    )


@pytest.fixture
def view(nc, stub):
    """A user with a storage on the stub, the way production has it, and a warm cache."""
    nc.create_user(USER, PASSWORD)
    nc.add_storage(
        f"/{MOUNT}",
        config={"user": f"be_{uuid.uuid4().hex[:8]}", "password": "test"},
        options={"filesystem_check_changes": "1"},
    )
    stub.seed(TREE)
    v = View(nc)
    v.stub = stub
    for path in (
        "/",
        "/dir1/",
        "/dir2/",
        "/dir2/deep/",
    ):  # as the user has been browsing
        v.ls(path)
    v.get("/a.txt")
    return v


# The web view: the user lists a folder or downloads a file ------------------------------
@pytest.mark.part("propagation")
def test_web_a_new_file_appears_in_the_listing(view):
    view.stub.fs({"op": "write", "path": "/new.txt", "content": "N"})
    within(
        seconds_until(lambda: "/new.txt" in view.names("/")),
        "a new file in the root listing",
    )


@pytest.mark.part("propagation")
def test_web_a_deleted_file_disappears_from_the_listing(view):
    view.stub.fs({"op": "delete", "path": "/dir1/f1.txt"})
    within(
        seconds_until(lambda: "/dir1/f1.txt" not in view.names("/dir1/")),
        "a deleted file in its folder listing",
    )


@pytest.mark.part("propagation")
def test_web_changed_content_is_what_a_download_returns(view):
    view.stub.fs({"op": "write", "path": "/a.txt", "content": "A-v2-changed"})
    within(
        seconds_until(lambda: view.get("/a.txt") == (200, "A-v2-changed")),
        "the download of a changed file",
    )
    within(
        seconds_until(lambda: view.ls("/")["/a.txt"][1] == "12"),
        "the size of a changed file in the listing",
    )


@pytest.mark.part("propagation")
def test_web_a_renamed_file_shows_under_its_new_name(view):
    view.stub.fs({"op": "move", "path": "/top.txt", "to": "/renamed.txt"})
    within(
        seconds_until(
            lambda: (
                "/renamed.txt" in view.names("/") and "/top.txt" not in view.names("/")
            )
        ),
        "a renamed file in the root listing",
    )


@pytest.mark.part("propagation")
def test_web_a_new_file_two_levels_down_appears_when_the_user_lists_that_folder(view):
    view.stub.fs({"op": "write", "path": "/dir2/deep/y.txt", "content": "Y"})
    within(
        seconds_until(lambda: "/dir2/deep/y.txt" in view.names("/dir2/deep/")),
        "a new file in a nested folder",
    )


# A sync client: it polls the root and descends where an etag changed ---------------------
@pytest.mark.part("propagation")
def test_client_sees_a_file_added_in_the_root(view):
    before = view.etag("/", "/")
    view.stub.fs({"op": "write", "path": "/new.txt", "content": "N"})
    within(
        seconds_until(lambda: view.etag("/", "/") != before),
        "etag of the root after a file was added in it",
    )


@pytest.mark.part("propagation")
def test_client_sees_a_file_added_in_a_top_level_folder(view):
    before = view.etag("/dir1/", "/")
    view.stub.fs({"op": "write", "path": "/dir1/new.txt", "content": "N"})
    within(
        seconds_until(lambda: view.etag("/dir1/", "/") != before),
        "etag of dir1/ in the root listing after a file was added in it",
    )


@pytest.mark.part("propagation")
def test_client_sees_a_file_deleted_in_a_top_level_folder(view):
    before = view.etag("/dir1/", "/")
    view.stub.fs({"op": "delete", "path": "/dir1/f2.txt"})
    within(
        seconds_until(lambda: view.etag("/dir1/", "/") != before),
        "etag of dir1/ in the root listing after a file was deleted in it",
    )


@pytest.mark.part("propagation")
def test_client_sees_a_file_changed_in_place_in_a_top_level_folder(view):
    before = view.etag("/dir1/", "/")
    view.stub.fs(
        {"op": "write", "path": "/dir1/f1.txt", "content": "F1-v2-changed-in-place"}
    )
    within(
        seconds_until(lambda: view.etag("/dir1/", "/") != before),
        "etag of dir1/ in the root listing after a file in it changed",
    )


@pytest.mark.part("propagation")
def test_client_sees_a_file_added_two_levels_down(view):
    before = view.etag("/dir2/", "/")
    view.stub.fs({"op": "write", "path": "/dir2/deep/new.txt", "content": "N"})
    within(
        seconds_until(lambda: view.etag("/dir2/", "/") != before),
        "etag of dir2/ in the root listing after a file was added two levels down",
    )
