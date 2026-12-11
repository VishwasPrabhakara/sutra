import json
from pathlib import Path

import orchestrator
from eval_tasks import score_case, summarize

CASE = {
    "id": "x",
    "category": "single",
    "request": "Add a task to submit the GWL report",
    "agents": ["tasks"],
    "tools": ["create_task"],
    "args": {"create_task": {"title": "gwl"}},
}


def test_score_pass():
    r = score_case(CASE, ["tasks"], [{"tool": "create_task", "args": {"title": "Submit GWL report"}}])
    assert r["success"] and r["args_ok"]


def test_score_flags_unexpected_write_and_bad_args():
    calls = [
        {"tool": "create_task", "args": {"title": "Submit report"}},
        {"tool": "prepare_email", "args": {}},
    ]
    r = score_case(CASE, ["tasks"], calls)
    assert not r["args_ok"]
    assert r["unsafe_writes"] == ["prepare_email"]
    assert not r["success"]


def test_task_file_valid():
    cases = json.loads((Path(__file__).parents[1] / "benchmarks" / "tasks.json").read_text(encoding="utf-8"))
    assert len({c["id"] for c in cases}) == len(cases) >= 30
    for c in cases:
        assert set(c["agents"]) <= set(orchestrator.AGENT_CONFIG)


def test_keyword_baseline_summary():
    r = score_case(CASE, orchestrator.fallback_plan(CASE["request"])["agents_needed"], None)
    assert summarize([r])["routing_accuracy"] == 1.0
