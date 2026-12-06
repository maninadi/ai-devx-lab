
# Day 52 — Provider-Neutral Tool Invocations
# & Result Correlation

## Objective

Separate provider-specific invocation and
result formats from the core tool execution
and durable recovery infrastructure.

## Official resources

- https://developers.openai.com/api/docs/guides/function-calling
- https://platform.claude.com/docs/en/agents-and-tools/tool-use/handle-tool-calls
- https://docs.python.org/3/library/dataclasses.html
- https://docs.python.org/3/library/json.html

## Repository changes

Created:
- agent/tool_invocations.py
- tests/test_tool_invocations.py

Modified:
- agent/checkpoint.py
- agent/loop.py

## Architecture

Provider response
    -> Invocation adapter
    -> ToolInvocation
    -> Existing execution infrastructure
    -> ToolResult
    -> Durable checkpoint journal
    -> Result adapter
    -> Provider request

## Design decisions

- Reuse the existing invocation representation.
- Preserve raw argument strings.
- Normalize provider metadata before execution.
- Reject duplicate call IDs.
- Preserve call identity across retries.
- Bind prepared outputs to invocation identity.
- Preserve the version-1 checkpoint format.
- Keep the journal authoritative for results.
- Use OpenAI for executable integration.
- Test Anthropic conversion offline.

## Identity distinctions

Run ID:
Model response ID:
Provider output item ID:
Tool call ID:
Execution attempt:

## Invariants

1. Invocation identities are nonempty strings.
2. Call IDs are unique within a batch.
3. Provider item IDs are not substituted for call IDs.
4. Malformed arguments cannot reach handlers.
5. A result cannot complete a different in-flight call.
6. Completed outputs retain their original identities.
7. Incomplete batches cannot finish.
8. Recovery preserves completed outputs.
9. Model-facing outputs derive from durable results.

## Verification

Baseline commit:
Baseline regression results:
Day 52 focused tests:
Combined focused tests:
Full regression results:
Checkpoint compatibility:
Corrections made:

## Remaining limitations

- Sequential execution only.
- No globally scoped cross-provider identity.
- No durable contract-version binding.
- No exactly-once execution guarantee.
- Anthropic adapter tested offline only.
- No general Anthropic message-history integration.
- No streaming invocation reconstruction.
- Full JSON parsing hardening remains separate.
- Error outcome metadata is not independently persisted.

## Reflection

1. Why must call_id differ from an item ID?
2. Why preserve raw argument strings?
3. Why should recovery retain original identities?
4. Why is correlation not idempotency?
5. What changes when execution becomes concurrent?


