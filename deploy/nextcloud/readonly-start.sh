#!/bin/sh
# Start of the read-only Nextcloud image (Dockerfile.35-readonly). The served container
# writes nothing that is executed: the tree is the image's, config is mounted read-only and
# NC_config_is_read_only is set. So this only checks that the database matches the code
# (the admin service upgrades: docker-compose.readonly.yml) and starts Apache.
set -eu
cd /usr/src/nextcloud
if [ -f config/config.php ]; then
    status=$(php occ status --output=json 2>/dev/null || echo '{}')
    case "$status" in
        *'"needsDbUpgrade":true'*)
            echo "the database needs the upgrade to this image's version: run the admin service's 'occ upgrade' first" >&2
            exit 1 ;;
        *'"maintenance":true'*)
            echo "maintenance mode is on: turn it off with the admin service ('occ maintenance:mode --off')" >&2
            exit 1 ;;
        *'"installed":true'*) ;;
        *)
            echo "Nextcloud is not installed or not reachable: $status" >&2
            exit 1 ;;
    esac
fi
exec apache2-foreground
