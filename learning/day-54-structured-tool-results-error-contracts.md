
# Day 54 — Structured Tool Results & Error Contracts

## Objective

Establish a provider-neutral result contract
with strict output validation, canonical errors
and application-owned recovery decisions.

## Official resources

- https://developers.openai.com/api/docs/guides/function-calling
- https://platform.claude.com/docs/en/agents-and-tools/tool-use/handle-tool-calls
- https://modelcontextprotocol.io/specification/2026-07-28/server/tools
- https://docs.python.org/3/library/json.html

## Repository changes

Created:
- agent/tool_results.py
- tests/test_tool_results.py

Modified:
- agent/tool_recovery.py
- agent/tool_execution.py
- agent/context.py

## Architecture

Handler result or exception
    -> Result validation and normalization
    -> Canonical error catalog
    -> ToolOutcome
    -> Context preparation
    -> Evidence validation
    -> Durable correlated result

## Design decisions

- Preserve existing successful evidence fields.
- Centralize error messages and recovery policies.
- Normalize known legacy handler errors.
- Sanitize unknown legacy error messages.
- Reject unrecognized structured handler codes.
- Separate handler-owned and runtime-owned errors.
- Reject conflicting success metadata.
- Require strict JSON-compatible values.
- Limit result nesting to 64 levels.
- Keep result validation outside the dispatch
  exception-handling boundary.
- Preserve existing checkpoint format.

## Invariants

1. Every normalized failure has an error code,
   safe message and recovery decision.
2. Handlers cannot override recovery policy.
3. Recognized permission failures stop execution.
4. Invalid result data is not classified as
   invalid invocation arguments.
5. Nonstandard JSON numeric values are rejected.
6. Arbitrary failure messages are not published.
7. Successful evidence retains its existing shape.
8. Correlation identities remain unchanged.

## Verification

Baseline commit:
Baseline regression count:
Day 54 focused tests:
Combined focused tests:
Full regression results:
Legacy error compatibility:
Permission stop behavior:
Minimum context compatibility:
Corrections made:

## Remaining limitations

- No per-tool output schemas.
- No comprehensive secret scanning.
- No prompt-injection detection.
- Legacy string mapping is transitional.
- Unknown string errors use a generic classification.
- Existing handlers can still return raw errors
  when called outside the recovery boundary.
- No migration of historical checkpoint outputs.
- No durable stop-policy persistence.
- No concurrent tool execution.

## Reflection

1. Why is successful execution different from
   producing a valid result?
2. Why must the runtime own recovery decisions?
3. Why sanitize failure text before publication?
4. Why distinguish invalid input from invalid output?
5. How will a canonical result contract simplify
   MCP integration?


