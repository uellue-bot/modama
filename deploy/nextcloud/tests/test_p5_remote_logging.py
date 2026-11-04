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


def assert_logged(nc, mark, needle, response, what):
    found = wait_for_entries(nc, mark, needle)
    assert found, (
        f"RemoteException not logged: {needle} answered {response.status} ({what}) "
        f"but nextcloud.log has no entry of app 'remote' for it. "
        f"Entries since the request: {nc.log_since(mark)}"
    )
    return found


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
    # status: webdav-xml 503; error page 200 (printErrorPage with code 0), a stock quirk
    assert r.status in (200, 503), (r.status, r.text[:300])
    found = assert_logged(nc, mark, path, r, "unknown service, 'App not installed'")
    assert any(
        "App not installed" in str(e.get("message")) + str(e.get("exception"))
        for e in found
    ), found
    # the entries are written at level 3 (error), so they show at the default level 2
    # (warning) of the stack and of production; "loglevel" is not set explicitly
    configured = nc.occ("config:system:get", "loglevel", check=False).stdout.strip()
    assert int(configured or 2) == 2, configured
    assert all(e["level"] >= 2 for e in found), found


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
        assert_logged(nc, mark, path, r, "503 Service unavailable, upgrade pending")
    finally:
        nc.occ("config:system:set", "version", "--value", version)


@PART
def test_404_empty_path_is_logged(nc):
    mark = nc.log_mark()
    r = nc.http("GET", "/remote.php")
    assert r.status == 404, (r.status, r.text[:300])
    assert_logged(nc, mark, "/remote.php", r, "404 Path not found, empty path")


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
        mark = nc.log_mark()
        r = nc.http("GET", path, headers=headers)
        assert r.status >= 500, (r.status, r.text[:300])
        found = wait_for_entries(nc, mark, path)
        if not found:  # the xml branch logs through the Sabre plugin, app "webdav"
            found = [e for e in nc.log_since(mark) if path in str(e.get("url", ""))]
        assert found, f"control: nothing logged for {path}: {nc.log_since(mark)}"
    finally:
        nc.occ("config:app:delete", "core", "remote_nctestbroken")
