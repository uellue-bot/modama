#!/usr/bin/env python3

import json
import os
import subprocess

# The tree is at /var/www/html (the volume of the official image) or, in the read-only
# image of Dockerfile.35-readonly, served from /usr/src/nextcloud with config mounted there
TREE = (
    "/usr/src/nextcloud"
    if os.path.exists("/usr/src/nextcloud/config/config.php")
    else "/var/www/html"
)
OCC = ("sudo", "-u", "www-data", "php", "-d", "memory_limit=-1", f"{TREE}/occ")


def occ(*args, occ_quiet=False, **kwargs):
    command = OCC + args
    if not occ_quiet:
        print(command)
    else:
        print("printing command and output suppressed")
    try:
        result = subprocess.run(
            command, capture_output=True, check=True, text=True, **kwargs
        )
        if not occ_quiet:
            print(result.stdout)
        return result
    except subprocess.CalledProcessError as e:
        if not occ_quiet:
            print(e.returncode, e.stdout, e.stderr)
        raise


if __name__ == "__main__":
    occ("user:disable", "root")

    for app in (
        "federation",
        "files_external",
        "files_sharing",
        "files_trashbin",
        "files_versions",
        "theming",
        "user_ldap",
    ):
        # Make sure database is initialized for
        # the app in question
        try:
            occ("app:disable", app)
        except subprocess.CalledProcessError:
            pass
        occ("app:enable", app)

    for app in ("weather_status", "user_status", "survey_client", "firstrunwizard"):
        try:
            occ("app:disable", app)
        except subprocess.CalledProcessError:
            pass

    # Disable skeleton and template: Only external storage in user folder
    occ("config:system:set", "skeletondirectory")
    occ("config:system:set", "templatedirectory")

    # Show files after logging in
    occ("config:system:set", "defaultapp", '--value="files"')

    # Properly initialize LDAP config
    try:
        occ("ldap:delete", "s01")
    except subprocess.CalledProcessError:
        pass
    occ("ldap:create-empty-config")

    occ("config:import", "/nextcloud-config.json")
    occ("config:import", "/nextcloud-site-config.json")
    # pipe for www-data read permission
    # Passwords, salts and such
    with open("/nextcloud-config-secret.json", "r", encoding="UTF-8") as f:
        occ("config:import", stdin=f)

    # Apply URL rewrite for subfolder; in the read-only image .htaccess is generated at
    # build time (Dockerfile.35-readonly) and the tree cannot be written
    if TREE == "/var/www/html":
        occ("maintenance:update:htaccess")

    # The external storage: the one of /externalstorage.json. An existing mount of the
    # same mount point, backend and mechanism is updated in place; deleting and importing
    # it would delete its oc_storages row and file cache with it (files_external's
    # StoragesService::removeStorage), and every share of its content would dangle.
    with open("/externalstorage.json", "r", encoding="UTF-8") as f:
        wanted = json.load(f)
    if len(wanted) != 1:
        raise RuntimeError(
            "Number of external storages in /externalstorage.json is not 1!"
        )
    wanted = wanted[0]

    externals = json.loads(occ("files_external:list", "--output=json").stdout)
    same = [
        e
        for e in externals
        if e["mount_point"] == wanted["mount_point"]
        and e["storage"] == wanted["storage"]
        and e["authentication_type"] == wanted["authentication_type"]
    ]
    for external in externals:
        if external not in same[:1]:
            occ("files_external:delete", "--yes", str(external["mount_id"]))
    if same:
        mount_id = str(same[0]["mount_id"])
        for key, value in wanted["configuration"].items():
            occ(
                "files_external:config",
                mount_id,
                key,
                json.dumps(value) if isinstance(value, bool) else str(value),
            )
        for key, value in wanted["options"].items():
            occ(
                "files_external:option",
                mount_id,
                key,
                json.dumps(value) if isinstance(value, bool) else str(value),
            )
    else:
        occ("files_external:import", "/externalstorage.json")

    externals = json.loads(occ("files_external:list", "--output=json").stdout)
    if len(externals) != 1:
        raise RuntimeError("Number of external storages is not 1!")

    with open("/externalstorage_pw", "r", encoding="UTF-8") as f:
        pw = f.read()
        occ(
            "files_external:config",
            str(externals[0]["mount_id"]),
            "password",
            pw,
            occ_quiet=True,
        )

    occ("theming:config", "logo", "/Icon-Nextcloud.svg")
    occ("theming:config", "logoheader", "/Icon-Nextcloud.svg")
    occ("theming:config", "favicon", "/favicon.jpg")

    # OPcache keeps config.php for 60 s: reload Apache so that the changes are live at
    # once. apachectl exists in every official image; `service apache2` does not in 35's.
    # In the admin container of the read-only deployment no Apache runs: nothing to reload.
    if os.path.exists("/run/apache2/apache2.pid"):
        subprocess.run(
            ("apachectl", "-k", "graceful"), capture_output=True, check=True, text=True
        )
    else:
        print("no Apache in this container, nothing to reload")
