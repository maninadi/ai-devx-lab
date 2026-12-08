
# Day 53 — Tool Dispatch & Execution Lifecycle

## Objective

Extract a dedicated tool execution lifecycle
from the agent orchestration loop.

Reuse existing admission, validation, recovery,
correlation and persistence infrastructure.

## Official resources

- https://developers.openai.com/api/docs/guides/function-calling
- https://platform.claude.com/docs/en/agents-and-tools/tool-use/handle-tool-calls
- https://docs.python.org/3/library/json.html
- https://docs.python.org/3/library/exceptions.html
- https://docs.python.org/3/library/time.html#time.monotonic

## Repository changes

Created:
- agent/tool_execution.py
- tests/test_tool_execution.py

Modified:
- agent/tool_recovery.py
- agent/execution_budget.py
- agent/loop.py

## Architecture

ToolInvocation
    -> Durable start_call
    -> Execution lifecycle
        -> Cost and stop gates
        -> Bounded argument parsing
        -> Normalized fingerprint
        -> Execution budget admission
        -> Registry validation and dispatch
        -> Read-only recovery
        -> ToolOutcome
    -> Context and evidence preparation
    -> Correlated ToolResult
    -> Durable completion

## Design decisions

- Preserve existing provider adapters.
- Parse arguments once in the new lifecycle.
- Reuse parsed arguments for fingerprints.
- Preserve existing raw-argument callers.
- Count admitted malformed requests.
- Distinguish logical calls from attempts.
- Prevent dispatch after a stop decision.
- Preserve correlated blocked results.
- Keep journal ownership outside the executor.
- Preserve existing read-only retry policy.
- Do not introduce side-effecting tools.

## Execution outcome examples

Successful invocation:
Malformed arguments:
Schema violation:
Transient retry:
Permission failure:
Budget rejection:
Invocation skipped after stop:

## Invariants

1. Blocked invocations never dispatch.
2. Invalid JSON causes zero dispatch attempts.
3. An empty argument object remains valid.
4. Valid arguments are parsed once.
5. Equivalent valid requests retain their
   normalized fingerprint.
6. Retries do not consume another logical
   request admission.
7. Stop decisions prevent subsequent execution.
8. Every published result retains its call ID.
9. Existing checkpoint format remains unchanged.

## Verification

Baseline commit:
Baseline regression count:
Day 53 focused results:
Combined focused results:
Full regression results:
Single parsing verification:
Fingerprint compatibility:
Durable stop propagation:
Corrections made:

## Remaining limitations

- Sequential execution.
- No hard cancellation of active handlers.
- No separate retry-attempt budget.
- No deadline check before every retry.
- Duplicate JSON keys are not rejected.
- Full JSON hardening remains separate.
- Read-only metadata is not a sandbox.
- Context exhaustion can prevent publication.
- No comprehensive permission engine.
- No exactly-once execution guarantee.

## Reflection

1. Why separate execution from orchestration?
2. Why distinguish logical requests and attempts?
3. Why does stopping execution not mean
   discarding pending invocation identities?
4. Why is budget admission not authorization?
5. Why should unexpected execution and
   persistence failures remain distinguishable?


