# Plan: tests that reproduce each patched issue and its fix

Status: draft for the principal, 2026-11-04. Follows `docs/requirements/nextcloud-upgrade.md`, section 2.7 ("a test suite that positively reproduces the issue and the fix for each change in the patch").

## Goal

For each part of `deploy/nextcloud/nextcloud.patch`, one or more tests that

1. **fail on stock Nextcloud 23.0.3 with a message that names the issue** (the issue is reproduced),
2. **pass on 23.0.3 with only that patch part applied** (the fix works),
3. and can then be run on stock newer versions, where a pass means the patch part is no longer needed.

The result is a table, one row per patch part and one column per Nextcloud version and variant, with the outcome expected and the outcome observed.

## Design decisions (defaults; the principal can veto)

| Decision | Choice | Why |
|---|---|---|
| Test framework | pytest in `deploy/nextcloud/tests/` | CI already runs pytest with a venv; tests need HTTP, SQL and `docker exec`, which is clumsy in bash. No new dependency beyond what CI installs (`pytest`, `httpx`); anything else is flagged. |
| Stack under test | A lean compose project: Nextcloud, PostgreSQL, Redis and a **fault-injecting WebDAV stub**. No LDAP, sssd, nginx or WSGIDAV. | The patched behaviours are reactions to specific HTTP answers from the backend, which a stub can give on demand (#154). Local Nextcloud users are enough. About 4 containers, so several can run in parallel. |
| Patch parts | Split `nextcloud.patch` into one file per part (`deploy/nextcloud/patches/NN-name.patch`), applied in order by the Dockerfile | A variant is then "stock plus any subset of parts". Needed for the matrix and for working on parts independently. The result of the split must be identical to today's patched tree. |
| Image variants | `nctest/nextcloud:<version>-<variant>`, built from `nextcloud:<version>-apache`, skipping the apt and PHP rebuild steps | Those steps do not change the behaviour under test and take most of the build time. A final gate runs the same tests on the production `deploy/nextcloud/Dockerfile` image. |
| Isolation | Every run has a **slot** number: compose project `nctest-<slot>`, ports and volumes derived from it | Sub-agents and CI can run in parallel without colliding. |
| Expectations | One file per part, `deploy/nextcloud/tests/expectations/<part>.toml`: expected outcome per version and variant, plus the issue it reproduces | A mismatch is reported as "regression" or "patch part probably no longer needed". |

## Patch parts and what each test shows

| # | Part | Issue (tracker) | Reproduce on stock | Fix on patched |
|---|---|---|---|---|
| P0 | Harness smoke test | none | none: passes on both | list, upload, download through the stub work on both variants |
| P1 | `password::loginname` auth mechanism | #14 | A storage with that mechanism is invalid ("Invalid webdav storage configuration"); the stock alternative `password::logincredentials` stores the user's password in the database | The backend receives the login name with the common password; the credentials table holds no user password. Log in by e-mail address, so that login name and user id differ as in production |
| P2 | `DAV.php` error mapping: 500 gives forbidden, 502 is ignored, exceptions logged | #13, #35 | The stub answers 500 or 502; the external storage is marked unavailable | The storage stays available, the user gets an error for that request, the warning is in `nextcloud.log` |
| P3 | `Common.php` and `Trashbin.php`: forbidden delete | #28, #119 | The stub answers 403 to DELETE on one file; a stale trash entry hides or loses the file | The file stays listed and unchanged, the trash is empty, the request fails cleanly |
| P4 | Sabre `Server.php`: forbidden sub-folder | #13 (commit 75acc3f7) | The stub answers 403 to PROPFIND on one sub-folder; the listing of its parent fails | The parent lists, the forbidden folder shows as an entry |
| P5 | `remote.php`: log `RemoteException` | (commit "Various usability improvements") | A request that raises a `RemoteException` (unknown service, maintenance mode) leaves no log entry | The entry is in `nextcloud.log` |
| P7 | `version.php` bump | docs `upgrade.md` | n/a (stock has no fifth field) | A container started with a higher patch revision runs `occ upgrade`. Also shows the known defect: revision 10 compares lower than 9 in the entrypoint's `version_greater` |

Not covered, by decision: large-file timeouts and streaming (tabled), the `Application.php` and `ClientService.php` hunks beyond what P1 and the later streaming step need.

## Phases

**Phase 0: foundation (serial, me).** Everything the parts share.

1. Split the patch; check the patched tree is byte-identical to the one built today.
2. `nctest` helper: build a variant, start and stop a slot, run `occ`, run SQL, read the log, create a user, create an external storage, log in by DAV or web.
3. The WebDAV stub: in-memory tree, the methods Nextcloud's DAV storage uses (PROPFIND, GET, PUT, DELETE, MKCOL, MOVE, COPY), basic auth, and a control interface to set rules ("DELETE on /locked/* answers 403", "PROPFIND on /x answers 500, once or always"). Python standard library only. It has its own small tests.
4. pytest fixtures, the expectation files and a result table printer.
5. P0 as the reference test, passing on stock and patched 23.0.3.

Exit criterion: P0 passes on both variants, in two slots at the same time.

**Phase 1: parts in parallel (sub-agents, one per part: P1, P2, P3, P4, P5, P7).**

Each agent owns exactly: its test module `tests/test_pN_*.py`, its expectation file, and (for P2 to P4) additions to the stub rules **only through the stub's control interface**, not by editing the stub. Done when:

- it fails on stock 23.0.3 with a message that names the issue, and passes with the part applied, 3 runs in a row;
- or, if the issue does not reproduce, the agent says so with evidence; that is a finding, not a failure;
- it takes at most a few minutes per run;
- a short paragraph in its test module states what it proves and which tracker items it covers.

Agents do not commit and do not touch shared files. If they need a harness change, they report it and I make it. Each agent gets its own slot number.

**Phase 2: integration (serial, me).** Re-run every test on both variants myself (an agent's report is not verification). Then the matrix on stock versions that the principal wants to see (at least 23.0.3 and 35.x; 28, 31 and 33 are cheap and show when upstream changed).

**Phase 3: confirm on the real stack.** Run P2 to P4 once against the real WSGIDAV backend in the full test deployment (immutable and forbidden files exist there), because a stub can reproduce the stub's idea of the backend, not the backend. Compare with the stub results.

**Later, not in this plan:** the upstream Nextcloud tests on the patched tree; the QA step to "torture" the new version; the jump script; a CI job.

## Sub-agent briefs (what each gets)

The same preamble for all: the goal, the harness documentation, the slot number, the files it owns, the definition of done above, "no new dependencies without saying so", "do not commit", "report evidence, not conclusions". Then the part-specific line from the table, the tracker items to read, and the places in the patch and in the Nextcloud 23.0.3 source that are involved.

## Risks

- **Reproduction fails or differs.** #28 and #35 were seen against the real backend with its quirks (for example a 403 without `Content-Length`); the stub may not trigger the same path. Mitigation: agents copy the observed wire behaviour from the issues and from WSGIDAV, and Phase 3 compares.
- **Resource contention.** Six parallel slots plus image builds on 8 CPUs and 24 GB. Images are built once in Phase 0, so agents only run containers; Nextcloud's first install is the slow part (about a minute per slot).
- **Shared tree.** Agents work in the same working tree on disjoint files. Git worktrees would be cleaner, but the worktree and submodule problem of this VM (the relative `.git` path of `deploy/gateway/acme.sh`) may break them; if it is fixed, switch.
- **Flaky tests.** Background jobs, caches and timing in Nextcloud. Each test must be stable over 3 runs, and tests disable or wait on what they depend on.
- **The split changes production's Dockerfile.** Mitigated by the identical-tree check and by the final gate on the production image.

## Decisions needed

None before Phase 0 starts unless the principal vetoes a default in the design table.
