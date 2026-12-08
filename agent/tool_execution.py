
from __future__ import annotations

import json

from time import sleep
from typing import Callable

from agent.execution_budget import ExecutionBudget

from agent.tool_invocations import ToolInvocation

from agent.tool_recovery import (
    ToolOutcome,
    parse_tool_arguments,
    run_parsed_tool_safely,
)


def _blocked_outcome(code: str) -> ToolOutcome:

    return ToolOutcome(
        result={
            "ok": False,
            "error": {
                "code": code,
                "message": (
                    "Tool execution was blocked "
                    "by application policy."
                ),
            },
            "recovery": "stop",
        },
        decision="stop",
        attempts=0,
        events=(),
    )


def execute_readonly_invocation(
    *,
    invocation: ToolInvocation,
    budget: ExecutionBudget,
    dispatch: Callable[[str, dict], dict],
    emit: Callable,
    turn: int,
    cost_limit_reached: bool = False,
    stop_requested: bool = False,
    sleep_fn: Callable[[float], None] = sleep,
) -> ToolOutcome:
    """Execute one logical read-only invocation.

    This component owns admission, argument parsing,
    dispatch recovery and execution diagnostics.

    It does not own durable result publication.
    """

    name = invocation.name
    call_id = invocation.call_id

    if cost_limit_reached:

        emit(
            "cost_budget_blocked_tool",
            turn=turn,
            call_id=call_id,
            tool_name=name,
        )

        return _blocked_outcome(
            "cost_budget_reached"
        )

    if stop_requested:

        emit(
            "tool_execution_skipped",
            turn=turn,
            call_id=call_id,
            tool_name=name,
            reason="execution_stopped",
        )

        return _blocked_outcome(
            "execution_stopped"
        )

    emit(
        "tool_requested",
        turn=turn,
        tool=name,
        call_id=call_id,
    )

    # Parse once for this execution lifecycle.
    arguments = parse_tool_arguments(
        invocation.arguments
    )

    if arguments is None:

        normalized = invocation.arguments

    else:

        try:
            normalized = json.dumps(
                arguments,
                sort_keys=True,
                separators=(",", ":"),
            )

        except (
            ValueError,
            TypeError,
            RecursionError,
        ):
            arguments = None
            normalized = invocation.arguments

    decision = budget.admit(
        name=name,
        raw_arguments=invocation.arguments,
        normalized_arguments=normalized,
    )

    emit(
        "budget_checked",
        turn=turn,
        tool_name=name,
        call_id=call_id,
        allowed=decision.allowed,
        reason=decision.reason,
        calls_used=decision.calls_used,
    )

    if not decision.allowed:

        return _blocked_outcome(
            decision.reason
        )

    outcome = run_parsed_tool_safely(
        name=name,
        arguments=arguments,
        dispatch=dispatch,
        max_attempts=2,
        sleep_fn=sleep_fn,
    )

    for event in outcome.events:

        emit(
            event["event"],
            turn=turn,
            tool_name=name,
            call_id=call_id,
            attempt=event["attempt"],
            error_code=event.get("error_code"),
        )

    emit(
        "tool_recovery_decided",
        turn=turn,
        tool_name=name,
        call_id=call_id,
        decision=outcome.decision,
        attempts=outcome.attempts,
    )

    if (
        name == "review_constant"
        and arguments is not None
    ):

        reviewed_name = arguments.get("name")

        emit(
            "claim_reviewed",
            turn=turn,
            call_id=call_id,
            name=(
                reviewed_name
                if isinstance(reviewed_name, str)
                else None
            ),
            status=outcome.result.get("status"),
            evidence_count=outcome.result.get(
                "evidence_total",
                0,
            ),
        )

    return outcome
