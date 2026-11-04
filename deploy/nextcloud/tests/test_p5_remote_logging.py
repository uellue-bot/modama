"""P5: remote.php logs the answers it gives for a RemoteException (404, 503).

Stock Nextcloud deliberately does not log them ("we shall not log on RemoteException"),
so an operator cannot see in nextcloud.log why clients get 404 or 503 from remote.php.
The requirement tested here: such an answer leaves an entry of app "remote" in
nextcloud.log, for ordinary requests (error page) and for WebDAV requests
(Content-Type text/xml, error server), at the default log level of the stack.

The control test carries no part marker (it passes on every variant, no expectation row).

Each test uses its own URL and finds its entry by that URL, after a log mark.
"""

import time

import pytest

PART = pytest.mark.part("remote-logging")


def entries_for(nc, mark, needle):
    """Entries of app "remote" since the mark whose request URL mentions needle."""
    return [
        e
        for e in nc.log_since(mark)
        if e.get("app") == "remote" and needle in str(e.get("url", ""))
    ]


def wait_for_entries(nc, mark, needle, tries=8):
    found = []
    for _ in range(tries):
        found = entries_for(nc, mark, needle)
        if found:
            break
        time.sleep(0.5)
    return found


def assert_logged(nc, mark, needle, response, what, text):
    """The request left an entry of app "remote" that says why (`text` is in its message)."""
    found = wait_for_entries(nc, mark, needle)
    assert found, (
        f"RemoteException not logged: {needle} answered {response.status} ({what}) "
        f"but nextcloud.log has no entry of app 'remote' for it. "
        f"Entries since the request: {nc.log_since(mark)}"
    )
    assert any(
        text in str(e.get("message")) + str(e.get("exception")) for e in found
    ), f"the entry for {needle} does not say why ({text!r} expected): {found}"
    # written at level 3 (error): visible at the default level 2 of the stack and of production
    assert all(e["level"] >= 2 for e in found), found
    return found


@pytest.fixture(autouse=True)
def default_loglevel(nc):
    """Precondition: the stack runs at the default log level (2, warning), as in production."""
    configured = nc.occ("config:system:get", "loglevel", check=False).stdout.strip()
    if int(configured or 2) != 2:
        pytest.skip(f"precondition: loglevel is {configured}, not the default 2")


@PART
@pytest.mark.parametrize(
    "headers", [{}, {"Content-Type": "text/xml"}], ids=["error-page", "webdav-xml"]
)
def test_unknown_service_is_logged(nc, headers):
    # resolveService() gives "" for an unknown service (not null), so this is not the
    # 404 branch but RemoteException('App not installed: ') with code 0
    path = "/remote.php/nctest-nosuchservice/x"
    mark = nc.log_mark()
    r = nc.http("GET", path, headers=headers)
    # Status: the WebDAV branch always answers 503 (ServiceUnavailable "Exception: ..."). The
    # error-page branch calls printErrorPage($message, '', code 0); stock Nextcloud answers
    # HTTP 200 with an error page for code 0 on 23 and may answer 503 elsewhere. That is
    # stock behaviour this patch neither causes nor changes, so both are tolerated there.
    if headers:
        assert r.status == 503, (r.status, r.text[:300])
    else:
        assert r.status in (200, 503), (r.status, r.text[:300])
    assert_logged(
        nc, mark, path, r, "unknown service, 'App not installed'", "App not installed"
    )


@PART
@pytest.mark.parametrize(
    "headers", [{}, {"Content-Type": "text/xml"}], ids=["error-page", "webdav-xml"]
)
def test_503_pending_upgrade_is_logged(nc, headers):
    version = nc.occ("config:system:get", "version").stdout.strip()
    # an installed version older than the code makes Util::needUpgrade() true
    nc.occ("config:system:set", "version", "--value", "22.0.0.0")
    try:
        path = "/remote.php/webdav/nctest-503"
        mark = nc.log_mark()
        r = nc.http("GET", path, headers=headers)
        assert r.status == 503, (r.status, r.text[:300])
        assert_logged(
            nc,
            mark,
            path,
            r,
            "503 Service unavailable, upgrade pending",
            "Service unavailable",
        )
    finally:
        nc.occ("config:system:set", "version", "--value", version)


@PART
@pytest.mark.parametrize(
    "headers", [{}, {"Content-Type": "text/xml"}], ids=["error-page", "webdav-xml"]
)
def test_404_empty_path_is_logged(nc, headers):
    mark = nc.log_mark()
    r = nc.http("GET", "/remote.php", headers=headers)
    assert r.status == 404, (r.status, r.text[:300])
    assert_logged(
        nc, mark, "/remote.php", r, "404 Path not found, empty path", "Path not found"
    )


@pytest.mark.parametrize(
    "headers", [{}, {"Content-Type": "text/xml"}], ids=["error-page", "webdav-xml"]
)
def test_control_unexpected_exception_is_logged(nc, headers):
    """Control, passes on every variant: an ordinary exception in remote.php is logged."""
    nc.occ(
        "config:app:set",
        "core",
        "remote_nctestbroken",
        "--value",
        "dav/appinfo/v1/nonexistent.php",
    )
    try:
        path = "/remote.php/nctestbroken/x"
        # Nextcloud 33+ keeps the app config in a per-process cache for 3 s
        # (AppConfig::LOCAL_CACHE_TTL), which occ cannot clear in Apache's processes: until
        # the web sees the new service it answers "App not installed: " (empty name)
        for _ in range(40):
            mark = nc.log_mark()
            r = nc.http("GET", path, headers=headers)
            if "App not installed" not in r.text:
                break
            time.sleep(0.25)
        else:
            pytest.skip(
                "precondition: the web never saw the app config remote_nctestbroken"
            )
        assert r.status >= 500, (r.status, r.text[:300])
        found = wait_for_entries(nc, mark, path)
        if not found:  # the xml branch logs through the Sabre plugin, app "webdav"
            found = [e for e in nc.log_since(mark) if path in str(e.get("url", ""))]
        assert found, f"control: nothing logged for {path}: {nc.log_since(mark)}"
    finally:
        nc.occ("config:app:delete", "core", "remote_nctestbroken")
