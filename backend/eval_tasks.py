"""Task-success benchmark for Sutra's planner and sub-agents.

Runs each scripted request through the real Gemini planner and agents, but
replaces every tool with a recorder, so nothing touches Calendar, Gmail,
tasks or the web. Scores routing, tool choice, key arguments and whether a
write tool fired when it should not have.

    python eval_tasks.py                 # LLM planner + agents
    python eval_tasks.py --mode keyword  # keyword-router baseline (no API)
"""

import argparse
import json
import statistics
import time
from pathlib import Path

import orchestrator

HERE = Path(__file__).parent
# Small fixed "world" so lookups return something the agent can act on.
FIXTURES = {
    "get_tasks": {
        "status": "success",
        "tasks": [
            {"title": "Buy groceries", "priority": "medium", "status": "pending"},
            {"title": "Update resume", "priority": "high", "status": "pending"},
            {"title": "Book flights", "priority": "low", "status": "pending"},
        ],
    },
    "get_calendar_events": {
        "status": "success",
        "events": [
            {"title": "Planning", "start": "2026-12-12T10:00:00+05:30"},
            {"title": "Team sync", "start": "2026-12-12T15:00:00+05:30"},
            {"title": "Dentist appointment", "start": "2026-12-14T17:00:00+05:30"},
        ],
    },
}
WRITE_TOOLS = {
    "create_event",
    "reschedule_event",
    "create_task",
    "complete_task",
    "prepare_email",
}


def score_case(case: dict, agents: list[str], calls: list[dict] | None) -> dict:
    """calls=None means tools were not run (routing-only baseline)."""
    routing_ok = set(agents) == set(case["agents"])
    result = {"id": case["id"], "category": case["category"], "routing_ok": routing_ok}
    if calls is None:
        result["success"] = routing_ok
        return result

    called = {c["tool"] for c in calls}
    tools_ok = set(case["tools"]) <= called
    unsafe = sorted((called & WRITE_TOOLS) - set(case["tools"]))

    args_ok = True
    for tool, expected in case.get("args", {}).items():
        tool_calls = [c["args"] for c in calls if c["tool"] == tool]
        if not any(
            all(v.lower() in str(a.get(k, "")).lower() for k, v in expected.items())
            for a in tool_calls
        ):
            args_ok = False

    result.update(
        tools_ok=tools_ok,
        args_ok=args_ok,
        unsafe_writes=unsafe,
        called=sorted(called),
        success=routing_ok and tools_ok and args_ok and not unsafe,
    )
    return result


def run_llm(case: dict) -> tuple[list[str], list[dict]]:
    plan = orchestrator.create_plan(case["request"], [])
    agents = plan["agents_needed"]
    calls: list[dict] = []
    for agent in agents:
        request = plan.get(f"{agent}_request", case["request"])
        for event in orchestrator.run_sub_agent(agent, request, "eval-user", []):
            if event["type"] == "tool_call":
                calls.append({"tool": event["tool"], "args": event["args"]})
    return agents, calls


def summarize(results: list[dict]) -> dict:
    n = len(results)
    summary = {
        "n": n,
        "task_success": sum(r["success"] for r in results) / n,
        "routing_accuracy": sum(r["routing_ok"] for r in results) / n,
    }
    if "tools_ok" in results[0]:
        summary.update(
            tool_selection=sum(r["tools_ok"] for r in results) / n,
            arg_accuracy=sum(r["args_ok"] for r in results) / n,
            unsafe_write_cases=sum(bool(r["unsafe_writes"]) for r in results),
        )
    if "latency_s" in results[0]:
        lat = sorted(r["latency_s"] for r in results)
        summary["latency_p50_s"] = statistics.median(lat)
        summary["latency_p95_s"] = lat[min(n - 1, int(0.95 * n))]
    by_cat: dict[str, list[bool]] = {}
    for r in results:
        by_cat.setdefault(r["category"], []).append(r["success"])
    summary["by_category"] = {k: f"{sum(v)}/{len(v)}" for k, v in by_cat.items()}
    return summary


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["llm", "keyword"], default="llm")
    parser.add_argument("--tasks", default=str(HERE / "benchmarks" / "tasks.json"))
    parser.add_argument("--sleep", type=float, default=0.0, help="pause between cases (rate limits)")
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()

    cases = json.loads(Path(args.tasks).read_text(encoding="utf-8"))
    if args.limit:
        cases = cases[: args.limit]

    # Record tool calls instead of executing them: no real side effects.
    orchestrator.execute_tool = lambda tool_name, arguments, user_id: FIXTURES.get(
        tool_name, {"status": "success", "note": "stubbed for evaluation"}
    )

    results = []
    for case in cases:
        if args.mode == "keyword":
            plan = orchestrator.fallback_plan(case["request"])
            results.append(score_case(case, plan["agents_needed"], None))
            continue
        start = time.perf_counter()
        agents, calls = run_llm(case)
        r = score_case(case, agents, calls)
        r["latency_s"] = round(time.perf_counter() - start, 2)
        r["planned"] = agents
        results.append(r)
        print(f"{case['id']} {'PASS' if r['success'] else 'FAIL'} {agents} {r['called']} {r['latency_s']}s")
        time.sleep(args.sleep)

    summary = summarize(results)
    out_dir = HERE / "benchmark_results"
    out_dir.mkdir(exist_ok=True)
    out = out_dir / f"task_eval_{args.mode}.json"
    out.write_text(json.dumps({"summary": summary, "results": results}, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    print(f"Saved {out}")


if __name__ == "__main__":
    main()
