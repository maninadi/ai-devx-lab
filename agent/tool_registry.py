
from copy import deepcopy
from dataclasses import dataclass
from typing import Callable
import re

from jsonschema import Draft202012Validator

from agent.tool_contracts import (
    ToolContractError,
    validate_arguments,
    openai_tool_definitions,
    anthropic_tool_definitions,
)


ToolHandler = Callable[[dict], dict]


class ToolRegistrationError(ValueError):
    """A tool cannot be registered."""


@dataclass(frozen=True)
class _ToolEntry:
    contract: dict
    handler: ToolHandler
    validator: Draft202012Validator
    capability: str
    source: str


class ToolRegistry:
    """Registry of trusted, read-only tool handlers.

    Registration is an application-controlled
    configuration operation.
    """

    def __init__(self):
        self._entries: dict[str, _ToolEntry] = {}

    def register(
        self,
        *,
        contract: dict,
        handler: ToolHandler,
        capability: str,
        source: str = "local",
        read_only: bool,
    ) -> None:

        if read_only is not True:
            raise ToolRegistrationError(
                "Only read-only tools are supported"
            )

        if not isinstance(contract, dict):
            raise ToolRegistrationError(
                "Invalid tool contract"
            )

        candidate = deepcopy(contract)

        name = candidate.get("name")

        if (
            not isinstance(name, str)
            or re.fullmatch(
                r"[A-Za-z0-9_-]{1,64}",
                name,
            ) is None
        ):
            raise ToolRegistrationError(
                "Invalid tool name"
            )

        if name in self._entries:
            raise ToolRegistrationError(
                f"Duplicate tool: {name}"
            )

        if not callable(handler):
            raise ToolRegistrationError(
                "Handler must be callable"
            )

        for value in (
            candidate.get("description"),
            capability,
            source,
        ):
            if (
                not isinstance(value, str)
                or not value.strip()
            ):
                raise ToolRegistrationError(
                    "Missing tool metadata"
                )

        schema = candidate.get("parameters")

        if (
            not isinstance(schema, dict)
            or schema.get("type") != "object"
        ):
            raise ToolRegistrationError(
                "Tool arguments require an object schema"
            )

        Draft202012Validator.check_schema(schema)

        self._entries[name] = _ToolEntry(
            contract=candidate,
            handler=handler,
            validator=Draft202012Validator(
                deepcopy(schema)
            ),
            capability=capability,
            source=source,
        )

    def names(self) -> tuple[str, ...]:
        return tuple(self._entries)

    def discover(self) -> list[dict]:
        """Return capability metadata, not handlers."""

        return self.select().discover()

    def select(
        self,
        allowed_names: set[str] | None = None,
    ) -> "ToolView":

        if allowed_names is None:
            requested = set(self._entries)
        else:
            requested = set(allowed_names)

        unknown = requested - self._entries.keys()

        if unknown:
            raise ToolContractError(
                "Selection contains unknown tools"
            )

        selected = {
            name: entry
            for name, entry in self._entries.items()
            if name in requested
        }

        return ToolView(selected)


class ToolView:
    """Stable selection used for model and dispatch."""

    def __init__(
        self,
        entries: dict[str, _ToolEntry],
    ):
        self._entries = dict(entries)

    def names(self) -> tuple[str, ...]:
        return tuple(self._entries)

    def discover(self) -> list[dict]:

        return [
            {
                "name": name,
                "description": (
                    entry.contract["description"]
                ),
                "capability": entry.capability,
                "source": entry.source,
                "read_only": True,
            }
            for name, entry in self._entries.items()
        ]

    def _contracts(self) -> list[dict]:

        return [
            deepcopy(entry.contract)
            for entry in self._entries.values()
        ]

    def openai_definitions(self) -> list[dict]:

        return openai_tool_definitions(
            self._contracts()
        )

    def anthropic_definitions(self) -> list[dict]:

        return anthropic_tool_definitions(
            self._contracts()
        )

    def dispatch(
        self,
        name: str,
        arguments: dict,
    ) -> dict:

        if not isinstance(name, str):
            raise ToolContractError(
                "Invalid tool name"
            )

        entry = self._entries.get(name)

        if entry is None:
            raise ToolContractError(
                "Tool is not available"
            )

        validate_arguments(
            entry.validator,
            arguments,
        )

        return entry.handler(arguments)
