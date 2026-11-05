"""Options, fixtures and expectations of the Nextcloud patch tests, see README.md."""

import fnmatch
import json
import os
import tomllib
from pathlib import Path

import pytest

from nctest.stack import Stack
from nctest.variants import parts_of

HERE = Path(__file__).parent
EXPECTATIONS = HERE / "expectations"
CONTROL = "(control)"


def pytest_addoption(parser):
    group = parser.getgroup("nctest", "Nextcloud patch tests")
    group.addoption(
        "--nc-version",
        default=os.environ.get("NCTEST_VERSION", "23.0.3"),
        help="Nextcloud version of the base image",
    )
    group.addoption(
        "--variant",
        default=os.environ.get("NCTEST_VARIANT", "patched"),
        help="stock | patched | parts:<name>[,<name>] | image:<tag>",
    )
    group.addoption(
        "--slot",
        type=int,
        default=int(os.environ.get("NCTEST_SLOT", "0")),
        help="stack slot: project and ports",
    )
    group.addoption(
        "--keep-stack",
        action="store_true",
        help="leave the stack running after the tests",
    )
    group.addoption(
        "--reuse-stack",
        action="store_true",
        help="use the stack of the slot if it is running with the right image",
    )
    group.addoption(
        "--only-part",
        default=None,
        help="run only the tests marked with this patch part (not the controls)",
    )
    group.addoption(
        "--nctest-report",
        default=None,
        help="write the results per test as JSON to this file",
    )


def pytest_configure(config):
    config._nctest_results = []


# Expectations ---------------------------------------------------------------
def load_expectations():
    """{part: [rows]} from expectations/<part>.toml"""
    result = {}
    for path in sorted(EXPECTATIONS.glob("*.toml")):
        data = tomllib.loads(path.read_text())
        result[data["part"]] = data.get("expect", [])
    return result


def matching_row(rows, version, variant, part_variants, test_name=""):
    """The row for this test, version and variant.

    A row with a `test` key (a glob on the test's name, parameters included) is for
    those tests only and wins over a row without one. "stock" and "patched" match
    the variant by name; "parts" matches every `parts:...` variant that contains
    the part of the test.
    """
    general = None
    for row in rows:
        if row["version"] not in (version, "*"):
            continue
        if not (
            row["variant"] == variant or (row["variant"] == "parts" and part_variants)
        ):
            continue
        if "test" in row:
            if fnmatch.fnmatchcase(test_name, row["test"]):
                return row
        elif general is None:
            general = row
    return general


def is_stack_test(item):
    return "nc" in item.fixturenames or "stack" in item.fixturenames


def pytest_collection_modifyitems(config, items):
    version, variant = config.getoption("--nc-version"), config.getoption("--variant")
    only = config.getoption("--only-part")
    expectations = load_expectations()
    deselected = []
    for item in list(items):
        marker = item.get_closest_marker("part")
        if not marker:
            if only:
                if is_stack_test(item):
                    items.remove(item)
                    deselected.append(item)
            elif is_stack_test(item):
                # A control: it has to pass on every variant, unless it is a known defect
                item.nctest_part, item.nctest_expect = CONTROL, None
            continue
        part = marker.args[0]
        if only and part != only:
            items.remove(item)
            deselected.append(item)
            continue
        applied = parts_of(variant, version) if not variant.startswith("image:") else []
        contains = any(a == part or a.split("-", 1)[-1] == part for a in applied)
        row = matching_row(
            expectations.get(part, []),
            version,
            variant,
            variant.startswith("parts:") and contains,
            item.name,
        )
        item.nctest_part, item.nctest_expect = part, row
        if row and row["outcome"] == "fail":
            item.add_marker(
                pytest.mark.xfail(
                    strict=True,
                    # Only a failed assertion counts as "the issue is reproduced". Any other
                    # exception (a failed occ call, a timeout, a harness error) is reported as
                    # a harness error, not as a reproduction.
                    raises=AssertionError,
                    reason=f"expected to fail, reproduces: {row.get('issue', '?')}",
                )
            )
    if deselected:
        config.hook.pytest_deselected(items=deselected)


# Results and summary ---------------------------------------------------------
@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    if report.when != "call" and not (report.when == "setup" and report.failed):
        return
    part = getattr(item, "nctest_part", None)
    if part is None:
        return
    row = getattr(item, "nctest_expect", None)
    unexpected_pass = report.failed and str(report.longrepr).startswith(
        "[XPASS(strict)]"
    )
    if report.skipped and not hasattr(report, "wasxfail"):
        observed = "skip"
    elif hasattr(report, "wasxfail") or unexpected_pass:
        # an xfail: the test was expected to fail; it did (xfailed) or it did not (strict xpass)
        observed = "pass" if unexpected_pass else "fail"
    elif report.passed:
        observed = "pass"
    elif item.get_closest_marker("xfail") is not None:
        # expected to fail, but not with a failed assertion: not a reproduction
        observed = "error"
    else:
        observed = "fail"
    if part == CONTROL:
        # expected to pass, or to fail where the test itself says it is a known defect
        known_defect = item.get_closest_marker("xfail") is not None
        expected = "fail" if known_defect else "pass"
    else:
        expected = row["outcome"] if row else None
    if observed == "error":
        verdict = "HARNESS ERROR"  # an exception that is not a failed assertion
    elif observed == "skip":
        verdict = "n/a"  # inconclusive: the test says its precondition was not met
    elif expected is None:
        verdict = "NEW"
    elif observed == expected:
        verdict = "ok"
    elif expected == "fail":
        verdict = "NOT REPRODUCED"  # the issue did not show: the patch part may not be needed here
    else:
        verdict = "REGRESSION"
    message = ""
    if observed in ("fail", "error", "skip") and call.excinfo is not None:
        # why it failed (so that a test failing for a harness reason on another
        # Nextcloud version is not mistaken for a reproduced issue) or skipped
        # (which precondition was not met)
        first = (str(call.excinfo.value).strip().splitlines() or [""])[0]
        message = f"{type(call.excinfo.value).__name__}: {first}"[:400]
    item.config._nctest_results.append(
        {
            "part": part,
            "test": item.nodeid,
            "observed": observed,
            "expected": expected,
            "verdict": verdict,
            "message": message,
        }
    )


def pytest_terminal_summary(terminalreporter, config):
    results = config._nctest_results
    version, variant = config.getoption("--nc-version"), config.getoption("--variant")
    path = config.getoption("--nctest-report")
    if path:
        Path(path).write_text(
            json.dumps(
                {"version": version, "variant": variant, "results": results}, indent=2
            )
        )
    if not results:
        return
    terminalreporter.section(f"patch tests: Nextcloud {version}, variant {variant}")
    width = max(len(r["test"]) for r in results)
    terminalreporter.write_line(f"{'test':<{width}}  observed  expected  verdict")
    for r in results:
        terminalreporter.write_line(
            f"{r['test']:<{width}}  {r['observed']:<8}  {str(r['expected']):<8}  {r['verdict']}"
        )


# Fixtures --------------------------------------------------------------------
@pytest.fixture(scope="session")
def stack(request):
    config = request.config
    s = Stack(
        config.getoption("--nc-version"),
        config.getoption("--variant"),
        config.getoption("--slot"),
        log=lambda m: print(f"\n[nctest] {m}"),
    )
    s.up(reuse=config.getoption("--reuse-stack"))
    yield s
    if not (config.getoption("--keep-stack") or config.getoption("--reuse-stack")):
        s.down()


@pytest.fixture
def nc(stack):
    """The stack, with what a test created removed again afterwards."""
    yield stack
    stack.cleanup()


@pytest.fixture
def stub(nc):
    """Control of the WebDAV stub: fresh and empty for every test."""
    nc.stub.reset()
    return nc.stub
