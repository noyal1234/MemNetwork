---
name: brainkm-routing
description: >-
  When to use brainkm MCP tools (recall, context_pack, traverse, trace_changes,
  feedback) vs project search. Prefer file-seeded recall and verify packs in
  source. Install with brainkm install.
---

# brainkm tool routing

brainkm is this project's brain (`.brain/brain.db`). It complements Grep and project
search — it does not replace them.

## When to use memory

Use source search for definitions, current defaults, targeted reads, routine tests and
mechanical edits. Skip memory when the source or recent verified context answers the
question. For missing history, project conventions, cross-file impact or unfamiliar
multi-file work, choose one relevant tool. Verify in source and avoid repeating a lookup
unless the question or evidence changes.

Use the injected pack first. If it answers the question, skip another memory call.
For related files, pass up to five paths or symbols together in one `context_pack`
using `seed_refs`. Request `summary_first=false` for exact wording. On abstention,
check the relevant source before retrying with new evidence.

| Question | Tool |
|----------|------|
| Why did we choose X? Past decision / pivot | `recall` (uses `decision_trail`) |
| What calls / imports X? Blast radius / impact | `traverse` (`impact_summary` + linked neurons) |
| What changed in this file recently and why? | `trace_changes` (live git + commit joins) |
| Understand a module before editing 3+ files | `context_pack` (include path or symbol) |
| What did we learn about `auth.ts`? | `recall` / `context_pack` with that path in the query |
| Pin, correct, or archive durable truth | `remember` (`action=pin\|correct\|archive`; hooks are primary capture) |
| Prior recall/pack node was clearly the answer or wrong | `feedback` (`signal=used\|wrong` on those `node_id`s; skip routine packs) |
| Recurring failure or unexplained regression | `recall` with a sanitized symptom if prior fixes may help |
| "This worked before — what broke it?" | `trace_changes` (regression bisect) |
| You just solved a non-obvious failure | `remember` (`subtype=error`) — else it stays a raw chunk and won't rank |

## Deferred tools

Use `ToolSearch` once when a brainkm tool is first needed. Pass `session_id` from the
hook on each call. The session snapshot is frozen. Refresh stale or incomplete evidence
when a decision depends on it.

## Rules

1. Include a **file path or symbol** in `context_pack` / `recall` queries when possible.
2. Packs are hints — **always verify in source** before editing.
3. Prefer fewer injected tokens over trusting noise; `recall` abstains on weak matches.
4. Optional provenance: pass `include_sources=true` on recall/context_pack when debugging trust.
5. If graph looks empty/wrong, check `brain_stats` — stale graphs auto-queue refresh, or run
   `brainkm graph sync`.
6. Grep finding a file does **not** replace recall/traverse/context_pack for decisions /
   blast-radius / multi-file context.
7. After a recall/pack clearly helped (or misled), call `feedback` — do **not** call
   `checkpoint` (PreCompact already handovers).

## Lifecycle (mental model)

`observation` → `episode` → semantic `memory` → `procedure`, with `about_file` / `about_symbol` / `mentions_concept` edges linking chat truth to code.
