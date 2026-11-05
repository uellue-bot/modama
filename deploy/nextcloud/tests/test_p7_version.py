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

Expectations: only test_the_image_has_a_patch_revision is a part test (stock fails,
patched and parts:version pass); test_control_the_entrypoint_rolls_out_a_bumped_fifth_field
is a control (every variant) that shows the entrypoint honours the fifth field. The other tests are not tied to a variant: the baseline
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
    if state["dirty"]:
        # leave a clean stack of the variant behind: the test files after this one
        # (and a kept or reused stack) must not find a swapped or stopped container
        stack.up()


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
    raises=AssertionError,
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
def test_the_image_has_a_patch_revision(stack):
    """The part's content: the image's version.php has a fifth field, the patch revision.

    Without it a changed patch set cannot be rolled out (see the control below). It needs
    no container: it reads the image of the variant under test.
    """
    own = hv.version_tuple(hv.image_file(stack.image, "/usr/src/nextcloud/version.php"))
    assert len(own) >= 5, (
        f"the image's version.php is {own}: it has no patch-revision field, so a changed "
        "patch cannot be rolled out; the entrypoint would keep running the old live code "
        "from the volume (the issue: no fifth version field)"
    )


def test_control_the_entrypoint_rolls_out_a_bumped_fifth_field(
    nc, fresh, _state, images
):
    """Control (no part, every variant): this Nextcloud's entrypoint honours a fifth field.

    From the image of the variant it builds A and B that differ in the marker file and in
    the fifth version field (the image's own revision + 1 and + 2; 0 if it has none). The
    entrypoint has to update the live code when the fifth field is bumped, and the user's
    files have to survive. Shows whether an entrypoint still honours the fifth field, which
    the part 00-version depends on: on stock it needs no patch, only the field.
    """
    own = hv.version_tuple(images.base_version_php)
    base_rev = own[4] if len(own) > 4 else 0
    if base_rev + 2 > 9:
        pytest.skip(
            f"precondition: revision {base_rev + 2} has two digits; see the revision 10 test"
        )
    rev_a, rev_b = own[:4] + [base_rev + 1], own[:4] + [base_rev + 2]
    user, password = "p7user", "P7-pw-2026-xyz"
    nc.create_user(user, password)
    put = nc.dav(
        user, password, "PUT", f"/files/{user}/survives.txt", body=b"user data 7c1e"
    )
    assert put.status in (201, 204), (
        put.status
    )  # precondition on the stack, not the part
    a = images.build("ca", MARKER_A, rev_a)
    b = images.build("cb", MARKER_B, rev_b)

    result = swap(fresh, _state, a)
    assert result.running, (
        f"image with revision {rev_a[4]} did not start:\n{result.logs}"
    )
    assert (hv.volume_file(fresh, hv.MARKER_PATH) or "").strip() == MARKER_A
    assert hv.volume_version(fresh) == rev_a

    result = swap(fresh, _state, b)
    assert result.running, (
        f"image with revision {rev_b[4]} did not start:\n{result.logs}"
    )
    assert "Upgrading nextcloud from" in result.logs, result.logs
    assert (hv.volume_file(fresh, hv.MARKER_PATH) or "").strip() == MARKER_B, (
        "the entrypoint did not copy the changed code to the volume: it ignores the "
        f"fifth version field ({rev_a[4]} -> {rev_b[4]})"
    )
    assert hv.volume_version(fresh) == rev_b
    status = fresh.occ("status").stdout
    assert ".".join(map(str, rev_b)) in status, status
    got = nc.dav(user, password, "GET", f"/files/{user}/survives.txt")
    assert (got.status, got.body) == (200, b"user data 7c1e"), (
        f"the user's file did not survive the image swap: {got.status} {got.text[:200]}"
    )


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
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
