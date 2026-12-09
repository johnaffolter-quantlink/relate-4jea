#!/bin/sh
# Build an unpacked Chrome extension in ${1:-dist/extension}. Load it via chrome://extensions > Load unpacked.
# Optional 2nd arg: pack id (law|finance|health|all). Default all.
set -e
cd "$(dirname "$0")/.."; out="${1:-dist/extension}"; pack="${2:-all}"
rm -rf "$out"; mkdir -p "$out/packs"
cp plugins/extension/* "$out/"; cp plugins/sovctx-plugin.js "$out/"; cp -r plugins/manifests "$out/manifests"; cp plugins/parts.json "$out/parts.json"
cp "plugins/packs/$pack.json" "$out/packs/all.json"
python3 - "$out/packs/all.json" <<'PY'
import json,sys;p=json.load(open(sys.argv[1]));p["app"]="../app.html";json.dump(p,open(sys.argv[1],"w"),indent=1)
PY
cp explorer/standalone.html "$out/app.html"
echo "built $out (pack: $pack)"
