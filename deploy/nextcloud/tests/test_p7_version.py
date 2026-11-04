"""P7: part 00-version. The fifth version field makes the entrypoint apply a new patch set.

The official image keeps Nextcloud twice: baked in at /usr/src/nextcloud and live in the
volume /var/www/html. Its entrypoint copies the baked-in code over the live code and runs
`occ upgrade` only if the baked-in version is greater than the live one. Our patches
change code but not the Nextcloud version, so an image with changed patches would keep
running the old patched code from the volume. The patch part appends a patch revision
as a fifth version field; bumping it makes the entrypoint update.

The tests build throwaway images FROM the image of the variant under test, with a marker
file in /usr/src/nextcloud as the "changed patch", and start them on the volume and the
database of an installed stack. They restart containers; a test that changed the volume
makes the next one start from a freshly installed stack (about 40 s).

Expectations: only test_a_bumped_revision_forces_the_update is a part test (stock fails,
patched and parts:version pass). The other tests are not tied to a variant: the baseline
tests pass everywhere, the tests of the latent defect are strict xfail in the code, because
expectation files have one row per variant and part, not per test (see the report).
"""

import pytest

import helpers_version as hv

MARKER_A, MARKER_B = "marker of image A", "marker of image B"


@pytest.fixture(scope="module")
def images(stack):
    imgs = hv.ThrowawayImages(stack.image, stack.slot)
    yield imgs
    imgs.remove()


@pytest.fixture(scope="module")
def _state(request, stack):
    state = {"dirty": False}
    yield state
    config = request.config
    if state["dirty"] and (
        config.getoption("--keep-stack") or config.getoption("--reuse-stack")
    ):
        stack.up()  # leave a clean stack of the variant behind


@pytest.fixture
def fresh(stack, _state):
    """The stack as freshly installed with the image of the variant."""
    if _state["dirty"]:
        stack.up()
        _state["dirty"] = False
    yield stack


def swap(stack, state, image):
    result = hv.swap_nextcloud(stack, image)
    if "Initializing nextcloud" in result.logs:
        state["dirty"] = True  # the entrypoint touched the volume
    return result


# Fast tests of the comparison itself -----------------------------------------------
def test_version_greater_orders_single_digit_revisions(stack):
    pairs = [
        ("23.0.3.2.8", "23.0.3.2.7"),  # newer revision
        ("23.0.3.2.7", "23.0.3.2.8"),  # older revision
        ("23.0.3.2.7", "23.0.3.2.7"),  # same
        ("23.0.3.2.7", "23.0.3.2"),  # patched over stock
        ("23.0.4.0", "23.0.3.2.7"),  # newer Nextcloud over any revision
    ]
    assert hv.version_greater_in_image(stack.image, pairs) == [
        True,
        False,
        False,
        True,
        True,
    ]


@pytest.mark.xfail(
    strict=True,
    reason="latent defect: no fix in the patch; sort ignores the fifth field and "
    "the fallback compares lexicographically, so revision 10 < 9",
)
def test_version_greater_treats_revision_10_as_newer_than_9(stack):
    newer, older = hv.version_greater_in_image(
        stack.image, [("23.0.3.2.10", "23.0.3.2.9"), ("23.0.3.2.9", "23.0.3.2.10")]
    )
    assert (newer, older) == (True, False), (
        "version_greater: revision 10 is not greater than revision 9 "
        f"(10>9: {newer}, 9>10: {older}); the fifth field is not sorted numerically"
    )


# Container tests ---------------------------------------------------------------------
def test_without_a_bump_the_changed_image_does_not_reach_the_volume(
    fresh, _state, images
):
    """The issue itself: same version, changed code. True on every variant (a premise)."""
    b = images.build(
        "b", MARKER_B
    )  # same version as the installed image, one more file
    assert hv.volume_file(fresh, hv.MARKER_PATH) is None

    result = swap(fresh, _state, b)
    assert result.running, result.logs
    assert "Upgrading nextcloud" not in result.logs
    # B is running (its baked-in copy has the marker), but the live copy is still the old code
    baked = fresh.compose(
        "exec", "-T", "nextcloud", "cat", f"/usr/src/nextcloud/{hv.MARKER_PATH}"
    )
    assert baked.stdout.strip() == MARKER_B
    assert hv.volume_file(fresh, hv.MARKER_PATH) is None


@pytest.mark.part("version")
def test_a_bumped_revision_forces_the_update(fresh, _state, images):
    """Requirement: a new image that bumps the patch revision updates the live code."""
    own = hv.version_tuple(images.base_version_php)
    assert len(own) >= 5, (
        f"the image's version.php is {own}: it has no patch-revision field, so a changed "
        "patch cannot be rolled out; the entrypoint would keep running the old live code "
        "from the volume (the issue: no fifth version field)"
    )
    bumped = own[:4] + [own[4] + 1]
    a = images.build("a", MARKER_A)
    b = images.build("b", MARKER_B, bumped)
    assert swap(fresh, _state, a).running

    result = swap(fresh, _state, b)
    assert result.running, (
        f"image with revision {bumped[4]} did not start:\n{result.logs}"
    )
    assert "Upgrading nextcloud from" in result.logs, result.logs
    assert (hv.volume_file(fresh, hv.MARKER_PATH) or "").strip() == MARKER_B
    status = fresh.occ("status").stdout
    assert ".".join(map(str, bumped)) in status, status
    assert hv.volume_version(fresh) == bumped


@pytest.mark.xfail(
    strict=True,
    reason="latent defect: no fix in the patch; revision 10 is treated as a downgrade",
)
def test_revision_10_updates_data_at_revision_9(fresh, _state, images):
    base = hv.version_tuple(images.base_version_php)[:4]
    nine = images.build("r9", "marker of revision 9", base + [9])
    ten = images.build("r10", "marker of revision 10", base + [10])
    assert swap(fresh, _state, nine).running
    assert hv.volume_version(fresh) == base + [9]

    result = swap(fresh, _state, ten)
    assert result.running and "Upgrading nextcloud from" in result.logs, (
        "latent defect: image at revision 10 does not update data at revision 9 "
        f"(exit code {result.exit_code}): {result.logs.strip().splitlines()[-1:]}"
    )
    assert hv.volume_version(fresh) == base + [10]
