# Relate Link · Contest copy and evidence boundaries

Public entry: [Sovctx: When Evidence Changes](https://devpost.com/software/sovctx-when-evidence-changes). Product name: **Relate Link**. Keep the legacy entry permalink, repository URL and CLI names intact.

**Pitch:** Relate Link shows what to review when evidence changes, and the exact path that explains why.

## Judge walkthrough

1. [Watch the 80-second demo](https://youtu.be/o7yfUDHIuiE). It shows the evidence path, a receipt, an abstention and the phone view. The agent section is a recorded replay.
2. Open the [pinned no-key explorer](https://github.com/johnaffolter-quantlink/relate-4jea/blob/e194281700befe02e8a2a20dc0291459ae695ae9/explorer/standalone.html) in Chrome using GitHub's Download button.
3. Ask **What changed in C.R.S. 5-12-102?** Open the statute, follow its dependent decisions, and use **Trace answer** to inspect the query and receipt. A flag means review, not that a case is overturned.

## How it was built

Embedded Relate 1.6 with a [single portable store](https://github.com/johnaffolter-quantlink/relate-4jea/blob/e194281700befe02e8a2a20dc0291459ae695ae9/store/sovctx.rl) and WebAssembly in the browser. Python and JavaScript. Used public sources and independently labeled synthetic examples; AI assistance was used extensively. The challenge was preserving the dependency path, dates and uncertainty without confusing a match with a verdict.

## What the contest evidence supports

For 13 author-written questions, both saved graph-backed runs scored 13/13; both files-only runs scored 11/13. The graph arm used more tool calls. [Saved answers, scorer and limits](https://github.com/johnaffolter-quantlink/relate-4jea/blob/e194281700befe02e8a2a20dc0291459ae695ae9/bench/README.md). This is evidence coverage on a small set, not speed, general model accuracy, clinical guidance or investment performance.

Future public cookbooks can extend the existing finance, legal and research-retraction data packs and the plugin manifests. SEC point-in-time replay, expanded lease tests and post-submission copy are separate from the pinned judged workflow. Do not add private app code, private identifiers or unqualified test counts to the submission.
