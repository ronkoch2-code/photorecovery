# Fix: `FingerprintQuery` fails with "unable to open database file" when Photos.app is active

## Summary

`osxphotos import` crashes with `sqlite3.OperationalError: unable to open
database file` during the fingerprint-based duplicate check whenever
`photolibraryd` has `Photos.sqlite` attached (i.e. whenever Photos.app or its
background helpers are running — which is essentially always, since
`photolibraryd` keeps the library mounted for the Memories, face analysis, and
similar services even after Photos.app is quit).

This makes `osxphotos import` practically unusable on a system that has ever
opened Photos.app with the target library, including the common case of
importing into an existing library.

## Root cause

`FingerprintQuery.__init__` opens Photos.sqlite with a plain
`sqlite3.connect(str(path))`, which respects OS-level locks. `photolibraryd`
holds an exclusive lock on Photos.sqlite, so this connection fails.

The rest of osxphotos sidesteps this by making a temporary copy of
`Photos.sqlite` (and its `-wal`/`-shm` companions) before opening — see
`PhotosDB._copy_db_file` in `photosdb/photosdb.py`, with the explanatory
comment:

```python
# required because python's sqlite3 implementation can't read a locked file
```

`FingerprintQuery` is the one place that doesn't do this.

## Fix

Apply the same copy-first pattern in `FingerprintQuery.__init__`:

- Copy `Photos.sqlite` (plus `-wal` and `-shm` if present) into a
  `tempfile.TemporaryDirectory`.
- Open the copy with `sqlite3.connect`.
- Clean up the temp dir in `__del__`.

The patch is ~15 lines in a single file (`osxphotos/fingerprintquery.py`) with
no API changes and no test-surface changes.

## Reproduction

```bash
# 1. Open Photos.app with some library, then quit it. photolibraryd keeps
#    the library locked in the background.
# 2. Run import:
osxphotos import /path/to/exported/photos --sidecar --walk --verbose
```

Expected: import proceeds.
Actual (before fix): `OperationalError: unable to open database file` in
`fingerprintquery.py:58` (`photos_by_fingerprint`), called from
`import_cli.py:3191` (`import_files`).

## Verification

With the patch applied, confirmed end-to-end against a live-locked library:

- Target: freshly-created empty Photos library on an external volume
  (`photolibraryd` attached and holding Photos.sqlite).
- Input: 15 exported images (originals + edited versions) with XMP sidecars.
- Result: `Done: imported 8 file groups, 0 errors`. All dates/metadata set
  correctly from sidecars. No SQLite errors.

## Related finding (separate repo, separate issue)

While verifying end-to-end, a second independent bug surfaced in
[`photoscript`](https://github.com/RhetTbull/photoscript):
`photosLibraryWaitForPhotos` in `photoscript.applescript` only returns `true`
when `(count of media items) > 0`, which means it times out with
`error number -128` when importing into an empty library. Workaround: keep
Photos.app open with the target library before invoking `osxphotos import`.
That's out of scope for this PR but worth tracking as a separate issue in the
photoscript repo.

## Audit: other read-only SELECTs against Photos.sqlite

A broader scan for the same pattern finds a few other plain `sqlite3.connect`
call sites against Photos.sqlite that look read-only and may be affected by
the same issue. They are not in the `osxphotos import` hot path so are not
addressed here, but flagging for a possible follow-up pass:

- `photodates.py:593, 690` — SELECT-only queries.
- `cli/dbversion.py:18` — reads schema objects.

(Write-path uses in `phototz.py` and the UPDATE statements in `photodates.py`
correctly require the caller to have Photos.app closed and are out of scope.)
