
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier
from uuid import uuid4

import pytest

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
import agent.durable_output_diagnostics as durable


def make_event():
    return OutputDiagnostic(
        operation_id=uuid4().hex,
        kind=DiagnosticKind.POLICY_DECIDED,
        receipt_state=ReceiptState.RECEIVED,
        response_id="resp_48",
        action=OutputAction.QUARANTINE,
    )


def race_writers(root, events, monkeypatch):
    root.mkdir(parents=True, exist_ok=True)

    barrier = Barrier(len(events), timeout=5)

    original_load = DurableOutputDiagnosticStore.load

    def synchronized_load(self):
        result = original_load(self)

        # Force all writers to observe the empty
        # destination before any writer proceeds.
        if result is None:
            barrier.wait()

        return result

    def worker(event):
        store = DurableOutputDiagnosticStore(
            root,
            event.operation_id,
        )

        try:
            store.write(event)
            return "success", event
        except DiagnosticConflict:
            return "conflict", event

    with monkeypatch.context() as patch:
        patch.setattr(
            DurableOutputDiagnosticStore,
            "load",
            synchronized_load,
        )

        with ThreadPoolExecutor(
            max_workers=len(events)
        ) as executor:
            results = list(
                executor.map(worker, events)
            )

    return results


def test_conflicting_concurrent_writers(
    tmp_path, monkeypatch
):
    first = make_event()

    second = replace(
        first,
        action=OutputAction.STOP_REFUSAL,
    )

    results = race_writers(
        tmp_path,
        [first, second],
        monkeypatch,
    )

    winners = [
        event
        for status, event in results
        if status == "success"
    ]

    conflicts = [
        event
        for status, event in results
        if status == "conflict"
    ]

    assert len(winners) == 1
    assert len(conflicts) == 1

    store = DurableOutputDiagnosticStore(
        tmp_path,
        first.operation_id,
    )

    assert store.load() == winners[0]
    assert not list(
        tmp_path.glob(".diagnostic-*")
    )


def test_identical_concurrent_writers(
    tmp_path, monkeypatch
):
    event = make_event()

    results = race_writers(
        tmp_path,
        [event, event],
        monkeypatch,
    )

    assert all(
        status == "success"
        for status, _ in results
    )

    store = DurableOutputDiagnosticStore(
        tmp_path,
        event.operation_id,
    )

    assert store.load() == event
    assert len(list(tmp_path.glob("*.json"))) == 1
    assert not list(
        tmp_path.glob(".diagnostic-*")
    )


def test_multiple_conflicting_writers(
    tmp_path, monkeypatch
):
    event = make_event()

    events = [
        replace(
            event,
            response_id=f"resp_48_{i}",
        )
        for i in range(8)
    ]

    results = race_writers(
        tmp_path,
        events,
        monkeypatch,
    )

    winners = [
        event
        for status, event in results
        if status == "success"
    ]

    assert len(winners) == 1

    assert sum(
        status == "conflict"
        for status, _ in results
    ) == 7

    store = DurableOutputDiagnosticStore(
        tmp_path,
        event.operation_id,
    )

    assert store.load() == winners[0]
    assert not list(
        tmp_path.glob(".diagnostic-*")
    )


def test_different_operations_do_not_conflict(
    tmp_path, monkeypatch
):
    first = make_event()
    second = make_event()

    results = race_writers(
        tmp_path,
        [first, second],
        monkeypatch,
    )

    assert all(
        status == "success"
        for status, _ in results
    )

    assert len(list(tmp_path.glob("*.json"))) == 2


def test_corrupt_race_winner_is_preserved(
    tmp_path, monkeypatch
):
    event = make_event()

    store = DurableOutputDiagnosticStore(
        tmp_path,
        event.operation_id,
    )

    def publish_corrupt_winner(src, dst):
        dst.write_bytes(b"corrupt")
        raise FileExistsError("simulated race")

    monkeypatch.setattr(
        durable.os,
        "link",
        publish_corrupt_winner,
    )

    with pytest.raises(DiagnosticConflict):
        store.write(event)

    assert store.path.read_bytes() == b"corrupt"

    assert not list(
        tmp_path.glob(".diagnostic-*")
    )


def test_identical_retry_resyncs_directory(
    tmp_path, monkeypatch
):
    event = make_event()

    store = DurableOutputDiagnosticStore(
        tmp_path,
        event.operation_id,
    )

    original_sync = durable._sync_directory

    def fail_sync(path):
        raise OSError("simulated sync failure")

    with monkeypatch.context() as patch:
        patch.setattr(
            durable,
            "_sync_directory",
            fail_sync,
        )

        with pytest.raises(OSError):
            store.write(event)

    assert store.load() == event

    sync_calls = []

    def track_sync(path):
        sync_calls.append(path)
        original_sync(path)

    monkeypatch.setattr(
        durable,
        "_sync_directory",
        track_sync,
    )

    store.write(event)

    assert sync_calls == [tmp_path]
    assert store.load() == event
