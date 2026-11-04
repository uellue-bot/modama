#!/usr/bin/env python3
"""A small WebDAV server for tests, whose answers can be scripted.

It stands in for the real WebDAV back-end (WSGIDAV) when a test has to make the
back-end misbehave on purpose: answer 403 to a DELETE, 500 to a PROPFIND, close the
connection, and so on. Python standard library only; the tree lives in memory.

Two HTTP servers run in one process:

* the WebDAV server (default port 8080) that Nextcloud talks to: OPTIONS, PROPFIND,
  GET, HEAD, PUT, DELETE, MKCOL, MOVE and COPY, with basic authentication;
* the control server (default port 8081) that tests use:

  GET    /health
  POST   /reset              forget rules and request log, empty the tree
  PUT    /tree               seed the tree: {"files": {"/a.txt": "text", "/d/": null}}
                             (a path with a trailing slash is a folder; a file's
                             content is a string or {"b64": "..."})
  GET    /tree               what is in the tree now
  POST   /rules              add a rule, see below; answers {"id": n}
  GET    /rules              the rules that are left
  DELETE /rules              remove all rules
  GET    /requests?since=n   the requests received since number n
  DELETE /requests           forget the log
  POST   /auth               {"password": "...", "users": ["alice"] or null}
  POST   /fs                 changes made behind the back of the WebDAV clients, like another
                             program writing to the file system: {"ops": [{"op": "write",
                             "path": "/a.txt", "content": "text"}, {"op": "delete", "path":
                             "/b"}, {"op": "move", "path": "/c", "to": "/d"}, {"op": "mkdir",
                             "path": "/e"}]}. Like on a POSIX file system, adding, removing
                             or renaming an entry changes the modification time (and the etag)
                             of the folder it is in, and only of that folder.

A rule changes the answer to the requests it matches. First match wins:

  {"method": "DELETE",        # or "*"
   "path": "/locked/*",       # glob on the path; a folder also matches its children
   "user": "alice",           # optional: only for this authenticated user
   "depth": "1",              # optional: only for requests with this Depth header
   "status": 403,             # default 500
   "body": "text",            # optional
   "headers": {"X": "y"},     # optional
   "times": 1,                # optional: use up after this many matches
   "delay": 0.0,              # optional: seconds to wait first
   "action": "respond",       # or "drop": close the connection without an answer
   "omit_content_length": false}

Authentication is basic. By default any user name is accepted with the password
"test"; POST /auth changes that.
"""

import argparse
import base64
import email.utils
import fnmatch
import hashlib
import json
import sys
import threading
import time
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlsplit
from xml.sax.saxutils import escape

MAX_LOG = 20000


def normalize(path: str) -> str:
    path = unquote(urlsplit(path).path)
    parts = [p for p in path.split("/") if p not in ("", ".")]
    return "/" + "/".join(parts)


def parent(path: str) -> str:
    return normalize(path.rsplit("/", 1)[0])


class Node:
    def __init__(self, is_dir, data=b""):
        self.is_dir = is_dir
        self.data = data
        self.mtime = time.time()

    def etag(self):
        payload = (
            str(self.mtime).encode()
            if self.is_dir
            else self.data + str(self.mtime).encode()
        )
        h = hashlib.sha1(payload).hexdigest()
        return f'"{h[:16]}"'


class State:
    def __init__(self):
        self.lock = threading.RLock()
        self.password = "test"
        self.users = None  # None: any user
        self.reset()

    def reset(self):
        with self.lock:
            self.nodes = {"/": Node(True)}
            self.rules = []
            self.rule_counter = 0
            self.log = []
            self.log_counter = 0

    # tree operations; the callers hold the lock
    def children(self, path):
        prefix = "/" if path == "/" else path + "/"
        return sorted(
            p
            for p in self.nodes
            if p != path and p.startswith(prefix) and "/" not in p[len(prefix) :]
        )

    def descendants(self, path):
        prefix = "/" if path == "/" else path + "/"
        return sorted(p for p in self.nodes if p != path and p.startswith(prefix))

    def touch_parent(self, path):
        """Adding, removing or renaming an entry changes the mtime of the folder it is in
        (and only of that folder), as on a POSIX file system. Changing a file in place does
        not change the folder."""
        par = self.nodes.get(parent(path))
        if par is not None:
            par.mtime = max(time.time(), par.mtime + 0.001)

    def put(self, path, data):
        """Create or replace a file. Returns False if the parent is missing."""
        if parent(path) not in self.nodes or not self.nodes[parent(path)].is_dir:
            return False
        new = path not in self.nodes
        self.nodes[path] = Node(False, data)
        if new:
            self.touch_parent(path)
        return True

    def makedirs(self, path):
        cur = ""
        for part in [p for p in path.split("/") if p]:
            cur += "/" + part
            if cur not in self.nodes:
                self.nodes[cur] = Node(True)
                self.touch_parent(cur)

    def delete(self, path):
        for p in [path, *self.descendants(path)]:
            del self.nodes[p]
        self.touch_parent(path)

    def copy(self, src, dst):
        for p in [src, *self.descendants(src)]:
            n = self.nodes[p]
            new = Node(n.is_dir, n.data)
            self.nodes[dst + p[len(src) :]] = new
        self.touch_parent(dst)

    def find_rule(self, method, path, user, depth=None):
        for rule in self.rules:
            if rule["method"] not in ("*", method):
                continue
            if rule.get("user") not in (None, user):
                continue
            if rule.get("depth") not in (None, depth):
                continue
            pat = rule["path"]
            if not (
                fnmatch.fnmatchcase(path, pat) or fnmatch.fnmatchcase(path + "/", pat)
            ):
                continue
            if rule.get("times") is not None:
                rule["times"] -= 1
                if rule["times"] <= 0:
                    self.rules.remove(rule)
            return rule
        return None


STATE = State()


def props_xml(path, node):
    href = quote(path if path == "/" else path + ("/" if node.is_dir else ""))
    lastmod = email.utils.formatdate(node.mtime, usegmt=True)
    rtype = (
        "<d:resourcetype><d:collection/></d:resourcetype>"
        if node.is_dir
        else "<d:resourcetype/>"
    )
    size = (
        ""
        if node.is_dir
        else f"<d:getcontentlength>{len(node.data)}</d:getcontentlength>"
    )
    ctype = (
        ""
        if node.is_dir
        else "<d:getcontenttype>application/octet-stream</d:getcontenttype>"
    )
    return (
        f"<d:response><d:href>{escape(href)}</d:href><d:propstat><d:prop>"
        f"{rtype}{size}{ctype}<d:getlastmodified>{lastmod}</d:getlastmodified>"
        f"<d:getetag>{escape(node.etag())}</d:getetag>"
        "</d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>"
    )


class DavHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "davstub"

    def log_message(self, *args):
        pass

    # plumbing
    def read_body(self):
        if "chunked" in self.headers.get("Transfer-Encoding", "").lower():
            chunks = []
            while True:
                size = int(self.rfile.readline().split(b";")[0].strip() or b"0", 16)
                if size == 0:
                    while self.rfile.readline() not in (b"\r\n", b"\n", b""):
                        pass
                    break
                chunks.append(self.rfile.read(size))
                self.rfile.readline()
            return b"".join(chunks)
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length) if length else b""

    def reply(
        self, status, body=b"", headers=None, omit_content_length=False, head=False
    ):
        if isinstance(body, str):
            body = body.encode()
        self.send_response(status)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        if omit_content_length:
            self.send_header("Connection", "close")
            self.close_connection = True
        else:
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body and not head:
            self.wfile.write(body)

    def authenticate(self):
        header = self.headers.get("Authorization", "")
        if not header.startswith("Basic "):
            return None
        try:
            user, _, password = base64.b64decode(header[6:]).decode().partition(":")
        except ValueError:
            return None
        with STATE.lock:
            if password != STATE.password or (
                STATE.users is not None and user not in STATE.users
            ):
                return None
        return user

    def record(self, user, status, note=""):
        with STATE.lock:
            STATE.log_counter += 1
            STATE.log.append(
                {
                    "n": STATE.log_counter,
                    "time": time.time(),
                    "method": self.command,
                    "path": normalize(self.path),
                    "user": user,
                    "status": status,
                    "note": note,
                }
            )
            del STATE.log[:-MAX_LOG]

    def handle_any(self):
        path = normalize(self.path)
        body = self.read_body()
        user = self.authenticate()
        if user is None:
            self.record(None, 401)
            return self.reply(
                401, "unauthorized", {"WWW-Authenticate": 'Basic realm="davstub"'}
            )
        with STATE.lock:
            rule = STATE.find_rule(self.command, path, user, self.headers.get("Depth"))
        if rule:
            if rule.get("delay"):
                time.sleep(rule["delay"])
            if rule.get("action") == "drop":
                self.record(user, 0, "dropped by rule")
                self.close_connection = True
                try:
                    self.connection.shutdown(2)
                except OSError:
                    pass
                return None
            status = int(rule.get("status", 500))
            self.record(user, status, "answered by rule")
            return self.reply(
                status,
                rule.get("body", ""),
                rule.get("headers"),
                omit_content_length=bool(rule.get("omit_content_length")),
            )
        method = getattr(self, "dav_" + self.command, None)
        if method is None:
            self.record(user, 405)
            return self.reply(405, "method not allowed")
        with STATE.lock:
            status, payload, headers = method(path, body)
        self.record(user, status)
        return self.reply(status, payload, headers, head=self.command == "HEAD")

    do_OPTIONS = do_PROPFIND = do_GET = do_HEAD = do_PUT = do_DELETE = handle_any
    do_MKCOL = do_MOVE = do_COPY = do_PROPPATCH = do_LOCK = do_UNLOCK = handle_any

    # WebDAV methods; they run under the lock and return (status, body, headers)
    def dav_OPTIONS(self, path, body):
        allow = "OPTIONS, GET, HEAD, PUT, DELETE, MKCOL, MOVE, COPY, PROPFIND"
        return 200, "", {"DAV": "1, 2", "Allow": allow}

    def dav_PROPFIND(self, path, body):
        if body.strip():
            try:
                ET.fromstring(body)
            except ET.ParseError:
                return 400, "request body is not well-formed XML", {}
        node = STATE.nodes.get(path)
        if node is None:
            return 404, "not found", {}
        nodes = [path]
        if node.is_dir and self.headers.get("Depth", "1") != "0":
            nodes += STATE.children(path)
        xml = '<?xml version="1.0" encoding="utf-8"?><d:multistatus xmlns:d="DAV:">'
        xml += "".join(props_xml(p, STATE.nodes[p]) for p in nodes) + "</d:multistatus>"
        return 207, xml, {"Content-Type": "application/xml; charset=utf-8"}

    def dav_GET(self, path, body):
        node = STATE.nodes.get(path)
        if node is None:
            return 404, "not found", {}
        if node.is_dir:
            return 405, "is a collection", {}
        headers = {
            "Content-Type": "application/octet-stream",
            "ETag": node.etag(),
            "Last-Modified": email.utils.formatdate(node.mtime, usegmt=True),
        }
        return 200, node.data, headers

    dav_HEAD = dav_GET

    def dav_PUT(self, path, body):
        existed = path in STATE.nodes
        if existed and STATE.nodes[path].is_dir:
            return 405, "is a collection", {}
        if not STATE.put(path, body):
            return 409, "parent missing", {}
        return (204 if existed else 201), "", {}

    def dav_MKCOL(self, path, body):
        if body:
            return 415, "MKCOL with a body is not supported", {}
        if path in STATE.nodes:
            return 405, "exists", {}
        if parent(path) not in STATE.nodes:
            return 409, "parent missing", {}
        STATE.nodes[path] = Node(True)
        STATE.touch_parent(path)
        return 201, "", {}

    def dav_DELETE(self, path, body):
        if path not in STATE.nodes or path == "/":
            return 404, "not found", {}
        STATE.delete(path)
        return 204, "", {}

    def _destination(self):
        dest = self.headers.get("Destination", "")
        return normalize(dest) if dest else None

    def _transfer(self, path, move):
        dst = self._destination()
        if path not in STATE.nodes:
            return 404, "not found", {}
        if dst is None or parent(dst) not in STATE.nodes:
            return 409, "destination parent missing", {}
        existed = dst in STATE.nodes
        if existed and self.headers.get("Overwrite", "T").upper() == "F":
            return 412, "destination exists", {}
        if existed:
            STATE.delete(dst)
        STATE.copy(path, dst)
        if move:
            STATE.delete(path)
        return (204 if existed else 201), "", {}

    def dav_MOVE(self, path, body):
        return self._transfer(path, True)

    def dav_COPY(self, path, body):
        return self._transfer(path, False)


class ControlHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def send_json(self, obj, status=200):
        data = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def body(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        return json.loads(raw) if raw else {}

    def do_GET(self):
        url = urlsplit(self.path)
        with STATE.lock:
            if url.path == "/health":
                return self.send_json({"ok": True})
            if url.path == "/tree":
                return self.send_json(self.tree())
            if url.path == "/rules":
                return self.send_json(STATE.rules)
            if url.path == "/requests":
                since = int(parse_qs(url.query).get("since", ["0"])[0])
                return self.send_json([e for e in STATE.log if e["n"] > since])
        return self.send_json({"error": "unknown"}, 404)

    def do_POST(self):
        url = urlsplit(self.path)
        data = self.body()
        with STATE.lock:
            if url.path == "/reset":
                STATE.reset()
                STATE.password, STATE.users = "test", None
                return self.send_json({"ok": True})
            if url.path == "/rules":
                data.setdefault("method", "*")
                data.setdefault("path", "/*")
                STATE.rule_counter += 1
                data["id"] = STATE.rule_counter
                STATE.rules.append(data)
                return self.send_json({"id": data["id"]})
            if url.path == "/fs":
                for op in data.get("ops", []):
                    kind, path = op["op"], normalize(op.get("path", "/"))
                    if kind == "write":
                        STATE.makedirs(parent(path))
                        STATE.put(path, op["content"].encode())
                    elif kind == "mkdir":
                        STATE.makedirs(path)
                    elif kind == "delete":
                        STATE.delete(path)
                    elif kind == "move":
                        dst = normalize(op["to"])
                        STATE.makedirs(parent(dst))
                        STATE.copy(path, dst)
                        STATE.delete(path)
                return self.send_json({"ok": True})
            if url.path == "/auth":
                STATE.password = data.get("password", "test")
                STATE.users = data.get("users")
                return self.send_json({"ok": True})
        return self.send_json({"error": "unknown"}, 404)

    def do_PUT(self):
        if urlsplit(self.path).path != "/tree":
            return self.send_json({"error": "unknown"}, 404)
        data = self.body()
        with STATE.lock:
            for path, content in data.get("files", {}).items():
                is_dir = path.endswith("/") or content is None
                norm = normalize(path)
                if is_dir:
                    STATE.makedirs(norm)
                    continue
                STATE.makedirs(parent(norm))
                if isinstance(content, dict):
                    content = base64.b64decode(content["b64"])
                STATE.put(
                    norm, content.encode() if isinstance(content, str) else content
                )
        return self.send_json({"ok": True})

    def do_DELETE(self):
        path = urlsplit(self.path).path
        with STATE.lock:
            if path == "/rules":
                STATE.rules.clear()
                return self.send_json({"ok": True})
            if path == "/requests":
                STATE.log.clear()
                return self.send_json({"ok": True})
        return self.send_json({"error": "unknown"}, 404)

    @staticmethod
    def tree():
        out = {}
        for path, node in sorted(STATE.nodes.items()):
            if path == "/":
                continue
            if node.is_dir:
                out[path + "/"] = {"type": "folder"}
                continue
            entry = {
                "type": "file",
                "size": len(node.data),
                "sha256": hashlib.sha256(node.data).hexdigest(),
            }
            try:
                entry["content"] = (
                    node.data.decode() if len(node.data) <= 1 << 20 else None
                )
            except UnicodeDecodeError:
                entry["content"] = None
            out[path] = entry
        return out


class QuietServer(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError)):
            super().handle_error(request, client_address)


class Running:
    """Both servers, running in threads. Use port 0 to let the system choose."""

    def __init__(self, dav_port=8080, control_port=8081, host="127.0.0.1"):
        self.dav = QuietServer((host, dav_port), DavHandler)
        self.control = QuietServer((host, control_port), ControlHandler)
        for srv in (self.dav, self.control):
            srv.daemon_threads = True
            threading.Thread(target=srv.serve_forever, daemon=True).start()

    @property
    def dav_port(self):
        return self.dav.server_address[1]

    @property
    def control_port(self):
        return self.control.server_address[1]

    def stop(self):
        for srv in (self.dav, self.control):
            srv.shutdown()
            srv.server_close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--dav-port", type=int, default=8080)
    parser.add_argument("--control-port", type=int, default=8081)
    parser.add_argument("--password", default="test")
    args = parser.parse_args(argv)
    STATE.password = args.password
    running = Running(args.dav_port, args.control_port, args.host)
    print(
        f"davstub: WebDAV on {args.dav_port}, control on {args.control_port}",
        flush=True,
    )
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        running.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
