import json
import subprocess

import agent
import arms
import compete
import pytest
import run

CONFIG = {
    "max_turns": 3,
    "seconds": 30,
    "usd_per_million": {"input": 2, "cached": 1, "output": 5},
}


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "src").mkdir()
    (root / "src/demo.py").write_text("value = 42\n")
    (root / "external").symlink_to(tmp_path / "key")
    (tmp_path / "key").write_text("hidden")
    run.git("init", "-q", root)
    run.git("-C", root, "add", ".")
    return root


def test_file_bounds(repo):
    tools = agent.repository(repo, None, True)
    for name in ("external", "../key", "/etc/passwd", ".git/config"):
        with pytest.raises(KeyError):
            tools["read"](name, 1)
    assert tools["search"]("hidden") == []
    assert "memory" not in tools
    assert "replace" not in agent.repository(repo, None, False)
    tools["replace"]("src/demo.py", "42", "43")
    assert "43" in tools["read"]("src/demo.py", 1)[0]


def response(content=None, calls=None):
    return {
        "usage": {
            "prompt_tokens": 100,
            "prompt_tokens_details": {"cached_tokens": 30},
            "completion_tokens": 10,
        },
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": content,
                    "tool_calls": calls,
                },
                "finish_reason": "stop",
            }
        ],
    }


def test_parallel_round_and_usage(repo):
    result = dict.fromkeys(("rounds", "cached", "input", "output"), 0)
    calls = [
        {
            "id": str(i),
            "function": {"name": "search", "arguments": json.dumps({"query": q})},
        }
        for i, q in enumerate(("value", "42"))
    ]
    steps = iter([response(calls=calls), response("42")])
    assert (
        agent.run_agent(
            CONFIG,
            "test",
            agent.repository(repo, None, False),
            result,
            lambda *_: next(steps),
        )
        == "42"
    )
    assert [result[k] for k in ("rounds", "input", "cached", "output")] == [
        1,
        140,
        60,
        20,
    ]


@pytest.mark.parametrize("arm", run.ARMS)
@pytest.mark.parametrize("mode", ["seed", "capture"])
def test_adapters(arm, mode, tmp_path):
    if arm == "competitor" and not arms.UPSTREAM.exists():
        pytest.skip("Fetch pinned competitor")
    log = []
    with arms.memory(arm, tmp_path, run.history("click", mode), log) as recall:
        if arm == "source":
            assert recall is None
            return
        if arm == "brainkm" and mode == "capture":
            assert all(not r["skipped"] for r in log[:4])
            assert "kiosk" in str(log)
            assert isinstance(recall("kiosk"), list)
        else:
            assert "68" in str(recall("kiosk"))
        if mode == "seed" and arm in ("competitor", "brainkm"):
            assert "Use the amber queue" not in str(recall("amber"))


def test_trial_error_and_success(tmp_path, monkeypatch, repo):
    def checkout(project, root):
        subprocess.run(["git", "clone", "-q", repo, root], check=True)

    run.git(
        "-C",
        repo,
        "-c",
        "user.email=test@example.org",
        "-c",
        "user.name=test",
        "commit",
        "-qm",
        "initial",
    )
    monkeypatch.setattr(run, "checkout", checkout)
    row = next(r for r in run.schedule() if r["id"] == "click-09-capture-1-source")

    def send(_, messages, tools, remaining):
        assert "indigo" not in str(messages)
        assert "memory" not in str(tools)
        return response("amber")

    result = compete.trial(row, CONFIG, tmp_path / "success", send)
    assert result["stale"] and not result["correct"]
    assert result["known_usd"] == pytest.approx(0.00022)

    def fail(*args):
        raise TimeoutError

    result = compete.trial(row, CONFIG, tmp_path / "failure", fail)
    assert result["status"] == "error" and (tmp_path / "failure/result.json").exists()


def test_review_and_comparison(tmp_path):
    import report

    row = {**next(run.schedule()), "rounds": 2, "status": "review"}
    (tmp_path / row["id"]).mkdir()
    report.packets(tmp_path, [row])
    path = next((tmp_path / "blind").glob("*.json"))
    packet = json.loads(path.read_text())
    assert "arm" not in packet
    with pytest.raises(ValueError):
        report.reviewed(tmp_path, row)
    packet.update(review=True, corrections=0, unnecessary_rounds=1)
    path.write_text(json.dumps(packet))
    assert report.reviewed(tmp_path, row)["success"]
    rows = [
        {**r, "unnecessary_rounds": 1}
        for r in run.schedule()
        if r["arm"] == "source" and r["mode"] == "seed"
    ]
    assert report.reduction(rows, [{**r, "unnecessary_rounds": 2} for r in rows]) == {
        "fraction": 0.5,
        "paired_ci95": [0.5, 0.5],
    }
    assert report.reduction(rows, [])["fraction"] is None


def test_transport(monkeypatch):
    import io

    config = {
        **CONFIG,
        "model": "example",
        "effort": "low",
        "max_completion_tokens": 500,
        "endpoint": "https://test.invalid/v1/chat/completions",
    }
    monkeypatch.setenv("BENCH_API_KEY", "fake")

    class Connection:
        def __init__(self, host, port, timeout):
            assert host == "test.invalid" and timeout == 3

        def request(self, method, path, body, headers):
            assert method == "POST" and path == "/v1/chat/completions"
            assert json.loads(body)["model"] == "example"
            assert headers["Authorization"] == "Bearer fake"

        def getresponse(self):
            result = io.BytesIO(json.dumps(response("ok")).encode())
            result.status = 200
            return result

        def close(self):
            pass

    monkeypatch.setattr(agent.http.client, "HTTPSConnection", Connection)
    assert agent.complete(config, [], [], 3) == response("ok")
    with pytest.raises(ValueError):
        agent.complete({**config, "endpoint": "http://test.invalid"}, [], [], 3)
