
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from agent.generation_attempt_journal import (
    AttemptConflict,
    AttemptState,
    GenerationAttemptJournal,
)
from agent.provider_correlation import (
    ProviderCorrelation,
    ProviderCorrelationStore,
)
from agent.durable_output_diagnostics import (
    DiagnosticConflict,
    DurableOutputDiagnosticStore,
)
from agent.output_diagnostics import (
    DiagnosticKind,
    OutputDiagnostic,
    ReceiptState,
)
from agent.output_failure_policy import OutputAction
from agent.output_trace_audit import (
    TraceStatus,
    audit_output_trace,
)
from agent.diagnostic_retention import (
    RetentionCandidate,
    RetentionReason,
    plan_diagnostic_retention,
)


NOW = datetime(
    2026, 12, 1, tzinfo=timezone.utc
)


class OperationHarness:
    """Exercise real persistence components together.

    No live provider calls. Provider response metadata
    is simulated at the receipt boundary.
    """

    def __init__(self, root, operation_id=None):
        self.root = root
        self.operation_id = (
            operation_id or uuid4().hex
        )

        self.journal = GenerationAttemptJournal(
            root / "attempts",
            self.operation_id,
        )

        self.correlation = ProviderCorrelationStore(
            root / "correlations",
            self.operation_id,
        )

        self.diagnostics = DurableOutputDiagnosticStore(
            root / "diagnostics",
            self.operation_id,
        )

    def prepare(self):
        self.correlation.prepare(
            ProviderCorrelation(
                operation_id=self.operation_id,
                client_request_id="client_49",
            )
        )

        self.journal.record_submission_intent()

    def receive(self, response_id="resp_49"):
        self.journal.record_response(
            response_id,
            "completed",
        )

        self.correlation.record_response(
            response_id
        )

    def publish_diagnostic(
        self,
        receipt_state=ReceiptState.RECEIVED,
        response_id="resp_49",
    ):
        event = OutputDiagnostic(
            operation_id=self.operation_id,
            kind=DiagnosticKind.POLICY_DECIDED,
            receipt_state=receipt_state,
            response_id=response_id,
            action=OutputAction.QUARANTINE,
        )

        self.diagnostics.write(event)
        return event

    def audit(self):
        return audit_output_trace(
            operation_id=self.operation_id,
            diagnostic=self.diagnostics.load(),
            attempt=self.journal.load(),
            correlation=self.correlation.load(),
        )

    def retention(self, finalized=True):
        candidate = RetentionCandidate(
            operation_id=self.operation_id,
            created_at=NOW - timedelta(days=30),
            diagnostic=self.diagnostics.load(),
            attempt=self.journal.load(),
            correlation=self.correlation.load(),
            finalized=finalized,
        )

        return plan_diagnostic_retention(
            [candidate],
            now=NOW,
            minimum_age=timedelta(days=14),
        ).decisions[0]


def test_completed_operation_survives_reopen(
    tmp_path,
):
    original = OperationHarness(tmp_path)

    original.prepare()
    original.receive()

    expected = original.publish_diagnostic()

    # Reopen from disk using fresh objects.
    reopened = OperationHarness(
        tmp_path,
        original.operation_id,
    )

    assert reopened.journal.load().state == (
        AttemptState.RESPONSE_RECEIVED
    )

    assert reopened.diagnostics.load() == expected

    audit = reopened.audit()

    assert audit.status == TraceStatus.CONSISTENT
    assert audit.response_id == "resp_49"
    assert audit.client_request_id == "client_49"

    decision = reopened.retention()

    assert decision.eligible
    assert decision.reason == (
        RetentionReason.ELIGIBLE
    )

    # Planning must not delete evidence.
    assert reopened.diagnostics.path.exists()


def test_intent_only_remains_unresolved(
    tmp_path,
):
    original = OperationHarness(tmp_path)

    original.prepare()

    original.publish_diagnostic(
        receipt_state=ReceiptState.INTENT_ONLY,
        response_id=None,
    )

    reopened = OperationHarness(
        tmp_path,
        original.operation_id,
    )

    assert reopened.audit().status == (
        TraceStatus.CONSISTENT
    )

    assert reopened.journal.load().state == (
        AttemptState.SUBMISSION_INTENT
    )

    assert reopened.retention().reason == (
        RetentionReason.UNRESOLVED
    )

    # A second sequential submission-intent write
    # must not silently replace the first.
    with pytest.raises(AttemptConflict):
        reopened.journal.record_submission_intent()


def test_missing_diagnostic_is_not_success(
    tmp_path,
):
    operation = OperationHarness(tmp_path)

    operation.prepare()
    operation.receive()

    # Simulate interruption before diagnostics
    # are published.
    assert operation.diagnostics.load() is None

    assert operation.audit().status == (
        TraceStatus.INCOMPLETE
    )

    assert not operation.retention().eligible

    operation.publish_diagnostic()

    assert operation.audit().status == (
        TraceStatus.CONSISTENT
    )


def test_conflicting_diagnostic_preserves_trace(
    tmp_path,
):
    operation = OperationHarness(tmp_path)

    operation.prepare()
    operation.receive()

    accepted = operation.publish_diagnostic()

    conflicting = replace(
        accepted,
        response_id="resp_conflict",
    )

    with pytest.raises(DiagnosticConflict):
        operation.diagnostics.write(conflicting)

    assert operation.diagnostics.load() == accepted

    assert operation.audit().status == (
        TraceStatus.CONSISTENT
    )

    # An identical write remains idempotent.
    operation.diagnostics.write(accepted)

    assert operation.diagnostics.load() == accepted


def test_cross_record_mismatch_blocks_retention(
    tmp_path,
):
    operation = OperationHarness(tmp_path)

    operation.prepare()
    operation.receive("resp_actual")

    operation.publish_diagnostic(
        response_id="resp_wrong"
    )

    assert operation.audit().status == (
        TraceStatus.CONFLICT
    )

    decision = operation.retention()

    assert not decision.eligible
    assert decision.reason == (
        RetentionReason.INCONSISTENT
    )

    # Consistency checking does not repair,
    # overwrite, or delete authoritative records.
    assert operation.journal.load().response_id == (
        "resp_actual"
    )

    assert operation.diagnostics.load().response_id == (
        "resp_wrong"
    )


def test_consistent_but_unfinalized_is_protected(
    tmp_path,
):
    operation = OperationHarness(tmp_path)

    operation.prepare()
    operation.receive()
    operation.publish_diagnostic()

    assert operation.audit().status == (
        TraceStatus.CONSISTENT
    )

    decision = operation.retention(
        finalized=False
    )

    assert not decision.eligible
    assert decision.reason == (
        RetentionReason.NOT_FINALIZED
    )
