from copy import deepcopy
from typing import Callable

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError

_TOOL_CONTRACTS = [
    {

        "name": "list_files",
        "description": (
            "List readable source and documentation "
            "files in the repository."
        ),

        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
    },
    {

        "name": "read_file",
        "description": (
            "Read a repository file using a relative path."
        ),

        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Repository-relative file path",
                }
            },
            "required": ["path"],
            "additionalProperties": False,
        },
    },
    {

        "name": "search_repository",
        "description": (
            "Search repository source and documentation for literal text. "
            "Returns file paths, matching line numbers, and short previews. "
            "Use before reading full files when locating evidence."
        ),

        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Literal search text, maximum 100 characters",
                }
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {

        "name": "read_file_range",
        "description": (
            "Read 1 to 40 numbered lines from a repository file. "
            "Use line numbers discovered through search_repository."
        ),

        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "start_line": {"type": "integer"},
                "end_line": {"type": "integer"},
            },
            "required": ["path", "start_line", "end_line"],
            "additionalProperties": False,
        },
    },
    {

        "name": "review_constant",
        "description": (
            "Compare a proposed Python literal constant "
            "value against simple assignments found in "
            "complete, previously observed file excerpts. "
            "Returns supported, contradicted, conflicting, "
            "or insufficient. This does not establish "
            "runtime application behavior."
        ),

        "parameters": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": (
                        "Uppercase Python constant name"
                    ),
                },
                "expected_literal": {
                    "type": "string",
                    "description": (
                        "Python scalar literal, e.g. 0.15"
                    ),
                },
            },
            "required": [
                "name",
                "expected_literal",
            ],
            "additionalProperties": False,
        },
    }
]


class ToolContractError(ValueError):
    """A tool invocation violates its input contract."""


def _build_validators():
    validators = {}

    for contract in _TOOL_CONTRACTS:
        name = contract["name"]
        schema = contract["parameters"]

        if name in validators:
            raise RuntimeError(
                f"Duplicate tool contract: {name}"
            )

        Draft202012Validator.check_schema(schema)

        validators[name] = Draft202012Validator(
            deepcopy(schema)
        )

    return validators


_VALIDATORS = _build_validators()


def tool_names() -> tuple[str, ...]:
    return tuple(_VALIDATORS)


def canonical_tool_contracts() -> list[dict]:
    """Return independent copies of built-in contracts."""
    return deepcopy(_TOOL_CONTRACTS)


def openai_tool_definitions(
    contracts: list[dict] | None = None,
) -> list[dict]:
    """Export contracts for the Responses API."""

    selected = (
        _TOOL_CONTRACTS
        if contracts is None
        else contracts
    )

    return [
        {
            "type": "function",
            "name": contract["name"],
            "description": contract["description"],
            "parameters": deepcopy(
                contract["parameters"]
            ),
            "strict": True,
        }
        for contract in selected
    ]


def anthropic_tool_definitions(
    contracts: list[dict] | None = None,
) -> list[dict]:
    """Export contracts without provider calls."""

    selected = (
        _TOOL_CONTRACTS
        if contracts is None
        else contracts
    )

    return [
        {
            "name": contract["name"],
            "description": contract["description"],
            "input_schema": deepcopy(
                contract["parameters"]
            ),
            "strict": True,
        }
        for contract in selected
    ]


def validate_arguments(
    validator,
    arguments: dict,
) -> None:

    if not isinstance(arguments, dict):
        raise ToolContractError(
            "Arguments must be an object"
        )

    try:
        validator.validate(arguments)

    except ValidationError as exc:
        raise ToolContractError(
            "Arguments violate tool schema"
        ) from exc


def validate_tool_arguments(
    name: str,
    arguments: dict,
) -> None:

    if not isinstance(name, str):
        raise ToolContractError(
            "Invalid tool name"
        )

    validator = _VALIDATORS.get(name)

    if validator is None:
        raise ToolContractError(
            "Unknown tool"
        )

    validate_arguments(
        validator,
        arguments,
    )


def guard_dispatch(
    dispatch: Callable[[str, dict], dict],
) -> Callable[[str, dict], dict]:
    """Validate before invoking an existing handler."""

    def checked_dispatch(
        name: str,
        arguments: dict,
    ) -> dict:

        validate_tool_arguments(
            name,
            arguments,
        )

        return dispatch(name, arguments)

    return checked_dispatch
