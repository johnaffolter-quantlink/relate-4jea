# Micropredictions on public datasets

Status: proposal for approval. Nothing here is built. Spec first, per the standing rules.

## The ideal, before looking anything up

A person picks a public dataset from a short list of cards, picks one thing to watch ("how many amendments next year?"),
and clicks once. The page shows the history, a small honest forecast drawn as a band (not a single number), and a plain line
saying how sure it is. The forecast is written down at that moment, signed by a hash, and cannot be edited afterwards. When
the real value arrives, the same card says "you called 6 to 11, it was 9" and keeps a running score against a dumb baseline,
so a person can see whether the method beats "same as last time". Many tiny forecasts, each scored, none sold as advice.

Principles
1. **Local and deterministic first.** Simple methods (last value, seasonal last value, drift, a trimmed average) wrapped in a
   conformal band. No model call, no key, nothing leaves the machine. A hosted model is only ever one more method on the same
   scoreboard, behind `sovctx.calls` (spend cap default $0).
2. **Honest by construction.** A forecast is a band with a stated coverage (say 80%), a horizon and a method id. It is
   committed before the outcome (hash of its canonical JSON, as receipts already are) and scored later. A method that does
   not beat the naive baseline says so.
3. **Datasets are data.** A dataset is a registry entry (id, title, source, licence, unit, cadence, how to read it), not code.
   Adding one is adding an entry. Each carries its licence and a citation line shown on the card.
4. **Same flow as schedules.** A schedule's "Run it now" already reads, compares and saves. A micro-prediction schedule is one
   more kind of watch: read the series, forecast the next period, resolve the last forecast, report the score.
5. **One screen, one click, no jargon.** "Likely range", "how often it was right", "better or worse than guessing last
   time's value". No CRPS or pinball on screen; they live behind a details link.
6. **Network is opt-in and narrow.** Datasets already in the store (events per year, amendments, holders, geo counts) need no
   network. A live public feed is fetched only by a named helper command, to a fixed host allowlist, at a stated rate, cached,
   with the licence recorded, and never from the page.

## What the research changed (sources below; none of it verified beyond reading)

- **Microprediction.org's shape is right, its scale is not needed.** It is a network where streams are published and many
  algorithms forecast them at several horizons, scored on a leaderboard by when the true value arrives. Take: *streams, several
  horizons, resolve later, leaderboard per stream*. Leave: the crowd, the write keys, the payouts. Note it cannot take
  historical values, so scoring is always live. Ours can back-test on history first, then go live.
- **Scoring: use a proper rule and pair it with coverage.** Pinball loss is the standard for quantiles; CRPS is the average of
  pinball loss over all levels; the interval score is the pinball loss at the two edges. A forecaster can reach nominal
  coverage with a useless wide or collapsed band, so coverage alone is never shown as the score. Show *coverage and width
  together*, and rank methods on the interval score.
- **A conformal naive band is the floor every method must beat.** A June 2026 preprint argues for reporting a training-free
  conformal interval around a naive (or seasonal naive) forecast as the mandatory baseline. It is a preprint, not peer
  reviewed, and I found no replication, so treat its claims as a suggestion. The recipe itself is standard and cheap: point =
  last value (or the value one season earlier); band = split-conformal quantile of its past absolute errors. Time series
  break the exchangeability assumption, so recalibrate at every forecast origin and report coverage honestly when it misses.
- **Skill score against the baseline is mine, not the sources'.** I found nothing on it in the results. It is a plain ratio
  (1 − method score ÷ baseline score); I will define it in the spec and test it, not cite it.
- **Candidate datasets** (check each licence before use; none is added by this proposal):
  - *In the store today, no network:* events per year (606 events, 771 outdated-opinion links), flags per domain, holders,
    geo counts. Start here.
  - *Federal Register API:* free, JSON, reported to need no key; filters by agency, type and date. Fits the product (rules
    that change). Field names must be read from its developer page before coding.
  - *World Bank indicators:* reported CC BY 4.0 and keyless by a secondary source; verify on the World Bank's own terms.
  - *FRED:* needs a key, 120 calls a minute, licence is per series (public domain to pre-approval). Keyed and per-series
    licensed, so later and only with the key handled by the environment, never in chat.
  - *USGS earthquakes:* generally public domain, but I found no licence text; confirm on usgs.gov.
  - *Our World in Data:* nothing found on licence or API; unknown.

## Scope of the first slice

- `ontology/datasets.json`: the registry (data), starting with 3 to 4 in-store series, each with licence and citation.
- `sovctx.forecast` (Python, stdlib): naive, seasonal-naive, drift; split-conformal band; interval score; skill score; resolve.
- A forecast record: `{id, dataset, series, horizon, method, coverage, band, committedAt, hash, resolvedAt?, actual?, score?}`
  written to `improve/forecasts.jsonl` (git-ignored, like schedules) and shown in the page after "Bring in results".
- Page: a "Predict" button on a dataset card in the Schedule dialog; band drawn on a small chart; one line of words.
- Back-test mode: replay history so a method has a score the first day, labelled "back-test", never mixed with live scores.

## Not in this slice
Live network fetch, FRED, a model-based method, the leaderboard across people, multi-series dashboards.

## Ontology ids
Terms to register when built (owner path per `docs/architecture`): a `Dataset`, `Series`, `Forecast`, `Method` and `Score`
class and their predicates, versioned `sovctx-forecast/0.1`; they join the graph with the workspace document, like `Schedule`.
Until then the envelope validator is the check.

## Cost
About 400 lines of Python and 200 of page code. No dependency. No network. No spend.

## Acceptance
- A back-test of each starting series shows the conformal band covers within 10 points of its stated level, or says it does not.
- Skill score is 0 for the baseline against itself and negative for a deliberately bad method (tests).
- A committed forecast cannot change without changing its hash; resolving it twice is a no-op.
- Browser check at 390 and 1280 px; no new font size or radius; `ui_audit` unchanged.

## Sources read (search snippets; I did not open the pages)
- Microprediction client and write-ups: pypi.org/project/microprediction, microprediction.github.io/microprediction,
  medium.com/databutton "What is the deal with Microprediction?"
- Scoring rules: cran.r-project.org scoringutils "Scoring rules"; arxiv 2504.01781 (proper scoring rules); arxiv 2407.08750.
- Conformal naive floor: arxiv 2606.09473 "Report the Floor"; arxiv 2601.18509 (conformal methods for time series, benchmark).
- Federal Register: federalregister.gov/reader-aids/developer-resources/rest-api.
- FRED terms: fred.stlouisfed.org/docs/api/terms_of_use.html and /legal/terms_of_use.html.
- World Bank open data: libguides.worldbank.org/open_access (licence claim is from a secondary source).

## Probe results (2026-12-19, throwaway script, not in the repo)

Read-only GETs to public endpoints with a generic user agent, about 140 small requests, no key.
- **Federal Register** `documents.json` and `documents/facets/daily`: 200, keyless, JSON. Daily counts of final rules aggregate to months.
- **World Bank** indicators: 200, keyless. **USGS** `fdsnws/event/1/count`: 200, keyless. **FRED**: 400 "api_key is not set" (needs a key).
- **Back-test, rolling origin, 80% split-conformal band on the last 24 errors, interval score, skill vs naive:**

| Series | Scored | Best method | Coverage | Skill vs naive |
|---|---|---|---|---|
| Federal Register final rules per month, 2012 to 2026 | 119 | mean of last 12 | 77% | +0.19 |
| USGS M5+ earthquakes per month, 2016 to 2026 | 83 | mean of last 12 | 81% | +0.24 |
| World Bank US GDP per year | 36 | drift | 36% | +0.25 |

Findings: the idea works on stationary count series (coverage within 6 points of 80%, and a trailing mean beats naive on both).
It **fails on a trending level**: GDP coverage was about a third for every method, because the band is built from errors
that grow with the level. So the dataset registry must say whether a series is a count or a level, and levels forecast the
change (growth rate), not the value. Seasonal-naive helped little here and hurt on earthquakes. Small samples, one run, no
tuning, and my own scoring code: treat as a go/no-go signal, not a result.
