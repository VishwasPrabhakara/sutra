from types import SimpleNamespace

import orchestrator


def _call(name, args):
    return SimpleNamespace(function_call=SimpleNamespace(name=name, args=args))


def _response(*parts, text=""):
    content = SimpleNamespace(parts=list(parts))
    return SimpleNamespace(candidates=[SimpleNamespace(content=content)], text=text)


class FakeModels:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

    def generate_content(self, **kwargs):
        self.calls += 1
        return self.responses.pop(0)


def run(monkeypatch, responses, tool_result):
    models = FakeModels(responses)
    monkeypatch.setattr(orchestrator, "get_client", lambda: SimpleNamespace(models=models))
    monkeypatch.setattr(orchestrator, "execute_tool", lambda tool_name, arguments, user_id: tool_result(tool_name))
    events = list(orchestrator.run_sub_agent("tasks", "tick off groceries", "u", []))
    return models, [e["tool"] for e in events if e["type"] == "tool_call"]


def test_agent_looks_up_then_acts(monkeypatch):
    models, tools = run(
        monkeypatch,
        [
            _response(_call("get_tasks", {})),
            _response(_call("complete_task", {"task_title": "Buy groceries"})),
            _response(text="Done."),
        ],
        lambda name: {"status": "success", "tasks": [{"title": "Buy groceries"}]},
    )
    assert tools == ["get_tasks", "complete_task"]
    assert models.calls == 3


def test_agent_stops_after_prepared_write(monkeypatch):
    models, tools = run(
        monkeypatch,
        [_response(_call("complete_task", {"task_title": "x"})), _response(_call("complete_task", {"task_title": "x"}))],
        lambda name: {"status": "confirmation_required"},
    )
    assert tools == ["complete_task"]
    assert models.calls == 1


def test_agent_step_cap(monkeypatch):
    loop = [_response(_call("get_tasks", {})) for _ in range(5)]
    models, tools = run(monkeypatch, loop, lambda name: {"status": "success", "tasks": []})
    assert models.calls == orchestrator.MAX_AGENT_STEPS
