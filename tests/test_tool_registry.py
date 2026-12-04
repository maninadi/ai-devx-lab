
import json

import pytest
from jsonschema.exceptions import SchemaError

from agent.claim_review import LiteralFactIndex

from agent.repository_tool_registry import (
    build_repository_registry,
)

from agent.tool_contracts import (
    ToolContractError,
    openai_tool_definitions,
    anthropic_tool_definitions,
)

from agent.tool_registry import (
    ToolRegistry,
    ToolRegistrationError,
)

from agent.tool_recovery import run_tool_safely


def make_contract(name="echo"):
    return {
        "name": name,
        "description": "Return supplied text",
        "parameters": {
            "type": "object",
            "properties": {
                "text": {"type": "string"}
            },
            "required": ["text"],
            "additionalProperties": False,
        },
    }


def register_echo(
    registry,
    name="echo",
    handler=None,
):
    if handler is None:
        def handler(args): return {
            "ok": True,
            "text": args["text"],
        }

    registry.register(
        contract=make_contract(name),
        handler=handler,
        capability="test.echo",
        read_only=True,
    )


def test_dynamic_registration_and_dispatch():

    registry = ToolRegistry()
    register_echo(registry)

    result = registry.select().dispatch(
        "echo",
        {"text": "Day 51"},
    )

    assert result == {
        "ok": True,
        "text": "Day 51",
    }


def test_duplicate_registration_rejected():

    registry = ToolRegistry()
    register_echo(registry)

    with pytest.raises(ToolRegistrationError):
        register_echo(registry)


def test_invalid_schema_rejected():

    registry = ToolRegistry()

    contract = make_contract()

    contract["parameters"]["properties"][
        "text"
    ]["type"] = "not_a_json_type"

    with pytest.raises(SchemaError):
        registry.register(
            contract=contract,
            handler=lambda args: {"ok": True},
            capability="test.echo",
            read_only=True,
        )

    assert registry.names() == ()


def test_non_read_only_registration_rejected():

    registry = ToolRegistry()

    with pytest.raises(ToolRegistrationError):
        registry.register(
            contract=make_contract(),
            handler=lambda args: {"ok": True},
            capability="test.write",
            read_only=False,
        )


def test_unknown_selection_rejected():

    registry = ToolRegistry()
    register_echo(registry)

    with pytest.raises(ToolContractError):
        registry.select({"unknown"})


def test_discovery_does_not_expose_handlers():

    registry = ToolRegistry()
    register_echo(registry)

    assert registry.discover() == [
        {
            "name": "echo",
            "description": "Return supplied text",
            "capability": "test.echo",
            "source": "local",
            "read_only": True,
        }
    ]


def test_filtered_definitions_and_dispatch_agree():

    registry = ToolRegistry()
    executions = []

    def handler(args):
        executions.append(args)
        return {"ok": True}

    register_echo(registry, "visible", handler)
    register_echo(registry, "hidden", handler)

    view = registry.select({"visible"})

    assert view.names() == ("visible",)

    assert [
        item["name"]
        for item in view.openai_definitions()
    ] == ["visible"]

    assert [
        item["name"]
        for item in view.anthropic_definitions()
    ] == ["visible"]

    with pytest.raises(ToolContractError):
        view.dispatch(
            "hidden",
            {"text": "blocked"},
        )

    assert executions == []

    view.dispatch(
        "visible",
        {"text": "allowed"},
    )

    assert executions == [
        {"text": "allowed"}
    ]


def test_empty_selection_stays_empty():

    registry = ToolRegistry()
    register_echo(registry)

    view = registry.select(set())

    assert view.names() == ()
    assert view.discover() == []
    assert view.openai_definitions() == []
    assert view.anthropic_definitions() == []

    with pytest.raises(ToolContractError):
        view.dispatch(
            "echo",
            {"text": "blocked"},
        )


def test_existing_view_does_not_gain_new_tools():

    registry = ToolRegistry()
    register_echo(registry, "first")

    original_view = registry.select()

    register_echo(registry, "second")

    assert original_view.names() == ("first",)

    assert registry.select().names() == (
        "first",
        "second",
    )


def test_registration_copies_input_schema():

    registry = ToolRegistry()
    contract = make_contract()

    registry.register(
        contract=contract,
        handler=lambda args: {"ok": True},
        capability="test.echo",
        read_only=True,
    )

    contract["parameters"]["required"].clear()

    with pytest.raises(ToolContractError):
        registry.select().dispatch("echo", {})


def test_export_mutation_is_isolated():

    registry = ToolRegistry()
    register_echo(registry)

    view = registry.select()

    exported = view.openai_definitions()

    exported[0]["parameters"][
        "required"
    ].clear()

    with pytest.raises(ToolContractError):
        view.dispatch("echo", {})

    assert view.openai_definitions()[0][
        "parameters"
    ]["required"] == ["text"]


def test_invalid_arguments_never_execute_handler():

    registry = ToolRegistry()
    executions = []

    def handler(args):
        executions.append(args)
        return {"ok": True}

    register_echo(registry, handler=handler)

    outcome = run_tool_safely(
        name="echo",
        raw_arguments='{"text": 123}',
        dispatch=registry.select().dispatch,
        max_attempts=2,
    )

    assert outcome.decision == "replan"

    assert outcome.result["error"]["code"] == (
        "invalid_arguments"
    )

    assert outcome.attempts == 1
    assert executions == []


def test_repository_registry_preserves_contracts(
    tmp_path,
):

    registry = build_repository_registry(
        tmp_path,
        LiteralFactIndex(),
    )

    view = registry.select()

    assert len(view.names()) == 5

    assert view.openai_definitions() == (
        openai_tool_definitions()
    )

    assert view.anthropic_definitions() == (
        anthropic_tool_definitions()
    )


def test_repository_handler_integration(
    tmp_path,
):

    (tmp_path / "main.py").write_text(
        "MAX_RETRIES = 3\n",
        encoding="utf-8",
    )

    registry = build_repository_registry(
        tmp_path,
        LiteralFactIndex(),
    )

    view = registry.select()

    outcome = run_tool_safely(
        name="read_file",
        raw_arguments=json.dumps({
            "path": "main.py",
        }),
        dispatch=view.dispatch,
    )

    assert outcome.result["ok"] is True

    assert outcome.result["content"] == (
        "MAX_RETRIES = 3\n"
    )


def test_repository_path_protection_preserved(
    tmp_path,
):

    registry = build_repository_registry(
        tmp_path,
        LiteralFactIndex(),
    )

    result = registry.select().dispatch(
        "read_file",
        {"path": "../outside.py"},
    )

    assert result["ok"] is False
