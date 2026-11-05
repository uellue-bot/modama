#!/bin/bash
# The sanitised config directory for the read-only Nextcloud (#213): from the html volume
# of the running deployment only config.php is taken, every other file that Nextcloud would
# execute (the *.config.php snippets, copied once by the 23 install) is left behind: their
# values are in config.php already. apps_paths is rewritten for the baked tree with
# custom_apps not writable. The result is owned by www-data and nothing is writable by
# the group or others; the served container mounts it read-only.
#
#   readonly-config.sh [SOURCE_HTML_DIR] [TARGET_CONFIG_DIR]
#
# Defaults: deploy/testfolder/nextcloud-html and deploy/testfolder/nextcloud-config. Run
# with the Nextcloud service stopped. Needs the 35 image for php and the ownership.
set -euo pipefail
cd "$(dirname "$0")/../.."    # deploy/
SRC=${1:-$PWD/testfolder/nextcloud-html}
DST=${2:-$PWD/testfolder/nextcloud-config}
IMAGE=iffregistry.fz-juelich.de/weber/data-management-system/nextcloud:35
[ -f "$SRC/config/config.php" ] || { echo "no config.php in $SRC/config" >&2; exit 1; }
docker run --rm -v "$SRC/config:/src:ro" -v "$(dirname "$DST"):/dst" --entrypoint sh "$IMAGE" -c '
set -eu
target=/dst/'"$(basename "$DST")"'
rm -rf "$target.new" && mkdir "$target.new"
# config.php with apps_paths for the baked tree; the write goes through PHP so that the
# file stays valid PHP whatever the input holds
php -r '"'"'
require "/src/config.php";
$CONFIG["apps_paths"] = [
    ["path" => "/usr/src/nextcloud/apps", "url" => "/apps", "writable" => false],
    ["path" => "/usr/src/nextcloud/custom_apps", "url" => "/custom_apps", "writable" => false],
];
unset($CONFIG["config_is_read_only"]);
file_put_contents("'"'"'"$target.new"'"'"'/config.php", "<?php\n\$CONFIG = " . var_export($CONFIG, true) . ";\n");
'"'"'
chown -R www-data:www-data "$target.new"; chmod 750 "$target.new"; chmod 640 "$target.new/config.php"
php -l "$target.new/config.php" > /dev/null
if [ -d "$target" ]; then rm -rf "$target.previous"; mv "$target" "$target.previous"; fi
mv "$target.new" "$target"
echo "left behind in $target.previous (if any) and not taken:"; ls /src | grep -v "^config.php$" | sed "s/^/  /"
echo "sanitised config at $target: $(ls "$target" | tr "\n" " ")"
'
