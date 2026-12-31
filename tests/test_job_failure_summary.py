# SPDX-License-Identifier: Apache-2.0

import json

import pytest
import responses

from awx_mcp.exceptions import AnsibleAPIError
from awx_mcp.tools import jobs
from tests.conftest import TOOL_ERRORS

_JOB = "https://test.example.com/api/v2/jobs/42/"


@pytest.mark.parametrize("count", [1, 11])
@responses.activate
def test_failure_summary_returns_bounded_awx_evidence(count):
    responses.get(_JOB, json={"id": 42, "status": "failed"})
    responses.get(
        _JOB + "job_events/",
        match=[
            responses.matchers.query_param_matcher(
                {"failed": "true", "page_size": 10, "order_by": "counter"}
            )
        ],
        json={
            "count": count,
            "next": None,
            "results": [
                {
                    "id": 7,
                    "event": "runner_on_failed",
                    "task": "Validate",
                    "host_name": "fixture",
                }
            ],
        },
    )
    responses.get(
        _JOB + "stdout/",
        match=[
            responses.matchers.query_param_matcher(
                {"format": "json", "start_line": -100}
            )
        ],
        json={"content": "x" * 9000},
    )
    summary = json.loads(jobs.get_job_failure_summary(42))
    assert summary == {
        "job_id": 42,
        "status": "failed",
        "failed_event_count": count,
        "failed_events": [
            {
                "event_id": 7,
                "event": "runner_on_failed",
                "task": "Validate",
                "host": "fixture",
            }
        ],
        "failed_events_truncated": count > 1,
        "stdout_tail": "x" * 8192,
        "stdout_tail_truncated": True,
        "unavailable": [],
    }
    assert len(responses.calls) == 3


@responses.activate
def test_failure_summary_keeps_status_when_evidence_is_unavailable():
    responses.get(_JOB, json={"id": 42, "status": "error"})
    responses.get(
        _JOB + "job_events/", status=403, json={"detail": "Permission denied"}
    )
    responses.get(_JOB + "stdout/", status=404, json={"detail": "Not found"})
    summary = json.loads(jobs.get_job_failure_summary(42))
    assert summary["status"] == "error"
    assert summary["failed_event_count"] is None
    assert summary["failed_events"] == []
    assert summary["stdout_tail"] is None
    assert summary["unavailable"] == ["failed_events", "stdout"]


@responses.activate
def test_failure_summary_labels_partial_event_pagination(monkeypatch):
    responses.get(_JOB, json={"id": 42, "status": "failed"})
    responses.get(_JOB + "stdout/", json={"content": "PLAY RECAP"})
    monkeypatch.setattr(
        jobs,
        "handle_pagination",
        lambda *args, **kwargs: {"results": [], "partial": True},
    )
    summary = json.loads(jobs.get_job_failure_summary(42))
    assert summary["unavailable"] == ["remaining_failed_events"]
    assert summary["stdout_tail"] == "PLAY RECAP"
    assert not summary["stdout_tail_truncated"]


@responses.activate
def test_failure_summary_stops_if_job_access_is_denied():
    responses.get(_JOB, status=403, json={"detail": "Permission denied"})
    with pytest.raises((AnsibleAPIError, *TOOL_ERRORS), match="Permission denied"):
        jobs.get_job_failure_summary(42)
    assert len(responses.calls) == 1
