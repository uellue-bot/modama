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

**The strict model, which is the one the concern of #213 requires** (the test deployment runs it since
2026-11-05): `config/config.php` and every `*.config.php` beside it are PHP that Nextcloud executes on every
request, so a writable config directory would let a compromised container plant code that survives a recreate.
Therefore the served container gets the config directory mounted read-only and is told so through the environment
(`NC_config_is_read_only=true`; Nextcloud reads `NC_<key>` overrides, so the option is not written into the file),
the directory is sanitised at the switch to the one file that must exist, `config.php`, rebuilt from its known keys
by `nextcloud/jump/readonly-config.sh` (the ten snippets copied by the 23 install carry nothing that is not in
`config.php` by now; `apps_paths` is rewritten for the baked tree with `custom_apps` not writable), Apache denies
`config/` by its own configuration, and the start script writes nothing: it refuses to start if the database needs
the upgrade or maintenance mode is on. Every write to the configuration or the schema is done by the **`admin`
service** of `docker-compose.readonly.yml` (profile `admin`: the same image, config writable, no flag, run on
purpose and gone afterwards): `admin occ upgrade`, `admin python3 /applyconfig.py`, `admin occ config:system:set`.
What stays writable in the served container: the data directory (user files, served only through Nextcloud, never
as code), `/tmp` and `/run` (tmpfs, per container), the empty `/var/www/html` tmpfs.

Verified on the strict model: `runtest.sh` 44/44, the seeded shares 8/8, the real-back-end probe identical to the
read-write 35 deployment; from inside as www-data the tree, `apps`, `custom_apps`, `config` and `/etc` are
read-only and an `occ` write is refused ("Config is set to be read-only"); `config/config.php` is 404 over the
web; `admin` writes and `applyconfig.py` work. The upgrade path (verified on the writable variant, the same code):
an image with the patch revision bumped, `admin occ upgrade`, recreate; going back to a lower image is refused by
Nextcloud itself ("downgrading is not supported"): revisions only go up, a rollback restores the database too. A
lesson for every script that calls `occ` in the served container: `sudo` scrubs the environment and with it the
flag, so `occ` runs as www-data through `docker compose exec -u www-data` instead. Left: the carve-out and
sanitising as a phase of `jump.py`; mirroring; the `*.config.php` of the image that read `REDIS_HOST` etc. are not
needed any more, but the variables are still passed.

**What upstream and others say about it (looked up 2026-11-05, nothing invented):** no official recipe for a
read-only served container exists. Upstream supports the two ingredients: `config_is_read_only` is documented in
`config.sample.php` ("In certain environments, it is desired to have a read-only configuration file. When this
switch is set to `true`, writing to the config file will be forbidden. [...] when updating Nextcloud, it is required
to make the configuration file writable again and to set this switch to `false` for the update process"), with the
`NC_<key>` environment override ("Example for CLI: `NC_serverid=42 occ config:list system`"), and `apps_paths` has
its `writable` key; the hardening guide recommends the data directory outside the web root and `NEXTCLOUD_CONFIG_DIR`
to move `config/` out of it (nothing about a read-only tree). The docker README runs `occ` as
`docker exec --user www-data … php occ`, recommends custom volumes "if possible read-only", and its entrypoint
model is the opposite of ours (it writes the tree into `/var/www/html` at every start). Asked for immutable files
(nextcloud/docker #381, 2018: mount only `config`, `custom_apps`, `themes`, `data`), the maintainers answered that
the image targets small setups and larger ones should build a derived image with their own entrypoint; asked for a
read-only root filesystem (nextcloud/helm #532, 2024), a collaborator answered that the writable persistent
directories are "just how nextcloud works", the issue is open and nothing was implemented. So the model here follows
upstream's advice (a derived image, upstream's own code does the writes, as www-data, through a separate run of the
same image), but is not described by upstream; the upgrade step is exactly upstream's documented one for a read-only
config ("make it writable again for the update"), done by the `admin` service without ever editing the flag.
Sources: `config/config.sample.php` of nextcloud/server; `docs.nextcloud.com/server/latest/admin_manual/installation/
harden_server.html`; `github.com/nextcloud/docker` README, issues #381; `github.com/nextcloud/helm` issue #532.

## Status

2026-11-05: implemented (`deploy/nextcloud/jump/`, README there) and rehearsed once on the test deployment with
seeded data: about 13 minutes from 23.0.3 to our 35 image, all checks passing; the figures and the differences
from 23 are in the handoff note (`docs/plans/nextcloud-upgrade-handoff.md`, "The jump"). Not yet rehearsed: a
desktop client that synced before the jump; a production-like volume of data; the rollback to PostgreSQL 12.

## Open before the production run

* Target: 35.0.2 (what the tests ran on) or 35.0.3 (due 2026-11-12)? The hop list makes it a parameter.
* Production PostgreSQL version and the downtime window (2.2).
* Test data for the rehearsal: which share types are in use in production (2.2: query `oc_share` read-only).
* `occ db:schema:check -v` after the jump: on the rehearsed database `occ upgrade` (2026-11-05) reports
  `oc_share_external.id` differing in autoincrement and an unexpected index `text_steps_doc_id_id_index`; the
  upgrade completes anyway. To add to the check phase and to look at before production.
