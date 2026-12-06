
import json
from dataclasses import asdict
from types import SimpleNamespace

import pytest

from agent.tool_invocations import (
    InvocationProtocolError,
    ToolInvocation,
    ToolResult,
    decode_openai_calls,
    decode_anthropic_calls,
    encode_openai_result,
    encode_anthropic_result,
)

from agent.checkpoint import (
    ToolCall,
    CheckpointStore,
    ToolBatchJournal,
    RecoveryBlocked,
    recover_readonly_batch,
)

from agent.tool_registry import ToolRegistry
from agent.tool_recovery import run_tool_safely
from agent.context import ToolContextBudget


def openai_item(
    call_id="call_52",
    arguments='{"path":"main.py"}',
):

    return SimpleNamespace(
        type="function_call",
        id="fc_52",
        call_id=call_id,
        name="read_file",
        arguments=arguments,
    )


def test_openai_uses_call_id_not_item_id():

    item = openai_item()

    calls = decode_openai_calls([item])

    assert calls == [
        ToolInvocation(
            call_id="call_52",
            name="read_file",
            arguments='{"path":"main.py"}',
        )
    ]

    result = ToolResult.for_invocation(
        calls[0],
        '{"ok":true}',
    )

    encoded = encode_openai_result(result)

    assert encoded["call_id"] == "call_52"
    assert encoded["call_id"] != item.id


def test_anthropic_normalization():

    calls = decode_anthropic_calls([
        {
            "type": "tool_use",
            "id": "toolu_52",
            "name": "read_file",
            "input": {"path": "main.py"},
        }
    ])

    assert calls[0].call_id == "toolu_52"
    assert calls[0].name == "read_file"

    assert json.loads(calls[0].arguments) == {
        "path": "main.py"
    }


def test_non_tool_items_are_ignored():

    items = [
        SimpleNamespace(type="message"),
        SimpleNamespace(type="reasoning"),
        openai_item(),
    ]

    assert len(decode_openai_calls(items)) == 1

    assert decode_openai_calls(
        items[:2]
    ) == []


def test_duplicate_openai_call_ids_rejected():

    with pytest.raises(InvocationProtocolError):

        decode_openai_calls([
            openai_item(),
            openai_item(),
        ])


def test_duplicate_anthropic_ids_rejected():

    block = {
        "type": "tool_use",
        "id": "toolu_52",
        "name": "read_file",
        "input": {"path": "main.py"},
    }

    with pytest.raises(InvocationProtocolError):

        decode_anthropic_calls([block, block])


@pytest.mark.parametrize(
    "call_id",
    [None, "", "   ", 123],
)
def test_invalid_call_identity_rejected(call_id):

    with pytest.raises(InvocationProtocolError):

        decode_openai_calls([
            openai_item(call_id=call_id)
        ])


def test_missing_tool_name_rejected():

    item = openai_item()

    del item.name

    with pytest.raises(InvocationProtocolError):

        decode_openai_calls([item])


def test_invalid_argument_type_rejected():

    with pytest.raises(InvocationProtocolError):

        decode_openai_calls([
            openai_item(arguments={})
        ])


def test_malformed_json_preserved_for_recovery():

    raw = '{"path":'

    call = decode_openai_calls([
        openai_item(arguments=raw)
    ])[0]

    assert call.arguments == raw

    executed = []

    def handler(name, args):
        executed.append(args)
        return {"ok": True}

    outcome = run_tool_safely(
        name=call.name,
        raw_arguments=call.arguments,
        dispatch=handler,
    )

    assert outcome.result["ok"] is False

    assert outcome.result["error"]["code"] == (
        "invalid_arguments"
    )

    assert outcome.attempts == 0
    assert executed == []


def test_anthropic_non_object_input_rejected():

    with pytest.raises(InvocationProtocolError):

        decode_anthropic_calls([
            {
                "type": "tool_use",
                "id": "toolu_52",
                "name": "read_file",
                "input": [],
            }
        ])


def test_provider_result_formats():

    result = ToolResult(
        call_id="call_52",
        output='{"ok":false}',
    )

    assert encode_openai_result(result) == {
        "type": "function_call_output",
        "call_id": "call_52",
        "output": '{"ok":false}',
    }

    assert encode_anthropic_result(
        result,
        is_error=True,
    ) == {
        "type": "tool_result",
        "tool_use_id": "call_52",
        "content": '{"ok":false}',
        "is_error": True,
    }


def test_checkpoint_call_compatibility():

    assert ToolCall is ToolInvocation

    call = ToolCall(
        "call_52",
        "read_file",
        '{"path":"main.py"}',
    )

    assert asdict(call) == {
        "call_id": "call_52",
        "name": "read_file",
        "arguments": '{"path":"main.py"}',
    }


def make_batch(tmp_path):

    store = CheckpointStore(
        tmp_path / "checkpoint.json"
    )

    journal = ToolBatchJournal(store)

    calls = decode_openai_calls([
        openai_item(
            call_id="call_A",
            arguments='{"path":"a.py"}',
        ),
        openai_item(
            call_id="call_B",
            arguments='{"path":"b.py"}',
        ),
    ])

    journal.begin(
        run_id="run_52",
        response_id="resp_52",
        turn=1,
        calls=calls,
    )

    return store, journal, calls


def test_result_for_wrong_call_is_rejected(
    tmp_path,
):

    store, journal, calls = make_batch(
        tmp_path
    )

    journal.start_call(calls[0].call_id)

    wrong_result = ToolResult.for_invocation(
        calls[1],
        '{"ok":true}',
    )

    with pytest.raises(ValueError):

        journal.complete_result(
            wrong_result
        )

    checkpoint = store.load()

    assert checkpoint.outputs == {}
    assert checkpoint.in_flight == "call_A"


def test_results_returned_in_invocation_order(
    tmp_path,
):

    store, journal, calls = make_batch(
        tmp_path
    )

    # Execute in reverse order while remaining
    # sequential and respecting the journal.

    for call in reversed(calls):

        journal.start_call(call.call_id)

        journal.complete_result(
            ToolResult.for_invocation(
                call,
                json.dumps({
                    "ok": True,
                    "source": call.call_id,
                }),
            )
        )

    outputs = journal.finish()

    assert [
        item["call_id"] for item in outputs
    ] == ["call_A", "call_B"]

    assert json.loads(
        outputs[0]["output"]
    )["source"] == "call_A"

    assert json.loads(
        outputs[1]["output"]
    )["source"] == "call_B"

    assert store.load().ordered_outputs() == (
        outputs
    )


def test_missing_result_blocks_completion(
    tmp_path,
):

    _, journal, calls = make_batch(tmp_path)

    journal.start_call(calls[0].call_id)

    journal.complete_result(
        ToolResult.for_invocation(
            calls[0],
            '{"ok":true}',
        )
    )

    with pytest.raises(RecoveryBlocked):

        journal.finish()


def test_recovery_preserves_completed_identity(
    tmp_path,
):

    store, journal, calls = make_batch(
        tmp_path
    )

    journal.start_call("call_A")

    journal.complete_result(
        ToolResult.for_invocation(
            calls[0],
            '{"ok":true,"saved":true}',
        )
    )

    executed = []

    def recover(call):

        executed.append(call.call_id)

        return '{"ok":true,"recovered":true}'

    outputs = recover_readonly_batch(
        CheckpointStore(store.path),
        recover,
    )

    assert executed == ["call_B"]

    assert outputs[0]["call_id"] == "call_A"
    assert outputs[1]["call_id"] == "call_B"

    assert json.loads(
        outputs[0]["output"]
    )["saved"] is True

    assert json.loads(
        outputs[1]["output"]
    )["recovered"] is True


def test_registry_execution_and_result_roundtrip(
    tmp_path,
):

    store, journal, calls = make_batch(
        tmp_path
    )

    registry = ToolRegistry()

    registry.register(
        contract={
            "name": "read_file",
            "description": "Synthetic read tool",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"}
                },
                "required": ["path"],
                "additionalProperties": False,
            },
        },
        handler=lambda args: {
            "ok": True,
            "path": args["path"],
        },
        capability="test.read",
        read_only=True,
    )

    view = registry.select()
    context_budget = ToolContextBudget()

    for call in calls:

        journal.start_call(call.call_id)

        outcome = run_tool_safely(
            name=call.name,
            raw_arguments=call.arguments,
            dispatch=view.dispatch,
        )

        output, _ = context_budget.prepare(
            tool_name=call.name,
            result=outcome.result,
        )

        journal.complete_result(
            ToolResult.for_invocation(
                call,
                output,
            )
        )

    results = journal.finish()

    assert [
        json.loads(item["output"])["path"]
        for item in results
    ] == ["a.py", "b.py"]

    assert results == (
        store.load().ordered_outputs()
    )
