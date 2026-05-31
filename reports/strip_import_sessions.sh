#!/bin/bash
# Strip ZKIND=1506 (PLGenericAlbumKindMomentImport) rows from a rebuilt Photos
# library before its first iCloud sync.
#
# Background: see reports/strip_import_sessions.md.
# In short: osxphotos -> photoscript -> AppleScript imports each create a
# fresh ImportSession-typed ZGENERICALBUM row (one per AppleScript import call).
# The rebuilt library has ~1 of these per asset, recreating the same
# CPLAlbumChange-enumeration pile that wedges iOS bootstrap on the old library.
# Library has never synced, so a local DELETE has no cloud-side conflict.
#
# DRY-RUN is the default. Pass --commit to actually mutate the library.
# Always pass --library if your path differs from the default.

set -euo pipefail

LIBRARY_DEFAULT="/Volumes/PhotoRebuild/prod-rebuild-photo-library.photoslibrary"
LIBRARY="$LIBRARY_DEFAULT"
COMMIT=0
SKIP_BACKUP=0
SKIP_VACUUM=0
ASSUME_YES=0

usage() {
    cat <<EOF
Usage: $0 [--library PATH] [--commit] [--skip-backup] [--skip-vacuum] [-y]

  --library PATH    Path to .photoslibrary bundle.
                    Default: $LIBRARY_DEFAULT
  --commit          Actually perform the delete. Without this flag the script
                    runs read-only and reports what WOULD be deleted.
  --skip-backup     Do not copy the database/ dir before mutating.
                    Only use if you have an external bundle backup already.
  --skip-vacuum     Skip the final VACUUM. (VACUUM rewrites the file; can take
                    a few minutes on an ~850 MB Photos.sqlite.)
  -y, --yes         Assume yes to all confirmation prompts.
  -h, --help        Show this help.
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --library) LIBRARY="$2"; shift 2 ;;
        --commit) COMMIT=1; shift ;;
        --skip-backup) SKIP_BACKUP=1; shift ;;
        --skip-vacuum) SKIP_VACUUM=1; shift ;;
        -y|--yes) ASSUME_YES=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) echo "Unknown arg: $1" >&2; usage; exit 2 ;;
    esac
done

DB="$LIBRARY/database/Photos.sqlite"
WAL="$DB-wal"
SHM="$DB-shm"
TS="$(date +%Y%m%d_%H%M%S)"
LOG_DIR="$(cd "$(dirname "$0")/.." && pwd)/logs"
LOG="$LOG_DIR/strip_import_sessions_${TS}.log"
mkdir -p "$LOG_DIR"

log() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

confirm() {
    local prompt="$1"
    if [[ "$ASSUME_YES" -eq 1 ]]; then
        log "$prompt -> auto-yes (-y)"
        return 0
    fi
    read -r -p "$prompt [y/N] " ans
    [[ "$ans" =~ ^[Yy]$ ]]
}

if [[ ! -f "$DB" ]]; then
    echo "Photos.sqlite not found at $DB" >&2
    exit 1
fi

log "Library:  $LIBRARY"
log "DB:       $DB"
log "Mode:     $([[ $COMMIT -eq 1 ]] && echo COMMIT || echo DRY-RUN)"
log "Log:      $LOG"

# ----- precondition: no writers -----
log ""
log "=== Precondition: writer check ==="
LSOF_OUT="$(lsof "$DB" "$WAL" "$SHM" 2>/dev/null || true)"
BAD_WRITERS="$(echo "$LSOF_OUT" | awk 'NR>1 && $4 ~ /w$/ {print $1, $2}' | sort -u || true)"
ALL_OPENERS="$(echo "$LSOF_OUT" | awk 'NR>1 {print $1}' | sort -u | tr '\n' ' ')"
log "Processes touching DB: ${ALL_OPENERS:-(none)}"

for proc in Photos photolibraryd photoanalysisd mediaanalysisd cloudphotod osxphotos; do
    if pgrep -x "$proc" > /dev/null 2>&1; then
        log "WARN: $proc is running"
        ANY_RUNNING=1
    fi
done

if [[ -n "${ANY_RUNNING:-}" || -n "$BAD_WRITERS" ]]; then
    log ""
    log "Photos writers detected. They MUST be stopped before --commit."
    log "Suggested:"
    log "  osascript -e 'tell application \"Photos\" to quit'"
    log "  killall photolibraryd photoanalysisd mediaanalysisd cloudphotod 2>/dev/null || true"
    log "  # then re-run this script"
    if [[ "$COMMIT" -eq 1 ]]; then
        echo "Refusing to --commit while writers are active." >&2
        exit 3
    fi
fi

# ----- precondition: rebuild not in progress -----
if pgrep -fl "osxphotos.*import\|bulk_import\.py\|rebuild\.sh" > /dev/null 2>&1; then
    log "WARN: rebuild process appears active"
    pgrep -fl "osxphotos.*import\|bulk_import\.py\|rebuild\.sh" | tee -a "$LOG"
    if [[ "$COMMIT" -eq 1 ]]; then
        echo "Refusing to --commit while a rebuild is in progress." >&2
        exit 3
    fi
fi

# ----- counts before -----
log ""
log "=== Counts before ==="
COUNT_1506="$(sqlite3 "file:$DB?mode=ro" "SELECT COUNT(*) FROM ZGENERICALBUM WHERE ZKIND=1506;")"
COUNT_ASSETS_LINKED="$(sqlite3 "file:$DB?mode=ro" "SELECT COUNT(*) FROM ZASSET WHERE ZIMPORTSESSION IN (SELECT Z_PK FROM ZGENERICALBUM WHERE ZKIND=1506);")"
TOTAL_ALBUMS="$(sqlite3 "file:$DB?mode=ro" "SELECT COUNT(*) FROM ZGENERICALBUM;")"
TOTAL_ASSETS="$(sqlite3 "file:$DB?mode=ro" "SELECT COUNT(*) FROM ZASSET;")"
log "ZKIND=1506 rows:                    $COUNT_1506"
log "ZASSET rows pointing to a 1506 row: $COUNT_ASSETS_LINKED"
log "Total ZGENERICALBUM rows:           $TOTAL_ALBUMS"
log "Total ZASSET rows:                  $TOTAL_ASSETS"

# safety check: anything pointing to a non-1506 album as its session?
NON_1506_SESSION="$(sqlite3 "file:$DB?mode=ro" "SELECT COUNT(*) FROM ZASSET a JOIN ZGENERICALBUM g ON a.ZIMPORTSESSION=g.Z_PK WHERE g.ZKIND != 1506;")"
log "ZASSET pointing to non-1506 session: $NON_1506_SESSION (expect 0)"
if [[ "$NON_1506_SESSION" != "0" ]]; then
    log "ABORT: some assets point to non-1506 sessions; investigate before --commit."
    exit 4
fi

# safety check: no join-table refs
JOIN_HITS="$(sqlite3 "file:$DB?mode=ro" "
  SELECT
    (SELECT COUNT(*) FROM Z_33ASSETS WHERE Z_33ALBUMS IN (SELECT Z_PK FROM ZGENERICALBUM WHERE ZKIND=1506))
    + (SELECT COUNT(*) FROM Z_32ALBUMLISTS WHERE Z_32ALBUMS IN (SELECT Z_PK FROM ZGENERICALBUM WHERE ZKIND=1506))
    + (SELECT COUNT(*) FROM Z_32KEYASSETS WHERE Z_32ALBUMSBEINGKEYASSETS IN (SELECT Z_PK FROM ZGENERICALBUM WHERE ZKIND=1506));
")"
log "Join-table rows referencing 1506 (Z_33ASSETS + Z_32ALBUMLISTS + Z_32KEYASSETS): $JOIN_HITS (expect 0)"
if [[ "$JOIN_HITS" != "0" ]]; then
    log "ABORT: join-table refs present; schema/state differs from analysis. Investigate before --commit."
    exit 4
fi

# safety check: cloud state
CLOUD_DIRTY="$(sqlite3 "file:$DB?mode=ro" "SELECT COUNT(*) FROM ZGENERICALBUM WHERE ZKIND=1506 AND (ZCLOUDGUID IS NOT NULL OR ZCLOUDLOCALSTATE != 0);")"
CLOUD_MASTERS="$(sqlite3 "file:$DB?mode=ro" "SELECT COUNT(*) FROM ZCLOUDMASTER;")"
log "1506 rows with cloud state set: $CLOUD_DIRTY"
log "ZCLOUDMASTER rows:               $CLOUD_MASTERS (expect 0 — library should not have synced yet)"
if [[ "$CLOUD_MASTERS" != "0" || "$CLOUD_DIRTY" != "0" ]]; then
    log "WARN: library appears to have cloud state. Cleanup is no longer safe — once cloud has tombstoned"
    log "      these record IDs, re-uploading a clean library is the right path, not local DELETE."
    if [[ "$COMMIT" -eq 1 ]]; then
        echo "Refusing to --commit on a library with cloud state." >&2
        exit 5
    fi
fi

if [[ "$COMMIT" -ne 1 ]]; then
    log ""
    log "DRY-RUN complete. Re-run with --commit to actually delete."
    exit 0
fi

# ----- backup -----
if [[ "$SKIP_BACKUP" -ne 1 ]]; then
    BACKUP="$LIBRARY/database.backup_pre_strip_${TS}"
    log ""
    log "=== Backing up database/ dir to: $BACKUP ==="
    if ! confirm "Proceed with backup?"; then
        log "Aborted at backup prompt."
        exit 1
    fi
    cp -a "$LIBRARY/database" "$BACKUP"
    log "Backup size: $(du -sh "$BACKUP" | awk '{print $1}')"
else
    log "Skipping backup (--skip-backup). You'd better have an external bundle copy."
    if ! confirm "Really skip backup?"; then exit 1; fi
fi

# ----- checkpoint, delete, vacuum -----
log ""
log "=== Final confirm ==="
log "About to DELETE $COUNT_1506 rows from ZGENERICALBUM (ZKIND=1506) and"
log "NULL ZIMPORTSESSION on $COUNT_ASSETS_LINKED ZASSET rows."
if ! confirm "Proceed?"; then
    log "Aborted at final prompt."
    exit 1
fi

log ""
log "=== Checkpoint WAL ==="
sqlite3 "$DB" "PRAGMA wal_checkpoint(TRUNCATE);" | tee -a "$LOG"

log ""
log "=== Running delete transaction ==="
sqlite3 "$DB" <<'SQL' | tee -a "$LOG"
BEGIN IMMEDIATE;
UPDATE ZASSET SET ZIMPORTSESSION = NULL
  WHERE ZIMPORTSESSION IN (SELECT Z_PK FROM ZGENERICALBUM WHERE ZKIND=1506);
SELECT 'assets_nulled=' || changes();
DELETE FROM ZGENERICALBUM WHERE ZKIND=1506;
SELECT 'albums_deleted=' || changes();
COMMIT;
SQL

log ""
log "=== Counts after ==="
log "ZKIND=1506 rows:    $(sqlite3 "$DB" 'SELECT COUNT(*) FROM ZGENERICALBUM WHERE ZKIND=1506;')"
log "Total ZGENERICALBUM: $(sqlite3 "$DB" 'SELECT COUNT(*) FROM ZGENERICALBUM;')"
log "Total ZASSET:        $(sqlite3 "$DB" 'SELECT COUNT(*) FROM ZASSET;')"
log "ZASSET ZIMPORTSESSION non-null: $(sqlite3 "$DB" 'SELECT COUNT(*) FROM ZASSET WHERE ZIMPORTSESSION IS NOT NULL;')"

if [[ "$SKIP_VACUUM" -ne 1 ]]; then
    log ""
    log "=== VACUUM ==="
    SIZE_BEFORE=$(du -h "$DB" | awk '{print $1}')
    sqlite3 "$DB" "VACUUM;" | tee -a "$LOG"
    SIZE_AFTER=$(du -h "$DB" | awk '{print $1}')
    log "Photos.sqlite size: $SIZE_BEFORE -> $SIZE_AFTER"
fi

log ""
log "=== Done ==="
log "Next step: open library in Photos.app and confirm:"
log "  - library opens cleanly"
log "  - Imports/Albums sidebar entries look reasonable"
log "  - no new ZKIND=1506 rows appear after open"
log "Verify after-open with:"
log "  sqlite3 \"$DB\" 'SELECT ZKIND,COUNT(*) FROM ZGENERICALBUM GROUP BY ZKIND ORDER BY ZKIND;'"
