#!/usr/bin/env python3
"""build_purge_album.py — collect all photos for YEAR/MONTH into a named
regular album so the user can manually select-all + delete inside Photos.app.

macOS 26's Photos.app forbids `delete` on media items via AppleScript, and
PyObjC/PhotoKit deletion is blocked because Python's framework lacks the
NSPhotoLibraryUsageDescription Info.plist key. The album-then-manual-delete
path sidesteps both: AppleScript CAN create regular albums and add media
items, and the user can ⌘A + ⌘⌫ inside the album to delete in one shot.

Usage: python3 build_purge_album.py YEAR MONTH
"""
import datetime
import subprocess
import sys
import time

LIBRARY = "/Volumes/Photos/new-ssd-library.photoslibrary"
UUID_SUFFIX = "/L0/001"
BATCH_SIZE = 100


def log(msg):
    print(f"[{datetime.datetime.now():%H:%M:%S}] {msg}", flush=True)


def osa(script, timeout=600):
    r = subprocess.run(["osascript", "-e", script],
                       capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f"osascript failed: {r.stderr.strip()[:500]}")
    return r.stdout.strip()


def ensure_album(name):
    script = f'''
with timeout of 900 seconds
  tell application "Photos"
    try
      delete (every album whose name is "{name}")
    end try
    set a to make new album named "{name}"
    return name of a
  end tell
end timeout
'''
    return osa(script)


def add_batch(album_name, uuids):
    uuid_list = "{" + ", ".join(f'"{u}{UUID_SUFFIX}"' for u in uuids) + "}"
    script = f'''
with timeout of 900 seconds
  tell application "Photos"
    set a to album "{album_name}"
    set uuidList to {uuid_list}
    set toAdd to {{}}
    repeat with u in uuidList
      try
        copy (media item id u) to end of toAdd
      end try
    end repeat
    if (count of toAdd) > 0 then
      add toAdd to a
    end if
    return (count of toAdd) as text
  end tell
end timeout
'''
    return int(osa(script, timeout=900))


def main():
    if len(sys.argv) != 3:
        print(f"usage: {sys.argv[0]} YEAR MONTH", file=sys.stderr)
        return 2
    year = int(sys.argv[1])
    month = int(sys.argv[2])
    album_name = f"Purge_{year}_{month:02d}"

    log(f"Querying osxphotos for {year}/{month:02d} UUIDs...")
    import osxphotos
    db = osxphotos.PhotosDB(LIBRARY)
    target = [
        p.uuid for p in db.photos()
        if p.date and p.date.year == year and p.date.month == month
    ]
    log(f"Found {len(target)} photos in {year}/{month:02d}")
    if not target:
        log("Nothing to add")
        return 0

    log(f"Ensuring Photos.app is open on {LIBRARY}...")
    subprocess.run(["open", "-a", "Photos", LIBRARY], check=True)
    time.sleep(5)

    log(f"Creating album '{album_name}' (deleting any prior copy)...")
    created = ensure_album(album_name)
    log(f"  album created: {created}")

    total_added = 0
    for i in range(0, len(target), BATCH_SIZE):
        batch = target[i:i + BATCH_SIZE]
        t0 = time.monotonic()
        n = add_batch(album_name, batch)
        elapsed = time.monotonic() - t0
        total_added += n
        log(f"  batch {i // BATCH_SIZE + 1}: added {n} of {len(batch)} "
            f"in {elapsed:.1f}s (running total: {total_added}/{len(target)})")

    log("")
    log(f"DONE. Album '{album_name}' contains {total_added} of {len(target)} photos.")
    log("Next step (manual, in Photos.app):")
    log(f"  1. Sidebar → My Albums → '{album_name}'")
    log(f"  2. ⌘A to select all, then ⌘⌫ to delete")
    log(f"  3. Confirm deletion in dialog (moves to Recently Deleted)")
    log(f"  4. Sidebar → Recently Deleted → ⌘A → Delete All")
    log(f"  5. Optional: delete the now-empty '{album_name}' album")
    return 0


if __name__ == "__main__":
    sys.exit(main())
