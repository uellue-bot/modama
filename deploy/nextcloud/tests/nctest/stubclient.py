"""Client of the control interface of the WebDAV stub (davstub/davstub.py)."""

import http.client
import json


class Stub:
    def __init__(self, port, host="127.0.0.1"):
        self.host, self.port = host, port

    def _call(self, method, path, obj=None):
        conn = http.client.HTTPConnection(self.host, self.port, timeout=30)
        body = json.dumps(obj) if obj is not None else None
        conn.request(
            method, path, body=body, headers={"Content-Type": "application/json"}
        )
        resp = conn.getresponse()
        data = resp.read()
        conn.close()
        if resp.status != 200:
            raise RuntimeError(f"stub {method} {path}: {resp.status} {data!r}")
        return json.loads(data)

    def reset(self):
        """Forget rules and log, empty the tree, restore the default authentication."""
        self._call("POST", "/reset")

    def seed(self, files):
        """files: {"/a.txt": "text", "/folder/": None}; see davstub.py."""
        self._call("PUT", "/tree", {"files": files})

    def tree(self):
        return self._call("GET", "/tree")

    def rule(self, **rule):
        """Add a rule, for example rule(method="DELETE", path="/locked/*", status=403)."""
        return self._call("POST", "/rules", rule)["id"]

    def clear_rules(self):
        self._call("DELETE", "/rules")

    def requests(self, since=0):
        return self._call("GET", f"/requests?since={since}")

    def mark(self):
        """A position in the request log, for requests(since=...)."""
        log = self.requests()
        return log[-1]["n"] if log else 0

    def auth(self, password="test", users=None):
        self._call("POST", "/auth", {"password": password, "users": users})

    def fs(self, *ops):
        """Change the back-end behind the backs of the WebDAV clients, like another program
        writing to the file system: fs({"op": "write", "path": "/a.txt", "content": "x"},
        {"op": "delete", "path": "/b"}, {"op": "move", "path": "/c", "to": "/d"},
        {"op": "mkdir", "path": "/e"}). Not logged as requests; see davstub.py."""
        self._call("POST", "/fs", {"ops": list(ops)})
