#!/usr/bin/env python3
"""delete_year_month.py — bulk-delete all photos for a given year/month.

Uses PhotoKit (PyObjC) for deletion. AppleScript on macOS 26 cannot delete
media items ("Only albums and folders can be deleted" per Photos.app sdef),
so the prior osascript-based approach silently failed.

PhotoKit deletion shows ONE system confirmation dialog per batch. Items go
to Recently Deleted. User empties Recently Deleted manually.

Usage:
    python3 delete_year_month.py YEAR MONTH
    python3 delete_year_month.py 2016 2

Requires: Photos.app open on the target library (so PHPhotoLibrary sees it),
and Photos library access granted to the python interpreter (one-time prompt
on first run).
"""
import datetime
import subprocess
import sys
import time
import threading

LIBRARY = "/Volumes/Photos/new-ssd-library.photoslibrary"


def log(msg):
    print(f"[{datetime.datetime.now():%H:%M:%S}] {msg}", flush=True)


def request_auth():
    """Request read/write Photos library access. Blocks until user responds."""
    import Photos
    status = Photos.PHPhotoLibrary.authorizationStatusForAccessLevel_(2)  # readWrite
    if status == 3:
        log("Photos access already authorized.")
        return True
    if status in (1, 2):
        log(f"Photos access denied/restricted (status={status}). "
            "Grant via System Settings → Privacy → Photos.")
        return False

    log("Requesting Photos read/write access (system dialog will appear)...")
    done = threading.Event()
    result = {"status": None}

    def handler(s):
        result["status"] = s
        done.set()

    Photos.PHPhotoLibrary.requestAuthorizationForAccessLevel_handler_(2, handler)
    if not done.wait(timeout=120):
        log("Timed out waiting for auth dialog.")
        return False
    log(f"Auth result: {result['status']} (3=authorized).")
    return result["status"] == 3


def main():
    if len(sys.argv) != 3:
        print(f"usage: {sys.argv[0]} YEAR MONTH", file=sys.stderr)
        return 2
    year = int(sys.argv[1])
    month = int(sys.argv[2])

    log(f"Querying osxphotos for {year}/{month:02d} UUIDs...")
    import osxphotos
    db = osxphotos.PhotosDB(LIBRARY)
    target_uuids = [
        p.uuid for p in db.photos()
        if p.date and p.date.year == year and p.date.month == month
    ]
    log(f"Found {len(target_uuids)} photos in {year}/{month:02d}")
    if not target_uuids:
        log("Nothing to delete")
        return 0

    log(f"Ensuring Photos.app is open on {LIBRARY}...")
    subprocess.run(["open", "-a", "Photos", LIBRARY], check=True)
    time.sleep(5)

    if not request_auth():
        return 3

    import Photos, Foundation
    lib = Photos.PHPhotoLibrary.sharedPhotoLibrary()
    lib_url = lib.photoLibraryURL()
    log(f"PhotoKit sees library: {lib_url}")
    if LIBRARY not in str(lib_url):
        log(f"WARNING: PhotoKit library URL does not match {LIBRARY}. Aborting.")
        return 4

    # Build local-identifier list (PhotoKit's localIdentifier == "<UUID>/L0/001").
    local_ids = Foundation.NSArray.arrayWithArray_(
        [f"{u}/L0/001" for u in target_uuids]
    )
    log(f"Fetching {len(target_uuids)} PHAssets by localIdentifier...")
    fetch_opts = Photos.PHFetchOptions.alloc().init()
    fetch_result = Photos.PHAsset.fetchAssetsWithLocalIdentifiers_options_(
        local_ids, fetch_opts
    )
    fetched = fetch_result.count()
    log(f"Fetched {fetched} of {len(target_uuids)} requested.")
    if fetched == 0:
        log("Nothing fetchable; aborting.")
        return 5

    log("Performing batch delete (system confirmation dialog will appear)...")

    done = threading.Event()
    result = {"ok": False, "err": None}

    def changes():
        Photos.PHAssetChangeRequest.deleteAssets_(fetch_result)

    def completion(success, error):
        result["ok"] = bool(success)
        result["err"] = error
        done.set()

    lib.performChanges_completionHandler_(changes, completion)
    if not done.wait(timeout=600):
        log("Timed out waiting for delete completion.")
        return 6

    if not result["ok"]:
        log(f"Delete failed: {result['err']}")
        return 7

    log(f"Delete batch reported success.")

    log("Re-querying PhotosDB to confirm target month is empty...")
    db2 = osxphotos.PhotosDB(LIBRARY)
    remaining = sum(
        1 for p in db2.photos()
        if p.date and p.date.year == year and p.date.month == month
    )
    log(f"{year}/{month:02d} remaining (excluding Recently Deleted): {remaining}")
    log("Empty Recently Deleted manually in Photos.app when convenient.")
    return 0 if remaining == 0 else 8


if __name__ == "__main__":
    sys.exit(main())
