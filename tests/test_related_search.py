"""Related search / walk fields and the node admin token option."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from graphann import AsyncClient, Client
from graphann import models as M

SEARCH_PATH = "/v1/tenants/t1/indexes/i1/search"

WALK_RESPONSE: dict[str, Any] = {
    "results": [
        {
            "id": "doc-c",
            "score": 0.42,
            "path": [{"id": "doc-b", "score": 0.7}, {"id": "doc-c", "score": 0.6}],
            "support": 3,
            "direct_score": 0.11,
        }
    ],
    "total": 1,
    "exhaustive": True,
    "shards_probed": 2,
}


class Capture:
    def __init__(self, body: dict[str, Any]) -> None:
        self.body = body
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(200, json=self.body)


def _client(cap: Capture, **kwargs: Any) -> Client:
    return Client(
        base_url="http://test.invalid",
        api_key="k",
        tenant_id="t1",
        max_retries=0,
        transport=httpx.MockTransport(cap),
        **kwargs,
    )


def test_search_sends_related_walk_fields() -> None:
    cap = Capture(WALK_RESPONSE)
    with _client(cap) as c:
        c.search(
            "t1",
            "i1",
            related_to="doc-a",
            hops=2,
            fanout=5,
            novel_only=True,
            diversity=0.3,
            k=5,
        )
    req = cap.requests[0]
    assert req.method == "POST"
    assert req.url.path == SEARCH_PATH
    body = json.loads(req.content)
    assert body == {
        "related_to": "doc-a",
        "hops": 2,
        "fanout": 5,
        "novel_only": True,
        "diversity": 0.3,
        "k": 5,
    }
    assert "query" not in body
    assert "vector" not in body


def test_search_without_any_source_still_raises() -> None:
    with _client(Capture({})) as c, pytest.raises(ValueError, match="related_to"):
        c.search("t1", "i1")


def test_search_full_parses_walk_response() -> None:
    cap = Capture(WALK_RESPONSE)
    with _client(cap) as c:
        resp = c.search_full("t1", "i1", related_to="doc-a", hops=2)
    assert resp.exhaustive is True
    assert resp.shards_probed == 2
    hit = resp.results[0]
    assert hit.support == 3
    assert hit.direct_score == pytest.approx(0.11)
    assert hit.path is not None
    assert [(h.id, h.score) for h in hit.path] == [("doc-b", 0.7), ("doc-c", 0.6)]


def test_plain_search_leaves_walk_fields_unset() -> None:
    cap = Capture({"results": [{"id": "a", "score": 0.9}], "total": 1})
    with _client(cap) as c:
        resp = c.search_full("t1", "i1", query="q")
    hit = resp.results[0]
    assert hit.path is None
    assert hit.support is None
    assert hit.direct_score is None
    assert resp.exhaustive is None
    assert resp.shards_probed is None
    assert set(json.loads(cap.requests[0].content)) == {"query", "k"}


@pytest.mark.parametrize(
    "bad",
    [{"hops": 4}, {"hops": 0}, {"fanout": 51}, {"fanout": 0}, {"diversity": 1.5}],
)
def test_search_request_rejects_out_of_range(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        M.SearchRequest(related_to="d", **bad)


def test_batch_search_carries_per_query_related_and_grouping() -> None:
    cap = Capture(
        {
            "responses": [
                {"results": [], "total": 0, "exhaustive": False},
                {"error": "boom"},
            ]
        }
    )
    with _client(cap) as c:
        resp = c.batch_search(
            "t1",
            "i1",
            [
                {"related_to": "doc-a", "hops": 3},
                {"query": "q", "group_by": "document", "max_per_doc": 2},
            ],
        )
    body = json.loads(cap.requests[0].content)
    assert body["queries"][0] == {"related_to": "doc-a", "hops": 3}
    assert body["queries"][1]["group_by"] == "document"
    assert body["queries"][1]["max_per_doc"] == 2
    assert resp.responses is not None
    assert resp.responses[0].exhaustive is False


async def test_async_search_sends_related_fields_and_admin_token() -> None:
    cap = Capture(WALK_RESPONSE)
    async with AsyncClient(
        base_url="http://test.invalid",
        admin_token="a" * 24,
        max_retries=0,
        transport=httpx.MockTransport(cap),
    ) as c:
        resp = await c.search_full("t1", "i1", related_to="doc-a", hops=3, fanout=2)
    req = cap.requests[0]
    assert req.headers["X-GraphANN-Admin-Token"] == "a" * 24
    assert json.loads(req.content) == {
        "related_to": "doc-a",
        "hops": 3,
        "fanout": 2,
        "k": 10,
    }
    assert resp.exhaustive is True


def test_admin_token_header_sent_only_when_configured() -> None:
    cap = Capture({"status": "ok"})
    with _client(cap, admin_token="t" * 24) as c:
        c.health()
    with _client(cap) as c:
        c.health()
    assert cap.requests[0].headers["X-GraphANN-Admin-Token"] == "t" * 24
    assert "X-GraphANN-Admin-Token" not in cap.requests[1].headers
