# Phase 5 offline results

Compared f5bee0b plus the saved pre-Phase-5 patch with the working tree on 91fbae5. Both builds used identical benchmark modules and fixtures. Results are local, with fresh databases. The paid agent run was excluded by request. No accepted-patch cost or agent tool-round claims follow from this report.

## Targets

| Measure | Before | After | Goal | Outcome |
|---|---:|---:|---:|---|
| CMA v3 first answer | 24/42 | 29/42 | 36/42 | Missed |
| Mean off-label pack IDs | 63.4% | 44.4% | ≤25% | Missed |
| Packs with a labeled answer | 37/42 | 39/42 | 40/42 | Missed |
| Capture precision | 10/10 | 10/10 | ≥90% | Met on synthetic fixture |
| Current replacement ranked first | 5/5 | 5/5 | ≥95% | Met on fixture |
| Unnecessary agent tool rounds | — | — | 30% fewer | Unmeasured |
| Cost per accepted patch | — | — | 20% lower | Unmeasured |

CMA v3 is a tuning set. All 79 checks passed on both builds because regression floors are lower than Phase 5 targets. First-place gains were precompact, write queue, BM25, MiniLM and TUI, with no losses. Pack coverage gained BM25, MiniLM, recall_q, diversify and promote. It lost para_jwt, para_graph and ms_hooks. Mean pack size fell from 143 to 102 tokens.

## Regressions and efficiency

- Smoke evaluation fell from 94/94 to 92/94. One miss counts twice because the task block and the individual case both fail. The question “where do MCP handlers delegate before touching SQLite” lost both expected terms, dispatch and services. Its pack shrank from three entries and 124 tokens to two entries and 90 tokens. The selective source baseline still answers it.
- Across 23 seeded tasks the packs used 1,693 then 1,496 tokens. Coverage fell from 23/23 to 22/23. On the separate four-question comparison both seeded builds passed 4/4 with 287 then 243 pack tokens. Empty databases both returned no evidence on all four. The checkout had no populated live brain.
- Four-host routing replay across 116 events produced 18 then 10 injections, 1,046 then 870 injected tokens and eight internal pack calls in each build. It did not run autonomous agents. The five scripted first-pack questions passed before and after.
- Capture precision, recall and F1 were 100% on nine synthetic rules sessions. The stale pack check passed once in each build. These samples cannot establish population-level reliability.
- The 51 targeted retrieval, first-result, lifecycle and routing tests passed 19 then 51. These tests target the implementation changes, including APIs absent from the baseline. All 16 evaluation harness tests passed on the current build.
- Decision and structure scorecard 8/8, latency 10/10, token 10/10, scale 12/12 and modeled cost 6/6 on both builds. At 50,000 records both returned a gold result in the first five on 5/5 queries. Recall p95 rose from 48.2 to 52.4 ms and pack p95 from 49.4 to 71.4 ms. Single-run timings are directional. The fixed cost model reported $0.0136/session for both builds.

## Three-project direct retrieval

Each search received the full original question once. The score checks for the answer term in the first returned item. All nine answerable history questions returned the answer somewhere for every arm. These probes use synthetic local history and no model. The Markdown adapter returns hits in file order. The source-only arm has no access to these decisions.

| Adapter | Capture first hit | Seed first hit | Updated decision first after capture |
|---|---:|---:|---:|
| brainkm before | 9/9 | 9/9 | 3/3 |
| brainkm after | 9/9 | 9/9 | 3/3 |
| agentmemory-local | 7/9 | 9/9 | 1/3 |
| Markdown | 1/9 | 2/9 | 0/3 |

All capture arms produced results on all three unanswerable questions. Both brainkm builds returned empty results for two of three in seed mode, versus zero for the other arms. Returning context does not necessarily mean an agent would give a wrong answer.

## LongMemEval-S

All 500 cleaned questions used the same session IDs and answer labels. Each engine used its own text formatting. brainkm used the default FTS blob path. The competitor used the pinned agentmemory-local SearchIndex at 1813d08 with its upstream BM25 benchmark's session formatting and first 80 characters as title. These are retrieval results, with no QA generation or semantic models.

| System | First hit | Any hit within 5 | Any hit within 10 |
|---|---:|---:|---:|
| brainkm before | 400/500 | 467/500 | 481/500 |
| brainkm after | 400/500 | 467/500 | 481/500 |
| agentmemory-local BM25 | 300/500 | 431/500 | 473/500 |

At five results, brainkm alone hit 51 questions and the competitor alone hit 15. The difference was 7.2 percentage points with a paired question bootstrap interval of 4.2 to 10.4 points (95%, 10,000 draws, seed 55). The internal FTS-only baseline also scored 93.4% and naive scanning scored 83.8%. The advantage over the competitor predates Phase 5.

Mean pack size fell from 222 to 156 tokens and noise from 36.1% to 23.8%. Pack coverage fell from 89.0% to 84.4%, despite unchanged ranking. Investigate pack selection before further tightening filters.

CMA and the 23-task check reproduced the same aggregate quality scores in three runs per build. [Machine-readable evidence](phase5-results.json) includes per-question comparisons, hook replay counts, the empty-database comparison under compare and the seeded control under seeded.
