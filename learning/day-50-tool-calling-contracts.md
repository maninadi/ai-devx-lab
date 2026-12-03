
# Day 50 — Tool Calling Architecture & Contracts

## Objective

Separate model-facing tool definitions from
provider-specific formats and enforce canonical
contracts before local execution.

## Official resources

- https://developers.openai.com/api/docs/guides/function-calling
- https://platform.claude.com/docs/en/agents-and-tools/tool-use/overview
- https://platform.claude.com/docs/en/agents-and-tools/tool-use/define-tools
- https://json-schema.org/understanding-json-schema/reference/object
- https://python-jsonschema.readthedocs.io/en/stable/validate/

## Repository changes

Created:
- agent/tool_contracts.py
- tests/test_tool_contracts.py
- learning/day-50-tool-calling-contracts.md

Modified:
- agent/loop.py
- pyproject.toml
- uv.lock

## Architecture

Canonical tool contracts
    -> OpenAI definition adapter
    -> Anthropic definition adapter

Model tool request
    -> Existing budget checks
    -> Existing recovery wrapper
    -> Contract validation
    -> Existing dispatcher
    -> Existing tool handler

## Design decisions

- One source of truth for input schemas.
- Validate schemas during initialization.
- Reject unknown tool names.
- Reject missing and unexpected arguments.
- Do not coerce incorrectly typed arguments.
- Export independent schema copies.
- Preserve existing recovery behavior.
- Keep authorization separate from validation.

## Dependency decision

Use jsonschema rather than introducing
an agent framework or duplicating schemas.

## Verification

Baseline commit:
Baseline regression count:
New test results:
Tool definitions unchanged:
Full regression results:
Corrections made:

## Remaining limitations

- No dynamic registration.
- No provider-neutral invocation object yet.
- No comprehensive permission engine.
- No side-effecting tools introduced.
- JSON parsing hardening remains separate.
- Handler-specific domain checks remain necessary.
- Anthropic adapter not tested against a live API.

## Reflection

1. Why is a tool request not an execution?
2. Why validate locally when strict mode is enabled?
3. Why is schema validation not authorization?
4. Why should providers not own the canonical schema?
5. How will this architecture help when adding MCP?

