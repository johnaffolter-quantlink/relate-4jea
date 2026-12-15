#!/bin/bash
# One command: record the demo from any main. usage: make-demo.sh [git-ref=main] [out-dir]
# needs: git, node + playwright at /opt/node-tools, /usr/bin/google-chrome, ffmpeg, python3 + pillow
set -euo pipefail
REF=${1:-main}; OUT=${2:-./video}
HERE=$(cd "$(dirname "$0")" && pwd); W=$(mktemp -d)
git clone -q --depth 1 --branch "$REF" https://github.com/johnaffolter-quantlink/relate-4jea "$W/repo" 2>/dev/null || { git clone -q https://github.com/johnaffolter-quantlink/relate-4jea "$W/repo"; git -C "$W/repo" checkout -q "$REF"; }
SHA=$(git -C "$W/repo" rev-parse --short HEAD)
cp "$W/repo/explorer/standalone.html" "$W/app.html"
mkdir -p "$W/rec"; cp "$HERE/term.json" "$W/"; cp "$HERE/rec2.js" "$W/rec2.js"
node "$W/rec2.js" "$W/app.html" "$W/rec"
cp "$HERE/enc.sh" "$W/enc.sh"; chmod +x "$W/enc.sh"
cp "$HERE/zoom.py" "$W/zoom.py"; "$W/enc.sh" "$W"/rec/*.webm "$OUT/relate-demo-$SHA.mp4" "$W/rec/marks.json"
echo "wrote $OUT/relate-demo-$SHA.mp4 (build $SHA)"
