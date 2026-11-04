"""P0: the harness itself. Nothing patched is involved, so this passes on every variant."""

import pytest

USER, PASSWORD = "alice", "Alice-pw-2026-xyz"


@pytest.mark.part("smoke")
def test_list_download_and_upload_through_an_external_storage(nc, stub):
    nc.create_user(USER, PASSWORD)
    nc.add_storage("/Backend")
    stub.seed({"/hello.txt": "hello", "/folder/": None})

    listing = nc.dav(
        USER, PASSWORD, "PROPFIND", f"/files/{USER}/Backend/", headers={"Depth": "1"}
    )
    assert listing.status == 207, listing.text
    assert "hello.txt" in listing.text and "folder" in listing.text

    download = nc.dav(USER, PASSWORD, "GET", f"/files/{USER}/Backend/hello.txt")
    assert (download.status, download.body) == (200, b"hello")

    upload = nc.dav(
        USER, PASSWORD, "PUT", f"/files/{USER}/Backend/new.txt", body=b"uploaded"
    )
    assert upload.status in (201, 204), upload.text
    assert stub.tree()["/new.txt"]["content"] == "uploaded"
