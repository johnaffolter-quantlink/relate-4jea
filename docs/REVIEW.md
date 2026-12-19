# Rendered review: what five seats measured, and what is left

One index for the design review of 2026-12-19. It exists because the evidence was
spread across five independent reviewers, three detector runs and about 170
screenshots, and nothing tied a finding to the measurement that produced it or to
the gate that would catch it again.

Every row here was measured on the rendered page. Where a seat's claim did not
survive re-measurement, that is recorded as the finding, because a review that
only records confirmations is a review that cannot be trusted.

## Evidence

| Seat | Screenshots | Machine record | Scope |
|---|---|---|---|
| Lead (hierarchy) | 24 | `agent-lead/m.json` | 5 views, desktop + mobile, both themes |
| Interaction (states) | 27 | `agent-interaction/probe{,2,3}.json` | click, hover, focus, selection, disabled |
| Information (marks) | 31 | `agent-infoviz/{colors,canvas1440,cross_*}.json` | edges, legends, truncation, colour vision |
| Responsive (breakpoints) | 18 | `agent-responsive/out{1,5}.json` | 320–1440, portrait + landscape |
| System (tokens, gates) | 1 | — | token ramps, gate blind spots |
| Mine (before/after) | 69 | `laws/full.json`, `ux-after.json` | detector laws across 30 view states |

Screenshots live under the session scratchpad and are not committed; the machine
records and this index are what survive. The scratchpad is cleared on a reboot,
so anything still needed after this session has to be re-rendered from the page,
which is cheap and deterministic.

## Graded, highest damage first

Grade is what the defect costs a person, not which seat found it or how long it
takes to fix.

### A. The core claim on the canvas cannot be decoded

The canvas draws a red edge to mean a support has gone stale. Measured:

- the stroke colours are JavaScript literals, `stale ? '#8E2A1E' : '#9aa3b2'`,
  not tokens, so dark mode renders the red at **2.11:1** against its background;
- there is no legend, no `<title>`, no accessible name, and `pointer-events:none`;
- grey carries two separate facts at once — "not stale" and "no data" — so the
  absence of red is not readable as a statement either way;
- the one sentence that explains red describes **card fill**, while the only red
  drawn is an **edge stroke**.

A person cannot learn what red means from the view that uses it. Gate:
`contrast-nontext` covers the ratio; the legend and the name need a new one.

### B. An explanatory overlay that is never drawn

`paintCard` is exported from `explorer/workspace.js` and **nothing calls it**
(confirmed by grep, and by 0 of 10 cards carrying `data-ov`). Every channel it
owns — `--ov`, `data-ov`, `.tone-*`, `.locked`, `.collapsed`, `.link-from`, the
run badge — is dead CSS. The "Stale supports" control is therefore a no-op, and
the sentence explaining it describes behaviour the page does not have.

This is worse than a missing feature: the interface asserts a capability it does
not possess. Either wire it or remove the control and its sentence.

### C. Nine controls announce a name that does not contain their label

WCAG 2.5.3. Measured 98 rows over 9 distinct controls, including:

| Visible | Announced | Effect |
|---|---|---|
| `73%` | "Reset zoom to 100%" | speech input "click 73%" does not reach it |
| `Pointer` | "Select and drag cards V" | same |
| `Connect` | "Drag from one card to another to link them C" | same |
| `Format` | "Colour or collapse the selected cards" | same |

The pattern is one mistake repeated: `aria-label` was written as a *description*,
shortcut included, rather than as the control's *name*. The fix is for the name to
begin with the visible text and the description to move to `title` or
`aria-description`. Gate: `name-matches-label`, red today.

### D. Form fields whose boundary is close to invisible

WCAG 1.4.11 asks 3:1 of whatever identifies a control. Measured, light theme:

| Control | Ratio | Needs |
|---|---|---|
| `input#wy-s` (search) | **1.04:1** | 3:1 |
| `select#view-select` | 1.29:1 | 3:1 |
| `button.info-btn` (icon only) | 1.29:1 | 3:1 |
| `input#cv-q`, `input#door-q` | 1.35:1 | 3:1 |

A field at 1.04:1 is not visually a field. Text-labelled tabs were measured at
1.29:1 as well and are **excluded**, because 1.4.11 exempts what another means
already conveys and a tab carries its own label. Gate: `contrast-nontext`.

### E. Seven controls break the 44px promise, all outside `main`

`docs/UX.md` line 6 promises 44px targets on coarse pointers. Measured on a touch
viewport: `#nav-toggle` 95×32, `.sov-find` 36×32, `#gear` 32×32, `#dbar-b` 358×37,
`#ls-fit`, `.info-btn`, `.bd-chip`. Every one sits outside `main`, which is
exactly where the earlier check did not look — it scoped itself to
`main button:not(.lnk), main select, #nav button`.

The 24px floor of WCAG 2.5.8, with its spacing exception implemented, passes
everywhere. So this is a failure against our own written promise, not against the
AA criterion. Gate: `target-size-aaa` red, `target-size-aa` green.

### F. No visible h1 at 390px on any view

WCAG 1.3.1. Measured 0 visible `h1` on all six views at 390 and 320 CSS px, one at
1440. The mobile layout drops the page's own name. Gate: `heading-order`.

### G. The header overlaps itself between 701 and 800px

`#nav-toggle` lands 70.3px inside `.sov-find`, so a tap meant for search opens the
menu. Cause: two media queries, one at 700 and one at 800, that have to agree and
do not. Not yet covered by a gate — the detector's width set skips that band,
which is itself a finding.

### H. The builder's bar chart truncates by counting characters

10 of 10 category labels are cut by `L.length > 11` rather than by measured width,
6 of 10 are then no longer unique, 3 of 10 value labels are clipped — bar 1's "33"
is 100% invisible — and 20% of the longest bar is cut off. A chart whose
categories are not distinguishable is not a chart.

### I. Lane colours collapse for common colour vision

Dark red against grey measures ΔE 5.6–6.6 under protanopia and deuteranopia and
2.64 in greyscale. The status is carried by hue alone, so for a substantial
fraction of people the lanes carry no status.

### J. Two legend entries painted the same colour

`geo` (428) and `other` (69) are both `rgb(93, 107, 133)` on the landscape legend,
in every theme and at every width. Gate: `legend-unique`, red today — and it was
green until the selector was corrected, see below.

## Claims that did not survive re-measurement

Recorded because they were believed, acted on, or written into a commit message.

1. **"My spacing commit caused 147 overlapping lane ticks."** False. The same 623
   overlap findings appear on the pre-change build `9416a21`. They were never a
   regression; they are the data — marks sharing a date share a pixel. The law
   was wrong, not the page.
2. **"The control-height token means no component rule can outrank it."** False,
   and it is in the message of commit `56e5eb4`. Re-injecting
   `.cv-rail .cv-btn{min-height:28px}` still wins: a token makes the *value*
   follow pointer type and does nothing about specificity. Only `body.compact`
   protects the rail today. To be corrected on the pull request.
3. **"Selection is invisible in three groups."** No longer true. The lanes filter
   now measures bg 240 vs 255, an ink border against `#dedede`, a 2px inset rule
   and weight 500 against 400. The seat measured the pre-fix page.
4. **"`overflow-wrap:break-word` fixed the 320px overflow."** It did not reduce
   min-content width at all; only `anywhere` did, 437px to 193px.

## The gates, and which of them are real

A law that has never failed is a hope, not a gate. `tools/ux_laws_probe.sh`
plants a violation for each law and asserts it goes red.

| Law | Standard | On the page | Planted defect | Verdict |
|---|---|---|---|---|
| `one-primary` | house rule | green | RED | proven |
| `selection-visible` | house rule | green | RED | proven |
| `disabled-visible` | house rule | green | RED | proven |
| `target-size-aa` | WCAG 2.5.8 | green | RED | proven |
| `target-size-aaa` | WCAG 2.5.5 | **73** | RED | proven |
| `reachable` | house rule | **3** | RED | proven |
| `reflow` | WCAG 1.4.10 | green | RED | proven |
| `contrast-text` | WCAG 1.4.3 | green | RED | proven |
| `contrast-nontext` | WCAG 1.4.11 | **43** | RED | proven |
| `focus-visible` | WCAG 2.4.7 | green | RED | proven |
| `name-matches-label` | WCAG 2.5.3 | **98** | — | needs a DOM plant |
| `heading-order` | WCAG 1.3.1 | **18** | — | needs a DOM plant |
| `legend-unique` | house rule | **5** | — | needs a DOM plant |
| `reduced-motion` | respects the request | green | RED | proven |
| `hover-feedback` | house rule | **44** | red already | no plant needed |

Every CSS-probeable law is proven. Three laws reported UNPROVEN along the way and
**all three were the harness, not the law**:

- the narrowed view set skipped `lanes` and `builder`, which is where selected and
  disabled states live, so nothing was planted for those laws to find;
- the selection plant targeted `.chip[aria-checked]` while the canvas marks
  selection with `aria-pressed` on `.cv-rb-btn`;
- the plant files were written by the first run and were still on disk, so the
  corrected plants were never used — the second run re-read the old ones.

With the plant regenerated, `disabled-visible` reports 26. `hover-feedback`
needs no plant at all: it is already red on the real page with 44 findings, more
than its plant produced.

That sequence is the whole argument for probing. Each UNPROVEN sent me to look,
and each time the thing that was broken was the test.

### K. Nothing acknowledges a hover

New, from `hover-feedback`: 44 controls change nothing computable on hover,
including `button.tab`, `button.sub`, the canvas cards, and
`#cv-head-b.cta "Show the decisions"` — the view's primary action. The
interaction seat measured that `.cta` hover at 1.02:1, which is this same defect
seen from the other side. A person gets no acknowledgement that any of these is
a control until they click it.

Three laws were wrong when first written, and each was caught by measuring rather
than by reading the code:

- `reachable` asked whether a control was topmost at its exact centre, and
  reported 732 findings of which 729 were marks legitimately sharing a date. It
  now asks whether *any* point inside the control returns it.
- `focus-visible` compared each focused control to the previously focused one,
  which two siblings should match. 495 findings, 0 defects. The clause is gone.
- `legend-unique` asked for `.legend` while the legend is `.cv-legend`, so it
  reported 0 for a defect that was present in every theme at every width.

The exemption lists are split by the question they answer: `SMALL_OK` grants
relief from a size floor, `OVERLAP_OK` from occlusion. They were one list, and a
canvas card spared the 44px rule because it is dragged was thereby also spared a
panel sitting on top of it — which hid a real occlusion at 390px.

## What to do next, in order

1. Give the canvas edge a token, a legend and an accessible name (A).
2. Wire `paintCard` or delete the control and its sentence (B).
3. Rewrite nine `aria-label`s so the name contains the label (C).
4. Raise the four field boundaries to 3:1 (D).
5. Bring the seven header controls to 44px on coarse pointers (E).
6. Restore a visible `h1` below 700px (F).
7. Reconcile the 700 and 800 media queries (G).
8. Truncate the chart by measured width, not character count (H).
9. Add a non-hue channel to lane status (I).
10. Separate the `geo` and `other` legend fills (J).
