"""P1: authentication mechanism password::loginname (patch part 10-loginusername, tracker #14).

Requirement: the external storage authenticates to the back-end as the logged-in user
(the login name the user typed), with a common password that belongs to the storage,
so that Nextcloud never stores or sends a user's own password for the external storage.

What the user gets is asserted: the listing and the content of a file, and the user name
and password the back-end saw (the stub accepts only the common password). What is only a
precondition (the login worked, the browser kept its remember-me cookie) skips the test
instead of failing it, so a login that does not work on another Nextcloud version is
inconclusive and not "the issue still exists". On stock the mechanism does not exist and
the storage cannot be created: that is the one reason that counts as "reproduced"
(`storage_with_loginname`).
"""

import pytest

ISSUE = (
    "#14: stock Nextcloud has no mechanism that authenticates to the back-end as the "
    "logged-in user without storing the user's password in oc_credentials"
)
COMMON = "Common-backend-pw-2026"
CONTENT = "hello-from-the-backend-3x9k"
MISSING = "Authentication backend with identifier"


def storage_with_loginname(nc, mount, root=""):
    """Create the storage; "no such authentication mechanism" is the issue (a failed
    assertion), any other failure is an error of the test setup and stays an exception."""
    from nctest.stack import OccError

    try:
        return nc.add_storage(
            mount,
            auth="password::loginname",
            config={"password": COMMON, **({"root": root} if root else {})},
        )
    except OccError as e:
        if MISSING in str(e):
            raise AssertionError(
                f"{ISSUE}. Creating the storage failed: {e}".strip()[:600]
            ) from None
        raise


def authenticated(seen):
    # Nextcloud's Sabre client sends every request twice: 401 challenge, then with credentials
    return [r for r in seen if r["user"] is not None]


def brief(seen):
    return [(r["method"], r["path"], r["user"], r["status"]) for r in seen]


def login_or_skip(session, login_name, password, remember=False):
    """Log in through the form. A login that does not work is a failed precondition."""
    status = session.login(login_name, password, remember=remember)
    if status != 303 or not session.token:
        pytest.skip(
            f"precondition: login as {login_name} gave {status}, token {bool(session.token)}"
        )
    return session


def web_dav(session, method, path, headers=None):
    """A DAV request with the session of a browser: (status, text). 401 and 412 mean that
    the session was not accepted at all (the browser-like client is not what the test is
    about): skip."""
    status, text = session.dav(method, path, headers)
    if status in (401, 412):
        pytest.skip(
            f"precondition: Nextcloud did not accept the web session ({status})"
        )
    return status, text


def basic_dav(nc, login_name, password, uid, method, path, headers=None):
    """A DAV request with Basic authentication like a sync client: (status, text)."""
    r = nc.http(
        method,
        f"/remote.php/dav/files/{uid}{path}",
        headers=headers,
        auth=(login_name, password),
    )
    return r.status, r.text


def assert_user_gets_the_storage(dav, stub, mount, uid, login_name):
    """What the user needs: the folder is listed, the file has its content, and the
    back-end saw the login name (the stub accepts only the common password, so the
    content proves that password was sent)."""
    mark = stub.mark()
    status, text = dav("PROPFIND", f"/{mount}/", {"Depth": "1"})
    assert status == 207 and "hello.txt" in text, (
        f"{ISSUE}: listing answered {status} {text[:300]}"
    )
    status, text = dav("GET", f"/{mount}/hello.txt")
    assert (status, text) == (200, CONTENT), (
        f"{ISSUE}: reading answered {status} {text[:300]}"
    )
    seen = stub.requests(since=mark)
    users = {r["user"] for r in authenticated(seen)}
    assert users == {login_name}, (
        f"{ISSUE}: the back-end saw {users}, expected the login name {login_name}: {brief(seen)}"
    )


def prepare(nc, stub, mount):
    storage_with_loginname(nc, mount)
    stub.auth(password=COMMON)
    stub.seed({"/hello.txt": CONTENT})


@pytest.mark.part("loginusername")
def test_backend_sees_the_login_name_and_the_common_password(nc, stub):
    pw = "Lnuser1-pw-2026-xyz"
    nc.create_user("lnuser1", pw)
    prepare(nc, stub, "/LnA")
    assert_user_gets_the_storage(
        lambda m, p, h=None: basic_dav(nc, "lnuser1", pw, "lnuser1", m, p, h),
        stub,
        "LnA",
        "lnuser1",
        "lnuser1",
    )


@pytest.mark.part("loginusername")
def test_remembered_login_still_reaches_the_backend_as_the_login_name(nc, stub):
    from helpers_loginusername import WebSession

    pw = "Lnrem1-pw-2026-xyz"
    nc.create_user("lnrem1", pw)
    prepare(nc, stub, "/LnR")

    browser = login_or_skip(WebSession(nc), "LnRem1", pw, remember=True)
    # the browser is closed: only the "remember me" cookies are left
    again = browser.remembered_copy()
    if not any(c.name.startswith("nc_") for c in again.jar):
        pytest.skip("precondition: no remember-me cookie was set")
    if again.open_files_app() != 200:
        pytest.skip("precondition: the remembered login did not log the user in")
    assert_user_gets_the_storage(
        lambda m, p, h=None: web_dav(again, m, f"/files/lnrem1{p}", h),
        stub,
        "LnR",
        "lnrem1",
        "LnRem1",
    )


@pytest.mark.part("loginusername")
def test_two_users_at_the_same_time_never_get_each_others_names(nc, stub):
    """Two users with different login spellings hit the storage at the same time, from two
    threads, many times. Each uses a mount of its own, with its own folder in the back-end
    (a shared folder would be scanned by both): every request at the back-end carries the
    name of the user whose folder it is for."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from helpers_loginusername import WebSession

    pa, pb = "Lnone-pw-2026-xyz", "Lntwo-pw-2026-xyz"
    nc.create_user("lnone", pa)
    nc.create_user("lntwo", pb)
    storage_with_loginname(nc, "/LnTa", root="/ua")
    storage_with_loginname(nc, "/LnTb", root="/ub")
    stub.auth(password=COMMON)
    stub.seed({"/ua/a.txt": "content-of-a-5h2q", "/ub/b.txt": "content-of-b-8r4v"})
    # different login names: one user types the user id, the other a different spelling
    sa = login_or_skip(WebSession(nc), "lnone", pa)
    sb = login_or_skip(WebSession(nc), "LnTwo", pb)  # second login after the first one
    barrier = Barrier(2)
    rounds = 12

    def user(session, uid, mount, path):
        barrier.wait(timeout=60)
        answers = []
        for _ in range(rounds):
            answers.append(web_dav(session, "GET", f"/files/{uid}/{mount}{path}"))
            answers.append(
                web_dav(session, "PROPFIND", f"/files/{uid}/{mount}/", {"Depth": "1"})
            )
        return answers

    mark = stub.mark()
    with ThreadPoolExecutor(2) as pool:
        fa = pool.submit(user, sa, "lnone", "LnTa", "/a.txt")
        fb = pool.submit(user, sb, "lntwo", "LnTb", "/b.txt")
        ra, rb = fa.result(timeout=300), fb.result(timeout=300)
    for uid, answers, content in (
        ("lnone", ra, "content-of-a-5h2q"),
        ("lntwo", rb, "content-of-b-8r4v"),
    ):
        bad = [a for a in answers[0::2] if a != (200, content)]
        assert not bad, (
            f"{ISSUE}: {uid} did not get its file: {[(s, t[:80]) for s, t in bad][:3]}"
        )
        bad = [s for s, _ in answers[1::2] if s != 207]
        assert not bad, f"{ISSUE}: {uid} could not list the storage: {bad[:3]}"
    seen = authenticated(stub.requests(since=mark))
    wrong = [
        r
        for r in seen
        if (r["path"].startswith("/ua") and r["user"] != "lnone")
        or (r["path"].startswith("/ub") and r["user"] != "LnTwo")
    ]
    assert not wrong, (
        f"credentials mixed up between concurrent users: {brief(wrong)[:5]}"
    )
    names = {r["user"] for r in seen}
    assert names == {"lnone", "LnTwo"}, f"the back-end saw {names}"


@pytest.mark.part("loginusername")
def test_sync_clients_with_basic_authentication_of_two_users(nc, stub):
    """A desktop client authenticates every request with Basic auth and never visits the
    login form: each of two users, typing a different spelling, reaches the back-end as
    the name typed, without a web login before."""
    pa, pb = "Lnsyn1-pw-2026-xyz", "Lnsyn2-pw-2026-xyz"
    nc.create_user("lnsyn1", pa)
    nc.create_user("lnsyn2", pb)
    prepare(nc, stub, "/LnY")
    for _ in range(2):  # the second time with a client that is already known
        for uid, typed, pw in (("lnsyn1", "lnsyn1", pa), ("lnsyn2", "LnSyn2", pb)):
            assert_user_gets_the_storage(
                lambda m, p, h=None: basic_dav(nc, typed, pw, uid, m, p, h),
                stub,
                "LnY",
                uid,
                typed,
            )


@pytest.mark.part("loginusername")
def test_the_users_own_password_never_reaches_the_backend(nc, stub):
    """The back-end here knows only the user's own password. If Nextcloud ever sent it,
    the back-end would accept the request and log an authenticated user."""
    from helpers_loginusername import WebSession

    pw = "Lnnosend-pw-2026-xyz"
    nc.create_user("lnnosend", pw)
    storage_with_loginname(nc, "/LnO")
    stub.auth(password=pw)
    stub.seed({"/hello.txt": CONTENT})
    mark = stub.mark()
    web = login_or_skip(WebSession(nc), "lnnosend", pw)
    web_dav(web, "PROPFIND", "/files/lnnosend/LnO/", {"Depth": "1"})
    web_dav(web, "GET", "/files/lnnosend/LnO/hello.txt")
    status, text = basic_dav(nc, "lnnosend", pw, "lnnosend", "GET", "/LnO/hello.txt")
    seen = stub.requests(since=mark)
    if not seen:
        pytest.skip("the back-end was never asked: nothing to say about what is sent")
    assert not authenticated(seen), (
        f"{ISSUE}: the user's own password was accepted by the back-end: {brief(seen)}"
    )
    assert CONTENT not in text, (
        "the user got the file from a back-end that knew only her password"
    )


@pytest.mark.part("loginusername")
def test_no_user_password_in_the_external_storage_tables(nc, stub):
    """The user's password is not stored in any external-storage table, in the clear or
    decryptable (credentials are decrypted through the credentials manager)."""
    from helpers_loginusername import WebSession, places_holding

    pw = "Lnnopw-pw-2026-xyz"
    nc.create_user("lnnopw", pw)
    prepare(nc, stub, "/LnN")
    # use the storage through a web session and through a DAV client
    web = login_or_skip(WebSession(nc), "lnnopw", pw)
    status, text = web_dav(web, "GET", "/files/lnnopw/LnN/hello.txt")
    if (status, text) != (200, CONTENT):
        pytest.skip(f"precondition: the storage was not used, it answered {status}")
    status, text = basic_dav(nc, "lnnopw", pw, "lnnopw", "GET", "/LnN/hello.txt")
    if (status, text) != (200, CONTENT):
        pytest.skip(f"precondition: the storage was not used, it answered {status}")
    found = places_holding(nc, pw)
    assert not found, f"{ISSUE}: the user's password is stored: {found}"


@pytest.mark.part("loginusername")
def test_email_address_as_login_name(nc, stub):
    """What does Nextcloud do when a user logs in with the e-mail address? An observation,
    asserted loosely: the back-end sees the typed name or the user id, nothing else (the
    user id is not what the LDAP login name would be in production)."""
    from helpers_loginusername import WebSession

    pw = "Lnmail-pw-2026-xyz"
    nc.create_user("lnmail", pw)
    nc.occ("user:setting", "lnmail", "settings", "email", "lnmail@example.org")
    prepare(nc, stub, "/LnE")
    web = login_or_skip(WebSession(nc), "lnmail@example.org", pw)
    mark = stub.mark()
    status, text = web_dav(web, "GET", "/files/lnmail/LnE/hello.txt")
    assert (status, text) == (200, CONTENT), f"{ISSUE}: {status} {text[:200]}"
    users = {r["user"] for r in authenticated(stub.requests(since=mark))}
    assert users in ({"lnmail@example.org"}, {"lnmail"}), users
    mark = stub.mark()
    status, text = basic_dav(
        nc, "lnmail@example.org", pw, "lnmail", "GET", "/LnE/hello.txt"
    )
    assert (status, text) == (200, CONTENT), f"{ISSUE}: {status} {text[:200]}"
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
    prepare(nc, stub, "/LnC")
    for typed in ("LnCase", "LNCASE"):
        web = login_or_skip(WebSession(nc), typed, pw)
        assert_user_gets_the_storage(
            lambda m, p, h=None: web_dav(web, m, f"/files/lncase{p}", h),
            stub,
            "LnC",
            "lncase",
            typed,
        )
        assert_user_gets_the_storage(
            lambda m, p, h=None: basic_dav(nc, typed, pw, "lncase", m, p, h),
            stub,
            "LnC",
            "lncase",
            typed,
        )


def test_evidence_stock_logincredentials_stores_the_user_password(nc, stub):
    """The issue itself: with the stock mechanism the user's password is in the database.
    No part marker: it does not involve the patch and has to pass on every variant; it is
    the reason for #14. It uses the same search as the requirement test above."""
    from helpers_loginusername import places_holding

    pw = "Lnstock-pw-2026-xyz"
    nc.create_user("lnstock", pw)
    nc.add_storage("/LnS", auth="password::logincredentials")
    stub.auth(password=pw)
    stub.seed({"/hello.txt": CONTENT})
    r = nc.dav("lnstock", pw, "GET", "/files/lnstock/LnS/hello.txt")
    if (r.status, r.text) != (200, CONTENT):
        pytest.skip(
            f"precondition: the stock mechanism did not work: {r.status} {r.text[:200]}"
        )
    assert places_holding(nc, pw), (
        "the stock mechanism stores no user password in the external-storage tables"
    )
