import json

import pytest

from brainkm.services.client_adapters import get_client_adapter


@pytest.mark.parametrize("kind", ["antigravity", "codex", "claude", "cursor", "generic"])
def test_hook_adapter_contracts(kind):
    adapter = get_client_adapter(f" {kind.upper()} ")
    assert adapter.kind == kind
    assert adapter.fail_soft == (kind != "generic")
    assert adapter.normalize_stdin("{", "stop") == "{"
    payload = '{"conversationId":"s"}'
    normalized = adapter.normalize_stdin(payload, "stop")
    if kind == "antigravity":
        assert json.loads(normalized)["session_id"] == "s"
    else:
        assert normalized == payload
    assert (adapter.failure_output("hook", "stop") is not None) == (
        kind in {"antigravity", "codex"}
    )
    assert (adapter.failure_output("hook", None) is not None) == (kind == "codex")


def test_legacy_benchmark_import():
    from brainkm.bench import bench_runner
    from brainkm.services import bench_runner as legacy

    assert legacy is bench_runner
