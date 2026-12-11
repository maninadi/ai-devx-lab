
# Day 55 — Multiple Tool Calls
# & Execution Coordination

## Objective

Extract sequential batch coordination from
the agent loop and persist execution stop
decisions before result preparation.

## Official resources

- https://developers.openai.com/api/docs/guides/function-calling
- https://platform.claude.com/docs/en/agents-and-tools/tool-use/parallel-tool-use
- https://docs.python.org/3/library/concurrent.futures.html
- https://docs.python.org/3/library/os.html

## Repository changes

Created:
- agent/tool_batch.py
- tests/test_tool_batch.py

Modified:
- agent/checkpoint.py
- agent/loop.py
- agent/run_recovery.py
- tests/test_run_recovery.py

Optional cleanup:
- agent/tool_results.py

## Architecture

Model response
    -> Provider-neutral invocation batch
    -> Sequential batch coordinator
        -> Begin durable batch
        -> Start invocation
        -> Execute invocation
        -> Persist stop decision if required
        -> Prepare observation
        -> Complete correlated result
    -> Finish batch
    -> Finalization or next model request

## Design decisions

- Preserve sequential execution.
- Extract batch coordination from the loop.
- Reuse the single-invocation lifecycle.
- Preserve existing evidence ingestion.
- Persist initial stop state at batch creation.
- Make stop state sticky.
- Persist stop before result preparation.
- Block automatic recovery of incomplete
  stopped batches.
- Require finalization snapshots for
  completed stopped batches.
- Preserve original invocation ordering.
- Use an additive version-1 checkpoint field.

## Invariants

1. Every invocation retains its original ID.
2. Replan outcomes do not automatically
   stop the remaining batch.
3. A stop decision is never cleared by
   ordinary batch coordination.
4. Later handlers do not execute after stop.
5. A persistence failure aborts coordination.
6. Completed results remain durable.
7. Incomplete stopped batches cannot replay,
   even with explicit in-flight replay enabled.
8. Completed stopped batches cannot restore
   ordinary investigation mode.

## Verification

Baseline commit:
Baseline regression count:
Day 55 batch tests:
New run-recovery tests:
Full regression results:
Stop persistence verified:
Context failure injection verified:
Persistence failure injection verified:
Legacy checkpoint compatibility:
Corrections made:

## Remaining limitations

- Sequential execution only.
- No concurrent admission reservations.
- No dependency-aware scheduler.
- No hard cancellation of active handlers.
- No automatic completion of interrupted
  stopped batches.
- Legacy records cannot establish earlier
  unrecorded stop decisions.
- Explicit replay of unknown in-flight
  outcomes remains a separate risk.
- The legacy replay callback does not carry
  typed recovery decisions.
- Atomic replacement is not a complete
  power-loss durability guarantee.
- No multi-writer checkpoint coordination.

## Reflection

1. Why is read-only not concurrency-safe?
2. Why persist stop before preparing results?
3. Why retain original invocation ordering?
4. Why distinguish pending cancellation
   from active execution cancellation?
5. What shared state must be protected before
   enabling concurrent execution?


