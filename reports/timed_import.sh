#!/bin/bash
# 60-minute time-limited osxphotos import into the test library.
# Launches osxphotos import on the full export dir, kills it at 60 min.

LOG="/Volumes/FS001/pythonscripts/photorecovery/reports/timed_import.log"
TIME_LIMIT_SECONDS=3600

echo "===== STARTED $(date) =====" >> "$LOG"
echo "Time limit: ${TIME_LIMIT_SECONDS}s (60 min)" >> "$LOG"

# Launch osxphotos import in background, streaming all output to the log.
# Walk the whole export tree in filesystem (alphabetical year) order.
osxphotos import "/Volumes/FS001/Photos Backup/full_extraction" \
    --sidecar \
    --walk \
    --verbose \
    --no-progress \
    >> "$LOG" 2>&1 &
IMPORT_PID=$!
echo "osxphotos PID: $IMPORT_PID" >> "$LOG"

# Background timer that will SIGTERM the import at the deadline.
(
    sleep "$TIME_LIMIT_SECONDS"
    if kill -0 "$IMPORT_PID" 2>/dev/null; then
        echo "===== TIME LIMIT REACHED at $(date) — sending SIGTERM =====" >> "$LOG"
        kill -TERM "$IMPORT_PID" 2>/dev/null
        # Give it 30s to clean up, then SIGKILL
        sleep 30
        if kill -0 "$IMPORT_PID" 2>/dev/null; then
            echo "===== still alive — sending SIGKILL =====" >> "$LOG"
            kill -KILL "$IMPORT_PID" 2>/dev/null
        fi
    fi
) &
TIMER_PID=$!

# Wait for import (either finishes on its own or is killed).
wait "$IMPORT_PID"
IMPORT_EXIT=$?

# Cancel the timer if the import finished on its own.
kill "$TIMER_PID" 2>/dev/null
wait "$TIMER_PID" 2>/dev/null

echo "===== FINISHED $(date) exit=$IMPORT_EXIT =====" >> "$LOG"
