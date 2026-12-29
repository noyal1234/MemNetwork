# Automatic memory routing and benchmark corrections

Compared the pre-edit 0.9.3 package (working tree at `cffc81c`) with the patched package. The version number is unchanged. [Recorded counts](routing-replay.json) · [Replay script](../../brainkm/scripts/bench_routing.py)

## Hook overhead

Each client received the same 29 synthetic events in fresh sessions. The replay invokes the actual hook handlers with a seeded file fact. It counts calls to the real context pack compiler and tokens in returned `additional_context`. It does not run an agent, measure explicit MCP calls, or include session-start context, model replies, cache pricing or client wrappers. The same normalized inputs are used across clients, regardless of which hooks a particular installation enables.

| Client | Pack lookups before → after | Hook messages before → after | Hook tokens before → after | Reduction |
|---|---:|---:|---:|---:|
| Claude | 8 → 2 | 29 → 12 | 1,962 → 884 | 54.9% |
| Codex | 8 → 2 | 8 → 2 | 219 → 54 | 75.3% |
| Cursor | 8 → 2 | 8 → 2 | 219 → 54 | 75.3% |
| Antigravity | 8 → 2 | 8 → 2 | 219 → 54 | 75.3% |

Six read-only shell commands account for all six avoided lookups per client. Write and Edit both retained context. The other inputs were six routine prompts, three direct search tools and the twelve Core questions from the repository and memory fixtures. Claude stopped nudging on all nine routine prompt/search events, kept four of six repository nudges and retained all six memory prompts. The other hosts already omitted initial tool-loading reminders. A reminder is not evidence that an agent successfully used memory.

These are regression examples used during development. The workload deliberately includes many simple reads and one relevant seeded fact. Different command mixes, repeated turns, language or phrasing can change the result. The intent rules recognize English cues and can miss implicit requests. Explicit MCP access remains available.

## Scoring controls

Both packages used the same source tree for file baselines and separate clean project databases. A previous live-task implementation inserted a policy fact, so its total can vary by checkout and ranking. The revised scorer does not seed live tasks, ignores query echoes and headings, and withholds savings on missing evidence.

| Suite | Before | After |
|---|---:|---:|
| Fresh live token checks | 10/10 | 0/10 |
| Fresh compare | 4/4 | 0/4 |
| Fresh task | 13/23 | 0/23 |
| Seeded task | 23/23 | 23/23 |
| Seeded token checks | 10/10 | 10/10 |
| CMA checks | 78/78 | 78/78 |
| Retrieval checks | 9/9 | 9/9 |
| Staleness checks | 8/8 | 8/8 |
| Decision and structure checks | 8/8 | 8/8 |

The three fresh suites are negative controls. Their nonzero exits are expected. The seeded tasks used 1,797 pack-text tokens in both versions against 15,594 selective-read tokens. CMA recall at budget held at 81.0%, with 72.7% of IDs outside the gold set. Improved routing did not improve retrieval ranking in this experiment.

Agent errors now fail even if a file checker already passes. The protocol scorecard reports incomplete token coverage and suppresses comparative percentages when an arm lacks measurements. Memory fixture version 2 changes synthetic numeric answers that matched unrelated benchmark metrics in project docs. The question texts are unchanged.

## Reproduction

Run in a disposable checkout with the package installed. For a baseline replay, point `PYTHONPATH` at the old package parent while invoking the new replay script. The token counts use the project's tokenizer. Hook runs can update rolling scores in the current directory.

```sh
python brainkm/scripts/bench_routing.py
brainkm bench run token --live --project-dir .
brainkm bench run token --project-dir .
brainkm bench run compare --project-dir .
brainkm bench run task --project-dir .
brainkm bench run task --fixture-only --project-dir .
for suite in cma retrieval staleness scorecard; do
  brainkm bench run "$suite" --project-dir .
done
python brainkm/scripts/codex_endtask_harness.py --adaptive-routing --dry-run
```

The optional Codex mode supplies the packaged rules in the prompt instead of forcing an MCP call. It permits skips and rejects control-arm leakage. It is separate from historical forced-use trials. Only the dry run was exercised. The existing live harness requires bypassing sandbox and approval checks. No live model sessions were launched. Client guidance changes apply on installation or refresh. No local client settings were rewritten.
