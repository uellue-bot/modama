"""Helpers of test_p1_loginusername.py: a browser-like web login (cookie session) and
a look into the credentials Nextcloud keeps for external storages. Standard library only."""

import http.cookiejar
import re
import urllib.error
import urllib.parse
import urllib.request

DECRYPT_PHP = (
    "require '/var/www/html/lib/base.php';"
    "echo json_encode(\\OC::$server->getCredentialsManager()->retrieve($argv[1], $argv[2]));"
)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


class WebSession:
    """A user's browser: logs in through the login form and then uses the session cookie."""

    def __init__(self, nc):
        self.base = f"http://127.0.0.1:{nc.web_port}"
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar), _NoRedirect
        )
        self.token = None

    def request(self, method, path, data=None, headers=None):
        req = urllib.request.Request(
            self.base + path, data=data, method=method, headers=headers or {}
        )
        try:
            r = self.opener.open(req, timeout=60)
        except urllib.error.HTTPError as e:
            r = e
        return (
            r.status if hasattr(r, "status") else r.code,
            r.read().decode("utf-8", "replace"),
            r,
        )

    def _token(self, html):
        m = re.search(r'data-requesttoken="([^"]+)"', html)
        return m.group(1) if m else None

    def login(self, login_name, password, remember=False):
        """Log in through the form with what a user types; returns the HTTP status of the POST."""
        status, html, _ = self.request("GET", "/login")
        token = self._token(html)
        assert token, f"no request token on the login page ({status})"
        body = urllib.parse.urlencode(
            {
                "user": login_name,
                "password": password,
                "timezone": "UTC",
                "timezone_offset": "0",
                **({"remember_login": "1"} if remember else {}),
                "requesttoken": token,
            }
        ).encode()
        status, html, resp = self.request(
            "POST",
            "/login",
            body,
            {"Content-Type": "application/x-www-form-urlencoded"},
        )
        if status in (301, 302, 303):
            # a page of the logged-in session gives the token for DAV requests
            _, page, _ = self.request("GET", "/apps/files/")
            self.token = self._token(page)
        return status

    def remembered_copy(self):
        """A new browser that only holds the "remember me" cookies (nc_*) of this one:
        the PHP session is gone, as after closing the browser."""
        other = WebSession.__new__(WebSession)
        other.base, other.token = self.base, None
        other.jar = http.cookiejar.CookieJar()
        for c in self.jar:
            if c.name.startswith("nc_"):
                other.jar.set_cookie(c)
        other.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(other.jar), _NoRedirect
        )
        return other

    def open_files_app(self):
        """Visit the files app (this is where a remembered login takes place); returns the status."""
        status, page, _ = self.request("GET", "/apps/files/")
        self.token = self._token(page)
        return status

    def dav(self, method, path, headers=None, data=None):
        h = {
            "requesttoken": self.token or "",
            "OCS-APIREQUEST": "true",
            **(headers or {}),
        }
        status, text, _ = self.request(method, "/remote.php/dav" + path, data, h)
        return status, text


def stored_credentials(nc, uid, identifier="password::loginname/username"):
    """What Nextcloud's credentials manager holds for `uid` under `identifier`, decrypted,
    or None. The table is oc_storages_credentials (column "user", "identifier"); its values
    are encrypted with the instance secret, so they are read through the credentials manager
    inside the container."""
    import json

    out = nc.compose(
        "exec",
        "-T",
        "-u",
        "www-data",
        "nextcloud",
        "php",
        "-r",
        DECRYPT_PHP,
        "--",
        uid,
        identifier,
    ).stdout.strip()
    return json.loads(out) if out else None


def credential_rows(nc, uid):
    """Identifiers of the rows in oc_storages_credentials of a user."""
    return [
        r[0]
        for r in nc.sql(
            f"select identifier from oc_storages_credentials where \"user\" = '{uid}'"
        )
    ]
