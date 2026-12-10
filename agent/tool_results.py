
from __future__ import annotations

import json

from dataclasses import dataclass
from typing import Literal


RecoveryDecision = Literal[
    "continue",
    "replan",
    "stop",
]


class ResultContractError(ValueError):
    """A handler returned an invalid result."""


@dataclass(frozen=True)
class ErrorSpec:
    message: str
    recovery: RecoveryDecision


_ERROR_CATALOG = {
    "invalid_arguments": ErrorSpec(
        "Check the tool arguments and try a valid request.",
        "replan",
    ),

    "not_found": ErrorSpec(
        "The requested resource was not found.",
        "replan",
    ),

    "permission_denied": ErrorSpec(
        "The requested resource is not permitted.",
        "stop",
    ),

    "unsupported_file_type": ErrorSpec(
        "Choose a supported repository file type.",
        "replan",
    ),

    "resource_limit": ErrorSpec(
        "Request a smaller file or narrower evidence range.",
        "replan",
    ),

    "read_failed": ErrorSpec(
        "The requested file could not be read.",
        "replan",
    ),

    "tool_reported_failure": ErrorSpec(
        "The tool could not complete the requested operation.",
        "replan",
    ),

    "transient_exhausted": ErrorSpec(
        "The available execution retries were exhausted.",
        "replan",
    ),

    "invalid_tool_result": ErrorSpec(
        "The tool returned an invalid result.",
        "stop",
    ),

    "internal_tool_error": ErrorSpec(
        "An unexpected tool execution failure occurred.",
        "stop",
    ),

    "cost_budget_reached": ErrorSpec(
        "The application cost budget was reached.",
        "stop",
    ),

    "budget_exhausted": ErrorSpec(
        "The application execution budget was reached.",
        "stop",
    ),

    "deadline_exceeded": ErrorSpec(
        "The execution deadline was exceeded.",
        "stop",
    ),

    "repeated_request": ErrorSpec(
        "The request exceeded the repetition limit.",
        "stop",
    ),

    "execution_stopped": ErrorSpec(
        "The tool was skipped because execution stopped.",
        "stop",
    ),
}


def failure_result(code: str) -> dict:

    spec = _ERROR_CATALOG[code]

    return {
        "ok": False,
        "error": {
            "code": code,
            "message": spec.message,
        },
        "recovery": spec.recovery,
    }


# Migration adapter for existing local handlers.
# Match only known, complete error strings.

_LEGACY_ERRORS = {
    "Invalid path": "invalid_arguments",
    "Invalid arguments": "invalid_arguments",
    "Unexpected arguments": "invalid_arguments",
    "Expected path only": "invalid_arguments",
    "Unknown tool": "invalid_arguments",

    "Invalid search query": "invalid_arguments",
    "Invalid line range": "invalid_arguments",
    "Start line exceeds file length": "invalid_arguments",

    "Invalid review arguments": "invalid_arguments",
    "Expected value must be a literal": "invalid_arguments",
    "Expected value must be scalar": "invalid_arguments",

    "File not found": "not_found",
    "File does not exist": "not_found",

    "Path not permitted": "permission_denied",
    "Excluded path": "permission_denied",
    "Symlinks not permitted": "permission_denied",
    "Outside repository": "permission_denied",

    "Unsafe path": "permission_denied",
    "Hidden paths are not allowed": "permission_denied",
    "Symlinked paths are not allowed": "permission_denied",
    "Symlinks are not allowed": "permission_denied",
    "Path outside repository": "permission_denied",

    "Unsupported file type": "unsupported_file_type",

    "File too large": "resource_limit",
    "File exceeds size limit": "resource_limit",

    "Cannot read file": "read_failed",
}


_HANDLER_ERROR_CODES = frozenset({
    "invalid_arguments",
    "not_found",
    "permission_denied",
    "unsupported_file_type",
    "resource_limit",
    "read_failed",
    "tool_reported_failure",
})


def _normalize_handler_failure(
    result: dict,
) -> dict:

    error = result.get("error")

    if isinstance(error, str):

        if not error.strip():
            raise ResultContractError(
                "Empty handler error"
            )

        code = _LEGACY_ERRORS.get(
            error,
            "tool_reported_failure",
        )

    elif isinstance(error, dict):

        code = error.get("code")

        if (
            not isinstance(code, str)
            or code not in _HANDLER_ERROR_CODES
        ):
            raise ResultContractError(
                "Unsupported handler error code"
            )

    else:

        raise ResultContractError(
            "Missing or invalid handler error"
        )

    # Never forward the original failure message,
    # recovery decision, or arbitrary extra fields.

    return failure_result(code)


def _validate_json_tree(
    value,
    depth: int = 0,
) -> None:

    if depth > 64:
        raise ResultContractError(
            "Result nesting limit exceeded"
        )

    if value is None:
        return

    if type(value) in (
        str,
        bool,
        int,
        float,
    ):
        return

    if type(value) is list:

        for item in value:
            _validate_json_tree(
                item,
                depth + 1,
            )

        return

    if type(value) is dict:

        for key, item in value.items():

            if type(key) is not str:
                raise ResultContractError(
                    "JSON object keys must be strings"
                )

            _validate_json_tree(
                item,
                depth + 1,
            )

        return

    raise ResultContractError(
        "Unsupported result value type"
    )


def normalize_handler_result(
    result,
) -> dict:

    if (
        type(result) is not dict
        or type(result.get("ok")) is not bool
    ):
        raise ResultContractError(
            "Invalid result envelope"
        )

    if result["ok"] is False:

        return _normalize_handler_failure(
            result
        )

    # A success cannot also declare a failure
    # or override the runtime's recovery policy.

    if (
        "error" in result
        or "recovery" in result
    ):
        raise ResultContractError(
            "Conflicting success metadata"
        )


def _validate_json_tree(
    value,
    depth: int = 0,
) -> None:

    if depth > 64:
        raise ResultContractError(
            "Result nesting limit exceeded"
        )

    if value is None:
        return

    if type(value) in (
        str,
        bool,
        int,
        float,
    ):
        return

    if type(value) is list:

        for item in value:
            _validate_json_tree(
                item,
                depth + 1,
            )

        return

    if type(value) is dict:

        for key, item in value.items():

            if type(key) is not str:
                raise ResultContractError(
                    "JSON object keys must be strings"
                )

            _validate_json_tree(
                item,
                depth + 1,
            )

        return

    raise ResultContractError(
        "Unsupported result value type"
    )


def normalize_handler_result(
    result,
) -> dict:

    if (
        type(result) is not dict
        or type(result.get("ok")) is not bool
    ):
        raise ResultContractError(
            "Invalid result envelope"
        )

    if result["ok"] is False:

        return _normalize_handler_failure(
            result
        )

    # A success cannot also declare a failure
    # or override the runtime's recovery policy.

    if (
        "error" in result
        or "recovery" in result
    ):
        raise ResultContractError(
            "Conflicting success metadata"
        )

    _validate_json_tree(result)

    try:

        json.dumps(
            result,
            ensure_ascii=True,
            allow_nan=False,
        )

    except (
        TypeError,
        ValueError,
        RecursionError,
        OverflowError,
    ) as exc:

        raise ResultContractError(
            "Result is not valid JSON"
        ) from exc

    # Preserve existing evidence payload fields.

    return result
