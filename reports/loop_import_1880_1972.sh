#!/bin/bash
# Per-year osxphotos import into the test library for years 1880-1972.
# Records per-year timing so we can extrapolate to the modern high-volume years.

BASE="/Volumes/FS001/Photos Backup/full_extraction"
LOG="/Volumes/FS001/pythonscripts/photorecovery/reports/loop_import.log"
METRICS="/Volumes/FS001/pythonscripts/photorecovery/reports/loop_import_metrics.csv"

echo "===== STARTED $(date) =====" > "$LOG"
echo "year,file_count,xmp_count,start_epoch,end_epoch,duration_seconds,exit_code,imported_count" > "$METRICS"

overall_start=$(date +%s)
total_files=0
total_imported=0

for year_dir in "$BASE"/*/; do
    year=$(basename "$year_dir")
    # numeric years only, range 1880-1972 inclusive
    if ! [[ "$year" =~ ^[0-9]+$ ]]; then continue; fi
    if [ "$year" -lt 1880 ] || [ "$year" -gt 1972 ]; then continue; fi

    file_count=$(find "$year_dir" -type f ! -name "*.xmp" | wc -l | tr -d ' ')
    xmp_count=$(find "$year_dir" -type f -name "*.xmp" | wc -l | tr -d ' ')

    echo "" | tee -a "$LOG"
    echo "--- [$year] $file_count photos, $xmp_count sidecars ---" | tee -a "$LOG"
    start=$(date +%s)

    # Capture output to temp to count imported items afterwards.
    tmp_out=$(mktemp)
    osxphotos import "$year_dir" \
        --sidecar \
        --walk \
        --verbose \
        --no-progress \
        >> "$tmp_out" 2>&1
    exit_code=$?

    end=$(date +%s)
    duration=$((end - start))

    # Count actual imports from osxphotos output ("Imported <filename> with UUID ...").
    imported=$(grep -c "^Imported " "$tmp_out" 2>/dev/null || echo 0)
    cat "$tmp_out" >> "$LOG"
    rm -f "$tmp_out"

    total_files=$((total_files + file_count))
    total_imported=$((total_imported + imported))

    echo "$year,$file_count,$xmp_count,$start,$end,$duration,$exit_code,$imported" >> "$METRICS"
    echo "  -> imported=$imported, duration=${duration}s, exit=$exit_code" | tee -a "$LOG"
done

overall_end=$(date +%s)
overall_duration=$((overall_end - overall_start))

echo "" | tee -a "$LOG"
echo "===== DONE $(date) =====" | tee -a "$LOG"
echo "Total files scanned: $total_files" | tee -a "$LOG"
echo "Total imported:      $total_imported" | tee -a "$LOG"
echo "Total duration:      ${overall_duration}s" | tee -a "$LOG"
if [ "$total_imported" -gt 0 ] && [ "$overall_duration" -gt 0 ]; then
    # integer math; use awk for decimals
    awk -v f="$total_imported" -v d="$overall_duration" 'BEGIN { printf "Rate:                %.2f files/sec  (%.1f files/min)\n", f/d, (f/d)*60 }' | tee -a "$LOG"
fi
