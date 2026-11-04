"""P2: a back-end hiccup (HTTP 500 or 502) on one path must not take the external storage offline.

Stock Nextcloud turns a 500 or 502 of a WebDAV back-end into StorageNotAvailableException,
which marks the whole storage offline for a while (oc_storages.available, last_checked), for
every user. Our back-end serves one central storage for all users, so that is a denial of
service. Tracker #13 and #35. Part: patches/20-dav-errors.patch.

What the tests assert is what the USER (and a sync client) gets, in `check_usable`:

* the faulty change is refused (>= 400) but not with 503: a 503 tells a sync client that the
  whole server is down, and it backs off for everything, not only for this path;
* the home folder and the storage root can be listed (207), the user's other files can be read;
* a persistent fault on one path leaves the other paths working;
* after the back-end recovers, the storage works at once, for reading and for writing.

`oc_storages.available` is only a diagnostic in the failure message. Whether the back-end really
answered the faulty request (the situation each test is about) is checked last: if it did not,
the test skips (inconclusive) instead of passing or failing.

Controls (GET/PUT, 403, 401) carry no part marker: they pass on every variant.
Every test uses its own user, mount point and back-end user, so that an offline state cannot leak.
"""

import re
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from urllib.parse import unquote

import pytest

PW = "Dav-errors-pw-2026-xyz"
ISSUE = "#13/#35: back-end error ({what}) takes the external storage offline"
# Distinctive contents, so that "the right file was read" cannot be satisfied by an error page
CONTENT = {
    "/bad.txt": "content-of-bad-1a4f",
    "/bad/x.txt": "content-of-badx-6e2c",
    "/good.txt": "content-of-good-3c8e",
    "/dir/inner.txt": "content-of-inner-7h2q",
}
TREE = {**CONTENT, "/bad/": None, "/dir/": None}
# What a sync client asks for when it looks at a folder
SYNC_PROPFIND = (
    b'<?xml version="1.0"?><d:propfind xmlns:d="DAV:" xmlns:oc="http://owncloud.org/ns">'
    b"<d:prop><d:resourcetype/><d:getlastmodified/><d:getcontentlength/><d:getetag/>"
    b"<oc:id/><oc:size/><oc:permissions/></d:prop></d:propfind>"
)


@dataclass
class Case:
    nc: object
    user: str
    mount: str
    backend_user: str

    @property
    def base(self):
        return f"/files/{self.user}/{self.mount}"

    def dav(self, method, path, **kw):
        return self.nc.dav(self.user, PW, method, self.base + path, **kw)

    def propfind(self, path="/", depth="1", home=False):
        target = f"/files/{self.user}/" if home else self.base + path
        return self.nc.dav(
            self.user,
            PW,
            "PROPFIND",
            target,
            headers={"Depth": depth},
            body=SYNC_PROPFIND,
        )

    def availability(self):
        """Diagnostic only: what oc_storages says about this storage (format- and DB-specific)."""
        try:
            rows = self.nc.sql(
                "select available, last_checked from oc_storages "
                f"where id like 'webdav::{self.backend_user}@%'"
            )
        except Exception as e:  # a diagnostic must never fail a test
            return f"oc_storages not readable ({type(e).__name__})"
        if not rows:
            return "oc_storages row not found"
        return f"oc_storages.available={rows[0][0]!r}"

    def destination(self, name):
        return f"http://127.0.0.1:{self.nc.web_port}/remote.php/dav{self.base}/{name}"


def _setup(nc, stub, name):
    user = f"de_{name}"
    nc.create_user(user, PW)
    backend_user = f"be_{uuid.uuid4().hex[:8]}"
    mount = f"De{name}"
    nc.add_storage(f"/{mount}", config={"user": backend_user, "password": "test"})
    stub.seed(TREE)
    return Case(nc, user, mount, backend_user)


def _warm(case):
    """Let Nextcloud see the tree, so that later requests hit the back-end only for the operation."""
    for folder in ("/", "/dir/", "/bad/"):
        case.dav("PROPFIND", folder, headers={"Depth": "1"})
    case.dav("GET", "/good.txt")


def hrefs(response):
    return [unquote(h) for h in re.findall(r"<d:href>([^<]*)</d:href>", response.text)]


def check_usable(case, what, *, readable=("/dir/inner.txt",)):
    """What the user (and a sync client) needs while and after the back-end misbehaved."""
    issue = f"{ISSUE.format(what=what)} [{case.availability()}]"
    home = case.propfind(home=True)
    assert home.status != 503, (
        f"{issue}: PROPFIND of the home folder answers 503: a sync client takes the whole "
        "server for down"
    )
    assert home.status == 207, f"{issue}: listing the home folder answers {home.status}"
    assert f"/remote.php/dav{case.base}/" in hrefs(home), (
        f"{issue}: the storage is missing from the home folder: {hrefs(home)}"
    )
    root = case.propfind()
    assert root.status != 503, (
        f"{issue}: PROPFIND of the storage root answers 503: a sync client takes the whole "
        "server for down"
    )
    assert root.status == 207, (
        f"{issue}: listing the storage root answers {root.status} ({root.text[:200]!r})"
    )
    listed = hrefs(root)
    for name in ("/dir/", "/good.txt"):
        assert f"/remote.php/dav{case.base}{name}" in listed, (
            f"{issue}: {name} is missing from the listing of the storage root: {listed}"
        )
    for path in readable:
        got = case.dav("GET", path)
        assert (got.status, got.body) == (200, CONTENT[path].encode()), (
            f"{issue}: reading {path} answers {got.status} {got.body[:80]!r}"
        )


@contextmanager
def back_end_answered(stub, mark, method, status):
    """The situation of the test: the back-end really answered `status` to a `method` request
    since `mark`. Checked last: if it did not (a failed assertion inside included), skip,
    because then the test cannot tell anything about the patch part."""

    def happened():
        return any(
            q["method"] == method and q["status"] == status for q in stub.requests(mark)
        )

    try:
        yield
    except AssertionError:
        if not happened():
            pytest.skip(f"the back-end never answered {status} to a {method}")
        raise
    if not happened():
        pytest.skip(f"the back-end never answered {status} to a {method}")


def refused_but_not_503(response, what):
    assert response.status >= 400, (
        f"{what} must not look successful, got {response.status}"
    )
    assert response.status != 503, (
        f"{ISSUE.format(what=what)}: the user gets 503, a sync client takes the whole server "
        "for down"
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
    case = _setup(nc, stub, f"{op.lower()}{status}")
    _warm(case)
    stub.rule(method=op, path="*", status=status)
    method, path, headers = MUTATIONS[op]
    headers = {k: case.destination(v) for k, v in headers.items()}
    smark = stub.mark()
    with back_end_answered(stub, smark, method, status):
        r = case.dav(method, path, headers=headers)
        refused_but_not_503(r, f"{status} to {op}")
        stub.clear_rules()  # the back-end recovers
        check_usable(case, f"{status} to {op}")


@pytest.mark.part("dav-errors")
@pytest.mark.parametrize("status", [500, 502])
def test_backend_5xx_on_checking_a_folder_does_not_take_the_storage_offline(
    nc, stub, status
):
    """Listing a folder checks it at the back-end first (filesystem_check_changes)."""
    case = _setup(nc, stub, f"check{status}")
    _warm(case)
    stub.rule(method="PROPFIND", path="/dir", status=status)
    smark = stub.mark()
    with back_end_answered(stub, smark, "PROPFIND", status):
        r = case.dav("PROPFIND", "/dir/", headers={"Depth": "1"}, body=SYNC_PROPFIND)
        assert r.status != 503, (
            f"{ISSUE.format(what=f'{status} to PROPFIND of a folder')}: the user gets 503, a "
            "sync client takes the whole server for down"
        )
        stub.clear_rules()
        check_usable(case, f"{status} to PROPFIND of a folder")


@pytest.mark.part("dav-errors")
def test_a_single_500_hiccup_is_forgotten(nc, stub):
    """One failed MKCOL; the user retries and it works, for all users of the storage."""
    case = _setup(nc, stub, "hiccup")
    _warm(case)
    stub.rule(method="MKCOL", path="*", status=500, times=1)
    smark = stub.mark()
    with back_end_answered(stub, smark, "MKCOL", 500):
        first = case.dav("MKCOL", "/newdir")
        refused_but_not_503(first, "a single 500 to MKCOL")
        other = nc.create_user("de_other", PW)
        retry = nc.dav(other, PW, "MKCOL", f"/files/{other}/{case.mount}/newdir")
        assert retry.status == 201, (
            f"{ISSUE.format(what='a single 500 to MKCOL')}: the retry of another user "
            f"answers {retry.status} [{case.availability()}]"
        )
        assert "/newdir/" in stub.tree()
        check_usable(case, "a single 500 to MKCOL")


@pytest.mark.part("dav-errors")
def test_the_storage_accepts_changes_at_once_when_the_backend_recovers(nc, stub):
    """The back-end fails for a while and is back: the same user reads, creates, writes and
    deletes at once, with no waiting for a retry interval."""
    case = _setup(nc, stub, "recover")
    _warm(case)
    stub.rule(method="MKCOL", path="*", status=500)
    stub.rule(method="DELETE", path="*", status=500)
    smark = stub.mark()
    with back_end_answered(stub, smark, "MKCOL", 500):
        refused_but_not_503(case.dav("MKCOL", "/newdir"), "500 to MKCOL")
        refused_but_not_503(case.dav("DELETE", "/bad.txt"), "500 to DELETE")
        stub.clear_rules()  # the back-end is back
        issue = ISSUE.format(what="500 to MKCOL and DELETE, then recovery")
        made = case.dav("MKCOL", "/newdir")
        assert made.status == 201, (
            f"{issue}: creating a folder after the recovery answers {made.status} "
            f"[{case.availability()}]"
        )
        put = case.dav("PUT", "/new.txt", body=b"written-after-recovery-5r8t")
        assert put.status in (201, 204), f"{issue}: writing answers {put.status}"
        deleted = case.dav("DELETE", "/bad.txt")
        assert deleted.status in (200, 204), (
            f"{issue}: deleting answers {deleted.status}"
        )
        tree = stub.tree()
        assert "/newdir/" in tree and "/new.txt" in tree and "/bad.txt" not in tree, (
            f"{issue}: the back-end does not have the changes: {sorted(tree)}"
        )
        check_usable(case, "500 to MKCOL and DELETE, then recovery")


@pytest.mark.part("dav-errors")
def test_a_persistent_fault_on_one_path_leaves_the_other_paths_working(nc, stub):
    """The back-end keeps failing for changes below /bad (it never recovers while the test
    runs), and the user retries. Everything else in the storage keeps working."""
    case = _setup(nc, stub, "persist")
    _warm(case)
    stub.rule(method="MKCOL", path="/bad/*", status=500)
    stub.rule(method="DELETE", path="/bad/x.txt", status=500)
    smark = stub.mark()
    with back_end_answered(stub, smark, "MKCOL", 500):
        for attempt in range(2):
            refused_but_not_503(
                case.dav("MKCOL", "/bad/sub"),
                f"persistent 500 to MKCOL (try {attempt})",
            )
            refused_but_not_503(
                case.dav("DELETE", "/bad/x.txt"),
                f"persistent 500 to DELETE (try {attempt})",
            )
            check_usable(case, "a persistent 500 below /bad")
        # the rules are still in force: other paths accept changes
        issue = ISSUE.format(what="a persistent 500 below /bad")
        made = case.dav("MKCOL", "/elsewhere")
        assert made.status == 201, (
            f"{issue}: creating a folder elsewhere answers {made.status} [{case.availability()}]"
        )
        put = case.dav("PUT", "/dir/new.txt", body=b"written-elsewhere-8w1n")
        assert put.status in (201, 204), (
            f"{issue}: writing elsewhere answers {put.status}"
        )
        # and the broken path did not get a half-done change
        assert "/bad/sub/" not in stub.tree() and "/bad/x.txt" in stub.tree()


@pytest.mark.parametrize("op", ["GET", "PUT"])
def test_backend_500_on_read_or_write_of_a_file_leaves_the_storage_online(nc, stub, op):
    """Control: stock already handles these (they do not go through convertException)."""
    case = _setup(nc, stub, f"rw{op.lower()}")
    _warm(case)
    stub.rule(method=op, path="*", status=500)
    if op == "GET":
        r = case.dav("GET", "/good.txt")
    else:
        r = case.dav("PUT", "/new.txt", body=b"data")
    assert r.status >= 400
    stub.clear_rules()
    check_usable(case, f"500 to {op}")


# What an operator needs ------------------------------------------------------
def _cause_text(entry):
    return f"{entry.get('message')} {entry.get('exception')}"


@pytest.mark.part("dav-errors")
@pytest.mark.parametrize("status", [500, 502])
def test_an_operator_can_find_the_cause_of_a_backend_5xx_in_the_log(nc, stub, status):
    """The user is told only 'forbidden' (or nothing). The operator must be able to see that
    the back-end said `status`: an entry of level warning or worse in nextcloud.log. Which
    app logs it and at which level is not part of the requirement."""
    case = _setup(nc, stub, f"log{status}")
    _warm(case)
    phrase = {500: "Internal Server Error", 502: "Bad Gateway"}[status]
    stub.rule(method="MKCOL", path="*", status=status)
    smark, lmark = stub.mark(), nc.log_mark()
    with back_end_answered(stub, smark, "MKCOL", status):
        case.dav("MKCOL", "/newdir")
        entries = nc.log_since(lmark)
        found = [
            e for e in entries if e.get("level", 0) >= 2 and phrase in _cause_text(e)
        ]
        assert found, (
            f"{ISSUE.format(what=f'{status} to MKCOL')}: nothing at level >= 2 in nextcloud.log "
            f"says what the back-end answered ({phrase!r}); entries of the request: "
            + repr(
                [
                    (e.get("level"), e.get("app"), str(e.get("message"))[:70])
                    for e in entries
                ]
            )
        )


# Controls --------------------------------------------------------------------
def test_control_403_is_forbidden_and_the_storage_stays_online(nc, stub):
    """Stock already handles 403 (ForbiddenException); shows that the harness works."""
    case = _setup(nc, stub, "c403")
    _warm(case)
    stub.rule(method="MKCOL", path="*", status=403)
    r = case.dav("MKCOL", "/newdir")
    assert r.status == 403, r.text
    stub.clear_rules()
    check_usable(case, "403 to MKCOL")


def test_control_401_is_still_an_invalid_storage_not_forbidden(nc, stub):
    """A wrong password at the back-end is handled as before: not a 403, not a success."""
    case = _setup(nc, stub, "c401")
    _warm(case)
    stub.auth(password="changed-at-the-backend")
    r = case.dav("MKCOL", "/newdir")
    print("401 control:", r.status, r.text[:200])
    assert r.status not in (201, 403), r.status
    assert "/newdir/" not in stub.tree()
