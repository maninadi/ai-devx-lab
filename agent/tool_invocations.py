
from dataclasses import dataclass
from typing import Iterable
import json


class InvocationProtocolError(ValueError):
    """A tool invocation cannot be safely correlated."""


def _require_identity(value, field: str) -> None:

    if (
        not isinstance(value, str)
        or not value.strip()
    ):
        raise InvocationProtocolError(
            f"Invalid {field}"
        )


@dataclass(frozen=True)
class ToolInvocation:

    call_id: str
    name: str
    arguments: str

    def __post_init__(self) -> None:

        _require_identity(
            self.call_id,
            "call ID",
        )

        _require_identity(
            self.name,
            "tool name",
        )

        if not isinstance(
            self.arguments, str
        ):
            raise InvocationProtocolError(
                "Arguments must be a string"
            )


@dataclass(frozen=True)
class ToolResult:

    call_id: str
    output: str

    def __post_init__(self) -> None:

        _require_identity(
            self.call_id,
            "call ID",
        )

        if not isinstance(self.output, str):
            raise InvocationProtocolError(
                "Output must be a string"
            )

    @classmethod
    def for_invocation(
        cls,
        invocation: ToolInvocation,
        output: str,
    ) -> "ToolResult":

        return cls(
            call_id=invocation.call_id,
            output=output,
        )


def validate_unique_calls(
    calls: list[ToolInvocation],
) -> None:

    ids = [call.call_id for call in calls]

    if len(ids) != len(set(ids)):
        raise InvocationProtocolError(
            "Duplicate tool call ID"
        )


def decode_openai_calls(
    items: Iterable,
) -> list[ToolInvocation]:
    """Decode completed Responses API output items."""

    calls = []

    for item in items:

        if getattr(item, "type", None) != (
            "function_call"
        ):
            continue

        calls.append(
            ToolInvocation(
                call_id=getattr(
                    item, "call_id", None
                ),
                name=getattr(
                    item, "name", None
                ),
                arguments=getattr(
                    item, "arguments", None
                ),
            )
        )

    validate_unique_calls(calls)

    return calls


def decode_anthropic_calls(
    blocks: Iterable[dict],
) -> list[ToolInvocation]:
    """Offline adapter for ordinary client tools."""

    calls = []

    for block in blocks:

        if block.get("type") != "tool_use":
            continue

        if block.get("toolset_name") is not None:
            raise InvocationProtocolError(
                "Toolset members are unsupported"
            )

        arguments = block.get("input")

        if not isinstance(arguments, dict):
            raise InvocationProtocolError(
                "Tool input must be an object"
            )

        try:
            serialized = json.dumps(
                arguments,
                ensure_ascii=True,
                allow_nan=False,
                separators=(",", ":"),
            )

        except (ValueError, TypeError) as exc:
            raise InvocationProtocolError(
                "Tool input is not serializable"
            ) from exc

        calls.append(
            ToolInvocation(
                call_id=block.get("id"),
                name=block.get("name"),
                arguments=serialized,
            )
        )

    validate_unique_calls(calls)

    return calls


def encode_openai_result(
    result: ToolResult,
) -> dict[str, str]:

    return {
        "type": "function_call_output",
        "call_id": result.call_id,
        "output": result.output,
    }


def encode_anthropic_result(
    result: ToolResult,
    *,
    is_error: bool,
) -> dict:

    if type(is_error) is not bool:
        raise InvocationProtocolError(
            "is_error must be a boolean"
        )

    return {
        "type": "tool_result",
        "tool_use_id": result.call_id,
        "content": result.output,
        "is_error": is_error,
    }
