# How to submit this PR

Repo: https://github.com/RhetTbull/osxphotos

## Commit message

Title (≤70 chars):

    Fix: FingerprintQuery fails when Photos.sqlite is locked

Body:

    FingerprintQuery.__init__ opens Photos.sqlite with a plain
    sqlite3.connect(), which fails when photolibraryd holds an exclusive
    lock on the database — the normal state whenever Photos.app or its
    background services are running. This broke `osxphotos import`
    against any library that has ever been opened in Photos.app.

    Apply the same copy-first pattern that PhotosDB._copy_db_file uses:
    copy Photos.sqlite plus -wal/-shm to a TemporaryDirectory, then open
    the copy. Clean up in __del__.

    Verified end-to-end against a live-locked empty target library:
    `osxphotos import --sidecar` succeeds and applies all metadata.

## Steps

1. Fork `RhetTbull/osxphotos` on GitHub (Fork button).
2. Clone your fork and branch:
   ```bash
   git clone git@github.com:<your-user>/osxphotos.git
   cd osxphotos
   git checkout -b fix-fingerprintquery-locked-db
   ```
3. Apply the patch:
   ```bash
   git apply /Volumes/FS001/pythonscripts/photorecovery/reports/osxphotos-pr/fix.patch
   ```
   (or manually edit `osxphotos/fingerprintquery.py` to match the current
   installed-package version in your site-packages).
4. Run the existing test suite to confirm nothing regresses:
   ```bash
   pip install -e '.[dev]'
   pytest tests/
   ```
5. Commit:
   ```bash
   git add osxphotos/fingerprintquery.py
   git commit
   ```
6. Push:
   ```bash
   git push -u origin fix-fingerprintquery-locked-db
   ```
7. Open the PR on GitHub with the body from `PR_DESCRIPTION.md`.

## Testing hints for the PR description / checks section

A minimal test would cover:

- FingerprintQuery can be instantiated while the DB file has an advisory
  lock held by another process (simulate with fcntl flock in a subprocess
  fixture).
- Tempdir is cleaned up after the instance is garbage-collected.
- `photos_by_fingerprint` returns expected results against a fixture
  library.

If test infrastructure already stubs out a locked library, reuse it;
otherwise note in the PR that manual verification was done against a
live macOS 26 / Photos 11.1 environment with photolibraryd active.

## Related separate issue to file against photoscript

Repo: https://github.com/RhetTbull/photoscript
Title: `photosLibraryWaitForPhotos` times out with -128 on empty target library

    photoscript.applescript:22–43 loops on `(count of media items)` until
    non-zero and errors -128 on timeout, breaking any workflow that
    imports into a library that starts empty (e.g. rebuilding from an
    export). Proposed fix: verify Photos.app is responsive (e.g., check
    `running of application "Photos"` or a ping command) rather than
    requiring mediaItemCount > 0.
