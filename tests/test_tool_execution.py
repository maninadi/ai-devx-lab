
import json

import pytest

from agent import tool_recovery

from agent.execution_budget import (
    BudgetPolicy,
    ExecutionBudget,
)

from agent.tool_execution import (
    execute_readonly_invocation,
)

from agent.tool_invocations import (
    ToolInvocation,
    ToolResult,
)

from agent.checkpoint import (
    CheckpointStore,
    ToolBatchJournal,
)


class Harness:

    def __init__(
        self,
        policy=None,
        clock=None,
        handler=None,
    ):

        options = {}

        if clock is not None:
            options["clock"] = clock

        self.budget = ExecutionBudget(
            policy or BudgetPolicy(),
            **options,
        )

        self.executions = []
        self.events = []
        self.sleeps = []
        self.handler = handler

    def dispatch(self, name, arguments):

        self.executions.append(
            (name, arguments)
        )

        if self.handler is not None:
            return self.handler(
                name,
                arguments,
            )

        return {"ok": True}

    def emit(self, event, **fields):

        self.events.append({
            "event": event,
            **fields,
        })

    def execute(
        self,
        call_id="call_53",
        name="read_file",
        raw='{"path":"main.py"}',
        **options,
    ):

        return execute_readonly_invocation(
            invocation=ToolInvocation(
                call_id,
                name,
                raw,
            ),
            budget=self.budget,
            dispatch=self.dispatch,
            emit=self.emit,
            turn=1,
            sleep_fn=self.sleeps.append,
            **options,
        )


def test_successful_invocation():

    harness = Harness()

    outcome = harness.execute()

    assert outcome.result["ok"] is True
    assert outcome.decision == "continue"
    assert outcome.attempts == 1

    assert harness.budget.calls_used == 1

    assert harness.executions == [
        ("read_file", {"path": "main.py"})
    ]

    assert [
        event["event"]
        for event in harness.events
    ] == [
        "tool_requested",
        "budget_checked",
        "tool_attempted",
        "tool_recovery_decided",
    ]


@pytest.mark.parametrize(
    "raw",
    [
        '{"path":',
        '[]',
        'null',
        "x" * 8193,
    ],
)
def test_invalid_arguments_never_dispatch(raw):

    harness = Harness()

    outcome = harness.execute(raw=raw)

    assert outcome.decision == "replan"
    assert outcome.attempts == 0

    assert outcome.result["error"]["code"] == (
        "invalid_arguments"
    )

    assert harness.executions == []

    # Admitted requests consume logical budget,
    # including malformed requests.
    assert harness.budget.calls_used == 1


def test_empty_object_is_valid():

    harness = Harness()

    outcome = harness.execute(
        name="list_files",
        raw="{}",
    )

    assert outcome.result["ok"] is True
    assert harness.executions == [
        ("list_files", {})
    ]


def test_arguments_are_parsed_once(
    monkeypatch,
):

    original_loads = tool_recovery.json.loads
    parsed = []

    def counting_loads(value, *args, **kwargs):

        parsed.append(value)

        return original_loads(
            value,
            *args,
            **kwargs,
        )

    monkeypatch.setattr(
        tool_recovery.json,
        "loads",
        counting_loads,
    )

    harness = Harness()

    harness.execute()

    assert parsed == [
        '{"path":"main.py"}'
    ]


def test_retry_consumes_one_logical_request():

    attempts = []

    def handler(name, args):

        attempts.append(args)

        if len(attempts) == 1:
            raise TimeoutError()

        return {"ok": True}

    harness = Harness(handler=handler)

    outcome = harness.execute()

    assert outcome.attempts == 2
    assert outcome.decision == "continue"

    assert harness.budget.calls_used == 1
    assert len(harness.executions) == 2
    assert harness.sleeps == [0.1]

    assert {
        event["call_id"]
        for event in harness.events
    } == {"call_53"}


def test_cost_limit_blocks_execution():

    harness = Harness()

    outcome = harness.execute(
        cost_limit_reached=True,
    )

    assert outcome.decision == "stop"
    assert outcome.attempts == 0

    assert outcome.result["error"]["code"] == (
        "cost_budget_reached"
    )

    assert harness.executions == []
    assert harness.budget.calls_used == 0


def test_expired_deadline_blocks_execution():

    now = [100.0]

    harness = Harness(
        policy=BudgetPolicy(
            max_seconds=30,
            finalization_reserve_seconds=5,
        ),
        clock=lambda: now[0],
    )

    now[0] = 131.0

    outcome = harness.execute()

    assert outcome.decision == "stop"
    assert outcome.attempts == 0

    assert outcome.result["error"]["code"] == (
        "deadline_exceeded"
    )

    assert harness.executions == []
    assert harness.budget.calls_used == 0


def test_equivalent_requests_share_fingerprint():

    harness = Harness(
        policy=BudgetPolicy(max_repeats=1),
    )

    first = harness.execute(
        call_id="call_A",
        raw='{"path":"main.py","limit":10}',
    )

    second = harness.execute(
        call_id="call_B",
        raw='{"limit":10, "path":"main.py"}',
    )

    assert first.decision == "continue"
    assert second.decision == "stop"

    assert second.result["error"]["code"] == (
        "repeated_request"
    )

    assert len(harness.executions) == 1
    assert harness.budget.calls_used == 1


def test_new_fingerprint_matches_legacy():

    harness = Harness()

    raw = '{"z":2,"a":1}'

    expected = harness.budget.fingerprint(
        "read_file",
        raw,
    )

    harness.execute(raw=raw)

    assert harness.budget.request_counts == {
        expected: 1
    }


def test_stop_requested_blocks_dispatch():

    harness = Harness()

    outcome = harness.execute(
        stop_requested=True,
    )

    assert outcome.attempts == 0
    assert outcome.decision == "stop"

    assert outcome.result["error"]["code"] == (
        "execution_stopped"
    )

    assert harness.executions == []
    assert harness.budget.calls_used == 0


def test_permission_failure_stops_recovery():

    def handler(name, args):
        raise PermissionError("Sensitive detail")

    harness = Harness(handler=handler)

    outcome = harness.execute()

    assert outcome.decision == "stop"
    assert outcome.attempts == 1

    assert outcome.result["error"]["code"] == (
        "permission_denied"
    )

    assert len(harness.executions) == 1
    assert harness.sleeps == []

    assert "Sensitive detail" not in str(
        outcome.result
    )


def test_stop_preserves_remaining_call_results(
    tmp_path,
):

    def handler(name, args):

        raise PermissionError()

    harness = Harness(handler=handler)

    store = CheckpointStore(
        tmp_path / "checkpoint.json"
    )

    journal = ToolBatchJournal(store)

    calls = [
        ToolInvocation(
            "call_A",
            "read_file",
            '{"path":"main.py"}',
        ),
        ToolInvocation(
            "call_B",
            "list_files",
            "{}",
        ),
        ToolInvocation(
            "call_C",
            "search_repository",
            '{"query":"MAX_RETRIES"}',
        ),
    ]

    journal.begin(
        run_id="run_53",
        response_id="resp_53",
        turn=1,
        calls=calls,
    )

    force_final = False

    for call in calls:

        journal.start_call(call.call_id)

        outcome = harness.execute(
            call_id=call.call_id,
            name=call.name,
            raw=call.arguments,
            stop_requested=force_final,
        )

        force_final = (
            force_final
            or outcome.decision == "stop"
        )

        journal.complete_result(
            ToolResult.for_invocation(
                call,
                json.dumps(outcome.result),
            )
        )

    outputs = journal.finish()

    assert force_final is True

    # Only the first handler was reached.
    assert len(harness.executions) == 1
    assert harness.budget.calls_used == 1

    # All three calls still receive a result.
    assert [
        item["call_id"]
        for item in outputs
    ] == [
        "call_A",
        "call_B",
        "call_C",
    ]

    assert [
        json.loads(item["output"])[
            "error"
        ]["code"]
        for item in outputs
    ] == [
        "permission_denied",
        "execution_stopped",
        "execution_stopped",
    ]

    assert store.load().ordered_outputs() == (
        outputs
    )
