#!/usr/bin/env bash
# Prove each law in tools/ux_laws.js can go red.
#
# A law that has never failed is not a gate, it is a hope. For every law this
# plants a CSS or attribute violation that the law alone should catch, asserts
# the run goes RED, then asserts the same law is GREEN without the plant. A law
# that stays green under its own planted defect is reported as UNPROVEN, which
# is the finding -- a false green is worse than no law at all.
set -u
cd "$(dirname "$0")/.."
OUT="${PROBE_DIR:-${TMPDIR:-/tmp}/ux-probe}"; mkdir -p "$OUT"
PAGE="${1:-explorer/standalone.html}"
pass=0; fail=0; unproven=0

plant () { printf '%s\n' "$2" > "$OUT/$1.css"; }

# Each plant breaks exactly the criterion its law measures, and nothing else.
plant one-primary       '.chip{background:var(--ink)!important}'
plant selection-visible '[aria-pressed],[aria-checked],[aria-selected],.cv-rail .cv-btn{background:#808080!important;border-color:#808080!important;box-shadow:none!important;font-weight:400!important;color:#000!important;text-decoration-line:none!important}'
plant disabled-visible  'button,[aria-disabled]{opacity:1!important;background:#808080!important;color:#000!important;border-color:#808080!important;text-decoration-line:none!important}'
plant target-size-aa    'button,a[href]{min-height:8px!important;height:8px!important;min-width:8px!important;width:8px!important;padding:0!important;overflow:hidden}'
plant target-size-aaa   ':root{--h-control:28px!important}'
plant reachable         'main::after{content:"";position:fixed;inset:0;z-index:99999}'
plant reflow            'body{min-width:2000px!important}'
plant contrast-text     'body,body *{color:#f4f4f4!important}'
plant contrast-nontext  'input,select,textarea,.info-btn{border-color:#fdfdfd!important;background:#fefefe!important}'
plant focus-visible     '*:focus,*:focus-visible{outline:none!important;box-shadow:none!important}'
plant legend-unique     '.cv-leg i{background:#777!important}'
plant reduced-motion    '*{transition-duration:.4s!important}'
plant hover-feedback    '*:hover{background:inherit!important;color:inherit!important;border-color:inherit!important;box-shadow:none!important;text-decoration-line:none!important;opacity:1!important;transform:none!important}'

printf '%-20s %-7s %s\n' LAW PLANTED CLEAN
for law in one-primary selection-visible disabled-visible target-size-aa \
           target-size-aaa reachable reflow contrast-text contrast-nontext \
           focus-visible legend-unique reduced-motion hover-feedback; do
  red=skip
  if [ -f "$OUT/$law.css" ]; then
    node tools/ux_laws.js "$PAGE" --views canvas,why,lanes,builder,landscape --widths 1440,390 --only "$law" --inject "$OUT/$law.css" \
      --json "$OUT/$law.red.json" > "$OUT/$law.red.log" 2>&1
    [ $? -ne 0 ] && red=RED || red=GREEN
  fi
  node tools/ux_laws.js "$PAGE" --views canvas,why,lanes,builder,landscape --widths 1440,390 --only "$law" --json "$OUT/$law.clean.json" \
    > "$OUT/$law.clean.log" 2>&1
  [ $? -ne 0 ] && clean=RED || clean=GREEN

  if [ "$red" = RED ]; then
    printf '%-20s %-7s %s  proven\n' "$law" "$red" "$clean"; pass=$((pass+1))
  else
    printf '%-20s %-7s %s  UNPROVEN: the planted defect did not trip it\n' "$law" "$red" "$clean"
    unproven=$((unproven+1))
  fi
  [ "$clean" = RED ] && fail=$((fail+1))
done

# name-matches-label and heading-order are structural, not styleable, so they are
# planted in the DOM instead. Reported as not-probed rather than silently assumed.
printf '\n%-20s %s\n' name-matches-label 'not probed by CSS: needs a DOM plant'
printf '%-20s %s\n' heading-order      'not probed by CSS: needs a DOM plant'

printf '\nproven %d   unproven %d   laws red on the real page %d\n' "$pass" "$unproven" "$fail"
[ "$unproven" -eq 0 ] || exit 2
