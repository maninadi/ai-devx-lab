
import json

import pytest

from agent.tool_contracts import (
    ToolContractError,
    tool_names,
    openai_tool_definitions,
    anthropic_tool_definitions,
    validate_tool_arguments,
    guard_dispatch,
)

from agent.tool_recovery import run_tool_safely
from agent.tools import execute_tool


def test_all_existing_tools_are_declared():

    assert set(tool_names()) == {
        "list_files",
        "read_file",
        "search_repository",
        "read_file_range",
        "review_constant",
    }


@pytest.mark.parametrize(
    "name, arguments",
    [
        ("list_files", {}),
        ("read_file", {"path": "main.py"}),
        (
            "search_repository",
            {"query": "MAX_RETRIES"},
        ),
        (
            "read_file_range",
            {
                "path": "main.py",
                "start_line": 1,
                "end_line": 10,
            },
        ),
        (
            "review_constant",
            {
                "name": "MAX_RETRIES",
                "expected_literal": "3",
            },
        ),
    ],
)
def test_valid_arguments(name, arguments):

    validate_tool_arguments(
        name,
        arguments,
    )


@pytest.mark.parametrize(
    "name, arguments",
    [
        ("unknown_tool", {}),
        ("list_files", {"unexpected": True}),
        ("read_file", {}),
        ("read_file", {"path": 123}),
        (
            "read_file",
            {
                "path": "main.py",
                "unexpected": True,
            },
        ),
        ("search_repository", {}),
        (
            "search_repository",
            {"query": None},
        ),
        (
            "read_file_range",
            {
                "path": "main.py",
                "start_line": "1",
                "end_line": 10,
            },
        ),
        (
            "read_file_range",
            {
                "path": "main.py",
                "start_line": True,
                "end_line": 10,
            },
        ),
        (
            "review_constant",
            {"name": "MAX_RETRIES"},
        ),
        ("read_file", []),
    ],
)
def test_invalid_arguments(name, arguments):

    with pytest.raises(ToolContractError):
        validate_tool_arguments(
            name,
            arguments,
        )


def test_provider_schemas_are_equivalent():

    openai = {
        tool["name"]: tool
        for tool in openai_tool_definitions()
    }

    anthropic = {
        tool["name"]: tool
        for tool in anthropic_tool_definitions()
    }

    assert openai.keys() == anthropic.keys()

    for name in openai:

        assert openai[name]["parameters"] == (
            anthropic[name]["input_schema"]
        )

        assert openai[name]["description"] == (
            anthropic[name]["description"]
        )

        assert openai[name]["type"] == "function"
        assert openai[name]["strict"] is True


def test_export_mutation_cannot_change_contract():

    exported = openai_tool_definitions()

    read_file = next(
        tool
        for tool in exported
        if tool["name"] == "read_file"
    )

    read_file["parameters"]["required"].clear()

    with pytest.raises(ToolContractError):
        validate_tool_arguments(
            "read_file",
            {},
        )


def test_invalid_request_never_reaches_handler():

    executions = []

    def handler(name, arguments):
        executions.append((name, arguments))
        return {"ok": True}

    dispatch = guard_dispatch(handler)

    with pytest.raises(ToolContractError):
        dispatch("read_file", {})

    assert executions == []


def test_recovery_classifies_contract_failure():

    executions = []

    def handler(name, arguments):
        executions.append((name, arguments))
        return {"ok": True}

    outcome = run_tool_safely(
        name="read_file",
        raw_arguments='{"path": 123}',
        dispatch=guard_dispatch(handler),
        max_attempts=2,
    )

    assert outcome.result["ok"] is False

    assert outcome.result["error"]["code"] == (
        "invalid_arguments"
    )

    assert outcome.decision == "replan"
    assert outcome.attempts == 1

    # A dispatch attempt was made, but the actual
    # handler never executed.
    assert executions == []


def test_valid_request_reaches_existing_handler(
    tmp_path,
):

    (tmp_path / "main.py").write_text(
        "MAX_RETRIES = 3\n",
        encoding="utf-8",
    )

    def handler(name, arguments):
        return execute_tool(
            name,
            arguments,
            tmp_path,
        )

    outcome = run_tool_safely(
        name="read_file",
        raw_arguments=json.dumps({
            "path": "main.py",
        }),
        dispatch=guard_dispatch(handler),
    )

    assert outcome.result["ok"] is True

    assert outcome.result["content"] == (
        "MAX_RETRIES = 3\n"
    )


def test_schema_valid_path_can_still_be_denied(
    tmp_path,
):

    arguments = {
        "path": "../outside.py",
    }

    # Structurally valid.
    validate_tool_arguments(
        "read_file",
        arguments,
    )

    def handler(name, arguments):
        return execute_tool(
            name,
            arguments,
            tmp_path,
        )

    dispatch = guard_dispatch(handler)

    result = dispatch(
        "read_file",
        arguments,
    )

    # Semantically prohibited by the existing tool.
    assert result["ok"] is False


def test_agent_uses_canonical_definitions():

    from agent.loop import TOOLS

    assert TOOLS == openai_tool_definitions()
