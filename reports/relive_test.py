#!/usr/bin/env python3
"""relive_test.py — single-photo proof of the Live-Photo recovery strategy.

Root cause (2026-05-30): bulk_import.py imported only g[0] (the still) of each
group, silently dropping every Live Photo's paired .mov. Result: 538 Live
Photos in the rebuilt library vs ~18,440 in the extraction.

This harness proves the recovery path on ONE photo before any mass remediation:
  find     -> locate broken Live-Photo stills (in library, not live, but the
              still has a paired .mov on disk) and verify content identifiers
  stage    -> add ONE chosen asset (by uuid) to album "Relive_Test" so the user
              can delete it manually (macOS forbids scripted media-item delete)
  reimport -> import the (still + mov) pair together via the PATCHED path and
              report the new asset's uuid
  verify   -> confirm a given uuid (or the newest asset) is now a Live Photo

Usage:
  python3 relive_test.py find [--limit N]
  python3 relive_test.py stage  UUID
  python3 relive_test.py reimport STILL_PATH MOV_PATH
  python3 relive_test.py verify [UUID]
"""
import csv
import glob
import os
import pathlib
import subprocess
import sys

LIBRARY = "/Volumes/Photos/new-ssd-library.photoslibrary"
LOG_DIR = pathlib.Path("/Volumes/FS001/pythonscripts/photorecovery/logs")
# Most complete export run (regular + shared + syndicated).
REPORT_GLOB = str(LOG_DIR / "export_report_20260421_084103_*.csv")
STILL_EXTS = (".heic", ".jpg", ".jpeg", ".png", ".tiff", ".tif")
UUID_SUFFIX = "/L0/001"
ALBUM = "Relive_Test"


def log(msg):
    print(msg, flush=True)


def build_live_pairs():
    """From export reports, return {still_basename_lower: (still_path, mov_path)}
    keeping ONLY basenames that map to exactly one pair (globally unique), so a
    test candidate is unambiguous."""
    stills_by_dir = {}
    movs = []
    seen = set()
    for fn in glob.glob(REPORT_GLOB):
        with open(fn, newline="") as fh:
            for row in csv.DictReader(fh):
                p = row.get("filename", "")
                if not p:
                    continue
                path = pathlib.Path(p)
                key = str(path).lower()
                if key in seen:
                    continue
                seen.add(key)
                ext = path.suffix.lower()
                if ext in STILL_EXTS:
                    stills_by_dir.setdefault(str(path.parent).lower(), {})[
                        path.stem.lower()
                    ] = path
                elif ext == ".mov":
                    movs.append(path)

    pairs_by_name = {}
    ambiguous = set()
    for m in movs:
        sib = stills_by_dir.get(str(m.parent).lower(), {}).get(m.stem.lower())
        if not sib:
            continue
        name = sib.name.lower()
        if name in pairs_by_name and pairs_by_name[name][0] != sib:
            ambiguous.add(name)
        pairs_by_name[name] = (sib, m)
    for name in ambiguous:
        pairs_by_name.pop(name, None)
    return pairs_by_name


def content_id(path):
    """Return the Apple content identifier exiftool reads, or '' if none."""
    try:
        r = subprocess.run(
            ["exiftool", "-s3", "-ContentIdentifier", str(path)],
            capture_output=True, text=True, timeout=60,
        )
        return r.stdout.strip()
    except Exception:
        return "?"


def osa(script, timeout=900):
    r = subprocess.run(["osascript", "-e", script],
                       capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f"osascript failed: {r.stderr.strip()[:500]}")
    return r.stdout.strip()


def cmd_find(limit):
    import osxphotos
    pairs = build_live_pairs()
    log(f"Unique live-pair stills in extraction: {len(pairs)}")
    log(f"Loading library {LIBRARY} ...")
    db = osxphotos.PhotosDB(LIBRARY)
    candidates = []
    for p in db.photos():
        if p.live_photo or p.ismovie:
            continue
        name = (p.original_filename or "").lower()
        if name not in pairs:
            continue
        still, mov = pairs[name]
        if not (still.exists() and mov.exists()):
            continue
        candidates.append((p, still, mov))
        if len(candidates) >= limit:
            break
    log(f"\nFound {len(candidates)} broken-Live-Photo candidates "
        f"(library still, not live, pair on disk):\n")
    for p, still, mov in candidates:
        cid_s = content_id(still)
        cid_m = content_id(mov)
        match = "MATCH" if (cid_s and cid_s == cid_m) else "MISMATCH/none"
        log(f"  uuid={p.uuid}  {p.original_filename}  date={p.date:%Y-%m-%d}")
        log(f"    still: {still}")
        log(f"    mov  : {mov}")
        log(f"    content-id still={cid_s or '(none)'}  mov={cid_m or '(none)'}  -> {match}")
        log("")


def cmd_stage(uuid):
    subprocess.run(["open", "-a", "Photos", LIBRARY], check=True)
    import time
    time.sleep(5)
    script = f'''
with timeout of 900 seconds
  tell application "Photos"
    try
      delete (every album whose name is "{ALBUM}")
    end try
    set a to make new album named "{ALBUM}"
    set toAdd to {{}}
    try
      copy (media item id "{uuid}{UUID_SUFFIX}") to end of toAdd
    end try
    if (count of toAdd) > 0 then add toAdd to a
    return (count of toAdd) as text
  end tell
end timeout
'''
    n = osa(script)
    log(f"Added {n} asset(s) to album '{ALBUM}'.")
    log("Now in Photos.app:")
    log(f"  1. Sidebar -> My Albums -> '{ALBUM}'")
    log("  2. Select the photo, Cmd-Delete, confirm")
    log("  3. Sidebar -> Recently Deleted -> select it -> Delete (empty it)")
    log("  4. Then run: relive_test.py reimport STILL_PATH MOV_PATH")


def cmd_reimport(still_path, mov_path):
    still = pathlib.Path(still_path)
    mov = pathlib.Path(mov_path)
    if not still.exists() or not mov.exists():
        log(f"ERROR: still.exists={still.exists()} mov.exists={mov.exists()}")
        return 2
    from photoscript import PhotosLibrary
    from photoscript.script_loader import configure_run_script
    configure_run_script(retry_enabled=False)
    log(f"Importing PAIR together: {still.name} + {mov.name}")
    photos = PhotosLibrary().import_photos([still, mov], skip_duplicate_check=False)
    log(f"import_photos returned {len(photos)} asset(s):")
    for ph in photos:
        log(f"  uuid={ph.uuid}  filename={ph.filename}")
    if photos:
        log(f"\nVerify with: relive_test.py verify {photos[0].uuid}")


def cmd_verify(uuid):
    import osxphotos
    db = osxphotos.PhotosDB(LIBRARY)
    matches = [p for p in db.photos() if (not uuid) or p.uuid == uuid]
    if uuid:
        for p in matches:
            log(f"uuid={p.uuid}  {p.original_filename}")
            log(f"  live_photo = {p.live_photo}")
            log(f"  ismovie    = {p.ismovie}")
            log(f"  path       = {p.path}")
            log(f"  path_live  = {getattr(p, 'path_live_photo', None)}")
        if not matches:
            log(f"No asset with uuid {uuid} (deleted? not re-imported yet?)")
    else:
        log(f"Total live photos in library now: "
            f"{sum(1 for p in db.photos() if p.live_photo)}")


def main(argv):
    if len(argv) < 2:
        log(__doc__)
        return 2
    cmd = argv[1]
    if cmd == "find":
        limit = 10
        if "--limit" in argv:
            limit = int(argv[argv.index("--limit") + 1])
        cmd_find(limit)
    elif cmd == "stage":
        cmd_stage(argv[2])
    elif cmd == "reimport":
        return cmd_reimport(argv[2], argv[3]) or 0
    elif cmd == "verify":
        cmd_verify(argv[2] if len(argv) > 2 else "")
    else:
        log(f"unknown command: {cmd}")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
