#!/bin/sh
# Rebuild the PDFs from the HTML sources (needs Chromium and internet for the fonts). Run from anywhere.
cd "$(dirname "$0")" || exit 1
[ $# -eq 0 ] && set -- *.html
for f in "$@"; do
  [ -f "$f" ] || continue
  chromium --headless --disable-gpu --no-pdf-header-footer --virtual-time-budget=15000 \
    --print-to-pdf="$PWD/${f%.html}.pdf" "file://$PWD/$f" 2>/dev/null && echo "built ${f%.html}.pdf"
done
