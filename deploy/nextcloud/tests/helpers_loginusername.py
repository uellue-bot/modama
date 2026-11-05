"""Helpers of test_p1_loginusername.py: a browser-like web login (cookie session) and
a look into the credentials Nextcloud keeps for external storages. Standard library only."""

import http.cookiejar
import json
import re
import urllib.error
import urllib.parse
import urllib.request

import pytest

# Decrypts credentials through the credentials manager, for pairs (user, identifier) given
# as arguments. \OC::$server->getCredentialsManager() is gone in Nextcloud 33, \OCP\Server
# does not exist in 23: use whichever there is.
DECRYPT_PHP = r"""
require '/var/www/html/lib/base.php';
$m = class_exists('OCP\\Server')
    ? \OCP\Server::get(\OCP\Security\ICredentialsManager::class)
    : \OC::$server->getCredentialsManager();
$out = [];
for ($i = 1; $i + 1 < count($argv); $i += 2) {
    $out[] = [$argv[$i], $argv[$i + 1], $m->retrieve($argv[$i], $argv[$i + 1])];
}
echo json_encode($out);
"""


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

    def page_token(self, path, hops=3):
        """(status, token) of a page of the logged-in session, following redirects on
        this host (35 sends /apps/files/ on to /apps/files/files)."""
        for _ in range(hops):
            status, page, resp = self.request("GET", path)
            location = (
                resp.headers.get("Location") if status in (301, 302, 303) else None
            )
            if not location:
                return status, self._token(page)
            path = urllib.parse.urlsplit(location).path or "/"
        return status, None

    def login(self, login_name, password, remember=False):
        """Log in through the form with what a user types; returns the HTTP status of the POST."""
        status, html, _ = self.request("GET", "/login")
        token = self._token(html)
        if not token:
            pytest.skip(f"no request token on the login page ({status}): cannot log in")
        body = urllib.parse.urlencode(
            {
                "user": login_name,
                "password": password,
                "timezone": "UTC",
                "timezone_offset": "0",
                # the field is remember_login up to 23 and rememberme on 35
                **({"remember_login": "1", "rememberme": "1"} if remember else {}),
                "requesttoken": token,
            }
        ).encode()
        status, html, resp = self.request(
            "POST",
            "/login",
            body,
            {
                "Content-Type": "application/x-www-form-urlencoded",
                # 35 refuses a UI login without an Origin of a trusted domain
                "Origin": self.base,
                "Referer": f"{self.base}/login",
            },
        )
        if status in (301, 302, 303):
            # a page of the logged-in session gives the token for DAV requests
            _, self.token = self.page_token("/apps/files/")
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
        status, self.token = self.page_token("/apps/files/")
        return status

    def dav(self, method, path, headers=None, data=None):
        h = {
            "requesttoken": self.token or "",
            "OCS-APIREQUEST": "true",
            **(headers or {}),
        }
        status, text, _ = self.request(method, "/remote.php/dav" + path, data, h)
        return status, text


def decrypted_credentials(nc, pairs=None):
    """[(user, identifier, value)] of oc_storages_credentials, decrypted by Nextcloud's
    credentials manager (all rows, or the given (user, identifier) pairs)."""
    if pairs is None:
        pairs = [
            (r[0], r[1])
            for r in nc.sql('select "user", identifier from oc_storages_credentials')
        ]
    if not pairs:
        return []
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
        *[x for pair in pairs for x in pair],
    ).stdout.strip()
    if not out.startswith("["):
        # the helper itself is broken on this version: a harness error, not a result
        raise RuntimeError(f"credentials manager gave no JSON: {out[:300]!r}")
    return [tuple(x) for x in json.loads(out)]


def stored_credentials(nc, uid, identifier="password::loginname/username"):
    """What the credentials manager holds for `uid` under `identifier`, decrypted, or None."""
    return decrypted_credentials(nc, [(uid, identifier)])[0][2]


def credential_rows(nc, uid):
    """Identifiers of the rows in oc_storages_credentials of a user."""
    return [
        r[0]
        for r in nc.sql(
            f"select identifier from oc_storages_credentials where \"user\" = '{uid}'"
        )
    ]


def external_storage_tables(nc):
    return [
        r[0]
        for r in nc.sql(
            "select tablename from pg_tables "
            "where tablename like 'oc\\_external\\_%' or tablename = 'oc_storages_credentials'"
        )
    ]


def places_holding(nc, secret):
    """Where `secret` is kept in the clear or decryptable in the external-storage tables
    (every oc_external_* table and oc_storages_credentials, of all users): a list of
    descriptions, empty if nowhere. Raw rows are searched as they are stored and the
    credentials are searched decrypted. Skips if the tables cannot be listed (the
    database is not the PostgreSQL of the stack)."""
    tables = external_storage_tables(nc)
    if "oc_storages_credentials" not in tables:
        pytest.skip(f"cannot list the external-storage tables: {tables}")
    found = []
    for table in tables:
        for row in nc.sql(f"select t::text from {table} t"):
            if secret in "|".join(row):
                found.append(f"{table}: {'|'.join(row)[:200]}")
    for user, identifier, value in decrypted_credentials(nc):
        if secret in json.dumps(value):
            found.append(
                f"oc_storages_credentials (decrypted) {user}/{identifier}: {value}"
            )
    return found
