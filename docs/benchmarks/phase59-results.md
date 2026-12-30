# Phase 5.9 retrieval and remaining misses

The standard replay recovered 6 of 25 misses. It preserved all 475 previous pack hits and all 429 first-place hits. Four secondary matches dropped and 23 entered packs. **19 questions still lack a labeled session.**

| Standard LongMemEval-S replay | Phase 5.8 | Phase 5.9 |
|---|---:|---:|
| First hit | 429/500 | 429/500 |
| Top five | 473/500 | 476/500 |
| Top ten | 481/500 | 484/500 |
| Mean reciprocal rank | 0.897 | 0.899 |
| Pack coverage | 475/500 | 481/500 |
| Labeled sessions | 742/948 | 761/948 |
| Mean noise | 22.99% | 19.68% |
| Pack tokens | 73,860 | 70,890 |
| Mean tokens | 147.72 | 141.78 |

## Category checks

| Question type | Covered before → after | Labeled sessions before → after | Noise before → after |
|---|---:|---:|---:|
| Single-session user | 60 → 61 of 70 | 60 → 61 | 33.73% → 25.58% |
| Multi-session | 130 → 130 of 133 | 261 → 262 | 23.10% → 20.60% |
| Preference | 23 → 25 of 30 | 23 → 25 | 20.83% → 19.17% |
| Temporal reasoning | 128 → 131 of 133 | 209 → 221 | 18.53% → 18.76% |
| Knowledge update | 78 → 78 of 78 | 133 → 136 | 23.02% → 13.60% |
| Single-session assistant | 56 → 56 of 56 | 56 → 56 | 21.01% → 21.01% |

Of the three noise regressions identified in [Phase 5.8](phase58-results.md), single-session user beat its Phase 5.7 level (26.26%). Multi-session and knowledge-update noise remain above the earlier 19.28% and 13.38%. Temporal and knowledge-update support now exceed their Phase 5.7 counts. Temporal noise rose 0.23 percentage points versus Phase 5.8. Preference and temporal token totals rose by 97 and 605 respectively.

## Why the misses persist

The 19 misses comprise 9 single-session user, 5 preference, 3 multi-session and 2 temporal questions. In 15, none of the normalized query topics appears in the indexed prefix of any labeled session. The other four have just one matching topic in the prefix. This diagnostic uses the retriever's lexical normalization. It cannot rule out a paraphrase or establish that the answer was missing.

The product changes normalize mixed speaker delimiters before outbound checks, retain specific user accounts across turns, retrieve explicit hyphenated subjects and filter weak secondary conversations. The default evaluation still indexes the first 4,000 characters per conversation. No scoring labels or budget changed.

## Full-history diagnostic

A separate paired run indexed the complete sessions on the same 500 questions. The Phase 5.8 snapshot ran with its prefix cutoff lifted. The new CLI flag enables this protocol for Phase 5.9.

| Full histories only | Phase 5.8 | Phase 5.9 |
|---|---:|---:|
| First hit | 450/500 | 451/500 |
| Pack coverage | 479/500 | 481/500 |
| Labeled sessions | 790/948 | 807/948 |
| Mean noise | 24.92% | 22.22% |
| Preference noise | 42.78% | 44.44% |
| Mean tokens | 153.01 | 147.03 |

Full sessions recovered 10 misses from the Phase 5.9 prefix run and lost 10 other hits. Nine questions failed in both modes. The two scores cannot be combined into a single-run result. The most promising next experiment is a bounded second search over later user turns that retains strong opening evidence.

## Reproduction and verification

Set LONGMEMEVAL_PATH to the cleaned dataset and run both commands.

```sh
brainkm bench run longmemeval --stratify 0 --adapters
brainkm bench run longmemeval --stratify 0 --adapters --full-sessions
```

The standard comparison pairs the saved Phase 5.8 run with the fresh Phase 5.9 run by question. Coverage counts a labeled session ID anywhere in the pack. Noise averages each pack's fraction of off-label IDs, with empty packs contributing zero. The public cases informed tuning. Neither protocol tests generated answers or confirms that every excerpt includes the requested fact.

CMA passed 79/79 with 39/42 first hits, 42/42 pack hits and 24.2% noise. Task 23/23, smoke 148/148, capture 66/66, scale 12/12, staleness 8/8, scorecard 8/8, token 10/10, cost 6/6, latency 10/10 and seeded comparison 4/4 passed. The empty-database control produced 0/4 hits as expected. Three-project checks retained 18/18 supported first hits and 6/6 correct abstentions across two modes. Routing remained unchanged. The pinned agentmemory-local BM25 replay reproduced 300/500 first hits and 431/500 top-five hits. Paid trials stayed deferred.

[Paired per-question counts and offline checks](phase59-results.json)
