# SPDX-License-Identifier: Apache-2.0

"""
Ansible MCP Server - Job Management Tools
"""

from typing import Any

from ..client import (
    AnsibleClient,
    get_ansible_client,
    handle_pagination,
)
from ..exceptions import AnsibleAPIError
from ..server import read_tool, write_tool
from ..utils import to_json
from ._helpers import created_range_params


@read_tool
def list_jobs(
    status: str | None = None,
    limit: int = 20,
    offset: int = 0,
    order_by: str = "-created",
    created_after: str | None = None,
    created_before: str | None = None,
) -> str:
    """List AWX regular playbook jobs, optionally filtered by status.

    Newest first by default (order_by="-created") — without an explicit
    ordering AWX returns jobs oldest-first, which is rarely what "recent
    jobs" means.

    Use this for single playbook executions launched from job templates.
    For multi-step orchestration runs, use list_workflow_jobs instead.
    For AWX maintenance runs, use list_system_jobs instead.

    Returns a JSON envelope {count, returned, offset, results}. count is the
    server-side total; if offset + returned < count, call again with
    offset=offset+returned to page through.

    Args:
        status: Filter by job status
            (pending, waiting, running, successful, failed, canceled)
        limit: Maximum number of results to return
        offset: Number of results to skip
        order_by: Sort field; prefix with "-" for descending
            (e.g. -created, created, -finished, id, status)
        created_after: Exclusive lower bound on creation time (ISO 8601 with timezone).
        created_before: Exclusive upper bound on creation time (ISO 8601 with timezone).
    """
    created_range = created_range_params(created_after, created_before)
    with get_ansible_client() as client:
        params: dict[str, Any] = {
            "limit": limit,
            "offset": offset,
            "order_by": order_by,
            **created_range,
        }
        if status is not None:
            params["status"] = status

        jobs = handle_pagination(client, "/api/v2/jobs/", params, with_meta=True)
        return to_json(jobs)


@read_tool
def get_job(job_id: int) -> str:
    """Get details for a single AWX playbook execution job.

    Use this after launch_job or relaunch_job to track state, timings, and
    related resources.
    For workflow run details, use get_workflow_job instead.
    For system maintenance run details, use get_system_job instead.

    Args:
        job_id: ID of the job (from list_jobs, launch_job, or relaunch_job response)
    """
    with get_ansible_client() as client:
        job = client.request("GET", f"/api/v2/jobs/{job_id}/")
        return to_json(job)


@write_tool(destructive=True)
def cancel_job(job_id: int) -> str:
    """Cancel a running AWX regular playbook job.

    WARNING: This stops an in-flight execution and may leave target systems
    partially changed.
    Use get_job to confirm the terminal status after cancellation.
    For workflow-run cancellation, use cancel_workflow_job instead.

    Args:
        job_id: ID of the job (from list_jobs or launch_job response)
    """
    with get_ansible_client() as client:
        response = client.request("POST", f"/api/v2/jobs/{job_id}/cancel/")
        return to_json(response)


@write_tool(destructive=True)
def relaunch_job(job_id: int) -> str:
    """Relaunch a completed or failed AWX regular playbook job.

    Use this to rerun one playbook execution with the same template context.
    Returns a new job object with a new job_id for tracking via get_job.
    For multi-step workflow reruns, use relaunch_workflow_job instead.

    Args:
        job_id: ID of the job to relaunch (from list_jobs or get_job)
    """
    with get_ansible_client() as client:
        response = client.request("POST", f"/api/v2/jobs/{job_id}/relaunch/")
        return to_json(response)


@read_tool
def get_job_events(
    job_id: int, limit: int = 20, offset: int = 0, failed_only: bool = False
) -> str:
    """Get event stream records for a specific AWX regular job.

    Use this for task-level execution history when status alone is not enough.
    Pair with get_job_stdout for readable logs and get_job_host_summaries for
    per-host rollups.

    Returns a JSON envelope {count, returned, offset, results}. count is the
    server-side total; if offset + returned < count, call again with
    offset=offset+returned to page through.

    Args:
        job_id: ID of the job (from list_jobs or launch_job response)
        limit: Maximum number of results to return
        offset: Number of results to skip
        failed_only: Apply AWX's failed event filter before pagination. The
            response count and offset then refer to failed events.
    """
    with get_ansible_client() as client:
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if failed_only:
            params["failed"] = "true"
        events = handle_pagination(
            client, f"/api/v2/jobs/{job_id}/job_events/", params, with_meta=True
        )
        return to_json(events)


@read_tool
def get_job_stdout(
    job_id: int, format: str = "txt", tail_lines: int | None = None
) -> str:
    """Get stdout logs for a specific AWX regular playbook job.

    Use this to read rendered execution output after launch_job, relaunch_job,
    or get_job.
    Returns stdout content in the requested format for troubleshooting or reporting.
    For structured event-level detail, use get_job_events.

    Args:
        job_id: ID of the job (from list_jobs or launch_job response)
        format: Output format (txt, html, json, ansi, txt_download, ansi_download)
        tail_lines: Request only the last N lines from AWX (positive, txt or
            json only). Defaults to the full response.
    """
    valid_formats = ["txt", "html", "json", "ansi", "txt_download", "ansi_download"]
    if format not in valid_formats:
        raise ValueError(f"Invalid format. Must be one of: {', '.join(valid_formats)}")
    if tail_lines is not None and (tail_lines < 1 or format not in ("txt", "json")):
        raise ValueError("tail_lines must be positive and requires txt or json format.")

    with get_ansible_client() as client:
        endpoint = f"/api/v2/jobs/{job_id}/stdout/"
        if tail_lines is not None:
            data = _read_stdout_tail(client, job_id, tail_lines)
            if format == "json":
                return to_json(data)
            return to_json({"status": "success", "stdout": data["content"]})
        if format != "json":
            text = client.request_text("GET", endpoint, params={"format": format})
            return to_json({"status": "success", "stdout": text})
        return to_json(client.request("GET", endpoint, params={"format": "json"}))


def _read_stdout_tail(
    client: AnsibleClient, job_id: int, tail_lines: int
) -> dict[str, Any]:
    data = client.request(
        "GET",
        f"/api/v2/jobs/{job_id}/stdout/",
        params={"format": "json", "start_line": -tail_lines},
    )
    if not isinstance(data, dict) or not isinstance(data.get("content"), str):
        raise AnsibleAPIError("AWX returned an invalid job stdout response.")
    return data


@read_tool
def get_job_failure_summary(job_id: int) -> str:
    """Summarize a regular AWX job's status and bounded failure evidence.

    Returns up to ten failed events in execution order and up to 100 lines
    of stdout. Output includes event IDs, tasks, and hosts so the caller
    can check the evidence. Failed event counts refer to the AWX filter
    across the job, and unavailable data is marked explicitly.

    Args:
        job_id: AWX regular playbook job ID.
    """
    unavailable: list[str] = []
    page: dict[str, Any] = {}
    stdout = None
    with get_ansible_client() as client:
        job = client.request("GET", f"/api/v2/jobs/{job_id}/")
        try:
            page = handle_pagination(
                client,
                f"/api/v2/jobs/{job_id}/job_events/",
                {"failed": "true", "limit": 10, "order_by": "counter"},
                with_meta=True,
            )
            if page.get("partial"):
                unavailable.append("remaining_failed_events")
        except AnsibleAPIError:
            unavailable.append("failed_events")
        try:
            stdout = _read_stdout_tail(client, job_id, 100)["content"]
        except AnsibleAPIError:
            unavailable.append("stdout")

    failed_events = [
        {
            "event_id": event.get("id"),
            "event": event.get("event"),
            "task": event.get("task"),
            "host": event.get("host_name"),
        }
        for event in page.get("results", [])
    ]
    count = page.get("count")
    return to_json(
        {
            "job_id": job_id,
            "status": job.get("status"),
            "failed_event_count": count,
            "failed_events": failed_events,
            "failed_events_truncated": count > len(failed_events)
            if count is not None
            else None,
            "stdout_tail": stdout[-8192:] if stdout is not None else None,
            "stdout_tail_truncated": len(stdout) > 8192 if stdout is not None else None,
            "unavailable": unavailable,
        }
    )


@read_tool
def get_job_host_summaries(job_id: int, limit: int = 20, offset: int = 0) -> str:
    """Get AWX per-host result summaries for a regular playbook job.

    Use this to quickly identify which hosts succeeded, changed, or failed in one run.
    Pair with get_job_events for task-level detail and get_job_stdout for full logs.

    Returns a JSON envelope {count, returned, offset, results}. count is the
    server-side total; if offset + returned < count, call again with
    offset=offset+returned to page through.

    Args:
        job_id: ID of the job (from list_jobs or launch_job response)
        limit: Maximum number of results to return
        offset: Number of results to skip
    """
    with get_ansible_client() as client:
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        summaries = handle_pagination(
            client,
            f"/api/v2/jobs/{job_id}/job_host_summaries/",
            params,
            with_meta=True,
        )
        return to_json(summaries)
