#!/usr/bin/env python3
"""relive_recover.py — batch recovery of Live Photos dropped during the rebuild.

Background: bulk_import.py imported only the still of each Live Photo and dropped
the paired .mov, leaving 538 Live Photos instead of ~15k recoverable. This tool
deletes each broken still and re-imports the (still, mov) pair together so
Photos.app re-pairs it into a real Live Photo (proven on IMG_2049, 2026-05-30).

macOS forbids scripting media-item deletion, so each round has ONE manual step:
you ⌘A + ⌘⌫ a staged album and empty Recently Deleted. Re-imports are automated,
one PhotosLibrary().import_photos() call per batch = ONE ImportSession.

RESTARTABLE: all state lives in two files under logs/ (on the external volume),
both survive reboot / Ctrl-C:
  relive_worklist.csv   immutable master list, built once (batch, lib_uuid,
                        still_rel, mov_rel, exp_name, date)
  relive_progress.csv   append-only event log: ts, batch, lib_uuid, phase,
                        new_uuid, note   (phase in: staged|reimported|verified)
A batch's furthest-reached phase is derived from relive_progress.csv on every
run, so any command resumes exactly where it left off.

Workflow per batch N:
  python3 relive_recover.py status                 # see where you are
  python3 relive_recover.py stage N                # build album Relive_B<NN>
  # --- manual: in Photos, ⌘A+⌘⌫ album Relive_B<NN>, empty Recently Deleted ---
  python3 relive_recover.py reimport N             # confirms deletes, re-imports pairs
  python3 relive_recover.py verify N               # confirm they are Live now

One-time setup:
  python3 relive_recover.py build-list             # writes relive_worklist.csv

`next` prints the next actionable batch + the exact command to run.
"""
import csv
import datetime
import json
import os
import pathlib
import sqlite3
import subprocess
import sys
import time

EXPORT_DIR = pathlib.Path("/Volumes/FS001/Photos Backup/full_extraction")
LIBRARY = "/Volumes/Photos/new-ssd-library.photoslibrary"
EXPORT_DB = os.path.expanduser("~/photorecovery-export.db")
LOG_DIR = pathlib.Path("/Volumes/FS001/pythonscripts/photorecovery/logs")
WORKLIST = LOG_DIR / "relive_worklist.csv"
PROGRESS = LOG_DIR / "relive_progress.csv"
REVIEW = LOG_DIR / "relive_needs_review.csv"
BATCH_SIZE = 500
UUID_SUFFIX = "/L0/001"
STILL_EXTS = (".heic", ".jpg", ".jpeg", ".png", ".tiff", ".tif")


def log(msg):
    print(msg, flush=True)


def now():
    return datetime.datetime.now().isoformat(timespec="seconds")


# --------------------------------------------------------------------------- #
# progress log
# --------------------------------------------------------------------------- #
def record(batch, lib_uuid, phase, new_uuid="", note=""):
    new = not PROGRESS.exists()
    with open(PROGRESS, "a", newline="") as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(["ts", "batch", "lib_uuid", "phase", "new_uuid", "note"])
        w.writerow([now(), batch, lib_uuid, phase, new_uuid, note])


def load_progress():
    """Return dict: (batch, lib_uuid) -> set(phases) and batch -> set(phases)."""
    pair_phases = {}
    batch_phases = {}
    pair_new_uuid = {}
    if not PROGRESS.exists():
        return pair_phases, batch_phases, pair_new_uuid
    with open(PROGRESS, newline="") as fh:
        for row in csv.DictReader(fh):
            b = row["batch"]
            u = row["lib_uuid"]
            ph = row["phase"]
            pair_phases.setdefault((b, u), set()).add(ph)
            batch_phases.setdefault(b, set()).add(ph)
            if row.get("new_uuid"):
                pair_new_uuid[(b, u)] = row["new_uuid"]
    return pair_phases, batch_phases, pair_new_uuid


def load_worklist():
    if not WORKLIST.exists():
        return []
    with open(WORKLIST, newline="") as fh:
        return list(csv.DictReader(fh))


def batches_in(rows):
    return sorted({r["batch"] for r in rows}, key=lambda b: int(b))


# --------------------------------------------------------------------------- #
# osascript helpers
# --------------------------------------------------------------------------- #
def osa(script, timeout=1200):
    r = subprocess.run(["osascript", "-e", script],
                       capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f"osascript failed: {r.stderr.strip()[:500]}")
    return r.stdout.strip()


# --------------------------------------------------------------------------- #
# build-list
# --------------------------------------------------------------------------- #
def datekey(dtstr):
    """Normalize a date to 'YYYY-MM-DDTHH:MM:SS' for matching."""
    if not dtstr:
        return ""
    return str(dtstr)[:19]


def cmd_build_list(rebuild=False):
    if WORKLIST.exists() and not rebuild:
        log(f"{WORKLIST} already exists. Use build-list --rebuild to regenerate.")
        return 0
    con = sqlite3.connect(EXPORT_DB)

    log("Reading live-photo set from export DB photoinfo...")
    live = {}  # uuid -> {name, date}
    for uuid, blob in con.execute("SELECT uuid, photoinfo FROM photoinfo"):
        try:
            d = json.loads(blob)
        except Exception:
            continue
        if d.get("live_photo"):
            live[uuid] = {
                "name": d.get("original_filename") or "",
                "date": datekey(d.get("date")),
            }
    log(f"  {len(live)} source assets flagged live_photo=True")

    log("Joining export_data for exported still+mov paths...")
    files_by_uuid = {}  # uuid -> {'still':rel, 'mov':rel}
    for uuid, fp in con.execute("SELECT uuid, filepath FROM export_data"):
        if uuid not in live or not fp:
            continue
        ext = pathlib.Path(fp).suffix.lower()
        slot = files_by_uuid.setdefault(uuid, {})
        if ext in STILL_EXTS:
            slot["still"] = fp
        elif ext == ".mov":
            slot["mov"] = fp

    recoverable = {
        u: f for u, f in files_by_uuid.items()
        if f.get("still") and f.get("mov")
    }
    log(f"  {len(recoverable)} live photos have BOTH still and mov exported")

    log("Building import ledger (exported path -> library uuid) from "
        "logs/rebuild_import_*.csv ...")
    import glob
    ledger = {}  # abspath -> set(uuid)  (both 20-col osxphotos and 5-col bulk fmt)
    for fn in glob.glob(str(LOG_DIR / "rebuild_import_*.csv")):
        with open(fn, newline="") as fh:
            for row in csv.DictReader(fh):
                fp, u = row.get("filepath"), row.get("uuid")
                if fp and u:
                    ledger.setdefault(fp, set()).add(u)
    log(f"  ledger: {len(ledger)} unique exported paths")

    log(f"Loading rebuilt library {LIBRARY} (one-time, ~45s)...")
    import osxphotos
    db = osxphotos.PhotosDB(LIBRARY)
    by_uuid = {}                 # uuid -> (is_live, is_movie)
    name_idx = {}                # basename lower -> [(uuid,is_live,is_movie,day)]  (fallback)
    for p in db.photos():
        by_uuid[p.uuid] = (bool(p.live_photo), bool(p.ismovie))
        name_idx.setdefault((p.original_filename or "").lower(), []).append(
            (p.uuid, bool(p.live_photo), bool(p.ismovie),
             datekey(p.date.isoformat() if p.date else "")[:10]))

    matched, already_done, review = [], 0, []
    for uuid, f in recoverable.items():
        still_rel, mov_rel = f["still"], f["mov"]
        exp_name = pathlib.Path(still_rel).name
        date = live[uuid]["date"]
        abspath = str(EXPORT_DIR / still_rel)

        # PRIMARY: ledger maps this exact exported file to its library asset.
        # Keep only uuids that still exist in the CURRENT library (drops stale
        # uuids superseded by a later re-import of the same chunk).
        cur = [u for u in ledger.get(abspath, ()) if u in by_uuid]
        cur = [u for u in cur if not by_uuid[u][1]]   # drop movie assets

        chosen = None
        if len(cur) == 1:
            u = cur[0]
            if by_uuid[u][0]:           # already live -> done
                already_done += 1
                continue
            chosen = u
        elif len(cur) == 0:
            # FALLBACK: not in ledger (or all stale) -> unique-by-name match
            cands = [c for c in name_idx.get(exp_name.lower(), []) if not c[2]]
            nonlive = [c for c in cands if not c[1]]
            if not nonlive and cands:   # all matches already live
                already_done += 1
                continue
            same_day = [c for c in nonlive if c[3] == date[:10]]
            if len(nonlive) == 1 and len(cands) == 1:
                chosen = nonlive[0][0]
            elif len(same_day) == 1:
                chosen = same_day[0][0]

        if chosen:
            matched.append({
                "lib_uuid": chosen, "still_rel": still_rel,
                "mov_rel": mov_rel, "exp_name": exp_name, "date": date,
            })
        else:
            review.append({
                "src_uuid": uuid, "exp_name": exp_name, "date": date,
                "n_candidates": len(cur), "n_nonlive": "", "n_live": "",
                "still_rel": still_rel, "mov_rel": mov_rel,
            })

    # stable order, assign batches of BATCH_SIZE
    matched.sort(key=lambda m: (m["date"], m["exp_name"]))
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    with open(WORKLIST, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["batch", "lib_uuid", "still_rel", "mov_rel", "exp_name", "date"])
        for i, m in enumerate(matched):
            batch = i // BATCH_SIZE + 1
            w.writerow([batch, m["lib_uuid"], m["still_rel"], m["mov_rel"],
                        m["exp_name"], m["date"]])
    with open(REVIEW, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["src_uuid", "exp_name", "date",
                                           "n_candidates", "n_nonlive", "n_live",
                                           "still_rel", "mov_rel"])
        w.writeheader()
        w.writerows(review)

    nbatches = (len(matched) + BATCH_SIZE - 1) // BATCH_SIZE
    log("")
    log(f"WORKLIST written: {WORKLIST}")
    log(f"  recoverable & unambiguously matched : {len(matched)}  ({nbatches} batches of {BATCH_SIZE})")
    log(f"  already live (skip)                 : {already_done}")
    log(f"  needs review (ambiguous) -> {REVIEW.name}: {len(review)}")
    log("")
    log("Next: python3 relive_recover.py next")
    return 0


# --------------------------------------------------------------------------- #
# stage / reimport / verify
# --------------------------------------------------------------------------- #
def batch_rows(batch):
    return [r for r in load_worklist() if r["batch"] == str(batch)]


def cmd_stage(batch):
    rows = batch_rows(batch)
    if not rows:
        log(f"No worklist rows for batch {batch}.")
        return 2
    album = f"Relive_B{int(batch):02d}"
    subprocess.run(["open", "-a", "Photos", LIBRARY], check=True)
    time.sleep(5)
    uuids = [r["lib_uuid"] for r in rows]
    # rebuild album fresh, add in chunks of 100
    osa(f'''
with timeout of 1200 seconds
  tell application "Photos"
    try
      delete (every album whose name is "{album}")
    end try
    make new album named "{album}"
  end tell
end timeout''')
    added = 0
    for i in range(0, len(uuids), 100):
        chunk = uuids[i:i + 100]
        ulist = "{" + ", ".join(f'"{u}{UUID_SUFFIX}"' for u in chunk) + "}"
        n = osa(f'''
with timeout of 1200 seconds
  tell application "Photos"
    set a to album "{album}"
    set toAdd to {{}}
    repeat with u in {ulist}
      try
        copy (media item id u) to end of toAdd
      end try
    end repeat
    if (count of toAdd) > 0 then add toAdd to a
    return (count of toAdd) as text
  end tell
end timeout''')
        added += int(n)
    for r in rows:
        record(batch, r["lib_uuid"], "staged", note=album)
    log(f"Staged {added}/{len(uuids)} assets into album '{album}'.")
    log("MANUAL STEP in Photos.app:")
    log(f"  1. My Albums -> '{album}'  ->  ⌘A  ->  ⌘⌫  -> confirm")
    log("  2. Recently Deleted -> select all -> Delete (empty it)")
    log(f"  3. Then: python3 relive_recover.py reimport {batch}")
    return 0


def _library_uuid_set():
    import osxphotos
    db = osxphotos.PhotosDB(LIBRARY)
    return {p.uuid for p in db.photos()}


def cmd_reimport(batch, force=False):
    rows = batch_rows(batch)
    if not rows:
        log(f"No worklist rows for batch {batch}.")
        return 2
    pair_phases, _, _ = load_progress()

    # Safety: confirm the broken stills were actually deleted before re-import,
    # else dup-check would skip them and we'd never get the live pair.
    log("Confirming staged stills were deleted (loading library)...")
    present = _library_uuid_set()
    still_present = [r["lib_uuid"] for r in rows if r["lib_uuid"] in present]
    if still_present and not force:
        log(f"  ABORT: {len(still_present)} of {len(rows)} broken stills are STILL "
            f"in the library — delete album Relive_B{int(batch):02d} + empty "
            f"Recently Deleted first. (override with: reimport {batch} --force)")
        log(f"  e.g. still-present uuid: {still_present[0]}")
        return 1
    log(f"  OK: all {len(rows)} broken stills are gone from the library.")

    todo = [r for r in rows
            if "reimported" not in pair_phases.get((str(batch), r["lib_uuid"]), set())]
    log(f"Re-importing {len(todo)} pairs (of {len(rows)}; rest already done) "
        f"in ONE import_photos call...")

    import_list, owners, missing = [], [], []
    for r in todo:
        still = EXPORT_DIR / r["still_rel"]
        mov = EXPORT_DIR / r["mov_rel"]
        if not still.exists() or not mov.exists():
            missing.append(r["lib_uuid"])
            record(batch, r["lib_uuid"], "reimported", note="MISSING_FILE")
            continue
        import_list.extend([still, mov])
        owners.append((r, still.name.lower()))
    if not import_list:
        log("Nothing to import (all done or files missing).")
        return 0

    from photoscript import PhotosLibrary
    from photoscript.script_loader import configure_run_script
    configure_run_script(retry_enabled=False)
    log(f"  importing {len(import_list)} files -> ONE ImportSession...")
    photos = PhotosLibrary().import_photos(import_list, skip_duplicate_check=False)
    by_name = {}
    for ph in photos:
        try:
            by_name.setdefault(ph.filename.lower(), ph)
        except Exception:
            pass
    log(f"  import_photos returned {len(photos)} assets")

    done = 0
    for r, name in owners:
        ph = by_name.get(name)
        if ph:
            record(batch, r["lib_uuid"], "reimported", new_uuid=ph.uuid)
            done += 1
        else:
            record(batch, r["lib_uuid"], "reimported", note="NO_PHOTO_RETURNED")
    log(f"Batch {batch}: re-imported {done}, missing-file {len(missing)}.")
    log(f"Next: python3 relive_recover.py verify {batch}")
    return 0


def cmd_verify(batch):
    rows = batch_rows(batch)
    _, _, pair_new = load_progress()
    new_uuids = {r["lib_uuid"]: pair_new.get((str(batch), r["lib_uuid"]))
                 for r in rows}
    targets = {v for v in new_uuids.values() if v}
    if not targets:
        log(f"No re-imported uuids recorded for batch {batch}; run reimport first.")
        return 2
    import osxphotos
    db = osxphotos.PhotosDB(LIBRARY)
    live_map = {p.uuid: bool(p.live_photo) for p in db.photos()}
    live_ok = sum(1 for u in targets if live_map.get(u))
    not_live = [u for u in targets if u in live_map and not live_map[u]]
    missing = [u for u in targets if u not in live_map]
    for r in rows:
        nu = new_uuids[r["lib_uuid"]]
        if nu and live_map.get(nu):
            record(batch, r["lib_uuid"], "verified", new_uuid=nu)
    log(f"Batch {batch} verify: {live_ok}/{len(targets)} are Live Photos.")
    if not_live:
        log(f"  NOT live ({len(not_live)}): {not_live[:5]}{'...' if len(not_live)>5 else ''}")
    if missing:
        log(f"  missing from library ({len(missing)}): {missing[:5]}")
    return 0


def cmd_sample(batch):
    """Fresh reimport of a batch's (still,mov) pairs with dup-check OFF and NO
    delete. Creates new proper Live Photos; the old broken stills remain as
    duplicates for Photos' Duplicate Detection to catch. Used to evaluate the
    'reimport-all + dedup' strategy on 500 before committing. Does NOT use
    lib_uuid (that match is unreliable) — only the reliable export_data pairs."""
    rows = batch_rows(batch)
    if not rows:
        log(f"No worklist rows for batch {batch}.")
        return 2
    subprocess.run(["open", "-a", "Photos", LIBRARY], check=True)
    time.sleep(5)

    import_list, names, missing = [], [], 0
    for r in rows:
        still = EXPORT_DIR / r["still_rel"]
        mov = EXPORT_DIR / r["mov_rel"]
        if still.exists() and mov.exists():
            import_list.extend([still, mov])
            names.append(still.name)
        else:
            missing += 1
    log(f"Batch {batch}: {len(names)} pairs to reimport "
        f"({len(import_list)} files), {missing} missing on disk.")
    if not import_list:
        return 1

    from photoscript import PhotosLibrary
    from photoscript.script_loader import configure_run_script
    configure_run_script(retry_enabled=False)
    log("Importing fresh (skip_duplicate_check=True) -> ONE ImportSession. "
        "This is ~1000 files; may take several minutes...")
    photos = PhotosLibrary().import_photos(import_list, skip_duplicate_check=True)
    new_uuids = [ph.uuid for ph in photos]
    log(f"import_photos returned {len(photos)} new assets.")

    out = LOG_DIR / f"relive_sample_b{int(batch):02d}_uuids.csv"
    with open(out, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["new_uuid"])
        for u in new_uuids:
            w.writerow([u])
    for r in rows:
        record(batch, r["lib_uuid"], "sample_fresh", note=f"imported_{len(photos)}")
    log(f"New uuids written to {out.name}")
    log(f"Verify how many are Live: python3 relive_recover.py verify-sample {batch}")
    log("Then in Photos.app: run Duplicates (sidebar -> Duplicates) and see what "
        "it catches against the old broken stills.")
    return 0


def cmd_verify_sample(batch):
    out = _sample_manifest(batch)
    if not out:
        log(f"No sample manifest for batch {batch}; run sample {batch} first.")
        return 2
    want = {r["new_uuid"] for r in csv.DictReader(open(out))}
    import osxphotos
    db = osxphotos.PhotosDB(LIBRARY)
    live = {p.uuid for p in db.photos() if p.live_photo}
    present = {p.uuid for p in db.photos()}
    live_ok = len(want & live)
    gone = len(want - present)
    log(f"Sample batch {batch}: {len(want)} new assets; "
        f"{live_ok} are Live Photos; {gone} no longer present.")
    return 0


def _sample_manifest(batch):
    """Resolve the sample uuid manifest: prefer the authoritative file written
    by `sample` on return; fall back to the timestamp-reconstructed file (used
    when import_photos hung after Photos finished importing)."""
    auth = LOG_DIR / f"relive_sample_b{int(batch):02d}_uuids.csv"
    recon = LOG_DIR / f"relive_sample_b{int(batch):02d}_uuids_reconstructed.csv"
    return auth if auth.exists() else (recon if recon.exists() else None)


def cmd_rollback_sample(batch):
    """Stage the EXACT new assets created by `sample BATCH` into a delete album
    so they can be removed cleanly if the sample is rejected. (macOS forbids
    scripted media-item delete, so we stage; you ⌘A+⌘⌫ + empty Recently Deleted.)
    Only touches the uuids in the sample manifest — nothing else."""
    out = _sample_manifest(batch)
    if not out:
        log("No sample manifest found; nothing to roll back.")
        return 2
    log(f"Using manifest: {out.name}")
    uuids = [r["new_uuid"] for r in csv.DictReader(open(out)) if r["new_uuid"]]
    album = f"Relive_Sample_Rollback_B{int(batch):02d}"
    subprocess.run(["open", "-a", "Photos", LIBRARY], check=True)
    time.sleep(5)
    osa(f'''
with timeout of 1200 seconds
  tell application "Photos"
    try
      delete (every album whose name is "{album}")
    end try
    make new album named "{album}"
  end tell
end timeout''')
    added = 0
    for i in range(0, len(uuids), 100):
        chunk = uuids[i:i + 100]
        ulist = "{" + ", ".join(f'"{u}{UUID_SUFFIX}"' for u in chunk) + "}"
        n = osa(f'''
with timeout of 1200 seconds
  tell application "Photos"
    set a to album "{album}"
    set toAdd to {{}}
    repeat with u in {ulist}
      try
        copy (media item id u) to end of toAdd
      end try
    end repeat
    if (count of toAdd) > 0 then add toAdd to a
    return (count of toAdd) as text
  end tell
end timeout''')
        added += int(n)
    log(f"Staged {added}/{len(uuids)} sample assets into album '{album}'.")
    log(f"To undo the sample: in Photos, album '{album}' -> ⌘A -> ⌘⌫ -> confirm "
        f"-> Recently Deleted -> Delete. That removes ONLY the {len(uuids)} "
        "freshly-imported assets; the original broken stills are untouched.")
    return 0


FRESH_WORKLIST = LOG_DIR / "relive_fresh_worklist.csv"
ROLLOUT_STATE = LOG_DIR / "relive_rollout_state.txt"


def cmd_build_fresh_list(rebuild=False):
    """Worklist for the reimport-fresh rollout: ALL recoverable live pairs from
    the export DB, MINUS the 500 already done in the sample (batch 1 of the
    matched worklist). No library matching needed — this path never deletes."""
    if FRESH_WORKLIST.exists() and not rebuild:
        log(f"{FRESH_WORKLIST.name} exists. Use build-fresh-list --rebuild to regen.")
        return 0
    con = sqlite3.connect(EXPORT_DB)
    live = set()
    for uuid, blob in con.execute("SELECT uuid, photoinfo FROM photoinfo"):
        try:
            if json.loads(blob).get("live_photo"):
                live.add(uuid)
        except Exception:
            pass
    files = {}
    for uuid, fp in con.execute("SELECT uuid, filepath FROM export_data"):
        if uuid not in live or not fp:
            continue
        ext = pathlib.Path(fp).suffix.lower()
        slot = files.setdefault(uuid, {})
        if ext in STILL_EXTS:
            slot["still"] = fp
        elif ext == ".mov":
            slot["mov"] = fp
    pairs = [(f["still"], f["mov"]) for f in files.values()
             if f.get("still") and f.get("mov")]
    log(f"Recoverable live pairs: {len(pairs)}")

    # exclude the 500 already imported in the sample (matched-worklist batch 1)
    done_stills = set()
    if WORKLIST.exists():
        for r in csv.DictReader(open(WORKLIST)):
            if r["batch"] == "1":
                done_stills.add(r["still_rel"])
    pairs = [p for p in pairs if p[0] not in done_stills]
    log(f"After excluding {len(done_stills)} already-sampled: {len(pairs)} pairs")

    pairs.sort()
    with open(FRESH_WORKLIST, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["batch", "still_rel", "mov_rel"])
        for i, (s, m) in enumerate(pairs):
            w.writerow([i // BATCH_SIZE + 1, s, m])
    nb = (len(pairs) + BATCH_SIZE - 1) // BATCH_SIZE
    log(f"{FRESH_WORKLIST.name} written: {len(pairs)} pairs, {nb} batches of {BATCH_SIZE}")
    return 0


def _fresh_batches():
    if not FRESH_WORKLIST.exists():
        return {}
    by_batch = {}
    for r in csv.DictReader(open(FRESH_WORKLIST)):
        by_batch.setdefault(int(r["batch"]), []).append((r["still_rel"], r["mov_rel"]))
    return by_batch


def cmd_import_batch(batch):
    """INTERNAL worker (spawned by rollout as a killable subprocess): import one
    fresh batch's pairs with dup-check OFF. Blocks in import_photos; the
    orchestrator detects completion via the library and kills this process."""
    pairs = _fresh_batches().get(int(batch), [])
    import_list = []
    for s, m in pairs:
        sp, mp = EXPORT_DIR / s, EXPORT_DIR / m
        if sp.exists() and mp.exists():
            import_list.extend([sp, mp])
    if not import_list:
        log("worker: nothing to import")
        return 0
    from photoscript import PhotosLibrary
    from photoscript.script_loader import configure_run_script
    configure_run_script(retry_enabled=False)
    log(f"worker: importing {len(import_list)} files (dup-check off)")
    PhotosLibrary().import_photos(import_list, skip_duplicate_check=True)
    log("worker: import_photos returned")
    return 0


def _load_added(since_utc):
    """Return list of (uuid, is_live) for assets with date_added >= since_utc."""
    import osxphotos, datetime
    db = osxphotos.PhotosDB(LIBRARY)
    out = []
    for p in db.photos():
        da = p.date_added
        if not da:
            continue
        if da.tzinfo is None:
            da = da.replace(tzinfo=datetime.timezone.utc)
        if da >= since_utc:
            out.append((p.uuid, bool(p.live_photo)))
    return out


def _photos_ready(timeout=30):
    """True if Photos.app answers a counted AppleScript within `timeout` — i.e.
    the library is open and the import handler is reachable (not still loading)."""
    try:
        r = subprocess.run(
            ["osascript", "-e",
             f'with timeout of {timeout} seconds\n'
             'tell application "Photos" to count of media items\n'
             'end timeout'],
            capture_output=True, text=True, timeout=timeout + 10)
        return r.returncode == 0 and r.stdout.strip().isdigit()
    except Exception:
        return False


# Media daemons that hold the library / hog I/O during import. photoanalysisd
# in particular runs ML analysis on freshly-imported assets and is a prime
# suspect for the mid-batch wedge, so we take down the FULL stack (matching
# reports/strip_import_sessions.sh) between batches, not just photolibraryd.
MEDIA_DAEMONS = ["photolibraryd", "photoanalysisd", "mediaanalysisd", "cloudphotod"]


def shutdown_photos_stack():
    """TOTALLY shut down Photos.app + the media daemons (photolibraryd,
    photoanalysisd, mediaanalysisd, cloudphotod). SIGTERM first, then SIGKILL
    for anything that ignores it. launchd respawns the daemons on demand."""
    subprocess.run(["pkill", "-x", "Photos"], capture_output=True)
    for _ in range(8):
        if subprocess.run(["pgrep", "-x", "Photos"], capture_output=True).returncode != 0:
            break
        time.sleep(1)
    subprocess.run(["pkill", "-9", "-x", "Photos"], capture_output=True)
    for d in MEDIA_DAEMONS:
        subprocess.run(["killall", d], capture_output=True)
    time.sleep(3)
    for d in MEDIA_DAEMONS:
        subprocess.run(["killall", "-9", d], capture_output=True)


def cycle_photos(reopen=True, settle=45, ready_tries=10):
    """Totally shut down the Photos stack to clear import-handler degradation,
    reopen on LIBRARY, then WAIT until Photos answers an AppleScript (the large
    library can take a while to become import-ready). Mirrors rebuild.sh's
    restart_photos_stack but blocks on readiness rather than a fixed sleep."""
    shutdown_photos_stack()
    # launchd respawns the daemons on demand
    if reopen:
        subprocess.run(["open", "-a", "Photos", LIBRARY], capture_output=True)
        time.sleep(settle)
        for _ in range(ready_tries):
            if _photos_ready():
                return True
            time.sleep(10)
        return False
    return True


def cmd_rollout(max_batches=None):
    """Auto-chained, restartable rollout of the fresh worklist. Per batch:
    cycle Photos -> spawn killable import worker -> poll library until the new
    Live Photos land (or plateau) -> write per-batch rollback manifest -> kill
    worker -> settle. Resumes from ROLLOUT_STATE on restart."""
    import datetime, signal
    by_batch = _fresh_batches()
    if not by_batch:
        log("No fresh worklist. Run: build-fresh-list")
        return 2
    done = set()
    if ROLLOUT_STATE.exists():
        done = {int(x) for x in ROLLOUT_STATE.read_text().split() if x.strip().isdigit()}
    todo = [b for b in sorted(by_batch) if b not in done]
    if max_batches:
        todo = todo[:int(max_batches)]
    log(f"Rollout: {len(by_batch)} total batches, {len(done)} done, "
        f"{len(todo)} to run this invocation.")

    POLL_S, MAX_WAIT_S, PLATEAU, WEDGE_GRACE_S = 90, 1800, 3, 420
    for b in todo:
        npairs = len(by_batch[b])
        target = max(1, int(npairs * 0.95))
        log(f"\n===== batch {b} ({npairs} pairs, target>={target} live) "
            f"{datetime.datetime.now():%H:%M:%S} =====")

        # Refuse to import into a half-open or wedged Photos: cycle, then WAIT
        # for the import handler to actually answer. If it won't, photolibraryd
        # is wedged (uninterruptible kernel I/O) — only a reboot clears that.
        if not cycle_photos(reopen=True):
            log(f"  !! Photos did not become import-ready before batch {b} — "
                f"photolibraryd is likely wedged (state U). REBOOT the Mac, then "
                f"re-run `rollout` to resume from batch {b}.")
            return 2

        start = datetime.datetime.now(datetime.timezone.utc)
        worker = subprocess.Popen(
            [sys.executable, __file__, "_import-batch", str(b)],
            start_new_session=True)

        waited, last_count, plateau = 0, -1, 0
        landed, total_added, wedged = 0, 0, False
        while waited < MAX_WAIT_S:
            time.sleep(POLL_S)
            waited += POLL_S
            added = _load_added(start)
            landed = sum(1 for _, lv in added if lv)
            total_added = len(added)
            log(f"  +{waited}s: {total_added} added, {landed} live "
                f"(target {target})")
            if landed >= target:
                break
            # fast wedge detection: nothing landed within the grace window
            if total_added == 0 and waited >= WEDGE_GRACE_S:
                wedged = True
                break
            if total_added == last_count and total_added > 0:
                plateau += 1
                if plateau >= PLATEAU:
                    log("  plateau reached — treating batch as complete")
                    break
            else:
                plateau = 0
            last_count = total_added

        # capture rollback manifest for this batch (everything it added)
        added = _load_added(start)
        landed = sum(1 for _, lv in added if lv)
        man = LOG_DIR / f"relive_roll_b{b:02d}_uuids.csv"
        with open(man, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["new_uuid", "live_photo"])
            for u, lv in added:
                w.writerow([u, int(lv)])
        log(f"  manifest: {man.name} ({len(added)} assets, {landed} live)")

        # kill the (likely hung) worker process group
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(os.getpgid(worker.pid), sig)
            except Exception:
                pass
            time.sleep(2)

        if wedged or (landed == 0 and len(added) == 0):
            ndone = len({int(x) for x in ROLLOUT_STATE.read_text().split()
                         if x.strip().isdigit()}) if ROLLOUT_STATE.exists() else 0
            log(f"  !! batch {b} added nothing within {WEDGE_GRACE_S}s — "
                f"photolibraryd wedged. REBOOT the Mac, then re-run `rollout` "
                f"to resume from batch {b}. ({ndone} batches stay committed.)")
            return 1

        with open(ROLLOUT_STATE, "a") as fh:
            fh.write(f"{b}\n")
        # Between batches: totally shut down Photos.app + photoanalysisd (and the
        # rest of the media stack) so analysis/indexing from this batch can't
        # bleed into the next one and wedge it, then wait 60s for queues to drain.
        log(f"  batch {b} done; shutting down Photos + photoanalysisd, "
            f"waiting 60s before next batch...")
        shutdown_photos_stack()
        time.sleep(60)

    log(f"\nRollout invocation complete. Done batches now: "
        f"{len(done) + len(todo)}/{len(by_batch)}.")
    return 0


def cmd_status():
    rows = load_worklist()
    if not rows:
        log("No worklist yet. Run: python3 relive_recover.py build-list")
        return 0
    _, batch_phases, _ = load_progress()
    total_pairs = len(rows)
    log(f"Worklist: {total_pairs} pairs across {len(batches_in(rows))} batches "
        f"(size {BATCH_SIZE})\n")
    log(f"{'batch':>5} {'pairs':>6}  {'staged':>7} {'reimp':>6} {'verified':>8}")
    pair_phases, _, _ = load_progress()
    for b in batches_in(rows):
        brows = [r for r in rows if r["batch"] == b]
        st = sum(1 for r in brows if "staged" in pair_phases.get((b, r["lib_uuid"]), set()))
        ri = sum(1 for r in brows if "reimported" in pair_phases.get((b, r["lib_uuid"]), set()))
        ve = sum(1 for r in brows if "verified" in pair_phases.get((b, r["lib_uuid"]), set()))
        log(f"{b:>5} {len(brows):>6}  {st:>7} {ri:>6} {ve:>8}")
    return 0


def cmd_next():
    rows = load_worklist()
    if not rows:
        log("No worklist. Run: python3 relive_recover.py build-list")
        return 0
    pair_phases, _, _ = load_progress()
    for b in batches_in(rows):
        brows = [r for r in rows if r["batch"] == b]
        ph = [pair_phases.get((b, r["lib_uuid"]), set()) for r in brows]
        all_verified = all("verified" in s for s in ph)
        any_staged = any("staged" in s for s in ph)
        all_reimported = all("reimported" in s for s in ph)
        if all_verified:
            continue
        if not any_staged:
            log(f"Next: batch {b} not started -> python3 relive_recover.py stage {b}")
        elif not all_reimported:
            log(f"Next: batch {b} staged, awaiting your delete then "
                f"-> python3 relive_recover.py reimport {b}")
        else:
            log(f"Next: batch {b} reimported -> python3 relive_recover.py verify {b}")
        return 0
    log("All batches verified. Recovery complete.")
    return 0


def main(argv):
    if len(argv) < 2:
        log(__doc__)
        return 2
    cmd = argv[1]
    if cmd == "build-list":
        return cmd_build_list(rebuild="--rebuild" in argv)
    if cmd == "status":
        return cmd_status()
    if cmd == "next":
        return cmd_next()
    if cmd == "stage":
        return cmd_stage(argv[2])
    if cmd == "reimport":
        return cmd_reimport(argv[2], force="--force" in argv)
    if cmd == "verify":
        return cmd_verify(argv[2])
    if cmd == "sample":
        return cmd_sample(argv[2])
    if cmd == "verify-sample":
        return cmd_verify_sample(argv[2])
    if cmd == "rollback-sample":
        return cmd_rollback_sample(argv[2])
    if cmd == "build-fresh-list":
        return cmd_build_fresh_list(rebuild="--rebuild" in argv)
    if cmd == "_import-batch":
        return cmd_import_batch(argv[2])
    if cmd == "rollout":
        mb = None
        if "--max" in argv:
            mb = argv[argv.index("--max") + 1]
        return cmd_rollout(max_batches=mb)
    log(f"unknown command: {cmd}")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
