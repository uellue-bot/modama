"""P2: a back-end error (HTTP 500 or 502) must not take the external storage offline for long.

Stock Nextcloud turns a 500 or 502 of a WebDAV back-end into StorageNotAvailableException,
which marks the whole storage offline for ten minutes (oc_storages.available, last_checked;
RECHECK_TTL_SEC), for every user. Our back-end serves one central storage for all users, so
that is a denial of service. Tracker #13 and #35. Part: patches/20-dav-errors.patch.

What the user (and a sync client) may get for a back-end answer, and for how long:

* 500 (WSGIDAV answers 500 for a permission problem): that one request is refused (>= 400)
  but not with 503, which tells a sync client that the whole server is down; the storage is
  usable at once, the home folder and the storage root can be listed (207), the other files
  can be read, a persistent fault on one path leaves the other paths working;
* 502 (the gateway: the back-end is down): the storage may be offline, 503 inside it, while
  the home folder stays listable with the storage in it; and it is back within seconds of the
  back-end, not ten minutes: the part makes the delay a system value
  (`external_storage.availability_delay`, the deployment's `nextcloud-config.json` sets it),
  and Nextcloud tries again after about twice that.
* A total outage is never taken for "the files are gone": the file ids stay, the shares into
  the storage keep working. (The revision of the part before 2026-11-05 ignored a 502, and
  the scanner then forgot the files, with every share into the storage.)

`oc_storages.available` is only a diagnostic in the failure message. Whether the back-end really
answered the faulty request (the situation each test is about) is checked last: if it did not,
the test skips (inconclusive) instead of passing or failing.

Controls (GET/PUT, 403, 401) carry no part marker: they pass on every variant.
Every test uses its own user, mount point and back-end user, so that an offline state cannot leak.
"""

import re
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from urllib.parse import quote, unquote, urlencode

import pytest

from nctest import prodconfig

PW = "Dav-errors-pw-2026-xyz"
ISSUE = "#13/#35: back-end error ({what}) takes the external storage offline"
# Seconds within which the storage must be back after a 502: twice the configured delay
# (see the part's header) and a margin; stock's ten minutes fail this.
AVAILABILITY_DELAY = prodconfig.system_and_apps_config()["system"].get(
    "external_storage.availability_delay", 600
)
BACK_WITHIN = 2 * AVAILABILITY_DELAY + 10
# How long the user may be without the storage, per back-end status
GRACE = {500: 0, 502: BACK_WITHIN}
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


def _setup(nc, stub, name, **options):
    user = f"de_{name}"
    nc.create_user(user, PW)
    backend_user = f"be_{uuid.uuid4().hex[:8]}"
    mount = f"De{name}"
    nc.add_storage(
        f"/{mount}", config={"user": backend_user, "password": "test"}, options=options
    )
    stub.seed(TREE)
    return Case(nc, user, mount, backend_user)


def _warm(case):
    """Let Nextcloud see the tree, so that later requests hit the back-end only for the operation."""
    for folder in ("/", "/dir/", "/bad/"):
        case.dav("PROPFIND", folder, headers={"Depth": "1"})
    case.dav("GET", "/good.txt")


def hrefs(response):
    return [unquote(h) for h in re.findall(r"<d:href>([^<]*)</d:href>", response.text)]


def check_home(case, issue):
    """The home folder is listable, with the storage in it, whatever the back-end does."""
    home = case.propfind(home=True)
    assert home.status != 503, (
        f"{issue}: PROPFIND of the home folder answers 503: a sync client takes the whole "
        "server for down"
    )
    assert home.status == 207, f"{issue}: listing the home folder answers {home.status}"
    assert f"/remote.php/dav{case.base}/" in hrefs(home), (
        f"{issue}: the storage is missing from the home folder: {hrefs(home)}"
    )


def check_usable(case, what, *, readable=("/dir/inner.txt",), back_within=0):
    """What the user (and a sync client) needs while and after the back-end misbehaved.
    With `back_within`, the storage root may answer 503 for that many seconds first."""
    issue = f"{ISSUE.format(what=what)} [{case.availability()}]"
    check_home(case, issue)
    deadline = time.monotonic() + back_within
    while True:
        root = case.propfind()
        if root.status != 503 or time.monotonic() > deadline:
            break
        time.sleep(1)
    assert root.status != 503, f"{issue}: PROPFIND of the storage root answers 503" + (
        f" for more than {back_within} s"
        if back_within
        else ": a sync client takes the whole server for down"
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


def refused(response, what, status=500):
    """The user's request failed. After a 500 not with 503 (the storage is not offline); after
    a 502 the storage may be offline, so 503 is what the user gets then."""
    assert response.status >= 400, (
        f"{what} must not look successful, got {response.status}"
    )
    if status == 500:
        assert response.status != 503, (
            f"{ISSUE.format(what=what)}: the user gets 503, a sync client takes the whole "
            "server for down"
        )


MUTATIONS = {
    "MKCOL": ("MKCOL", "/newdir", {}),
    "DELETE": ("DELETE", "/good.txt", {}),
    "MOVE": ("MOVE", "/good.txt", {"Destination": "moved.txt"}),
}


@pytest.mark.part("dav-errors")
@pytest.mark.parametrize("status", [500, 502])
@pytest.mark.parametrize("op", list(MUTATIONS))
def test_backend_5xx_on_a_change_leaves_the_storage_usable(nc, stub, op, status):
    """A 500: the change is refused, nothing else. A 502: the storage is back within seconds."""
    case = _setup(nc, stub, f"{op.lower()}{status}")
    _warm(case)
    stub.rule(method=op, path="*", status=status)
    method, path, headers = MUTATIONS[op]
    headers = {k: case.destination(v) for k, v in headers.items()}
    smark = stub.mark()
    with back_end_answered(stub, smark, method, status):
        r = case.dav(method, path, headers=headers)
        refused(r, f"{status} to {op}", status)
        stub.clear_rules()  # the back-end recovers
        check_usable(case, f"{status} to {op}", back_within=GRACE[status])


@pytest.mark.part("dav-errors")
@pytest.mark.parametrize("status", [500, 502])
def test_backend_5xx_on_checking_a_folder_leaves_the_storage_usable(nc, stub, status):
    """Listing a folder checks it at the back-end first (filesystem_check_changes)."""
    case = _setup(nc, stub, f"check{status}")
    _warm(case)
    stub.rule(method="PROPFIND", path="/dir", status=status)
    smark = stub.mark()
    with back_end_answered(stub, smark, "PROPFIND", status):
        r = case.dav("PROPFIND", "/dir/", headers={"Depth": "1"}, body=SYNC_PROPFIND)
        if status == 500:
            assert r.status != 503, (
                f"{ISSUE.format(what='500 to PROPFIND of a folder')}: the user gets 503, a "
                "sync client takes the whole server for down"
            )
        stub.clear_rules()
        check_usable(
            case, f"{status} to PROPFIND of a folder", back_within=GRACE[status]
        )


@pytest.mark.part("dav-errors")
def test_a_single_500_hiccup_is_forgotten(nc, stub):
    """One failed MKCOL; the user retries and it works, for all users of the storage."""
    case = _setup(nc, stub, "hiccup")
    _warm(case)
    stub.rule(method="MKCOL", path="*", status=500, times=1)
    smark = stub.mark()
    with back_end_answered(stub, smark, "MKCOL", 500):
        first = case.dav("MKCOL", "/newdir")
        refused(first, "a single 500 to MKCOL")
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
        refused(case.dav("MKCOL", "/newdir"), "500 to MKCOL")
        refused(case.dav("DELETE", "/bad.txt"), "500 to DELETE")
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
            refused(
                case.dav("MKCOL", "/bad/sub"),
                f"persistent 500 to MKCOL (try {attempt})",
            )
            refused(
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


# A total outage ----------------------------------------------------------------
def share(nc, case, path, *, with_user=None):
    """Share `path` of the storage: with a user, or as a public link (returns its token)."""
    data = {"path": f"/{case.mount}{path}"}
    data.update(
        {"shareType": 0, "shareWith": with_user, "permissions": 1}
        if with_user
        else {"shareType": 3}
    )
    r = nc.http(
        "POST",
        "/ocs/v2.php/apps/files_sharing/api/v1/shares?format=json",
        body=urlencode(data).encode(),
        headers={
            "OCS-APIREQUEST": "true",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        auth=(case.user, PW),
    )
    assert r.status == 200, f"sharing {path} failed: {r.status} {r.text[:200]}"
    return re.search(r'"token":"([^"]*)"', r.text).group(1) if not with_user else None


def file_ids(response):
    """href -> oc:id of a PROPFIND answer (the id by which a sync client knows a file)."""
    ids = {}
    for block in response.text.split("<d:response>")[1:]:
        href = re.search(r"<d:href>([^<]*)</d:href>", block)
        fileid = re.search(r"<oc:id>([^<]*)</oc:id>", block)
        if href and fileid:
            ids[unquote(href.group(1))] = fileid.group(1)
    return ids


def link_content(nc, token, name):
    """The content of a file behind a public link: 23 serves it at public.php/webdav/<name>
    (the token as the user), 35 at public.php/dav/files/<token>/<name>."""
    for path, auth in (
        (f"/public.php/dav/files/{token}/{quote(name)}", None),
        (f"/public.php/webdav/{quote(name)}", (token, "")),
    ):
        r = nc.http("GET", path, auth=auth)
        if r.status == 200 and not r.body.startswith(b"This is the WebDAV interface"):
            return r.body
    return f"not served ({r.status})"


def _outage(case, stub, sharee=None):
    """The back-end is down (the gateway answers 502 to everything) while the owner, a sync
    client and the sharee keep doing what they do: list, read, delete a file, create a
    folder. Returns the stub's mark."""
    stub.rule(method="*", path="*", status=502)
    smark = stub.mark()
    for _ in range(2):
        case.propfind(home=True)
        case.propfind("/")
        case.propfind("/dir/")
        case.dav("GET", "/dir/inner.txt")
        case.dav("DELETE", "/dir/inner.txt")
        case.dav("MKCOL", "/newdir")
        if sharee:
            case.nc.dav(
                sharee, PW, "PROPFIND", f"/files/{sharee}/dir/", headers={"Depth": "1"}
            )
    return smark


def _outage_setup(nc, stub, name):
    """A storage as in production: sharing on, the tree only partly scanned (the root and
    /dir/ listed, /bad/ never), /dir and /dir/inner.txt shared with a user and as links."""
    case = _setup(nc, stub, name, enable_sharing="true")
    case.dav("PROPFIND", "/", headers={"Depth": "1"})
    case.dav("PROPFIND", "/dir/", headers={"Depth": "1"})
    sharee = nc.create_user(f"de_{name}_sharee", PW)
    share(nc, case, "/dir", with_user=sharee)
    share(nc, case, "/dir/inner.txt", with_user=sharee)
    tokens = (share(nc, case, "/dir"), share(nc, case, "/dir/inner.txt"))
    return case, sharee, tokens


def _check_shares(nc, case, sharee, tokens, issue):
    """The sharee reads the shared folder's file and the shared file; the links serve."""
    want = CONTENT["/dir/inner.txt"].encode()
    for path in (f"/files/{sharee}/dir/inner.txt", f"/files/{sharee}/inner.txt"):
        got = nc.dav(sharee, PW, "GET", path)
        assert (got.status, got.body) == (200, want), (
            f"{issue}: the sharee reads {path}: {got.status} {got.body[:80]!r}"
        )
    for token, name in zip(tokens, ("inner.txt", "")):
        assert link_content(nc, token, name) == want, (
            f"{issue}: the public link of {'the folder' if name else 'the file'} is gone"
        )


@pytest.mark.part("dav-errors")
def test_a_total_outage_does_not_make_nextcloud_forget_the_files(nc, stub):
    """What Nextcloud knows about the storage survives an outage of the back-end: the file
    ids stay (a sync client knows files by them, a share points at one), the shares of a
    folder and of a file still work, and nothing was invented (a folder created while the
    back-end was down does not exist). The revision of the part before 2026-11-05 dropped
    the cache row of a file deleted during the outage (the user was told 500) and kept a row
    for the folder (405), on 23; on 35 it dropped the storage's whole cache on the first
    listing of a folder below a partly scanned root. (The delay is not this test's point:
    the storage is marked available again by hand, as the recheck does after it.)"""
    case, sharee, tokens = _outage_setup(nc, stub, "outage")
    before = file_ids(case.propfind("/dir/"))
    assert len(before) == 2, before
    issue = ISSUE.format(what="a total outage")
    _check_shares(nc, case, sharee, tokens, "before the outage")
    smark = _outage(case, stub, sharee)
    with back_end_answered(stub, smark, "PROPFIND", 502):
        check_home(case, issue)
        stub.clear_rules()  # the back-end is back
        nc.sql(
            "update oc_storages set available = 1, last_checked = 0 "
            f"where id like 'webdav::{case.backend_user}@%'"
        )
        check_usable(case, "a total outage")
        after = file_ids(case.propfind("/dir/"))
        assert after == before, (
            f"{issue}: the files were forgotten and found again as new: {before} -> {after}"
        )
        listed = hrefs(case.propfind())
        assert f"/remote.php/dav{case.base}/newdir/" not in listed, (
            f"{issue}: a folder that the back-end never created is listed: {listed}"
        )
        _check_shares(nc, case, sharee, tokens, issue)


@pytest.mark.part("dav-errors")
def test_the_storage_is_back_within_seconds_after_a_total_outage(nc, stub):
    """After the outage the storage is back for the owner and the sharee within BACK_WITHIN
    seconds, without anybody doing anything: stock keeps it offline for ten minutes."""
    case, sharee, tokens = _outage_setup(nc, stub, "outageback")
    smark = _outage(case, stub, sharee)
    with back_end_answered(stub, smark, "PROPFIND", 502):
        stub.clear_rules()  # the back-end is back
        started = time.monotonic()
        check_usable(case, "a total outage", back_within=BACK_WITHIN)
        _check_shares(
            nc,
            case,
            sharee,
            tokens,
            f"{time.monotonic() - started:.0f} s after the outage",
        )
        print(f"storage back {time.monotonic() - started:.0f} s after the back-end")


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
