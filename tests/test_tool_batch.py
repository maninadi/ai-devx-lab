
import json

from dataclasses import replace

import pytest

from agent.checkpoint import (
    CheckpointStore,
    ToolBatchJournal,
    RecoveryBlocked,
    recover_readonly_batch,
)

from agent.context import (
    ToolContextBudget,
    ContextBudgetExceeded,
)

from agent.execution_budget import (
    BudgetPolicy,
    ExecutionBudget,
)

from agent.tool_batch import (
    execute_tool_batch,
)

from agent.tool_execution import (
    execute_readonly_invocation,
)

from agent.tool_invocations import (
    ToolInvocation,
)


class Harness:

    def __init__(
        self,
        tmp_path,
        failure=None,
    ):

        self.store = CheckpointStore(
            tmp_path / "checkpoint.json"
        )

        self.journal = ToolBatchJournal(
            self.store
        )

        self.budget = ExecutionBudget(
            BudgetPolicy()
        )

        self.context = ToolContextBudget()

        self.failure = failure
        self.executed = []
        self.events = []

        self.calls = [
            ToolInvocation(
                "call_A",
                "read_file",
                '{"path":"a.py"}',
            ),
            ToolInvocation(
                "call_B",
                "read_file",
                '{"path":"b.py"}',
            ),
            ToolInvocation(
                "call_C",
                "read_file",
                '{"path":"c.py"}',
            ),
        ]

    def dispatch(self, name, args):

        path = args["path"]

        self.executed.append(path)

        if path == "b.py":

            if self.failure == "permission":

                raise PermissionError()

            if self.failure == "missing":

                return {
                    "ok": False,
                    "error": "File not found",
                }

        return {
            "ok": True,
            "path": path,
        }

    def emit(self, event, **fields):

        self.events.append({
            "event": event,
            **fields,
        })

    def execute(self, call, stopped):

        return execute_readonly_invocation(
            invocation=call,
            budget=self.budget,
            dispatch=self.dispatch,
            emit=self.emit,
            turn=1,
            stop_requested=stopped,
            sleep_fn=lambda _: None,
        )

    def prepare(self, call, outcome):

        output, _ = self.context.prepare(
            tool_name=call.name,
            result=outcome.result,
        )

        return output

    def run(
        self,
        *,
        prepare=None,
        stop_requested=False,
    ):

        return execute_tool_batch(
            journal=self.journal,
            run_id="run_55",
            response_id="resp_55",
            turn=1,
            calls=self.calls,
            execute=self.execute,
            prepare=prepare or self.prepare,
            stop_requested=stop_requested,
        )


def decode_results(batch):

    return [
        json.loads(item["output"])
        for item in batch.outputs
    ]


def test_successful_batch_preserves_order(
    tmp_path,
):

    h = Harness(tmp_path)

    batch = h.run()

    assert h.executed == [
        "a.py",
        "b.py",
        "c.py",
    ]

    assert [
        item["call_id"]
        for item in batch.outputs
    ] == [
        "call_A",
        "call_B",
        "call_C",
    ]

    assert all(
        item["ok"]
        for item in decode_results(batch)
    )

    assert batch.stop_requested is False

    assert h.budget.calls_used == 3

    checkpoint = h.store.load()

    assert checkpoint.stage == (
        "ready_for_model"
    )

    assert checkpoint.stop_requested is False


def test_replan_does_not_stop_batch(
    tmp_path,
):

    h = Harness(
        tmp_path,
        failure="missing",
    )

    batch = h.run()

    results = decode_results(batch)

    assert results[0]["ok"] is True

    assert results[1]["error"]["code"] == (
        "not_found"
    )

    assert results[2]["ok"] is True

    assert batch.stop_requested is False

    assert len(h.executed) == 3


def test_permission_stops_remaining_calls(
    tmp_path,
):

    h = Harness(
        tmp_path,
        failure="permission",
    )

    batch = h.run()

    results = decode_results(batch)

    assert h.executed == [
        "a.py",
        "b.py",
    ]

    assert results[1]["error"]["code"] == (
        "permission_denied"
    )

    assert results[2]["error"]["code"] == (
        "execution_stopped"
    )

    assert batch.stop_requested is True

    assert h.budget.calls_used == 2

    checkpoint = h.store.load()

    assert checkpoint.stop_requested is True
    assert len(checkpoint.outputs) == 3

    assert checkpoint.ordered_outputs() == (
        batch.outputs
    )


def test_initial_stop_executes_no_handlers(
    tmp_path,
):

    h = Harness(tmp_path)

    batch = h.run(
        stop_requested=True
    )

    assert h.executed == []

    assert h.budget.calls_used == 0

    assert batch.stop_requested is True

    assert h.store.load().stop_requested is True

    assert [
        item["error"]["code"]
        for item in decode_results(batch)
    ] == [
        "execution_stopped",
        "execution_stopped",
        "execution_stopped",
    ]


def test_stop_is_persisted_before_preparation(
    tmp_path,
):

    h = Harness(
        tmp_path,
        failure="permission",
    )

    def failing_prepare(call, outcome):

        if call.call_id == "call_B":

            checkpoint = h.store.load()

            assert checkpoint.stop_requested
            assert checkpoint.in_flight == (
                "call_B"
            )

            raise ContextBudgetExceeded(
                "Injected context failure"
            )

        return h.prepare(
            call,
            outcome,
        )

    with pytest.raises(
        ContextBudgetExceeded
    ):

        h.run(
            prepare=failing_prepare
        )

    checkpoint = h.store.load()

    assert checkpoint.stop_requested is True

    assert set(checkpoint.outputs) == {
        "call_A"
    }

    assert checkpoint.in_flight == (
        "call_B"
    )

    assert h.executed == [
        "a.py",
        "b.py",
    ]


@pytest.mark.parametrize(
    "allow_replay",
    [False, True],
)
def test_stopped_batch_cannot_replay(
    tmp_path,
    allow_replay,
):

    h = Harness(tmp_path)

    h.journal.begin(
        run_id="run_55",
        response_id="resp_55",
        turn=1,
        calls=h.calls,
    )

    h.journal.start_call("call_A")

    h.journal.mark_stopped("call_A")

    # Reopen the store to simulate a new process.

    reopened = CheckpointStore(
        h.store.path
    )

    def forbidden_execution(call):

        pytest.fail(
            "Stopped batch must not execute"
        )

    with pytest.raises(
        RecoveryBlocked,
        match="Stopped tool batch",
    ):

        recover_readonly_batch(
            reopened,
            forbidden_execution,
            allow_replay_inflight=allow_replay,
        )


def test_completed_stopped_batch_returns_outputs(
    tmp_path,
):

    h = Harness(
        tmp_path,
        failure="permission",
    )

    batch = h.run()

    outputs = recover_readonly_batch(
        CheckpointStore(h.store.path),
        lambda call: pytest.fail(
            "Completed batch must not execute"
        ),
    )

    assert outputs == batch.outputs


def test_stop_cannot_target_another_call(
    tmp_path,
):

    h = Harness(tmp_path)

    h.journal.begin(
        run_id="run_55",
        response_id="resp_55",
        turn=1,
        calls=h.calls,
    )

    h.journal.start_call("call_A")

    with pytest.raises(RecoveryBlocked):

        h.journal.mark_stopped(
            "call_B"
        )

    assert h.store.load().stop_requested is False


def test_legacy_checkpoint_remains_readable(
    tmp_path,
):

    h = Harness(tmp_path)

    h.run()

    data = json.loads(
        h.store.path.read_text()
    )

    del data["stop_requested"]

    h.store.path.write_text(
        json.dumps(data)
    )

    checkpoint = h.store.load()

    assert checkpoint.version == 1

    assert checkpoint.stop_requested is False

    assert checkpoint.stage == (
        "ready_for_model"
    )


@pytest.mark.parametrize(
    "value",
    [1, "false", None],
)
def test_invalid_stop_metadata_rejected(
    tmp_path,
    value,
):

    h = Harness(tmp_path)

    h.run()

    checkpoint = h.store.load()

    with pytest.raises(ValueError):

        replace(
            checkpoint,
            stop_requested=value,
        )


def test_failed_stop_persistence_aborts_batch(
    tmp_path,
    monkeypatch,
):

    h = Harness(
        tmp_path,
        failure="permission",
    )

    original_save = h.store.save

    def failing_save(checkpoint):

        if checkpoint.stop_requested:

            raise OSError(
                "Injected persistence failure"
            )

        original_save(checkpoint)

    monkeypatch.setattr(
        h.store,
        "save",
        failing_save,
    )

    with pytest.raises(OSError):

        h.run()

    assert h.executed == [
        "a.py",
        "b.py",
    ]

    checkpoint = h.store.load()

    assert checkpoint.in_flight == (
        "call_B"
    )

    assert set(checkpoint.outputs) == {
        "call_A"
    }

    assert checkpoint.stop_requested is False
