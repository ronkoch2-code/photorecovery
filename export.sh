#!/usr/bin/env bash
set -euo pipefail

# osxphotos full-library extraction for iCloud corruption recovery.
#
# Source: /Volumes/Photos/Photos Library.photoslibrary
# Target: /Volumes/FS001/Photos Backup/full_extraction
#
# Metadata: EXIF written into files via exiftool, plus XMP sidecars.
# Resumable: --update skips already-exported files; safe to re-run.
# iCloud:    --download-missing pulls not-yet-downloaded originals from iCloud.
#
# osxphotos note: --shared and --syndicated are RESTRICTIVE filters (select
# only that kind of photo). Combining them yields zero matches. To capture
# everything we run three passes into the same destination — the export DB
# deduplicates and --update makes each pass additive and resumable.
#   Pass 1: regular library (excludes shared + syndicated by default)
#   Pass 2: --shared       (iCloud shared albums)
#   Pass 3: --syndicated   (Messages / Shared With You)

LIBRARY="/Volumes/Photos/Photos Library.photoslibrary"
EXPORT_DIR="/Volumes/FS001/Photos Backup/full_extraction"
REPORT_DIR="/Volumes/FS001/pythonscripts/photorecovery/logs"
EXPORT_DB="${HOME}/photorecovery-export.db"
TS="$(date +%Y%m%d_%H%M%S)"

mkdir -p "$REPORT_DIR"

# Extra args forwarded to every pass (e.g. --limit 50, --dry-run).
EXTRA_ARGS=("$@")

run_pass() {
  local label="$1"; shift
  local -a pass_flags=("$@")
  local logfile="$REPORT_DIR/export_${TS}_${label}.log"
  local reportfile="$REPORT_DIR/export_report_${TS}_${label}.csv"

  echo "=== Pass: $label ===" | tee -a "$logfile"

  osxphotos export "$EXPORT_DIR" \
    --library "$LIBRARY" \
    --exportdb "$EXPORT_DB" \
    --directory "{created.year}/{created.month}/{folder_album,_no_album}" \
    --filename "{original_name}" \
    --sidecar XMP \
    --exiftool \
    --download-missing \
    --retry 3 \
    --update \
    --update-errors \
    --touch-file \
    --report "$reportfile" \
    --verbose \
    --timestamp \
    ${pass_flags[@]+"${pass_flags[@]}"} \
    ${EXTRA_ARGS[@]+"${EXTRA_ARGS[@]}"} \
    2>&1 | tee -a "$logfile"
}

run_pass "regular"
run_pass "shared"     --shared
run_pass "syndicated" --syndicated

echo "All passes complete. Logs in $REPORT_DIR"
