
from agent.claim_review import LiteralFactIndex
from agent.repository_tool_registry import (
    build_repository_registry,
)
from agent.context import ContextPolicy
from agent.tool_invocations import ToolInvocation
from agent.tool_execution import (
    execute_readonly_invocation,
)
from agent.execution_budget import (
    BudgetPolicy,
    ExecutionBudget,
)
import json

import pytest

from agent.tool_results import (
    ResultContractError,
    failure_result,
    normalize_handler_result,
)

from agent.tool_recovery import run_tool_safely
from agent.context import ToolContextBudget


def execute(handler):

    return run_tool_safely(
        name="read_file",
        raw_arguments='{"path":"main.py"}',
        dispatch=handler,
        sleep_fn=lambda _: None,
    )


def test_success_preserves_evidence_payload():

    result = {
        "ok": True,
        "path": "main.py",
        "content": "MAX_RETRIES = 3",
        "metadata": {
            "lines": [1, 2, 3],
        },
    }

    assert normalize_handler_result(
        result
    ) == result


@pytest.mark.parametrize(
    "result",
    [
        None,
        [],
        {"content": "missing status"},
        {"ok": 1},
        {"ok": True, "error": "failed"},
        {"ok": True, "recovery": "stop"},
        {"ok": False},
        {"ok": False, "error": ""},
        {"ok": False, "error": []},
        {
            "ok": False,
            "error": {"code": "unknown_code"},
        },
        {
            "ok": False,
            "error": {"code": "budget_exhausted"},
        },
    ],
)
def test_invalid_result_envelopes(result):

    with pytest.raises(ResultContractError):

        normalize_handler_result(result)


@pytest.mark.parametrize(
    "value",
    [
        float("nan"),
        float("inf"),
        float("-inf"),
        object(),
        {1, 2},
        (1, 2),
        {1: "non-string key"},
    ],
)
def test_invalid_success_data(value):

    with pytest.raises(ResultContractError):

        normalize_handler_result({
            "ok": True,
            "value": value,
        })


def test_circular_result_is_rejected():

    result = {"ok": True}

    result["nested"] = result

    with pytest.raises(ResultContractError):

        normalize_handler_result(result)


@pytest.mark.parametrize(
    "legacy_error, code, recovery",
    [
        (
            "File not found",
            "not_found",
            "replan",
        ),
        (
            "Invalid line range",
            "invalid_arguments",
            "replan",
        ),
        (
            "File too large",
            "resource_limit",
            "replan",
        ),
        (
            "Path not permitted",
            "permission_denied",
            "stop",
        ),
        (
            "Unsafe path",
            "permission_denied",
            "stop",
        ),
        (
            "Unsupported file type",
            "unsupported_file_type",
            "replan",
        ),
    ],
)
def test_legacy_error_normalization(
    legacy_error,
    code,
    recovery,
):

    outcome = execute(
        lambda name, args: {
            "ok": False,
            "error": legacy_error,
        }
    )

    assert outcome.result == failure_result(code)
    assert outcome.decision == recovery
    assert outcome.attempts == 1


def test_raw_failure_text_is_not_exposed():

    secret = "/private/location/credentials.json"

    outcome = execute(
        lambda name, args: {
            "ok": False,
            "error": f"Cannot read {secret}",
            "debug": secret,
            "content": secret,
        }
    )

    assert outcome.result == failure_result(
        "tool_reported_failure"
    )

    assert secret not in json.dumps(
        outcome.result
    )


def test_handler_cannot_override_recovery():

    outcome = execute(
        lambda name, args: {
            "ok": False,
            "error": {
                "code": "permission_denied",
                "message": "Private diagnostic",
            },
            "recovery": "continue",
        }
    )

    assert outcome.decision == "stop"

    assert outcome.result == failure_result(
        "permission_denied"
    )

    assert (
        "Private diagnostic"
        not in str(outcome.result)
    )


def test_invalid_output_is_not_invalid_input():

    executions = []

    def handler(name, args):

        executions.append(1)

        return {
            "ok": True,
            "content": object(),
        }

    outcome = execute(handler)

    assert outcome.decision == "stop"

    assert outcome.result["error"]["code"] == (
        "invalid_tool_result"
    )

    assert outcome.attempts == 1
    assert executions == [1]


def test_exception_and_returned_permission_agree():

    def handler(name, args):

        raise PermissionError(
            "Private filesystem information"
        )

    raised = execute(handler)

    returned = execute(
        lambda name, args: {
            "ok": False,
            "error": "Path not permitted",
        }
    )

    assert raised.result == returned.result
    assert raised.decision == returned.decision
    assert raised.decision == "stop"


def test_failure_constructors_are_independent():

    first = failure_result("not_found")

    first["error"]["code"] = "modified"

    second = failure_result("not_found")

    assert second["error"]["code"] == "not_found"


def test_context_rejects_nonstandard_numbers():

    budget = ToolContextBudget()

    with pytest.raises(ValueError):

        budget.prepare(
            tool_name="read_file",
            result={
                "ok": True,
                "value": float("nan"),
            },
        )

    assert budget.used_chars == 0


def test_repository_permission_failure_stops(
    tmp_path,
):

    registry = build_repository_registry(
        tmp_path,
        LiteralFactIndex(),
    )

    outcome = execute_readonly_invocation(
        invocation=ToolInvocation(
            "call_54",
            "read_file",
            '{"path":"../outside.py"}',
        ),
        budget=ExecutionBudget(
            BudgetPolicy()
        ),
        dispatch=registry.select().dispatch,
        emit=lambda *args, **kwargs: None,
        turn=1,
        sleep_fn=lambda _: None,
    )

    assert outcome.result == failure_result(
        "permission_denied"
    )

    assert outcome.decision == "stop"


def test_budget_error_uses_canonical_catalog():

    outcome = execute_readonly_invocation(
        invocation=ToolInvocation(
            "call_54",
            "list_files",
            "{}",
        ),
        budget=ExecutionBudget(
            BudgetPolicy()
        ),
        dispatch=lambda name, args: (
            pytest.fail("Must not execute")
        ),
        emit=lambda *args, **kwargs: None,
        turn=1,
        cost_limit_reached=True,
    )

    assert outcome.result == failure_result(
        "cost_budget_reached"
    )

    assert outcome.attempts == 0
    assert outcome.decision == "stop"


@pytest.mark.parametrize(
    "code",
    [
        "invalid_arguments",
        "permission_denied",
        "transient_exhausted",
        "invalid_tool_result",
        "execution_stopped",
        "budget_exhausted",
    ],
)
def test_canonical_failure_fits_minimum_context(
    code,
):

    budget = ToolContextBudget(
        ContextPolicy(
            max_tool_result_chars=256,
            max_total_tool_chars=256,
        )
    )

    result = failure_result(code)

    output, metadata = budget.prepare(
        tool_name="read_file",
        result=result,
    )

    assert json.loads(output) == result

    assert metadata["truncated"] is False

    assert len(output) <= 256
