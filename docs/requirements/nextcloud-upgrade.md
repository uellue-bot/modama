# Demand and requirements: Nextcloud upgrade and upgrade test environment

Author: Claude, with Dieter Weber. Principal: Dieter Weber. Date: 2026-11-04. Interviewed: the principal in person (chat), in rounds: 1.1–1.4, 2.1–2.3 and 2.7 asked directly; 2.4–2.6 and 2.8–2.12 from answers given along the way and from the record, not as separate rounds.

Markers used per section:

- **[answered]**: said by the principal in this session.
- **[record]**: taken from the issue tracker, merge requests, commits or code; not yet confirmed by the principal in this session. Correct it where it is wrong.
- **[assumed]**: proposed by the author, to be confirmed or struck.
- **[unknown]**: no answer yet; it is listed in 2.2 with what would resolve it.

Status: version after the interview rounds of 2026-11-04. Nothing below is a confirmed requirement unless it is marked [answered]; [record] and [assumed] items still need the principal's confirmation.

## 1. Demand

### 1.1 Problem and context   [answered in part, rest record]

[answered] Upgrade Nextcloud to the newest version. The meta-requirement is to make upgrades easier, so that the deployment stays current. Step one is a good testing environment.

[answered] The deliverable, ultimately, is Modama running on the recommended current stable Nextcloud version, with slightly modified behaviour where it is needed for our purposes. Ideally the changes can be upstreamed; that is why they should, where possible, be compatible with how Nextcloud develops code and runs tests. As an alternative, help (automation, agentic skills and so on) to follow upstream easily, safely and quickly.

[answered] A core requirement: the upgrade has no negative outcomes for the users. In particular, existing shares and relevant user settings survive the upgrade, and everything continues to work, including the Nextcloud desktop app and similar clients.

[answered] Most important is installing security fixes very quickly. The service is on the internet and has to be kept watertight. The PHP scare (CVE-2026-109618 / -109619, "php2shell") is why the upgrade was raised in priority.

[answered] What happens if nothing is done: it works for now, but the PHP security fix already needed a patch that complicates the container build. The PHP team happened to backport the fix to the expired PHP version. Next time that may not happen, and the service may have to be taken offline until it is upgraded. That is bad, because people rely on it.

[record] Starting situation:

- Production runs Nextcloud 23.0.3 (`nextcloud:23.0.3-apache`), end of life since 2022-12, on PHP 8.0 and a Debian 11 base. Debian 11 LTS ended 2026-08-31, so the image builds only from `archive.debian.org` (MR !145).
- The image carries a downstream patch, `deploy/nextcloud/nextcloud.patch`, with seven parts: the `LoginUsername` auth mechanism (`password::loginname`, no stored credentials, #14); error handling for the WebDAV external storage (#13, #28, #119); streaming downloads (upstream issue nextcloud/server#30282, still open); a 3600 s timeout (MR !11); logging in `remote.php`; a Sabre fix for forbidden sub-folders; and a version bump trick (a fifth version field) to force `occ upgrade`.
- PHP 8.0 is rebuilt inside the image to carry the backport for CVE-2026-109618 / CVE-2026-109619 (MR !150). That MR calls itself a stop-gap.
- An upgrade attempt on branch `origin/nextcloud-33` (March/April 2026) stepped through the majors, trimmed the patch to the auth mechanism and ended in an Internal Server Error with the cause not found. There is no MR or issue for that branch.
- Issue #139 ("Nextcloud upgrade", open) names version 31 as the target; 31 is now EOL.
- Whether upstream is a single step away or twelve: Nextcloud cannot skip majors, so the path from 23.0.3 is 23.0.12, then 24 … 34, then 35.0.x (about 12 hops).

[record] The same from the tracker: an unsupported Nextcloud and PHP with known unpatched issues, an image that depends on archived Debian repositories, and a patch set that gets harder to port with every release (!145, !150, #139).

### 1.2 Current solutions   [record, prior art from research]

How it is handled today:

- The patch is applied at image build with `patch -p2 -l`. The line numbers and context are from 23.0.3, so any version bump needs the patch re-ported by hand.
- The upgrade procedure is the Nextcloud image entrypoint (rsync of the baked-in tree into the live `nextcloud-html` volume, then `occ upgrade`), documented in `docs/guide/src/upgrade.md`. `applyconfig.py` is run by hand.
- Testing is manual. `runtest.sh` (from the test-deployment MR !176, not merged yet) checks the system around Nextcloud, including a login through to the external storage, but it contains no Nextcloud-specific tests of the patched behaviour.

Prior art found, and what each lacks:

- Upstream Nextcloud tests: PHPUnit (`tests/phpunit-autotest.xml`, `composer run test:files_external`), a WebDAV external-storage test (`apps/files_external/tests/Storage/WebdavTest.php`) run in CI against a `continuous-integration-webdav-apache` container, storage tests in `tests/lib/Files/Storage/`, trashbin tests, and Behat/Playwright for the web UI. They lack: any test of `password::loginname`, of backend-error injection (#154), and of our WSGIDAV backend.
- The extension point `IAuthMechanismProvider` in `files_external` would allow the auth mechanism to live in an app instead of a patch. It is an OCA class, not an OCP one, so not API-stable, and not documented upstream as far as the research found.
- `nextcloud/docker` entrypoint hooks (`/docker-entrypoint-hooks.d/{pre,post}-{installation,upgrade}`, `before-starting`) would allow `applyconfig.py` to run automatically.
- Upstream config for part of the patch: `davstorage.request_timeout` (since 27) replaces the hard-coded timeout.
- Upstream fixed the bug behind #216 (`eq` → `in` in `Cache/Storage.php`).
- [unknown] Whether a downstream maintained fork of Nextcloud, a different external-storage approach, or dropping Nextcloud in favour of something else was ever evaluated. #139 says "we will likely stay with Nextcloud for the foreseeable future".

Upstream contribution rules (fetched 2026-11-04 from `nextcloud/documentation` `development_process.rst`, `nextcloud/.github` `CONTRIBUTING.md` and `AI_POLICY.md`; not yet agreed with the principal):

- Changes go to the repository's default branch (`master` for `nextcloud/server`) through a pull request. Fixes that also affect older releases are backported to the `stableNN` branches, usually by the backport bot; security fixes are backported to every supported major.
- Untested code is not accepted: all changed and added code needs unit tests. A Developer Certificate of Origin sign-off (`Signed-off-by:`) is required.
- The AI contribution policy requires: disclosure in the pull request description; an `Assisted-by: AGENT:MODEL` trailer in each commit that contains AI-assisted content; the PR description, issues and review comments in the contributor's own words; the contributor able to explain and defend every line; new features tested by the contributor on a live instance; and no autonomous agent submissions. AI agents must not open issues or PRs, post review comments or add `Signed-off-by`.
- Consequence for this project: an upstream-bound change can be drafted and tested here with help, but a human has to submit and answer the reviews, and the human signs off.

Test data (from the crawler work, MR !106, `python/crawler/design/testing.md` on branch `crawler`; a design in draft, the principal says "for now we roll our own"): that project separates per-handler tests from per-deployment tests, where the expectation file of a deployment is recorded once the admin is happy and evaluated against a frozen snapshot (decision T7). Reproducers from production are always scrubbed and human-reviewed before they are committed (T6). The per-deployment test-data part can probably be shared in the future.

### 1.3 Benefits   [answered in part]

- [answered] The last security round (PHP, !150) took a few hours, but only because the PHP team backported the fix to a compatible old PHP and one of the maintainers found the container change quickly. That is the baseline, and it depended on luck and on one person.
- [answered] Benefit wanted: operators who are not experts can perform an upgrade quickly, with good documentation and helpers, after testing it in a VM before going live. Today it takes the three maintainers, who know the system (Dieter Weber and two colleagues).
- [answered] Risk removed: being forced to take the service offline because no patch exists for an expired base.
- [answered] Whatever else is done afterwards, a good test suite and a working example of the deployment will be a critical asset.
- [unknown] Figures for a day of downtime, or hours per upgrade today beyond the "few hours" above.

### 1.4 Users   [answered in part]

- [answered] End users: currently double-digit. Most use the web interface; some (including the principal) also use the Desktop and Mobile apps. In some cases the Nextcloud WebDAV server is used for external data access.
- [record] They use one central WebDAV external storage `/ER-C-Data` (per user, login through LDAP).
- [answered] Operators: the three maintainers (Dieter Weber and two colleagues) today. Target: operators who are not experts can do the upgrade.
- [unknown] Who is explicitly not the audience. Exact numbers and client versions.

## 2. Requirements

### 2.1 Use scenarios   [answered in part: S2, S5, S7, S8 and the first-goal order; the rest assumed]

[answered] Order of work: the jump from 23.0.3 to the newest version comes first (S8). The regular upgrade flow (S2, S5, S7) follows once the jump is covered.

Each main scenario has an acceptance example.

**S1. A developer evaluates a candidate Nextcloud version in the test deployment.** The developer builds the image for one version, brings up the test deployment with `./uptest.sh`, runs the Nextcloud tests, and reads a pass/fail result per behaviour.
Acceptance example: when the image is built for a new Nextcloud version, then one command reports which of the patched behaviours (listed in 2.7) still work and which do not, without manual clicking.

**S2. A maintainer moves Nextcloud to a new version [answered: the flow the principal wants].** Create a branch, specify the new version somehow, run a bunch of automated tests, fix any "merge conflict" of the patch with the help of AI, verify the desired behaviour with automated tests, open a merge request, merge, tag a release; CI builds the containers; pull the new images in production and run `upprod.sh`; then run a quick test from a normal user's perspective that everything still works. It should be safe, convenient and fast.
Acceptance example: when the version is changed on a branch, then either the patch applies and the tests pass, or the failing hunk and the failing test are named.
Acceptance example [proposed]: when the images from the tagged release are deployed with `upprod.sh`, then a short user-level check (log in, list the storage, open a share, one WebDAV request) reports pass or fail within minutes.

**S3. The operator upgrades production.** From #139: expectation management with users, take external access offline, back up database, Nextcloud data, HTML and config, mount data read-only in the WebDAV container, upgrade stepwise, test, bring it online, make data read-write again; and be able to reset if anything fails.
Acceptance example: when an upgrade step fails, then the operator can restore the previous state from the backup and the service works as before the attempt.

**S4. A user works with the upgraded Nextcloud.** Logs in with the directory credentials, browses, uploads and downloads large files, syncs with a client, deletes a file. Error cases from #13, #119, #154: forbidden folder, write-protected file, backend down, backend returns 500.
Acceptance example: when the backend answers 403 for a sub-folder, then the folder listing still works and the storage is not set offline.
Acceptance example [answered 2026-11-05 ("a real issue that we should fix", shorten the delay), example from the tests]: when the backend is down (the gateway answers 502) while users list, read, delete and create, then Nextcloud forgets no file and no share (same file ids, the shares of a folder and of a file still work, no folder invented), the home folder stays listable with the storage in it, and the storage is back within seconds of the backend, not ten minutes (`external_storage.availability_delay`, set to 10 s). A 503 inside the storage during those seconds is tolerated; a 500 from the backend (a permission problem) is still refused for that request alone.
Acceptance example [answered requirement, example proposed]: when the server has been upgraded, then a user who had a share before the upgrade still has it with the same link and permissions, and the Nextcloud desktop client syncs without re-adding the account or re-downloading the folder.
Tolerated [answered]: users are logged out, running downloads are cancelled (passwords come from LDAP). Desirable, no warranty [answered]: trash and recent-changes history survive.

**S5. A security fix has to go live quickly [answered as top priority].** Nextcloud or the base image publishes a security release. One of the three maintainers hears of it (for severe issues, from the news, "from all over the place") and informs the others by e-mail or instant messenger; they discuss and decide informally together, taking external advisories into account, and act as soon as they hear, during waking hours. Then the flow of S2 runs, with the new version being the fixed one.
Acceptance example [target answered, example proposed]: when a severe vulnerability (for example remote code execution without logging in) is published for the deployed major, then within hours a tested image is live, built and deployed by one routine procedure, with no patch porting, by an operator who is not a Nextcloud expert.

**S6. [assumed] Upstreaming a change.** The maintainer drafts a change against upstream `master` with its tests, runs the upstream test suite, and a human submits it under the rules in 1.2.
Acceptance example [proposed]: when a patch part is judged upstreamable, then it exists as a commit on top of upstream `master` that passes the upstream checks it touches.

**S7. Staying current for lesser issues [answered as wish].** Today nobody watches the Nextcloud and PHP upstreams formally. Wanted: a notification for lesser issues and new releases of the deployed major and of PHP, and then a regular upgrade "like one does with any system".
Acceptance example [proposed]: when a new point release or security advisory for the deployed major or its PHP is published, then the maintainers get a notice within a day, without anyone having to watch the news.

**S8. The jump from 23.0.3 to the newest version [answered as the first goal].** Nextcloud cannot skip majors, so the jump is a series of about 12 hops (see 1.1), each with its own database migration. The principal wants something that admins can run easily: the same procedure for the rehearsal in a VM and for production, with the hops, the checks between them and the final switch to our image done by the procedure, not by hand-written notes. The principal also wants it evaluated whether #213 (source baked into the image, read-only, nothing external executed) can be solved in the same step.
Acceptance example [proposed]: when an admin starts the procedure against a VM that holds a 23.0.3 deployment with test data, then it ends either with the current version running and the user-level checks passing, or at the hop where it stopped, with that hop's state restorable.
Acceptance example [proposed]: when the procedure has finished on test data that includes users, shares and an external storage, then the shares exist with the same links and permissions, the external storage is reachable through the patched mechanism, and a Desktop client that had synced before still syncs.

### 2.2 Demand uncertainties   [consolidated from all sections]

| Uncertainty | Resolve by |
|---|---|
| Is the target "newest" 35.x, and when (35.0.3 is due 2026-11-12)? Does it have to be the newest at deployment time? | Decision of the principal |
| Patch parts not yet judged by the principal: the Sabre fix for forbidden sub-folders, the logging in `remote.php`, and the version bump trick. (The rest is judged in the row below.) | Ask the principal when the patch test suite shows each part's effect |
| Cause of the Internal Server Error on `nextcloud-33` | Reproduce in the test environment with the stock image plus only the auth mechanism |
| Does the upgrade keep user ids (LDAP entryUUID), shares, versions, trash and external-storage config intact? | Run the stepwise upgrade on a copy of production-like data |
| How many users, how much data, how many files, what quota and trash sizes | Look at production, ask the operators |
| Production PostgreSQL version (≥ 14 needed for 33–35) | Ask the operator |
| Maintenance cadence: security releases are to be installed "very quickly" [answered]; how quickly in hours/days, and per major or per point release for the rest? | Decision of the principal |
| Which patch parts stay, and which get upstreamed. [answered] Deferred for now: large-file timeouts and streaming. Wanted: (a) no stored powerful credentials, (b) no storage-offline on backend errors ("DoS all the time in reality"), (c) no ugly stale trash entries after a failed delete. Whether upstream has fixed some already | Check each of (a)–(c) against upstream `master` and by test |
| Is a downstream-compatible way to run upstream's tests against our patched tree (PHP ≥ 8.3, composer, sqlite) practical in the test environment | Spike in the test environment |
| Which share types and settings are actually in use (link shares, user shares, expiry, passwords, permissions) beyond "shares" | Query the production database read-only for share types; ask the operators |
| Desktop and mobile client versions in use, and their compatibility window with the new server | Ask the operators; check the client release notes |
| Which external clients use Nextcloud's own WebDAV (URL form, user id or login name, which credentials) | Ask the principal; check the access log |
| [answered] Modama is to become an easily deployable service at other institutions, perhaps as a service or business; more users, a lot more data and larger files are expected, and Nextcloud's performance is already an issue. Does the upgrade have to prepare for that, or only keep today's load working? | Principal: scope is "current stable Nextcloud"; performance work and scaling are not in this project unless a test shows a regression |
| [answered, out of scope] Longer term: lift the 1:1 dependency on external LDAP and allow users from external sources such as modern web login services | Separate project; the test suite should not make this harder |
| [answered] #213 (baked, read-only image) together with the jump: up to the author, whichever is easier; the principal wants outcomes, not a particular way | Author decides after the test suite exists; evaluation in 2.11 |
| [answered] The patch can be skipped for the intermediate hops, provided the relevant user settings (shares first of all) survive. The external-storage config can be recreated automatically with `applyconfig.py`. Still to confirm by test: that shares and settings survive a hop without the patch, given that the stored storage config refers to `password::loginname` (the 2026-04 attempt saw "Invalid webdav storage configuration" on stock hops and went on) | Run the hops on test data with stock images, then `applyconfig.py`, then the share checks |
| [answered] How long each hop's database migration takes: the principal thinks it is quick and does not want to worry about it for now | Note the per-hop time in the rehearsal logs, no more |
| Can `config.php` be read-only while Nextcloud runs (needed to claim "nothing external is executed")? | Spike: run with a read-only config mount and exercise login, shares, a sync |
| [answered] Who decides: the three maintainers decide informally together, taking external advisories into account. [unknown] Who may perform the production upgrade and who must approve it | Decision of the principal |
| Downtime tolerance: #139 assumes "offline for a day" | Principal and users |
| Sync client compatibility with the new server, and behaviour of #119 after the upgrade | Test with real clients |
| Whether the auth mechanism can leave the patch and become an app | Spike after the test environment exists |

### 2.3 Interfaces with existing systems   [record]

Outside our control:

- FreeIPA LDAP (`ldaps://iffldap…`), via Nextcloud `user_ldap` and via `sssd` for PAM. Quirks: internal Nextcloud user id is the `entryUUID`; the `iff` group is enforced only by `sssd`, not by Nextcloud's LDAP filter.
- Upstream Nextcloud (releases, `3rdparty`, docker-library images), Docker Hub, `archive.debian.org`, php.net. [record, checked 2026-11-04 through the Docker Hub API] Official `nextcloud:<version>-apache` tags exist for every hop of the path: 23.0.12, 24.0.12, 25.0.13, 26.0.13, 27.1.11, 28.0.14, 29.0.16, 30.0.17, 31.0.14, 32.0.15, 33.0.10, 34.0.5, 35.0.2. Docker Hub is outside our control; old tags could be removed, so the hop images should be mirrored into our registry.
- Nextcloud sync clients on user machines.
- The FZJ network, HARICA root certificates, DNS.
- [answered] Nextcloud's own WebDAV server, used in some cases for external data access (URLs under `/nextcloud/remote.php/dav/…`). Its URL scheme and authentication must keep working after the upgrade. [unknown] Which clients, and whether they use the user id (the LDAP `entryUUID`) or the login name in the URL.

Inside our control (but changes need coordination):

- `webdav-backend` (WSGIDAV on gunicorn, SUID, PAM/sssd, wsgidav fork), nginx in front of it, `cloudproxy` nginx, PostgreSQL, Redis, the management interface, `smbdrop`.
- The container registry `iffregistry.fz-juelich.de` and GitLab CI (`container-image-build` for `deploy/nextcloud`).

### 2.4 Operating conditions   [record, assumed in part]

- Production: containers via Docker Compose on `iff1020`, with the Nextcloud source tree kept in a persistent volume (`nextcloud-html`) that the entrypoint overwrites on upgrade (#213 wants this changed to baked-in and read-only). [record] Deployed by pulling images and running `deploy/upprod.sh` (`docker compose -f docker-compose.yml -f docker-compose.prod.yml up --always-recreate-deps -d`, restart of `cloudproxy` and `mgmtinterface-proxy`, then `logs -f`). State: PostgreSQL and `nextcloud-html` under `/var/local/data-mgmt/`, the Nextcloud data directory on `/data/holo/weber/er-c-data-nextcloud-data`, the shared data on `/data/er-c-data`. The `backup` service (TSM client, `restart: always`) backs up `/data/er-c-data`, `/var/local/data-mgmt` and the Nextcloud data directory.
- [proposed, not yet confirmed] The routine backup does not replace a pre-upgrade backup: the upgrade procedure needs its own consistent snapshot of the database, `nextcloud-html`, config and data, with a tested restore (#139 lists these). A file-level copy of the live PostgreSQL directory by the backup service is not by itself a consistent database backup; whether a dump is also taken is [unknown].
- Test environment: Docker Compose test deployment from the test-deployment MR (!176), run in a devvm VM, also on WSL (!177) and presumably on developer laptops. [record]
- [assumed] CI: a GitLab runner with Docker. Whether such a runner exists for this project is [unknown].

### 2.5 Availability and reliability   [answered in part, record, rest unknown]

- [answered] The service is on the internet, people rely on it, and security fixes must be installed very quickly. An unpatchable base (an expired PHP or Nextcloud with no backport) could force the service offline; that must not happen again.
- [answered, TODO] Cleanup tasks (Nextcloud's background jobs: trash and version expiry, file scans, LDAP sync) must be performed timely and reliably. A cron job would be good; the principal thinks there isn't one. [record] That matches #131 (open): `backgroundjobs_mode` is `ajax`, so jobs run only as a side effect of page requests, and the image installs `cron` but the container runs Apache only. Upstream's cron container example (`nextcloud/docker`, `.examples/dockerfiles/cron/apache`) runs the same image with `/cron.sh`. Recorded as a TODO for this project; the exact design is left open.
- [answered, backlog] Backup is the `backup` service (a TSM client, see 2.4). The principal tested a restore a long time ago and checks backup health regularly; formalizing backup and restore is wanted later, not in this project. [record] No open work item for it was found by title or description search (#3, #44 and #88 are closed).
- [record] Planned downtime of about a day is the working assumption in #139.
- [record] Failure modes that matter: the external storage goes offline (#35), a sync client stuck in a loop (#119), data masked or lost by a failed move to trash (#28), credentials stored in the database (#14).
- [unknown] What depends on Nextcloud being up, and for how long it may be down. How a wrong result would be noticed (for example, files missing from a folder, #97).
- [unknown] Required rollback time and data-loss tolerance (RPO/RTO).

### 2.6 Performance   [record figures, requirements unknown]

[answered] **Changes behind Nextcloud's back reach the user within seconds at most.** Files change in the file system that Nextcloud shows as an external storage (instruments and other protocols write there, other users' changes arrive through the back-end) and Nextcloud keeps its own cache of what it saw. The user, in the browser and in the sync clients, has to see such a change (a new file, a deleted file, changed content, a renamed file, nested changes) within seconds, ideally at once. Longer-running inconsistencies are not to be fixed now, but they have to be kept as tests that are expected to fail, so that they can be fixed later. Related: Nextcloud's background jobs (#131) and the mount option `filesystem_check_changes`.

[author's measurement, 2026-11-04, stock Nextcloud, mount option `filesystem_check_changes` = 1 as in production, back-end simulated by the test stub with POSIX-like folder timestamps; the real WSGIDAV on NFS is not yet confirmed]

- **Web view** (the user lists a folder or downloads a file): new, deleted, changed and renamed files, also in a nested folder the user lists, show up within 1 to 2.4 s on 23.0.3 and under 1 s on 35.0.2.
- **Sync client** (polls the root and descends where an etag changed). Time until the client sees the change:

  | change | 23.0.3 | 35.0.2 |
  |---|---|---|
  | file added or changed directly in the root | about 1 s | under 0.5 s |
  | file added in a top-level folder | 2.8 s | not within 20 s |
  | file deleted in a top-level folder | 1.5 s | not within 20 s |
  | file changed in place in a top-level folder | not within 20 s | not within 20 s |
  | file added two levels down | not within 20 s | not within 20 s |

- Cause: Nextcloud checks only the folder that is accessed, and a folder's timestamp changes only when an entry is added, removed or renamed in it. A change deeper down, or in place, changes no folder the client looks at, so the client learns of it only when someone opens that folder or a background scan runs (#131). On 23 additions and deletions one level down propagated as a side effect of how it scans child folders for sizes; 35 does not do that. The other value of the mount option ("always") changes nothing.
- Versions (tests of the part `propagation`, stock, 2026-11-04): 28.0.14 and 31.0.14 behave like 23.0.3; 33.0.10 like 35.0.2. The change is between 31 and 33.
- Consequence for the upgrade: files that arrive in project folders reach sync clients later on 33+ than on 23 to 31. The tests of the part `propagation` (`deploy/nextcloud/tests/test_p8_propagation.py`) keep this as expected failures per version.

Figures seen in the record: user quota 500 MB, chunk size 200 MB, timeouts 3600 s, uploads tested up to 5 GB, a downloaded file of about 2 TB (#59), cron `cronjob_scan_files` 1500. [answered] Time to fix: hours for a severe vulnerability (remote code execution without logging in), measured from publication to a live, tested image. That is the target for any upstream security upgrade. [answered] Users: double-digit, most on the web. [answered] No performance requirement for the upgraded system for now: the principal checks by hand after the upgrade, and any issues are fixed in a next step. [unknown] A memory limit, and the time for the upgrade itself (data scan); the principal considers the migration "quick" and not a worry for now.

### 2.7 Testing, installation and service   [partly assumed]

The principal said the first deliverable is a good testing environment. Proposed content, to be confirmed:

- [assumed] Fast, repeatable, from a clean checkout, no host secrets (the test-deployment MR !176 already provides this for the stack).
- [assumed] One command to bring up the Nextcloud under test with the patch, one command to run the checks, one pass/fail summary, as `uptest.sh` / `runtest.sh` do.
- [record, #154] Fault injection for the WebDAV backend: 404, 403, 500, connection refused, nginx→WSGIDAV refused; correct log output; unusual files (symlinks, devices, pipes, sockets); probing whether the external storage went offline.
- [record, #13] Operation checklist: list, create, move, rename and delete for directories and files; modify and read files.
- [record, #119] Deletion of a write-protected (immutable) file, including in a synced folder.
- [record, #28] A failed move to trash leaves no stale trash entry.
- [answered] Deferred for now: large-file timeouts and streaming (#30282, !17, !11).
- [record, #14] No credentials stored in the database for the external storage.
- [assumed] Upgrade-path test: start at 23.0.3 with test data, step through the majors, check data and config after each step.
- [answered] A good test suite derived from production data is enough, and we add to it as issues turn up. We roll our own for now; the per-deployment part may be shared with the crawler work later (see 1.2).
- [answered] A quick test run from a normal user's perspective after the upgrade, to confirm that everything works.
- [answered, option] Nextcloud's WebDAV endpoint might be a good target for automated tests of HTTP codes and error states. Not a requirement; the requirement is that "WebDAV works".
- [answered, a new requirement, before any upgrade work] A test suite that positively reproduces the issue and the fix for each change in the patch. With it we can see whether a fix is still required in the current version, and it helps greatly in the future. Reading of the requirement, to confirm: each test runs against stock Nextcloud and against Nextcloud with the patch. It fails on stock where the patch is needed (the issue is reproduced) and passes with the patch (the fix works). Run on newer stock versions, a pass means the patch part is no longer needed.
  Acceptance example [proposed]: when the suite runs on stock 23.0.3, then the tests of the needed parts fail with a message that names the issue; when it runs on the patched 23.0.3, then they pass; when it runs on stock 35.x, then each result tells us whether the matching patch part can be dropped.
  Patch parts to cover [from the patch inventory]: the `password::loginname` mechanism with no stored password; a backend 500 or 502 does not put the external storage offline; a forbidden delete leaves no stale trash entry and the file stays visible; a forbidden sub-folder does not break the listing of its parent (Sabre); `remote.php` logs the exceptions; the version bump forces `occ upgrade` (and the revision-10 case of `version_greater`). Large-file timeouts and streaming are tabled for a separate step [answered] and not part of this suite.
  Needs [implied, not a requirement]: a way to make the WebDAV backend answer chosen status codes (404, 403, 500, 502, refused connections), as #154 asks.
  [answered] This suite is for the known patch parts. The principal expects gaps and more problems not yet found; a separate, later QA step will "torture" the new version in our scenario.
- [answered] All normal upstream Nextcloud tests must pass on the patched tree, except tests of behaviour that we change on purpose (for example a test that expects the external storage to go offline where we want it to stay online). Such exceptions are listed, each with the patch part and the reason.
  Acceptance example [proposed]: when the upstream suites for the areas we touch (`files_external`, `lib/private/Files/Storage`, `files_trashbin`, `ClientService`, the DAV connector) run on the patched tree, then every failure is either fixed or appears in the exceptions list with the patch part that causes it.
  [record, 2026-11-05] Met for the patch set of 35 (`deploy/nextcloud/tests/upstream/`): 2200 upstream tests of those areas, identical outcomes on the stock and the patched tree, the exceptions list is empty; six fail on both for reasons of upstream's tree and of the test stub (`ClientService` is not touched by the 35 set).
- [answered, tabled] Large-file timeouts and streaming get their own separate step, after this. The principal believes it was at least partly fixed upstream. [record, author's check] Partly: upstream has a setting `davstorage.request_timeout` since 27 (default 30 s), so the timeout can become a config value. The streaming issue (upstream #30282) is still open, and v35's `ClientService::newClient()` still creates the Curl handler by default as 23 does; whether the regression still shows is untested.
- [assumed] The upstream tests worth reusing: `WebdavTest`, `tests/lib/Files/Storage`, `apps/files_trashbin/tests`, `ClientServiceTest` (needs a patched source tree and PHP ≥ 8.3).
- [answered] Operators should be able to do an upgrade quickly without being experts, with good documentation and helper scripts, and a good way to test the upgrade in a VM before going live. Today that is the three maintainers.
- [unknown] Time available for upgrades, what an operator needs to see to know it works, who is on call outside working hours for a severe vulnerability.

### 2.8 Portability and distribution   [record]

Container image built by GitLab CI and pushed to the IFF registry; the same Dockerfile builds locally. The test environment should run on Linux, in the devvm, and on WSL (!177). [answered] Modama is meant to become an easily deployable service at other institutions, perhaps as a service or business. So the test suite and the working example must not depend on ER-C specifics (the production LDAP, FZJ certificates, local paths); site specifics belong in per-deployment configuration. [unknown] Whether the Nextcloud image itself is distributed to other sites, and what that means for the AGPL obligations (see 2.9).

### 2.9 Jurisdictions   [record in part, unknown]

- [record] The `LoginUsername` file header is AGPL-3.0, derived from ownCloud/Nextcloud code. Nextcloud is AGPL; distributing a modified version to users over the network has licence obligations. [unknown] Whether anything has to be done about this (for example making the patch available).
- [record] Production holds personal data of directory users (names, UIDs, e-mail). The test deployment holds none.
- [answered] The test suite is to be derived from production data. [unknown] How it is scrubbed (the crawler design requires scrubbing and a human review of anything taken from production, T6) and whether any unscrubbed copy may enter a VM.

### 2.10 Lifetime and decommissioning   [unknown]

#139 says Nextcloud stays for the foreseeable future. [answered] Longer term, the principal wants to lift the 1:1 dependency on the external LDAP and allow users from other sources such as modern web login services; out of scope here. No end date and no exit plan are stated. [unknown] How long the test environment has to live, and whether the data in Nextcloud (versions, trash, shares) has to survive a later replacement.

### 2.11 Safety and risks   [answered in part, record, assumed]

- [answered] Internet-facing; a missed or late security fix is the main risk. The upgrade itself must not harm users: shares and user settings survive, desktop clients keep working.
- [answered] Risk of the current stack: the next PHP or Nextcloud security issue may have no backport for an expired version.
- [record] A failed upgrade can lose or corrupt the database, shares, versions or trash; requires backup and a tested reset (#139).
- [record] The Nextcloud container with a writable source tree is a risk if compromised (#213: bake the source into the image, make external content read-only as far as possible, execute nothing external, so that restarting a compromised container cleans it up).
- [author's evaluation of #213, from the image and upstream docs, 2026-11-04; not tested] It can be done together with the jump, and it fits it. Facts: (1) the official image declares `VOLUME /var/www/html` and its entrypoint rsyncs `/usr/src/nextcloud` into it on every version change, keeping only `config`, `data`, `custom_apps`, `themes` and `version.php` (`upgrade.exclude`); (2) upstream's README itself advises mounting custom storage outside `/var/www/html`; (3) the applications we use (federation, files_external, files_sharing, files_trashbin, files_versions, theming, user_ldap) are all shipped with the server, so no app needs to come from the app store; (4) upstream's default `apps_paths` already treats `apps/` as read-only and only `custom_apps/` as writable. Obstacles: (a) the entrypoint decides on "is an upgrade needed" by comparing `version.php` in the volume with the image, so a baked image needs its own start step (for example `occ upgrade` on every start, which does nothing when the version is current); (b) `occ maintenance:update:htaccess` writes `.htaccess` into the source tree (we set `htaccess.RewriteBase`), so it has to be generated at build time or placed another way; (c) the entrypoint also writes `redis-session.ini` and `a2disconf remoteip` at start, which a read-only root file system needs moved to build time or to a temporary file system; (d) `config/config.php` is PHP that Nextcloud executes and also writes during upgrades and `occ config:set`; strictly "nothing external executed" would need it read-only while Nextcloud runs, and writes done by one-shot admin containers; whether Nextcloud tolerates that is the open spike; (e) production today keeps `config.php`, instance secrets and `custom_apps` in the `nextcloud-html` volume, so switching needs a defined step that moves them to their own mounts. Also seen: the image contains `remote.php.orig`, a leftover of `patch`, in the code tree; whether Apache serves it is unchecked.
- [record] An unpatched PHP/Nextcloud is exposed (CVE-2026-109618 / -109619, !150).
- [record] External storage that is writable by Nextcloud (#213 "do away with writable external source").
- [assumed] The test environment must never touch production data or production LDAP unless chosen explicitly (as the test deployment does today with `MODAMA_SECRETS_DIR`).
- [unknown] Whom to consult: IT security, data protection, users.

### 2.12 Applicable standards   [record from upstream, rest unknown]

- Nextcloud's contribution rules for anything upstreamed: tests required, DCO sign-off by a human, the AI contribution policy, license headers (SPDX) per `HowToApplyALicense.md` (see 1.2).
- Nextcloud's own compatibility policy: OCP is the public API, `OC\` and `OCA\` classes can change without notice (inferred from the developer manual, not stated there as a rule).
- [unknown] FZJ IT rules for patch levels and support status of software, data-protection rules.

## Release

Decides: Dieter Weber [record: he set the priority in #216]. Builds: Claude, working with Dieter Weber [answered]. Reviews and signs off: a merge request on GitLab, reviewed by the maintainers "as they do" [answered]. Pays: [unknown].

## Open questions

- Which share types are in use, and which clients use Nextcloud's WebDAV directly? For the principal and the operators, resolves 2.2, 2.3 and S4.
- How is production data scrubbed into the test suite, and may an unscrubbed copy enter a VM? For the principal and data protection, resolves 2.9 and 2.7.
- Which of (a) stored credentials, (b) storage-offline on backend errors, (c) stale trash entries does upstream `master` already fix, and which hunks follow? For the author, by test and code reading, resolves 2.2 and S6.
- Is a consistent database dump taken before the nightly file backup, and how is the pre-upgrade snapshot made? For the principal and the operators, resolves 2.4 and 2.5.
- #213 together with the jump: the author decides, after the patch test suite exists [answered]. Spike for read-only `config.php` if it is taken on. Resolves 2.11.
- Large-file timeouts and streaming: tabled, a separate step [answered].
- Later QA step: gaps beyond the known patch parts are searched for after the upgrade [answered]; its requirements are not part of this document.
- Backlog (not this project): formalize backup and restore; no open work item found. For the principal, resolves 2.5.
- TODO inside this project: Nextcloud cron job (#131) so that cleanup tasks run timely and reliably. For the principal and the maintainers, resolves 2.5.
- Production sizes and PostgreSQL version. For the operators, resolves 2.6 and 2.2.
