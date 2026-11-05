#!/bin/bash
# Runs upstream Nextcloud's test suites on the tree in /server, the way autotest.sh does
# with sqlite: a fresh install into /dev/shm, every app enabled, then phpunit with the
# autotest configuration. JUnit results go to $OUT (default /out).
#
#   /run-in-container.sh SUITE...
#
# SUITE: storage   tests/lib/Files/Storage (Common, Local, wrappers: part 30 touches Common.php)
#        trashbin  apps/files_trashbin/tests (part 30)
#        dav       apps/dav/tests/unit/Connector/Sabre (the DAV connector)
#        external  apps/files_external/tests without the backends (part 10: mechanisms, app)
#        webdav    apps/files_external/tests/Storage/WebdavTest.php against the WebDAV stub of
#                  the patch tests, started here (the DAV storage: part 20)
#        anything else: a path as autotest.sh takes it, relative to tests/
set -euo pipefail
cd /server
OUT=${OUT:-/out}
mkdir -p "$OUT"
PHPUNIT=""
for candidate in ./lib/composer/bin/phpunit ./vendor-bin/phpunit/vendor/bin/phpunit; do
    [ -x "$candidate" ] && PHPUNIT=$candidate && break
done
[ -n "$PHPUNIT" ] || { echo "no phpunit in the tree" >&2; exit 2; }

DATADIR=/dev/shm/data-autotest
rm -rf "$DATADIR" config/config.php
mkdir -p "$DATADIR"
cp tests/preseed-config.php config/config.php
echo "== installing into sqlite"
php ./occ maintenance:install --database=sqlite --database-name=oc_autotest \
    --admin-user=admin --admin-pass=admin --data-dir="$DATADIR" > "$OUT/install.log" 2>&1 \
    || { tail -5 "$OUT/install.log"; exit 3; }
(cd tests && php -f enable_all.php > "$OUT/enable_all.log" 2>&1) || true
# the WebDAV backend of the webdav suite runs in this container: Nextcloud's HTTP client
# refuses local hosts unless told otherwise (autotest-external.sh does the same)
php ./occ config:system:set --value true --type boolean allow_local_remote_servers > /dev/null
echo "$(git log --oneline -1 | cut -c1-70); phpunit $($PHPUNIT --version | head -1)"

failed=0
for suite in "$@"; do
    cfg=phpunit-autotest.xml
    case "$suite" in
        storage) path=lib/Files/Storage ;;
        trashbin) path=../apps/files_trashbin/tests ;;
        dav) path=../apps/dav/tests/unit/Connector/Sabre ;;
        external)
            php ./occ app:enable files_external > /dev/null
            cfg=phpunit-autotest-external.xml
            path="" ;;
        webdav)
            php ./occ app:enable files_external > /dev/null
            python3 /davstub.py --dav-port 8080 --control-port 8081 --password pass > "$OUT/davstub.log" 2>&1 &
            for _ in $(seq 1 30); do curl -sf -o /dev/null http://127.0.0.1:8081/health && break; sleep 0.5; done
            cat > apps/files_external/tests/config.webdav.php <<'EOF'
<?php
return [
    'run' => true,
    'host' => '127.0.0.1:8080/',
    'user' => 'test',
    'password' => 'pass',
    'root' => '',
    'wait' => 0,
];
EOF
            path=../apps/files_external/tests/Storage/WebdavTest.php ;;
        *) path=$suite ;;
    esac
    echo "== $suite ($cfg $path)"
    if (cd tests && "../$PHPUNIT" --configuration "$cfg" --log-junit "$OUT/$suite.xml" $path) > "$OUT/$suite.log" 2>&1; then
        tail -1 "$OUT/$suite.log"
    else
        failed=$((failed + 1))
        grep -E '^(Tests:|OK|FAILURES|ERRORS|No tests)' "$OUT/$suite.log" | tail -2 || tail -3 "$OUT/$suite.log"
    fi
done
exit $failed
