"""Request encoding and response decoding of the v0.13.0 server fields."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from graphann import AsyncClient, Client
from graphann import models as M

SEARCH_PATH = "/v1/tenants/t1/indexes/i1/search"

CONTEXT = {
    "token_count_source": "local_tokenizer",
    "budget": 2000,
    "tokens_used": 7,
    "candidates": 10,
    "dropped_duplicates": 1,
    "dropped_over_budget": 2,
}

FULL_RESPONSE: dict[str, Any] = {
    "results": [
        {
            "id": "d1",
            "text": "Alpha beta. Gamma delta.",
            "score": 0.61,
            "tokens": 7,
            "cite": [{"text": "Gamma delta.", "start": 12, "end": 24}],
        }
    ],
    "total": 1,
    "answerable": True,
    "min_score_applied": True,
    "recency_applied": True,
    "context": CONTEXT,
}


class Capture:
    def __init__(self, body: dict[str, Any]) -> None:
        self.body = body
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(200, json=self.body)

    def last_body(self) -> dict[str, Any]:
        body: dict[str, Any] = json.loads(self.requests[-1].content)
        return body


def _client(cap: Capture) -> Client:
    return Client(
        base_url="http://test.invalid",
        api_key="k",
        tenant_id="t1",
        max_retries=0,
        transport=httpx.MockTransport(cap),
    )


def test_search_omits_new_fields_when_unset() -> None:
    cap = Capture({"results": [], "total": 0})
    with _client(cap) as c:
        c.search_full("t1", "i1", query="q")
    assert set(cap.last_body()) == {"query", "k"}


def test_search_sends_new_fields() -> None:
    cap = Capture(FULL_RESPONSE)
    with _client(cap) as c:
        c.search_full(
            "t1",
            "i1",
            query="q",
            context_budget=M.ContextBudget(tokens=2000),
            min_score=0.0,
            min_score_on="rerank_score",
            recency={"field": "at", "half_life": "24h", "weight": 0.5},
        )
    body = cap.last_body()
    assert body["context_budget"] == {"tokens": 2000}
    assert body["min_score"] == 0.0
    assert body["min_score_on"] == "rerank_score"
    assert body["recency"] == {"field": "at", "half_life": "24h", "weight": 0.5}


def test_search_response_decodes_new_fields() -> None:
    cap = Capture(FULL_RESPONSE)
    with _client(cap) as c:
        resp = c.search_full("t1", "i1", query="q")
    assert resp.answerable is True
    assert resp.min_score_applied is True
    assert resp.recency_applied is True
    assert resp.context is not None
    assert resp.context.tokens_used == 7
    assert resp.context.dropped_over_budget == 2
    assert resp.context.token_count_source == "local_tokenizer"
    hit = resp.results[0]
    assert hit.tokens == 7
    assert hit.cite is not None
    assert (hit.cite[0].text, hit.cite[0].start, hit.cite[0].end) == (
        "Gamma delta.",
        12,
        24,
    )


def test_search_response_new_fields_default_to_none() -> None:
    cap = Capture({"results": [{"id": "a", "score": 0.9}], "total": 1})
    with _client(cap) as c:
        resp = c.search_full("t1", "i1", query="q")
    assert resp.answerable is None
    assert resp.min_score_applied is None
    assert resp.recency_applied is None
    assert resp.context is None
    assert resp.results[0].tokens is None
    assert resp.results[0].cite is None


def test_search_request_validates_new_fields() -> None:
    with pytest.raises(ValidationError):
        M.ContextBudget(tokens=0)
    with pytest.raises(ValidationError):
        M.ContextBudget(tokens=32769)
    with pytest.raises(ValidationError):
        M.SearchRequest(min_score=0.5, min_score_on="cosine")  # type: ignore[arg-type]


async def test_async_search_sends_and_decodes_new_fields() -> None:
    cap = Capture(FULL_RESPONSE)
    async with AsyncClient(
        base_url="http://test.invalid",
        max_retries=0,
        transport=httpx.MockTransport(cap),
    ) as c:
        resp = await c.search_full(
            "t1",
            "i1",
            query="q",
            context_budget={"tokens": 500},
            min_score=0.3,
            min_score_on="score",
        )
    body = cap.last_body()
    assert body["context_budget"] == {"tokens": 500}
    assert body["min_score"] == pytest.approx(0.3)
    assert body["min_score_on"] == "score"
    assert "recency" not in body
    assert resp.context is not None
    assert resp.context.budget == 2000


def test_batch_search_carries_new_request_and_result_fields() -> None:
    cap = Capture(
        {
            "responses": [
                {
                    "results": [],
                    "total": 0,
                    "answerable": False,
                    "min_score_applied": True,
                    "context": CONTEXT,
                }
            ]
        }
    )
    with _client(cap) as c:
        resp = c.batch_search(
            "t1",
            "i1",
            [M.SearchRequest(query="q", min_score=0.4, min_score_on="score")],
        )
    assert cap.last_body()["queries"] == [
        {"query": "q", "min_score": 0.4, "min_score_on": "score"}
    ]
    assert resp.responses is not None
    item = resp.responses[0]
    assert item.answerable is False
    assert item.min_score_applied is True
    assert item.context is not None
    assert item.context.dropped_over_budget == 2


def test_index_requests_omit_external_service_fields_when_unset() -> None:
    assert M.CreateIndexRequest(name="n").model_dump(exclude_none=True) == {"name": "n"}
    assert M.UpdateIndexRequest().model_dump(exclude_none=True) == {}


def test_create_index_request_encodes_external_services() -> None:
    wire = M.CreateIndexRequest(
        name="n",
        reranker_url="https://rr.internal/v1/rerank",
        reranker_model="bge",
        reranker_api_key_env="RR_KEY",
        chunker_url="https://ch.internal/split",
        chunker_api_key_env="CH_KEY",
        chunker_timeout_ms=5000,
        chunker_max_chunks=500,
    ).model_dump(exclude_none=True)
    assert wire == {
        "name": "n",
        "reranker_url": "https://rr.internal/v1/rerank",
        "reranker_model": "bge",
        "reranker_api_key_env": "RR_KEY",
        "chunker_url": "https://ch.internal/split",
        "chunker_api_key_env": "CH_KEY",
        "chunker_timeout_ms": 5000,
        "chunker_max_chunks": 500,
    }


def test_update_index_request_sends_empty_and_zero_values() -> None:
    wire = M.UpdateIndexRequest(
        chunker_url="", reranker_url="", chunker_timeout_ms=0
    ).model_dump(exclude_none=True)
    assert wire == {"chunker_url": "", "reranker_url": "", "chunker_timeout_ms": 0}


def test_chunker_limits_are_enforced() -> None:
    with pytest.raises(ValidationError):
        M.CreateIndexRequest(name="n", chunker_timeout_ms=120001)
    with pytest.raises(ValidationError):
        M.UpdateIndexRequest(chunker_max_chunks=100001)


def test_index_decodes_external_service_fields() -> None:
    ix = M.Index.model_validate(
        {
            "id": "i",
            "reranker_url": "https://rr/v1/rerank",
            "reranker_model": "bge",
            "reranker_api_key_env": "RR_KEY",
            "chunker_url": "https://ch/split",
            "chunker_api_key_env": "CH_KEY",
            "chunker_timeout_ms": 5000,
            "chunker_max_chunks": 500,
        }
    )
    assert ix.reranker_url == "https://rr/v1/rerank"
    assert ix.reranker_model == "bge"
    assert ix.chunker_timeout_ms == 5000
    assert ix.chunker_max_chunks == 500
    assert M.Index(id="i").chunker_url is None


def test_external_chunker_wire_types() -> None:
    req = M.ExternalChunkerRequest(text="hello", chunk_size=0, chunk_overlap=0)
    assert req.model_dump(exclude_none=True) == {
        "text": "hello",
        "chunk_size": 0,
        "chunk_overlap": 0,
    }
    resp = M.ExternalChunkerResponse.model_validate(
        {"chunks": [{"text": "a", "start": 0, "end": 1}, {"text": "b"}]}
    )
    assert len(resp.chunks) == 2
    assert resp.chunks[1].start is None


STALE = {
    "removed": ["/data/x.part"],
    "freed_bytes": 42,
    "failed": 1,
    "protected": 2,
    "error": "boom",
}


def test_cleanup_orphans_stale_files_param_and_decode() -> None:
    cap = Capture(
        {
            "removed": [],
            "freed_bytes": 0,
            "min_age": "1h0m0s",
            "dry_run": True,
            "stale_files": STALE,
        }
    )
    with _client(cap) as c:
        resp = c.cleanup_orphans(dry_run=True, stale_files=False)
        assert dict(cap.requests[-1].url.params) == {
            "dry_run": "true",
            "stale_files": "false",
        }
        c.cleanup_orphans()
        assert dict(cap.requests[-1].url.params) == {}
    assert resp.stale_files is not None
    assert resp.stale_files.removed == ["/data/x.part"]
    assert (
        resp.stale_files.freed_bytes,
        resp.stale_files.failed,
        resp.stale_files.protected,
    ) == (42, 1, 2)
    assert resp.stale_files.error == "boom"


def test_cleanup_orphans_reembed_spills_decode() -> None:
    cap = Capture(
        {
            "removed": [],
            "freed_bytes": 7,
            "min_age": "1h0m0s",
            "dry_run": False,
            "reembed_spills": ["/data/.reembed-resume/t/i"],
        }
    )
    with _client(cap) as c:
        resp = c.cleanup_orphans()
    assert resp.reembed_spills == ["/data/.reembed-resume/t/i"]
    cap = Capture({"removed": [], "freed_bytes": 0})
    with _client(cap) as c:
        assert c.cleanup_orphans().reembed_spills == []


async def test_async_cleanup_orphans_stale_files_param() -> None:
    cap = Capture({"removed": [], "freed_bytes": 0})
    async with AsyncClient(
        base_url="http://test.invalid",
        max_retries=0,
        transport=httpx.MockTransport(cap),
    ) as c:
        resp = await c.cleanup_orphans(stale_files=True)
    assert dict(cap.requests[0].url.params) == {"stale_files": "true"}
    assert resp.stale_files is None


def test_metadata_filter_operator_objects_are_sent_unchanged() -> None:
    operators: dict[str, Any] = {
        "at": {"$gte": "2026-11-03T00:00:00Z"},
        "severity": {"$in": [3, 4]},
        "team": "core",
    }
    cap = Capture({"results": [], "total": 0})
    with _client(cap) as c:
        c.search_full(
            "t1", "i1", query="q", filter=M.SearchFilter(metadata_filter=operators)
        )
    assert cap.last_body()["filter"] == {"metadata_filter": operators}


def test_create_and_update_index_send_reranker_and_chunker_fields() -> None:
    cap = Capture({"id": "i1"})
    with _client(cap) as c:
        c.create_index("t1", "n")
        assert cap.last_body() == {"name": "n"}
        c.create_index(
            "t1",
            "n",
            chunker_url="https://ch.internal/split",
            chunker_api_key_env="CH_KEY",
            chunker_timeout_ms=5000,
            chunker_max_chunks=500,
            reranker_url="https://rr.internal/v1/rerank",
            reranker_model="bge",
            reranker_api_key_env="RR_KEY",
        )
        assert cap.last_body() == {
            "name": "n",
            "chunker_url": "https://ch.internal/split",
            "chunker_api_key_env": "CH_KEY",
            "chunker_timeout_ms": 5000,
            "chunker_max_chunks": 500,
            "reranker_url": "https://rr.internal/v1/rerank",
            "reranker_model": "bge",
            "reranker_api_key_env": "RR_KEY",
        }
        c.update_index(
            "t1", "i1", chunker_url="", reranker_url="", chunker_timeout_ms=0
        )
        assert cap.last_body() == {
            "chunker_url": "",
            "reranker_url": "",
            "chunker_timeout_ms": 0,
        }


async def test_async_create_and_update_index_send_chunker_fields() -> None:
    cap = Capture({"id": "i1"})
    async with AsyncClient(
        base_url="http://test.invalid",
        max_retries=0,
        transport=httpx.MockTransport(cap),
    ) as c:
        await c.create_index("t1", "n", chunker_url="https://ch.internal/split")
        assert cap.last_body() == {
            "name": "n",
            "chunker_url": "https://ch.internal/split",
        }
        await c.update_index("t1", "i1", chunker_max_chunks=0)
        assert cap.last_body() == {"chunker_max_chunks": 0}


@pytest.mark.parametrize(
    "kwargs",
    [
        {"min_score": 0.3, "min_score_on": "score"},
        {"min_score": 0.0, "min_score_on": "rerank_score"},
        {"context_budget": {"tokens": 1}},
        {"context_budget": {"tokens": 32768}},
    ],
)
def test_search_request_accepts_valid_options(kwargs: dict[str, Any]) -> None:
    M.SearchRequest(query="q", **kwargs)


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"min_score_on": "score"}, "min_score_on requires min_score"),
        ({"min_score": 0.3}, "requires min_score_on"),
        ({"min_score": float("nan"), "min_score_on": "score"}, "finite"),
        ({"min_score": float("inf"), "min_score_on": "score"}, "finite"),
        ({"context_budget": {"tokens": 0}}, "greater than or equal to 1"),
        ({"context_budget": {"tokens": 32769}}, "less than or equal to 32768"),
    ],
)
def test_search_request_rejects_invalid_options(
    kwargs: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        M.SearchRequest(query="q", **kwargs)


def test_invalid_option_is_not_sent_by_search_or_batch() -> None:
    cap = Capture({"results": [], "total": 0, "responses": []})
    with _client(cap) as c:
        with pytest.raises(ValidationError):
            c.search_full("t1", "i1", query="q", min_score_on="score")
        with pytest.raises(ValidationError):
            c.batch_search(
                "t1", "i1", [{"query": "ok"}, {"query": "q", "min_score": 0.1}]
            )
    assert cap.requests == []


NULL_RESULTS_PATH = "/v1/orgs/o1/users/u1/search"


@pytest.mark.parametrize(
    "kwargs",
    [{"query": "q"}, {"vector": [0.1, 0.2]}, {"related_to": "doc-1"}],
)
def test_search_decodes_null_results_as_empty(kwargs: dict[str, Any]) -> None:
    # Servers before the GRAPH-392 fix send "results": null when nothing matches.
    cap = Capture({"results": None, "total": 0})
    with _client(cap) as c:
        resp = c.search_full("t1", "i1", **kwargs)
        assert c.search("t1", "i1", **kwargs) == []
    assert resp.results == []
    assert resp.total == 0


def test_multi_search_decodes_null_results_as_empty() -> None:
    cap = Capture(
        {"results": None, "total": 0, "query": "q", "org_id": "o1", "user_id": "u1"}
    )
    with _client(cap) as c:
        resp = c.multi_search("o1", "u1", query="q")
    assert cap.requests[0].url.path == NULL_RESULTS_PATH
    assert resp.results == []
    assert resp.org_id == "o1"
