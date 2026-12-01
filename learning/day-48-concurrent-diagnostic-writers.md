
# Day 48 — Concurrent Diagnostic Writers
# & Atomic Ownership

## Objective

Protect immutable diagnostic records against
concurrent conflicting publication.

## Official reading

- https://docs.python.org/3/library/os.html
- https://man7.org/linux/man-pages/man2/link.2.html
- https://man7.org/linux/man-pages/man2/fsync.2.html
- https://docs.python.org/3/library/threading.html
- https://docs.python.org/3/library/tempfile.html

## Repository changes

Modified:
- agent/durable_output_diagnostics.py
- tests/test_diagnostic_hardening.py

Created:
- tests/test_concurrent_diagnostic_writers.py

## Design decision

Replace overwrite-based atomic publication
with first-publisher-wins hard-link publication.

The successful link operation establishes
ownership of the destination record.

## Invariants

1. Published diagnostic records are immutable.
2. Conflicting writers cannot both succeed.
3. Identical writers are idempotent.
4. Corrupted records are never overwritten.
5. File content is synchronized before publication.
6. Directory synchronization follows publication.
7. Diagnostic writes cannot authorize provider retries.

## Failure model

- Before publication: no committed diagnostic.
- After publication but before directory sync:
  visibility is possible; durability is uncertain.
- Existing identical record: synchronize and succeed.
- Existing conflicting record: reject.
- Unsupported filesystem: fail without unsafe fallback.

## Verification

Baseline tests:
Expected failing concurrency test:
New focused tests:
Combined diagnostic tests:
Full regression:
Failures and corrections:

## Remaining limitations

- Trusted local filesystem assumption
- No separate-process test yet
- No concurrent retention deletion
- No orphaned temporary file recovery
- No authoritative provider submission ownership

## Reflection

1. Why is atomic replacement insufficient?
2. Where is the ownership decision made?
3. Why is the GIL insufficient?
4. Why does an identical retry sync the directory?
5. Does diagnostic ownership imply execution ownership?


