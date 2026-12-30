# Phase 5.10 hybrid history retrieval

The hybrid replay covered 491 of 500 questions. It retained every question covered by either Phase 5.9 protocol. Nine still lack a labeled session in the pack.

| LongMemEval-S | 5.9 opening only | 5.9 full only | 5.10 hybrid | Target |
|---|---:|---:|---:|---:|
| First hit | 429/500 | 451/500 | 452/500 (90.4%) | ≥90% |
| Top five | 476/500 | 485/500 | 488/500 | |
| Top ten | 484/500 | 491/500 | 494/500 | |
| Mean reciprocal rank | 0.899 | 0.932 | 0.935 | |
| Pack coverage | 481/500 | 481/500 | 491/500 (98.2%) | ≥98% |
| Misses | 19 | 19 | 9 | ≤10 |
| Labeled sessions retained | 761/948 | 807/948 | 807/948 | ≥800 |
| Mean noise | 19.68% | 22.22% | 19.29% | <20% |
| Total tokens | 70,890 | 73,514 | 71,726 | |
| Mean tokens | 141.78 | 147.03 | 143.45 | <150 |

Phase 5.9 full only is the same-input comparison. The opening-only control was rerun on Phase 5.10 and reproduced all 500 per-question first-hit indicators, pack sizes, labeled-session counts and token counts. No retriever can search turns discarded before indexing.

## Tradeoffs

Relative to the 5.9 opening baseline, 24 questions gained a first hit and one lost it. The packs added 59 labeled sessions and removed 13. Compared with the 5.9 full baseline, 11 gained first place and 10 lost it. Individual rankings and supporting sessions changed even when the pack still covered the question.

| Category | Covered, opening → hybrid | Noise, opening → hybrid | Hybrid misses |
|---|---:|---:|---:|
| Single-session user | 61 → 69 of 70 | 25.58% → 18.05% | 1 |
| Multi-session | 130 → 131 of 133 | 20.60% → 20.98% | 2 |
| Preference | 25 → 26 of 30 | 19.17% → 25.83% | 4 |
| Temporal reasoning | 131 → 131 of 133 | 18.76% → 19.57% | 2 |
| Knowledge update | 78 → 78 of 78 | 13.60% → 13.29% | 0 |
| Single-session assistant | 56 → 56 of 56 | 21.01% → 21.01% | 0 |

## Behavior and reproduction

Migration 014 indexes the first 4,000 characters of bracketed user and assistant transcripts with SQLite FTS5. The original full-text index remains available. The new index adds disk and write overhead. The migration backfills existing records and triggers synchronize inserts, edits and deletes. Retrieval excludes archived rows.

The default `recall.hybrid_history` setting enables this routing for transcript-only archives with long conversations. Advice, explicit references to previous conversations and selected comparison or time cues favor the opening. Other queries search complete histories directly. Recall retries on an empty opening result. Summary packs retry if no opening evidence survives selection. The fallback happens inside the service, with a single pack budget. Mixed projects, explicit seeds and semantic retrieval keep their existing search path. Set `recall.hybrid_history` to false to use the original full-text path.

Set LONGMEMEVAL_PATH to the cleaned dataset. The first command is the short-input control. The second supplies full conversations to the hybrid retriever.

```sh
brainkm bench run longmemeval --stratify 0 --adapters
brainkm bench run longmemeval --stratify 0 --adapters --full-sessions
```

The paired comparison uses saved Phase 5.9 results and two fresh runs. The public replay informed routing choices, so an independent evaluation is still needed. Coverage measures inclusion of at least one labeled session ID. Noise averages the fraction of off-label IDs per pack with empty packs scored as zero. Tokens are pack tokens. The replay does not establish generated answer quality or live agent savings.

## Regression checks

CMA held at 39/42 first hits, 42/42 pack hits and 24.2% noise. All 79 CMA checks passed. Task 23/23, evaluation 148/148, capture 66/66, scale 12/12, staleness 8/8, scorecard 8/8, token 10/10, cost 6/6, latency 10/10 and seeded comparison 4/4 passed. The empty comparison database produced 0/4 hits as expected.

Three projects retained 18/18 supported first hits and 6/6 correct abstentions across two modes. Routing remained at 8 lookups and 10 injections across 116 events. The pinned agentmemory-local BM25 replay reproduced 300/500 first hits and 431/500 top-five hits. Live model attempts remained deferred.

[Paired results and offline checks](phase510-results.json) use final59 and final510 for short controls, full59 for the prior full-text baseline and hybrid510 for the new full-input replay.
