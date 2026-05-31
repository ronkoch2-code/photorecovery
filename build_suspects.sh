#!/usr/bin/env bash
set -eo pipefail

# Scan all osxphotos export logs in logs/, classify every suspect photo by
# failure mode, enrich each UUID with library metadata via `osxphotos query`,
# and emit a single consolidated CSV for investigation.
#
# Categories captured:
#   missing_original   — the photo data itself never downloaded from iCloud
#   missing_live_video — still JPG exported, but live-photo .mov companion missing
#   exiftool_error     — exiftool rejected the image (truncated/malformed EXIF,
#                        wrong declared format, etc.) — may indicate file-level corruption
#   export_error       — other osxphotos-level export failures
#
# Usage:
#   ./build_suspects.sh                # writes logs/suspects_<ts>.csv
#   ./build_suspects.sh open           # also opens the CSV in Numbers after build
#
# Safe to run concurrently with an in-progress export — it only reads.

LIBRARY="/Volumes/Photos/Photos Library.photoslibrary"
LOG_DIR="/Volumes/FS001/pythonscripts/photorecovery/logs"
TS="$(date +%Y%m%d_%H%M%S)"
OUT="$LOG_DIR/suspects_${TS}.csv"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

echo "Scanning logs in $LOG_DIR ..."

# --- 1. Extract UUIDs by failure category across all logs ---

# Missing original photo (serious — no data at all)
grep -h "Skipping missing original" "$LOG_DIR"/export_*.log 2>/dev/null \
  | grep -oE '[A-F0-9]{8}-[A-F0-9]{4}-[A-F0-9]{4}-[A-F0-9]{4}-[A-F0-9]{12}' \
  | sort -u > "$TMP/missing_original.txt" || true

# Missing live-photo video companion (minor — still JPG is fine)
grep -h "Skipping missing live" "$LOG_DIR"/export_*.log 2>/dev/null \
  | grep -oE '[A-F0-9]{8}-[A-F0-9]{4}-[A-F0-9]{4}-[A-F0-9]{4}-[A-F0-9]{12}' \
  | sort -u > "$TMP/missing_live_video.txt" || true

# exiftool warnings — candidates for file-level corruption
grep -h "exiftool warning" "$LOG_DIR"/export_*.log 2>/dev/null \
  | grep -oE '[A-F0-9]{8}-[A-F0-9]{4}-[A-F0-9]{4}-[A-F0-9]{4}-[A-F0-9]{12}' \
  | sort -u > "$TMP/exiftool_error.txt" || true

# Other export errors
grep -hE "(Error exporting|❌|FAILED)" "$LOG_DIR"/export_*.log 2>/dev/null \
  | grep -oE '[A-F0-9]{8}-[A-F0-9]{4}-[A-F0-9]{4}-[A-F0-9]{4}-[A-F0-9]{12}' \
  | sort -u > "$TMP/export_error.txt" || true

# Summary of uuid counts per category
echo ""
echo "Unique UUIDs per category:"
for f in missing_original missing_live_video exiftool_error export_error; do
  wc -l "$TMP/$f.txt" | awk -v cat="$f" '{printf "  %-20s %s\n", cat, $1}'
done
echo ""

# Union of all distinct suspect UUIDs (for a single osxphotos query call)
cat "$TMP"/missing_original.txt "$TMP"/missing_live_video.txt \
    "$TMP"/exiftool_error.txt "$TMP"/export_error.txt \
  | sort -u > "$TMP/all_uuids.txt"

TOTAL=$(wc -l < "$TMP/all_uuids.txt" | tr -d ' ')
if [[ "$TOTAL" -eq 0 ]]; then
  echo "No suspects found."
  exit 0
fi
echo "Querying Photos library for $TOTAL unique suspect UUIDs..."

osxphotos query \
  --library "$LIBRARY" \
  --uuid-from-file "$TMP/all_uuids.txt" \
  --json 2>/dev/null > "$TMP/suspects.json"

# --- 2. Build the CSV: enrich each suspect with library metadata ---

python3 - "$TMP" "$OUT" <<'PY'
import csv, json, os, sys

tmp, out = sys.argv[1], sys.argv[2]

def read_set(name):
    try:
        with open(os.path.join(tmp, name + ".txt")) as fh:
            return {line.strip() for line in fh if line.strip()}
    except FileNotFoundError:
        return set()

cats = {
    "missing_original":   read_set("missing_original"),
    "missing_live_video": read_set("missing_live_video"),
    "exiftool_error":     read_set("exiftool_error"),
    "export_error":       read_set("export_error"),
}

with open(os.path.join(tmp, "suspects.json")) as fh:
    data = json.load(fh)

by_uuid = {p["uuid"]: p for p in data}

rows = []
for uuid, p in by_uuid.items():
    # A UUID can hit multiple categories; join them.
    hit = [c for c, s in cats.items() if uuid in s]
    rows.append({
        "categories":         "|".join(hit),
        "uuid":               uuid,
        "original_filename":  p.get("original_filename", ""),
        "date":               p.get("date", ""),
        "albums":             "; ".join(p.get("albums", []) or []),
        "folders":            "; ".join(sum((p.get("folders", {}) or {}).values(), []) or []),
        "shared":             "yes" if p.get("shared") else "",
        "syndicated":         "yes" if p.get("syndicated") else "",
        "saved_to_library":   "yes" if p.get("saved_to_library") else "",
        "ismissing":          "yes" if p.get("ismissing") else "",
        "iscloudasset":       "yes" if p.get("iscloudasset") else "",
        "hasadjustments":     "yes" if p.get("hasadjustments") else "",
        "live_photo":         "yes" if p.get("live_photo") else "",
        "ismovie":            "yes" if p.get("ismovie") else "",
        "original_filesize":  p.get("original_filesize", ""),
        "width":              p.get("width", ""),
        "height":             p.get("height", ""),
        "uti":                p.get("uti", ""),
        "camera_make":        (p.get("exif_info") or {}).get("camera_make", ""),
        "camera_model":       (p.get("exif_info") or {}).get("camera_model", ""),
        "latitude":           p.get("latitude", ""),
        "longitude":          p.get("longitude", ""),
        "title":              p.get("title") or "",
        "description":        p.get("description") or "",
        "keywords":           "; ".join(p.get("keywords", []) or []),
        "persons":            "; ".join(p.get("persons", []) or []),
        "cloud_guid":         p.get("cloud_guid") or "",
        "cloud_owner_hashed": p.get("cloud_owner_hashed_id") or "",
    })

rows.sort(key=lambda r: (r["categories"], r["date"] or "", r["original_filename"]))

with open(out, "w", newline="") as fh:
    if rows:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

# Per-category counts to stdout
from collections import Counter
counts = Counter()
for r in rows:
    for c in r["categories"].split("|"):
        counts[c] += 1
print(f"Wrote {len(rows)} rows to {out}")
for c, n in counts.most_common():
    print(f"  {c:22s} {n}")
PY

if [[ "${1:-}" == "open" ]]; then
  open "$OUT"
fi
