#!/usr/bin/env python3
"""Test data for the rehearsal of the jump, and the check that it survived.

    seed.py seed      # files and shares in the test deployment (uptest.sh), manifest written
    seed.py verify    # what the users get now, compared with the manifest

Users of the test directory: alice (owner of everything), bob (user share), group iff (group
share), a link share with password and expiry. Files in alice's home and in the external
storage (a folder of alice under /adhoc, created in the back-end). The manifest
(`jump-snapshots/seed.json` by default) records the share ids, tokens and the listings the
receivers see. Standard library and `docker compose`; run from anywhere.
"""

import argparse
import base64
import datetime
import json
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[2]
NEXTCLOUD = "http://localhost:1890/nextcloud"
PASSWORD = "testpassword"
LINK_PASSWORD = "Link-pw-2026-xyz"
BACKEND_SEED = "/var/wsgidav-root/adhoc/seed-alice"
FILES = {
    "home": {
        "seed/notes.txt": "notes of alice 4k2p",
        "seed/data/run-001.dat": "run 001 7h3m",
    },
    "storage": {
        "ER-C-Data/adhoc/seed-alice/project/readme.txt": "project readme 9q1x",
        "ER-C-Data/adhoc/seed-alice/project/raw/image.bin": "binary-ish 2n6c",
    },
}


def compose(*args, check=True, input=None):
    return subprocess.run(
        ["docker", "compose", *args],
        cwd=DEPLOY,
        capture_output=True,
        text=True,
        check=check,
        input=input,
    )


def occ(*args):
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
    ).stdout


def uid_of(display_name):
    m = re.search(
        rf"- ([0-9a-f-]+): {re.escape(display_name)}$", occ("user:list"), re.M
    )
    if not m:
        sys.exit(f"{display_name} is not a Nextcloud user; was uptest.sh run?")
    return m.group(1)


def http(method, url, body=None, headers=None, auth=None):
    req = urllib.request.Request(url, data=body, method=method)
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    if auth:
        req.add_header(
            "Authorization",
            "Basic " + base64.b64encode(f"{auth[0]}:{auth[1]}".encode()).decode(),
        )
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def dav(user, method, path, body=None, headers=None):
    return http(
        method,
        f"{NEXTCLOUD}/remote.php/dav/files/{USERS[user]}/{path}",
        body,
        headers,
        (user, PASSWORD),
    )


def listing(user, path):
    status, body = dav(user, "PROPFIND", path, headers={"Depth": "infinity"})
    if status != 207:
        return f"status {status}"
    hrefs = re.findall(r"<d:href>([^<]*)</d:href>", body.decode())
    base = f"/nextcloud/remote.php/dav/files/{USERS[user]}/"
    return sorted(
        urllib.request.unquote(h)[len(base) :] for h in hrefs if h.startswith(base)
    )[1:]


def ocs(user, method, path, data=None):
    body = urllib.parse.urlencode(data).encode() if data else None
    status, resp = http(
        method,
        f"{NEXTCLOUD}/ocs/v2.php/apps/files_sharing/api/v1/{path}?format=json",
        body,
        {"OCS-APIREQUEST": "true", "Content-Type": "application/x-www-form-urlencoded"},
        (user, PASSWORD),
    )
    try:
        return status, json.loads(resp)["ocs"]
    except (ValueError, KeyError):
        return status, resp[:200]


def seed(manifest):
    if (
        manifest.exists()
    ):  # seeded before: the shares of that round go, the files are overwritten
        for name, share in json.loads(manifest.read_text())["shares"].items():
            status, _ = ocs("alice", "DELETE", f"shares/{share['id']}")
            print(f"removed the earlier {name} (id {share['id']}): {status}")
    compose(
        "exec",
        "-T",
        "webdav-backend",
        "sh",
        "-c",
        f"mkdir -p {BACKEND_SEED} && chown alice:iff {BACKEND_SEED} && chmod 755 {BACKEND_SEED}",
    )
    for where, files in FILES.items():
        for path, content in files.items():
            parent = path.rsplit("/", 1)[0]
            for i in range(1, parent.count("/") + 2):
                sub = "/".join(parent.split("/")[:i])
                dav("alice", "MKCOL", sub)  # 201 or 405 if there
            status, _ = dav("alice", "PUT", path, content.encode())
            assert status in (201, 204), (path, status)
    shares = {}
    expire = (datetime.date.today() + datetime.timedelta(days=90)).isoformat()
    for name, data in {
        "user-share-home-folder": {
            "path": "/seed/data",
            "shareType": 0,
            "shareWith": USERS["bob"],
            "permissions": 31,
        },
        "group-share-storage-folder": {
            "path": "/ER-C-Data/adhoc/seed-alice/project",
            "shareType": 1,
            "shareWith": "iff",
            "permissions": 1,
        },
        "link-share-file": {
            "path": "/seed/notes.txt",
            "shareType": 3,
            "password": LINK_PASSWORD,
            "expireDate": expire,
        },
        "link-share-storage-folder": {
            "path": "/ER-C-Data/adhoc/seed-alice/project/raw",
            "shareType": 3,
        },
    }.items():
        status, ocs_ = ocs("alice", "POST", "shares", data)
        if status != 200 or not isinstance(ocs_, dict):
            sys.exit(f"creating {name} failed: {status} {ocs_}")
        d = ocs_["data"]
        shares[name] = {
            "id": d["id"],
            "token": d.get("token"),
            "url": d.get("url"),
            "permissions": d["permissions"],
            "expiration": d.get("expiration"),
        }
        print(
            f"{name}: id {d['id']}"
            + (f", token {d['token']}" if d.get("token") else "")
        )
    manifest.write_text(
        json.dumps(
            {
                "users": USERS,
                "shares": shares,
                "seen": observe(shares),
                "seeded": datetime.datetime.now().isoformat(),
            },
            indent=2,
        )
        + "\n"
    )
    print(f"manifest: {manifest}")


def observe(shares):
    """What the receivers get: listings and contents, the link shares through their tokens."""
    # a re-imported external storage (applyconfig.py after the jump) has an empty cache
    # until it is scanned; listings of depth infinity are partial before that
    occ("files:scan", "--path", f"/{USERS['alice']}/files/ER-C-Data/adhoc/seed-alice")
    seen = {
        "alice home": listing("alice", "seed/"),
        "alice storage": listing("alice", "ER-C-Data/adhoc/seed-alice/"),
        "bob sees the user share": listing("bob", "data/"),
        "carol sees the group share": listing("carol", "project/"),
    }
    for name, path in (
        ("bob reads shared file", ("bob", "data/run-001.dat")),
        ("carol reads shared file", ("carol", "project/readme.txt")),
    ):
        status, body = dav(*path[:1], "GET", path[1])
        seen[name] = f"{status} {body.decode(errors='replace')[:40]}"
    # The link shares: the content of the shared file over the public WebDAV. 23 serves it
    # at public.php/webdav/<name> (token as the user), 35 at public.php/dav/files/<token>/;
    # the observation is the content, the same on every version.
    for name, file, password in (
        ("link-share-file", "", LINK_PASSWORD),
        ("link-share-storage-folder", "image.bin", ""),
    ):
        token = shares[name]["token"]
        got = None
        for url in (
            f"{NEXTCLOUD}/public.php/dav/files/{token}/{file}",
            f"{NEXTCLOUD}/public.php/webdav/{file}",
        ):
            status, body = http("GET", url, auth=(token, password))
            if status == 200 and not body.startswith(b"This is the WebDAV interface"):
                got = body.decode(errors="replace")[:40]
                break
        seen[f"{name}: content over the link"] = got or f"not served ({status})"
    return seen


def verify(manifest):
    m = json.loads(manifest.read_text())
    now = observe(m["shares"])
    expected = dict(m["seen"])
    # the link shares are compared with the seeded content, not with an earlier observation
    expected["link-share-file: content over the link"] = FILES["home"][
        "seed/notes.txt"
    ][:40]
    expected["link-share-storage-folder: content over the link"] = FILES["storage"][
        "ER-C-Data/adhoc/seed-alice/project/raw/image.bin"
    ][:40]
    bad = {k: (expected.get(k), v) for k, v in now.items() if expected.get(k) != v}
    for k, v in now.items():
        print(("DIFF " if k in bad else "same ") + k + ": " + str(v)[:120])
    if bad:
        sys.exit(f"{len(bad)} of {len(now)} observations differ from the seed")
    print(f"all {len(now)} observations as seeded")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("command", choices=["seed", "verify"])
    ap.add_argument("--manifest", default=str(DEPLOY / "jump-snapshots" / "seed.json"))
    args = ap.parse_args()
    USERS = {
        name: uid_of(display)
        for name, display in (
            ("alice", "Alice Anderson"),
            ("bob", "Bob Brown"),
            ("carol", "Carol Clark"),
        )
    }
    manifest = Path(args.manifest)
    manifest.parent.mkdir(parents=True, exist_ok=True)
    seed(manifest) if args.command == "seed" else verify(manifest)
