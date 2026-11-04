"""Helpers of the tests of the part 00-version: throwaway images and swapping the
Nextcloud container of a stack for another image on the same volume and database.

Nothing here touches deploy/nextcloud/patches/ or the production Dockerfile. The
throwaway images are `FROM` the image of the variant under test, built from a temporary
context, and removed again by `ThrowawayImages.remove()`.
"""

import re
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

MARKER_PATH = (
    "nctest-marker.txt"  # in /usr/src/nextcloud of an image, and in /var/www/html
)


def docker(*args, check=True, timeout=300):
    return subprocess.run(
        ["docker", *args], capture_output=True, text=True, check=check, timeout=timeout
    )


def image_file(image, path):
    return docker("run", "--rm", "--entrypoint", "cat", image, path).stdout


def version_tuple(version_php):
    """The $OC_Version array of a version.php as a list of ints."""
    m = re.search(r"\$OC_Version\s*=\s*array\(([\d,\s]+)\)", version_php)
    return [int(x) for x in m.group(1).split(",")]


def with_version(version_php, fields):
    return re.sub(
        r"\$OC_Version\s*=\s*array\([\d,\s]+\)",
        "$OC_Version = array(" + ",".join(map(str, fields)) + ")",
        version_php,
    )


class ThrowawayImages:
    """Builds `FROM base` images with a marker file and, optionally, another version.php."""

    def __init__(self, base, slot):
        self.base, self.slot, self.tags = base, slot, []
        self.base_version_php = image_file(base, "/usr/src/nextcloud/version.php")

    def build(self, name, marker, version_fields=None):
        tag = f"nctest/version-throwaway:{self.slot}-{name}"
        with tempfile.TemporaryDirectory(prefix="nctest-version-") as ctx:
            ctx = Path(ctx)
            (ctx / MARKER_PATH).write_text(marker + "\n")
            lines = [
                f"FROM {self.base}",
                f"COPY {MARKER_PATH} /usr/src/nextcloud/{MARKER_PATH}",
            ]
            if version_fields:
                (ctx / "version.php").write_text(
                    with_version(self.base_version_php, version_fields)
                )
                lines.append("COPY version.php /usr/src/nextcloud/version.php")
            (ctx / "Dockerfile").write_text("\n".join(lines) + "\n")
            docker("build", "--quiet", "-t", tag, str(ctx))
        self.tags.append(tag)
        return tag

    def remove(self):
        for tag in self.tags:
            docker("rmi", "-f", tag, check=False)
        self.tags.clear()


@dataclass
class Swap:
    running: bool  # the container serves Nextcloud
    exit_code: int | None  # of the entrypoint, if the container exited
    logs: str  # stdout and stderr of the new container


def swap_nextcloud(stack, image, timeout=300):
    """Replace the nextcloud container by one running `image` on the same volume.

    Like a redeploy with a new image tag. Waits until Nextcloud answers or the
    container has exited (the entrypoint refuses to start), never for a fixed time.
    """
    original = stack.image
    stack.image = image
    try:
        stack.compose("up", "-d", "--no-deps", "nextcloud")
    finally:
        stack.image = original
    container = stack.compose("ps", "-aq", "nextcloud").stdout.strip()
    deadline = time.monotonic() + timeout
    running, exit_code = False, None
    while time.monotonic() < deadline:
        state = docker(
            "inspect", "--format", "{{.State.Status}} {{.State.ExitCode}}", container
        ).stdout.split()
        if state[0] == "exited":
            exit_code = int(state[1])
            break
        try:
            if b'"installed":true' in stack.http("GET", "/status.php", timeout=5).body:
                running = True
                break
        except OSError:
            pass
        time.sleep(1)
    else:
        raise TimeoutError(
            f"nextcloud container with {image} neither served nor exited"
        )
    logs = stack.compose("logs", "--no-color", "--no-log-prefix", "nextcloud").stdout
    return Swap(running, exit_code, logs)


def volume_file(stack, path):
    """Content of a file in the live copy /var/www/html, or None if it is missing."""
    r = stack.compose(
        "exec", "-T", "nextcloud", "cat", f"/var/www/html/{path}", check=False
    )
    return r.stdout if r.returncode == 0 else None


def volume_version(stack):
    return version_tuple(volume_file(stack, "version.php"))


def version_greater_in_image(image, pairs):
    """Run the entrypoint's own `version_greater A B` in the image; list of bools."""
    entry = image_file(image, "/entrypoint.sh")
    func = re.search(r"^version_greater\(\) \{.*?^\}", entry, re.S | re.M).group(0)
    script = (
        func
        + "\n"
        + "\n".join(
            f"if version_greater '{a}' '{b}'; then echo yes; else echo no; fi"
            for a, b in pairs
        )
    )
    out = docker(
        "run", "--rm", "--entrypoint", "sh", image, "-c", script
    ).stdout.split()
    return [x == "yes" for x in out]
