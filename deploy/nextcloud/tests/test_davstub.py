"""Tests of the WebDAV stub itself. They need no Docker."""

import base64
import http.client
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent / "davstub"))
import davstub  # noqa: E402

pytestmark = pytest.mark.unit

AUTH = "Basic " + base64.b64encode(b"alice:test").decode()


@pytest.fixture(scope="module")
def server():
    running = davstub.Running(0, 0, "127.0.0.1")
    yield running
    running.stop()


@pytest.fixture(autouse=True)
def fresh(server):
    control(server, "POST", "/reset")


def request(server, method, path, body=None, headers=None, auth=AUTH, port=None):
    conn = http.client.HTTPConnection("127.0.0.1", port or server.dav_port, timeout=10)
    hdrs = dict(headers or {})
    if auth:
        hdrs["Authorization"] = auth
    conn.request(method, path, body=body, headers=hdrs)
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    return resp.status, data, resp


def control(server, method, path, obj=None):
    payload = json.dumps(obj) if obj is not None else None
    status, data, _ = request(
        server,
        method,
        path,
        payload,
        {"Content-Type": "application/json"},
        None,
        server.control_port,
    )
    assert status == 200, (status, data)
    return json.loads(data)


def hrefs(data):
    root = ET.fromstring(data)
    return [e.text for e in root.iter("{DAV:}href")]


def test_requires_authentication(server):
    status, _, resp = request(server, "PROPFIND", "/", auth=None)
    assert status == 401
    assert "Basic" in resp.getheader("WWW-Authenticate")
    bad = "Basic " + base64.b64encode(b"alice:wrong").decode()
    assert request(server, "PROPFIND", "/", auth=bad)[0] == 401


def test_auth_can_be_restricted(server):
    control(server, "POST", "/auth", {"password": "common", "users": ["bob"]})
    assert request(server, "GET", "/")[0] == 401  # alice:test
    ok = "Basic " + base64.b64encode(b"bob:common").decode()
    assert request(server, "PROPFIND", "/", auth=ok)[0] == 207


def test_put_get_propfind_delete(server):
    assert request(server, "PUT", "/a.txt", b"hello")[0] == 201
    assert request(server, "PUT", "/a.txt", b"hello again")[0] == 204
    status, data, _ = request(server, "GET", "/a.txt")
    assert (status, data) == (200, b"hello again")
    status, data, _ = request(server, "PROPFIND", "/", headers={"Depth": "1"})
    assert status == 207 and hrefs(data) == ["/", "/a.txt"]
    status, data, _ = request(server, "PROPFIND", "/a.txt", headers={"Depth": "0"})
    assert status == 207 and b"<d:getcontentlength>11</d:getcontentlength>" in data
    assert request(server, "DELETE", "/a.txt")[0] == 204
    assert request(server, "GET", "/a.txt")[0] == 404
    assert request(server, "DELETE", "/a.txt")[0] == 404


def test_folders(server):
    assert request(server, "MKCOL", "/d")[0] == 201
    assert request(server, "MKCOL", "/d")[0] == 405
    assert request(server, "MKCOL", "/x/y")[0] == 409
    assert request(server, "PUT", "/d/f.bin", b"\x00\x01")[0] == 201
    assert request(server, "PUT", "/nope/f.bin", b"1")[0] == 409
    _, data, _ = request(server, "PROPFIND", "/", headers={"Depth": "1"})
    assert hrefs(data) == ["/", "/d/"]
    _, data, _ = request(server, "PROPFIND", "/d/", headers={"Depth": "0"})
    assert b"<d:collection/>" in data
    assert request(server, "DELETE", "/d")[0] == 204
    assert request(server, "GET", "/d/f.bin")[0] == 404


def test_move_and_copy(server):
    request(server, "PUT", "/a.txt", b"one")
    dest = {"Destination": f"http://127.0.0.1:{server.dav_port}/b.txt"}
    assert request(server, "COPY", "/a.txt", headers=dest)[0] == 201
    assert (
        request(server, "COPY", "/a.txt", headers={**dest, "Overwrite": "F"})[0] == 412
    )
    assert (
        request(server, "MOVE", "/a.txt", headers={"Destination": "/c.txt"})[0] == 201
    )
    assert request(server, "GET", "/a.txt")[0] == 404
    assert request(server, "GET", "/c.txt")[1] == b"one"
    assert request(server, "MOVE", "/missing", headers=dest)[0] == 404


def test_chunked_upload(server):
    conn = http.client.HTTPConnection("127.0.0.1", server.dav_port, timeout=10)
    conn.putrequest("PUT", "/chunked.txt")
    conn.putheader("Authorization", AUTH)
    conn.putheader("Transfer-Encoding", "chunked")
    conn.endheaders()
    for chunk in (b"abc", b"defg"):
        conn.send(b"%x\r\n%s\r\n" % (len(chunk), chunk))
    conn.send(b"0\r\n\r\n")
    assert conn.getresponse().status == 201
    conn.close()
    assert request(server, "GET", "/chunked.txt")[1] == b"abcdefg"


def test_seed_and_read_tree(server):
    control(
        server,
        "PUT",
        "/tree",
        {"files": {"/a/b.txt": "text", "/empty/": None, "/bin.dat": {"b64": "AAEC"}}},
    )
    tree = control(server, "GET", "/tree")
    assert tree["/a/b.txt"]["content"] == "text"
    assert tree["/a/"] == {"type": "folder"} and tree["/empty/"] == {"type": "folder"}
    assert tree["/bin.dat"]["size"] == 3
    assert request(server, "GET", "/bin.dat")[1] == b"\x00\x01\x02"


def test_rule_answers_with_status_and_body(server):
    request(server, "PUT", "/f.txt", b"x")
    control(
        server,
        "POST",
        "/rules",
        {"method": "DELETE", "path": "/f.txt", "status": 403, "body": "immutable"},
    )
    status, data, _ = request(server, "DELETE", "/f.txt")
    assert (status, data) == (403, b"immutable")
    assert request(server, "GET", "/f.txt")[0] == 200  # other methods are untouched
    assert (
        request(server, "DELETE", "/f.txt")[0] == 403
    )  # the rule stays without "times"


def test_rule_glob_matches_children_and_times(server):
    control(server, "PUT", "/tree", {"files": {"/private/deep/x.txt": "x"}})
    control(
        server,
        "POST",
        "/rules",
        {"method": "PROPFIND", "path": "/private/*", "status": 500, "times": 1},
    )
    assert (
        request(server, "PROPFIND", "/private/deep/", headers={"Depth": "0"})[0] == 500
    )
    assert (
        request(server, "PROPFIND", "/private/deep/", headers={"Depth": "0"})[0] == 207
    )  # used up
    control(server, "POST", "/rules", {"path": "/private/*", "status": 403})
    assert request(server, "GET", "/private/deep/x.txt")[0] == 403  # method "*"
    assert request(server, "PROPFIND", "/", headers={"Depth": "1"})[0] == 207


def test_rule_for_one_user(server):
    control(server, "PUT", "/tree", {"files": {"/f": "x"}})
    control(server, "POST", "/rules", {"path": "/f", "status": 403, "user": "bob"})
    assert request(server, "GET", "/f")[0] == 200
    bob = "Basic " + base64.b64encode(b"bob:test").decode()
    assert request(server, "GET", "/f", auth=bob)[0] == 403


def test_rule_drop_closes_connection(server):
    control(server, "POST", "/rules", {"path": "/f", "action": "drop"})
    with pytest.raises((http.client.RemoteDisconnected, ConnectionError)):
        request(server, "GET", "/f")


def test_rule_without_content_length(server):
    control(
        server,
        "POST",
        "/rules",
        {"path": "/f", "status": 403, "omit_content_length": True, "body": "no"},
    )
    status, data, resp = request(server, "GET", "/f")
    assert status == 403 and data == b"no" and resp.getheader("Content-Length") is None


def test_request_log_and_reset(server):
    request(server, "PUT", "/a", b"1")
    request(server, "GET", "/a", auth=None)
    log = control(server, "GET", "/requests")
    assert [(e["method"], e["path"], e["user"], e["status"]) for e in log] == [
        ("PUT", "/a", "alice", 201),
        ("GET", "/a", None, 401),
    ]
    assert control(server, "GET", f"/requests?since={log[0]['n']}") == log[1:]
    control(server, "DELETE", "/requests")
    assert control(server, "GET", "/requests") == []
    control(server, "POST", "/rules", {"path": "/a", "status": 500})
    control(server, "POST", "/reset")
    assert control(server, "GET", "/rules") == []
    assert request(server, "GET", "/a")[0] == 404


def test_rule_matches_the_depth_header(server):
    control(server, "PUT", "/tree", {"files": {"/d/f.txt": "x"}})
    control(
        server,
        "POST",
        "/rules",
        {"method": "PROPFIND", "path": "/d", "depth": "1", "status": 403},
    )
    assert (
        request(server, "PROPFIND", "/d/", headers={"Depth": "0"})[0] == 207
    )  # the folder can be stat-ed
    assert (
        request(server, "PROPFIND", "/d/", headers={"Depth": "1"})[0] == 403
    )  # but not listed


def test_mkcol_with_a_body_is_refused(server):
    assert request(server, "MKCOL", "/d", b"<weird/>")[0] == 415
    assert request(server, "MKCOL", "/d")[0] == 201


def test_propfind_with_a_malformed_body_is_refused(server):
    assert request(server, "PROPFIND", "/", b"<d:propfind", {"Depth": "0"})[0] == 400
    body = b'<?xml version="1.0"?><d:propfind xmlns:d="DAV:"><d:allprop/></d:propfind>'
    assert request(server, "PROPFIND", "/", body, {"Depth": "0"})[0] == 207


# Changes behind the clients' backs (POST /fs) and POSIX-like folder timestamps ------------
def etag_of(server, path):
    _, data, _ = request(server, "PROPFIND", path, headers={"Depth": "0"})
    return re.search(rb"<d:getetag>([^<]*)</d:getetag>", data).group(1)


def fs(server, *ops):
    control(server, "POST", "/fs", {"ops": list(ops)})


def test_a_folder_changes_when_an_entry_is_added_removed_or_renamed_in_it(server):
    control(server, "PUT", "/tree", {"files": {"/d/a.txt": "one", "/d/sub/": None}})
    root, d, sub = (etag_of(server, p) for p in ("/", "/d/", "/d/sub/"))
    fs(server, {"op": "write", "path": "/d/b.txt", "content": "two"})
    assert etag_of(server, "/d/") != d, "adding an entry changes the folder"
    assert etag_of(server, "/") == root, "and only that folder"
    d = etag_of(server, "/d/")
    fs(server, {"op": "delete", "path": "/d/a.txt"})
    assert etag_of(server, "/d/") != d, "removing an entry changes the folder"
    assert etag_of(server, "/") == root
    d = etag_of(server, "/d/")
    fs(server, {"op": "move", "path": "/d/b.txt", "to": "/d/c.txt"})
    assert etag_of(server, "/d/") != d, "renaming an entry changes the folder"
    assert etag_of(server, "/") == root
    d = etag_of(server, "/d/")
    fs(server, {"op": "write", "path": "/d/sub/x.txt", "content": "x"})
    assert etag_of(server, "/d/sub/") != sub, (
        "an entry two levels down changes its folder"
    )
    assert etag_of(server, "/d/") == d, "but not the folder above"
    assert etag_of(server, "/") == root


def test_a_file_changed_in_place_changes_no_folder(server):
    control(server, "PUT", "/tree", {"files": {"/d/a.txt": "one"}})
    root, d, a = (etag_of(server, p) for p in ("/", "/d/", "/d/a.txt"))
    fs(server, {"op": "write", "path": "/d/a.txt", "content": "changed"})
    assert etag_of(server, "/d/a.txt") != a
    assert request(server, "GET", "/d/a.txt")[1] == b"changed"
    assert etag_of(server, "/d/") == d
    assert etag_of(server, "/") == root


def test_fs_ops_create_folders_on_the_way_and_are_not_client_requests(server):
    fs(
        server,
        {"op": "write", "path": "/x/y/z.txt", "content": "deep"},
        {"op": "mkdir", "path": "/x/empty"},
    )
    tree = control(server, "GET", "/tree")
    assert "/x/y/z.txt" in tree and "/x/empty/" in tree
    assert control(server, "GET", "/requests?since=0") == [], "/fs is not a request"
    assert request(server, "GET", "/x/y/z.txt")[1] == b"deep"


def test_a_rule_on_a_folders_children_can_spare_the_folder_itself(server):
    """ "/d/*" matches the folder /d too (the path is also matched with a trailing slash);
    "/d/?*" matches only what is beneath it. Used to model a folder that can be stat-ed
    but not listed (test_p4_sabre_forbidden.refuse_folder_like_wsgidav)."""
    control(server, "PUT", "/tree", {"files": {"/d/a.txt": "x"}})
    control(server, "POST", "/rules", {"method": "*", "path": "/d/*", "status": 404})
    assert request(server, "PROPFIND", "/d/", headers={"Depth": "0"})[0] == 404
    control(server, "DELETE", "/rules")
    control(
        server,
        "POST",
        "/rules",
        {"method": "PROPFIND", "path": "/d", "depth": "1", "status": 403},
    )
    control(server, "POST", "/rules", {"method": "*", "path": "/d/?*", "status": 404})
    assert request(server, "PROPFIND", "/d/", headers={"Depth": "0"})[0] == 207
    assert request(server, "PROPFIND", "/d/", headers={"Depth": "1"})[0] == 403
    assert request(server, "PROPFIND", "/d/a.txt", headers={"Depth": "0"})[0] == 404
    assert request(server, "GET", "/d/a.txt")[0] == 404
    assert request(server, "PROPFIND", "/", headers={"Depth": "1"})[0] == 207


def test_webdav_operations_of_the_clients_change_the_folder_too(server):
    """What a WebDAV client (Nextcloud) does changes the folder like any other program."""
    control(server, "PUT", "/tree", {"files": {"/d/": None}})
    d = etag_of(server, "/d/")
    assert request(server, "PUT", "/d/new.txt", b"n")[0] == 201
    assert etag_of(server, "/d/") != d
    d = etag_of(server, "/d/")
    assert request(server, "PUT", "/d/new.txt", b"changed in place")[0] == 204
    assert etag_of(server, "/d/") == d
    assert request(server, "MKCOL", "/d/sub")[0] == 201
    assert etag_of(server, "/d/") != d
    d = etag_of(server, "/d/")
    assert request(server, "DELETE", "/d/sub")[0] == 204
    assert etag_of(server, "/d/") != d
