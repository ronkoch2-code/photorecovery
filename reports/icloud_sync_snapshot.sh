#!/bin/bash
set -euo pipefail

LIB="${1:-/Volumes/Photos/Photos Library.photoslibrary}"
DB="$LIB/database/Photos.sqlite"
OUT_DIR="$(cd "$(dirname "$0")" && pwd)/icloud_sync_snapshots"
TS="$(date +%Y%m%d_%H%M%S)"
SNAP="$OUT_DIR/snap_$TS.tsv"
TMP="$(mktemp -t photos_snap.XXXXXX.sqlite)"
trap 'rm -f "$TMP" "$TMP-wal" "$TMP-shm"' EXIT

mkdir -p "$OUT_DIR"

# Use SQLite's online .backup so we get a consistent copy while Photos has the DB open.
sqlite3 "file:${DB// /%20}?mode=ro" ".backup '$TMP'" >/dev/null

{
  printf "timestamp\t%s\n" "$TS"
  printf "library\t%s\n" "$LIB"
  printf "sqlite_mtime\t%s\n" "$(stat -f %Sm -t %Y-%m-%dT%H:%M:%S "$DB")"

  sqlite3 -tabs "$TMP" <<'SQL'
SELECT 'asset_total', COUNT(*) FROM ZASSET;
SELECT 'asset_with_cloud_guid', COUNT(*) FROM ZASSET WHERE ZCLOUDASSETGUID IS NOT NULL;
SELECT 'asset_cloudlocalstate_' || COALESCE(ZCLOUDLOCALSTATE,'NULL'), COUNT(*) FROM ZASSET GROUP BY ZCLOUDLOCALSTATE;
SELECT 'iresource_total', COUNT(*) FROM ZINTERNALRESOURCE;
SELECT 'iresource_local_' || COALESCE(ZLOCALAVAILABILITY,'NULL') || '_remote_' || COALESCE(ZREMOTEAVAILABILITY,'NULL'), COUNT(*)
  FROM ZINTERNALRESOURCE GROUP BY ZLOCALAVAILABILITY, ZREMOTEAVAILABILITY ORDER BY 1;
SELECT 'upload_job_queue', COUNT(*) FROM ZASSETRESOURCEUPLOADJOB;
SELECT 'upload_job_request', COUNT(*) FROM ZASSETRESOURCEUPLOADJOBREQUEST;
SELECT 'gkv_' || ZKEY,
  COALESCE(
    CASE WHEN ZTYPE=4 THEN datetime(ZDATEVALUE+978307200,'unixepoch','localtime') END,
    CAST(ZINTEGERVALUE AS TEXT),
    ZSTRINGVALUE,
    CAST(ZBOOLVALUE AS TEXT),
    'null')
FROM ZGLOBALKEYVALUE
WHERE ZKEY IN ('CloudInitialUploadDate','CloudTrackerLastKnownCloudVersion',
               'CloudTrackerLastKnownTransactionNumber','CloudTrackerLastKnownTransactionStoreUUID',
               'RebuildCompleteDate','BackgroundJobServiceNeedsProcessing',
               'ImportedFileSystemAssetsDate');
SQL
} > "$SNAP"

echo "wrote $SNAP"

# If a previous snapshot exists, print a diff against the most recent one.
PREV="$(ls -1t "$OUT_DIR"/snap_*.tsv 2>/dev/null | sed -n '2p' || true)"
if [ -n "$PREV" ]; then
  echo
  echo "=== delta vs $(basename "$PREV") ==="
  diff -u "$PREV" "$SNAP" || true
fi
