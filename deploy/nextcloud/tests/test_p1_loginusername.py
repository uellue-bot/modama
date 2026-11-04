"""P1: authentication mechanism password::loginname (patch part 10-loginusername, tracker #14).

Requirement: the external storage authenticates to the back-end as the logged-in user
(the login name the user typed), with a common password that belongs to the storage,
so that Nextcloud's database never holds a user's password.
"""

import pytest

ISSUE = (
    "#14: stock Nextcloud has no mechanism that authenticates to the back-end as the "
    "logged-in user without storing the user's password in oc_credentials"
)
COMMON = "Common-backend-pw-2026"


def storage_with_loginname(nc, mount):
    from nctest.stack import OccError

    try:
        return nc.add_storage(
            mount, auth="password::loginname", config={"password": COMMON}
        )
    except OccError as e:
        pytest.fail(f"{ISSUE}. Creating the storage failed: {e}")


def backend_users(stub, mark):
    return [r["user"] for r in stub.requests(since=mark)]


def brief(seen):
    return [(r["method"], r["path"], r["user"], r["status"]) for r in seen]


def authenticated(seen):
    # Nextcloud's Sabre client sends every request twice: 401 challenge, then with credentials
    return [r for r in seen if r["user"] is not None]


def list_files(nc, user, pw, mount):
    return nc.dav(
        user, pw, "PROPFIND", f"/files/{user}/{mount}/", headers={"Depth": "1"}
    )


@pytest.mark.part("loginusername")
def test_backend_sees_the_login_name_and_the_common_password(nc, stub):
    nc.create_user("lnuser1", "Lnuser1-pw-2026-xyz")
    storage_with_loginname(nc, "/LnA")
    stub.auth(password=COMMON)
    stub.seed({"/hello.txt": "hello"})
    mark = stub.mark()

    listing = list_files(nc, "lnuser1", "Lnuser1-pw-2026-xyz", "LnA")
    assert listing.status == 207 and "hello.txt" in listing.text, (
        f"{ISSUE}: listing gave {listing.status} {listing.text[:300]}"
    )
    dl = nc.dav("lnuser1", "Lnuser1-pw-2026-xyz", "GET", "/files/lnuser1/LnA/hello.txt")
    assert (dl.status, dl.body) == (200, b"hello")
    seen = stub.requests(since=mark)
    assert authenticated(seen), f"{ISSUE}: no authenticated request: {brief(seen)}"
    assert {r["user"] for r in authenticated(seen)} == {"lnuser1"}, brief(seen)


@pytest.mark.part("loginusername")
def test_remembered_login_still_reaches_the_backend_as_the_login_name(nc, stub):
    from helpers_loginusername import WebSession

    pw = "Lnrem1-pw-2026-xyz"
    nc.create_user("lnrem1", pw)
    storage_with_loginname(nc, "/LnR")
    stub.auth(password=COMMON)
    stub.seed({"/hello.txt": "hello"})

    browser = WebSession(nc)
    assert browser.login("LnRem1", pw, remember=True) == 303
    # the browser is closed: only the "remember me" cookies are left
    again = browser.remembered_copy()
    assert any(c.name == "nc_token" for c in again.jar), "no remember-me cookie was set"
    assert again.open_files_app() == 200, "remembered login did not log the user in"
    mark = stub.mark()
    status, text = again.dav("PROPFIND", "/files/lnrem1/LnR/", {"Depth": "1"})
    assert status == 207 and "hello.txt" in text, f"{ISSUE}: {status} {text[:300]}"
    users = {r["user"] for r in authenticated(stub.requests(since=mark))}
    assert users == {"LnRem1"}, f"back-end saw {users}, expected the login name LnRem1"


@pytest.mark.part("loginusername")
def test_two_users_at_the_same_time_never_get_each_others_names(nc, stub):
    from helpers_loginusername import WebSession

    pa, pb = "Lnone-pw-2026-xyz", "Lntwo-pw-2026-xyz"
    nc.create_user("lnone", pa)
    nc.create_user("lntwo", pb)
    storage_with_loginname(nc, "/LnT")
    stub.auth(password=COMMON)
    stub.seed({"/a.txt": "a", "/b.txt": "b"})
    # different login names: one user types the user id, the other a different spelling
    sa, sb = WebSession(nc), WebSession(nc)
    assert sa.login("lnone", pa) == 303
    assert sb.login("LnTwo", pb) == 303  # second login after the first one
    for round_ in range(3):
        for session, uid, name, path in (
            (sa, "lnone", "lnone", "/a.txt"),
            (sb, "lntwo", "LnTwo", "/b.txt"),
            (sa, "lnone", "lnone", "/"),
        ):
            mark = stub.mark()
            method, hdr = ("GET", None) if path != "/" else ("PROPFIND", {"Depth": "1"})
            status, _ = session.dav(method, f"/files/{uid}/LnT{path}", hdr)
            assert status in (200, 207), f"{ISSUE}: {uid} got {status}"
            users = {r["user"] for r in authenticated(stub.requests(since=mark))}
            assert users == {name}, (
                f"session of {uid} reached the back-end as {users}, expected {name}: credentials mixed up"
            )
    # and a plain DAV client (Basic) of user one alongside
    mark = stub.mark()
    r = nc.http("GET", "/remote.php/dav/files/lnone/LnT/a.txt", auth=("lnone", pa))
    assert r.status == 200 and {
        x["user"] for x in authenticated(stub.requests(since=mark))
    } == {"lnone"}


@pytest.mark.part("loginusername")
def test_no_user_password_in_the_database(nc, stub):
    from helpers_loginusername import WebSession, credential_rows, stored_credentials

    pw = "Lnnopw-pw-2026-xyz"
    nc.create_user("lnnopw", pw)
    storage_with_loginname(nc, "/LnN")
    stub.auth(password=COMMON)
    stub.seed({"/hello.txt": "hello"})
    # use the storage through a web session and through a DAV client
    web = WebSession(nc)
    assert web.login("lnnopw", pw) == 303
    assert web.dav("GET", "/files/lnnopw/LnN/hello.txt")[0] == 200, ISSUE
    assert nc.dav("lnnopw", pw, "GET", "/files/lnnopw/LnN/hello.txt").status == 200
    rows = credential_rows(nc, "lnnopw")
    assert rows, "the mechanism stored nothing at all; how does it know the login name?"
    for identifier in rows:
        value = stored_credentials(nc, "lnnopw", identifier)
        assert pw not in str(value), (
            f"{ISSUE}: oc_storages_credentials holds the user's password under {identifier}: {value}"
        )
    # the password of the storage is the common one, kept in the storage configuration
    assert COMMON not in str([stored_credentials(nc, "lnnopw", i) for i in rows])


@pytest.mark.part("loginusername")
def test_email_address_as_login_name(nc, stub):
    """What does Nextcloud do when a user logs in with the e-mail address? (Observation,
    asserted loosely: the back-end sees the typed name or the user id, never nothing/others.)"""
    from helpers_loginusername import WebSession

    pw = "Lnmail-pw-2026-xyz"
    nc.create_user("lnmail", pw)
    nc.occ("user:setting", "lnmail", "settings", "email", "lnmail@example.org")
    storage_with_loginname(nc, "/LnE")
    stub.auth(password=COMMON)
    stub.seed({"/hello.txt": "hello"})
    web = WebSession(nc)
    assert web.login("lnmail@example.org", pw) == 303
    mark = stub.mark()
    status, _ = web.dav("GET", "/files/lnmail/LnE/hello.txt")
    assert status == 200, ISSUE
    users = {r["user"] for r in authenticated(stub.requests(since=mark))}
    assert users in ({"lnmail@example.org"}, {"lnmail"}), users
    mark = stub.mark()
    r = nc.http(
        "GET",
        "/remote.php/dav/files/lnmail/LnE/hello.txt",
        auth=("lnmail@example.org", pw),
    )
    assert r.status == 200
    users = {x["user"] for x in authenticated(stub.requests(since=mark))}
    assert users in ({"lnmail@example.org"}, {"lnmail"}), users


@pytest.mark.part("loginusername")
def test_login_name_that_differs_from_the_user_id(nc, stub):
    """Nextcloud accepts another spelling of the user id (case) and keeps the typed
    login name in the session: the back-end has to see it, like it sees the LDAP login
    name (not the entryUUID) in production."""
    from helpers_loginusername import WebSession

    pw = "Lncase-pw-2026-xyz"
    nc.create_user("lncase", pw)
    storage_with_loginname(nc, "/LnC")
    stub.auth(password=COMMON)
    stub.seed({"/hello.txt": "hello"})
    for typed in ("LnCase", "LNCASE"):
        web = WebSession(nc)
        assert web.login(typed, pw) == 303
        mark = stub.mark()
        status, _ = web.dav("GET", "/files/lncase/LnC/hello.txt")
        assert status == 200, ISSUE
        users = {r["user"] for r in authenticated(stub.requests(since=mark))}
        assert users == {typed}, f"back-end saw {users}, the user logged in as {typed}"
        mark = stub.mark()
        r = nc.http(
            "GET", "/remote.php/dav/files/lncase/LnC/hello.txt", auth=(typed, pw)
        )
        assert r.status == 200
        assert {x["user"] for x in authenticated(stub.requests(since=mark))} == {typed}


def test_evidence_stock_logincredentials_stores_the_user_password(nc, stub):
    """The issue itself: with the stock mechanism the user's password is in the database.
    Passes on every variant (no part marker: it does not involve the patch); it is the reason for #14."""
    from helpers_loginusername import stored_credentials, credential_rows

    pw = "Lnstock-pw-2026-xyz"
    nc.create_user("lnstock", pw)
    nc.add_storage("/LnS", auth="password::logincredentials")
    stub.auth(password=pw)
    stub.seed({"/hello.txt": "hello"})
    r = nc.dav("lnstock", pw, "GET", "/files/lnstock/LnS/hello.txt")
    assert r.status == 200, r.text
    ident = "password::logincredentials/credentials"
    assert ident in credential_rows(nc, "lnstock")
    assert pw in str(stored_credentials(nc, "lnstock", ident))
