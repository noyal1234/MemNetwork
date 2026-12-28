# MemNetwork TUI audit · Phase 4.1

**Recommendation — fix settings persistence and review shortcuts before changing layouts.** An unchecked consent switch, a confirmed discard and a background review selection can all produce lasting changes that the user did not intend. A visual redesign alone would carry these behaviors forward.

[Browse 77 annotated screenshots](index.html) · [All SVG files](screens/) · [Test plan](#verification-plan)

Open `index.html` locally with the adjacent `screens` folder. Use the arrow keys to browse, slash to filter by screen or terminal size, and Escape to clear. The captures are from the running app. Nothing here is a proposed interface.

| Audited build | Scope | Existing suite |
|---|---|---|
| brainkm 0.9.3 · `4ee5fea` · Textual 8.2.8 | 4 screens, 12 wizard steps, 11 settings groups plus key entry, 3 custom dialogs, Help and command palette | 96 passed including 4 visual snapshots |

## First fixes

The four findings below can change stored data or permission settings. The reported disk values come from reading the temporary project's JSON, environment file, review queue and SQLite rows after the action. A screenshot alone cannot establish what was written. Reproduce only with disposable projects and dummy credentials.

### 01 · Cloud consent persisted against the displayed choice

[Saved state](screens/consent-toast.svg) · [Config save](../../../brainkm/brainkm/tui/screens/config_editor.py#L368) · [Form changes](../../../brainkm/brainkm/tui/widgets/config_form.py#L424)

1. In Config select Groq. The form automatically switches consent on.
2. Explicitly turn Cloud Distill Consent off. Save without changing providers.
3. The form and its pre-save state both showed false. The saved `capture.cloud_distill_acknowledged` was **true**. The success notification appeared while the switch still showed off.

The save handler forces the value back on for Groq. The provider checks this flag before processing. No upload was attempted in this test. Require explicit opt-in and honor withdrawal. If Groq needs consent, keep cloud processing disabled and explain the conflict beside the field. Test true → false, restart, and the next non-networked provider selection.

### 02 · Confirmed discard can later write a credential

[Prompt](screens/confirm.svg) · [Retained input](screens/discarded.svg) · [Unrelated save](screens/resave.svg) · [Navigation code](../../../brainkm/brainkm/tui/app.py#L160)

1. Toggle Auto Observe on and enter a dummy API key. Choose Dashboard and confirm Discard.
2. Reopen Config. The same screen instance was clean, yet Auto Observe was on and a 22-character masked draft remained. The stored switch was still off.
3. In a second run, change only Auto Hygiene after returning. Save wrote both the previously discarded switch and the dummy key to disk.

The navigation modal only calls `mark_clean()`. The separate **Discard button inside Config** reloaded the values and cleared the key correctly. Reuse one reset path. Wait for it to complete, clear the secret immediately and assert that subsequent saves leave the discarded fields and environment file untouched.

### 03 · Saving a key can replace unreadable project settings

[Load error](screens/malformed-key.svg) · [After Save](screens/overwritten.svg) · [Load handling](../../../brainkm/brainkm/tui/screens/config_editor.py#L221)

Open a project with malformed `.brain/config.json`. No settings forms mount. Enter a dummy key. Save becomes enabled even though loading failed. Saving replaced the original file with 5,283 bytes of defaults in this run. The load error remained under the success messages.

Block config writes until a valid baseline loads. Show the file, error and Retry action at the top. Any recovery or reset must be explicit and preserve the original. Test malformed JSON and schema failures by comparing original bytes before and after key edits.

### 04 · Dashboard shortcuts act on an unseen review row

[Before N](screens/n-before.svg) · [After N](screens/n-after.svg) · [Separate Y run](screens/y-after.svg) · [Bindings](../../../brainkm/brainkm/tui/screens/dashboard.py#L23)

Open Dashboard with one synthetic pending decision at 100×36. Without tabbing or scrolling, focus was on `dashboard-container` and the table began at row index 58. Pressing **N** removed the item from the queue and set `valid_until`, archiving it. In a separate project **Y** removed the item and raised its confidence from 0.45 to 1.0.

Limit Y/N to a visibly focused row or its detail dialog. State the record title and consequence before rejection, then provide Undo. The unfocused-key test must assert both unchanged queue files and unchanged database rows.

## Other reproducible findings

High priority means lost edits, a blocked workflow or incorrect setup guidance. Medium priority means the user can recover but must infer the correct state or find a hidden control.

| ID | Priority | Reproduction and observed behavior | Recommended acceptance check |
|---|---|---|---|
| 05 | High | In Config, edit a switch, focus the Dashboard button, press Q. The app exits with dirty state and no confirmation. Ordinary screen changes and palette navigation did prompt. | Route Quit through the same guard. Cancel retains the draft. Confirmed discard clears it. |
| 06 | High | Enter 17 in Max Neurons / Plan, then [clear the input](screens/empty.svg). Save stays available and writes 17. The [coercion handler](../../../brainkm/brainkm/tui/widgets/config_form.py#L424) ignores parse failures. | Keep invalid raw text visible, flag the field and block Save for empty or incomplete required numbers. |
| 07 | High | Open a new project. Press D before installing. [Dashboard](screens/no-install.svg) creates only `.brain/pending`. On [relaunch](screens/restart.svg) the presence of this folder bypasses setup. | Listing pending items should be read-only. Check initialization independently of folder existence. Test two consecutive launches. |
| 08 | High | Skip Install and the remaining optional steps in an empty directory. Both [single-app](screens/tall-12.svg) and [shared](screens/wiz-12.svg) completion say the project is set up. The directory was empty. | Track installed, skipped, failed and verified outcomes. Offer Resume setup when installation never ran. |
| 09 | High | Select two apps. [Shared completion](screens/wiz-12.svg) renders “Click below” and “You do need to start the brain for every chat”. Rich consumes `[Start Brain]` and `[not]` in the [instructions](../../../brainkm/brainkm/tui/screens/wizard.py#L443). | Render literal text or escape markup. Assert the **rendered** instructions name the button and state that one running server suffices. |
| 10 | High | Uncheck all clients and choose Run Step. [Install proposes Cursor](screens/no-clients.svg) because [the empty list is replaced](../../../brainkm/brainkm/tui/screens/wizard.py#L695). No installation was executed. | Stay on app selection and ask for an explicit choice. Allow a clearly labeled manual setup path if supported. |
| 11 | High | At [80×24](screens/small-action.svg), Graph Sync and Graph Status both read “[ Graph”. Two benchmarks both read “[ Bench:”. After Graph Status, [the focused log](screens/log-foc.svg) starts at row index 27 and the container stays at scroll offset 0. | Use fewer columns or a list. Show a distinct verb for every action. Selecting a command must visibly reveal progress and output. |
| 12 | High | On a fresh project the sidebar reports [Graph fresh](screens/dashboard.svg). [Graph Status](screens/graph-log.svg) reports no graph JSON, zero code nodes and unavailable. The [sidebar](../../../brainkm/brainkm/tui/screens/dashboard.py#L261) treats a false stale flag as sufficient. | Check availability before freshness. Show “Not built” with a Sync action, then distinguish stale, fresh and failed. |
| 13 | Medium | Enter [999999](screens/invalid.svg) in Max Neurons / Plan. Save disables correctly but the [reason](screens/invalid-bottom.svg) sits at row index 335 in the observed 120×40 view. | Put the reason next to the input. Make an error summary jump to the first invalid field. |
| 14 | Medium | Toggle Auto Observe on and back off. [Leaving still prompts](screens/small-confirm.svg) and Save remains enabled. | Compare the normalized draft to its baseline and track credential edits independently. |
| 15 | Medium | With Cursor alone, skip Cursor CLI. Forward navigation jumps from step 7 to 9. Back opens [the excluded Claude step](screens/back-claude.svg). | Use the same eligible step sequence for Next, Skip, Back and progress counts. |
| 16 | Medium | [First launch](screens/first-run.svg) opens step 2 automatically. At 120×40 Back starts at row index 48. At [80×24](screens/fresh-80.svg) only Cursor is visible. [Tab](screens/fresh-tab.svg) reveals navigation but loses context. | Keep the active question, progress and primary action visible. Collapse the log until needed. |
| 17 | Medium | Focus Review then resize to [80×24](screens/dash-80.svg). The queue heading shrinks to “R” against the hint. [Horizontal movement](screens/dash-80-bottom.svg) reveals the title but loses IDs. At [60×20](screens/dash-60.svg) little usable content survives. | Stack panels, shorten hints, lead with the title, keep selection visible and move secondary metadata to Detail. |

## UI direction

**Keep the existing Textual app.** The same operations already have a working CLI, service layer and keyboard entry points. The immediate problem is making each action and its consequences clear at ordinary terminal sizes. A separate web console would not resolve the persistence bugs.

| Area | Keep | Change first |
|---|---|---|
| [Dashboard](screens/dashboard.svg) | Status summary, refresh, review detail | Lead with project, capture state, active client wiring and pending work. Put unconfigured optional providers behind Diagnostics. Distinguish “not configured” from a configured provider failing. Show actual last capture when available. |
| [Config](screens/config.svg) | Bottom action row, live schema checks, masked inputs | Group by task with a keyboard-accessible section picker. Start with Capture, Retrieval, Integrations and Advanced. Keep key entry near the provider. Show changed fields, current validation and one Save result. |
| [Actions](screens/actions.svg) | Local service commands and streamed logs | Separate inspection, maintenance, benchmarks and removal. Keep progress visible and name the running operation. Replace dense button rows with a selectable list on small screens. Reserve a confirmation with an impact summary for destructive operations. |
| [Wizard](screens/tall-2.svg) | Multi-client choice and offline rules | Make the default path project → apps → review and install → verify. Offer semantic retrieval, CLI helpers, graph sync and visualization downloads only when relevant. |
| [Review](screens/detail.svg) | Title, body, confidence and provenance | Bring the pending count and next title above the fold. Show explicit Approve and Archive controls with focused keyboard shortcuts. |
| [Search](screens/search.svg) and [Help](screens/help-full.svg) | Slash and keyboard navigation | Label navigation, executable actions and CLI references separately. Replace the timed help notification with a dismissible, scrollable reference. Show shortcuts only where they apply. |

### Responsive behavior

These are proposed design targets. Measurements below are from the current build. Config height is the visible scroll area, excluding the footer and Save row. The action label width is the first button’s available content width. Row indices start at zero.

| Terminal | Config visible rows | Config maximum scroll | Action label cells | Proposed behavior |
|---|---:|---:|---:|---|
| 60×20 | 10 | 453 | 8 | One column with short commands. If unsupported, show a useful minimum-size message. |
| 80×24 | 14 | 372 | 12 | One pane, persistent actions, compact status, task list and reachable output. |
| 100×36 | 26 | 331 | 16 | Two panes only when their contents fit. Put long hints on demand. |
| 120×40 | 30 | 320 | 20 | Overview and pending work side by side. Keep setup navigation on screen. |
| 160×50 | 40 | 307 | 28 | Use extra space for a selected record or command preview. |

Use one focus treatment throughout. Keep violet for the current selection, reserve red for failures requiring action, and pair every status color with a word or symbol. Shorten the repeated project path in the header. Prefer one border per region, meaningful headings and aligned values over brackets around every action. Keep [ANSI fallback](screens/fallback.svg) legible without relying on color alone.

## Verification plan

1. **Persistence and review first.** Add regressions for 01–06 using temporary files, real save workers and database readback. Check Cancel, Discard, re-entry, unrelated writes, failures and app restart. Include a no-op test for each review shortcut outside the queue.
2. **Setup next.** Exercise new, partial and initialized projects. Verify zero, one and multiple clients, skipped and failed installation, Back after filtered steps, and the rendered completion text. Mock host changes and network calls.
3. **Layout and focus.** Start with 80×24 and 120×40. Capture top and bottom positions, errors, empty and populated review, open dialogs and hidden overflow. Assert the focused control intersects its visible container after every Tab and resize. Preserve Escape-to-cancel and the current default of keeping project memory on uninstall.
4. **Then prototype the dashboard and navigation.** Ask someone unfamiliar with the project to identify whether capture works, review one pending item, change one setting and find the output of Graph Status. Record misclicks and unassisted completion before expanding the design.

## Method and limitations

The audit used `BrainkmConfigureApp.run_test`, Textual Pilot input, direct form value changes, focus and scroll controls, and native Textual SVG exports. The installed version was 0.9.3. Temporary projects used migrated databases, one synthetic decision when needed, dummy credentials and a separate home directory. The gallery includes 150×58 and 150×60 views to show long steps and sections in full. Log timestamps were fixed for readability. External font imports were removed from the exports for offline viewing. Font appearance and some glyphs depend on the viewer.

The existing suite ran with `python -m pytest -q brainkm/tests/tui`. The additional checks used rendered text, geometry and saved state. Successful checks included refresh, review detail, Escape from dialogs, the in-form Discard button, the palette navigation guard, range validation and a default-off purge option. These are separate from the 96 existing tests.

No real client was installed or removed. No real key, paid API, provider upload, model download, live graph extraction or destructive repair was exercised. Hardware and reachability values reflect an isolated test environment. ANSI fallback was selected in the app. Physical terminal rendering, screen-reader behavior, long-running production workloads and cross-platform parity still need validation.
