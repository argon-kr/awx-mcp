# SPDX-License-Identifier: Apache-2.0

import json
from urllib.parse import parse_qs, urlsplit

import pytest
import responses

from awx_mcp.tools.jobs import list_jobs
from awx_mcp.tools.workflow_jobs import list_workflow_jobs
from tests.conftest import TOOL_ERRORS


@pytest.mark.parametrize(
    "tool,path", [(list_jobs, "jobs"), (list_workflow_jobs, "workflow_jobs")]
)
@responses.activate
def test_job_created_range_is_applied_before_awx_pagination(tool, path):
    responses.get(
        f"https://test.example.com/api/v2/{path}/",
        json={"count": 1, "next": None, "results": [{"id": 42}]},
    )
    result = json.loads(
        tool(
            status="failed",
            created_after="2026-12-30T09:00:00+09:00",
            created_before="2026-12-31T00:00:00Z",
        )
    )
    query = parse_qs(urlsplit(responses.calls[0].request.url).query)
    assert query["status"] == ["failed"]
    assert query["created__gt"] == ["2026-12-30T00:00:00+00:00"]
    assert query["created__lt"] == ["2026-12-31T00:00:00+00:00"]
    assert result == {"count": 1, "returned": 1, "offset": 0, "results": [{"id": 42}]}


@responses.activate
def test_created_range_accepts_a_single_bound():
    responses.get(
        "https://test.example.com/api/v2/jobs/",
        json={"count": 0, "next": None, "results": []},
    )
    list_jobs(created_before="2026-12-31T00:00:00+00:00")
    query = parse_qs(urlsplit(responses.calls[0].request.url).query)
    assert query["created__lt"] == ["2026-12-31T00:00:00+00:00"]
    assert "created__gt" not in query


@pytest.mark.parametrize(
    "bounds,message",
    [
        ({"created_after": "yesterday"}, "ISO 8601"),
        ({"created_before": "2026-12-31T00:00:00"}, "timezone"),
        (
            {
                "created_after": "2026-12-31T09:00:00+09:00",
                "created_before": "2026-12-31T00:00:00Z",
            },
            "must precede",
        ),
    ],
)
@responses.activate
def test_invalid_created_range_is_rejected_before_http(bounds, message):
    with pytest.raises(TOOL_ERRORS, match=message):
        list_jobs(**bounds)
    assert not responses.calls
