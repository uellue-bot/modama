# The jump: Nextcloud 23.0.3 to 35.x

The procedure that upgrades the deployment's Nextcloud through every major in between, the
same for the rehearsal in a VM and for production. Design and decisions:
`docs/plans/nextcloud-jump.md`.

The upgrading is done by Nextcloud's own images: with `NEXTCLOUD_UPDATE=1` the official
entrypoint compares versions, rsyncs the image's tree into the html volume and runs
`occ upgrade`, for any command, and exits. `jump.py` only sequences the hops, takes a
snapshot before each one, checks after each one and remembers where it is, so that a
stopped run continues where it stopped. It works on the deployment's compose project and
takes the hop containers' mounts, environment and network from `docker compose config`.

## Rehearsal in the VM

```bash
cd deploy
./uptest.sh                                   # the test deployment at 23.0.3
python3 nextcloud/jump/seed.py seed           # files and shares of every type, manifest
docker tag iffregistry.fz-juelich.de/weber/data-management-system/nextcloud:latest \
           iffregistry.fz-juelich.de/weber/data-management-system/nextcloud:23
docker build -f nextcloud/Dockerfile.35 \
    -t iffregistry.fz-juelich.de/weber/data-management-system/nextcloud:35 nextcloud
python3 nextcloud/jump/jump.py all            # preflight, db-upgrade, hops, final, check
python3 nextcloud/jump/seed.py verify         # what bob, carol and the links see: as seeded
```

`jump-snapshots/` (git-ignored) gets the log, the state, the share list before and after,
and one snapshot per hop: `db.sql` (`pg_dumpall`) and `html.tar.gz`. A run that stopped
is continued with the same command; `jump.py restore before-05-27.1.11` puts the
snapshot taken before that hop back (html and database).

## Production

```bash
cd deploy
python3 nextcloud/jump/jump.py -f docker-compose.yml -f docker-compose.prod.yml \
    --registry iffregistry.fz-juelich.de/weber/data-management-system/mirror/ \
    --snapshots /var/local/data-mgmt/jump-snapshots --pg-data /var/local/data-mgmt/postgres16 all
```

Before: mirror the hop images into the registry (`nextcloud:<v>-apache`, the list is in
`jump.py`), build and push the 35 image, take the routine backup, announce the downtime.
`.env` in `deploy/` gets `POSTGRES_IMAGE`, `POSTGRES_DATA` and `NEXTCLOUD_DOCKERFILE` from
the procedure; the compose files read them (`docker-compose.yml`, the override and the
prod file). The old PostgreSQL directory is left in place for the rollback.

## What each phase does and checks

| phase | does | checks |
|---|---|---|
| preflight | records the version in the html volume, the database version, the share list | the version is the expected start (23.0.3), every image is there, free space |
| db-upgrade | stops Nextcloud, snapshot `00-before-the-jump`, `pg_dumpall` from 12, restore into a `postgres:16` on a new directory, sets the roles' passwords again (the dump has md5 hashes, 16 authenticates with scram) and grants the schema `public` to Nextcloud's role (not world-creatable since 15), switches the compose project to it | row counts of `oc_filecache` and `oc_share` equal |
| hops | per image: snapshot, the entrypoint run, `occ upgrade` if the database still needs it, maintenance mode off | `occ status` installed at that version, the required apps enabled |
| final | the same hop onto our image, tag it as the service's image, `up -d`, `applyconfig.py` | `status.php` installed |
| check | `runtest.sh`, the share list after | identical share rows; `runtest.sh` passes |

Then `seed.py verify` (rehearsal) or the user-level checks of production, and the
real-back-end probe of the patch tests (`deploy/nextcloud/tests/real-backend/probe.py`).

## The read-only image (#213) after the jump

Not yet a phase of `jump.py`; by hand on the test deployment (what the spike did,
`docs/plans/nextcloud-jump.md`):

```bash
docker compose stop nextcloud
nextcloud/jump/readonly-config.sh        # config.php alone, sanitised, out of the html volume
docker build -f nextcloud/Dockerfile.35-readonly -t iffregistry.fz-juelich.de/weber/data-management-system/nextcloud:35-readonly nextcloud
RO="docker compose -f docker-compose.yml -f docker-compose.override.yml -f docker-compose.readonly.yml"
$RO up -d nextcloud
$RO --profile admin run --rm admin occ status            # writes, upgrades, applyconfig: the admin service
```

The served container cannot write its configuration (mounted read-only, told so through
`NC_config_is_read_only`); `readonly-config.sh` rewrites `apps_paths` for the baked tree
and leaves the 23 install's `*.config.php` snippets behind in `nextcloud-config.previous`.
The html volume is not used afterwards; keep it until the switch is accepted.

A new image revision (the fifth version field bumped in `patches-35/00-version.patch`) is
taken into use the same way; the served container refuses to start while the database is
behind the image, so the order is:

```bash
docker build -f nextcloud/Dockerfile.35 -t iffregistry.fz-juelich.de/weber/data-management-system/nextcloud:35 nextcloud
docker build -f nextcloud/Dockerfile.35-readonly -t iffregistry.fz-juelich.de/weber/data-management-system/nextcloud:35-readonly nextcloud
$RO stop nextcloud
$RO --profile admin run --rm admin occ upgrade
$RO --profile admin run --rm admin python3 /applyconfig.py   # nextcloud-config.json etc.
$RO up -d nextcloud
```
