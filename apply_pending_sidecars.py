#!/usr/bin/env python3
"""apply_pending_sidecars.py — finish a chunk's sidecar pass after a crash.

When bulk_import.py crashes mid-sidecar-reconciliation (e.g., SMB rug-pull
on the source mount), the photos themselves are already in the Photos
library but their XMP metadata never got applied. Re-running rebuild.sh
doesn't help: dup-check now skips those photos, so the new sidecar pass
has nothing to apply to.

This script:
1. Reproduces the deterministic primary list from bulk_import.py
2. Reads the existing per-chunk CSV to find primaries whose sidecar
   was successfully applied (sidecar_applied=1)
3. The remainder is the unfinished tail
4. Looks each unfinished primary up in the Photos library by
   original_filename, filtered to photos imported on IMPORT_DATE,
   optionally further filtered by EXIF year/month
5. Applies the XMP sidecar with set_photo_metadata_from_metadata
6. Writes a continuation CSV alongside the original

Usage:
    python3 apply_pending_sidecars.py CHUNK_DIR LIBRARY EXISTING_CSV \
        IMPORT_DATE [EXIF_YEAR EXIF_MONTH]

    IMPORT_DATE  YYYY-MM-DD — date_added filter for library lookup
    EXIF_YEAR    optional — also filter on photo.date.year
    EXIF_MONTH   optional — also filter on photo.date.month (1-12)

Photos.app must be running for photoscript to apply metadata.
"""
import csv
import datetime
import pathlib
import sys
import traceback
from collections import defaultdict

from photoscript import Photo as PSPhoto
from photoscript.script_loader import configure_run_script

configure_run_script(retry_enabled=False)

import osxphotos
from osxphotos.cli.import_cli import set_photo_metadata_from_metadata
from osxphotos.cli.import_grouper import group_files_for_import
from osxphotos.image_file_utils import burst_uuid_from_path
from osxphotos.metadata_reader import metadata_from_sidecar


GLOB_EXTS = {".jpg", ".jpeg", ".heic", ".png", ".tiff", ".tif", ".mov", ".mp4"}


def echo(msg):
    print(f"{datetime.datetime.now().isoformat()} -- {msg}", flush=True)


def find_files(chunk_dir):
    out = []
    for p in chunk_dir.rglob("*"):
        if p.is_file() and p.suffix.lower() in GLOB_EXTS:
            out.append(p)
    return sorted(out)


def edited_stem_func(p):
    return p.stem.lower() + "_edited"


def group_by_parent(files):
    by_parent = {}
    for f in files:
        by_parent.setdefault(f.parent, []).append(f)
    all_groups = []
    for parent in sorted(by_parent):
        all_groups.extend(
            group_files_for_import(
                by_parent[parent],
                edited_stem_func=edited_stem_func,
                burst_uuid_func=burst_uuid_from_path,
            )
        )
    return all_groups


def find_sidecar(filepath):
    sc = filepath.with_suffix(filepath.suffix + ".xmp")
    return sc if sc.exists() else None


def main(argv):
    if len(argv) not in (5, 7):
        print(__doc__, file=sys.stderr)
        return 2
    chunk_dir = pathlib.Path(argv[1]).resolve()
    library = argv[2]
    existing_csv = pathlib.Path(argv[3])
    import_date = datetime.date.fromisoformat(argv[4])
    exif_year = int(argv[5]) if len(argv) == 7 else None
    exif_month = int(argv[6]) if len(argv) == 7 else None

    if not chunk_dir.is_dir():
        echo(f"ERROR: chunk_dir not found: {chunk_dir}")
        return 2
    if not existing_csv.is_file():
        echo(f"ERROR: existing_csv not found: {existing_csv}")
        return 2

    echo(f"Reconstructing primary list for {chunk_dir}")
    files = find_files(chunk_dir)
    groups = group_by_parent(files)
    primaries = [g[0] for g in groups]
    echo(f"  {len(files)} files -> {len(primaries)} primaries")

    echo(f"Reading existing CSV: {existing_csv}")
    done_paths = set()
    with open(existing_csv) as fh:
        r = csv.reader(fh)
        next(r, None)
        for row in r:
            if len(row) >= 5 and row[3] == "1":
                done_paths.add(row[0])
    echo(f"  sidecar_applied=1 rows: {len(done_paths)}")

    unfinished = [p for p in primaries if str(p) not in done_paths]
    echo(f"Unfinished primaries: {len(unfinished)}")
    if not unfinished:
        echo("Nothing to do.")
        return 0
    echo(f"  first unfinished: {unfinished[0].name}")
    echo(f"  last unfinished:  {unfinished[-1].name}")

    target_filenames = {p.name for p in unfinished}

    echo(f"Opening Photos library: {library}")
    db = osxphotos.PhotosDB(library)
    echo(
        f"Indexing library photos by filename "
        f"(date_added={import_date}"
        + (f", exif {exif_year}-{exif_month:02d}" if exif_year else "")
        + ")..."
    )
    fname_to_photos = defaultdict(list)
    scanned = 0
    for photo in db.photos():
        scanned += 1
        if photo.original_filename not in target_filenames:
            continue
        if not photo.date_added or photo.date_added.date() != import_date:
            continue
        if exif_year is not None:
            if not photo.date:
                continue
            if photo.date.year != exif_year or photo.date.month != exif_month:
                continue
        fname_to_photos[photo.original_filename].append(photo)
    matched_total = sum(len(v) for v in fname_to_photos.values())
    echo(
        f"  scanned {scanned} photos, matched {matched_total} candidates "
        f"across {len(fname_to_photos)} distinct filenames"
    )

    continuation_csv = existing_csv.with_name(
        existing_csv.stem + "_continuation.csv"
    )
    echo(f"Writing continuation CSV: {continuation_csv}")

    applied = no_match = ambiguous = no_sidecar = errors = 0
    with open(continuation_csv, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["filepath", "uuid", "imported", "sidecar_applied", "error"])
        for primary in unfinished:
            candidates = fname_to_photos.get(primary.name, [])
            if not candidates:
                w.writerow([str(primary), "", "0", "0", "no library match"])
                no_match += 1
                continue
            if len(candidates) > 1:
                candidates.sort(
                    key=lambda p: p.date_added or datetime.datetime.min,
                    reverse=True,
                )
                ambiguous += 1
            pi = candidates[0]
            uuid = pi.uuid
            sidecar = find_sidecar(primary)
            if sidecar is None:
                w.writerow([str(primary), uuid, "1", "0", "no sidecar"])
                no_sidecar += 1
                continue
            try:
                metadata = metadata_from_sidecar(sidecar, None)
                ps_photo = PSPhoto(uuid=uuid)
                set_photo_metadata_from_metadata(
                    ps_photo,
                    primary,
                    metadata,
                    merge_keywords=False,
                    ignore_date=False,
                    verbose=lambda *a, **k: None,
                    dry_run=False,
                    library=library,
                    set_timezone=True,
                )
                w.writerow([str(primary), uuid, "1", "1", ""])
                applied += 1
            except Exception as e:
                w.writerow(
                    [str(primary), uuid, "1", "0", f"sidecar error: {e!r}"]
                )
                errors += 1

    echo(
        f"Summary: applied={applied} no_match={no_match} "
        f"no_sidecar={no_sidecar} ambiguous={ambiguous} errors={errors}"
    )
    rc = 0 if (errors == 0 and no_match == 0) else 1
    echo(f"Done. exit={rc}")
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv))
