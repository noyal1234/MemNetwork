# Phase 5.7 — LongMemEval-S pack selection

The full 500-question replay met the target of less than 25% mean pack noise. All 445 previously covered questions retained at least one labeled session. The change cost some secondary evidence.

| Measure | Phase 5.6 | Phase 5.7 |
|---|---:|---:|
| Mean off-label fraction per pack | 36.14% | 24.43% |
| Total pack tokens | 110,877 | 93,648 |
| Mean tokens per pack | 221.75 | 187.30 |
| Questions with at least one labeled session | 445/500 | 445/500 |
| Labeled sessions retained | 741/948 | 719/948 |
| Top-5 retrieval hits | 467/500 | 467/500 |
| Top-10 retrieval hits | 481/500 | 481/500 |

The filter compares full sanitized dialogue turns before budgeting. It leaves close matches, explicit seeds, unstructured notes and independently supported user accounts alone. It prunes lower-scoring conversations when they have materially weaker topic support. The query, recall ranking, scoring labels and 1,500-token budget stayed fixed.

## Per-question checks

Of 315 session entries removed across 184 packs, 293 were outside the labeled set. The other 22 were secondary matches across 21 questions. No question lost its only hit. The first included session stayed unchanged for every question. There were 55 unanswered retrieval cases on both builds. Session IDs measure retrieval coverage. The replay does not test generated answers or whether the displayed excerpt contains every fact.

| Question type | Questions | Covered on both | Noise before | Noise after |
|---|---:|---:|---:|---:|
| Single-session user | 70 | 52 | 37.73% | 26.26% |
| Multi-session | 133 | 123 | 32.42% | 19.28% |
| Preference | 30 | 22 | 66.86% | 63.69% |
| Temporal reasoning | 133 | 118 | 37.73% | 26.96% |
| Knowledge update | 78 | 76 | 27.85% | 13.38% |
| Single-session assistant | 56 | 54 | 34.31% | 22.72% |

## Protocol and other checks

Both builds ran the same cleaned dataset using the default FTS blob mode. The pre-change tree was copied before edits. The full dataset informed filter tuning. Two post-change runs reproduced the same per-question token counts. Noise is the mean of individual off-label fractions, with empty packs counted as zero. Session recall counts each distinct labeled session per question. Run `brainkm bench run longmemeval --stratify 0 --adapters` with LONGMEMEVAL_PATH set to the cleaned dataset.

CMA v3 remained at 39/42 first hits, 42/42 pack hits and 24.2% noise. The 23-task check, 148-check smoke evaluation, 66 capture checks and all 12 scale checks passed. The seeded comparison passed 4/4. Its empty-database control returned no evidence in all four scenarios. Three-project direct retrieval and the four-host routing replay were unchanged. The pinned agentmemory-local BM25 replay reproduced 431/500 top-five hits. No paid model trials ran.

[Paired evidence and offline checks](phase57-results.json) · [Phase 5.6 results](phase56-results.md)
