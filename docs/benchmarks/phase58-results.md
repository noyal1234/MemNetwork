# Phase 5.8 retrieval replay

All 445 previously covered questions retained a labeled session, and 30 more gained one. The new packs used 19,788 fewer tokens (21.1%). Across all questions, 65 labeled sessions entered packs and 42 left. Six former first-place hits slipped, while 35 new ones reached first place.

| LongMemEval-S | Phase 5.7 | Phase 5.8 | Goal |
|---|---:|---:|---:|
| First hit | 400/500 | 429/500 (85.8%) | ≥85% |
| Top five | 467/500 | 473/500 | Preserve |
| Top ten | 481/500 | 481/500 | Preserve |
| Mean reciprocal rank | 0.861 | 0.897 | |
| Pack coverage | 445/500 | 475/500 (95%) | ≥93% |
| Labeled sessions included | 719/948 | 742/948 | ≥741 |
| Mean pack noise | 24.43% | 22.99% | <25% |
| Mean tokens | 187.30 | 147.72 | <150 |
| Total tokens | 93,648 | 73,860 | |
| Preference noise | 63.69% | 20.83% | <30% |
| Temporal noise | 26.96% | 18.53% | <20% |

## Where retrieval still fails

| Question type | Coverage before → after | Labeled sessions before → after | Noise before → after |
|---|---:|---:|---:|
| Single-session user | 52 → 60 of 70 | 52 → 60 | 26.26% → 33.73% |
| Multi-session | 123 → 130 of 133 | 241 → 261 | 19.28% → 23.10% |
| Preference | 22 → 23 of 30 | 22 → 23 | 63.69% → 20.83% |
| Temporal reasoning | 118 → 128 of 133 | 215 → 209 | 26.96% → 18.53% |
| Knowledge update | 76 → 78 of 78 | 135 → 133 | 13.38% → 23.02% |
| Single-session assistant | 54 → 56 of 56 | 54 → 56 | 22.72% → 21.01% |

The largest remaining gaps are 10 single-session user misses and 7 preference misses. More temporal questions have evidence, but some comparisons lost secondary sessions. The knowledge-update group also lost two supporting sessions on net.

## Protocol

The comparison pairs the saved Phase 5.7 replay with a fresh run on the same 500 cleaned questions in FTS blob mode. Run `brainkm bench run longmemeval --stratify 0 --adapters` with LONGMEMEVAL_PATH set to the cleaned file. The public cases informed tuning. Use an independent sample to estimate generalization.

Recall gives extra weight to user turns in conversation results. Packs select topical excerpts, distinguish advice from first-hand reports and preserve accounts for counts. Personal queries can clear the percentile gate only with supporting user turns in a context-only archive and sufficient keyword strength. Checks for unsupported approval, date and budget requests use lexical cues and can miss paraphrases.

Coverage means a pack includes at least one labeled session ID. Noise averages the off-label fraction per pack, counting empty packs as zero. The maximum observed pack was 446 tokens. Short excerpts can omit facts even when their session is labeled. This evaluation does not measure generated answers.

## Other offline checks

- CMA v3 held at 39/42 first hits, 42/42 pack hits and 24.2% noise. All 79 checks passed.
- Across three projects, correct abstention rose from 2/6 to 6/6 against a 90% goal. The same three unknowns were tested with seeded and captured histories. Supported first hits stayed at 9/9 per mode. The competitor had 9/9 seeded and 7/9 captured, with 0/6 correct abstentions.
- The pinned agentmemory-local BM25 replay reproduced 300/500 first hits, 431/500 top-five and 473/500 top-ten hits. Both runs used the same question IDs. These are retrieval comparisons only.
- Task 23/23, smoke evaluation 148/148, capture 66/66, staleness 8/8, scorecard 8/8, token 10/10, cost 6/6, latency 10/10 and scale 12/12 passed. Seeded comparison passed 4/4. The empty-database control produced 0/4 hits as expected.
- Four-host routing stayed at 8 lookups and 10 injections across 116 events. The 720 live attempts remained deferred. No new live cost or tool-round claim follows from these checks.

[Per-question counts, ranking aggregates and offline checks](phase58-results.json)
