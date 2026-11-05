# The patch tests against the real back-end

The patch tests in `..` run against a WebDAV stub that answers 403 or 5xx on demand. A stub
reproduces the stub's idea of the back-end; `probe.py` builds the same situations on the real
file system behind WSGIDAV in the test deployment and records what the back-end really answers
and what the user then gets through Nextcloud. Run it after a change of the back-end, the
nginx in front of it, or the patch parts P2 to P4, and compare with `report-<date>.md`.

```bash
cd deploy && ./uptest.sh                       # the test deployment, Nextcloud = production image
python3 nextcloud/tests/real-backend/probe.py  # about 2.5 minutes; prints a Markdown report
```

It needs nothing but the standard library and `docker compose`. It creates `/adhoc/rb` in the
back-end as root in the `webdav-backend` container (bob's private folders next to alice's
files, a folder alice may read but not write to, a file she may not read, a file name that is
not UTF-8), stops and starts `webdav-backend` once for a real 502, and removes everything
afterwards (`--keep` leaves the files). It uses the test directory's users alice and bob.

## What the real back-end answers (2026-11-04, `report-2026-11-04.md`)

WSGIDAV impersonates the authenticated user for every request (`suid.py`), so a refusal is a
real `EACCES`; `as_DAVError` maps `PermissionError` to 403 and any other exception to 500.
nginx (`webdav`) sits in front and answers 502 when gunicorn is unreachable.

| situation | the back-end answers alice | the stub used to answer |
|---|---|---|
| folder of bob (700): its own PROPFIND depth 0 | 207 | 403 |
| the same folder, PROPFIND depth 1 (listing it) | 403 `text/plain` "permission error while opening ...", Content-Length | 403, empty |
| anything beneath it (GET, HEAD, PROPFIND) | 404 (the back-end cannot stat it) | 403 |
| DELETE or MOVE of a file in a folder alice may not write to | 403 `text/html`, Content-Length | 403, empty |
| a file of bob (600) in a folder alice may read: PROPFIND / GET | 207 / **200 with the content** before the fix of the back-end (see below), 403 `text/html` after it (`report-2026-11-04-after-sendfile-fix.md`); Nextcloud 23 then answers the user 500, not the content | n/a |
| a file name that is not valid UTF-8: PROPFIND of its folder | 500 `text/html` (`UnicodeEncodeError` in `get_ref_url`) | 500, empty |
| gunicorn down: anything | 502 `text/html` from nginx, Content-Length | 502, empty |

The P4 tests now install the real shape (`refuse_folder_like_wsgidav`). With it the case of
the issue (a private folder met at a cold cache, or one that becomes private after the user
has seen it) fails on stock 23 and is fixed by the part; a folder that becomes private
without changing (no new entry in it) is served from the cache with its old names on every
version ("ghost entries"), and opening one that did change answers 403 on 23 to 31 but 500
on 33 and 35;
with the stub's earlier, stricter shape (the folder's own depth-0 PROPFIND refused too) it
had looked unfixable, which WSGIDAV never produces. The empty 403/5xx bodies of the stub
make no difference to Nextcloud (it reacts to the status), so P2 and P3 keep them. The
"403 without Content-Length" remembered from the tracker was not seen.

## What the user gets through Nextcloud (23.0.3 with all patch parts)

* **P4**: the listing of a folder with a private sub-folder is complete at a cold cache and
  warm; the private folder is listed, listing it answers 403, its files 403, nothing of
  their content is exposed; the same two levels down. The folder with the bad file name
  answers 403 (the part `dav-errors` turns the back-end's 500 into a refusal of that folder)
  and the rest of the storage stays usable.
* **P3**: a refused DELETE answers 403, the file stays listed and readable, also after
  `files:scan`, the trash bin does not offer it, a repeated DELETE is the same; a MOVE into
  the home with a refused delete of the source answers 403 and leaves no copy (not in the
  listing, not after a scan, not on disk); a refused rename within the storage answers 500
  (`ForbiddenException` page; not part of the patch); an allowed delete goes to the trash.
  The same as the tests show with the stub.
* **P2**, back-end down, with the part's revision of 2026-11-05 (`report-2026-11-05.md`, on
  35 read-only): while it is down the home lists fine with the storage in it, everything
  inside the storage answers 503 (MKCOL, DELETE, listings, a known file), `oc_storages`
  marks it unavailable; 18 s after the back-end is back the listing answers 207 again, the
  file ids are the same as before (shares survive), MKCOL and PUT work at once. Before that
  revision (`report-2026-11-04*.md`, 23 patched): `oc_storages.available` stayed 1, **every
  folder and every known file answered 404** (MKCOL 409) because the part's 502 branch made
  `propfind()` return nothing, and a DELETE during the outage dropped the file's cache row
  (on 35 a listing dropped the storage's whole cache): the shares into the storage dangled.
  That is now covered by two tests of P2 (`test_a_total_outage_*`).

## Findings outside the tests

* **Access control bypass in the deployment, fixed in the WSGIDAV fork**: nginx `webdav`
  runs as `user root` (`webdav-proxy.etc.nginx.nginx.conf`) and WSGIDAV answered GET with
  `X-Accel-Redirect` (`sendfile` in `wsgidav.json`) without opening the file as the user
  (`request_server.py`, `_send_resource`): a file the user may not read in a folder she
  may enter was served with its content; the only protection was the folder's
  permissions. The fork (`deploy/wsgidav`, branch `suid`) now opens the file as the
  requesting user before delegating and answers 403 if that fails, with a test
  (`tests/test_wsgidav_app.py`). The image has to be rebuilt and deployed.
* A file name that is not valid UTF-8 makes WSGIDAV answer 500 for the whole folder
  (#154, "unusual files").
* WSGIDAV insists that a MOVE's `Destination` has the request's host; through nginx that
  is `webdav:8080`. Nextcloud does it right; a client sending the public host gets 502.
