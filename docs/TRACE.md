---
title: How an answer was reached (trace)
description: "How an answer was reached: seven gates and receipts"
type: concept
status: stable
verified: 2026-12-10 on d7d0389
prerequisites:
  - docs/MAP.md
related:
  - docs/EXPERIENCES.md
  - docs/MEASURED.md
---
# How an answer was reached (trace)

Every answer can show its full path, one step at a time, with the check at each step.

```bash
PYTHONPATH=src:harness/src python3 -m sovharness.answer_trace "Is Williams v. Lara still good law?"
```

```
Answer: every gate passed.
 1      What was asked: recognised: opinion opinion:cap:9488519
 2 PASS Which kind of question: chose good_law by rule 5; score 1.00, next best unclear 0.00
 3 PASS How it was answered: program uses allowed calls only; 16 queries, all read-only with known names
 4 PASS What the graph returned: 5 graph nodes named, 4 links among them
 5 PASS Does the answer fit the question: all required parts present and on target
 6 PASS Trust badge, criterion by criterion: Trust badge: GROUNDED 1.00. 3 checked against the graph, 0 contradicted, 0 not shown by any result, 0 unclear
 7 PASS Frozen and re-checked: Nothing new on file since your receipt.
 8 PASS Matches the ontology and link rules: 47 checks, all match
 9 PASS Verdict: Answer: every gate passed.
```

The same question with a wrong year in your own words (`--draft`):

```
Check this. Did not pass: Trust badge: every stated fact checks out against the graph. A stated fact did not check out. Use the values the query returned.
 6 FAIL Trust badge, criterion by criterion: Trust badge: UNGROUNDED 0.20. 0 checked against the graph, 3 contradicted, 0 not shown by any result, 0 unclear. Last change on the subject 2001-09-01; corpus snapshot 2026-11-20; the draft leaves out last_amended_year 2001
 9 FAIL Verdict: Check this. Did not pass: Trust badge: every stated fact checks out against the graph. A stated fact did not check out. Use the values the query returned.
```

## The seven gates

| Gate | Passes when | If not |
|---|---|---|
| clear | we know which kind of question it is and have what it needs | we ask back |
| safe | the program uses allowed calls only and every query reads with names the graph has | stop |
| found | the graph returned evidence | try a nearby law or decision |
| covers | the answer has every part this kind of question needs, about what was asked | Check this |
| Trust badge | every stated number, date and id is in a result and the graph re-computes it (support 0.4, ontology 0.2, reproduced 0.2, fresh 0.2; pass mark 0.8 and no bad claim) | Check this |
| receipt | what it rests on, frozen with a hash, still matches today's graph | Check this |
| aligned | slots point at the right kind of node, queries use known labels and links, links carry their required evidence | Check this |

## Scores for the kind of question

Each candidate gets a probability. The rules decide; the scores show how close the call was. They are fitted on our own 88 labelled questions and checked on 48 more that the rules were also tuned on, so they are a guide, not proof. A "words only" score, without the rule that fired, marks close calls (56 of 136 questions).

## What we measured (136 labelled questions, Relate 1.6.0, committed store)

- 117 answers, 9 ask back, 10 out of scope; all 136 match their label.
- 81 answers had a number we could change by one: all 81 failed the Trust badge.
- About 0.2 s per trace (p50 222 ms, p95 315 ms).
- Running it first found real gaps, now fixed: the badge had no fact type for amendment counts, reach, as-of counts, state counts or an opinion's supports, and id claims carried no evidence row.

Agents: MCP tool `sovctx_trace` (`save: true` stores it on the session in your working copy; `view: true` adds a json-render view). Reliance and risk signal only; not advice.

See also: [EXPERIENCES](EXPERIENCES.md), [MEASURED](MEASURED.md). Terms: [GLOSSARY](GLOSSARY.md).
