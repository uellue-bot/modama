"""P2: a back-end hiccup (HTTP 500 or 502) on one path must not take the external storage offline.

Stock Nextcloud turns a 500 or 502 of a WebDAV back-end into StorageNotAvailableException,
which marks the whole storage offline for a while (oc_storages.available, last_checked), for
every user. Our back-end serves one central storage for all users, so that is a denial of
service. Tracker #13 and #35. Part: patches/20-dav-errors.patch.

Controls (GET/PUT, 403, 401) carry no part marker: they pass on every variant and have no
row in the expectation file (expectations are per part, not per test).

Every test uses its own user and mount point, so that an offline state cannot leak.
"""

import pytest

PW = "Dav-errors-pw-2026-xyz"
ISSUE = "#13/#35: back-end error ({what}) takes the external storage offline"


def _setup(nc, stub, name):
    user = f"de_{name}"
    nc.create_user(user, PW)
    storage_id = nc.add_storage(f"/De{name}", config={"user": f"be_{name}"})
    stub.seed(
        {
            "/bad.txt": "bad",
            "/bad/": None,
            "/bad/x.txt": "x",
            "/good.txt": "good content",
            "/dir/": None,
            "/dir/inner.txt": "inner",
        }
    )
    return user, f"/files/{user}/De{name}", storage_id


def _storage_row(nc, name):
    """[id, available, last_checked] of this test's external storage in oc_storages."""
    return nc.sql(
        "select id, available, last_checked from oc_storages "
        f"where id = 'webdav::be_{name}@backend:8080///'"
    )


def _destination(nc, base, name):
    return f"http://127.0.0.1:{nc.web_port}/remote.php/dav{base}/{name}"


def _warm(nc, user, base):
    """Let Nextcloud see the tree, so that later requests hit the back-end only for the operation."""
    nc.dav(user, PW, "PROPFIND", base + "/", headers={"Depth": "1"})
    nc.dav(user, PW, "PROPFIND", base + "/dir/", headers={"Depth": "1"})
    nc.dav(user, PW, "GET", base + "/good.txt")


def _check_usable(nc, user, base, name, what):
    """The storage still works for other paths, and is not marked offline."""
    issue = ISSUE.format(what=what)
    rows = _storage_row(nc, name)
    assert rows and rows[0][1] in ("1", "t"), (
        f"{issue}: oc_storages.available is {rows}, the storage was taken offline"
    )
    listing = nc.dav(user, PW, "PROPFIND", base + "/", headers={"Depth": "1"})
    assert listing.status == 207, (
        f"{issue}: afterwards listing the storage root answers {listing.status}, "
        f"the storage is unusable ({listing.text[:200]!r})"
    )
    got = nc.dav(user, PW, "GET", base + "/dir/inner.txt")
    assert (got.status, got.body) == (200, b"inner"), (
        f"{issue}: afterwards reading another file answers {got.status}"
    )


MUTATIONS = {
    "MKCOL": ("MKCOL", "/newdir", {}),
    "DELETE": ("DELETE", "/good.txt", {}),
    "MOVE": ("MOVE", "/good.txt", {"Destination": "moved.txt"}),
}


@pytest.mark.part("dav-errors")
@pytest.mark.parametrize("status", [500, 502])
@pytest.mark.parametrize("op", list(MUTATIONS))
def test_backend_5xx_on_a_change_does_not_take_the_storage_offline(
    nc, stub, op, status
):
    name = f"{op.lower()}{status}"
    user, base, _ = _setup(nc, stub, name)
    _warm(nc, user, base)
    stub.rule(method=op, path="*", status=status)
    method, path, headers = MUTATIONS[op]
    headers = {k: _destination(nc, base, v) for k, v in headers.items()}
    r = nc.dav(user, PW, method, base + path, headers=headers)
    assert r.status >= 400, f"the failing {op} must not look successful, got {r.status}"
    assert stub.requests(), "the request never reached the back-end"
    stub.clear_rules()
    _check_usable(nc, user, base, name, f"{status} to {op}")


@pytest.mark.part("dav-errors")
@pytest.mark.parametrize("status", [500, 502])
def test_backend_5xx_on_checking_a_folder_does_not_take_the_storage_offline(
    nc, stub, status
):
    """Listing a folder checks it at the back-end first (filesystem_check_changes)."""
    name = f"check{status}"
    user, base, _ = _setup(nc, stub, name)
    _warm(nc, user, base)
    stub.rule(method="PROPFIND", path="/dir", status=status)
    nc.dav(user, PW, "PROPFIND", base + "/dir/", headers={"Depth": "1"})
    assert any(q["status"] == status for q in stub.requests()), "rule never hit"
    stub.clear_rules()
    _check_usable(nc, user, base, name, f"{status} to PROPFIND of a folder")


@pytest.mark.part("dav-errors")
def test_a_single_500_hiccup_is_forgotten(nc, stub):
    """One failed MKCOL; the user retries and it works, for all users of the storage."""
    name = "hiccup"
    user, base, _ = _setup(nc, stub, name)
    _warm(nc, user, base)
    stub.rule(method="MKCOL", path="*", status=500, times=1)
    first = nc.dav(user, PW, "MKCOL", base + "/newdir")
    assert first.status >= 400, first.status
    other = nc.create_user("de_other", PW)
    retry = nc.dav(other, PW, "MKCOL", f"/files/{other}/De{name}/newdir")
    assert retry.status == 201, (
        f"{ISSUE.format(what='a single 500 to MKCOL')}: the retry answers {retry.status}"
    )
    assert "/newdir/" in stub.tree()
    _check_usable(nc, user, base, name, "a single 500 to MKCOL")


@pytest.mark.parametrize("op", ["GET", "PUT"])
def test_backend_500_on_read_or_write_of_a_file_leaves_the_storage_online(nc, stub, op):
    """Control: stock already handles these (they do not go through convertException)."""
    name = f"rw{op.lower()}"
    user, base, _ = _setup(nc, stub, name)
    _warm(nc, user, base)
    stub.rule(method=op, path="*", status=500)
    if op == "GET":
        r = nc.dav(user, PW, "GET", base + "/good.txt")
    else:
        r = nc.dav(user, PW, "PUT", base + "/new.txt", body=b"data")
    assert r.status >= 400
    stub.clear_rules()
    _check_usable(nc, user, base, name, f"500 to {op}")


@pytest.mark.part("dav-errors")
def test_the_cause_of_a_backend_500_is_logged_as_a_warning(nc, stub):
    user, base, _ = _setup(nc, stub, "log")
    _warm(nc, user, base)
    stub.rule(method="MKCOL", path="*", status=500)
    mark = nc.log_mark()
    nc.dav(user, PW, "MKCOL", base + "/newdir")
    entries = nc.log_since(mark)
    warnings = [
        e
        for e in entries
        if e.get("app") == "files_external"
        and e.get("level") == 2
        and "Internal Server Error" in str(e.get("message"))
    ]
    assert warnings, (
        "the cause of a back-end 500 (HTTP 500 Internal Server Error) is not in nextcloud.log "
        "as a warning of app files_external; log entries: "
        + repr(
            [
                (e.get("level"), e.get("app"), str(e.get("message"))[:80])
                for e in entries
            ]
        )
    )


def test_control_403_is_forbidden_and_the_storage_stays_online(nc, stub):
    """Stock already handles 403 (ForbiddenException); shows that the harness works."""
    user, base, _ = _setup(nc, stub, "c403")
    _warm(nc, user, base)
    stub.rule(method="MKCOL", path="*", status=403)
    r = nc.dav(user, PW, "MKCOL", base + "/newdir")
    assert r.status == 403, r.text
    stub.clear_rules()
    _check_usable(nc, user, base, "c403", "403 to MKCOL")


def test_control_401_is_still_an_invalid_storage_not_forbidden(nc, stub):
    """A wrong password at the back-end is handled as before: not a 403, not a success."""
    user, base, _ = _setup(nc, stub, "c401")
    _warm(nc, user, base)
    stub.auth(password="changed-at-the-backend")
    r = nc.dav(user, PW, "MKCOL", base + "/newdir")
    print("401 control:", r.status, r.text[:200])
    assert r.status not in (201, 403), r.status
    assert "/newdir/" not in stub.tree()
