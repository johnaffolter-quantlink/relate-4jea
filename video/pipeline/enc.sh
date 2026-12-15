#!/bin/bash
# usage: enc.sh in.webm out.mp4 [marks.json]  (trims loading screen; optional eased zoom-ins in post; 1080p30 h264)
set -euo pipefail
in=$1; out=$2; marks=${3:-}; FR=$(mktemp -d); HERE=$(cd "$(dirname "$0")" && pwd)
ffmpeg -loglevel error -y -i "$in" -vf "fps=4,scale=64:-1,format=gray" "$FR/%04d.png"
ss=$(FR=$FR python3 - <<'PY'
import os,glob
from PIL import Image,ImageStat
for i,f in enumerate(sorted(glob.glob(os.environ['FR']+'/*.png'))):
    if ImageStat.Stat(Image.open(f)).mean[0]<40: print(max(0,i/4-0.3)); break
else: print(0)
PY
)
vf="fps=30,scale=1920:1080:flags=lanczos"
if [ -n "$marks" ] && [ -f "$marks" ]; then vf="$vf,$(python3 "$HERE/zoom.py" "$marks")"; fi
ffmpeg -loglevel error -y -ss "$ss" -i "$in" -vf "$vf" -c:v libx264 -preset slow -crf 17 -pix_fmt yuv420p -movflags +faststart -an "$out"
rm -rf "$FR"
