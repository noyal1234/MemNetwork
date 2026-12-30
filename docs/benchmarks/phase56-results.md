# Phase 5.6 offline comparison

The baseline is the working tree immediately before Phase 5.6, recorded in the [Phase 5 report](phase5-results.md). Both builds used the same CMA v3 labels, budgets and scoring. The expanded capture cases and scale measurements ran against a copy of the earlier implementation as well. [Machine-readable evidence](phase56-results.json) includes the individual cases.

| Acceptance measure | Phase 5 | Phase 5.6 | Goal |
|---|---:|---:|---:|
| Task answer coverage | 22/23 | 23/23 | 23/23 |
| CMA first hit | 29/42 (69.0%) | 39/42 (92.9%) | ≥85% |
| CMA mean off-label fraction | 44.4% | 24.2% | ≤25% |
| CMA packs containing an answer | 39/42 | 42/42 | ≥95% |
| LongMemEval-S pack coverage | 422/500 | 445/500 | ≥89% |
| Pack latency at 50k records, median of three reported p95s | 49.7 ms | 34.7 ms | ≤50 ms |
| Capture sessions | 9 | 53 | ≥50 |

## What changed

- The ranking step gives more weight to matching procedures, named options and documented changes. The pack filter recognizes delegation and dispatch as the same concept, protects separate subjects and retains the best supporting record for explicit identifiers.
- The previously failing MCP delegation task now includes both required terms. All 23 tasks used 1,504 pack tokens combined, up from 1,496. The separate seeded comparison passed 4/4 on both builds. Empty databases returned no evidence in either build.
- CMA gained ten first hits without losing any. Two credential redaction questions and one SQLite writer question still miss the labeled first item. Their packs contain a labeled answer. Mean CMA pack size fell from 102 to 87 tokens. The same aggregate quality scores held across three runs of each task and CMA suite. These are tuning fixtures.
- FTS ranks candidate row IDs before joining records. It retries with eligibility filters ahead of the limit if archived or excluded rows occupy slots. At 50,000 records the three earlier pack timings were 59.0, 45.1 and 49.7 ms. Revised timings were 35.3, 34.6 and 34.7 ms. The earlier single 71.4 ms observation was slower than the fresh controls. Each scale run uses only five queries and the harness selects the fourth sorted timing. Treat these as local estimates.
- Capture now includes explicit corrections to choices and numeric settings, repeated evidence, questions and tentative language. With identical expanded inputs both builds produced 47 true positives, no false positives or omissions, and passed all ten replacement checks. Matched smoke results improved from 146/148 to 148/148. The original smaller evaluation counted 94 checks.

## Independent retrieval and limitations

LongMemEval-S full-text retrieval stayed at 467/500 within five and 481/500 within ten. The pinned agentmemory-local BM25 implementation reproduced 431/500 and 473/500. These are retrieval results, with no answer generation. Both engines used their respective session formatters. No hybrid or vector competitor ran.

Retaining session context recovered 23 more answer-bearing packs on balance. It increased mean LongMemEval-S pack size from 156 to 222 tokens and noise from 23.8% to 36.1%. The 25% noise target is for CMA. The larger conversational dataset therefore still shows a tradeoff.

On the three-project direct history replay, brainkm kept 9/9 first hits after capture, agentmemory-local had 7/9 and chronological Markdown had 1/9. All three returned some results on the three unanswerable prompts. The four-host replay still produced ten injections and eight internal lookups across 116 events. Neither replay measures autonomous tool rounds or accepted-patch cost. The 720 paid trials remain excluded.
