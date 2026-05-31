# Strip ImportSession (ZKIND=1506) rows from rebuilt library

Companion doc for `strip_import_sessions.sh`.

## Is this strip even necessary? (read first)

Maybe not — depends on what actually drove the original iOS wedge.

The 2026-04-22 diagnosis identified two contributors to the iOS `CKQueryOperation(CPLAlbumChange)` 60s timeout on the old library:

- **5,440** live `ZKIND=1506` records, AND
- **23,818** `remappedDeletes` tombstones.

Crucially, iOS's `CKQueryOperation` walks both live + tombstones in one stream; macOS's `CKFetchRecordZoneChangesOperation(nil_token)` skips tombstones entirely. The macOS-vs-iOS API gap was the empirical smoking gun, and tombstones were plausibly the dominant slowness factor.

A freshly uploaded library starts with **0 tombstones**. So the iOS enumeration on the rebuilt zone is `~48K live + 0 tombstones` (if we don't strip), vs the original `~5K live + ~24K tombstones`. We have no data point to predict whether that tombstone-free ~48K live count fits inside iOS's 60s budget — it's plausible either way.

Three decision paths:

1. **Strip pre-upload** (this script). Lowest risk on iOS bootstrap. Cost: one-time DB surgery plus a test-rebuild verification.
2. **Upload as-is and measure.** Enable iCloud on the rebuilt library, see whether iOS bootstraps. If yes, the strip was never needed. If no, you've burned an upload cycle and the cloud zone now has tombstones for whatever you subsequently delete — making the strip path harder than it would have been pre-upload.
3. **Strip pre-upload, skip the test-rebuild verification.** The reference graph is clean enough that a direct prod-rebuild strip is ~95% safe; the 5% is "Photos.app might do something surprising on first open." Faster, slightly more risk.

Path 1 is the asymmetric-payoff choice: cheap, reversible (the script makes a backup), and worst case is "we didn't need to but it didn't hurt." Path 2 is the lowest-effort path if you're willing to accept the "wasted upload + harder strip-after" downside if it turns out the strip *was* needed.

## Why this exists

The original library had ~5,440 `ZKIND=1506` (`PLGenericAlbumKindMomentImport`) rows — legacy iPhoto auto-grouping albums from the pre-2015 iPhoto→Photos migration. Mac CPL handled them fine, but iOS CPL bootstraps Initial Download via `CKQueryOperation(CPLAlbumChange)` against a 60-second hard URL timeout, and the resulting enumeration walks every one of those records plus ~23k `remappedDeletes` tombstones. iOS times out and never completes the bootstrap. This is the iOS sync wedge documented in `project_photo_sync_issue.md`.

The rebuild path (osxphotos `--update` extraction → `osxphotos import` into a fresh library) was supposed to produce a clean library with ~no `CPLAlbumChange` history. But on inspection of the in-progress prod-rebuild library on 2026-05-12 with ~29k assets imported, there were **27,429 ZKIND=1506 rows** in `ZGENERICALBUM` — **roughly 1 per imported asset**.

Root cause: `osxphotos import` calls `photoscript` which calls AppleScript `tell application "Photos" to import`. Photos.app stamps a fresh `ZIMPORTSESSIONID` for every AppleScript import call, and materializes a `ZGENERICALBUM` row with `Z_ENT=42` (`ImportSession` entity, `ZKIND=1506`) per session. With per-file import calls, that's one album per file — extrapolating to the full ~51k assets gives ~48k MomentImport rows, about 9× the pile that already wedges iOS bootstrap.

If we let the rebuild complete and re-enable iCloud Photos on it, iOS bootstrap will be *worse*, not fixed. So we strip the rows out locally before first iCloud sync.

## Why local DELETE is safe here (unlike on the original library)

The original library couldn't be cleaned with a local DELETE because the cloud zone already had records for every album; deletion locally would race with a re-pull from cloud, and Photos detects out-of-band DB edits and triggers a library rebuild that re-pulls anyway.

The rebuilt library has never synced:

- `ZCLOUDMASTER` = 0
- All `ZGENERICALBUM` rows with `ZKIND=1506` have `ZCLOUDGUID` NULL and `ZCLOUDLOCALSTATE=0`
- All `ZASSET.ZCLOUDLOCALSTATE` = 0

There is no cloud-side mirror to fight. A local DELETE leaves nothing for CPL to reconcile.

## Reference graph for a ZKIND=1506 row

Verified on prod-rebuild 2026-05-12:

| From | Refs to 1506 rows | Action |
|---|---:|---|
| `ZASSET.ZIMPORTSESSION` | 29,184 (every asset) | `UPDATE … SET ZIMPORTSESSION=NULL` |
| `Z_33ASSETS` (album↔asset join) | 0 | none |
| `Z_32ALBUMLISTS` (album↔list join) | 0 | none |
| `Z_32KEYASSETS` (key-asset join) | 0 | none |
| `ZGENERICALBUM.ZPARENTFOLDER` | all NULL | none |

`ImportSession` is entity `Z_ENT=42`, modeled as a peer of `Album`/`GenericAlbum` under `ZGENERICALBUM` — but Photos does not put it into the asset-album join tables. The only reference path is the direct `ZASSET.ZIMPORTSESSION` FK.

`ZIMPORTSESSION` is nullable. Assets imported via PhotoKit `PHAssetCreationRequest` typically have it NULL. Setting it NULL on these AppleScript-imported assets is consistent with that state.

## Core operation

```sql
BEGIN IMMEDIATE;
UPDATE ZASSET SET ZIMPORTSESSION = NULL
  WHERE ZIMPORTSESSION IN (SELECT Z_PK FROM ZGENERICALBUM WHERE ZKIND=1506);
DELETE FROM ZGENERICALBUM WHERE ZKIND=1506;
COMMIT;
PRAGMA wal_checkpoint(TRUNCATE);
VACUUM;
```

The script wraps this with: writer-process check, cloud-state safety check, join-table safety check, backup of `database/` dir, WAL checkpoint, transaction, VACUUM, verification.

## Preconditions

1. **Rebuild fully done.** If `osxphotos import` / `bulk_import.py` / `rebuild.sh` is still running, the script will refuse to commit. (And new 1506 rows would appear right after the delete.)
2. **Photos.app and friends quit.**
   ```
   osascript -e 'tell application "Photos" to quit'
   killall photolibraryd photoanalysisd mediaanalysisd cloudphotod 2>/dev/null || true
   ```
   Verify with `lsof "$LIBRARY/database/Photos.sqlite"` — should be empty.
3. **External backup of the bundle exists.** Daily rsync to `/Volumes/FS001/Photos Backup/` should suffice, but pause the sync job first if it's still mirroring the prod-rebuild library. The script also makes its own copy of just the `database/` dir alongside the library before mutating; that's a fast in-place restore if Photos rejects the modified DB.
4. **iCloud Photos NOT yet enabled on this library.** The whole point. Once cloud sees the library, the safe-DELETE window closes.

## Recommended workflow

```bash
cd /Volumes/FS001/pythonscripts/photorecovery

# 1. Wait for rebuild to finish (osxphotos / bulk_import / rebuild.sh all exited)

# 2. Quit writers
osascript -e 'tell application "Photos" to quit'
killall photolibraryd photoanalysisd mediaanalysisd cloudphotod 2>/dev/null || true
lsof "/Volumes/PhotoRebuild/prod-rebuild-photo-library.photoslibrary/database/Photos.sqlite"
# (expect empty output)

# 3. Dry run on the prod-rebuild library — reports counts, no mutation
./reports/strip_import_sessions.sh

# 4. Try it on the disposable test-rebuild library first (smaller, can throw away)
./reports/strip_import_sessions.sh \
    --library "/Volumes/FS001/Photos Backup/test-rebuild/<lib-name>.photoslibrary" \
    --commit

# 5. Open test-rebuild in Photos.app. Verify:
#    - library opens cleanly (no rebuild-on-open prompt)
#    - Albums/Imports sidebar is sane
#    - re-check ZKIND distribution after Photos has had a few minutes to settle:
#      sqlite3 "$LIB/database/Photos.sqlite" \
#        "SELECT ZKIND,COUNT(*) FROM ZGENERICALBUM GROUP BY ZKIND ORDER BY ZKIND;"
#      ZKIND=1506 should still be 0 (or trivially small, e.g. one row for the
#      open-time housekeeping). If Photos has recreated thousands, abort the
#      plan — the procedure is incompatible with Photos's auto-repair logic
#      and we need a different approach.

# 6. If test-rebuild looks good, run on prod-rebuild:
./reports/strip_import_sessions.sh --commit

# 7. Open prod-rebuild in Photos.app. Same verification.

# 8. Only after that: enable iCloud Photos on Mac for this library and let it
#    do the cold upload to a fresh zone.
```

## Open question (must be answered on test-rebuild first)

Does Photos.app, on library open, walk `ZASSET` and recreate ImportSession rows for assets with NULL `ZIMPORTSESSION` to "restore the invariant"? Most likely no — that field is nullable and PhotoKit-imported assets normally have it NULL — but Photos has surprised us before. The test-rebuild verification step exists specifically to answer this empirically before touching prod-rebuild.

If Photos *does* recreate them, the only paths left are:

1. Change the import method so AppleScript isn't in the path (PhotoKit `PHAssetCreationRequest` directly — would require a new tool; osxphotos and photoscript both go through AppleScript today).
2. Strip and immediately re-enable iCloud upload before Photos finishes its housekeeping pass.

But neither is needed if the empirical check on test-rebuild shows the stripped state survives a Photos open.

## Files

- `reports/strip_import_sessions.sh` — the script (defensive, dry-run default).
- `reports/strip_import_sessions.md` — this doc.
- `logs/strip_import_sessions_<ts>.log` — per-run log, written by the script.
- `<library>/database.backup_pre_strip_<ts>/` — per-run database/ backup, also written by the script.
