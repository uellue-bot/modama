#!/bin/sh
# Start of the read-only Nextcloud image (Dockerfile.35-readonly): the database is brought
# to the image's version if it is behind (occ upgrade does nothing otherwise; run as root
# it switches to the owner of config.php, www-data), then Apache. Nothing is written to the
# tree; config and data are the mounts.
set -eu
cd /usr/src/nextcloud
if [ -f config/config.php ]; then
    php occ upgrade
    php occ maintenance:mode --off > /dev/null
fi
exec apache2-foreground
