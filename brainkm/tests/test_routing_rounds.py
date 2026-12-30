import json
from contextlib import closing

from brainkm.db.connection import connect
from brainkm.models.brain_config import BrainConfig
from brainkm.services.hooks import run_pre_tool_use, run_user_prompt_submit
from tests.conftest import insert_node


def test_repeated_edit_suppressed_until_evidence_changes(brain_db):
    project = brain_db.parent.parent

    def edit(session):
        return run_pre_tool_use(
            json.dumps(
                {
                    "session_id": session,
                    "tool_name": "Edit",
                    "tool_input": {"file_path": "src/auth/middleware.py"},
                }
            ),
            project_dir=project,
            config=BrainConfig(),
        )

    with closing(connect(brain_db)) as conn:
        insert_node(
            conn,
            node_id="auth",
            subtype="decision",
            title="JWT middleware path",
            content="See src/auth/middleware.py for authentication.",
        )
        conn.commit()
        assert edit("one").additional_context
        assert not edit("one").additional_context
        assert edit("two").additional_context
        conn.execute(
            "UPDATE nodes SET content='Use src/auth/middleware.py for login instead' "
            "WHERE id='auth'"
        )
        conn.commit()
        assert "login instead" in edit("one").additional_context


def test_nudge_dedup_and_route_change(brain_db):
    kwargs = dict(project_dir=brain_db.parent.parent, config=BrainConfig(), client="claude")

    def prompt(text):
        return run_user_prompt_submit(
            json.dumps({"session_id": "routing", "prompt": text}), **kwargs
        )

    assert "recall" in prompt("Why did we choose SQLite?").additional_context
    read = run_pre_tool_use(
        json.dumps(
            {
                "session_id": "routing",
                "tool_name": "Read",
                "tool_input": {"description": "Investigate previous decisions"},
            }
        ),
        **kwargs,
    )
    assert not read.additional_context
    assert "traverse" in prompt("What calls save_invoice?").additional_context


def test_read_only_pipeline_skips_db(tmp_path):
    run_pre_tool_use(
        json.dumps(
            {
                "tool_name": "Shell",
                "tool_input": {"command": "rg Invoice src/invoice.py | head -20"},
            }
        ),
        project_dir=tmp_path,
        config=BrainConfig(),
    )
    assert not (tmp_path / ".brain" / "brain.db").exists()


def test_empty_edit_pack_sends_nothing(brain_db):
    result = run_pre_tool_use(
        json.dumps(
            {
                "session_id": "empty",
                "tool_name": "Edit",
                "tool_input": {"file_path": "src/unknown.py"},
            }
        ),
        project_dir=brain_db.parent.parent,
        config=BrainConfig(),
    )
    assert result.skipped and not result.additional_context


def test_delivery_expires_and_does_not_store_rendered_text(brain_db):
    from brainkm.services.session_activity import claim_pre_tool_pack

    with closing(connect(brain_db)) as conn:
        assert claim_pre_tool_pack(conn, "a", "sample contents")
        assert not claim_pre_tool_pack(conn, "a", "sample contents")
        row = conn.execute("SELECT * FROM session_activity WHERE kind='pre_tool_pack'").fetchone()
        assert "sample contents" not in str(tuple(row))
        conn.execute("UPDATE session_activity SET created_at=datetime('now','-3 minutes')")
        assert claim_pre_tool_pack(conn, "a", "sample contents")


def test_pipeline_requires_read_only_stages():
    from brainkm.services.routing import is_source_lookup

    assert not is_source_lookup("cat src/app.py | tee out.py")
    assert not is_source_lookup("cat src/app.py || head src/app.py")
    assert not is_source_lookup("git log src/app.py | head")
    assert not is_source_lookup("rg foo | sed -i s/foo/bar/ src/app.py")
