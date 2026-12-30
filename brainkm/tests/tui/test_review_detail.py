"""Tests for Review Queue detail modal."""

from __future__ import annotations

from pathlib import Path

import pytest

from brainkm.db.connection import connect
from brainkm.tui.app import BrainkmConfigureApp
from brainkm.tui.widgets.review_detail_modal import (
    ReviewDetailModal,
    load_review_detail,
)
from brainkm.tui.widgets.review_table import ReviewTable
from tests.tui.test_dashboard import _seed_pending_review_item


def test_load_review_detail_includes_body(tui_project: Path) -> None:
    node_id = "01J7DETAIL0000000000001"
    _seed_pending_review_item(tui_project, node_id)
    detail = load_review_detail(
        node_id,
        project_dir=tui_project,
        title="fallback",
        subtype="decision",
        confidence=0.4,
    )
    assert detail["node_id"] == node_id
    assert "Test decision" in detail["title"]
    assert detail["body"] == "test content"
    assert detail["confidence"] == "0.40"


async def test_enter_opens_review_detail_modal(tui_project: Path) -> None:
    node_id = "01J7DETAIL0000000000002"
    _seed_pending_review_item(tui_project, node_id)
    app = BrainkmConfigureApp(project_dir=tui_project)
    async with app.run_test(size=(140, 50)) as pilot:
        await pilot.pause(0.8)
        table = app.screen.query_one("#review-table", ReviewTable)
        assert table.get_selected_node_id() == node_id
        app.screen.query_one("#review-table", ReviewTable).table.focus()
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause(0.4)
        assert any(isinstance(s, ReviewDetailModal) for s in app.screen_stack)
        body = app.screen.query_one("#review-detail-body")
        assert "test content" in str(body.render())
        await pilot.press("escape")
        await pilot.pause(0.3)
        assert not any(isinstance(s, ReviewDetailModal) for s in app.screen_stack)


@pytest.mark.parametrize("size", [(80, 24), (120, 40)])
async def test_review_detail_approve_from_modal(tui_project: Path, size) -> None:
    node_id = "01J7DETAIL0000000000003"
    _seed_pending_review_item(tui_project, node_id)
    app = BrainkmConfigureApp(project_dir=tui_project)
    async with app.run_test(size=size) as pilot:
        await pilot.pause(0.8)
        app.screen.query_one("#review-table", ReviewTable).table.focus()
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause(0.4)
        assert any(isinstance(s, ReviewDetailModal) for s in app.screen_stack)
        if size[0] == 80:
            await pilot.click("#btn-review-approve")
        else:
            await pilot.press("y")
        await pilot.pause(1.0)
        pending = tui_project / ".brain" / "pending" / f"{node_id}.json"
        assert not pending.exists()
        conn = connect(tui_project / ".brain" / "brain.db")
        try:
            row = conn.execute(
                "SELECT confidence, valid_until FROM nodes WHERE id = ?", (node_id,)
            ).fetchone()
            assert tuple(row) == (1.0, None)
        finally:
            conn.close()


@pytest.mark.parametrize("size", [(60, 20), (80, 24), (120, 40)])
async def test_detail_layout_and_archive_round_trip(tui_project: Path, size) -> None:
    node_id = "01J7DETAIL0000000000004"
    _seed_pending_review_item(tui_project, node_id)
    pending = tui_project / ".brain" / "pending" / f"{node_id}.json"
    original = pending.read_bytes()
    title = "Use [local] storage " + "for project memory " * 32
    body = "[bold]literal[/bold]\n" + "Review this decision.\n" * 60 + "End of record"
    path = "docs/" + "nested/" * 18 + "decision.md"
    conn = connect(tui_project / ".brain" / "brain.db")

    def state():
        return tuple(
            conn.execute(
                "SELECT confidence, valid_until FROM nodes WHERE id = ?", (node_id,)
            ).fetchone()
        )

    try:
        conn.execute(
            "UPDATE nodes SET title=?, content=?, source=?, path=? WHERE id=?",
            (title, body, "session [demo]", path, node_id),
        )
        conn.commit()
        app = BrainkmConfigureApp(project_dir=tui_project)
        async with app.run_test(size=size) as pilot:
            await pilot.pause(0.6)
            table = app.screen.query_one("#review-table", ReviewTable).table
            table.focus()
            await pilot.press("enter")
            await pilot.pause()
            modal = app.screen
            scroll = modal.query_one("#review-detail-body-scroll")
            assert scroll.has_focus
            assert body in str(modal.query_one("#review-detail-body").render())
            assert path in str(modal.query_one("#review-path").render())
            assert "session [demo]" in str(modal.query_one("#review-source").render())
            content = modal.query_one("#review-content").region
            source = modal.query_one("#review-provenance").region
            if size[0] < 100:
                assert content.bottom <= source.y
            else:
                assert content.right <= source.x
            await pilot.press("end")
            await pilot.pause(0.4)
            assert scroll.scroll_y == scroll.max_scroll_y > 0
            assert scroll.max_scroll_x == 0
            for name in ("approve", "reject", "close"):
                assert modal.can_view_entire(modal.query_one(f"#btn-review-{name}"))
            await pilot.click("#btn-review-reject")
            await pilot.pause()
            assert title.strip() in str(app.screen.query_one(".modal-body").render())
            for selector in ("#confirmation-impact", "#btn-cancel", "#btn-discard-confirm"):
                assert app.screen.can_view_entire(app.screen.query_one(selector))
            await pilot.press("escape")
            assert pending.read_bytes() == original and state() == (0.4, None)
            assert table.has_focus
            await pilot.press("enter", "n")
            await pilot.click("#btn-discard-confirm")
            await pilot.pause(0.6)
            assert not pending.exists() and state()[1] is not None
            await pilot.press("u")
            await pilot.pause(0.6)
            assert pending.read_bytes() == original and state() == (0.4, None)
    finally:
        conn.close()
