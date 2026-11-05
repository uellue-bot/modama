# The jump: Nextcloud 23.0.3 to 35.x

Design note, 2026-11-05. Requirements: `docs/requirements/nextcloud-upgrade.md`, scenario S8 and 2.2. State of the
work around it: `docs/plans/nextcloud-upgrade-handoff.md`.

## What it has to do (S8)

One procedure for the rehearsal in a VM and for production: from a 23.0.3 deployment with its data to the current
version running our image, the hops, the checks between them and the final switch done by the procedure. It ends with
the current version running and the user-level checks passing, or at the hop where it stopped, with that hop's state
restorable. Shares keep their links and permissions, the external storage is reachable through the patched mechanism,
a desktop client that had synced before still syncs.

## Decisions (principal, 2026-11-05)

* The patch set is ported to 35 first (done: `deploy/nextcloud/patches-35/`), so the rehearsal ends on our image.
* PostgreSQL 12 to 16 before the first hop: one database change while still on a known version, every snapshot in
  one format. Production's version is still unknown (open question); the procedure handles "already new enough".
* A per-hop snapshot is the database dump plus `nextcloud-html` (config, apps, version); the data directory is not
  copied, the hops only add to `appdata` and never touch user files. The snapshot before the first hop is the
  rollback point of the whole jump (database at 12, html at 23.0.3).
* The rehearsal runs without #213 on stock hops; the real procedure ends in the desired state with #213 in place.
  Custom logic is kept to a minimum: Nextcloud's own upgrade path does the upgrading, our code only sequences,
  snapshots and checks. We cannot control how Nextcloud develops and will keep our patch set for the foreseeable
  future; the only assumption is that upstream's upgrade of upstream's image is reasonably well tested.

## How a hop works: the official entrypoint, not our code

The official image's `/entrypoint.sh` does the upgrade when it starts Apache: it compares `version.php` of the image
with the one in the `/var/www/html` volume, refuses a downgrade and a skipped major, rsyncs the image's tree into the
volume (keeping `config`, `data`, `custom_apps`, `themes`), and runs `occ upgrade`. With `NEXTCLOUD_UPDATE=1` it does
all of that for any command and then runs the command, so

    docker run --rm -e NEXTCLOUD_UPDATE=1 <db and redis env> -v <html>:/var/www/html -v <data>:/var/local/nextclouddata nextcloud:<hop>-apache true

is one complete hop, with no Apache started and no logic of ours. The procedure is a loop over the hop images with a
snapshot before and checks after each. The same mechanism takes the final step onto our image (its `version.php`
carries the patch revision as the fifth field, which the entrypoints of 28 to 35 honour: the patch tests' P7 control).

Hop images (official `nextcloud:<v>-apache`, every one exists on Docker Hub, checked 2026-11-04): 23.0.12, 24.0.12,
25.0.13, 26.0.13, 27.1.11, 28.0.14, 29.0.16, 30.0.17, 31.0.14, 32.0.15, 33.0.10, 34.0.5, then our 35 image. They are
mirrored into our registry before the jump (Docker Hub may drop old tags); the procedure takes the image prefix as a
parameter. The hop list is data in the procedure, not code.

## The procedure, phase by phase

0. **Preflight** (no change): the installed version in the volume is the one expected (23.0.3.2.7), the database
   version, free space for the snapshots, all hop images pullable, the routine backup of the night exists. Stop the
   Nextcloud service (users see the maintenance page of the proxy; cron stops with it).
1. **Database**: `pg_dumpall` from PostgreSQL 12, restore into a PostgreSQL 16 data directory, switch the `db`
   service to `postgres:16`, verify (row counts of the big tables, `occ status` against the new database with the
   old image). The old data directory stays until the jump is accepted.
2. **Hops**: for each image: snapshot, the hop run above, then the checks that need no Apache: `occ status`
   (installed, the version is the hop's), `occ app:list` (the apps we rely on still enabled: files_external,
   files_sharing, files_trashbin, files_versions, user_ldap, theming, federation), `occ db:add-missing-*` output,
   the per-hop time in the log. The external storage configured with `password::loginname` is expected to be
   "invalid" on the stock hops (the 2026-04 attempt saw that) and must survive untouched in `oc_external_*`.
   On failure the procedure stops; `restore <hop>` puts the snapshot before that hop back.
3. **Final**: the hop onto our 35 image (`patches-35/`), then `applyconfig.py` (LDAP, external storage with
   `password::loginname`, theming, htaccess), start the service.
4. **Checks**, user-level: `runtest.sh` (login through LDAP, the external storage through the gateway); the shares:
   `oc_share` rows before the jump and after (id, type, owner, path, permissions, token, expiration): identical;
   the real-back-end probe of the patch tests (`deploy/nextcloud/tests/real-backend/probe.py`) against the upgraded
   deployment: refused deletes, back-end 502, private folders behave as on 23 patched; a desktop client sync (manual
   in the rehearsal: a client that synced before the jump syncs after it).
5. **Accept or roll back**: on acceptance the pre-jump snapshot and the PostgreSQL 12 directory are kept for the
   agreed time; on rollback: the Nextcloud image back to 23, `db` back to `postgres:12` on its old directory, html
   from the pre-jump snapshot.

Logs: one file per run with the phases, each hop's duration and each check's result, so that the rehearsal gives the
principal the figures (2.2: "note the per-hop time in the rehearsal logs, no more").

## Where it lives

`deploy/nextcloud/jump/`: `jump.py` (the procedure: phases, hops, snapshots, checks; standard library and the
`docker` CLI, like the test harness), `restore.py`, `seed.py` (test data for the rehearsal: users of the test
directory, shares of every type in use, files in the external storage, a synced folder), `README.md` (how to rehearse
in the VM and how to run it in production). The deployment's compose files get the `db` image as a variable and the
`NEXTCLOUD_UPDATE` run as a one-shot service, so that the procedure uses the same compose project as production.

## #213 in the final image

The rehearsal leaves the volume model as it is. For the real procedure the final image is the one of #213: the tree
served from the image, read-only, with `config`, `data` and (empty) `custom_apps` outside; nothing external executed.
What the entrypoint-driven hop means for it: the upgrade onto the baked image is still "version in the image newer
than in the config's version" and `occ upgrade`, which upstream runs from the entrypoint; with a read-only tree the
rsync into `/var/www/html` has nothing to do, and `occ upgrade` writes only the database and `config.php`. So the
baked image can use the same `NEXTCLOUD_UPDATE=1` run as a one-shot admin container with the config writable, and
serve read-only afterwards. To settle in the spike (requirements 2.11): `config.php` read-only while Nextcloud runs,
`.htaccess` generated at build time, the entrypoint's `redis-session.ini` and `a2disconf remoteip` moved to build
time, and the production secrets moved out of the html volume. The idea of baking the image *through* upstream's
entrypoint (run it at build time) does not work for the upgrade itself, which needs the database; it does work for
the tree: the image's `/usr/src/nextcloud` is already what the entrypoint would rsync.

## #213: what the spike on the test deployment showed (2026-11-05)

Built: `deploy/nextcloud/Dockerfile.35-readonly` (on top of the 35 image), `deploy/nextcloud/readonly-start.sh`,
`deploy/docker-compose.readonly.yml`. The served tree is the one the image already carries at `/usr/src/nextcloud`
(Apache's document root changed at build; the base image's `VOLUME /var/www/html` cannot be made a read-only volume,
Docker refuses read-only anonymous volumes and a named one would go stale, so that path is an empty tmpfs). The
container root is read-only; writable are `config` (its own bind mount, carved out of the html volume once),
the data directory, `custom_apps` (empty tmpfs) and tmpfs scratch. Baked at build: `.htaccess` (generated by
`occ maintenance:update:htaccess` against a throwaway sqlite install; the rewrite base is `/`, which the image's
`apache-pretty-urls.config.php` has always imposed over our `/nextcloud`, the proxy strips the prefix),
`redis-session.ini`, `a2disconf remoteip`. The start script replaces the entrypoint's volume job, which this model
removes: `occ upgrade` (a no-op unless a new image meets an older database), maintenance mode off, Apache.

Verified: `runtest.sh` 44/44, the seeded shares 8/8, `applyconfig.py` through (it skips `update:htaccess` there),
the real-back-end probe identical to the read-write 35 deployment; from inside, the tree, `apps` and `/etc` are
read-only for www-data. The upgrade path: an image with the patch revision bumped, recreated, brought the database
to 35.0.2.2.2 at start, checks green; going back to the lower image is refused by Nextcloud itself ("downgrading is
not supported", the container loops): revisions only go up, a rollback restores the database too. The stricter
variant, `config` mounted read-only as well: Nextcloud refuses to start unless `config_is_read_only` is set; with it
set, everything a user does works (44/44, shares) and every `occ` write is refused, including unsetting the option
(edit `config.php` directly). So the choice for production: config writable (the model above; upgrades and
`applyconfig.py` work in the running container) or `config_is_read_only` with writes done by a one-off container
that mounts config writable. Left: the carve-out of `config` as a phase of `jump.py`; mirroring; `applyconfig.py`
sets the Redis values into `config.php` so that the image's `redis.config.php` and its environment variables are
not needed (today the variables are kept).

## Status

2026-11-05: implemented (`deploy/nextcloud/jump/`, README there) and rehearsed once on the test deployment with
seeded data: about 13 minutes from 23.0.3 to our 35 image, all checks passing; the figures and the differences
from 23 are in the handoff note (`docs/plans/nextcloud-upgrade-handoff.md`, "The jump"). Not yet rehearsed: a
desktop client that synced before the jump; a production-like volume of data; the rollback to PostgreSQL 12.

## Open before the production run

* Target: 35.0.2 (what the tests ran on) or 35.0.3 (due 2026-11-12)? The hop list makes it a parameter.
* Production PostgreSQL version and the downtime window (2.2).
* Test data for the rehearsal: which share types are in use in production (2.2: query `oc_share` read-only).
