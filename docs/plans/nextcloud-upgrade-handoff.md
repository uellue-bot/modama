# Handoff: Nextcloud upgrade work

State at shutdown for a host reboot, 2026-11-04 (afternoon). Branch `nextcloud-upgrade`, cut from `test-deploy`
(the test-deployment MR !176 is in its history; the requirements commit is independent of it).

Read first: `docs/requirements/nextcloud-upgrade.md` (what and why), `docs/plans/nextcloud-patch-tests.md` (the plan),
`deploy/nextcloud/tests/README.md` (how the tests work).

## What is done and committed

| Commit | What |
|---|---|
| d7bd419, 4edeaf5 | requirements (incl. measured propagation of back-end changes) |
| 1aeefe6 | plan |
| 3d850a4 | `nextcloud.patch` split into `deploy/nextcloud/patches/NN-name.patch`, verified identical tree, no more `*.orig` files |
| b97edc5, 011dd0d, 83a20af | test harness: scriptable WebDAV stub, variant images, slot-isolated stacks, matrix runner, version dependent database image |
| cc024cc, fd74814, 0fc6879, 756e2be, 1044ff0 | the first tests of parts P1 (loginusername), P2 (dav-errors), P3 (forbidden-delete), P5 (remote-logging), P7 (version) |
| f2370d7 | P4 (sabre-forbidden) reworked to assert what the user gets; harness: only a failed assertion counts as "reproduced" (`xfail raises=AssertionError`), anything else is a HARNESS ERROR; a skip is "n/a" (inconclusive) |

Verified before the audit hardening: full matrix on 23.0.3 clean twice (stock: 30 passed + 30 expected failures
= reproductions; patched: 57 passed + 3 expected failures = known defects). P4 verified after its rework on 23.0.3
stock / part / patched and 35.0.2 stock.

## Second pass of the tests: reviewed and verified (after the reboot, 2026-11-04)

An independent audit of the tests (`scratchpad/audit-report.md` in the backup) found that P1, P2, P3, P5 and P7 partly
asserted implementation details (database rows, log app and level, internal API calls) and mixed preconditions with
outcomes, so on newer versions they failed for harness reasons. Four agents rewrote them (briefs in
`scratchpad/agent-brief.md`); the rewrite was reviewed against sections B and C of the audit (everything proposed is in,
plus the user-visible outcomes of section C) and verified:

* 23.0.3 full matrix (stock, patched, one job per part): every cell as expected. Stock 34 passed + 37 expected failures,
  all through assertions; patched 67 passed + 4 expected failures (the known defects: revision 10 twice, cold-cache
  refused folder, refused rename answered with 500). No HARNESS ERROR, no skip.
* Stock 28.0.14, 31.0.14, 33.0.10, 35.0.2: no HARNESS ERROR. One control regressed on 33/35
  (`test_control_unexpected_exception_is_logged`) for a timing reason, fixed: Nextcloud 33+ keeps the app config in a
  per-process cache for 3 s (`AppConfig::LOCAL_CACHE_TTL`), which `occ` cannot clear in Apache's processes, so the
  control now waits until the web sees its `remote_*` entry. Harness: the JSON report now records the reason of a skip.

Answers to the three open questions:

1. `dav-errors` on 28 vs 31+: only the MOVE cases differ. On 28 a 500/502 to MOVE leaves the storage usable; MKCOL,
   DELETE and the PROPFIND check take it offline on 28 like on 31+ (the user gets 503). Why MOVE is special on 28 is not
   investigated (not needed: the part is required on every version).
2. Trash bin 31 vs 33: the `oc_files_trash` row left on 33/35 after a refused delete is not user-visible (not listed in
   the trash DAV, the file stays listed and readable, other files deletable). With the DB row demoted to evidence, the
   refused-delete tests pass on all of 28 to 35 stock: upstream handles a refused delete since 28. Still needed on
   every version: the move-to-home case (the copy appears after the next scan of the home).
3. Fifth version field: the control `test_control_the_entrypoint_rolls_out_a_bumped_fifth_field` passes on 28, 31, 33
   and 35 stock, so all these entrypoints honour it; the part only has to add the field.

Other findings of the newer-version runs (stock): `remote-logging` and `loginusername` are needed on every version;
`sabre-forbidden`: the refused file met while scanning a child folder is fetched on 28 and 31, not on 33/35; the
cold-cache and two-levels-down cases are inconclusive on 33/35 (Nextcloud never asks the back-end for the refused
folder: skip, `n/a`). The refused rename within the storage answers 500 on every version (not part of the patch).
Results: `scratchpad/matrix-23/`, `scratchpad/matrix-new/` of this session (JSON and logs per version).

## Applied: tests of propagation of back-end changes (part `propagation`, P8)

Requirement: changes made behind Nextcloud's back reach the user within seconds; long-running inconsistencies stay as
expected-failing tests (not to be fixed now). Measurements and the version boundary are in the requirements, 2.6.
The stub behaves like a POSIX file system (a folder's mtime/etag changes when an entry is added, removed or renamed
in it, not when a file changes in place) and has the control `POST /fs` (`stub.fs(...)`); `test_p8_propagation.py`
has 10 tests (5 web view, 5 sync client, 5 s limit), `expectations/propagation.toml` the rows for 23.0.3
stock/patched and stock 28/31/33/35. Verified on all of them (2026-11-04). Measurement scripts of the first
session: `scratchpad/propagation_probe.py`, `propagation_probe2.py` in the backup.

## Findings worth remembering

* All six patch parts reproduce on stock 23.0.3 and are fixed by their part. On 35.0.2 stock: still needed: the
  `password::loginname` mechanism, back-end 500/502 taking the storage offline (code identical 23 to 35), a refused delete
  leaving a trash row / a refused move leaving a copy, `remote.php` logging. Upstream changed: the cold-cache refused-folder
  case works on 28 to 35 without the Sabre part.
* P4: with the refusal shape of the real back-end (a private folder can be stat-ed, listing it is 403, beneath it 404)
  the case of the issue, a private folder met at a cold cache, fails the listing on stock 23 with 500 and **is fixed by
  the part**; two levels down stock 23 copes. The earlier "unusable with or without the patch" came from the stub
  refusing the folder's own depth-0 PROPFIND, which WSGIDAV never does. 33+ do not list a child folder while listing
  its parent, so the case does not arise there (inconclusive). A folder that becomes private after the user has seen
  it is served from the cache with its old names until it changes ("ghost entries", every version); once it changed,
  opening it answers 403 on 23 (with the part) to 31 and **500 on 33 and 35**.
* P1: last login wins (the stored login name is per user, not per session); the hook stores a row for every login; stock
  `occ user:delete` leaves rows in `oc_storages_credentials` (with the password for `password::logincredentials`);
  e-mail login reaches the back-end as the uid for local users (LDAP users untested).
* P5: the patch logs every unknown `/remote.php/...` request at error level (bots will fill the log).
* P7: patch revision 10 stops the container ("data version higher than image"), `restart: always` makes it a crash loop;
  the production revision is 7.
* Propagation to sync clients: see requirements 2.6; cron (#131) matters.
* OPcache keeps `config.php` for 60 s: `occ` changes need an Apache reload in production (applyconfig.py ends with one);
  the test stack disables the delay (`php-nctest.ini`). App config (`config:app:set`) on 33+: visible to the web within
  3 s (`AppConfig::LOCAL_CACHE_TTL`, APCu per process), no reload needed; immediate on 23 to 31.
* Nextcloud 33+ needs the database to exist at install and PostgreSQL 14+ (harness handles it).

## Not started

Version matrix expectations for 28/31/33/35 (the observed results above are the input; `issue` texts per version
are the "still needed" documentation the principal wants); the real-back-end (WSGIDAV) confirmation of P2 to P4; the upstream Nextcloud
test suite on the patched tree ("all normal tests must pass except where we change behaviour"); the **jump** script
(23.0.3 to 35.x, stock intermediate hops, `applyconfig.py` afterwards, share checks; hop images all exist on Docker Hub,
mirror them); #213 spike (baked read-only image, read-only `config.php`); cron container (#131); the shellcheck warning in
`deploy/runtest.sh` (belongs to the MR on `test-deploy`); pre-install snapshot to cut the 40 s stack start.

## The patch set for 35 (2026-11-05)

`deploy/nextcloud/patches-35/` is the port of the parts still needed on 35 (the matrix on stock 28 to 35 says
which): `00-version` (`35.0.2.2.1`), `10-loginusername`, `20-dav-errors`, `30-forbidden-delete`, `50-remote-logging`.
Left out: `40-sabre-forbidden` (handled upstream since 33, see the sabre-forbidden rows), `21-dav-timeout` (upstream has
`davstorage.request_timeout` since 27: a config value, to set at the jump) and `60-http-client-streaming` (tabled by the
principal as a separate step). The test harness picks `patches-<major>/` when it exists, else `patches/` (23.0.3);
`Dockerfile.variant` takes `PATCHES_DIR`. What the port had to change beyond line offsets:

* `10`: 35 has no `connectHook`; the mechanism is modelled on 35's own `LoginCredentials` plus a listener
  (`StoreLoginNameListener`). The listener is on `PostLoginEvent` with priority 100: 35's `MountCacheService`
  registers the storages for the user on that same event, so the login name has to be saved before it runs, and the
  mechanism's fallback reads the session's `loginname` (set before the events) rather than the credentials store (set
  after). The identifier `password::loginname/username` is unchanged, so saved login names survive the jump. The
  app's composer classmap is authoritative on 35: new classes have to be listed in `autoload_classmap.php` and
  `autoload_static.php`, or they do not exist.
* `20`: `\OC::$server->getLogger()` and `ILogger` are gone; `$this->logger->warning(..., ['exception' => $e])`. 35's
  `propfind()` initialises `$response = false`, so the 502 branch's `return` degrades cleanly there (the user still
  gets 404 for the storage while the back-end is down: the open question for the principal).
* `30`: 35's `move2trash` already catches the first failure; the second delete attempt let the `ForbiddenException`
  escape before `deleteTrashRow` ran, which is the `oc_files_trash` row seen on 33/35. `Common::moveFromStorage` had a
  `finally` only; the port removes the copied target on `ForbiddenException` and rethrows.
* `50`: `\OCP\Server::get(LoggerInterface::class)->error(..., ['exception' => $e])` in both branches.

The P1 helper (`helpers_loginusername.py`) had to learn two things about 35: a UI login POST is refused without an
`Origin` header of a trusted domain (`LoginController::tryLogin`), and `/apps/files/` redirects (follow it for the
request token); the remember-me field is `rememberme` (23: `remember_login`). P7's module fixture now always restores
a stack it left stopped (the following test files found a dead container once P8 existed).

Verified (2026-11-05): the full matrix on 35.0.2 (stock, patched, one job per ported part) and on 23.0.3, every cell
as expected, no harness error: 35.0.2 patched 77 passed + 7 known defects (refused rename, four propagation cases,
revision 10 twice), stock 50 + 34 reproductions; 23.0.3 patched 81 + 5, stock 47 + 39. The `parts`/`patched`
expectation rows are `version = "*"` where 23 and 35 agree.

## #213 and a finding about the dav-errors part (2026-11-05, afternoon)

The read-only image works on the test deployment, in the strict form the concern of #213 requires (config mounted
read-only, `NC_config_is_read_only` from the environment, the config directory sanitised to `config.php` alone, an
`admin` service for every write); what it is and what was verified: `docs/plans/nextcloud-jump.md`, section "#213".
The deployment runs it now (`docker-compose.readonly.yml` on top of the override; `config` in
`testfolder/nextcloud-config`, the files left behind in `nextcloud-config.previous`, the html volume unused). Along the way: `applyconfig.py` updates an existing external storage in place
(`files_external:config`/`option`) instead of delete-and-import, which deletes the storage's `oc_storages` row and
file cache (`StoragesService::removeStorage`); `runtest.sh`, `seed.py` and `probe.py` find `occ` in either tree.

**The finding, with evidence (`seed.py verify` and the file cache before and after):** while the back-end is down
(gunicorn stopped, nginx answers 502), the patched Nextcloud goes one of two ways, depending on the first request:
(a) a request that runs the root check (`DAV::hasUpdated`, "root is gone", present in 23 and 35) raises
`StorageNotAvailableException`: the storage is marked unavailable for `Availability::RECHECK_TTL_SEC` = 600 s,
every user gets 503 for ten minutes after the back-end is back, the cache is untouched; (b) a change or a listing
first: the part's 502 branch makes `propfind()` return false, the storage stays "available", the user gets 404
(409 for MKCOL), and Nextcloud's scanner **deletes the cache entries it can no longer find, cascading from the
folder**: the storage's whole cache was rebuilt with new file ids, and every share into the storage dangled (the
"3 of 8" after the first rehearsal was this, not a lazy scan). Stock always goes way (a). The stub tests of P2 did
not see it because they script single methods and paths, never a total outage (the root check keeps succeeding).
**Fixed the same evening (user's decision: "a real issue that we should fix", shorten the delay):** the part's
new revision (`patches/20-dav-errors.patch` and `patches-35/20-dav-errors.patch`, generated from the scratch trees
with `diff -ruN` of the two files each) drops the 502 branch, so a 502 falls through to stock's warning and
`StorageNotAvailableException`, and makes the recheck delay a system value: `Availability::recheckDelay()` reads
`external_storage.availability_delay` (default `RECHECK_TTL_SEC`) in `shouldRecheck()` and `setUnavailable()`;
upstream dates the mark `delay` seconds ahead and rechecks `delay` after it, so a storage is tried again after about
twice the value. `nextcloud-config.json` sets 10 (the harness imports it, so the test stacks have it too); the 35
patch revision is bumped to `35.0.2.2.2` (`00-version`), 23's stays at `.7` (production's; whether production 23 gets
this revision before the jump is the user's call). **The mechanism, pinned down with the stub on the previous
revision** (scratch scenarios, one storage each, cache rows compared): on 23 a DELETE during the outage answers 500
and drops the file's cache row (the file is on the back-end; a share of it dangles, the file is re-found with a new
id), and a MKCOL answers 405 yet creates a phantom row; on 35 the first listing of a folder below a partly scanned
root (size -1, which is what WSGIDAV's answers leave behind, the stub reports folder sizes) answers 500 and drops the
storage's **whole** cache. Listings and GETs alone forget nothing. The two new P2 tests build a production-like
storage (sharing on, root and `/dir/` listed, `/bad/` never; `/dir` and `/dir/inner.txt` shared with a user and as
links) and run an outage with listings, a GET, a DELETE and a MKCOL: `test_a_total_outage_does_not_make_nextcloud_
forget_the_files` (ids unchanged, the four shares serve, no phantom folder; availability reset by SQL so that only
the forgetting is tested) and `test_the_storage_is_back_within_seconds_after_a_total_outage` (back for the owner
and the sharee within `2 * delay + 10` s). Verified: both fail on the previous revision's images of 23 and 35
(`nctest/nextcloud:23.0.3-p136517c290`, `35.0.2-p8687400e15`), pass with the new part; stock passes the first
(it never forgets) and fails the second (ten minutes). The existing 502 cases of P2 changed meaning: a 502 may now
cost 503 inside the storage for seconds (`GRACE`, `check_usable(back_within=…)`, the home folder must stay listable
with the storage in it, which stock's `FailedCache` root entry guarantees), a 500 is still refused without 503.
P2 on 23.0.3 and 35.0.2, stock and the part: all as expected (matrix, 2026-11-05 evening). The test deployment
(strict read-only model) took the new revision the way the jump README now describes (build both images, `admin occ
upgrade`, `admin python3 /applyconfig.py`, `up -d`): `runtest.sh` 44/44, and the probe
(`real-backend/report-2026-11-05.md`, `probe.py` now compares the file ids across the outage and times the recovery)
shows 503 inside the storage while the back-end is down, the home folder listed with the storage, the listing back
**18 s** after the back-end, identical file ids, MKCOL and PUT accepted at once. Seen in passing: `occ upgrade`
on the jumped database prints a schema-check warning (`oc_share_external.id` autoincrement differs, an unexpected
index `text_steps_doc_id_id_index`); harmless for the upgrade (it completes), but `occ db:schema:check -v` should
become part of the jump's check phase and the two findings be looked at before production.

## Upstream's test suite on the patched 35 tree (2026-11-05)

`deploy/nextcloud/tests/upstream/` (README there): an image of our 35 base plus the `nextcloud/server` tree at
v35.0.2 with 3rdparty and the dev dependencies, the parts applied as a commit (`00-version` left out: no code, and
git's `version.php` differs from the tarball's); `run-in-container.sh` installs into sqlite as `autotest.sh` does
and runs the suites of the areas we touch; `compare.py` diffs the JUnit results of stock and patched. Result: 2200
tests (`tests/lib/Files/Storage`, `files_trashbin`, the DAV connector, `files_external` without backends, and
`WebdavTest` against our stub), identical outcomes on both trees: **nothing fails only with the parts**, so the
exceptions list of requirements 2.7 is empty. Six fail on both: upstream's `BearerAuthAwareSabreClientTest` (its
class lives inside `DAV.php`, not in the classmap) and the two mimetype cases of `WebdavTest` (the stub answers
`application/octet-stream`). Needed for the webdav suite: `allow_local_remote_servers`, as `autotest-external.sh`
sets it. Not run: the whole `tests/lib` (hours) and suites of areas the parts do not touch.

## The jump (2026-11-05)

Design: `docs/plans/nextcloud-jump.md`; code: `deploy/nextcloud/jump/` (`jump.py`, `seed.py`, README);
`deploy/nextcloud/Dockerfile.35` is the production-style image for 35 (no archive repos, no PHP rebuild, `patches-35/`);
the compose files take `POSTGRES_IMAGE`, `POSTGRES_DATA` and `NEXTCLOUD_DOCKERFILE` from `deploy/.env`. The upgrading
is done by the official images' entrypoint with `NEXTCLOUD_UPDATE=1` (one short-lived container per hop, verified in a
spike on a patch-test stack: 23.0.3 patched through every hop to our 35 image, 9 to 18 s per hop, a skipped major
refused by the entrypoint without touching the volume). What the spike taught, now in `jump.py`'s database step:

* `pg_dumpall` from 12 carries the roles' md5 password hashes; `postgres:16` authenticates with scram-sha-256 and
  cannot use them: set the passwords again after the restore (Nextcloud's role from `config.php`, `postgres` from
  the compose environment).
* Since PostgreSQL 15 the schema `public` is not world-creatable; Nextcloud's role (`oc_root` in the test
  deployment) needs `GRANT ALL ON SCHEMA public` (and the database ownership) or the 33 migration fails with
  "permission denied for schema public" (`oc_preview_locations`).
* A hop that fails after the rsync leaves the volume at the new version with the database behind; the entrypoint
  does not run `occ upgrade` again for equal versions, so a resumed hop runs it itself; `occ upgrade` keeps
  maintenance mode as it found it, so the script turns it off.

First rehearsal on the test deployment (2026-11-05, seeded with `seed.py`: files in the home and in the external
storage, a user share, a group share, two link shares): `jump.py all` ran preflight, the database switch (85/7 rows
kept), the twelve hops (24 to 41 s each, snapshot and checks included: 13 minutes in all), the final hop onto
`nextcloud:35` (built from `Dockerfile.35`) and `applyconfig.py`, which re-imported the external storage with
`password::loginname` and failed only on its last line: `service apache2 reload` fails in the 35 image (its
`apache-limits.conf` reads `LimitRequestBody` from an environment variable only Apache's own process has); it now
runs `apachectl -k graceful`, which both images have. Then: `runtest.sh` 44/44, the seven share rows identical,
bob and carol get the shared folders and contents, the link shares serve their content (on 35 at
`public.php/dav/files/<token>/`, on 23 at `public.php/webdav/`), and the real-back-end probe on the upgraded
deployment shows the ported parts at work: a refused delete answers 403 and leaves the file (no trash entry), the
move into the home leaves no copy, a back-end 502 leaves the storage available with instant recovery and warnings
in the log and no PHP warnings (35's `propfind()` initialises `$response`). Differences from 23 patched worth
knowing: listing a private folder, a folder with a bad name, or reading a file the user may not read answers
**500** on 35 (403 on 23 patched; nothing is exposed; the `sabre-forbidden` part is not in the 35 set and 35's
DAV layer renders a `ForbiddenException` on a listing as 500). Restore and resume tested: `restore before-12-34.0.5`
put 33 back (html and database, state trimmed), `all` then skipped the done hops, redid 34 and the final step, checks
green, `seed.py verify` 8/8. Caveat: right after `applyconfig.py` re-imports the external storage (new mount id), its
cache is empty and depth-infinity listings of it are partial until a scan; `seed.py verify` should run
`occ files:scan` on the storage first (not yet done), the second verify passed without.

## Confirmed on the real back-end (2026-11-04)

`deploy/nextcloud/tests/real-backend/probe.py` builds the situations of P2 to P4 on the real file system behind WSGIDAV
in the test deployment and compares (README and `report-2026-11-04.md` there). The tests of P3 and P2 hold; P4's stub
situation was stricter than reality and was aligned (`refuse_folder_like_wsgidav`: a private folder answers 207 to its
own depth-0 PROPFIND and is listed in its parent, 403 text/plain to depth 1, 404 for everything beneath). Findings
beyond the tests: (1) **access-control bypass, fixed in the WSGIDAV fork** (submodule `deploy/wsgidav`, branch
`suid`, commits d141976 and c1ed4bf; the production image `wsgidav:latest` has to be rebuilt and deployed): nginx `webdav` runs as root and
served GETs via `X-Accel-Redirect` without WSGIDAV opening the file as the user, so a file the user may not read in a
folder she may enter was served; now 403 (Nextcloud 23 shows the user a 500 for it, not the content);
(2) while the back-end is down, the patched Nextcloud answers 404 for every folder and known file of the storage (the
502 branch of `convertException` returns and `propfind()` falls through with `$response` unset, PHP warnings in the
log); stock answers 503; a sync client takes a 404 for "deleted on the server"; (3) a file name that is not UTF-8 makes
WSGIDAV answer 500 for its folder (#154).

## Open questions for the principal

Do users log in with their e-mail address in production? Are ghost entries for private folders acceptable? Is the log
noise from `remote.php` acceptable? What should a client get while the back-end is down: 503 for the storage subtree
(not 404, not 503 for the home)? Is the root nginx / sendfile bypass known, and is it to be fixed before the upgrade?
Production PostgreSQL version; is a consistent database dump taken before the nightly file backup?

## How to resume

```bash
cd /workspaces/data-management-system-devvm && git switch nextcloud-upgrade
git status --short --ignore-submodules=all     # a plain `git status` fails in this VM (devvm worktree/submodule issue)
# scratch files lived on /tmp (a RAM disk) and are gone after the reboot; restore them:
mkdir -p /tmp/scratch-restored && cp -a ~/nextcloud-upgrade-backup/scratchpad/. /tmp/scratch-restored/
# the nctest images, python:3.13-slim, postgres:12/16 and redis stay in Docker; check:
docker images | grep -E 'nctest|postgres|python:3.13|redis'
deploy/nextcloud/tests/run-tests.sh -q --variant stock --slot 0 test_p0_smoke.py    # smoke test, about 40 s
cd deploy && ./uptest.sh                        # your test deployment (its state in deploy/testfolder was kept)
# the matrix (about 5 min per version, 4 jobs in parallel):
deploy/nextcloud/tests/.venv/bin/python -m nctest.matrix --versions 23.0.3 --variants stock,patched,parts --jobs 4 --out /tmp/matrix
# remove leftover test stacks (a bare `docker compose down` needs the NCTEST_* variables):
docker ps -aq --filter name=nctest- | xargs -r docker rm -f; docker volume ls -q | grep nctest | xargs -r docker volume rm
```

`GITLAB_TOKEN` has to be set in the new session for the tracker API. Pre-commit reformats files on the first commit
attempt: `git add` again and commit again. Do not run more than about four stacks at once on 8 CPUs.

This worktree's metadata lives in the host's repository (`/home/weber/src/data-management-system/.git/worktrees/
data-management-system-devvm`, a virtiofs share), while its directory is a share the host cannot see: on 2026-11-05 a
prune on the host side deleted that metadata (and the submodule's git dir under it) in the middle of the work. It was
rebuilt by hand (`HEAD`, `commondir`, `gitdir`, plus a `locked` file, which makes `git worktree prune` skip it; the
host's `git worktree list` shows it as locked) and the index rebuilt with `git reset`; nothing was lost, the branch ref
and the objects are in the shared store and the working tree is on the share. If it happens again: the same repair.
The submodule `deploy/wsgidav` (fork of WSGIDAV, `iffgit.fz-juelich.de/clausen/wsgidav`, branch `suid`) got its git
dir recreated by cloning the fork into `<metadata>/modules/wsgidav-updated` with `core.worktree` set, its `.git` file
pointing there absolutely (the original relative path resolved to nothing from this worktree). The sendfile fix is on the branch `sendfile-read-check` of the fork (remote `weber`,
`iffgit.fz-juelich.de/weber/wsgidav`) as two commits for a short MR against `clausen/wsgidav` branch `suid`:
d141976 (tests: setuid monkeypatch in the right module) and c1ed4bf (the fix and its test). The super-repo points at
c1ed4bf, which `.gitmodules` (clausen's URL) cannot fetch until the MR is merged. The fork's tests: a venv with
`setuptools<81`, `six`, `WebTest`, `cheroot<8.2` (`tests/test_wsgidav_app.py` passes; the tests that start a server
process need the old cheroot API, `test_lock_manager.py` needs `redis`).
