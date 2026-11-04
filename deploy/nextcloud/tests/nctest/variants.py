"""Nextcloud image variants: the official image plus a subset of our patch parts.

A variant is named by a string:

  stock              the official image, no patch parts
  patched            all parts of deploy/nextcloud/patches/
  parts:a,b          only the named parts; a name is the file name without ".patch"
                     or without the number in front ("dav-errors" for
                     "20-dav-errors")
  image:<tag>        an image that exists already, for example the production image
"""

import fcntl
import hashlib
import subprocess
from pathlib import Path

NEXTCLOUD_DIR = Path(__file__).resolve().parents[2]
PATCHES = NEXTCLOUD_DIR / "patches"
DOCKERFILE = NEXTCLOUD_DIR / "tests" / "Dockerfile.variant"
LOCK = Path("/tmp/nctest-build.lock")


def all_parts():
    return sorted(p.stem for p in PATCHES.glob("*.patch"))


def parts_of(variant):
    """The patch parts of a variant, in the order in which they are applied."""
    if variant == "stock" or variant.startswith("image:"):
        return []
    if variant == "patched":
        return all_parts()
    if variant.startswith("parts:"):
        known = all_parts()
        chosen = set()
        for name in variant[len("parts:") :].split(","):
            matches = [k for k in known if k == name or k.split("-", 1)[-1] == name]
            if len(matches) != 1:
                raise ValueError(f"patch part {name!r} not found in {PATCHES}: {known}")
            chosen.add(matches[0])
        return [k for k in known if k in chosen]
    raise ValueError(f"unknown variant {variant!r}")


def tag(version, variant):
    if variant.startswith("image:"):
        return variant[len("image:") :]
    parts = parts_of(variant)
    digest = hashlib.sha256()
    for part in parts:
        digest.update(part.encode() + (PATCHES / f"{part}.patch").read_bytes())
    # The content hash makes a changed patch a new image, never a stale one.
    name = "stock" if not parts else "p" + digest.hexdigest()[:10]
    return f"nctest/nextcloud:{version}-{name}"


def ensure_image(version, variant, log=print):
    """Build the image of a variant unless it exists; returns its tag."""
    image = tag(version, variant)
    if variant.startswith("image:"):
        return image
    # Several runs may want the same image at the same time: one builds, the others wait.
    with open(LOCK, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if (
            subprocess.run(
                ["docker", "image", "inspect", image], capture_output=True
            ).returncode
            == 0
        ):
            return image
        log(f"building {image} (parts: {parts_of(variant) or 'none'})")
        subprocess.run(
            [
                "docker",
                "build",
                "--quiet",
                "-f",
                str(DOCKERFILE),
                "--build-arg",
                f"NEXTCLOUD_VERSION={version}",
                "--build-arg",
                f"PARTS={' '.join(parts_of(variant))}",
                "-t",
                image,
                str(NEXTCLOUD_DIR),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
        )
    return image
