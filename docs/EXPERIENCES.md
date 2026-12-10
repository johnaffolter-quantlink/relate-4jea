---
title: Experiences: who, goal, steps, what appears when
description: "Who does what, and what appears"
type: concept
status: stable
verified: 2026-12-10 on d7d0389
prerequisites:
  - docs/MAP.md
related:
  - docs/TRACE.md
  - docs/UX.md
---
# Experiences: who, goal, steps, what appears when

Rule: show only what the current step needs. Config (keys, sources, filters) is one drawer, closed by default. Help is a dotted term or the Explain toggle. Next action is one button.

| Who | Goal | Steps (what appears at each) |
|---|---|---|
| Paralegal | Know if a form still holds | 1 Search a form or statute (search box only). 2 See the answer: one sentence plus Trust badge. 3 Open the change that caused it (graph path, 3 nodes). 4 Check this: link to the official text. |
| Finance analyst | See which filings relied on restated numbers | 1 Pick a company. 2 Headline count with As of date. 3 Root cause list. 4 Mark confirmed or dismissed (saved as a verdict). |
| Clinician or nutrition reader | See if a variant call changed | 1 Pick a gene. 2 Calls over time. 3 Papers that relied on the old call. Not advice line stays visible. |
| Agent builder | Give an agent shared memory | 1 Run the two-agent replay. 2 Step through each call. 3 Copy the MCP config (Config drawer). |
| Judge | See it work in one minute | 1 Open: the headline on the first screen. 2 Press the one button. 3 Open the proof. 4 Toggle Explain. |

## Layers
- Use layer: question, answer, proof, next step. Always visible.
- Config layer: keys, data packs, filters, theme. One drawer, opened by a gear.
- Explain layer: terms (hover), Explain toggle (paragraphs), Details (numbers, timings).

## Ways to understand one answer
Show (the answer and graph path), Explain (plain sentence and glossary), Emulate (step-through replay of the query, one hop per click).

## Acceptance bar per step
One primary action. Controls 32 px. Text on the 4/8 px scale. Nothing clipped at 1280 or 390.

See also: [TRACE](TRACE.md), [UX](UX.md). Terms: [GLOSSARY](GLOSSARY.md).
