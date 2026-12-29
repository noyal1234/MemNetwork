"""Disposable Textual prototype. Compare overview, task list and reader with ←/→.
Can someone verify capture, review a decision, change capture and find Graph Status?
All data and operations are simulated. Run with --variant A, B or C.
"""

import argparse
from string import Template

from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, OptionList, Static

from brainkm.tui.theme import active_tokens

NAV = {"d": "Dashboard", "c": "Config", "a": "Actions", "w": "Wizard"}
VARIANTS = ["A · Overview", "B · Tasks", "C · Reader"]
ITEMS = [
    (
        "Keep memory scoped to each project",
        "Each project keeps its own .brain directory to avoid mixing search results.",
    ),
    (
        "Use offline rules for session summaries",
        "Default to local extraction so capture works without a provider key.",
    ),
    (
        "Refresh the code graph after edits",
        "Batch edits before rebuilding the graph to avoid repeated work during a refactor.",
    ),
]
COLORS = active_tokens()


class Review(ModalScreen):
    BINDINGS = [
        ("escape", "cancel", "Cancel"),
        ("y", "approve", "Approve"),
        ("n", "archive", "Archive"),
    ]

    def __init__(self, item):
        super().__init__()
        self.item = item
        self.confirming = False

    def compose(self):
        with Vertical(classes="dialog"):
            yield Static("REVIEW   /   Decision", classes="heading")
            yield Static(self.item[0], classes="title")
            yield Static(self.item[1])
            yield Static("Confidence 0.45   ·   Cursor session   ·   10:42", classes="muted")
            yield Static("Approve to raise confidence to 1.0.", id="impact")
            with Horizontal():
                yield Button("Y  Approve", id="approve")
                yield Button("N  Archive", id="archive")
                yield Button("Esc  Cancel", id="cancel")

    def action_cancel(self):
        self.dismiss()

    def action_approve(self):
        if not self.confirming:
            self.dismiss("Approved")

    def action_archive(self):
        if self.confirming:
            return
        self.confirming = True
        self.query_one("#impact", Static).update("Remove this decision from review and recall?")
        self.query_one("#approve").display = False
        self.query_one("#archive", Button).label = "Confirm archive"
        self.query_one("#cancel").focus()

    def on_button_pressed(self, event):
        event.stop()
        if self.confirming and event.button.id == "archive":
            self.dismiss("Archived")
            return
        getattr(self, "action_" + event.button.id)()


class Finder(ModalScreen):
    BINDINGS = [("escape", "dismiss", "Close")]
    entries = {
        **{k: f"Go to     {v}" for k, v in NAV.items()},
        "status": "Run       Graph Status",
        "diag": "Inspect   Diagnostics",
        "cli": "CLI help  brainkm graph status",
    }

    def compose(self):
        with Vertical(classes="dialog"):
            yield Input(placeholder="Search destinations and commands", id="search")
            yield OptionList(*self.entries.values(), id="results")
            yield Static("Enter  Open     ↓  Results     Esc  Close", classes="muted")

    def on_input_changed(self, event):
        options = self.query_one(OptionList)
        options.clear_options().add_options(
            [
                v
                for v in self.entries.values()
                if event.value.lower() in v.split(maxsplit=1)[1].lower()
            ]
        )

        if options.option_count:
            options.highlighted = 0

    def on_key(self, event):
        if event.key == "down" and self.query_one(Input).has_focus:
            event.stop()
            self.query_one(OptionList).focus()

    def on_input_submitted(self):
        self.query_one(OptionList).action_select()

    def on_option_list_option_selected(self, event):
        event.stop()
        self.dismiss(next(k for k, v in self.entries.items() if v == event.option.prompt))


class Help(ModalScreen):
    BINDINGS = [("escape", "dismiss", "Close")]

    def compose(self):
        with Vertical(classes="dialog"):
            yield Static("KEYBOARD GUIDE", classes="heading")
            with VerticalScroll():
                yield Static(
                    "Navigation\nD  Dashboard    C  Config    A  Actions    W  Wizard\n"
                    "/  Search       Tab / Shift+Tab  Move focus\n\n"
                    "Review\n↑ ↓  Select a title    Enter  Open decision\n"
                    "In detail only    Y  Approve    N  Request archive\n"
                    "Esc  Cancel       U  Undo last archive on dashboard\n\n"
                    "Dashboard\nR  Refresh    G  Graph Status    I  Diagnostics\n"
                    "← →  Compare layouts    Q  Quit\n\n"
                    "CLI reference\nbrainkm graph status\nbrainkm diagnostics"
                )
            yield Button("Esc  Close")

    def on_button_pressed(self, event):
        event.stop()
        self.dismiss()


class Prototype(App):
    ENABLE_COMMAND_PALETTE = False
    BINDINGS = [(k, f"go('{k}')", v) for k, v in NAV.items()] + [
        ("q", "quit", "Quit"),
        ("slash", "find", "Search"),
        ("question_mark", "help", "Help"),
        ("left", "cycle(-1)", "Previous"),
        ("right", "cycle(1)", "Next"),
        ("escape", "go('d')", "Home"),
        ("u", "undo", "Undo"),
        ("r", "reload", "Refresh"),
        ("g", "go('status')", "Graph Status"),
        ("i", "go('diag')", "Diagnostics"),
    ]
    CSS = Template(
        """
    Screen { background: $surface; color: $text; padding: 0 2; }
    ModalScreen { padding: 0; align: center middle; background: $surface 80%; }
    Horizontal { height: 1; }
    Button {
        border: none;
        min-width: 3;
        width: auto;
        height: 1;
        padding: 0 1;
        margin-right: 0;
        background: $surface_high;
        color: $text;
    }
    Button:hover { background: $border; }
    Button.current { color: $primary; text-style: bold underline; }
    Button:focus, OptionList:focus > .option-list--option-highlighted {
        background: $primary_container;
        color: white;
        text-style: bold;
    }
    .heading { color: $primary; text-style: bold; height: 1; }
    .title { text-style: bold; margin: 1 0; }
    .muted { color: $text_muted; }
    #brand .heading { width: auto; }
    #brand { margin: 1 0; }
    #demo { width: 1fr; text-align: right; color: $warning; }
    #home, .page { height: 1fr; margin: 1 0; }
    .panel { border: round $border; padding: 0 1; background: $surface_alt; }
    .panel:focus-within { border: round $primary; }
    #overview { height: auto; }
    #pending { height: 1fr; }
    #summary { height: auto; }
    #tools, #controls { margin-top: 1; }
    OptionList, OptionList:focus { background: transparent; border: none; padding: 0; height: 1fr; }
    OptionList > .option-list--option { padding: 0 1; }
    OptionList > .option-list--option-highlighted { background: $surface_high; color: $primary; }
    #message { height: 1; color: $warning; }
    #switcher { align-horizontal: center; background: $surface_container; }
    #variant { width: 16; text-align: center; color: $primary; }
    .dialog {
        width: 62;
        height: auto;
        max-height: 95%;
        border: round $primary;
        background: $surface_container;
        padding: 1 2;
    }
    .dialog VerticalScroll { height: 12; }
    #impact { margin: 1 0; color: $warning; }
    #results { height: 8; }
    #output { margin: 1 0; }
    .wide #home { layout: horizontal; }
    .wide #overview { width: 2fr; height: 1fr; margin-right: 1; }
    .wide #pending { width: 3fr; }
    .wide .panel { padding: 1 2; }
    .wide #summary, .wide #queue { margin-top: 1; }
    .tasks #home { layout: vertical; }
    .tasks #overview { dock: bottom; width: 100%; height: auto; margin: 0; }
    #build, #review { display: none; }
    .tasks #build, .tasks #review { display: block; }
    .tasks #pending { width: 100%; }
    .reader #queue { height: 1; }
    #archive { width: 20; }
    .wide #preview { border-top: solid $border; padding-top: 1; }
    #preview { height: 1fr; }
    """
    ).substitute(COLORS)

    def __init__(self, variant="A"):
        super().__init__()
        self.variant = "ABC".index(variant)
        self.page = "d"
        self.pending = ITEMS.copy()
        self.archived = None
        self.capture = True
        self.graph = "Not built"

    def compose(self) -> ComposeResult:
        with Horizontal(id="brand"):
            yield Static("brainkm  /  MemNetwork", classes="heading")
            yield Static("PROTOTYPE · Sample data", id="demo")
        with Horizontal():
            for key, name in NAV.items():
                yield Button(f"{key.upper()} {name}", id=key)
            yield Button("/ Search", id="find")
            yield Button("? Help", id="help")
        with Vertical(id="home"):
            with Vertical(id="overview", classes="panel"):
                yield Static("PROJECT OVERVIEW", classes="heading", id="overview-title")
                yield Static(id="summary")
                with Horizontal(id="tools"):
                    yield Button("Review next", id="review")
                    yield Button("Graph Sync", id="build")
                    yield Button("G Graph Status", id="status")
                    yield Button("I Diagnostics", id="diag")
            with Vertical(id="pending", classes="panel"):
                yield Static(id="count", classes="heading")
                yield OptionList(id="queue")
                yield Static(id="preview")
                yield Static("No decisions waiting for review.", id="empty")
                yield Static("↑ ↓ Select    Enter Review", id="hint", classes="muted")
        with Vertical(classes="page panel", id="other"):
            yield Static(id="section", classes="heading")
            with Horizontal(id="controls"):
                yield Button("Graph Status", id="check")
                yield Button("Graph Sync", id="sync")
                yield Button("Diagnostics", id="inspect")
                yield Button("Toggle auto observe", id="toggle")
                yield Button("D Dashboard", id="back")
            yield Static(id="output")
        yield Static(id="message")
        yield Static("Tab Move    R Refresh    Q Quit", id="keys", classes="muted")
        with Horizontal(id="switcher"):
            yield Button("←", id="prev")
            yield Static(id="variant")
            yield Button("→", id="next")

    def on_mount(self):
        self.update_queue()
        self.action_go("d")

    def on_resize(self, event):
        self.screen_stack[0].set_class(event.size.width >= 100 and event.size.height >= 32, "wide")
        if self.is_mounted and self.screen_stack[0].query("#summary"):
            self.render_home()

    def put(self, name, value):
        self.screen_stack[0].query_one("#" + name, Static).update(value)

    def update_queue(self, index=0):
        queue = self.screen_stack[0].query_one("#queue", OptionList)
        queue.clear_options().add_options([title for title, _ in self.pending])
        if self.pending:
            queue.highlighted = min(index, len(self.pending) - 1)
        for name in ("queue", "hint"):
            self.screen_stack[0].query_one("#" + name).display = bool(self.pending)
        self.screen_stack[0].query_one("#empty").display = not self.pending
        self.query_one("#review").disabled = not self.pending
        self.put("count", f"PENDING REVIEW   /   {len(self.pending)}")
        self.render_home()

    def render_home(self):
        wide = self.screen_stack[0].has_class("wide")
        tasks = self.variant == 1
        self.screen_stack[0].set_class(tasks, "tasks")
        self.screen_stack[0].set_class(self.variant == 2, "reader")
        self.put("variant", VARIANTS[self.variant])
        state = f"[{COLORS['success']}]● On[/]" if self.capture else "○ Off"
        self.put("overview-title", "NEXT TASKS" if tasks else "PROJECT OVERVIEW")
        if tasks:
            summary = (
                f"Auto observe {state}   ·   Last capture 10:42   ·   Cursor + Codex wired\n"
                f"Graph {self.graph}   ·   {len(self.pending)} decisions pending"
            )
        elif wide:
            summary = (
                f"Auto observe    {state}\n"
                f"Last capture    Today, 10:42\nDistillation    Offline rules\n\n"
                "CLIENT WIRING\n\nCursor          Connected\nCodex           Connected\n"
                f"Shared brain    Running\n\nCODE GRAPH\n\nStatus          {self.graph}"
            )
        else:
            summary = (
                f"Auto observe   {state}        Last capture   Today, 10:42\n"
                f"Clients        Cursor + Codex connected    Graph   {self.graph}"
            )
        self.put("summary", summary)
        self.screen_stack[0].query_one("#preview").display = bool(self.pending) and (
            self.variant == 2 or (wide and not tasks)
        )
        self.preview()

    def preview(self):
        index = self.screen_stack[0].query_one("#queue", OptionList).highlighted
        if index is not None and index < len(self.pending):
            self.put(
                "preview",
                ("[b]Selected decision[/b]\n\n" if self.screen_stack[0].has_class("wide") else "")
                + self.pending[index][1]
                + "\nDecision  ·  0.45 confidence  ·  Cursor",
            )

    def on_option_list_option_highlighted(self):
        self.preview()

    def on_option_list_option_selected(self, event):
        event.stop()
        item = self.pending[event.option_index]

        def finish(result):
            if result:
                if result == "Archived":
                    self.archived = item
                self.pending.remove(item)
                self.update_queue(event.option_index)
                self.put(
                    "message", f"{result} · {item[0]}" + ("   U Undo" if self.archived else "")
                )
                if not self.pending:
                    self.query_one("#status").focus()

        self.push_screen(Review(item), finish)

    def action_undo(self):
        if self.page == "d" and self.archived:
            self.pending.append(self.archived)
            self.pending.sort(key=ITEMS.index)
            self.update_queue(self.pending.index(self.archived))
            self.archived = None
            self.query_one("#queue").focus()
            self.put("message", "Archive undone")

    def action_cycle(self, step):
        self.variant = (self.variant + step) % 3
        self.render_home()
        if self.page != "d":
            self.action_go("d")

    def action_reload(self):
        if self.page == "d":
            self.render_home()
            self.put("message", "Sample status refreshed")

    def action_find(self):
        self.push_screen(Finder(), self.action_go)

    def action_help(self):
        self.push_screen(Help())

    def action_go(self, target):
        if not target:
            return
        self.page = target if target in NAV else "a"
        home = self.page == "d"
        self.query_one("#home").display = home
        self.query_one("#other").display = not home
        for key in NAV:
            self.query_one("#" + key).set_class(key == self.page, "current")
        self.put("message", "U Undo archive" if home and self.archived else "")
        self.put(
            "keys",
            "Tab Move    R Refresh    Q Quit" if home else "Tab Move    Esc Dashboard    Q Quit",
        )
        if home:
            self.render_home()
            self.query_one("#queue" if self.pending else "#status").focus()
            return
        for key in ("check", "sync", "inspect"):
            self.query_one("#" + key).display = self.page == "a"
        self.query_one("#toggle").display = self.page == "c"
        self.put("section", NAV[self.page].upper())
        output = {
            "c": f"Capture  /  Auto observe    {'On' if self.capture else 'Off'}\n"
            "\nChanges apply only to this demo.",
            "w": "Setup preview  /  Project → Apps → Install → Verify\n"
            "\nMemNetwork    Cursor + Codex    Shared brain running",
            "a": "Choose an action to see its output here.",
            "status": "Graph Status  /  Complete\n"
            f"\nGraph    {self.graph}\nNodes    {0 if self.graph == 'Not built' else 128}",
            "diag": "Diagnostics\n"
            "\nOllama    Not configured\nGroq      Not configured\nCapture   Offline rules",
            "cli": "CLI reference\n\nbrainkm graph status",
            "sync": "Graph Sync  /  Complete\n\n128 nodes imported in this demo.",
        }
        self.put("output", output[target])
        self.query_one(
            "#"
            + {"c": "toggle", "w": "back", "diag": "inspect", "sync": "sync"}.get(target, "check")
        ).focus()

    def on_button_pressed(self, event):
        key = event.button.id
        if key == "review":
            queue = self.query_one("#queue", OptionList)
            queue.focus()
            queue.highlighted = 0
            queue.action_select()
            return
        if key == "build":
            key = "sync"
        if key in ("prev", "next"):
            self.action_cycle(1 if key == "next" else -1)
        elif key == "find":
            self.action_find()
        elif key == "help":
            self.action_help()
        else:
            if key == "toggle":
                self.capture = not self.capture
            if key == "sync":
                self.graph = "Fresh"
            self.action_go(
                {"toggle": "c", "check": "status", "inspect": "diag", "back": "d"}.get(key, key)
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--variant", choices=list("ABC"), default="A")
    Prototype(parser.parse_args().variant).run()
