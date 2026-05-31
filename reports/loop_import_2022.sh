#!/bin/bash
# Timed osxphotos import for year 2022 only — measures modern-year rate
# with lots of Live Photo (HEIC+MOV) pairs.

YEAR_DIR="/Volumes/FS001/Photos Backup/full_extraction/2022"
LOG="/Volumes/FS001/pythonscripts/photorecovery/reports/loop_import_2022.log"
METRICS="/Volumes/FS001/pythonscripts/photorecovery/reports/loop_import_2022_metrics.csv"

echo "===== STARTED $(date) =====" > "$LOG"
echo "year,file_count,xmp_count,start_epoch,end_epoch,duration_seconds,exit_code,imported_count,errors" > "$METRICS"

file_count=$(find "$YEAR_DIR" -type f ! -name "*.xmp" | wc -l | tr -d ' ')
xmp_count=$(find "$YEAR_DIR" -type f -name "*.xmp" | wc -l | tr -d ' ')
echo "--- [2022] $file_count photos, $xmp_count sidecars ---" | tee -a "$LOG"

start=$(date +%s)

osxphotos import "$YEAR_DIR" \
    --sidecar \
    --walk \
    --verbose \
    --no-progress \
    >> "$LOG" 2>&1
exit_code=$?

end=$(date +%s)
duration=$((end - start))

imported=$(grep -c "^Imported " "$LOG" 2>/dev/null)
errors=$(grep -c "^❌️  Error" "$LOG" 2>/dev/null)

echo "2022,$file_count,$xmp_count,$start,$end,$duration,$exit_code,$imported,$errors" >> "$METRICS"

echo "" | tee -a "$LOG"
echo "===== DONE $(date) exit=$exit_code =====" | tee -a "$LOG"
echo "Files scanned:   $file_count" | tee -a "$LOG"
echo "Imported groups: $imported" | tee -a "$LOG"
echo "Errors:          $errors" | tee -a "$LOG"
echo "Duration:        ${duration}s ($((duration/60)) min)" | tee -a "$LOG"
if [ "$imported" -gt 0 ] && [ "$duration" -gt 0 ]; then
    awk -v f="$imported" -v d="$duration" 'BEGIN { printf "Rate (groups):   %.2f groups/sec  (%.1f groups/min)\n", f/d, (f/d)*60 }' | tee -a "$LOG"
fi
if [ "$file_count" -gt 0 ] && [ "$duration" -gt 0 ]; then
    awk -v f="$file_count" -v d="$duration" 'BEGIN { printf "Rate (files):    %.2f files/sec  (%.1f files/min)\n", f/d, (f/d)*60 }' | tee -a "$LOG"
fi
