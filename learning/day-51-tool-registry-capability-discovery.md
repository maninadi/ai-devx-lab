
# Day 51 — Tool Registry & Capability Discovery

## Objective

Associate canonical tool contracts with trusted
execution handlers and introduce selective,
consistent capability exposure.

## Official resources

- https://developers.openai.com/api/docs/guides/function-calling
- https://platform.claude.com/docs/en/agents-and-tools/tool-use/define-tools
- https://modelcontextprotocol.io/specification/latest/server/tools
- https://docs.python.org/3/library/stdtypes.html#mapping-types-dict
- https://docs.python.org/3/library/functools.html#functools.partial

## Repository changes

Created:
- agent/tool_registry.py
- agent/repository_tool_registry.py
- tests/test_tool_registry.py

Modified:
- agent/tool_contracts.py
- agent/loop.py

## Architecture

Canonical contracts + trusted handlers
    -> ToolRegistry
    -> Selected ToolView
        -> Provider definitions
        -> Validated runtime dispatch

## Design decisions

- Register capabilities explicitly.
- Reject duplicate tool names.
- Validate schemas at registration.
- Copy schemas to isolate mutations.
- Preserve deterministic registration order.
- Keep discovery separate from execution.
- Create stable selected views.
- Reject invocations outside the selected view.
- Preserve existing read-only recovery behavior.
- Retain compatibility with Day 50 functions.

## Invariants

1. Every registered tool has a contract and handler.
2. Duplicate registration cannot replace a handler.
3. Selected definitions and dispatch agree.
4. An empty selection never exposes all tools.
5. Invalid arguments cannot reach handlers.
6. New registrations do not expand existing views.
7. Existing repository restrictions remain active.

## Verification

Baseline commit:
Baseline regression count:
Day 51 focused tests:
Day 50 and Day 51 combined tests:
Original tool definitions unchanged:
Full regression results:
Corrections made:

## Remaining limitations

- Registry configuration is trusted.
- Read-only metadata is not a sandbox.
- No remote or untrusted schema ingestion.
- Provider schema compatibility not fully validated.
- No concurrent registration coordination.
- No contract revision pinning across restart.
- No per-resource authorization.
- Production loop still selects all five local tools.
- No MCP execution integration.

## Reflection

1. Why is registration different from exposure?
2. Why must dispatch use the selected view?
3. Why is an empty selection significant?
4. What problems do stable views prevent?
5. How should MCP tool-name collisions be handled?


