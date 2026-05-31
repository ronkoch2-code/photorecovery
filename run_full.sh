#!/usr/bin/env bash
set -eo pipefail

# Restart-safe wrapper around export.sh for the full ~51K-asset extraction.
#
# - `caffeinate -dims` keeps the Mac, display sleep, idle sleep, and system sleep
#    suppressed while the export is running.
# - Auto-retries the export up to MAX_ATTEMPTS times on non-zero exit. Each pass
#    inside export.sh already uses --update, so re-runs pick up where they
#    stopped and don't re-copy completed files.
# - Each attempt gets its own timestamped log under logs/.

MAX_ATTEMPTS="${MAX_ATTEMPTS:-50}"
RETRY_SLEEP="${RETRY_SLEEP:-300}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

MIN_RUNTIME="${MIN_RUNTIME:-60}"  # If an attempt dies in less than this AND the script is reachable, treat as persistent error.

attempt=1
while (( attempt <= MAX_ATTEMPTS )); do
  echo ""
  echo "=================================================================="
  echo "Attempt $attempt/$MAX_ATTEMPTS — $(date)"
  echo "=================================================================="

  # Pre-check: if export.sh isn't reachable (SMB dropped), don't count this as
  # an attempt — wait and loop. This avoids tripping the MIN_RUNTIME abort on
  # transient volume disconnects.
  if [[ ! -x "$HERE/export.sh" ]]; then
    echo "Wrapper: $HERE/export.sh unreachable (SMB down?). Sleeping ${RETRY_SLEEP}s and re-checking without consuming an attempt."
    sleep "$RETRY_SLEEP"
    continue
  fi

  start=$SECONDS
  rc=0
  caffeinate -dims "$HERE/export.sh" "$@" || rc=$?
  duration=$(( SECONDS - start ))

  if (( rc == 0 )); then
    echo "Export completed cleanly on attempt $attempt (ran ${duration}s)."
    exit 0
  fi

  # Fast-exit heuristic: if the attempt died almost instantly AND export.sh is
  # still reachable, it's likely a real config bug, not a transient outage.
  if (( duration < MIN_RUNTIME )) && [[ -x "$HERE/export.sh" ]]; then
    echo "Attempt $attempt died in ${duration}s with code $rc and script is reachable — looks like a persistent error. Aborting (fix the underlying issue before retrying)."
    exit 2
  fi

  echo "Attempt $attempt exited with code $rc after ${duration}s. Sleeping ${RETRY_SLEEP}s before retry."
  sleep "$RETRY_SLEEP"
  attempt=$((attempt + 1))
done

echo "Gave up after $MAX_ATTEMPTS attempts."
exit 1
