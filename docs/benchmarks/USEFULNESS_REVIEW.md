# Does brainkm improve coding work?

Review of the 0.9.3 working tree at `cffc81c` and four earlier agent experiments. The local checkout had unrelated edits. I reran offline benchmarks and reanalyzed 144 recorded attempts. I did not run new paid agent sessions, benchmark competitors locally or observe a populated downstream installation.

**Recommendation** — Use brainkm for recurring work where decisions would otherwise disappear between sessions. Keep direct code search available for simple lookups. Treat savings as workload dependent. The evidence supports better access to recorded facts. It does not establish fewer bugs, better maintainability or lower bills across projects.

## What happened when agents actually used it?

Each experiment used six tasks repeated three times per arm. Each set had four knowledge questions and two change checks. The unit of generalization is closer to six tasks than 18 independent problems. The first three rows share tasks. Results are paired within host, never pooled across models.

| Historical run and raw data | Passes with / without | Mean prompt tokens with / without | Change | Pairs using fewer tokens |
|---|---:|---:|---:|---:|
| [Cursor, repo facts](2026-07-30-endtask-cursor-core.ndjson) | 18/18 vs 17/18 | 71,115 / 102,091 | −30.3% | 10/17 |
| [Antigravity, repo facts](2026-07-22-endtask-antigravity-core.ndjson) | 18/18 vs 12/18 | unavailable | unknown | unknown |
| [Codex, repo facts](2026-08-02-endtask-codex-core.ndjson) | 16/18 vs 17/18 | 91,433 / 42,905 | **+113.1%** | 0/18 |
| [Codex, memory-only facts](2026-08-03-endtask-codex-memory-core.ndjson) | 18/18 vs 2/18 | 170,128 / 204,602 | −16.8% | 9/18 |

The trials used 0.8.1 (Antigravity) and 0.9.0 (Cursor and Codex). Change is the ratio of arm means minus one. Pairs match task and repeat. One Cursor control returned an error with no token count but passed the file checker. The table preserves the recorded grades and excludes missing usage from means. Using only 17 matched pairs gives −32.6%. Prompt usage includes repeated context on Codex. Cache pricing, completion tokens and the cost of creating and maintaining the memory can change the economics.

**Where the effect came from**

- On [repo-answerable tasks](../../brainkm/brainkm/bench/fixtures/endtask_v1.json), both change checks already passed in the repository. They check a default and the presence of a fixture. All three hosts got 6/6 in both arms. Cursor's knowledge questions used 46% fewer tokens on average, while its change checks averaged 76,337 vs 40,202 measured tokens. All observed pass differences came from knowledge questions.
- On ordinary Codex tasks the agent took 4.1 vs 2.5 rounds and averaged 27.8 vs 19.4 seconds. It used more tokens on every matched attempt. An always-on lookup can cost more than simply searching the source.
- The [memory fixture](../../brainkm/brainkm/bench/fixtures/endtask_memory_v1.json) deliberately puts the required facts outside the working tree. Knowledge scores were 12/12 vs 1/12. Two small configuration edits scored 6/6 vs 1/6. This is real evidence that agents can apply a stored convention. It assumes successful capture and compares against a control missing the information. A decision log containing the same facts is the crucial missing comparison.
- The memory result is stronger for correctness than cost. Three of six tasks used more tokens on average. Excluding the superseded-budget question and its repeats changes the aggregate from 16.8% savings to a 1.9% increase. This sensitivity check shows why the mean is fragile.

## What the local benchmarks measure

| Offline check | Observed on 0.9.3 | Interpretation |
|---|---|---|
| CMA | 34/42 packs contained a gold ID, mean 178 tokens, 72.7% non-gold IDs | 78/78 checks passed, yet eight packs missed the labeled target. Additional IDs may still be useful. |
| Retrieval | 100% recall@5 on 54 ranking queries against 36 records | Small regression set. Five abstention and five topic-isolation checks passed. |
| Staleness and scorecard | 5/5 replacements ranked first, 1/1 clean stale pack, 4/4 decisions and 4/4 structure checks | Limited coverage of conflicting history. |
| Seeded task | 23/23 packs contained all answer terms vs 16/23 selective source excerpts | Still 23/23 after stripping the echoed query. Pack text totaled 1,797 vs 15,516 tokens, an 88.4% reduction before protocol or agent overhead. |
| Fresh project task | 13/23 passed with zero included IDs in every pack | The question alone matched the same 13. Mean gold-term coverage was 67% vs 78% for selective excerpts. |
| Fresh project compare | 4/4 passed with zero included IDs, reported 100% reduction after rounding | All four skipped fact validation. Empty results are unusable evidence of savings. |

The [95.2% headline](2026-07-21-antigravity-live.md) comes from three related queries compared with the same 20,293-token file dump. Mean pack text was 983 tokens. Using the reported JSON sizes gives about 93.0% savings. Two historical payloads were 1,550 and 1,585 tokens, over today's 1,500 target. This is a historical measurement, not evidence of a current cap violation.

**Fix measurement first.** The [renderer](../../brainkm/brainkm/services/retrieval/pack_render.py) echoes the query and the [task scorer](../../brainkm/brainkm/bench/task_bench.py) matches substrings anywhere in the pack. Score only retrieved content, test that an empty pack fails answerable questions, and report abstention separately. Suppress savings claims when required evidence is absent. Show both Codex trials alongside the README badge.

To reproduce, use a disposable checkout with the package installed and run from its root. The live task command initializes a database and writes a policy record. Some suites update rolling scores in the current directory. A directory without the source files is an invalid selective-read baseline.

```sh
for suite in cma retrieval staleness scorecard task compare
do
  brainkm bench run "$suite" --project-dir .
  echo "$suite exit $?"
done
brainkm bench run task --project-dir . --fixture-only
```

The fresh task suite exited 1. The other listed checks exited 0. For the query control, apply the task scorer's case-insensitive substring check to each scenario's query alone. For the seeded comparison, remove lines beginning with `Query:` before checking all answer terms. These tests measure text availability, not generated answers.

## GitHub alternatives

| Alternative | What to compare | Evidence |
|---|---|---|
| [agentmemory-local](https://github.com/DorianGallo/agentmemory-local/blob/main/benchmark/LONGMEMEVAL.md) | Local retrieval | On the same 500-question LongMemEval-S recall-any@5 definition, [brainkm 0.5.0](2026-07-19-longmemeval-s-full.md) reported 93.4% vs their 86.2% BM25, 95.2% hybrid and 96.6% vector-only. Independent reports, no shared token limit. This tests conversational retrieval. |
| [Claude-Mem](https://github.com/thedotmack/claude-mem) | Automatic cross-session capture and AI compression | Compare capture accuracy, stale advice and total operating cost against brainkm's offline rules. |
| [Serena](https://github.com/oraios/serena) | Semantic code navigation and editing | A strong baseline for symbol and reference tasks where the answer is already in source. |
| [RTK](https://github.com/rtk-ai/rtk) | CLI output compression | Its advertised 60–90% applies to common command output. Compare on log-heavy tasks using whole-session usage. |

The strongest differentiator to test is the combination of local decision history, source navigation and bounded context across clients. There is no matched coding study here establishing a winner.

## The next study that would change the recommendation

1. Choose three unrelated projects and ten held-out tasks each. Include bug fixes, refactors, routine lookups, undocumented constraints, superseded decisions and questions with no answer.
2. Replay identical prior sessions through automatic capture. Compare normal agent tools, a searchable Markdown decision log with the same history, brainkm and a competing memory tool. Separately seed identical facts to isolate retrieval from capture.
3. Use clean branches, the same model and effort, counterbalanced order and three repeats. Record errors even when the starting tree passes a checker. Require a failing pre-fix test for bug tasks, hidden acceptance tests, existing regression tests and blind review of unnecessary edits.
4. Report success by task type, stale advice, human corrections, latency and total cost per accepted patch including failed attempts, capture, cached and uncached input and output. Estimate uncertainty by resampling tasks, keeping repeats together.
5. Adopt by workload where quality improves at acceptable cost or costs fall without losing quality. Until then, route historical questions to memory and simple source questions to search.
