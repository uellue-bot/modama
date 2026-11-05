#!/usr/bin/env python3
"""The jump: upgrade the deployment's Nextcloud from 23.0.3 to the target version, hop by hop.

Design: docs/plans/nextcloud-jump.md. The upgrading itself is done by the official image's
entrypoint (with NEXTCLOUD_UPDATE=1 it rsyncs the image's tree into the html volume, runs
`occ upgrade` and exits); this script only sequences the hops, takes a snapshot before each
one, checks after each one and keeps a state file so that a stopped run continues where it
stopped. It works on the compose project of the deployment: the hop containers get the
mounts, environment and network of the `nextcloud` service from `docker compose config`.

    jump.py [options] preflight     # no change: versions, images, space, the share list
    jump.py [options] db-upgrade    # PostgreSQL 12 -> 16 (dump, restore into a new directory)
    jump.py [options] hops          # the stock hops, one snapshot and check each
    jump.py [options] final         # onto our image, then applyconfig.py, service up
    jump.py [options] check         # user-level checks: runtest.sh, the shares, the probe
    jump.py [options] all           # the phases in order (default)
    jump.py [options] restore NAME  # html and database from the snapshot NAME

Run from anywhere; `-f` compose files as for `docker compose` (default: the test
deployment, docker-compose.yml + docker-compose.override.yml; production adds
`-f docker-compose.yml -f docker-compose.prod.yml`). Standard library and the docker CLI.
"""

import argparse
import datetime
import json
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[2]
HOPS = [
    "nextcloud:23.0.12-apache",
    "nextcloud:24.0.12-apache",
    "nextcloud:25.0.13-apache",
    "nextcloud:26.0.13-apache",
    "nextcloud:27.1.11-apache",
    "nextcloud:28.0.14-apache",
    "nextcloud:29.0.16-apache",
    "nextcloud:30.0.17-apache",
    "nextcloud:31.0.14-apache",
    "nextcloud:32.0.15-apache",
    "nextcloud:33.0.10-apache",
    "nextcloud:34.0.5-apache",
]
REQUIRED_APPS = {
    "federation",
    "files_external",
    "files_sharing",
    "files_trashbin",
    "files_versions",
    "theming",
    "user_ldap",
}
SHARES_SQL = (
    "select id, share_type, share_with, uid_owner, uid_initiator, item_type, item_source, "
    "file_source, file_target, permissions, token, expiration, password is not null as pw "
    "from oc_share order by id"
)


class Fail(Exception):
    pass


def log(msg):
    stamp = datetime.datetime.now().strftime("%H:%M:%S")
    line = f"{stamp} {msg}"
    print(line, flush=True)
    if LOG is not None:
        LOG.write(line + "\n")
        LOG.flush()


LOG = None


def run(cmd, check=True, input=None, capture=True, timeout=None):
    log("$ " + " ".join(shlex.quote(c) for c in cmd))
    result = subprocess.run(
        cmd, input=input, capture_output=capture, text=True, timeout=timeout
    )
    if check and result.returncode != 0:
        raise Fail(
            f"command failed ({result.returncode}): {' '.join(cmd)}\n"
            f"{(result.stdout or '')[-2000:]}{(result.stderr or '')[-2000:]}"
        )
    return result


class Project:
    """The compose project of the deployment and the `nextcloud`/`db` services' settings."""

    def __init__(self, compose_files, env_file):
        self.compose = ["docker", "compose"]
        for f in compose_files:
            self.compose += ["-f", str(f)]
        self.env_file = env_file
        self.reload()

    def reload(self):
        cfg = json.loads(run(self.compose + ["config", "--format", "json"]).stdout)
        self.name = cfg["name"]
        self.nextcloud = cfg["services"]["nextcloud"]
        self.db = cfg["services"]["db"]
        self.network = cfg["networks"]["default"]["name"]

    def env_flags(self, service):
        flags = []
        for k, v in (service.get("environment") or {}).items():
            flags += ["-e", f"{k}={v}"]
        return flags

    def mount_flags(self, service):
        flags = []
        for v in service.get("volumes", []):
            if v["type"] == "bind":
                src = v["source"]
            elif v["type"] == "volume":
                src = v["source"]
            else:
                continue
            spec = f"{src}:{v['target']}" + (":ro" if v.get("read_only") else "")
            flags += ["-v", spec]
        return flags

    def html_dir(self):
        for v in self.nextcloud.get("volumes", []):
            if v["target"] == "/var/www/html":
                return v["source"], v["type"]
        raise Fail("the nextcloud service has no mount at /var/www/html")

    def db_data_dir(self):
        for v in self.db.get("volumes", []):
            if v["target"].startswith("/var/lib/postgresql"):
                return v["source"], v["type"]
        raise Fail("the db service has no PostgreSQL data mount")

    def nextcloud_run(
        self,
        image,
        *command,
        extra_env=(),
        entrypoint=None,
        user=None,
        timeout=None,
        check=True,
    ):
        """A one-off container with the mounts, environment and network of the nextcloud service."""
        cmd = ["docker", "run", "--rm", "--network", self.network]
        cmd += self.env_flags(self.nextcloud) + self.mount_flags(self.nextcloud)
        for k, v in extra_env:
            cmd += ["-e", f"{k}={v}"]
        if entrypoint:
            cmd += ["--entrypoint", entrypoint]
        if user:
            cmd += ["-u", user]
        cmd += [image, *command]
        return run(cmd, check=check, timeout=timeout)

    def occ(self, image, *args, check=True):
        r = self.nextcloud_run(
            image,
            "/var/www/html/occ",
            *args,
            entrypoint="php",
            user="www-data",
            check=check,
        )
        return r.stdout.strip()

    def config_php(self, key):
        r = self.nextcloud_run(
            self.nextcloud["image"],
            "-r",
            f'require "/var/www/html/config/config.php"; echo $CONFIG[{json.dumps(key)}] ?? "";',
            entrypoint="php",
        )
        return r.stdout.strip()

    def installed_version(self, image):
        r = self.nextcloud_run(
            image,
            "-r",
            'require "/var/www/html/version.php"; echo implode(".", $OC_Version);',
            entrypoint="php",
        )
        return r.stdout.strip()

    def psql(self, sql, database="nextcloud"):
        r = run(
            self.compose
            + [
                "exec",
                "-T",
                "db",
                "psql",
                "-U",
                "postgres",
                "-d",
                database,
                "-tA",
                "-c",
                sql,
            ]
        )
        return r.stdout.strip()

    def set_env(self, **values):
        """Set variables in the project's .env (read by docker compose) and reload."""
        lines = []
        if self.env_file.exists():
            lines = [
                line
                for line in self.env_file.read_text().splitlines()
                if line.split("=", 1)[0] not in values
            ]
        lines += [f"{k}={v}" for k, v in values.items()]
        self.env_file.write_text("\n".join(lines) + "\n")
        log(f"{self.env_file}: {values}")
        self.reload()


class Jump:
    def __init__(self, project, args):
        self.p = project
        self.args = args
        self.snapshots = Path(args.snapshots).resolve()
        self.snapshots.mkdir(parents=True, exist_ok=True)
        self.state_file = self.snapshots / "state.json"
        self.state = (
            json.loads(self.state_file.read_text()) if self.state_file.exists() else {}
        )

    def save(self, **kw):
        self.state.update(kw)
        self.state_file.write_text(json.dumps(self.state, indent=2) + "\n")

    # --- snapshots ---------------------------------------------------------------
    def snapshot(self, name):
        """Database dump and the html volume, as they are now."""
        target = self.snapshots / name
        if (target / "done").exists():
            log(f"snapshot {name}: exists, kept")
            return
        target.mkdir(parents=True, exist_ok=True)
        t0 = time.time()
        with open(target / "db.sql", "w") as out:
            log(
                f"$ {' '.join(self.p.compose)} exec -T db pg_dumpall -U postgres > {out.name}"
            )
            subprocess.run(
                self.p.compose + ["exec", "-T", "db", "pg_dumpall", "-U", "postgres"],
                stdout=out,
                check=True,
            )
        src, kind = self.p.html_dir()
        # tar from inside a container: the files belong to www-data and root
        run(
            [
                "docker",
                "run",
                "--rm",
                "-v",
                f"{src}:/var/www/html:ro",
                "-v",
                f"{target}:/snap",
                "--entrypoint",
                "tar",
                self.current_image(),
                "czf",
                "/snap/html.tar.gz",
                "-C",
                "/var/www/html",
                ".",
            ]
        )
        (target / "done").write_text(datetime.datetime.now().isoformat() + "\n")
        log(f"snapshot {name}: done in {time.time() - t0:.0f} s")

    def restore(self, name):
        target = self.snapshots / name
        if not (target / "done").exists():
            raise Fail(f"no complete snapshot {name} in {self.snapshots}")
        log(f"restoring {name}")
        run(self.p.compose + ["stop", "nextcloud"])
        src, kind = self.p.html_dir()
        run(
            [
                "docker",
                "run",
                "--rm",
                "-v",
                f"{src}:/var/www/html",
                "-v",
                f"{target}:/snap:ro",
                "--entrypoint",
                "sh",
                self.current_image(),
                "-c",
                "find /var/www/html -mindepth 1 -delete && tar xzf /snap/html.tar.gz -C /var/www/html",
            ]
        )
        run(self.p.compose + ["up", "-d", "db"])
        self.wait_db()
        with open(target / "db.sql") as dump:
            run(
                self.p.compose
                + [
                    "exec",
                    "-T",
                    "db",
                    "psql",
                    "-U",
                    "postgres",
                    "-d",
                    "postgres",
                    "-q",
                    "-c",
                    "drop database if exists nextcloud",
                    "-c",
                    "create database nextcloud",
                ]
            )
            subprocess.run(
                self.p.compose
                + [
                    "exec",
                    "-T",
                    "db",
                    "psql",
                    "-U",
                    "postgres",
                    "-d",
                    "postgres",
                    "-q",
                ],
                stdin=dump,
                check=True,
                capture_output=True,
            )
        # the state: what came after this snapshot is undone
        done = self.state.get("hops_done", [])
        hop_name = name.removeprefix("before-")
        kept = (
            done[: done.index(hop_name)]
            if hop_name in done
            else ([] if name in ("00-before-the-jump",) else done)
        )
        images = self.hop_images()
        self.state.pop("final", None)
        self.state.pop("checked", None)
        self.save(
            hops_done=kept,
            current_image=images[len(kept) - 1] if kept else self.p.nextcloud["image"],
        )
        log(
            f"restored {name}: {self.p.installed_version(self.current_image())}; hops done now: {kept}"
        )

    # --- helpers -----------------------------------------------------------------
    def current_image(self):
        """An image that can read the volume: the last hop that ran, else the service's."""
        return self.state.get("current_image") or self.p.nextcloud["image"]

    def wait_db(self, timeout=120):
        deadline = time.time() + timeout
        while time.time() < deadline:
            r = run(
                self.p.compose + ["exec", "-T", "db", "pg_isready", "-U", "postgres"],
                check=False,
            )
            if r.returncode == 0:
                return
            time.sleep(2)
        raise Fail("the database did not come up")

    def shares(self):
        return self.p.psql(SHARES_SQL)

    # --- phases ------------------------------------------------------------------
    def preflight(self):
        log(f"== preflight: project {self.p.name}, network {self.p.network}")
        image = self.current_image()
        version = self.p.installed_version(image)
        log(f"installed version in the html volume: {version} (read with {image})")
        if self.state.get("preflight"):
            log(
                f"the jump started earlier from {self.state['preflight']}: continuing, no new share list"
            )
            return
        if self.args.expect_version and not version.startswith(
            self.args.expect_version
        ):
            raise Fail(f"expected {self.args.expect_version}, found {version}")
        run(self.p.compose + ["up", "-d", "db"])
        self.wait_db()
        pg = self.p.psql("show server_version")
        log(
            f"PostgreSQL {pg}; database image {self.p.db['image']}; data {self.p.db_data_dir()[0]}"
        )
        for img in self.hop_images() + [self.args.target]:
            if run(["docker", "image", "inspect", img], check=False).returncode != 0:
                log(f"pulling {img}")
                run(["docker", "pull", "-q", img])
        free = os.statvfs(self.snapshots)
        log(
            f"free space for snapshots: {free.f_bavail * free.f_frsize / 1e9:.1f} GB at {self.snapshots}"
        )
        before = self.shares()
        (self.snapshots / "shares-before.txt").write_text(before + "\n")
        log(f"shares recorded: {len(before.splitlines())} rows")
        self.save(preflight=version, pg_before=pg)

    def hop_images(self):
        return [f"{self.args.registry}{h}" if self.args.registry else h for h in HOPS]

    def db_upgrade(self):
        log("== database: PostgreSQL to " + self.args.pg_image)
        src, kind = self.p.db_data_dir()
        current = self.p.psql("show server_version")
        if current.split(".")[0] >= self.args.pg_image.split(":")[1].split(".")[0]:
            log(f"PostgreSQL {current} is new enough, nothing to do")
            return
        run(self.p.compose + ["stop", "nextcloud"])
        self.snapshot("00-before-the-jump")
        new_dir = (
            Path(self.args.pg_data).resolve()
            if self.args.pg_data
            else Path(src + "-" + self.args.pg_image.split(":")[1])
        )
        new_dir.mkdir(parents=True, exist_ok=True)
        if any(new_dir.iterdir()):
            raise Fail(
                f"{new_dir} is not empty: a previous attempt? remove it or pass --pg-data"
            )
        counts_before = (
            self.p.psql("select count(*) from oc_filecache")
            + "/"
            + self.p.psql("select count(*) from oc_share")
        )
        run(self.p.compose + ["stop", "db"])
        env = self.p.env_flags(self.p.db)
        tmp = f"{self.p.name}-pg-upgrade"
        run(["docker", "rm", "-f", tmp], check=False)
        run(
            [
                "docker",
                "run",
                "-d",
                "--name",
                tmp,
                "--network",
                self.p.network,
                "--network-alias",
                "db",
                *env,
                "-v",
                f"{new_dir}:/var/lib/postgresql/data",
                self.args.pg_image,
            ]
        )
        for _ in range(60):
            if (
                run(
                    ["docker", "exec", tmp, "pg_isready", "-U", "postgres"], check=False
                ).returncode
                == 0
            ):
                break
            time.sleep(2)
        with open(self.snapshots / "00-before-the-jump" / "db.sql") as dump:
            log(f"restoring the dump into {self.args.pg_image}")
            subprocess.run(
                [
                    "docker",
                    "exec",
                    "-i",
                    tmp,
                    "psql",
                    "-U",
                    "postgres",
                    "-d",
                    "postgres",
                    "-q",
                ],
                stdin=dump,
                check=True,
                capture_output=True,
            )
        counts_after = (
            run(
                [
                    "docker",
                    "exec",
                    tmp,
                    "psql",
                    "-U",
                    "postgres",
                    "-d",
                    "nextcloud",
                    "-tA",
                    "-c",
                    "select count(*) from oc_filecache",
                ]
            ).stdout.strip()
            + "/"
            + run(
                [
                    "docker",
                    "exec",
                    tmp,
                    "psql",
                    "-U",
                    "postgres",
                    "-d",
                    "nextcloud",
                    "-tA",
                    "-c",
                    "select count(*) from oc_share",
                ]
            ).stdout.strip()
        )
        if counts_before != counts_after:
            raise Fail(
                f"row counts differ after the restore: {counts_before} -> {counts_after}"
            )
        # The dump carries the roles' md5 password hashes; the new PostgreSQL authenticates
        # with scram-sha-256 and cannot use them. Set the passwords again, as Nextcloud and
        # the compose file know them, so that they get scram verifiers.
        dbuser, dbpassword = (
            self.p.config_php("dbuser"),
            self.p.config_php("dbpassword"),
        )
        pg_password = (self.p.db.get("environment") or {}).get("POSTGRES_PASSWORD", "")
        for role, password in {dbuser: dbpassword, "postgres": pg_password}.items():
            if role and password:
                subprocess.run(
                    [
                        "docker",
                        "exec",
                        "-i",
                        tmp,
                        "psql",
                        "-U",
                        "postgres",
                        "-d",
                        "postgres",
                        "-q",
                    ],
                    input=f"ALTER ROLE \"{role}\" PASSWORD '{password}';\n",
                    text=True,
                    check=True,
                    capture_output=True,
                )
                log(f"password of role {role} set again (scram)")
        # Since PostgreSQL 15 the schema public is not world-creatable any more; Nextcloud's
        # role needs it to create the tables of later migrations (the 33 hop failed on it).
        if dbuser:
            subprocess.run(
                [
                    "docker",
                    "exec",
                    "-i",
                    tmp,
                    "psql",
                    "-U",
                    "postgres",
                    "-d",
                    "nextcloud",
                    "-q",
                ],
                input=f'GRANT ALL ON SCHEMA public TO "{dbuser}";\nALTER DATABASE nextcloud OWNER TO "{dbuser}";\n',
                text=True,
                check=True,
                capture_output=True,
            )
            log(f"schema public granted to {dbuser}, database owned by it")
        run(["docker", "rm", "-f", tmp])
        self.p.set_env(POSTGRES_IMAGE=self.args.pg_image, POSTGRES_DATA=str(new_dir))
        run(self.p.compose + ["up", "-d", "db"])
        self.wait_db()
        log(
            f"PostgreSQL now {self.p.psql('show server_version')} on {new_dir}; rows {counts_after}"
        )
        self.save(
            pg_after=self.p.psql("show server_version"),
            pg_data=str(new_dir),
            old_pg_data=src,
        )

    def hop(self, image, name):
        t0 = time.time()
        r = self.p.nextcloud_run(
            image,
            "true",
            extra_env=[("NEXTCLOUD_UPDATE", "1")],
            check=False,
            timeout=7200,
        )
        (self.snapshots / f"{name}.log").write_text((r.stdout or "") + (r.stderr or ""))
        elapsed = time.time() - t0
        if r.returncode != 0 or "Can't start" in (r.stdout or ""):
            raise Fail(
                f"hop {image} failed after {elapsed:.0f} s, see {name}.log:\n{(r.stdout or '')[-1500:]}"
            )
        version = self.p.installed_version(image)
        status = self.p.occ(image, "status", "--output=json")
        st = json.loads(status)
        if st.get("needsDbUpgrade"):
            # the entrypoint runs `occ upgrade` only when the image is newer than the volume;
            # a volume already at this version (an earlier attempt stopped) needs it run here
            log(f"{image}: the database still needs the upgrade, running occ upgrade")
            self.p.occ(image, "upgrade")
            status = self.p.occ(image, "status", "--output=json")
            st = json.loads(status)
        if st.get("maintenance"):
            # occ upgrade keeps maintenance mode as it found it (on, after a stopped attempt)
            log(f"{image}: maintenance mode is on after the upgrade, turning it off")
            self.p.occ(image, "maintenance:mode", "--off")
            status = self.p.occ(image, "status", "--output=json")
            st = json.loads(status)
        if (
            not st.get("installed")
            or st.get("maintenance")
            or st.get("needsDbUpgrade")
            or not version.startswith(st.get("versionstring", ""))
        ):
            raise Fail(f"after {image}: version {version}, status {status}")
        apps = json.loads(self.p.occ(image, "app:list", "--output=json"))
        missing = REQUIRED_APPS - set(apps.get("enabled", {}))
        if missing:
            raise Fail(f"after {image}: required apps not enabled: {sorted(missing)}")
        log(f"hop {image}: {version} in {elapsed:.0f} s")
        self.save(current_image=image, last_hop=name)
        return elapsed

    def hops(self):
        log("== hops")
        run(self.p.compose + ["stop", "nextcloud"])
        done = self.state.get("hops_done", [])
        for i, image in enumerate(self.hop_images(), 1):
            name = f"{i:02d}-{image.rsplit(':', 1)[-1].replace('-apache', '')}"
            if name in done:
                log(f"hop {image}: done earlier, skipped")
                continue
            self.snapshot(f"before-{name}")
            self.hop(image, name)
            done.append(name)
            self.save(hops_done=done)

    def final(self):
        log(f"== final: {self.args.target}")
        run(self.p.compose + ["stop", "nextcloud"])
        self.snapshot("before-final")
        self.hop(self.args.target, "final")
        if self.args.dockerfile:
            self.p.set_env(NEXTCLOUD_DOCKERFILE=self.args.dockerfile)
        run(["docker", "tag", self.args.target, self.p.nextcloud["image"]])
        run(self.p.compose + ["up", "-d", "nextcloud"])
        for _ in range(120):
            r = run(
                self.p.compose
                + [
                    "exec",
                    "-T",
                    "nextcloud",
                    "curl",
                    "-fs",
                    "-m",
                    "5",
                    "http://localhost/status.php",
                ],
                check=False,
            )
            if r.returncode == 0 and '"installed":true' in r.stdout:
                break
            time.sleep(3)
        else:
            raise Fail("Nextcloud did not come up on the target image")
        log("applying the configuration (applyconfig.py)")
        run(self.p.compose + ["exec", "-T", "nextcloud", "python3", "/applyconfig.py"])
        self.save(final=self.p.installed_version(self.args.target))

    def check(self):
        log("== checks")
        after = self.shares()
        before = (self.snapshots / "shares-before.txt").read_text().strip()
        (self.snapshots / "shares-after.txt").write_text(after + "\n")
        if before != after:
            raise Fail(
                "the shares differ before and after:\n"
                + "\n".join(
                    line for line in set(before.splitlines()) ^ set(after.splitlines())
                )
            )
        log(f"shares: {len(after.splitlines())} rows, identical")
        r = run(["bash", str(DEPLOY / "runtest.sh")], check=False)
        log(r.stdout.strip().splitlines()[-1] if r.stdout else "runtest.sh: no output")
        if r.returncode != 0:
            raise Fail(
                "runtest.sh failed:\n"
                + "\n".join(
                    line for line in r.stdout.splitlines() if line.startswith("FAIL")
                )
            )
        self.save(checked=datetime.datetime.now().isoformat())


def main():
    global LOG
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument(
        "-f",
        dest="compose_files",
        action="append",
        help="compose file(s), as for docker compose",
    )
    ap.add_argument(
        "--snapshots",
        default=str(DEPLOY / "jump-snapshots"),
        help="where snapshots, logs and the state go",
    )
    ap.add_argument(
        "--target",
        default="iffregistry.fz-juelich.de/weber/data-management-system/nextcloud:35",
        help="our final image",
    )
    ap.add_argument(
        "--dockerfile",
        default="Dockerfile.35",
        help="NEXTCLOUD_DOCKERFILE for the compose build of the final image",
    )
    ap.add_argument(
        "--registry",
        default="",
        help="prefix of the mirrored hop images, e.g. iffregistry.fz-juelich.de/weber/data-management-system/mirror/",
    )
    ap.add_argument("--pg-image", default="postgres:16")
    ap.add_argument(
        "--pg-data",
        default=None,
        help="data directory for the new PostgreSQL (default: <old>-16)",
    )
    ap.add_argument(
        "--expect-version",
        default="23.0.3",
        help="the installed version the jump starts from",
    )
    ap.add_argument(
        "phase",
        nargs="?",
        default="all",
        choices=["preflight", "db-upgrade", "hops", "final", "check", "all", "restore"],
    )
    ap.add_argument("name", nargs="?", help="snapshot name for restore")
    args = ap.parse_args()
    compose_files = [
        Path(f).resolve()
        for f in (
            args.compose_files
            or [DEPLOY / "docker-compose.yml", DEPLOY / "docker-compose.override.yml"]
        )
    ]
    os.chdir(DEPLOY)
    Path(args.snapshots).mkdir(parents=True, exist_ok=True)
    LOG = open(Path(args.snapshots) / "jump.log", "a")
    log(f"jump.py {' '.join(sys.argv[1:])}")
    try:
        project = Project(compose_files, DEPLOY / ".env")
        jump = Jump(project, args)
        if args.phase == "restore":
            if not args.name:
                raise Fail("restore needs the snapshot name")
            jump.restore(args.name)
            return
        phases = (
            ["preflight", "db-upgrade", "hops", "final", "check"]
            if args.phase == "all"
            else [args.phase]
        )
        for phase in phases:
            getattr(jump, phase.replace("-", "_"))()
        log("done")
    except Fail as e:
        log(f"STOPPED: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
