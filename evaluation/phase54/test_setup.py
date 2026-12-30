from collections import Counter

import pytest
import run


def test_design():
    assert len(run.PROJECTS) == 3
    assert run.PROJECTS.keys() == run.CASES.keys() == run.HISTORY.keys()
    for project, cases in run.CASES.items():
        assert Counter(c[0] for c in cases) == {
            "bug": 2,
            "refactor": 1,
            "lookup": 3,
            "constraint": 2,
            "superseded": 1,
            "unknown": 1,
        }
        assert len({c[1] for c in cases}) == 10
        sessions = run.history(project, "capture")
        seeds = run.history(project, "seed")
        assert [s["assistant"] for s in sessions] == [s["fact"] for s in seeds]
        assert seeds[-1]["supersedes"] == seeds[0]["id"]
        for kind, _, answer, *old in cases:
            if kind in ("constraint", "superseded"):
                assert any(answer in s["fact"] for s in seeds[1:])
            if kind == "superseded":
                assert old[0] in seeds[0]["fact"] and old[0] != answer


def test_counterbalance():
    rows = list(run.schedule())
    assert len(rows) == len({r["id"] for r in rows}) == 720
    assert len({r["task"] for r in rows}) == 30
    assert set(Counter((r["arm"], r["order"]) for r in rows).values()) == {45}
    assert set(Counter((r["task"], r["mode"], r["arm"]) for r in rows).values()) == {3}


def test_reject_wrong_checkout(monkeypatch, tmp_path):
    monkeypatch.setattr(run, "CACHE", tmp_path)
    monkeypatch.setattr(run, "git", lambda *args: "wrong")
    with pytest.raises(ValueError, match="Wrong revision"):
        run.verify("click")
    with pytest.raises(FileExistsError):
        run.checkout("click", tmp_path)
