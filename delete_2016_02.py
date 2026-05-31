#!/usr/bin/env python3
"""delete_2016_02.py — bulk-delete all 2016/02 photos from rebuild library.

Bypasses photoscript (its Photo() constructor does a per-UUID existence-check
AppleScript round-trip; 2,481 UUIDs = 30–60 min just to construct objects).
Instead constructs one AppleScript with the entire UUID list embedded and
deletes in batches via osascript.

Photos move to Recently Deleted; user empties Recently Deleted manually when
convenient. osxphotos PhotosDB queries exclude Recently Deleted by default,
so the next rebuild run sees a clean slate for 2016/02.
"""
import datetime
import subprocess
import sys
import time

LIBRARY = "/Volumes/Photos/new-ssd-library.photoslibrary"
UUID_SUFFIX = "/L0/001"
BATCH_SIZE = 500  # UUIDs per osascript invocation


def log(msg):
    print(f"[{datetime.datetime.now():%H:%M:%S}] {msg}", flush=True)


def delete_batch(uuids):
    """Delete a batch of media items by UUID via osascript. Returns deleted count."""
    # Build AppleScript with UUID list inline.
    uuid_list = "{" + ", ".join(f'"{u}{UUID_SUFFIX}"' for u in uuids) + "}"
    script = f'''
with timeout of 600 seconds
    tell application "Photos"
        set uuidList to {uuid_list}
        set toDelete to {{}}
        repeat with u in uuidList
            try
                copy (media item id u) to end of toDelete
            end try
        end repeat
        if (count of toDelete) > 0 then
            delete toDelete
        end if
        return (count of toDelete) as text
    end tell
end timeout
'''
    result = subprocess.run(
        ["osascript", "-e", script],
        capture_output=True, text=True, timeout=900,
    )
    if result.returncode != 0:
        log(f"  osascript stderr: {result.stderr.strip()}")
        return 0
    return int(result.stdout.strip() or 0)


def main():
    log("Querying osxphotos for 2016/02 UUIDs...")
    import osxphotos
    db = osxphotos.PhotosDB(LIBRARY)
    target_uuids = [
        p.uuid for p in db.photos()
        if p.date and p.date.year == 2016 and p.date.month == 2
    ]
    log(f"Found {len(target_uuids)} photos in 2016/02")
    if not target_uuids:
        log("Nothing to delete")
        return 0

    log(f"Launching Photos.app on {LIBRARY}...")
    subprocess.run(["open", "-a", "Photos", LIBRARY], check=True)
    log("Waiting 15s for Photos.app to settle...")
    time.sleep(15)

    total_deleted = 0
    for i in range(0, len(target_uuids), BATCH_SIZE):
        batch = target_uuids[i:i + BATCH_SIZE]
        log(f"Deleting batch {i // BATCH_SIZE + 1} "
            f"({i+1}-{i+len(batch)} of {len(target_uuids)})...")
        t0 = time.monotonic()
        n = delete_batch(batch)
        elapsed = time.monotonic() - t0
        total_deleted += n
        log(f"  -> {n} deleted in {elapsed:.1f}s "
            f"(running total: {total_deleted}/{len(target_uuids)})")

    log("Re-querying PhotosDB to confirm 2016/02 is empty...")
    db2 = osxphotos.PhotosDB(LIBRARY)
    remaining = sum(
        1 for p in db2.photos()
        if p.date and p.date.year == 2016 and p.date.month == 2
    )
    log(f"2016/02 remaining (excluding Recently Deleted): {remaining}")
    log(f"Deleted {total_deleted}/{len(target_uuids)} from main library.")
    log("Empty Recently Deleted manually in Photos.app when convenient.")
    return 0 if remaining == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
