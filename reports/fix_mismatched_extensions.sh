#!/bin/bash
# Rename extension-mismatched files to match their true magic-byte format.
# Usage: ./fix_mismatched_extensions.sh          # dry-run (default)
#        ./fix_mismatched_extensions.sh --apply  # actually rename

APPLY=0
[ "$1" = "--apply" ] && APPLY=1

renamed=0; skipped=0

# --- manhattan.jpg -> manhattan.gif
src='/Volumes/FS001/Photos Backup/full_extraction/2006/December/_no_album/manhattan.jpg'
dst='/Volumes/FS001/Photos Backup/full_extraction/2006/December/_no_album/manhattan.gif'
if [ -e "$dst" ]; then
  echo "SKIP  (dst exists): $dst"
  skipped=$((skipped+1))
elif [ ! -f "$src" ]; then
  echo "SKIP  (src missing): $src"
  skipped=$((skipped+1))
else
  echo "RENAME $src -> $dst"
  if [ $APPLY -eq 1 ]; then
    mv -n "$src" "$dst"
    [ -f "$src.xmp" ] && mv -n "$src.xmp" "$dst.xmp"
  fi
  renamed=$((renamed+1))
fi

# --- hmm.jpg -> hmm.png
src='/Volumes/FS001/Photos Backup/full_extraction/2013/October/_no_album/hmm.jpg'
dst='/Volumes/FS001/Photos Backup/full_extraction/2013/October/_no_album/hmm.png'
if [ -e "$dst" ]; then
  echo "SKIP  (dst exists): $dst"
  skipped=$((skipped+1))
elif [ ! -f "$src" ]; then
  echo "SKIP  (src missing): $src"
  skipped=$((skipped+1))
else
  echo "RENAME $src -> $dst"
  if [ $APPLY -eq 1 ]; then
    mv -n "$src" "$dst"
    [ -f "$src.xmp" ] && mv -n "$src.xmp" "$dst.xmp"
  fi
  renamed=$((renamed+1))
fi

# --- pastedImagebase640.png -> pastedImagebase640.jpg
src='/Volumes/FS001/Photos Backup/full_extraction/2020/September/_no_album/pastedImagebase640.png'
dst='/Volumes/FS001/Photos Backup/full_extraction/2020/September/_no_album/pastedImagebase640.jpg'
if [ -e "$dst" ]; then
  echo "SKIP  (dst exists): $dst"
  skipped=$((skipped+1))
elif [ ! -f "$src" ]; then
  echo "SKIP  (src missing): $src"
  skipped=$((skipped+1))
else
  echo "RENAME $src -> $dst"
  if [ $APPLY -eq 1 ]; then
    mv -n "$src" "$dst"
    [ -f "$src.xmp" ] && mv -n "$src.xmp" "$dst.xmp"
  fi
  renamed=$((renamed+1))
fi

# --- Screenshot 2021-10-06 at 11.12.55.png -> Screenshot 2021-10-06 at 11.12.55.jpg
src='/Volumes/FS001/Photos Backup/full_extraction/2021/October/_no_album/Screenshot 2021-10-06 at 11.12.55.png'
dst='/Volumes/FS001/Photos Backup/full_extraction/2021/October/_no_album/Screenshot 2021-10-06 at 11.12.55.jpg'
if [ -e "$dst" ]; then
  echo "SKIP  (dst exists): $dst"
  skipped=$((skipped+1))
elif [ ! -f "$src" ]; then
  echo "SKIP  (src missing): $src"
  skipped=$((skipped+1))
else
  echo "RENAME $src -> $dst"
  if [ $APPLY -eq 1 ]; then
    mv -n "$src" "$dst"
    [ -f "$src.xmp" ] && mv -n "$src.xmp" "$dst.xmp"
  fi
  renamed=$((renamed+1))
fi

# --- 1934 3c Mothers of America, Flat Plate for sale at Mystic Stamp Company.png -> 1934 3c Mothers of America, Flat Plate for sale at Mystic Stamp Company.jpg
src='/Volumes/FS001/Photos Backup/full_extraction/2021/October/_no_album/1934 3c Mothers of America, Flat Plate for sale at Mystic Stamp Company.png'
dst='/Volumes/FS001/Photos Backup/full_extraction/2021/October/_no_album/1934 3c Mothers of America, Flat Plate for sale at Mystic Stamp Company.jpg'
if [ -e "$dst" ]; then
  echo "SKIP  (dst exists): $dst"
  skipped=$((skipped+1))
elif [ ! -f "$src" ]; then
  echo "SKIP  (src missing): $src"
  skipped=$((skipped+1))
else
  echo "RENAME $src -> $dst"
  if [ $APPLY -eq 1 ]; then
    mv -n "$src" "$dst"
    [ -f "$src.xmp" ] && mv -n "$src.xmp" "$dst.xmp"
  fi
  renamed=$((renamed+1))
fi

# --- RenderedImage.HEIC -> RenderedImage.jpg
src='/Volumes/FS001/Photos Backup/full_extraction/2022/April/_no_album/RenderedImage.HEIC'
dst='/Volumes/FS001/Photos Backup/full_extraction/2022/April/_no_album/RenderedImage.jpg'
if [ -e "$dst" ]; then
  echo "SKIP  (dst exists): $dst"
  skipped=$((skipped+1))
elif [ ! -f "$src" ]; then
  echo "SKIP  (src missing): $src"
  skipped=$((skipped+1))
else
  echo "RENAME $src -> $dst"
  if [ $APPLY -eq 1 ]; then
    mv -n "$src" "$dst"
    [ -f "$src.xmp" ] && mv -n "$src.xmp" "$dst.xmp"
  fi
  renamed=$((renamed+1))
fi

# --- IMG_0021.HEIC -> IMG_0021.jpg
src='/Volumes/FS001/Photos Backup/full_extraction/2022/August/_no_album/IMG_0021.HEIC'
dst='/Volumes/FS001/Photos Backup/full_extraction/2022/August/_no_album/IMG_0021.jpg'
if [ -e "$dst" ]; then
  echo "SKIP  (dst exists): $dst"
  skipped=$((skipped+1))
elif [ ! -f "$src" ]; then
  echo "SKIP  (src missing): $src"
  skipped=$((skipped+1))
else
  echo "RENAME $src -> $dst"
  if [ $APPLY -eq 1 ]; then
    mv -n "$src" "$dst"
    [ -f "$src.xmp" ] && mv -n "$src.xmp" "$dst.xmp"
  fi
  renamed=$((renamed+1))
fi

# --- IMG_0022.HEIC -> IMG_0022.jpg
src='/Volumes/FS001/Photos Backup/full_extraction/2022/August/_no_album/IMG_0022.HEIC'
dst='/Volumes/FS001/Photos Backup/full_extraction/2022/August/_no_album/IMG_0022.jpg'
if [ -e "$dst" ]; then
  echo "SKIP  (dst exists): $dst"
  skipped=$((skipped+1))
elif [ ! -f "$src" ]; then
  echo "SKIP  (src missing): $src"
  skipped=$((skipped+1))
else
  echo "RENAME $src -> $dst"
  if [ $APPLY -eq 1 ]; then
    mv -n "$src" "$dst"
    [ -f "$src.xmp" ] && mv -n "$src.xmp" "$dst.xmp"
  fi
  renamed=$((renamed+1))
fi

# --- IMG_1591 (1).HEIC -> IMG_1591 (1).jpg
src='/Volumes/FS001/Photos Backup/full_extraction/2022/August/_no_album/IMG_1591 (1).HEIC'
dst='/Volumes/FS001/Photos Backup/full_extraction/2022/August/_no_album/IMG_1591 (1).jpg'
if [ -e "$dst" ]; then
  echo "SKIP  (dst exists): $dst"
  skipped=$((skipped+1))
elif [ ! -f "$src" ]; then
  echo "SKIP  (src missing): $src"
  skipped=$((skipped+1))
else
  echo "RENAME $src -> $dst"
  if [ $APPLY -eq 1 ]; then
    mv -n "$src" "$dst"
    [ -f "$src.xmp" ] && mv -n "$src.xmp" "$dst.xmp"
  fi
  renamed=$((renamed+1))
fi

# --- IMG_0185.HEIC -> IMG_0185.jpg
src='/Volumes/FS001/Photos Backup/full_extraction/2023/March/_no_album/IMG_0185.HEIC'
dst='/Volumes/FS001/Photos Backup/full_extraction/2023/March/_no_album/IMG_0185.jpg'
if [ -e "$dst" ]; then
  echo "SKIP  (dst exists): $dst"
  skipped=$((skipped+1))
elif [ ! -f "$src" ]; then
  echo "SKIP  (src missing): $src"
  skipped=$((skipped+1))
else
  echo "RENAME $src -> $dst"
  if [ $APPLY -eq 1 ]; then
    mv -n "$src" "$dst"
    [ -f "$src.xmp" ] && mv -n "$src.xmp" "$dst.xmp"
  fi
  renamed=$((renamed+1))
fi

# --- IMG_0186.HEIC -> IMG_0186.jpg
src='/Volumes/FS001/Photos Backup/full_extraction/2023/March/_no_album/IMG_0186.HEIC'
dst='/Volumes/FS001/Photos Backup/full_extraction/2023/March/_no_album/IMG_0186.jpg'
if [ -e "$dst" ]; then
  echo "SKIP  (dst exists): $dst"
  skipped=$((skipped+1))
elif [ ! -f "$src" ]; then
  echo "SKIP  (src missing): $src"
  skipped=$((skipped+1))
else
  echo "RENAME $src -> $dst"
  if [ $APPLY -eq 1 ]; then
    mv -n "$src" "$dst"
    [ -f "$src.xmp" ] && mv -n "$src.xmp" "$dst.xmp"
  fi
  renamed=$((renamed+1))
fi

# --- IMG_0190.HEIC -> IMG_0190.jpg
src='/Volumes/FS001/Photos Backup/full_extraction/2023/March/_no_album/IMG_0190.HEIC'
dst='/Volumes/FS001/Photos Backup/full_extraction/2023/March/_no_album/IMG_0190.jpg'
if [ -e "$dst" ]; then
  echo "SKIP  (dst exists): $dst"
  skipped=$((skipped+1))
elif [ ! -f "$src" ]; then
  echo "SKIP  (src missing): $src"
  skipped=$((skipped+1))
else
  echo "RENAME $src -> $dst"
  if [ $APPLY -eq 1 ]; then
    mv -n "$src" "$dst"
    [ -f "$src.xmp" ] && mv -n "$src.xmp" "$dst.xmp"
  fi
  renamed=$((renamed+1))
fi

# --- IMG_0192.HEIC -> IMG_0192.jpg
src='/Volumes/FS001/Photos Backup/full_extraction/2023/March/_no_album/IMG_0192.HEIC'
dst='/Volumes/FS001/Photos Backup/full_extraction/2023/March/_no_album/IMG_0192.jpg'
if [ -e "$dst" ]; then
  echo "SKIP  (dst exists): $dst"
  skipped=$((skipped+1))
elif [ ! -f "$src" ]; then
  echo "SKIP  (src missing): $src"
  skipped=$((skipped+1))
else
  echo "RENAME $src -> $dst"
  if [ $APPLY -eq 1 ]; then
    mv -n "$src" "$dst"
    [ -f "$src.xmp" ] && mv -n "$src.xmp" "$dst.xmp"
  fi
  renamed=$((renamed+1))
fi

# --- IMG_4802 (1).HEIC -> IMG_4802 (1).jpg
src='/Volumes/FS001/Photos Backup/full_extraction/2024/January/_no_album/IMG_4802 (1).HEIC'
dst='/Volumes/FS001/Photos Backup/full_extraction/2024/January/_no_album/IMG_4802 (1).jpg'
if [ -e "$dst" ]; then
  echo "SKIP  (dst exists): $dst"
  skipped=$((skipped+1))
elif [ ! -f "$src" ]; then
  echo "SKIP  (src missing): $src"
  skipped=$((skipped+1))
else
  echo "RENAME $src -> $dst"
  if [ $APPLY -eq 1 ]; then
    mv -n "$src" "$dst"
    [ -f "$src.xmp" ] && mv -n "$src.xmp" "$dst.xmp"
  fi
  renamed=$((renamed+1))
fi

# --- IMG_4815 (1).HEIC -> IMG_4815 (1).jpg
src='/Volumes/FS001/Photos Backup/full_extraction/2024/January/_no_album/IMG_4815 (1).HEIC'
dst='/Volumes/FS001/Photos Backup/full_extraction/2024/January/_no_album/IMG_4815 (1).jpg'
if [ -e "$dst" ]; then
  echo "SKIP  (dst exists): $dst"
  skipped=$((skipped+1))
elif [ ! -f "$src" ]; then
  echo "SKIP  (src missing): $src"
  skipped=$((skipped+1))
else
  echo "RENAME $src -> $dst"
  if [ $APPLY -eq 1 ]; then
    mv -n "$src" "$dst"
    [ -f "$src.xmp" ] && mv -n "$src.xmp" "$dst.xmp"
  fi
  renamed=$((renamed+1))
fi

# --- IMG_1207_edited (1).heic -> IMG_1207_edited (1).jpg
src='/Volumes/FS001/Photos Backup/full_extraction/2025/May/_no_album/IMG_1207_edited (1).heic'
dst='/Volumes/FS001/Photos Backup/full_extraction/2025/May/_no_album/IMG_1207_edited (1).jpg'
if [ -e "$dst" ]; then
  echo "SKIP  (dst exists): $dst"
  skipped=$((skipped+1))
elif [ ! -f "$src" ]; then
  echo "SKIP  (src missing): $src"
  skipped=$((skipped+1))
else
  echo "RENAME $src -> $dst"
  if [ $APPLY -eq 1 ]; then
    mv -n "$src" "$dst"
    [ -f "$src.xmp" ] && mv -n "$src.xmp" "$dst.xmp"
  fi
  renamed=$((renamed+1))
fi

echo ""
if [ $APPLY -eq 1 ]; then
  echo "Applied: $renamed renamed, $skipped skipped"
else
  echo "Dry-run: $renamed would be renamed, $skipped would be skipped"
  echo "Re-run with --apply to execute."
fi
