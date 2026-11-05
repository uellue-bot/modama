# Upstream Nextcloud's own test suite on a tree with our patch parts, for the areas we
# touch (docs/requirements/nextcloud-upgrade.md, 2.7). The base is our 35 image, for its
# PHP and extensions; the tree is nextcloud/server at the release tag with its 3rdparty
# submodule and the dev dependencies (phpunit 11.5 through vendor-bin), which the
# release image does not ship.
#
# Built by run.sh with the build context deploy/nextcloud/:
#   docker build -f tests/upstream/Dockerfile --build-arg PARTS="10-loginusername ..." deploy/nextcloud
ARG NEXTCLOUD_VERSION=35.0.2
FROM nextcloud:${NEXTCLOUD_VERSION}-apache
ARG NEXTCLOUD_VERSION

RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    --mount=target=/var/lib/apt/lists,type=cache,sharing=locked \
    apt-get -y update && apt-get -y --no-install-recommends install git unzip patch python3

RUN curl -fsSL https://getcomposer.org/installer -o /tmp/composer-setup.php \
    && php /tmp/composer-setup.php --install-dir=/usr/local/bin --filename=composer --quiet \
    && rm /tmp/composer-setup.php

# The release tag with its 3rdparty submodule, shallow
RUN git clone --depth 1 --branch "v${NEXTCLOUD_VERSION}" --recurse-submodules --shallow-submodules \
        https://github.com/nextcloud/server /server \
    && cd /server && git config user.email upstream-tests@example.invalid && git config user.name "upstream tests"

# Dev dependencies: composer install runs `composer bin all install` (vendor-bin/phpunit)
RUN --mount=type=cache,target=/root/.composer/cache \
    cd /server && COMPOSER_ALLOW_SUPERUSER=1 composer install --no-interaction --no-progress --quiet \
    && test -x lib/composer/bin/phpunit

# Our patch parts, applied to the git tree (same layout as /usr/src/nextcloud), as a commit
# so that autotest.sh's `git checkout tests/data` leaves them alone
ARG PARTS=""
COPY patches-35/ /usr/src/nextcloud-patches/
RUN set -eu; cd /server; \
    if [ -n "$PARTS" ]; then \
        for part in $PARTS; do \
            echo "== $part"; \
            patch -p2 -l --no-backup-if-mismatch < "/usr/src/nextcloud-patches/$part.patch"; \
        done; \
        git add -A && git commit -q -m "patch parts: $PARTS"; \
    fi

# The WebDAV stub of the patch tests as the backend of files_external's WebdavTest
COPY tests/davstub/davstub.py /davstub.py
COPY tests/upstream/run-in-container.sh /run-in-container.sh
WORKDIR /server
ENTRYPOINT ["/run-in-container.sh"]
