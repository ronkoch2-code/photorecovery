#!/usr/bin/env bash
set -uo pipefail

# Year-by-year rebuild of the Photos library from the osxphotos extraction.
#
# Strategy:
#   - Walk year dirs under EXPORT_DIR oldest -> newest.
#   - Import each year into LIBRARY with --sidecar (XMP metadata).
#   - No --album flag: source has only 1 real user album, so we do NOT want
#     the year/month folder hierarchy turned into albums. The single user
#     album will be re-created manually post-rebuild.
#   - No --skip-dups / --dup-check: those open a 2nd SQLite connection to
#     Photos.sqlite, which fails with "unable to open database file" on this
#     SMB-mounted library while Photos.app/photolibraryd hold the WAL/-shm
#     files. Idempotence is handled at the year level via STATE_FILE plus
#     the per-year --report CSVs. (For 2026 re-syncs we'll filter the source
#     file list ourselves before invoking osxphotos.)
#   - Track completed years in STATE_FILE so reruns skip already-done years.
#   - Year 2026 is treated as the "moving" year: it is always re-imported,
#     so periodic osxphotos export refreshes pick up new photos on rerun.
#   - Per-year metrics appended to METRICS_FILE.
#   - Per-year per-file CSVs at logs/rebuild_import_<ts>_<year>.csv — these
#     are the audit trail of what got imported and the basis for dedup on
#     2026 re-syncs.
#
# Usage:
#   ./rebuild.sh                # walk all years (skipping completed ones)
#   ./rebuild.sh 2015           # rebuild a single year (forces re-import of that year)
#   ./rebuild.sh 2010 2015      # rebuild an inclusive year range
#   FORCE=1 ./rebuild.sh        # ignore STATE_FILE, re-import every year
#
# Restart safety:
#   - Re-running after Ctrl-C or a kill resumes at the next not-yet-done year.
#   - Within a year, --skip-dups --dup-check makes partial-then-resume safe
#     (already-imported files are detected by signature and skipped).
#
# Pre-flight requirements:
#   - LIBRARY must exist (open Photos.app holding Option, "Other Library...",
#     create new at the LIBRARY path below). Quit Photos before running.

EXPORT_DIR="/Volumes/FS001/Photos Backup/full_extraction"
LIBRARY="/Volumes/Photos/new-ssd-library.photoslibrary"
LOG_DIR="/Volumes/FS001/pythonscripts/photorecovery/logs"
TS="$(date +%Y%m%d_%H%M%S)"
LOG="$LOG_DIR/rebuild_${TS}.log"
METRICS_FILE="$LOG_DIR/rebuild_metrics.csv"
STATE_FILE="$LOG_DIR/rebuild_state.txt"        # one completed year per line
MOVING_YEAR="2026"                              # never marked done; always re-imported
MAX_RETRIES_PER_YEAR=2
CHUNK_THRESHOLD=800                             # years with > this many files import month-by-month

mkdir -p "$LOG_DIR"
[[ -f "$METRICS_FILE" ]] || echo "year,file_count,xmp_count,start_epoch,end_epoch,duration_seconds,exit_code,attempt,run_ts,pre_count,post_count,delta" > "$METRICS_FILE"
touch "$STATE_FILE"

if [[ ! -d "$EXPORT_DIR" ]]; then
  echo "EXPORT_DIR not found: $EXPORT_DIR" >&2
  exit 2
fi
if [[ ! -d "$LIBRARY" ]]; then
  echo "LIBRARY not found: $LIBRARY" >&2
  echo "Create it via Photos.app (Option-launch -> Other Library... -> New) then rerun." >&2
  exit 2
fi

# NOTE: A brand-new empty Photos library has incomplete SQLite schema and
# uninitialized WAL state. osxphotos's fingerprint query (always runs, can't
# be disabled) will fail with "OperationalError: unable to open database
# file" until the library has been bootstrapped by at least one real write.
# Workaround (do this manually in Photos.app before first run):
#   1. Drag any photo from Finder into the Photos window.
#   2. Wait for it to import fully.
#   3. Delete it (Cmd-Delete) and empty Recently Deleted.
# That forces Photos to do real writes, which finishes WAL/schema setup and
# unblocks osxphotos. Only needed once per library.
# (We can't pre-flight-check this from a separate sqlite3 client — the same
# SMB+WAL constraint that breaks osxphotos also breaks our probe.)

# Optional CLI args: single year, or [from to] inclusive range.
RANGE_FROM=""
RANGE_TO=""
if [[ $# -eq 1 ]]; then
  RANGE_FROM="$1"; RANGE_TO="$1"
elif [[ $# -eq 2 ]]; then
  RANGE_FROM="$1"; RANGE_TO="$2"
elif [[ $# -gt 2 ]]; then
  echo "Usage: $0 [year | from to]" >&2
  exit 2
fi

is_done() {
  local y="$1"
  [[ "$y" == "$MOVING_YEAR" ]] && return 1
  [[ "${FORCE:-0}" == "1" ]] && return 1
  grep -qx "$y" "$STATE_FILE"
}

mark_done() {
  local y="$1"
  [[ "$y" == "$MOVING_YEAR" ]] && return 0
  grep -qx "$y" "$STATE_FILE" || echo "$y" >> "$STATE_FILE"
}

# Count photos in $LIBRARY whose creation date is in $1 (4-digit year).
# Used to verify imports actually persisted (osxphotos exit=0 alone is a
# UNRELIABLE signal — it has been observed to claim success while no assets
# actually landed in Photos.app).
count_year_in_library() {
  local y="$1"
  python3 - "$LIBRARY" "$y" <<'PYEOF' 2>/dev/null
import sys
try:
    import osxphotos
    db = osxphotos.PhotosDB(sys.argv[1])
    y = int(sys.argv[2])
    n = sum(1 for p in db.photos() if p.date and p.date.year == y)
    print(n)
except Exception as e:
    print(-1)
PYEOF
}

# Cycle Photos.app + photolibraryd between years to clear out stuck state.
# After ~thousands of imports per session, photolibraryd's import handler
# starts rejecting every new asset with a generic "failed to import" dialog;
# observed empirically 2026-04-26 around the 2004/2005 boundary. Restarting
# the daemon and quitting Photos.app resets the bad state.
# osxphotos auto-relaunches Photos.app when it issues the next import, and
# Photos reopens whatever library it had open last (so the rebuild library
# stays selected).
#
# Why no graceful AppleScript "tell Photos to quit" here:
# Observed 2026-05-04 on 2016/February — `tell application "Photos" to quit`
# triggers a half-shutdown wedge: window closes, save handlers start, then
# the process gets stuck (likely on SMB writes or photolibraryd RPC) and
# pkill -9 doesn't take it down promptly because it's in uninterruptible
# kernel sleep. Going straight to SIGKILL avoids the trap entirely.
restart_photos_stack() {
  echo "  cycling Photos.app + photolibraryd to clear daemon state..." | tee -a "$LOG"
  if pgrep -x Photos >/dev/null 2>&1; then
    echo "  killing Photos.app (SIGTERM, no graceful quit)" | tee -a "$LOG"
    pkill -x Photos 2>/dev/null || true
    local n=0
    while pgrep -x Photos >/dev/null 2>&1 && (( n < 5 )); do
      sleep 1
      (( n++ ))
    done
    if pgrep -x Photos >/dev/null 2>&1; then
      echo "  escalating to SIGKILL" | tee -a "$LOG"
      pkill -9 -x Photos 2>/dev/null || true
      n=0
      while pgrep -x Photos >/dev/null 2>&1 && (( n < 30 )); do
        sleep 1
        (( n++ ))
      done
    fi
    if pgrep -x Photos >/dev/null 2>&1; then
      echo "  ERROR: Photos.app surviving SIGKILL after 30s — wedged in kernel I/O" | tee -a "$LOG"
      ps -o pid,stat,wchan,command -p "$(pgrep -x Photos)" 2>&1 | tee -a "$LOG"
      echo "  Manual force-quit required (Cmd+Opt+Esc -> Photos). Aborting run." | tee -a "$LOG"
      exit 99
    fi
  fi

  # Kill photolibraryd and wait for it to actually exit. SIGTERM first; if
  # it's wedged on SMB I/O it may ignore that, so escalate to SIGKILL.
  killall photolibraryd 2>/dev/null || true
  n=0
  while pgrep -x photolibraryd >/dev/null 2>&1 && (( n < 15 )); do
    sleep 1
    (( n++ ))
  done
  if pgrep -x photolibraryd >/dev/null 2>&1; then
    echo "  photolibraryd ignored SIGTERM, sending SIGKILL" | tee -a "$LOG"
    killall -9 photolibraryd 2>/dev/null || true
    n=0
    while pgrep -x photolibraryd >/dev/null 2>&1 && (( n < 10 )); do
      sleep 1
      (( n++ ))
    done
  fi

  # photolibraryd is launchd-managed and respawns on demand. Wait for it to
  # come back so the next osxphotos call doesn't race the relaunch.
  n=0
  while ! pgrep -x photolibraryd >/dev/null 2>&1 && (( n < 20 )); do
    sleep 1
    (( n++ ))
  done
  if pgrep -x photolibraryd >/dev/null 2>&1; then
    echo "  photolibraryd back up after ${n}s" | tee -a "$LOG"
  else
    echo "  photolibraryd did NOT relaunch within 20s — continuing anyway" | tee -a "$LOG"
  fi

  # Settle: let the freshly-launched daemon open the library WAL/-shm files
  # against the SMB mount before we hand it work.
  sleep 15

  # Probe Photos.app reachability via a no-op AppleScript with a short
  # timeout. If this hangs/fails, the next osxphotos invocation is going to
  # hit the same beach ball — log it so we see the wedge in the rebuild log.
  local probe_rc
  osascript -e 'with timeout of 30 seconds
    tell application "Photos" to get version
  end timeout' >/dev/null 2>&1
  probe_rc=$?
  if (( probe_rc == 0 )); then
    echo "  Photos.app reachable (AppleScript probe ok)" | tee -a "$LOG"
  else
    echo "  WARNING: Photos.app probe failed (rc=$probe_rc) — daemon may still be wedged" | tee -a "$LOG"
  fi
}

# Import a single directory (whole-year for small years, single month for big
# years) with retries. Returns 0 if osxphotos exit=0 on some attempt; 1 if
# all retries exhausted. Cycles Photos.app + photolibraryd before each
# attempt to avoid daemon-degradation cascades.
_import_chunk() {
  local chunk_dir="$1"   # path to a year/ or year/month/ directory
  local year="$2"        # 4-digit year for metrics column
  local label="$3"       # CSV filename suffix, e.g. "2005" or "2005_July"

  local fc xc
  fc=$(find "$chunk_dir" -type f ! -name "*.xmp" 2>/dev/null | wc -l | tr -d ' ')
  xc=$(find "$chunk_dir" -type f -name "*.xmp"   2>/dev/null | wc -l | tr -d ' ')

  local attempt=1 exit_code=99 start end duration
  while (( attempt <= MAX_RETRIES_PER_YEAR + 1 )); do
    echo "  --- chunk=$label attempt=$attempt at $(date) ---" | tee -a "$LOG"
    restart_photos_stack
    start=$(date +%s)

    # bulk_import.py: ONE PhotosLibrary().import_photos() call per chunk →
    # ONE ZGENERICALBUM ZKIND=1506 (ImportSession) row per chunk. The post-
    # import sidecar pass applies XMP metadata photo-by-photo. Replaces
    # `osxphotos import` to keep the iCloud-bootstrap session count
    # tractable (200-300 sessions across the whole library vs. 80,000+ that
    # the per-group `osxphotos import` flow produced).
    caffeinate -dims python3 "$(dirname "$0")/bulk_import.py" \
      "$chunk_dir" \
      "$LIBRARY" \
      "$LOG_DIR/rebuild_import_${TS}_${label}.csv" \
      >> "$LOG" 2>&1
    exit_code=$?

    end=$(date +%s)
    duration=$((end - start))
    # chunk-level metrics row: pre/post/delta left empty (year-level row at end has them)
    echo "$year,$fc,$xc,$start,$end,$duration,$exit_code,chunk-${label}-a${attempt},$TS,,," >> "$METRICS_FILE"
    echo "  -> chunk=$label exit=$exit_code duration=${duration}s" | tee -a "$LOG"

    # Accept partial-success: bulk_import.py returns 1 if any primary failed
    # to import, even if 99% succeeded. Re-running the whole chunk in that
    # case duplicates the 99% (skip-dups disabled per SMB+SQLite). If the
    # CSV shows >=95% imported, treat as success — broken metadata for the
    # missing few is preferable to a duplicate cascade.
    local csv="$LOG_DIR/rebuild_import_${TS}_${label}.csv"
    local imported_ok=0 total_rows=0
    if [[ -f "$csv" ]]; then
      # Use python csv module (not awk -F,) because filepaths can contain
      # commas (e.g. ".../Sedona, AZ/IMG_0114.JPG") which python's csv.writer
      # quotes; awk would split inside the quoted field and shift columns.
      read imported_ok total_rows < <(python3 - "$csv" <<'PYEOF'
import csv, sys
ok = total = 0
with open(sys.argv[1]) as fh:
    r = csv.reader(fh)
    next(r, None)
    for row in r:
        if len(row) < 5:
            continue
        total += 1
        if row[2] == "1":
            ok += 1
print(ok, total)
PYEOF
)
    fi

    local accept=0
    if (( exit_code == 0 )); then
      accept=1
    elif (( total_rows > 0 )); then
      local threshold=$(( total_rows * 95 / 100 ))
      if (( imported_ok >= threshold )); then
        echo "  partial-success: $imported_ok/$total_rows imported (>=95%) — accepting chunk despite exit=$exit_code" | tee -a "$LOG"
        accept=1
      fi
    fi

    if (( accept == 1 )); then
      # Per-chunk state marker so reruns skip already-done sub-year chunks.
      # Only write when label != year (i.e. this is a month chunk, not a
      # whole-small-year chunk — small years use year-level mark_done).
      if [[ "$label" != "$year" ]]; then
        grep -qx "$label" "$STATE_FILE" || echo "$label" >> "$STATE_FILE"
      fi
      return 0
    fi
    (( attempt++ ))
    echo "  retrying after 30s..." | tee -a "$LOG"
    sleep 30
  done

  echo "  !! chunk=$label FAILED after $MAX_RETRIES_PER_YEAR retries (exit=$exit_code, imported_ok=$imported_ok/$total_rows)" | tee -a "$LOG"
  return 1
}

import_year() {
  local year_dir="$1"
  local year
  year="$(basename "$year_dir")"

  local file_count xmp_count
  file_count=$(find "$year_dir" -type f ! -name "*.xmp" | wc -l | tr -d ' ')
  xmp_count=$(find "$year_dir" -type f -name "*.xmp" | wc -l | tr -d ' ')

  echo "" | tee -a "$LOG"
  echo "===== [$year] $file_count photos, $xmp_count sidecars =====" | tee -a "$LOG"

  local pre_count
  pre_count=$(count_year_in_library "$year")
  echo "  pre-import library count for $year: $pre_count" | tee -a "$LOG"

  local overall_rc=0
  local overall_start
  overall_start=$(date +%s)

  if (( file_count <= CHUNK_THRESHOLD )); then
    # Small year: single import call (with retries). Photos.app stack is
    # cycled by _import_chunk before each attempt.
    if ! _import_chunk "$year_dir" "$year" "$year"; then
      overall_rc=1
    fi
  else
    # Big year: iterate month subdirs, restart Photos between each. Cycles
    # photolibraryd often enough that it doesn't degrade mid-year.
    echo "  large year ($file_count > $CHUNK_THRESHOLD) — chunking by month" | tee -a "$LOG"
    local month_dir month month_count chunk_label
    while IFS= read -r month_dir; do
      [[ -d "$month_dir" ]] || continue
      month=$(basename "$month_dir")
      month_count=$(find "$month_dir" -type f ! -name "*.xmp" | wc -l | tr -d ' ')
      (( month_count > 0 )) || continue
      chunk_label="${year}_${month}"
      # Per-chunk state: skip months previously completed (or accepted as
      # partial-success). FORCE=1 ignores chunk markers, same as year markers.
      if [[ "${FORCE:-0}" != "1" ]] && grep -qx "$chunk_label" "$STATE_FILE"; then
        echo "  [skip] chunk $chunk_label already done (per $STATE_FILE)" | tee -a "$LOG"
        continue
      fi
      echo "" | tee -a "$LOG"
      echo "  ----- [$year/$month] $month_count files -----" | tee -a "$LOG"
      if ! _import_chunk "$month_dir" "$year" "$chunk_label"; then
        overall_rc=1
      fi
    done < <(find "$year_dir" -mindepth 1 -maxdepth 1 -type d | sort)
  fi

  local overall_end
  overall_end=$(date +%s)
  local overall_duration=$((overall_end - overall_start))

  # Year-level verification: did the library actually grow?
  sleep 3
  local post_count delta
  post_count=$(count_year_in_library "$year")
  delta=$(( post_count - pre_count ))
  echo "  post-import library count for $year: $post_count  (delta=$delta, expected~=$file_count)" | tee -a "$LOG"

  # Year-summary metrics row with pre/post/delta filled
  echo "$year,$file_count,$xmp_count,$overall_start,$overall_end,$overall_duration,$overall_rc,year-summary,$TS,$pre_count,$post_count,$delta" >> "$METRICS_FILE"

  if (( overall_rc == 0 )) && (( delta > 0 || file_count == 0 )); then
    mark_done "$year"
    return 0
  fi
  if (( overall_rc == 0 )) && (( delta == 0 )) && (( file_count > 0 )); then
    echo "  !! all chunks reported success but no new assets landed — treating year as failure." | tee -a "$LOG"
  fi
  echo "  !! $year FAILED (overall_rc=$overall_rc, delta=$delta)" | tee -a "$LOG"
  return 1
}

echo "Source:  $EXPORT_DIR" | tee -a "$LOG"
echo "Library: $LIBRARY"    | tee -a "$LOG"
echo "Log:     $LOG"        | tee -a "$LOG"
echo "Metrics: $METRICS_FILE" | tee -a "$LOG"
echo "State:   $STATE_FILE" | tee -a "$LOG"
[[ -n "$RANGE_FROM" ]] && echo "Range:   $RANGE_FROM..$RANGE_TO" | tee -a "$LOG"
[[ "${FORCE:-0}" == "1" ]] && echo "FORCE=1 (ignoring state file)" | tee -a "$LOG"

overall_start=$(date +%s)
years_done=0
years_failed=0
years_skipped=0

# Iterate numeric year dirs oldest -> newest.
# (Avoid mapfile: macOS /bin/bash is 3.2 and doesn't have it.)
YEARS=()
while IFS= read -r _y; do
  YEARS+=("$_y")
done < <(find "$EXPORT_DIR" -mindepth 1 -maxdepth 1 -type d \
  -exec basename {} \; | grep -E '^[0-9]{4}$' | sort -n)

for year in ${YEARS[@]+"${YEARS[@]}"}; do
  if [[ -n "$RANGE_FROM" ]]; then
    (( year < RANGE_FROM || year > RANGE_TO )) && continue
  fi
  if is_done "$year"; then
    echo "[skip] $year already completed (per $STATE_FILE)" | tee -a "$LOG"
    (( years_skipped++ ))
    continue
  fi
  if import_year "$EXPORT_DIR/$year"; then
    (( years_done++ ))
  else
    (( years_failed++ ))
  fi
done

overall_end=$(date +%s)
overall_duration=$((overall_end - overall_start))

echo "" | tee -a "$LOG"
echo "===== REBUILD RUN DONE $(date) =====" | tee -a "$LOG"
echo "Years imported this run: $years_done" | tee -a "$LOG"
echo "Years skipped (done):    $years_skipped" | tee -a "$LOG"
echo "Years failed:            $years_failed" | tee -a "$LOG"
echo "Total duration:          ${overall_duration}s ($((overall_duration/60)) min)" | tee -a "$LOG"

# End-of-run audit: cross-check STATE_FILE (years marked done) against the
# actual library to catch any year that was claimed-imported but where no
# assets persisted. This is a backstop against the "exit 0 but nothing
# imported" failure mode that import_year's pre/post count check now
# protects against — but pre-existing entries in STATE_FILE from older
# runs (or future regressions) are still worth verifying every time.
echo "" | tee -a "$LOG"
echo "===== POST-RUN AUDIT =====" | tee -a "$LOG"
SUSPECT=$(python3 - "$LIBRARY" "$STATE_FILE" <<'PYEOF' 2>&1
import sys
try:
    import osxphotos
    db = osxphotos.PhotosDB(sys.argv[1])
    years_in_lib = {p.date.year for p in db.photos() if p.date}
    state = open(sys.argv[2]).read().split()
    suspect = [y for y in state if y.isdigit() and int(y) not in years_in_lib]
    if suspect:
        print("SUSPECT " + " ".join(suspect))
    else:
        print("CLEAN")
except Exception as e:
    print("AUDIT_ERROR " + repr(e))
PYEOF
)
echo "$SUSPECT" | tee -a "$LOG"
case "$SUSPECT" in
  CLEAN)
    echo "All years in state file are actually present in the library." | tee -a "$LOG"
    ;;
  SUSPECT*)
    echo "" | tee -a "$LOG"
    echo "WARNING: the years above are listed in $STATE_FILE but have no" | tee -a "$LOG"
    echo "matching photos in the prod-rebuild library. To re-attempt them:" | tee -a "$LOG"
    SUSPECT_YEARS=${SUSPECT#SUSPECT }
    for y in $SUSPECT_YEARS; do
      echo "  - remove '$y' from $STATE_FILE, then ./rebuild.sh $y" | tee -a "$LOG"
    done
    ;;
  AUDIT_ERROR*)
    echo "Could not run audit (osxphotos query failed). Skipping." | tee -a "$LOG"
    ;;
esac

(( years_failed == 0 )) || exit 1
exit 0
