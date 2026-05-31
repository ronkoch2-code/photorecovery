# photorecovery

Recovery project for a corrupted iCloud Photo Library. Uses [osxphotos](https://github.com/RhetTbull/osxphotos) to extract every asset from a local Photos library with full metadata (EXIF embedded + XMP sidecars) into a directory tree organized by date and album, so the originals can be rebuilt/re-imported independently of iCloud.

## Source & target

- **Source library**: `/Volumes/Photos/Photos Library.photoslibrary` (~51,233 assets: 50,612 photos + 621 videos)
- **Export target**: `/Volumes/FS001/Photos Backup/full_extraction`
- **Logs/reports**: `./logs/` (ignored by git)

## Scope

The extraction includes:

- Regular library photos/videos
- Shared iCloud albums (`--shared`)
- Syndicated photos from Messages / Shared With You (`--syndicated`)
- Both edited and original versions when a photo has been edited
- Photos still only in iCloud — downloaded on demand (`--download-missing`)

It excludes hidden and Recently Deleted items.

Because `osxphotos`'s `--shared` and `--syndicated` are *restrictive* selection filters (they exclude everything else), the script runs **three passes** into the same destination — regular, `--shared`, `--syndicated`. The export DB deduplicates across passes and `--update` keeps the operation additive and resumable.

## Metadata

- `--exiftool` writes EXIF/IPTC/XMP metadata directly into each exported file (requires `exiftool` on PATH; install with `brew install exiftool`).
- `--sidecar XMP` additionally writes `.xmp` sidecars alongside each file for tools that prefer sidecar-based metadata.
- `--touch-file` sets each exported file's mtime to the photo's creation date.
- `--report logs/export_report_<ts>.csv` captures a per-asset CSV record of what happened.

## Directory layout

```
{created.year}/{created.month}/{folder_album,_no_album}/{original_name}
```

Photos are grouped by year → month → album (falling back to `_no_album` when a photo is not in any album).

## Running

```bash
# Sanity-check on a small sample first:
./export.sh --limit 20

# Full run (many hours; 250+ GB likely):
./run_full.sh
```

### Daily incremental workflow

Once the initial full extraction completes, `./run_full.sh` is the daily driver: running it repeatedly is safe and fast. Every invocation is an incremental backup — the `--exportdb` at `~/photorecovery-export.db` tracks every asset exported, so subsequent runs only process new or changed photos added to the library since the last run. New iCloud syncs, newly saved Shared-With-You photos, and newly shared-album additions will show up on the next run with no manual intervention.

This stays in place until the final library rebuild — at which point this extraction is the source-of-truth for the `osxphotos import` step documented below.

### Restartability

A 50,000+ asset export against an SMB-mounted NAS and iCloud will be interrupted at some point — expect network hiccups, sleep events, and transient iCloud errors. The pipeline is designed to survive all of these:

- **`export.sh`** wraps `osxphotos` with `--update` + `--update-errors`, so every invocation is additive: already-exported files are skipped via the export DB (`.osxphotos_export.db` at the target root), and previously-errored files are retried. It's safe to Ctrl-C and re-run, or to launch the same script again with the same arguments.
- **`run_full.sh`** is the restart-safe wrapper. It calls `export.sh` inside `caffeinate -dims` (prevents sleep) and auto-retries on any non-zero exit up to `MAX_ATTEMPTS` (default 20) with `RETRY_SLEEP` seconds between attempts (default 30). Each attempt gets its own timestamped log in `logs/`.
- Both scripts run **three passes** (regular → `--shared` → `--syndicated`) so full-library scope is covered.

If the machine reboots mid-run, just re-launch `./run_full.sh` and it resumes.

## Re-import plan (once the export is complete)

The export is both a backup and the source for rebuilding the library. Re-import options:

### Via `osxphotos import` (recommended — restores albums + metadata)

```bash
osxphotos import "/Volumes/FS001/Photos Backup/full_extraction" \
  --walk --glob '*.{jpg,jpeg,heic,mov,mp4,png,tiff}' \
  --sidecar \
  --album "{filepath.parent.name}" \
  --split-folder "/" \
  --skip-dups --dup-check \
  --report logs/import_report.csv --verbose
```

`--sidecar` tells osxphotos to read each `.xmp` and apply its metadata to the newly-imported Photos.app asset. `--album "{filepath.parent.name}"` recreates albums from the export's directory structure.

### Via `./test_import.sh` (disposable test library — for visual inspection)

```bash
./test_import.sh              # whole extraction
./test_import.sh 2016         # just 2016/ subtree — good fast sanity check
./test_import.sh 2016/October # single month
```

Imports into `/Volumes/FS001/Photos Backup/test-rebuild/test-rebuild-photo-library.photoslibrary` — an isolated library that is NOT the system library and is NOT connected to iCloud. Launch Photos.app with ⌥-click → "Other Library..." → pick this one to inspect albums, dates, GPS, people. Safe to delete and redo.

Re-runs are idempotent (`--skip-dups --dup-check` against the target library).

### Via Photos.app directly (drag-and-drop)

Photos.app **does not read XMP sidecars** — it only reads metadata embedded in the image files. Because the export ran with `--exiftool`, everything important (capture date, GPS, title, description, keywords) is already baked into the files and will come through on import. Albums and folder structure will not — those only survive the `osxphotos import` path.

## Live Photo recovery (`reports/relive_recover.py`)

The bulk rebuild (`bulk_import.py`) originally imported only the *still* of each Live Photo and dropped the paired `.mov`, leaving the rebuilt library with 538 Live Photos instead of the expected ~18,000. `relive_recover.py` re-imports every recoverable `(still, .mov)` pair **together** so Photos.app re-fuses them into real Live Photos via the content identifier embedded in both files.

**Strategy — reimport-fresh + Photos dedup (no matching, no deletes):** each pair is re-imported with `skip_duplicate_check=True`; the new pair fuses into a proper Live Photo and the old broken still is left as a duplicate for Photos' built-in **Duplicate Detection** to merge afterward. Work is split into batches of 500 pairs (one `import_photos` call = one import session per batch).

```bash
python3 reports/relive_recover.py build-fresh-list      # one-time: build the worklist
caffeinate -dims python3 reports/relive_recover.py rollout   # restartable auto-chained run
```

`rollout` is **restartable** — committed batches are recorded in `logs/relive_rollout_state.txt`, so re-running resumes where it left off. Each batch writes a per-batch rollback manifest (`logs/relive_roll_b<NN>_uuids.csv`) listing exactly the assets it added.

### Daemon-wedge mitigation

After many rapid imports, the Photos daemon stack degrades and eventually **wedges** (`photolibraryd` enters uninterruptible state `U`; the library stops accepting imports). The main culprit is `photoanalysisd` running ML analysis on freshly-imported assets and bleeding into the next batch. Between every batch the runner therefore does a **full media-stack shutdown** — `Photos photolibraryd photoanalysisd mediaanalysisd cloudphotod` (`shutdown_photos_stack()`) — followed by a **60-second settle** so the analysis/indexing queues drain before the next batch starts. `cycle_photos()` then reopens the library and blocks on an AppleScript readiness probe before importing. With this in place a full 36-batch run completes with at most a brief self-clearing pause; a true wedge that survives is rare and is cleared by a reboot, after which `rollout` resumes cleanly.

> **Note:** the ~5% of pairs that fail to fuse are *intrinsic* — their still and `.mov` lack a matching content identifier, so Photos imports them as separate items. Re-importing does **not** fix these (verified by re-running a low-yield batch); they are recovered as still+video but not as Live Photos.
