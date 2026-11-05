# Tests of our changes to Nextcloud

For each part of our patch to Nextcloud (`../patches/`) there are tests that **reproduce
the issue on stock Nextcloud and show that the part fixes it**. Run on a newer Nextcloud
version, the same tests show whether a part is still needed. Background and plan:
`docs/requirements/nextcloud-upgrade.md` (2.7) and `docs/plans/nextcloud-patch-tests.md`.

## Running

```bash
./run-tests.sh                                   # all tests, variant "patched", Nextcloud 23.0.3
./run-tests.sh --variant stock test_p0_smoke.py  # one file on the unpatched image
./run-tests.sh -k davstub                        # only tests of the WebDAV stub (no Docker)
```

Needs Docker with Compose 2.20 or later and Python 3.11 or later. The tests install
`pytest` into `tests/.venv/`; nothing else.

| Option | Meaning |
|---|---|
| `--nc-version 23.0.3` | version of the official `nextcloud:<version>-apache` image |
| `--variant stock` | the official image |
| `--variant patched` | with all parts of the version's patch directory: `../patches-<major>/` if it exists (the port to that major), else `../patches/` (production's, for 23.0.3) |
| `--variant parts:dav-errors,forbidden-delete` | with only these parts (name or file name without `.patch`) |
| `--variant image:<tag>` | an existing image, e.g. the one built from `../Dockerfile` |
| `--slot N` | stack number, see below (default 0) |
| `--only-part NAME` | only the tests marked with this patch part, not the controls |
| `--keep-stack` / `--reuse-stack` | leave the stack running / use the one that is running |
| `--nctest-report FILE` | results as JSON |

Images are built on first use (`nctest/nextcloud:<version>-<stock|p<hash>>`, the hash is
of the patch parts, so a changed patch is a new image). A first start of a stack takes
about 40 s, mostly Nextcloud installing itself; with `--reuse-stack` a later run starts
immediately.

### The matrix

`python -m nctest.matrix` runs the suite for several versions and variants side by side
(one slot per job) and prints one table of what each test did:

```bash
.venv/bin/python -m nctest.matrix --versions 23.0.3,35.0.2 --variants stock,patched,parts --jobs 4 --out /tmp/matrix
```

`parts` stands for one job per patch part, with only that part applied and only that
part's tests. A cell is the observed outcome, `pass` or `fail`; a mark shows where it
differs from the expectation: `!` REGRESSION (expected to pass), `?` NOT REPRODUCED
(expected to fail but passed: the patch part may not be needed on this version), `+` no
expectation yet. Logs and JSON reports of every job are in `--out`. A full run of the
suite on 23.0.3 takes about 4 minutes on stock and 5 on patched.

### Slots

A stack is the compose project `nctest-<slot>` (`compose.yml`): Nextcloud, PostgreSQL,
Redis and the WebDAV stub. Nextcloud answers on `localhost:18100+slot`, the stub's
control interface on `localhost:18200+slot`. **Two people or jobs must use different
slots.** Slot 0 is for the main line of work, 10 to 19 for sub-agents. Look at your stack
with `docker compose -p nctest-<slot> -f compose.yml ps`.

## What is in the stack

* **Nextcloud** from the variant image, installed like in production, with the production
  settings of `../nextcloud-config.json` (without LDAP and branding) and the apps
  `files_external`, `files_trashbin` and `files_versions`. Users are local users.
* **The stub** (`davstub/davstub.py`) plays the WebDAV back-end at `http://backend:8080/`
  with the user `test` and the password `test`. It keeps a tree in memory and answers
  as scripted: see its module docstring for the rules (`status`, `body`, `times`,
  `action: drop`, `omit_content_length`, ...). Tests control it through `stub`;
  `stub.fs(...)` changes the tree behind Nextcloud's back, like another program writing
  to the file system (a folder's timestamp and etag change when an entry is added, removed
  or renamed in it, as on POSIX; a file changed in place changes no folder).
* No LDAP, `sssd`, nginx or WSGIDAV. If a test needs the real back-end it belongs in
  `../../runtest.sh`'s stack, not here.

## Writing a test

```python
@pytest.mark.part("dav-errors")                 # picks expectations/dav-errors.toml
def test_backend_500_does_not_take_the_storage_offline(nc, stub):
    nc.create_user("alice", "Alice-pw-2026-xyz")
    nc.add_storage("/Backend")                  # WebDAV storage on the stub
    stub.seed({"/a.txt": "text"})
    stub.rule(method="PROPFIND", path="/a.txt", status=500)
    r = nc.dav("alice", "Alice-pw-2026-xyz", "GET", "/files/alice/Backend/a.txt")
    ...
```

`nc` is the stack: `occ(...)`, `sql(query)`, `dav(user, pw, method, path)`, `http(...)`,
`create_user`, `add_storage`, `log_mark()` / `log_since(mark)` for `nextcloud.log`, and
`stub`. What a test creates is removed again afterwards, and the stub is reset.
`add_storage` gives every storage a back-end user name of its own: storages with the same
host, root and user share a row of `oc_storages`, and with it the file cache and the
"offline" state, which leaks from one test into the next. Use
`stub` for the back-end: `seed`, `tree`, `rule`, `requests`, `mark`, `auth`. Read the
code in `nctest/stack.py` and `nctest/stubclient.py`; they are short.

Things to know:

* Use the stock authentication (`password::password`, the default of `add_storage`)
  unless the test is about our own mechanism, so that a test depends on one patch part.
* Give each test its own user names; the cleanup removes them.
* Nextcloud stores what it has seen about files. Set what the stub should serve **before**
  the first request of the test.
* The test stack switches off the 60 s caching of PHP files (`php-nctest.ini`), so that
  `occ config:system:set` takes effect immediately.
* Wait for conditions, not for time: the log, the stub's request log, the database.

## Expectations

`expectations/<part>.toml` says what each test of a part is expected to do per Nextcloud
version and variant:

```toml
part = "dav-errors"
[[expect]]
version = "23.0.3"            # or "*"
variant = "stock"             # stock | patched | parts (any parts: variant containing this part)
outcome = "fail"              # pass | fail
issue = "#35: a back-end 500 puts the external storage offline"
```

A row can name tests with the optional key `test`, a glob on the test's name with its
parameters (`test = "test_backend_5xx_*[[]MOVE-*"`: a `[` has to be written `[[]`, it would
start a character class); such a row wins over a row without one, and of several `test`
rows that match, the first in the file wins. A row with `version = "*"` on `stock` says "the
part is still needed on every version": a newer version that no longer shows the issue is
reported NOT REPRODUCED, which is the signal to look for.

A test **without** a part marker that uses the stack is a *control*: it has to pass on
every variant (it shows the harness and Nextcloud work as the test assumes). A control
that is a known defect carries `@pytest.mark.xfail(strict=True, reason=...)` and is
expected to fail.

A test expected to fail is run as a strict `xfail`: it fails as expected ("reproduced"),
or it passes and is reported as **NOT REPRODUCED**. A test that does not do what the
table says is a **REGRESSION**; a test without a row is **NEW**. The summary after the
run lists this per test. A test is done when it **fails on stock 23.0.3 with a message
that names the issue**, **passes with its part applied**, and does so three times in a row.

If an issue does not reproduce, say so with evidence; that is a finding.

## The tests of the harness

`test_davstub.py` tests the stub and needs no Docker. `test_p0_smoke.py` touches nothing
patched and has to pass on every variant; if it fails, no other result can be trusted.
