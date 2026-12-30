# Pack precision and live coding results

**Decision.** The revised packs retained all previously retrieved labeled facts across the tested corpora. The six live Codex trials showed no end-to-end token savings or increase in patch correctness. Treat the change as a retrieval improvement.

[Evidence including both sets of retrieved IDs, prompts, pack text, patches, grading checks and usage](pack-precision.json)

## Retrieval

Baseline A used the 0.9.3 source at `cffc81c`. B used the revised working tree, also labeled 0.9.3. Both ran locally with the same fixture questions, corpora and answer labels. The version number alone cannot distinguish these implementations.

| Pack metric | A | B |
|---|---:|---:|
| CMA v3 questions with any gold ID | 34/42 (81.0%) | 37/42 (88.1%) |
| Gold ID occurrences retrieved | 45/63 | 48/63 |
| Non-gold ID occurrences | 140 | 86 |
| Mean per-question noise | 72.75% | 63.38% |
| Mean per-question precision | 27.25% | 36.62% |
| Mean pack tokens | 178.05 | 142.31 |
| CMA v2 questions with any gold ID | 24/31 | 27/31 |
| CMA v2 mean noise | 60.71% | 53.76% |
| Retrieval v1 ranking queries with any gold ID | 54/54 | 54/54 |
| Retrieval v1 gold ID occurrences | 74/74 | 74/74 |
| Retrieval v1 mean noise | 22.84% | 13.58% |

Noise is the mean fraction of included IDs outside each question's answer set. None of these packs was empty. Gold labels may omit useful context. The non-gold count fell 38.6% on CMA v3, while the mean noise rate fell 9.36 percentage points. These are different denominators.

I compared the intersection of included and expected IDs for every question. No previously matched gold ID disappeared on any of the three sets. Three additional CMA hits came from matching named procedures for middleware repair, graph refresh and shared service setup. The procedure cases overlap across CMA versions. I used the retrieval fixture to correct losses on multi-topic questions, so these are regression measurements, not independent estimates for a new project.

The pack compiler now checks distinct topic terms and relative scores, protects explicit seeds and linked memory, and treats exact multi-word titles as stronger evidence. It recognizes separate identifier and compound-title matches. Named procedures can surface without generic tool histories. Ranking for direct recall stays unchanged. CMA v3 now fails below 88% recall at budget or above 65% noise. The previous noise metric always passed.

## Six live Codex runs

Each task used a disposable copy of a real Python source file from A. Codex edited the file and ran local checks inside its workspace-write sandbox. The source, task wording and seeded project conventions were identical across arms. I compiled one pack per task against CMA v3 plus the three synthetic rules, then supplied the pack directly in the prompt. Each pack query was the corresponding rule title. This isolates pack selection under favorable query conditions. It does not measure automatic routing, memory capture or full-repository navigation.

| Change | Input A → B | Uncached input A → B | Pack A → B | Checks A → B |
|---|---:|---:|---:|---:|
| Count duplicate ranked IDs once | 42,865 → 56,640 | 5,588 → 5,390 | 295 → 71 | 10/10 → 10/10 |
| Calculate noise over unique IDs | 55,376 → 54,470 | 4,849 → 4,633 | 289 → 144 | 10/10 → 10/10 |
| Ignore repeated lexical terms | 56,111 → 59,858 | 5,175 → 6,456 | 142 → 70 | 10/10 → 10/10 |
| **Total** | **154,352 → 170,968** | **15,612 → 16,479** | **726 → 285** | **30/30 → 30/30** |

Codex CLI 0.180.0-alpha.5.1 reported cumulative input via `turn.completed.usage`. Cached input was 138,740 → 154,489, and output was 1,079 → 1,111. Input includes the pack. Uncached input subtracts cached input. The pack count uses brainkm's local tokenizer. These figures do not establish a billing change.

The first task had one more shell command with B. On the third, B read the full file while A used a targeted search. Tool choices varied across trials. All A trials preceded B, the default model ID was unrecorded, reasoning effort was low, and each pair ran once. No causal conclusion about agent costs follows from the +10.8% observed input change. Checks were separate from the agent prompts and scored after the runs. The original source passed 18/30. Both sets of edits passed 30/30. The task patches remain experiment artifacts, separate from the retrieval changes.

After correcting multi-topic recall, I regenerated the three B packs locally and verified byte equality with the packs used in the live runs. No additional live sessions were used. To rerun the local regression gate, use `brainkm bench run cma`. The evidence file records the separate pack-level replay of the ranking fixture, excluding abstention and off-topic controls.
