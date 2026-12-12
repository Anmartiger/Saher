#!/bin/sh
# Rebuild the PDFs from the HTML sources (needs Chromium and internet for the fonts). Run from anywhere.
cd "$(dirname "$0")" || exit 1
[ $# -eq 0 ] && set -- technical-description.*.html data-source.*.html readme-art.html
for f in "$@"; do
  f=$(basename "$f")  # accept docs/x.html or x.html
  [ -f "$f" ] || continue
  if [ "$f" = readme-art.html ]; then  # README images: part name and height in CSS px (measured once)
    for ph in banner:211 arch:301 levels:277; do
      chromium --headless --disable-gpu --hide-scrollbars --force-device-scale-factor=2 --window-size=900,${ph#*:} \
        --virtual-time-budget=15000 --screenshot="$PWD/img/${ph%:*}.png" "file://$PWD/$f?${ph%:*}" 2>/dev/null && echo "built img/${ph%:*}.png"
    done
    continue
  fi
  chromium --headless --disable-gpu --no-pdf-header-footer --virtual-time-budget=15000 \
    --print-to-pdf="$PWD/${f%.html}.pdf" "file://$PWD/$f" 2>/dev/null && echo "built ${f%.html}.pdf"
done
