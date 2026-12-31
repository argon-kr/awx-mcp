# SPDX-License-Identifier: Apache-2.0

"""Small resource operations shared by tool modules that own the client context."""

from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any

from ..client import AnsibleClient, handle_pagination
from ..utils import to_json


def created_range_params(
    created_after: str | None, created_before: str | None
) -> dict[str, str]:
    """Validate an exclusive, timezone-aware creation range for AWX."""
    bounds = {}
    for name, lookup, value in (
        ("created_after", "created__gt", created_after),
        ("created_before", "created__lt", created_before),
    ):
        if value is None:
            continue
        try:
            timestamp = datetime.fromisoformat(
                value[:-1] + "+00:00" if value.endswith("Z") else value
            )
        except ValueError as exc:
            raise ValueError(
                f"{name} must be an ISO 8601 timestamp with a timezone."
            ) from exc
        if timestamp.utcoffset() is None:
            raise ValueError(f"{name} must include a timezone.")
        bounds[lookup] = timestamp.astimezone(timezone.utc)
    start = bounds.get("created__gt")
    end = bounds.get("created__lt")
    if start is not None and end is not None and start >= end:
        raise ValueError("created_after must precede created_before.")
    return {lookup: timestamp.isoformat() for lookup, timestamp in bounds.items()}


def drop_none(**fields: Any) -> dict[str, Any]:
    """Omit absent optional fields while retaining explicit false/empty values."""
    return {key: value for key, value in fields.items() if value is not None}


def list_resource(
    client: AnsibleClient,
    endpoint: str,
    *,
    limit: int = 20,
    offset: int = 0,
    name: str | None = None,
    params: Mapping[str, Any] | None = None,
) -> str:
    """Serialize a paginated resource list with an optional partial-name filter."""
    query = dict(params or {})
    query.update(limit=limit, offset=offset)
    if name and name.strip():
        query["name__icontains"] = name.strip()
    return to_json(handle_pagination(client, endpoint, query, with_meta=True))


def get_resource(client: AnsibleClient, endpoint: str) -> str:
    """Serialize one resource without changing the API response fields."""
    return to_json(client.request("GET", endpoint))


def delete_resource(client: AnsibleClient, endpoint: str, *, message: str) -> str:
    """Delete a resource and return its tool-specific success message."""
    client.request("DELETE", endpoint)
    return to_json({"status": "success", "message": message})
