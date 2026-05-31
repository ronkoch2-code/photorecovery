#!/usr/bin/env bash
set -eo pipefail

# Import the osxphotos extraction back into a disposable test Photos library
# so it can be opened in Photos.app for visual inspection.
#
# This does NOT touch the user's system Photos library. Target:
#   /Volumes/FS001/Photos Backup/test-rebuild/test-rebuild-photo-library.photoslibrary
#
# Usage:
#   ./test_import.sh                 # import entire extraction
#   ./test_import.sh 2016            # import only the 2016/ subtree (fast visual-check sample)
#   ./test_import.sh "2016/October"  # import a single month
#
# Re-runs are safe: --skip-dups + --dup-check consult the target library for each
# file's signature and skip anything already imported.

LIBRARY="/Volumes/FS001/Photos Backup/test-rebuild/test-rebuild-photo-library.photoslibrary"
EXPORT_DIR="/Volumes/FS001/Photos Backup/full_extraction"
REPORT_DIR="/Volumes/FS001/pythonscripts/photorecovery/logs"
TS="$(date +%Y%m%d_%H%M%S)"

mkdir -p "$REPORT_DIR"

# Optional first arg: subtree under the extraction to import (e.g. "2016" or "2016/October").
SUBPATH="${1:-}"
if [[ -n "$SUBPATH" ]]; then
  SRC="$EXPORT_DIR/$SUBPATH"
else
  SRC="$EXPORT_DIR"
fi

if [[ ! -d "$SRC" ]]; then
  echo "Source path does not exist: $SRC"
  exit 1
fi

if [[ ! -d "$LIBRARY" ]]; then
  echo "Target test library not found: $LIBRARY"
  echo "Open Photos.app while holding Option, create the library at this path, then re-run."
  exit 1
fi

LOGFILE="$REPORT_DIR/import_${TS}.log"
REPORTFILE="$REPORT_DIR/import_report_${TS}.csv"

echo "Source:  $SRC"
echo "Target:  $LIBRARY"
echo "Log:     $LOGFILE"
echo "Report:  $REPORTFILE"
echo ""

# Photos.app must be configured to use this library before import. The safest
# pattern is: quit Photos, launch Photos with this library selected (⌥-click
# Photos.app → "Other Library..." → pick the test library), then run this
# script. osxphotos import targets whichever library Photos currently has open.
#
# caffeinate prevents sleep during the (potentially long) import run.

caffeinate -dims osxphotos import "$SRC" \
  --library "$LIBRARY" \
  --walk \
  --glob "*.jpg" --glob "*.jpeg" --glob "*.JPG" --glob "*.JPEG" \
  --glob "*.heic" --glob "*.HEIC" \
  --glob "*.png"  --glob "*.PNG" \
  --glob "*.tiff" --glob "*.tif" \
  --glob "*.mov"  --glob "*.MOV" \
  --glob "*.mp4"  --glob "*.MP4" \
  --sidecar \
  --album "{filepath.parent.name}" \
  --split-folder "/" \
  --skip-dups \
  --dup-check \
  --report "$REPORTFILE" \
  --verbose \
  --timestamp \
  2>&1 | tee "$LOGFILE"

echo ""
echo "Import finished. Open the test library in Photos.app to inspect."
