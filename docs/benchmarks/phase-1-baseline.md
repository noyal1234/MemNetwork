# Phase 1 offline baseline

The starting revision was `8567d9d`. Both runs used Python 3.12.16 on macOS, the
same source corpus from that revision, SQLite, and the cached `cl100k_base`
tokenizer. Each run used the implementation under test from the editable install.
No model credentials or live agent workloads were required.

| Suite | Before | After |
|---|---:|---:|
| Eval | 84/86 | 86/86 |
| Retrieval within eval | 9/9 | 9/9 |
| Tasks within eval | 22/23 | 23/23 |
| Common Memory Axes | 78/78 | 78/78 |
| Decision and structure scorecard | 8/8 | 8/8 |
| Token | 10/10 | 10/10 |
| Compare | 4/4 | 4/4 |
| Cost model | 6/6 | 6/6 |
| Staleness | 8/8 | 8/8 |
| Scale | 8/8 | 8/8 |

The baseline missed `para_mcp_dispatch`, which also failed the aggregate task
check. The dispatch memory shared only “MCP” with the query. The overlap filter
now counts forms of “delegate” and “dispatch” as one routing concept. A separate
matching term is still required. The final pack included the answer in 124
tokens and eval exited successfully. Recall@5 stayed at 0.907 across 54 queries.
No benchmark fixtures or pass thresholds changed.

The synthetic 10,000-node scale test measured p95 recall at 20.5 ms before and
20.5 ms after. These are individual runs with other tests running concurrently.
The eval loaded profile used a newly migrated database without live project
history. Use the scale test to assess performance at larger corpus sizes.

LongMemEval-S reported a skip because its dataset was unavailable. Live provider
judging and external agent end-to-end benchmarks were excluded.

## Multi-process capture

The initial cold-start run exposed a WAL lock and duplicate schema migrations.
After fixing both races, three runs with 12 processes and 20 rounds each and one
with 16 processes and 32 rounds passed. Each process attempted one shared capture,
one private capture and one forced replay per round, for 3,696 capture calls.
The largest run produced 544 distinct sessions with 544 chunks and 544 source
links. SQLite integrity, foreign keys and both external-content FTS indexes
passed verification. This measures concurrent local processes using rules
distillation.

```bash
BRAINKM_STRESS_CLIENTS=16 BRAINKM_STRESS_ROUNDS=32 python -m pytest -q brainkm/tests/test_capture_processes.py
```

## Historical repair

Five handovers on revision `8567d9d` produced ten chunks and four copies of
the fallback context in an isolated project. Repair left two distinct chunks
and one active context memory. Replaying four more checkpoints with the updated
code left the counts unchanged. Tests cover rollback, source links, duplicate
pins, deliberate repetition, separate sessions and conflicting histories.

## Reproduce from the repository root

Activate the development environment and run the following in Bash. The separate
corpus keeps benchmark calibration and database writes away from the development
project. The comparison suite needs source files, and loaded latency needs a
migrated database even when task fixtures are enabled.

```bash
set -eo pipefail
source .venv/bin/activate
export PYTHONPATH="$PWD/brainkm"
export HF_HUB_OFFLINE=1
python -c 'import tiktoken; tiktoken.get_encoding("cl100k_base")'
corpus=$(mktemp -d)
git archive 8567d9d | tar -x -C "$corpus"
python -c 'from pathlib import Path; import sys; from brainkm.db.migrate import migrate; migrate(project_dir=Path(sys.argv[1]))' "$corpus"
rc=0
for suite in eval cma scorecard compare token cost staleness scale; do
  brainkm bench run "$suite" --project-dir "$corpus" --fixture-only --profile both || rc=$?
done
exit "$rc"
```
