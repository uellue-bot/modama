"""One running test stack: Nextcloud, database, Redis and the WebDAV stub.

A stack belongs to a *slot*. The slot decides the compose project (nctest-<slot>)
and the ports on localhost, so that several stacks can run side by side, for example
one per test author or per CI job. Use different slots for different stacks.
"""

import base64
import http.client
import json
import os
import re
import subprocess
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from . import prodconfig
from .stubclient import Stub
from .variants import ensure_image

TESTS_DIR = Path(__file__).resolve().parents[1]
OCC = ["php", "-d", "memory_limit=-1", "/var/www/html/occ"]
LOGFILE = "/var/www/html/data/nextcloud.log"


def postgres_image(version):
    """PostgreSQL as in production for old Nextcloud versions, a newer one where the
    old one is no longer supported (Nextcloud 33 and later need 14 or later)."""
    return "postgres:12" if int(version.split(".")[0]) < 31 else "postgres:16"


class StackError(RuntimeError):
    pass


class OccError(StackError):
    def __init__(self, args, result):
        super().__init__(
            f"occ {' '.join(args)} failed ({result.returncode}): {result.stdout}{result.stderr}"
        )
        self.returncode, self.stdout, self.stderr = (
            result.returncode,
            result.stdout,
            result.stderr,
        )


@dataclass
class Response:
    status: int
    headers: dict
    body: bytes

    @property
    def text(self):
        return self.body.decode("utf-8", "replace")


@dataclass
class Stack:
    version: str
    variant: str
    slot: int = 0
    log: callable = print
    image: str = field(default=None, init=False)
    _users: list = field(default_factory=list, init=False)
    _storages: list = field(default_factory=list, init=False)

    def __post_init__(self):
        self.project = f"nctest-{self.slot}"
        self.web_port = 18100 + self.slot
        self.control_port = 18200 + self.slot
        self.stub = Stub(self.control_port)

    # compose ---------------------------------------------------------------
    def compose(self, *args, input=None, check=True, timeout=900):
        cmd = [
            "docker",
            "compose",
            "-p",
            self.project,
            "-f",
            str(TESTS_DIR / "compose.yml"),
            *args,
        ]
        env = dict(
            os.environ,
            NCTEST_IMAGE=self.image or "unset",
            NCTEST_POSTGRES=postgres_image(self.version),
            NCTEST_WEB_PORT=str(self.web_port),
            NCTEST_CONTROL_PORT=str(self.control_port),
        )
        result = subprocess.run(
            cmd, input=input, capture_output=True, text=True, env=env, timeout=timeout
        )
        if check and result.returncode:
            raise StackError(
                f"{' '.join(cmd)} failed ({result.returncode}):\n{result.stdout}{result.stderr}"
            )
        return result

    def is_ready(self):
        """Is a stack of this slot running with the image of this variant, installed and answering?"""
        container = self.compose("ps", "-q", "nextcloud", check=False).stdout.strip()
        if not container:
            return False
        image = subprocess.run(
            ["docker", "inspect", "--format", "{{.Config.Image}}", container],
            capture_output=True,
            text=True,
        ).stdout.strip()
        if image != self.image:
            return False
        try:
            return b'"installed":true' in self.http("GET", "/status.php").body
        except OSError:
            return False

    def up(self, reuse=False):
        self.image = ensure_image(self.version, self.variant, self.log)
        if reuse and self.is_ready():
            self.log(f"reusing stack {self.project}")
            return
        self.down()
        self.log(f"starting stack {self.project} with {self.image}")
        self.compose("up", "-d", "--wait", "--wait-timeout", "600")
        self.configure()

    def down(self):
        self.compose("down", "--volumes", "--remove-orphans", check=False)

    def configure(self):
        """Production settings as far as they apply, and the apps the patch is about."""
        self.occ("config:import", input=json.dumps(prodconfig.system_and_apps_config()))
        for app in ("files_external", "files_trashbin", "files_versions"):
            self.occ("app:enable", app)

    # Nextcloud -------------------------------------------------------------
    def occ(self, *args, input=None, env=None, check=True):
        cmd = ["exec", "-T", "-u", "www-data"]
        for key, value in (env or {}).items():
            cmd += ["-e", f"{key}={value}"]
        cmd += ["nextcloud", *OCC, *args]
        result = self.compose(*cmd, input=input, check=False)
        if check and result.returncode:
            raise OccError(args, result)
        return result

    def sql(self, query):
        """Rows of a query against the Nextcloud database, as lists of strings."""
        result = self.compose(
            "exec",
            "-T",
            "db",
            "psql",
            "-U",
            "postgres",
            "-d",
            "nextcloud",
            "-tA",
            "-F",
            "|",
            "-c",
            query,
        )
        return [line.split("|") for line in result.stdout.splitlines() if line]

    def log_entries(self):
        """nextcloud.log as a list of dicts, oldest first."""
        text = self.compose(
            "exec", "-T", "nextcloud", "sh", "-c", f"cat {LOGFILE} 2>/dev/null || true"
        ).stdout
        entries = []
        for line in text.splitlines():
            try:
                entries.append(json.loads(line))
            except ValueError:
                pass
        return entries

    def log_mark(self):
        return len(self.log_entries())

    def log_since(self, mark):
        return self.log_entries()[mark:]

    def http(self, method, path, *, body=None, headers=None, auth=None, timeout=60):
        conn = http.client.HTTPConnection("127.0.0.1", self.web_port, timeout=timeout)
        hdrs = dict(headers or {})
        if auth:
            hdrs["Authorization"] = (
                "Basic " + base64.b64encode(f"{auth[0]}:{auth[1]}".encode()).decode()
            )
        try:
            conn.request(method, path, body=body, headers=hdrs)
            resp = conn.getresponse()
            return Response(resp.status, dict(resp.getheaders()), resp.read())
        finally:
            conn.close()

    def dav(self, user, password, method, path, *, body=None, headers=None, timeout=60):
        """A WebDAV request to Nextcloud as a user; path is below /remote.php/dav."""
        return self.http(
            method,
            "/remote.php/dav" + path,
            body=body,
            headers=headers,
            auth=(user, password),
            timeout=timeout,
        )

    def create_user(self, name, password, display_name=None):
        self.occ(
            "user:add",
            "--password-from-env",
            "--display-name",
            display_name or name,
            name,
            env={"OC_PASS": password},
        )
        self._users.append(name)
        return name

    def add_storage(
        self,
        mount,
        *,
        backend="dav",
        auth="password::password",
        config=None,
        options=None,
    ):
        """Add an external storage for all users; returns its id.

        By default a WebDAV storage on the stub with the stock authentication
        mechanism, so that tests do not depend on our own mechanism, and with a
        back-end user name of its own (the stub accepts any user name).
        """
        cfg = {"host": "http://backend:8080/", "root": "", "secure": "false"}
        if auth == "password::password":
            # Storages with the same host, root and user share one row of oc_storages,
            # and with it the "offline" state: give each storage a user of its own.
            cfg.update(user=f"be_{uuid.uuid4().hex[:8]}", password="test")
        cfg.update(config or {})
        args = ["files_external:create"]
        for key, value in cfg.items():
            args += ["-c", f"{key}={value}"]
        out = self.occ(*args, mount, backend, auth).stdout
        storage_id = int(re.search(r"(\d+)", out).group(1))
        # As in production: look for changes made behind Nextcloud's back
        for key, value in {"filesystem_check_changes": "1", **(options or {})}.items():
            self.occ("files_external:option", str(storage_id), key, str(value))
        self._storages.append(storage_id)
        return storage_id

    def cleanup(self):
        """Remove what a test created, and reset the stub."""
        for storage_id in reversed(self._storages):
            self.occ("files_external:delete", "--yes", str(storage_id), check=False)
        for user in self._users:
            self.occ("user:delete", user, check=False)
        self._storages.clear()
        self._users.clear()
        self.stub.reset()
