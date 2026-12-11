
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from agent.checkpoint import ToolBatchJournal

from agent.tool_invocations import (
    ToolInvocation,
    ToolResult,
)

from agent.tool_recovery import ToolOutcome


@dataclass(frozen=True)
class BatchOutcome:

    outputs: list[dict[str, str]]
    stop_requested: bool


def execute_tool_batch(
    *,
    journal: ToolBatchJournal,
    run_id: str,
    response_id: str,
    turn: int,
    calls: list[ToolInvocation],
    execute: Callable[
        [ToolInvocation, bool],
        ToolOutcome,
    ],
    prepare: Callable[
        [ToolInvocation, ToolOutcome],
        str,
    ],
    stop_requested: bool = False,
) -> BatchOutcome:
    """Coordinate a sequential tool batch.

    The execution callback owns individual
    invocation policies.

    The preparation callback owns context
    preparation and evidence ingestion.

    The journal owns durable batch state.
    """

    journal.begin(
        run_id=run_id,
        response_id=response_id,
        turn=turn,
        calls=calls,
        stop_requested=stop_requested,
    )

    stopped = stop_requested

    for call in calls:

        journal.start_call(call.call_id)

        outcome = execute(
            call,
            stopped,
        )

        if outcome.decision == "stop":

            # Persist the policy before preparing
            # or publishing the result.
            journal.mark_stopped(
                call.call_id
            )

            stopped = True

        output = prepare(
            call,
            outcome,
        )

        journal.complete_result(
            ToolResult.for_invocation(
                call,
                output,
            )
        )

    outputs = journal.finish()

    return BatchOutcome(
        outputs=outputs,
        stop_requested=stopped,
    )
