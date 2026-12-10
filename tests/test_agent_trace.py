import json
from decimal import Decimal

from pathlib import Path
from types import SimpleNamespace

import agent.loop as agent_loop
import agent.repository_tool_registry as repository_tools
import pytest
from agent.loop import run_agent


class FakeResponses:

    def __init__(self, tool_requests=1, final_answer=None, usages=None):
        self.requests = []
        self.counter = 0
        self.tool_requests = tool_requests
        self.final_answer = final_answer
        self.usages = usages

    def create(self, **kwargs):
        self.requests.append(kwargs)
        self.counter += 1
        usage_fields = {
            "usage": (
                self.usages[self.counter - 1] if self.usages is not None
                else realistic_usage(100 * self.counter, 20, 20 * self.counter, 5)
            )
        }
        if usage_fields["usage"] is None:
            usage_fields = {}

        if self.counter <= self.tool_requests:

            tool_call = SimpleNamespace(
                type="function_call",
                name="read_file_range",
                arguments=json.dumps({
                    "path": "pricing.md",
                    "start_line": 1,
                    "end_line": 1,
                }),
                call_id=f"call_{self.counter:03d}",
            )

            return SimpleNamespace(
                id=f"resp_{self.counter:03d}",
                status="completed",
                output=[tool_call],
                output_text="",
                **usage_fields,
            )

        return SimpleNamespace(
            id=f"resp_{self.counter:03d}",
            status="completed",
            output=[],
            output_text=self.final_answer or (
                "- Gold customers receive a 15% discount. "
                "[[pricing.md:L1-L1]]"
            ),
            **usage_fields,
        )


class FakeClient:

    def __init__(self, tool_requests=1, final_answer=None, usages=None):
        self.responses = FakeResponses(tool_requests, final_answer, usages)


def realistic_usage(input_tokens, cached_tokens, output_tokens, reasoning_tokens):
    return SimpleNamespace(
        input_tokens=input_tokens,
        input_tokens_details=SimpleNamespace(cached_tokens=cached_tokens),
        output_tokens=output_tokens,
        output_tokens_details=SimpleNamespace(reasoning_tokens=reasoning_tokens),
        total_tokens=input_tokens + output_tokens,
    )


def assert_transition_path(events, phases):
    transitions = [event for event in events if event["event"] == "agent_state_transition"]
    assert [
        (event["from_state"], event["to_state"])
        for event in transitions
    ] == list(zip(phases, phases[1:]))
    assert [event["sequence"] for event in transitions] == list(range(1, len(phases)))


@pytest.mark.parametrize("scenario, phases", [
    ("direct", ["ready", "model_request", "answer_review", "finished"]),
    ("tools", ["ready", "model_request", "tool_execution", "model_request", "answer_review", "finished"]),
    ("failure", ["ready", "model_request", "tool_execution", "final_request", "answer_review", "finished"]),
])
def test_agent_transition_paths(tmp_path, monkeypatch, scenario, phases):
    (tmp_path / "pricing.md").write_text("Gold discount: 15%")
    trace_dir = tmp_path / "traces"
    abstention = "ABSTAIN: No source evidence could be collected."
    client = FakeClient(
        tool_requests=0 if scenario == "direct" else 1,
        final_answer=None if scenario == "tools" else abstention,
    )
    calls = []
    read_file_range = repository_tools.read_file_range

    def dispatch(**kwargs):
        calls.append(kwargs)
        if scenario == "failure":
            raise PermissionError()
        return read_file_range(**kwargs)

    monkeypatch.setattr(repository_tools, "read_file_range", dispatch)
    answer = run_agent(
        task="Explain Gold discounts", repo_root=tmp_path,
        client=client, trace_dir=trace_dir,
    )
    events = [json.loads(line) for line in next(trace_dir.glob("*.jsonl")).read_text().splitlines()]
    assert_transition_path(events, phases)
    assert len(calls) == (0 if scenario == "direct" else 1)
    assert events[-1]["status"] == ("cited" if scenario == "tools" else "abstained")
    if scenario == "tools":
        assert answer == "- Gold customers receive a 15% discount. [[pricing.md:L1-L1]]"
        assert any(event["event"] == "answer_provenance_checked" and event["provenance_ok"] for event in events)
    else:
        assert answer == abstention
    if scenario == "failure":
        assert client.responses.requests[-1]["tool_choice"] == "none"
        recovery = next(event for event in events if event["event"] == "tool_recovery_decided")
        assert recovery["decision"] == "stop"
        assert recovery["attempts"] == 1


def test_unexpected_finalization_tool_is_not_dispatched(tmp_path, monkeypatch):
    trace_dir = tmp_path / "traces"
    client = FakeClient(tool_requests=2)
    calls = []

    def dispatch(**kwargs):
        calls.append(client.responses.counter)
        raise PermissionError()

    monkeypatch.setattr(repository_tools, "read_file_range", dispatch)
    answer = run_agent(
        task="Explain Gold discounts", repo_root=tmp_path,
        client=client, trace_dir=trace_dir,
    )
    assert calls == [1]
    assert len(client.responses.requests) == 2
    assert client.responses.requests[-1]["tool_choice"] == "none"
    assert answer.startswith("ABSTAIN:")
    events = [json.loads(line) for line in next(trace_dir.glob("*.jsonl")).read_text().splitlines()]
    assert_transition_path(events, [
        "ready", "model_request", "tool_execution", "final_request", "finished",
    ])
    transitions = [event for event in events if event["event"] == "agent_state_transition"]
    assert transitions[-1]["reason"] == "unexpected_tools_during_finalization"
    assert [event["call_id"] for event in events if event["event"] == "tool_attempted"] == ["call_001"]


def test_agent_records_execution_trace(tmp_path):

    repo_root = tmp_path / "repo"
    repo_root.mkdir()

    (repo_root / "pricing.md").write_text(
        "Gold discount: 15%"
    )

    trace_dir = tmp_path / "traces"

    client = FakeClient()

    answer = run_agent(
        task="Explain Gold discounts",
        repo_root=repo_root,
        client=client,
        trace_dir=trace_dir,
    )

    assert "15%" in answer
    assert "[[pricing.md:L1-L1]]" in answer

    trace_files = list(
        trace_dir.glob("*.jsonl")
    )

    assert len(trace_files) == 1

    events = [
        json.loads(line)
        for line in trace_files[0].read_text().splitlines()
    ]

    event_types = [
        event["event"]
        for event in events
    ]

    assert "run_started" in event_types
    assert "model_request" in event_types
    assert "model_response" in event_types
    assert "tool_requested" in event_types
    assert "tool_completed" in event_types
    assert "run_finished" in event_types
    assert "evidence_recorded" in event_types
    assert "final_reviewed" in event_types

    assert events[-1]["status"] == "cited"

    assert (
        client.responses.requests[1]
        ["previous_response_id"]
        == "resp_001"
    )

    # Raw tool contents should not be persisted
    # in our trace file.
    assert (
        "Gold discount: 15%"
        not in trace_files[0].read_text()
    )

    tool_outputs = (
        client.responses.requests[1]["input"]
    )

    assert all(
        len(item["output"]) <= 3500
        for item in tool_outputs
    )
    usage_events = [event for event in events if event["event"] == "model_usage_recorded"]
    assert [event["response_id"] for event in usage_events] == ["resp_001", "resp_002"]
    assert [event["status"] for event in usage_events] == ["recorded", "recorded"]
    assert [
        (event["input_tokens"], event["cached_input_tokens"], event["output_tokens"])
        for event in usage_events
    ] == [(100, 20, 20), (300, 40, 60)]
    assert [Decimal(event["incremental_cost_usd"]) for event in usage_events] == [
        Decimal("0.000066"), Decimal("0.000138"),
    ]
    assert Decimal(usage_events[-1]["cumulative_cost_usd"]) == Decimal("0.000204")
    assert usage_events[-1]["unknown_usage_count"] == 0


def test_agent_retries_tool_timeout(tmp_path, monkeypatch):
    repo_root = tmp_path / "repo"
    repo_root.mkdir()
    (repo_root / "pricing.md").write_text("Gold discount: 15%")
    trace_dir = tmp_path / "traces"
    client = FakeClient()
    calls = []
    read_file_range = repository_tools.read_file_range

    def flaky_dispatch(*, repo_root, **arguments):
        calls.append(("read_file_range", arguments, repo_root))
        if len(calls) == 1:
            raise TimeoutError()
        return read_file_range(
            repo_root=repo_root,
            **arguments,
        )

    monkeypatch.setattr(repository_tools, "read_file_range", flaky_dispatch)

    answer = run_agent(
        task="Explain Gold discounts",
        repo_root=repo_root,
        client=client,
        trace_dir=trace_dir,
    )

    assert calls == [
        ("read_file_range", {
            "path": "pricing.md", "start_line": 1, "end_line": 1,
        }, repo_root),
    ] * 2
    assert answer == (
        "- Gold customers receive a 15% discount. [[pricing.md:L1-L1]]"
    )
    assert len(client.responses.requests) == 2
    tool_outputs = client.responses.requests[1]["input"]
    assert len(tool_outputs) == 1
    assert tool_outputs[0]["call_id"] == "call_001"
    assert json.loads(tool_outputs[0]["output"])["ok"] is True

    trace_files = list(trace_dir.glob("*.jsonl"))
    assert len(trace_files) == 1
    events = [
        json.loads(line)
        for line in trace_files[0].read_text().splitlines()
    ]
    recovery_events = [
        event for event in events
        if event["event"] in {"tool_attempted", "tool_retry_scheduled"}
    ]
    assert [
        (event["event"], event["attempt"])
        for event in recovery_events
    ] == [
        ("tool_attempted", 1),
        ("tool_retry_scheduled", 1),
        ("tool_attempted", 2),
    ]
    assert recovery_events[1]["error_code"] == "transient_error"
    decision = next(
        event for event in events
        if event["event"] == "tool_recovery_decided"
    )
    assert decision["decision"] == "continue"
    assert decision["attempts"] == 2
    assert any(
        event["event"] == "tool_completed" and event["success"]
        for event in events
    )
    assert events[-1]["status"] == "cited"


@pytest.mark.parametrize("final_answer", [
    "- Gold customers receive a 15% discount. [[pricing.md:L1-L1]]",
    "ABSTAIN: No further investigation is available.",
])
def test_agent_blocks_third_identical_request(tmp_path, monkeypatch, final_answer):
    repo_root = tmp_path / "repo"
    repo_root.mkdir()
    (repo_root / "pricing.md").write_text("Gold discount: 15%")
    trace_dir = tmp_path / "traces"
    client = FakeClient(tool_requests=3, final_answer=final_answer)
    calls = []
    read_file_range = repository_tools.read_file_range
    policy = agent_loop.BudgetPolicy(max_tool_calls=8, max_repeats=2)
    monkeypatch.setattr(agent_loop, "BudgetPolicy", lambda **kwargs: policy)

    def recording_dispatch(*, repo_root, **arguments):
        calls.append((client.responses.counter, "read_file_range", arguments, repo_root))
        return read_file_range(repo_root=repo_root, **arguments)

    monkeypatch.setattr(repository_tools, "read_file_range", recording_dispatch)

    answer = run_agent(
        task="Explain Gold discounts",
        repo_root=repo_root,
        client=client,
        trace_dir=trace_dir,
    )

    assert calls == [
        (turn, "read_file_range", {
            "path": "pricing.md", "start_line": 1, "end_line": 1,
        }, repo_root)
        for turn in (1, 2)
    ]
    requests = client.responses.requests
    assert len(requests) == 4
    assert all(request["tool_choice"] != "none" for request in requests[:3])
    assert requests[3]["tool_choice"] == "none"
    for turn, request in enumerate(requests[1:], start=1):
        assert request["previous_response_id"] == f"resp_{turn:03d}"
        assert len(request["input"]) == 1
        output = request["input"][0]
        assert output["call_id"] == f"call_{turn:03d}"
        result = json.loads(output["output"])
        assert result["ok"] is (turn < 3)
        if turn == 3:
            assert result["error"]["code"] == "repeated_request"
            assert result["recovery"] == "stop"

    trace_files = list(trace_dir.glob("*.jsonl"))
    assert len(trace_files) == 1
    events = [json.loads(line) for line in trace_files[0].read_text().splitlines()]
    checks = [event for event in events if event["event"] == "budget_checked"]
    assert [
        (event["turn"], event["allowed"], event["reason"], event["calls_used"])
        for event in checks
    ] == [
        (1, True, "allowed", 1),
        (2, True, "allowed", 2),
        (3, False, "repeated_request", 2),
    ]
    assert [
        event["turn"] for event in events if event["event"] == "tool_attempted"
    ] == [1, 2]
    assert answer == final_answer
    review = next(event for event in events if event["event"] == "final_reviewed")
    assert review["accepted"] is True
    if answer.startswith("ABSTAIN:"):
        assert events[-1]["status"] == "abstained"
    else:
        assert any(
            event["event"] == "answer_provenance_checked" and event["provenance_ok"]
            for event in events
        )
        assert events[-1]["status"] == "cited"


@pytest.mark.parametrize("final_answer, expected_status", [
    ("- Gold discount: 15%. [[pricing.md:L1-L1]]", "cited"),
    ("ABSTAIN: Further evidence cannot be collected.", "abstained"),
    ("- Gold discount: 15%. [[pricing.md:L2-L2]]", "unverified"),
    ("Gold discount: 15%.", "unverified"),
])
def test_cost_limit_preserves_final_gate(tmp_path, monkeypatch, final_answer, expected_status):
    repo_root = tmp_path / "repo"
    repo_root.mkdir()
    (repo_root / "pricing.md").write_text("Gold discount: 15%")
    trace_dir = tmp_path / "traces"
    client = FakeClient(tool_requests=2, final_answer=final_answer)
    calls = []
    read_file_range = repository_tools.read_file_range

    def dispatch(**kwargs):
        calls.append(client.responses.counter)
        return read_file_range(**kwargs)

    monkeypatch.setattr(repository_tools, "read_file_range", dispatch)
    answer = run_agent(
        task="Explain Gold discounts", repo_root=repo_root,
        client=client, trace_dir=trace_dir,
        max_cost_usd=Decimal("0.0002"), cost_reserve_usd=Decimal("0"),
    )
    assert calls == [1]
    assert len(client.responses.requests) == 3
    assert client.responses.requests[-1]["tool_choice"] == "none"
    blocked_outputs = client.responses.requests[-1]["input"]
    assert len(blocked_outputs) == 1
    blocked = json.loads(blocked_outputs[0]["output"])
    assert blocked["ok"] is False
    assert blocked["error"]["code"] == "cost_budget_reached"
    events = [json.loads(line) for line in next(trace_dir.glob("*.jsonl")).read_text().splitlines()]
    assert any(event["event"] == "cost_budget_reached" and event["turn"] == 2 for event in events)
    assert any(event["event"] == "cost_budget_blocked_tool" and event["call_id"] == "call_002" for event in events)
    review = next(event for event in events if event["event"] == "final_reviewed")
    assert review["status"] == expected_status
    assert review["accepted"] is (expected_status != "unverified")
    assert events[-1]["status"] == expected_status
    if expected_status == "unverified":
        assert answer.startswith("ABSTAIN:")
        assert answer != final_answer
    else:
        assert answer == final_answer


def test_missing_usage_works_in_observation_only_mode(tmp_path):
    (tmp_path / "pricing.md").write_text("Gold discount: 15%")
    trace_dir = tmp_path / "traces"
    client = FakeClient(usages=[None, None])
    answer = run_agent(
        task="Explain Gold discounts", repo_root=tmp_path,
        client=client, trace_dir=trace_dir, max_cost_usd=None,
    )
    assert answer == "- Gold customers receive a 15% discount. [[pricing.md:L1-L1]]"
    events = [json.loads(line) for line in next(trace_dir.glob("*.jsonl")).read_text().splitlines()]
    usage_events = [event for event in events if event["event"] == "model_usage_recorded"]
    assert len(usage_events) == 2
    assert [event["status"] for event in usage_events] == ["missing_usage", "missing_usage"]
    assert [event["unknown_usage_count"] for event in usage_events] == [1, 2]
    assert all(event["incremental_cost_usd"] is None for event in usage_events)
    assert not any(event["event"] == "cost_budget_reached" for event in events)
    assert any(event["event"] == "tool_completed" and event["success"] for event in events)
    assert events[-1]["status"] == "cited"
