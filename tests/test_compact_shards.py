"""CompactResponse.shards: present for a sharded index, absent otherwise."""

from __future__ import annotations

import pytest
from pytest_httpx import HTTPXMock

from graphann import Client


@pytest.mark.parametrize(
    ("body", "want"),
    [
        (
            {"index_id": "i_1", "status": "compacting", "shards": ["i_1#1", "i_1#2"]},
            ["i_1#1", "i_1#2"],
        ),
        ({"index_id": "i_1", "status": "compacting"}, None),
    ],
    ids=["sharded", "single-shard"],
)
def test_compact_index_shards(
    httpx_mock: HTTPXMock, body: dict, want: list[str] | None
) -> None:
    httpx_mock.add_response(
        url="http://graphann.test/v1/tenants/t_unit/indexes/i_1/compact",
        method="POST",
        json=body,
    )
    with Client(base_url="http://graphann.test") as c:
        got = c.compact_index("t_unit", "i_1")
    assert got.get("shards") == want
