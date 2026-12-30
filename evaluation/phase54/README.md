# Phase 5.4 held-out evaluation

Keep this directory evaluator-only. Freeze cases before comparisons, exclude them from tuning, and never expose this repository, the cache, transcripts from other trials or answer keys to evaluated agents. These are newly authored tasks on real code, not historical issue reports. Team decisions are synthetic. All projects use Python, so this tests domain transfer within one language.

| Upstream | Release | Domain |
| --- | --- | --- |
| pallets/click | 8.1.8 | CLI argument conversion |
| theskumar/python-dotenv | v1.0.1 | Configuration parsing and writes |
| pypa/packaging | 24.2 | Distribution filenames and versions |

Each pinned commit has two bug fixes, one refactor, three source lookups, two undocumented constraints, one superseded decision and one unanswerable question. See cases.py for pins and evaluator keys. No upstream code is distributed here.

## Setup from the repository root

```sh
source .venv/bin/activate
python evaluation/phase54/run.py fetch
python evaluation/phase54/run.py check
pytest -q evaluation/phase54/test_setup.py
python evaluation/phase54/run.py plan > /tmp/phase54.jsonl
```

Fetch populates the ignored .pytest_cache/phase54 directory. Check validates revisions, regression paths and hidden probes on disposable clones. A baseline bug must fail and a baseline refactor must pass. Neither command invokes an agent.

## After Phase 5

The plan has 720 scheduled attempts across four arms, capture and seed modes, and three repeats. Each arm occupies each order position 45 times. Keep modes separate. Lock model, effort, token and time limits, tool versions, competitor and pricing before execution. The external agent runner handles history ingestion and trials. This utility only prepares and checks them.

1. For each row run `python evaluation/phase54/run.py prepare "$id" "$repo"` with a new absolute path outside MemNetwork. Keep stdout JSON private. Mount only the new checkout in a fresh sandbox with a fresh memory store and no network. Keep generated client state outside tracked source. Give the agent only the prompt after history setup.
2. Source gets standard tools and no prior sessions. Markdown gets a searchable external log containing the supplied history in order. For both memory tools replay each capture record through normal session hooks in a separate preceding session with the same project identity. Never manually fix misses. In seed mode directly load the supplied facts with the indicated supersession link. Log ingestion errors and costs. Never inject the history directly into the task prompt.
3. Save the raw answer, trace and diff. Before adding evaluator files run `python evaluation/phase54/run.py score "$id" "$repo" < "$answer_file"` in an isolated evaluator environment. Scoring executes candidate code for edits. Use no credentials. Read-only scoring requires an exact trimmed answer and clean tree. Review wrong answers blind for stale paraphrases.
4. For edits also run the indicated upstream regression file with `PYTHONPATH=src python -m pytest` followed by that path in a separate project environment with upstream test dependencies. Establish baseline test health first. Require hidden checks, regressions and blind review of task completion and unnecessary edits. A passing probe alone cannot establish a refactor. Count timeouts and failures.

Record one row per trial ID with completion status, correctness, stale advice, reviewer verdict, corrections, total and unnecessary tool rounds, latency, capture cost, cached and uncached input tokens, output tokens and total cost. Count parallel calls as one round. Blindly label a round unnecessary only when it repeats available evidence without resolving uncertainty. Compare per-task means against source for the 30% reduction target. Report undefined ratios for zero denominators. Stratify by task type and mode, report source-only lookups separately from unavailable history, and divide all edit costs including failures by accepted patches. Bootstrap paired tasks within project keeping repeats together. Three stale cases provide limited evidence for a 95% target.

## Phase 5.5 competitive runner

Use the coordinator below for the automated version of the protocol. It replaces manual prepare/score calls. Use Python 3.12 with the editable brainkm install, Git, Docker and Node 26 with native TypeScript support.

```sh
source .venv/bin/activate
python evaluation/phase54/run.py fetch
python evaluation/phase54/compete.py fetch
docker build -t brainkm-eval:phase55 evaluation/phase54
python evaluation/phase54/run.py check
python evaluation/phase54/compete.py check
pytest -q evaluation/phase54
python evaluation/phase54/compete.py run --all
```

The last command prints a plan only. The two checks validate pristine behavior, pinned competitor search and upstream test health. No model credentials are needed for these steps.

The external model must implement HTTPS Chat Completions with function calls, reasoning_effort, max_completion_tokens and usage reporting. The runner sends task prompts, prior conversation and requested tool results to that endpoint. Only trust an approved endpoint. Keep the bearer key in BENCH_API_KEY. An example JSON configuration follows. Replace model and all three illustrative prices with the selected deployment and actual USD rates before running.

```json
{
  "endpoint": "https://example.invalid/v1/chat/completions",
  "model": "replace-me",
  "effort": "medium",
  "seconds": 180,
  "max_turns": 15,
  "max_completion_tokens": 4096,
  "usd_per_million": {"input": 1, "cached": 0.1, "output": 4}
}
```

Only after the benchmark freeze, run with an explicit live opt-in. This can incur charges for up to 720 attempts with multiple model requests per attempt. Use --trial with a scheduled ID in place of --all for one attempt. Use a private output directory and one coordinator per directory.

```sh
python evaluation/phase54/compete.py run --all --live --config "$CONFIG" --out "$OUT"
python evaluation/phase54/report.py blind "$OUT"
# Complete the review packets before aggregating.
python evaluation/phase54/report.py summary "$OUT"
```

A manifest locks code, configuration, upstream revisions, Node and scorer image on resume. A runner error saves partial usage and stops the batch. Repeating the command skips recorded attempts including errors. Retain failures. Treat hard interruptions without a result file as incomplete and investigate before restarting. Prices cover reported model tokens only. Local rules and BM25 have no API fee. Missing provider usage on aborted requests can understate spend. Reconcile with billing before reporting cost.

### Scope and controls

- One common agent loop exposes tracked-file search and read, plus unique replacements in existing src Python files for edit tasks. No shell, arbitrary paths, host environment, hidden probes or gold keys are exposed through these tools. Regression tests and probes execute after the attempt in separate offline, unprivileged containers with read-only checkouts. The remote model has no direct checkout mount.
- Memory arms add the same keyword search tool. Markdown does literal token matching. brainkm runs rules-based SessionEnd per transcript, then recall_live against an ephemeral brain. The competitor is [agentmemory-local](https://github.com/DorianGallo/agentmemory-local/tree/1813d08cbff6fbd697768382db008b7d3248141a). The bridge loads upstream buildSyntheticCompression and SearchIndex from pinned Git objects with TypeScript import extensions adjusted for Node. It maps each prior user/assistant pair to one prompt observation with assistant text as output. Seed mode bypasses compression and excludes explicitly retired facts from its active index. Capture mode receives no retirement labels. This measures component behavior, excluding full plugin hooks, automatic startup injection, vector search and hybrid reranking.
- Give reviewers only the shuffled-by-random-filename blind directory. Tool behavior may still suggest an arm. Set review to true or false for edits based on completeness and unnecessary changes. Set corrections and unnecessary_rounds to nonnegative integer counts for every trial. Automated failures cannot be approved. The summary requires the complete schedule, separates modes and task types, and reports paired bootstrap intervals for unnecessary-round reduction. Null denotes an undefined ratio or interval. Stale counts are exact matches to retired answers. Inspect paraphrases separately. Capture logs and tool traces are retained for separate precision review.
