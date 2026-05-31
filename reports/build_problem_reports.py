#!/usr/bin/env python3
"""Build problem-photo reports from an osxphotos export CSV.

Outputs:
  - problem_photos_errors.csv    rows with error populated, with detected true format + action
  - problem_photos_missing.csv   rows with missing populated (mostly .mov not in iCloud)
  - fix_mismatched_extensions.sh dry-run-capable rename script for extension-mismatch cases
"""
import csv
import os
import re
import subprocess
import sys
from pathlib import Path

REPORT_DIR = Path(__file__).resolve().parent
SRC_CSV = Path("/Volumes/FS001/pythonscripts/photorecovery/logs/export_report_20260421_084103_regular.csv")

MIME_TO_EXT = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/heic": ".heic",
    "image/heif": ".heic",
    "image/tiff": ".tif",
    "image/webp": ".webp",
    "video/quicktime": ".mov",
    "video/mp4": ".mp4",
}


def detect_mime(path: str) -> str:
    if not os.path.exists(path):
        return ""
    try:
        out = subprocess.check_output(["file", "--mime-type", "-b", path], text=True).strip()
        return out
    except subprocess.CalledProcessError:
        return ""


def classify_error(msg: str) -> tuple[str, str]:
    """Return (category, action)."""
    m = re.search(r"Not a valid (\w+) \(looks more like a (\w+)\)", msg)
    if m:
        declared, actual = m.group(1).upper(), m.group(2).upper()
        return (f"mislabel:{declared}->{actual}", "rename_to_true_ext")
    if "Truncated InteropIFD" in msg:
        return ("corrupt_exif:Truncated_InteropIFD", "strip_and_rewrite_exif")
    if "Truncated ExifIFD" in msg:
        return ("corrupt_exif:Truncated_ExifIFD", "strip_and_rewrite_exif")
    return ("other", "manual_review")


def main() -> int:
    errors = []
    missing = []
    with SRC_CSV.open(newline="", encoding="utf-8") as f:
        r = csv.DictReader(f)
        for row in r:
            if row.get("error", "").strip():
                errors.append(row)
            if row.get("missing", "").strip() not in ("", "False", "0"):
                missing.append(row)

    # --- errors report ---
    err_out = REPORT_DIR / "problem_photos_errors.csv"
    rename_rows = []
    with err_out.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["filename", "category", "action", "declared_ext", "detected_mime",
                    "true_ext", "error_reason", "xmp_sidecar_present"])
        for row in errors:
            fn = row["filename"]
            category, action = classify_error(row["error"])
            declared_ext = os.path.splitext(fn)[1].lower()
            mime = detect_mime(fn)
            true_ext = MIME_TO_EXT.get(mime, "")
            xmp_present = os.path.exists(fn + ".xmp")
            w.writerow([fn, category, action, declared_ext, mime, true_ext,
                        row["error"][:200], xmp_present])
            if action == "rename_to_true_ext" and true_ext and true_ext != declared_ext:
                rename_rows.append((fn, true_ext, xmp_present))

    # --- missing report ---
    mis_out = REPORT_DIR / "problem_photos_missing.csv"
    with mis_out.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["filename", "year", "month", "extension", "is_edited"])
        for row in missing:
            fn = row["filename"]
            m = re.search(r"/full_extraction/(\d{4})/([^/]+)/", fn)
            year = m.group(1) if m else ""
            month = m.group(2) if m else ""
            ext = os.path.splitext(fn)[1].lower()
            is_edited = "_edited" in fn
            w.writerow([fn, year, month, ext, is_edited])

    # --- rename script ---
    script = REPORT_DIR / "fix_mismatched_extensions.sh"
    with script.open("w") as f:
        f.write("#!/bin/bash\n")
        f.write("# Rename extension-mismatched files to match their true magic-byte format.\n")
        f.write("# Usage: ./fix_mismatched_extensions.sh          # dry-run (default)\n")
        f.write("#        ./fix_mismatched_extensions.sh --apply  # actually rename\n\n")
        f.write('APPLY=0\n')
        f.write('[ "$1" = "--apply" ] && APPLY=1\n\n')
        f.write('renamed=0; skipped=0\n\n')
        for src, true_ext, xmp in rename_rows:
            base, _ = os.path.splitext(src)
            dst = base + true_ext
            f.write(f'# --- {os.path.basename(src)} -> {os.path.basename(dst)}\n')
            f.write(f'src={src!r}\n')
            f.write(f'dst={dst!r}\n')
            f.write('if [ -e "$dst" ]; then\n')
            f.write('  echo "SKIP  (dst exists): $dst"\n')
            f.write('  skipped=$((skipped+1))\n')
            f.write('elif [ ! -f "$src" ]; then\n')
            f.write('  echo "SKIP  (src missing): $src"\n')
            f.write('  skipped=$((skipped+1))\n')
            f.write('else\n')
            f.write('  echo "RENAME $src -> $dst"\n')
            f.write('  if [ $APPLY -eq 1 ]; then\n')
            f.write('    mv -n "$src" "$dst"\n')
            if xmp:
                f.write('    [ -f "$src.xmp" ] && mv -n "$src.xmp" "$dst.xmp"\n')
            f.write('  fi\n')
            f.write('  renamed=$((renamed+1))\n')
            f.write('fi\n\n')
        f.write('echo ""\n')
        f.write('if [ $APPLY -eq 1 ]; then\n')
        f.write('  echo "Applied: $renamed renamed, $skipped skipped"\n')
        f.write('else\n')
        f.write('  echo "Dry-run: $renamed would be renamed, $skipped would be skipped"\n')
        f.write('  echo "Re-run with --apply to execute."\n')
        f.write('fi\n')
    script.chmod(0o755)

    print(f"Wrote {err_out}  ({len(errors)} rows)")
    print(f"Wrote {mis_out} ({len(missing)} rows)")
    print(f"Wrote {script} ({len(rename_rows)} rename candidates)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
