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

## Designed, not applied: tests of propagation of back-end changes (user request)

Requirement: changes made behind Nextcloud's back reach the user within seconds; long-running inconsistencies stay as
expected-failing tests (not to be fixed now). Measurements are in the requirements, 2.6. Prepared files (in the backup):

* `scratchpad/p8/apply_stub_changes.py`: makes the stub behave like a POSIX file system (a folder's mtime/etag changes
  when an entry is added, removed or renamed in it, not when a file changes in place) and adds the control `POST /fs`.
  Run it when no test stack uses the stub.
* add to `nctest/stubclient.py`: `def fs(self, *ops): self._call("POST", "/fs", {"ops": list(ops)})`
* `scratchpad/p8/test_p8_propagation.py`: 10 tests, part `propagation` (5 web view, 5 sync client, 5 s limit).
* then: unit tests of the new stub behaviour in `test_davstub.py`, `expectations/propagation.toml` from observed
  results (23.0.3 stock/patched: web all pass, client: root, added/deleted in top-level folder pass, changed in place and
  two levels down fail; 35.0.2 stock: client top-level folder and deeper fail), run the tests, commit.
* measurement scripts: `scratchpad/propagation_probe.py`, `propagation_probe2.py` (use `scratchpad/expdir`).

## Findings worth remembering

* All six patch parts reproduce on stock 23.0.3 and are fixed by their part. On 35.0.2 stock: still needed: the
  `password::loginname` mechanism, back-end 500/502 taking the storage offline (code identical 23 to 35), a refused delete
  leaving a trash row / a refused move leaving a copy, `remote.php` logging. Upstream changed: the cold-cache refused-folder
  case works on 28 to 35 without the Sabre part.
* P4: on 23.0.3 a back-end that refuses a private folder itself makes the whole storage unusable for the user (no
  listing, no file), with or without the patch. Which refusal WSGIDAV really sends is unknown: **needs the real back-end**.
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

## Open questions for the principal

Do users log in with their e-mail address in production? Which refusal shape does the production back-end produce for a
private folder? Are ghost entries for private folders acceptable? Is the log noise from `remote.php` acceptable?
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
