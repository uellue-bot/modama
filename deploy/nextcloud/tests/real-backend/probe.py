#!/usr/bin/env python3
"""Confirm the situations of the patch tests P2, P3 and P4 against the real back-end.

The patch tests (../test_p2_dav_errors.py, test_p3_forbidden_delete.py,
test_p4_sabre_forbidden.py) run against a WebDAV stub that answers 403 or 5xx on demand.
This probe builds the same situations on the real file system behind WSGIDAV in the test
deployment (deploy/uptest.sh; Nextcloud is the production image, 23.0.3 with all patch
parts) and records two things:

1. the raw answers of the back-end (nginx `webdav` -> gunicorn -> WSGIDAV, which impersonates
   the PAM user per request) to alice: status, whether there is a Content-Length, the body;
2. what alice gets through Nextcloud in the same situations, checked the way the tests do.

Situations (under /adhoc/rb in the back-end):
  P4  a folder of bob (mode 700) next to alice's files, also two levels down; a file of
      bob that alice may not read (600) in a folder she may read;
  P3  a folder of bob that alice may list and read but not write to (755): her DELETE and
      MOVE of a file in it are refused;
  P2  the back-end is stopped (docker compose stop webdav-backend): nginx answers 502;
  #154 a file name that is not valid UTF-8.

Run from anywhere, with the test deployment up:  python3 probe.py [--keep]
Standard library only. Prints a Markdown report; --keep leaves the files in the back-end.
"""

import argparse
import base64
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[3]
BACKEND = "http://localhost:8081"  # nginx `webdav` in front of WSGIDAV
NEXTCLOUD = "http://localhost:1890/nextcloud"
ALICE, PASSWORD = "alice", "testpassword"
ROOT = "/var/wsgidav-root/adhoc/rb"
MOUNT = "ER-C-Data/adhoc/rb"
SECRET, DEEP = "SECRET-7q9z-private", "SECRET-5m2d-deep"
LOCKED = "sealed-content-8f3k"

SETUP = f"""
set -e
R={ROOT}
rm -rf $R
mkdir -p $R/public $R/private $R/x/y/z $R/locked $R/weird
echo -n content-of-a-1f3k > $R/public/a.txt
echo -n {SECRET} > $R/private/secret.txt
echo -n content-of-ok-4k1w > $R/x/ok.txt
echo -n {DEEP} > $R/x/y/z/deep.txt
echo -n {LOCKED} > $R/locked/locked.txt
echo -n unreadable-content-3n8p > $R/locked/unreadable.txt
echo -n other-content-2b7m > $R/other.txt
echo -n raw-delete-me > $R/raw-del.txt
echo -n content-of-top-9d6c > $R/top.txt
printf 'weird' > "$R/weird/$(printf 'bad\\377name.txt')"
chown -R alice:iff $R
chown -R bob:iff $R/private $R/x/y/z $R/locked
chmod 700 $R/private $R/x/y/z
chmod 755 $R/locked
chmod 644 $R/locked/locked.txt
chmod 600 $R/locked/unreadable.txt
"""


def compose(*args, check=True, input=None):
    return subprocess.run(
        ["docker", "compose", *args],
        cwd=DEPLOY,
        capture_output=True,
        text=True,
        check=check,
        input=input,
    )


def backend_sh(script):
    return compose("exec", "-T", "webdav-backend", "sh", "-c", script)


def occ(*args, check=True):
    # the tree is at /var/www/html, or at /usr/src/nextcloud in the read-only image; as
    # www-data with the container's environment (sudo would drop NC_config_is_read_only)
    script = (
        'for o in /usr/src/nextcloud/occ /var/www/html/occ; do [ -f "$o" ] && '
        'exec php -d memory_limit=-1 "$o" "$@"; done; exit 1'
    )
    return compose(
        "exec",
        "-T",
        "-u",
        "www-data",
        "nextcloud",
        "sh",
        "-c",
        script,
        "--",
        *args,
        check=check,
    )


class Answer:
    def __init__(self, status, headers, body):
        self.status, self.headers, self.body = status, headers, body

    @property
    def text(self):
        return self.body.decode("utf-8", errors="replace")

    def shape(self):
        cl = self.headers.get("Content-Length")
        te = self.headers.get("Transfer-Encoding")
        ct = self.headers.get("Content-Type", "")
        body = re.sub(r"\s+", " ", self.text)[:90]
        return (
            f"{self.status}; Content-Length {cl if cl is not None else 'absent'}"
            f"{' (chunked)' if te else ''}; {ct.split(';')[0] or 'no type'}; body {body!r}"
        )


def http(method, url, body=None, headers=None, auth=(ALICE, PASSWORD), timeout=120):
    req = urllib.request.Request(url, data=body, method=method)
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    if auth:
        token = base64.b64encode(f"{auth[0]}:{auth[1]}".encode()).decode()
        req.add_header("Authorization", f"Basic {token}")
    opener = urllib.request.build_opener(urllib.request.HTTPRedirectHandler)
    try:
        with opener.open(req, timeout=timeout) as resp:
            return Answer(resp.status, resp.headers, resp.read())
    except urllib.error.HTTPError as e:
        return Answer(e.code, e.headers, e.read())
    except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
        return Answer(0, {}, repr(e).encode())


def raw(method, path, **kw):
    return http(method, BACKEND + path, **kw)


class Nextcloud:
    def __init__(self):
        out = occ("user:list").stdout
        m = re.search(r"- ([0-9a-f-]+): Alice Anderson", out)
        if not m:
            sys.exit("Alice is not a Nextcloud user; was uptest.sh run?")
        self.uid = m.group(1)
        self.files = f"{NEXTCLOUD}/remote.php/dav/files/{self.uid}"
        self.log_lines = self._log_count()

    def dav(self, method, path, **kw):
        return http(method, self.files + path, **kw)

    def propfind(self, path, depth="1"):
        return self.dav("PROPFIND", path, headers={"Depth": depth})

    def names(self, path):
        """The entries of a listing (not the collection itself), or the status if not 207."""
        r = self.propfind(path)
        if r.status != 207:
            return f"status {r.status}"
        hrefs = re.findall(r"<d:href>([^<]*)</d:href>", r.text)
        return sorted(
            urllib.request.unquote(h).rstrip("/").rsplit("/", 1)[-1] for h in hrefs[1:]
        )

    def ids(self, path):
        """name -> oc:id of a listing: what a sync client knows the files by."""
        r = self.dav(
            "PROPFIND",
            path,
            headers={"Depth": "1"},
            body=b'<?xml version="1.0"?><d:propfind xmlns:d="DAV:" '
            b'xmlns:oc="http://owncloud.org/ns"><d:prop><oc:id/></d:prop></d:propfind>',
        )
        if r.status != 207:
            return f"status {r.status}"
        ids = {}
        for block in r.text.split("<d:response>")[1:]:
            href = re.search(r"<d:href>([^<]*)</d:href>", block)
            fileid = re.search(r"<oc:id>([^<]*)</oc:id>", block)
            if href and fileid:
                name = (
                    urllib.request.unquote(href.group(1)).rstrip("/").rsplit("/", 1)[-1]
                )
                ids[name] = fileid.group(1)
        return ids

    def trash(self):
        r = http(
            "PROPFIND",
            f"{NEXTCLOUD}/remote.php/dav/trashbin/{self.uid}/trash",
            headers={"Depth": "1"},
        )
        if r.status != 207:
            return f"status {r.status}"
        hrefs = re.findall(r"<d:href>([^<]*)</d:href>", r.text)
        return sorted(
            urllib.request.unquote(h).rstrip("/").rsplit("/", 1)[-1] for h in hrefs[1:]
        )

    def scan(self, sub):
        occ(
            "files:scan", "--path", f"/{self.uid}/files/{sub}", "--shallow", check=False
        )

    def storages(self):
        out = compose(
            "exec",
            "-T",
            "db",
            "psql",
            "-U",
            "postgres",
            "-d",
            "nextcloud",
            "-tA",
            "-c",
            "select id, available, last_checked from oc_storages where id like 'webdav::%'",
        ).stdout.strip()
        return out or "(no webdav storage row)"

    def _log_count(self):
        out = compose(
            "exec",
            "-T",
            "nextcloud",
            "sh",
            "-c",
            "wc -l < /var/local/nextclouddata/nextcloud.log 2>/dev/null || echo 0",
        ).stdout
        return int(out.strip() or 0)

    def log_since(self, mark):
        out = compose(
            "exec",
            "-T",
            "nextcloud",
            "sh",
            "-c",
            f"tail -n +{mark + 1} /var/local/nextclouddata/nextcloud.log 2>/dev/null",
        ).stdout
        entries = []
        for line in out.splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            entries.append((e.get("level"), e.get("app"), str(e.get("message"))[:100]))
        return entries

    def log_mark(self):
        return self._log_count()


def backend_up(timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if raw("PROPFIND", "/adhoc/", headers={"Depth": "0"}).status == 207:
            return True
        time.sleep(1)
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--keep", action="store_true", help="leave the files in the back-end"
    )
    args = ap.parse_args()
    report = []
    say = report.append

    backend_sh(SETUP)
    nc = Nextcloud()
    occ("trashbin:cleanup", nc.uid, check=False)
    try:
        version = re.search(r"versionstring: (\S+)", occ("status").stdout)
        say(
            "# Real back-end check of P2, P3, P4 (test deployment, Nextcloud "
            f"{version.group(1) if version else '?'} with the patch parts)\n"
        )
        say("## Raw answers of the back-end to alice\n")
        say("| request | answer |\n|---|---|")
        for method, path, hdr in (
            ("PROPFIND", "/adhoc/rb/", {"Depth": "1"}),
            ("PROPFIND", "/adhoc/rb/private/", {"Depth": "0"}),
            ("PROPFIND", "/adhoc/rb/private/", {"Depth": "1"}),
            ("GET", "/adhoc/rb/private/secret.txt", {}),
            ("PROPFIND", "/adhoc/rb/private/secret.txt", {"Depth": "0"}),
            ("HEAD", "/adhoc/rb/private/secret.txt", {}),
            ("PROPFIND", "/adhoc/rb/locked/unreadable.txt", {"Depth": "0"}),
            ("PROPFIND", "/adhoc/rb/x/y/", {"Depth": "1"}),
            ("PROPFIND", "/adhoc/rb/x/y/z/", {"Depth": "1"}),
            ("GET", "/adhoc/rb/x/y/z/deep.txt", {}),
            ("PROPFIND", "/adhoc/rb/locked/", {"Depth": "1"}),
            ("GET", "/adhoc/rb/locked/locked.txt", {}),
            ("GET", "/adhoc/rb/locked/unreadable.txt", {}),
            ("DELETE", "/adhoc/rb/locked/locked.txt", {}),
            # path form: nginx sets Host to webdav:8080 and WSGIDAV insists on the same host
            (
                "MOVE",
                "/adhoc/rb/locked/locked.txt",
                {"Destination": "/adhoc/rb/renamed.txt"},
            ),
            ("MOVE", "/adhoc/rb/top.txt", {"Destination": "/adhoc/rb/locked/top.txt"}),
            ("DELETE", "/adhoc/rb/raw-del.txt", {}),
            ("PROPFIND", "/adhoc/rb/weird/", {"Depth": "1"}),
        ):
            a = raw(method, path, headers=hdr)
            say(f"| {method} {path} {hdr.get('Depth', '')} | {a.shape()} |")
        r = raw("PROPFIND", "/adhoc/rb/", headers={"Depth": "1"})
        say(
            f"\nEntries of /adhoc/rb/ as the back-end lists them: "
            f"{sorted(set(re.findall(r'<D:href>/adhoc/rb/([^<]+)</D:href>', r.text)))}\n"
        )

        say("## P4: refused folders and files, through Nextcloud\n")
        mark = nc.log_mark()
        say(f"- cold cache, listing of rb/: {nc.names(f'/{MOUNT}/')}")
        say(f"- listing of rb/ again (warm): {nc.names(f'/{MOUNT}/')}")
        a = nc.dav("GET", f"/{MOUNT}/public/a.txt")
        say(f"- GET public/a.txt: {a.status} {a.text[:40]!r}")
        a = nc.dav("GET", f"/{MOUNT}/private/secret.txt")
        say(f"- GET private/secret.txt: {a.status}, secret exposed: {SECRET in a.text}")
        say(f"- listing of private/: {nc.names(f'/{MOUNT}/private/')}")
        say(
            f"- listing of x/: {nc.names(f'/{MOUNT}/x/')}; of x/y/: {nc.names(f'/{MOUNT}/x/y/')}; "
            f"of x/y/z/: {nc.names(f'/{MOUNT}/x/y/z/')}"
        )
        a = nc.dav("GET", f"/{MOUNT}/x/y/z/deep.txt")
        say(f"- GET x/y/z/deep.txt: {a.status}, secret exposed: {DEEP in a.text}")
        a = nc.dav("GET", f"/{MOUNT}/locked/unreadable.txt")
        say(
            f"- GET locked/unreadable.txt (600 bob, folder readable): {a.status} {a.text[:60]!r}"
        )
        say(f"- listing of weird/ (invalid UTF-8 name): {nc.names(f'/{MOUNT}/weird/')}")
        say(f"- listing of rb/ after all that: {nc.names(f'/{MOUNT}/')}")
        say(f"- nextcloud.log entries: {nc.log_since(mark)}\n")

        say("## P3: refused delete and move, through Nextcloud\n")
        mark = nc.log_mark()
        say(f"- listing of locked/ before: {nc.names(f'/{MOUNT}/locked/')}")
        a = nc.dav("DELETE", f"/{MOUNT}/locked/locked.txt")
        say(
            f"- DELETE locked/locked.txt: {a.status} {re.sub(r'\\s+', ' ', a.text)[:120]!r}"
        )
        say(f"- listing of locked/ after: {nc.names(f'/{MOUNT}/locked/')}")
        a = nc.dav("GET", f"/{MOUNT}/locked/locked.txt")
        say(f"- GET locked/locked.txt after: {a.status} {a.text[:40]!r}")
        say(f"- trash bin: {nc.trash()}")
        nc.scan(f"{MOUNT}/locked")
        say(f"- listing of locked/ after files:scan: {nc.names(f'/{MOUNT}/locked/')}")
        a = nc.dav("DELETE", f"/{MOUNT}/locked/locked.txt")
        say(
            f"- DELETE again: {a.status}; listing: {nc.names(f'/{MOUNT}/locked/')}; trash: {nc.trash()}"
        )
        a = nc.dav(
            "MOVE",
            f"/{MOUNT}/locked/locked.txt",
            headers={"Destination": f"{nc.files}/moved-from-rb.txt"},
        )
        say(
            f"- MOVE locked/locked.txt to the home: {a.status} {re.sub(r'\\s+', ' ', a.text)[:120]!r}"
        )
        say(
            f"- home has moved-from-rb.txt: {'moved-from-rb.txt' in nc.names('/')}; "
            f"source listed: {'locked.txt' in nc.names(f'/{MOUNT}/locked/')}"
        )
        nc.scan("")
        say(
            f"- home has moved-from-rb.txt after files:scan of the home: {'moved-from-rb.txt' in nc.names('/')}"
        )
        ondisk = compose(
            "exec",
            "-T",
            "nextcloud",
            "sh",
            "-c",
            f"ls /var/local/nextclouddata/{nc.uid}/files/ 2>&1",
        ).stdout.split()
        say(f"- home on disk: {ondisk}")
        a = nc.dav(
            "MOVE",
            f"/{MOUNT}/locked/locked.txt",
            headers={"Destination": f"{nc.files}/{MOUNT}/locked/renamed.txt"},
        )
        say(
            f"- MOVE (rename) within locked/: {a.status} {re.sub(r'\\s+', ' ', a.text)[:120]!r}; "
            f"listing: {nc.names(f'/{MOUNT}/locked/')}"
        )
        a = nc.dav("DELETE", f"/{MOUNT}/other.txt")
        say(
            f"- control, DELETE other.txt (alice's): {a.status}; listing of rb/: {nc.names(f'/{MOUNT}/')}; "
            f"trash: {nc.trash()}"
        )
        say(f"- nextcloud.log entries: {nc.log_since(mark)}\n")

        say("## P2: the back-end is down (502 from nginx), through Nextcloud\n")
        mark = nc.log_mark()
        ids_before = nc.ids(f"/{MOUNT}/")
        compose("stop", "webdav-backend")
        a = raw("MKCOL", "/adhoc/rb/newdir")
        say(f"- raw MKCOL while down: {a.shape()}")
        a = nc.dav("MKCOL", f"/{MOUNT}/newdir")
        say(
            f"- MKCOL rb/newdir while down: {a.status} {re.sub(r'\\s+', ' ', a.text)[:120]!r}"
        )
        a = nc.dav("DELETE", f"/{MOUNT}/top.txt")
        say(f"- DELETE rb/top.txt while down: {a.status}")
        a = nc.propfind("/", "1")
        say(
            f"- PROPFIND of the home while down: {a.status}; ER-C-Data listed: {'ER-C-Data' in nc.names('/')}"
        )
        a = nc.propfind(f"/{MOUNT}/", "1")
        say(f"- PROPFIND of rb/ while down: {a.status}")
        a = nc.propfind("/ER-C-Data/", "0")
        say(f"- PROPFIND depth 0 of the storage root while down: {a.status}")
        a = nc.dav("GET", f"/{MOUNT}/public/a.txt")
        say(f"- GET public/a.txt while down (a file Nextcloud knows): {a.status}")
        say(f"- oc_storages while down: {nc.storages()}")
        compose("start", "webdav-backend")
        say(f"- back-end up again: {backend_up()}")
        a = nc.propfind(f"/{MOUNT}/", "1")
        say(f"- PROPFIND of rb/ right after: {a.status}")
        started = time.monotonic()
        while a.status == 503 and time.monotonic() - started < 120:
            time.sleep(1)
            a = nc.propfind(f"/{MOUNT}/", "1")
        say(
            f"- PROPFIND of rb/ {time.monotonic() - started:.0f} s after the back-end: {a.status} "
            f"(the part sets external_storage.availability_delay, stock waits 600 s and more)"
        )
        ids_after = nc.ids(f"/{MOUNT}/")
        say(
            f"- file ids of rb/ the same as before the outage (shares survive): {ids_after == ids_before}"
            + ("" if ids_after == ids_before else f": {ids_before} -> {ids_after}")
        )
        a = nc.dav("GET", f"/{MOUNT}/public/a.txt")
        say(f"- GET public/a.txt right after: {a.status}")
        a = nc.dav("MKCOL", f"/{MOUNT}/newdir")
        say(f"- MKCOL rb/newdir right after: {a.status}")
        a = nc.dav("PUT", f"/{MOUNT}/newdir/w.txt", body=b"written-after")
        say(f"- PUT rb/newdir/w.txt right after: {a.status}")
        say(f"- oc_storages after: {nc.storages()}")
        say(f"- nextcloud.log entries: {nc.log_since(mark)}")
    finally:
        compose("start", "webdav-backend", check=False)
        if not args.keep:
            backend_sh(f"rm -rf {ROOT}")
            occ("trashbin:cleanup", nc.uid, check=False)
            nc.scan("")
    print("\n".join(report))


if __name__ == "__main__":
    main()
