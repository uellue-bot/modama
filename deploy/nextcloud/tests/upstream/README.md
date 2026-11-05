# Upstream Nextcloud's test suite on our patched tree

Requirement (docs/requirements/nextcloud-upgrade.md, 2.7): all normal upstream tests must
pass on the patched tree, except tests of behaviour we change on purpose; such exceptions
are listed, each with the patch part and the reason. This runs upstream's own suites for
the areas the patch parts touch on the stock tree and on the tree with the parts, and
compares: what fails only with the parts is either a regression or an exception to list.

```bash
./run.sh --variant stock      # builds nctest/upstream:35.0.2-stock on first use, runs the suites
./run.sh --variant patched    # the same with deploy/nextcloud/patches-35/ applied
./run.sh compare              # tests failing only on patched (exit 1 if any), and the reverse
```

The image is our 35 image (for its PHP and extensions) plus git, composer, the
`nextcloud/server` tree at the release tag with its 3rdparty submodule and the dev
dependencies (phpunit 11.5): the release image ships no tests. The parts are applied to the
git tree as a commit (`00-version` left out: no code, and `version.php` is written
differently in git). `run-in-container.sh` does what upstream's `autotest.sh` does with
sqlite: install into `/dev/shm`, enable the apps, phpunit with `tests/phpunit-autotest.xml`
(or `-external.xml`), JUnit output per suite in `/tmp/nctest-upstream/<variant>/`.

| suite | what | part |
|---|---|---|
| `storage` | `tests/lib/Files/Storage` (Common, Local, the wrappers) | 30 (`Common::moveFromStorage`) |
| `trashbin` | `apps/files_trashbin/tests` | 30 (`Trashbin::move2trash`) |
| `dav` | `apps/dav/tests/unit/Connector/Sabre` | the DAV connector |
| `external` | `apps/files_external/tests` without the backends | 10 (the mechanisms, the app) |
| `webdav` | `apps/files_external/tests/Storage/WebdavTest.php` against the patch tests' WebDAV stub, started in the container | 20 (`Storage\DAV`) |

Result on 35.0.2 (2026-11-05): 2200 tests, identical outcomes on stock and patched, nothing
failing only with the parts, so the exceptions list is empty. Six fail on both, for reasons
of upstream's tree and of the stub: the four `BearerAuthAwareSabreClientTest` cases (the
class under test is a second class inside `lib/private/Files/Storage/DAV.php`, not in the
classmap, so the test cannot autoload it) and `WebdavTest::testMimeType` /
`testMimetypeFallback` (the stub reports `application/octet-stream` for everything); the
other 92 `WebdavTest` cases run against the stub and pass, as do `external`, `trashbin`
and `dav` entirely.
