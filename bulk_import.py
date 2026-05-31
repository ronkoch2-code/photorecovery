#!/usr/bin/env python3
"""bulk_import.py — replace osxphotos's per-group import call with a single
bulk PhotosLibrary().import_photos() per chunk, then apply XMP sidecar
metadata photo-by-photo afterwards.

Each PhotosLibrary().import_photos() call creates exactly one ZGENERICALBUM
ZKIND=1506 row (an ImportSession). osxphotos calls import once per related-
files group → ~one session per asset. With month-chunked invocations, this
script produces ~one session per month — well under the iOS bootstrap
60s-iteration budget.

Usage:
    python3 bulk_import.py CHUNK_DIR LIBRARY_PATH REPORT_CSV_PATH

Exit codes:
    0  all imports + metadata succeeded
    1  partial or full failure
    2  argument or environment error
"""

import csv
import datetime
import pathlib
import sys
import traceback

from photoscript import PhotosLibrary
from photoscript.script_loader import configure_run_script

# Disable photoscript's killall+retry path. On AppleScript timeout, photoscript
# defaults to `killall Photos` then re-running the script — destructive when
# Photos is mid-import (caused the 2026-05-04 cascade on 2016/Jan/Feb/Jul where
# Photos was killed during post-import metadata write, leaving photos in the
# library without sidecar metadata applied). With retry disabled, a real
# AppleScript timeout fails loudly without corrupting Photos state. Combined
# with the bumped 5400s timeout in photoscript.applescript, real failures are
# now rare and recoverable cleanly via the rebuild.sh per-chunk retry.
configure_run_script(retry_enabled=False)

from osxphotos.cli.import_cli import set_photo_metadata_from_metadata
from osxphotos.image_file_utils import burst_uuid_from_path
from osxphotos.cli.import_grouper import group_files_for_import
from osxphotos.metadata_reader import metadata_from_sidecar


GLOB_EXTS = {
    ".jpg", ".jpeg", ".heic", ".png",
    ".tiff", ".tif", ".mov", ".mp4",
}


def echo(msg: str) -> None:
    print(f"{datetime.datetime.now().isoformat()} -- {msg}", flush=True)


def find_files(chunk_dir: pathlib.Path) -> list[pathlib.Path]:
    """Return image/video files under chunk_dir (case-insensitive ext match,
    .xmp sidecars excluded)."""
    out: list[pathlib.Path] = []
    for p in chunk_dir.rglob("*"):
        if not p.is_file():
            continue
        if p.suffix.lower() in GLOB_EXTS:
            out.append(p)
    return sorted(out)


def edited_stem_func(p: pathlib.Path) -> str:
    return p.stem.lower() + "_edited"


def group_by_parent(
    files: list[pathlib.Path],
) -> list[tuple[pathlib.Path, ...]]:
    """Group files by parent dir, then run osxphotos's per-parent grouper to
    keep live-photo / edited / burst sets associated."""
    by_parent: dict[pathlib.Path, list[pathlib.Path]] = {}
    for f in files:
        by_parent.setdefault(f.parent, []).append(f)

    all_groups: list[tuple[pathlib.Path, ...]] = []
    for parent in sorted(by_parent):
        groups = group_files_for_import(
            by_parent[parent],
            edited_stem_func=edited_stem_func,
            burst_uuid_func=burst_uuid_from_path,
        )
        all_groups.extend(groups)
    return all_groups


def find_sidecar(filepath: pathlib.Path) -> pathlib.Path | None:
    sc = filepath.with_suffix(filepath.suffix + ".xmp")
    return sc if sc.exists() else None


def main(argv: list[str]) -> int:
    if len(argv) != 4:
        print(
            "Usage: bulk_import.py CHUNK_DIR LIBRARY_PATH REPORT_CSV_PATH",
            file=sys.stderr,
        )
        return 2
    chunk_dir = pathlib.Path(argv[1]).resolve()
    library_path = argv[2]
    report_csv = pathlib.Path(argv[3])

    if not chunk_dir.is_dir():
        echo(f"ERROR: chunk_dir not found: {chunk_dir}")
        return 2

    echo(f"Bulk import starting for {chunk_dir}")
    files = find_files(chunk_dir)
    echo(f"Found {len(files)} files")
    if not files:
        echo("No files to import — exiting clean")
        return 0

    groups = group_by_parent(files)
    primaries = [g[0] for g in groups]
    echo(f"Grouped into {len(groups)} import groups")

    # Build the actual import list: each primary PLUS its paired Live-Photo
    # video (a same-stem .mov/.mp4 sibling in the group). Earlier versions
    # imported `primaries` only — i.e. just g[0], the still — which silently
    # dropped the .mov for every Live Photo and reduced ~18,400 Live Photos
    # to flat stills (root-caused 2026-05-30: only 538 Live Photos survived).
    # osxphotos's own `import` hands the WHOLE group to import_photos so
    # Photos.app re-pairs still+video into a Live Photo via the content
    # identifier embedded in both files; we now do the same. Flattening every
    # group's files into the SINGLE per-chunk import_photos call preserves the
    # one-ImportSession-per-chunk property (pairing is driven by the embedded
    # content id, not by which import batch a file lands in).
    #
    # Scope: we add only same-stem live-photo videos. Edited/burst members are
    # still left to g[0] handling — those are a separate concern, not this fix.
    import_list: list[pathlib.Path] = []
    live_video_count = 0
    for g in groups:
        primary = g[0]
        import_list.append(primary)
        for f in g[1:]:
            if (
                f.suffix.lower() in (".mov", ".mp4")
                and f.stem.lower() == primary.stem.lower()
            ):
                import_list.append(f)
                live_video_count += 1
    echo(
        f"Import list: {len(primaries)} primaries + {live_video_count} "
        f"live-photo videos = {len(import_list)} files"
    )

    # ONE bulk call → ONE ImportSession.
    # skip_duplicate_check=False so Photos.app's fingerprint dedup runs.
    # Without this, retried chunks duplicate previously-imported photos
    # (cascade observed 2026-05-04 on 2016/February). With it, dups are
    # silently skipped (AppleScript path; no UI dialog) — primaries that
    # already exist in the library by fingerprint return as `None` in the
    # photos list, which we now treat as success rather than failure.
    echo(f"Calling PhotosLibrary().import_photos with {len(import_list)} files (dup-check on)...")
    try:
        photos = PhotosLibrary().import_photos(
            import_list, skip_duplicate_check=False
        )
    except Exception as e:
        echo(f"ERROR: import_photos raised: {e!r}")
        traceback.print_exc()
        return 1
    echo(f"Photos.app returned {len(photos)} imported items")

    # Map returned Photos back to primaries by filename. Index-based mapping is
    # no longer valid: a Live Photo pair (still+video) imports as ONE asset, so
    # the returned-photo count is < the import-list length, and dup-skips punch
    # further holes. Photos.app preserves the imported still's filename on the
    # asset, so primary.name -> Photo is a stable key. Within a month chunk the
    # on-disk basenames are unique (osxphotos export de-collides), so the map is
    # 1:1; a missing key means that primary was dup-skipped (handled below).
    photo_by_name: dict[str, object] = {}
    for ph in photos:
        try:
            key = ph.filename.lower()
        except Exception:
            continue
        photo_by_name.setdefault(key, ph)

    if len(photos) != len(primaries):
        echo(
            f"NOTE: imported items ({len(photos)}) != primary count "
            f"({len(primaries)}) — difference is paired live videos, "
            f"dup-skips, or grouper-orphans. Pairing primaries to photos by filename."
        )

    report_csv.parent.mkdir(parents=True, exist_ok=True)
    rc = 0
    sidecars_applied = 0
    sidecars_missing = 0
    sidecar_errors = 0
    with open(report_csv, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["filepath", "uuid", "imported", "sidecar_applied", "error"])

        for filepath in primaries:
            photo = photo_by_name.get(filepath.name.lower())
            uuid = photo.uuid if photo else ""
            imported = "1" if photo else "0"
            sidecar_applied = "0"
            err = ""

            if photo is None:
                # With skip_duplicate_check=False this is normally a dup-skip
                # (the photo already exists in the library by fingerprint).
                # Don't set rc=1 — that would re-trigger retries which then
                # duplicate-cascade once we already have the photo.
                err = "no Photo returned (dup-skipped or grouper-orphaned)"
            else:
                sidecar = find_sidecar(filepath)
                if sidecar is None:
                    err = "no sidecar"
                    sidecars_missing += 1
                else:
                    try:
                        metadata = metadata_from_sidecar(sidecar, None)
                        set_photo_metadata_from_metadata(
                            photo,
                            filepath,
                            metadata,
                            merge_keywords=False,
                            ignore_date=False,
                            verbose=lambda *a, **k: None,
                            dry_run=False,
                            library=library_path,
                            set_timezone=True,
                        )
                        sidecar_applied = "1"
                        sidecars_applied += 1
                    except Exception as e:
                        err = f"sidecar error: {e!r}"
                        sidecar_errors += 1
                        rc = 1

            w.writerow([str(filepath), uuid, imported, sidecar_applied, err])

    echo(
        f"Sidecars: applied={sidecars_applied} missing={sidecars_missing} "
        f"errors={sidecar_errors}"
    )
    echo(f"Done. exit={rc}")
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv))
