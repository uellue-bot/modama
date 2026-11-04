# Real back-end check of P2, P3, P4 (test deployment, 23.0.3 patched)

## Raw answers of the back-end to alice

| request | answer |
|---|---|
| PROPFIND /adhoc/rb/ 1 | 207; Content-Length 5824; application/xml; body '<?xml version=\'1.0\' encoding=\'UTF-8\'?> <D:multistatus xmlns:D="DAV:"><D:response><D:href>/' |
| PROPFIND /adhoc/rb/private/ 0 | 207; Content-Length 686; application/xml; body '<?xml version=\'1.0\' encoding=\'UTF-8\'?> <D:multistatus xmlns:D="DAV:"><D:response><D:href>/' |
| PROPFIND /adhoc/rb/private/ 1 | 403; Content-Length 65; text/plain; body 'permission error while opening /var/wsgidav-root/adhoc/rb/private' |
| GET /adhoc/rb/private/secret.txt  | 404; Content-Length 411; text/html; body "<!DOCTYPE HTML PUBLIC '-//W3C//DTD HTML 4.01//EN' 'http://www.w3.org/TR/html4/strict.dtd'>" |
| PROPFIND /adhoc/rb/private/secret.txt 0 | 404; Content-Length 411; text/html; body "<!DOCTYPE HTML PUBLIC '-//W3C//DTD HTML 4.01//EN' 'http://www.w3.org/TR/html4/strict.dtd'>" |
| HEAD /adhoc/rb/private/secret.txt  | 404; Content-Length 411; text/html; body '' |
| PROPFIND /adhoc/rb/locked/unreadable.txt 0 | 207; Content-Length 824; application/xml; body '<?xml version=\'1.0\' encoding=\'UTF-8\'?> <D:multistatus xmlns:D="DAV:"><D:response><D:href>/' |
| PROPFIND /adhoc/rb/x/y/ 1 | 207; Content-Length 1269; application/xml; body '<?xml version=\'1.0\' encoding=\'UTF-8\'?> <D:multistatus xmlns:D="DAV:"><D:response><D:href>/' |
| PROPFIND /adhoc/rb/x/y/z/ 1 | 403; Content-Length 63; text/plain; body 'permission error while opening /var/wsgidav-root/adhoc/rb/x/y/z' |
| GET /adhoc/rb/x/y/z/deep.txt  | 404; Content-Length 407; text/html; body "<!DOCTYPE HTML PUBLIC '-//W3C//DTD HTML 4.01//EN' 'http://www.w3.org/TR/html4/strict.dtd'>" |
| PROPFIND /adhoc/rb/locked/ 1 | 207; Content-Length 2154; application/xml; body '<?xml version=\'1.0\' encoding=\'UTF-8\'?> <D:multistatus xmlns:D="DAV:"><D:response><D:href>/' |
| GET /adhoc/rb/locked/locked.txt  | 200; Content-Length 19; text/plain; body 'sealed-content-8f3k' |
| GET /adhoc/rb/locked/unreadable.txt  | 403; Content-Length 414; text/html; body "<!DOCTYPE HTML PUBLIC '-//W3C//DTD HTML 4.01//EN' 'http://www.w3.org/TR/html4/strict.dtd'>" |
| DELETE /adhoc/rb/locked/locked.txt  | 403; Content-Length 543; text/html; body "<!DOCTYPE HTML PUBLIC '-//W3C//DTD HTML 4.01//EN' 'http://www.w3.org/TR/html4/strict.dtd'>" |
| MOVE /adhoc/rb/locked/locked.txt  | 403; Content-Length 543; text/html; body "<!DOCTYPE HTML PUBLIC '-//W3C//DTD HTML 4.01//EN' 'http://www.w3.org/TR/html4/strict.dtd'>" |
| MOVE /adhoc/rb/top.txt  | 403; Content-Length 540; text/html; body "<!DOCTYPE HTML PUBLIC '-//W3C//DTD HTML 4.01//EN' 'http://www.w3.org/TR/html4/strict.dtd'>" |
| DELETE /adhoc/rb/raw-del.txt  | 204; Content-Length absent; no type; body '' |
| PROPFIND /adhoc/rb/weird/ 1 | 500; Content-Length 596; text/html; body "<!DOCTYPE HTML PUBLIC '-//W3C//DTD HTML 4.01//EN' 'http://www.w3.org/TR/html4/strict.dtd'>" |

Entries of /adhoc/rb/ as the back-end lists them: ['locked/', 'other.txt', 'private/', 'public/', 'renamed.txt', 'top.txt', 'weird/', 'x/']

## P4: refused folders and files, through Nextcloud

- cold cache, listing of rb/: ['locked', 'other.txt', 'private', 'public', 'renamed.txt', 'top.txt', 'weird', 'x']
- listing of rb/ again (warm): ['locked', 'other.txt', 'private', 'public', 'renamed.txt', 'top.txt', 'weird', 'x']
- GET public/a.txt: 200 'content-of-a-1f3k'
- GET private/secret.txt: 403, secret exposed: False
- listing of private/: status 403
- listing of x/: ['ok.txt', 'y']; of x/y/: ['z']; of x/y/z/: status 403
- GET x/y/z/deep.txt: 403, secret exposed: False
- GET locked/unreadable.txt (600 bob, folder readable): 500 '<?xml version="1.0" encoding="utf-8"?>\n<d:error xmlns:d="DAV'
- listing of weird/ (invalid UTF-8 name): status 403
- listing of rb/ after all that: ['locked', 'other.txt', 'private', 'public', 'renamed.txt', 'top.txt', 'weird', 'x']
- nextcloud.log entries: [(2, 'files_external', 'Internal Server Error'), (2, 'files_external', 'Internal Server Error'), (4, 'webdav', 'Client error: `GET http://webdav:8080//adhoc/rb/locked/unreadable.txt` resulted in a `403 Forbidden`'), (2, 'files_external', 'Internal Server Error'), (2, 'files_external', 'Internal Server Error')]

## P3: refused delete and move, through Nextcloud

- listing of locked/ before: ['locked.txt', 'unreadable.txt']
- DELETE locked/locked.txt: 403 '<?xml version="1.0" encoding="utf-8"?>\n<d:error xmlns:d="DAV:" xmlns:s="http://sabredav.org/ns" xmlns:o="http://owncloud'
- listing of locked/ after: ['locked.txt', 'unreadable.txt']
- GET locked/locked.txt after: 200 'sealed-content-8f3k'
- trash bin: []
- listing of locked/ after files:scan: ['locked.txt', 'unreadable.txt']
- DELETE again: 403; listing: ['locked.txt', 'unreadable.txt']; trash: []
- MOVE locked/locked.txt to the home: 403 '<?xml version="1.0" encoding="utf-8"?>\n<d:error xmlns:d="DAV:" xmlns:s="http://sabredav.org/ns" xmlns:o="http://owncloud'
- home has moved-from-rb.txt: False; source listed: True
- home has moved-from-rb.txt after files:scan of the home: False
- home on disk: []
- MOVE (rename) within locked/: 500 '<?xml version="1.0" encoding="utf-8"?>\n<d:error xmlns:d="DAV:" xmlns:s="http://sabredav.org/ns">\n  <s:exception>OCP\\File'; listing: ['locked.txt', 'unreadable.txt']
- control, DELETE other.txt (alice's): 204; listing of rb/: ['locked', 'private', 'public', 'renamed.txt', 'top.txt', 'weird', 'x']; trash: ['other.txt.d1793810669']
- nextcloud.log entries: [(3, 'files_trashbin', "Couldn't move ER-C-Data/adhoc/rb/locked/locked.txt to the trash bin"), (4, 'webdav', 'Sabre\\HTTP\\ClientHttpException:Forbidden'), (3, 'files_trashbin', "Couldn't move ER-C-Data/adhoc/rb/locked/locked.txt to the trash bin"), (4, 'webdav', 'Sabre\\HTTP\\ClientHttpException:Forbidden'), (4, 'webdav', 'Sabre\\HTTP\\ClientHttpException:Forbidden'), (4, 'webdav', 'Sabre\\HTTP\\ClientHttpException:Forbidden'), (2, 'files_external', 'Internal Server Error')]

## P2: the back-end is down (502 from nginx), through Nextcloud

- raw MKCOL while down: 502; Content-Length 157; text/html; body '<html> <head><title>502 Bad Gateway</title></head> <body> <center><h1>502 Bad Gateway</h1>'
- MKCOL rb/newdir while down: 409 '<?xml version="1.0" encoding="utf-8"?>\n<d:error xmlns:d="DAV:" xmlns:s="http://sabredav.org/ns">\n  <s:exception>Sabre\\DA'
- DELETE rb/top.txt while down: 404
- PROPFIND of the home while down: 207; ER-C-Data listed: True
- PROPFIND of rb/ while down: 404
- PROPFIND depth 0 of the storage root while down: 207
- GET public/a.txt while down (a file Nextcloud knows): 404
- oc_storages while down: webdav::alice@webdav:8080///|1|
- back-end up again: True
- PROPFIND of rb/ right after: 207
- GET public/a.txt right after: 200
- MKCOL rb/newdir right after: 201
- PUT rb/newdir/w.txt right after: 201
- oc_storages after: webdav::alice@webdav:8080///|1|
- nextcloud.log entries: [(2, 'files_external', 'Bad Gateway'), (3, 'PHP', 'Undefined variable $response at /var/www/html/lib/private/Files/Storage/DAV.php#294'), (2, 'files_external', 'Bad Gateway'), (3, 'PHP', 'Undefined variable $response at /var/www/html/lib/private/Files/Storage/DAV.php#294'), (2, 'files_external', 'Bad Gateway'), (3, 'PHP', 'Undefined variable $response at /var/www/html/lib/private/Files/Storage/DAV.php#294'), (2, 'files_external', 'Bad Gateway'), (3, 'PHP', 'Undefined variable $response at /var/www/html/lib/private/Files/Storage/DAV.php#294'), (2, 'files_external', 'Bad Gateway'), (3, 'PHP', 'Undefined variable $response at /var/www/html/lib/private/Files/Storage/DAV.php#294'), (2, 'files_external', 'Bad Gateway'), (3, 'PHP', 'Undefined variable $response at /var/www/html/lib/private/Files/Storage/DAV.php#294'), (2, 'files_external', 'Bad Gateway'), (3, 'PHP', 'Undefined variable $response at /var/www/html/lib/private/Files/Storage/DAV.php#294'), (2, 'files_external', 'Bad Gateway'), (3, 'PHP', 'Undefined variable $response at /var/www/html/lib/private/Files/Storage/DAV.php#294'), (2, 'files_external', 'Bad Gateway'), (3, 'PHP', 'Undefined variable $response at /var/www/html/lib/private/Files/Storage/DAV.php#294'), (3, 'PHP', 'Trying to access array offset on value of type null at /var/www/html/lib/private/Files/Storage/DAV.p'), (2, 'files_external', 'Bad Gateway'), (3, 'PHP', 'Undefined variable $response at /var/www/html/lib/private/Files/Storage/DAV.php#294'), (3, 'PHP', 'Trying to access array offset on value of type null at /var/www/html/lib/private/Files/Storage/DAV.p'), (2, 'files_external', 'Bad Gateway'), (3, 'PHP', 'Undefined variable $response at /var/www/html/lib/private/Files/Storage/DAV.php#294'), (3, 'PHP', 'Trying to access array offset on value of type null at /var/www/html/lib/private/Files/Storage/DAV.p'), (2, 'files_external', 'Bad Gateway'), (3, 'PHP', 'Undefined variable $response at /var/www/html/lib/private/Files/Storage/DAV.php#294'), (3, 'PHP', 'Trying to access array offset on value of type null at /var/www/html/lib/private/Files/Storage/DAV.p'), (2, 'files_external', 'Internal Server Error')]
