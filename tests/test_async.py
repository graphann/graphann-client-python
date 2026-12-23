"""Asynchronous AsyncClient tests using ``respx``."""

from __future__ import annotations

import asyncio

import httpx
import pytest
import respx

from graphann import AsyncClient
from graphann.errors import (
    AuthenticationError,
    ConflictError,
    NotFoundError,
    RateLimitError,
)

URL = "http://test.invalid"


def make_client(**kwargs: object) -> AsyncClient:
    return AsyncClient(
        base_url=URL,
        api_key="key",
        tenant_id="t_unit",
        max_retries=0,
        **kwargs,  # type: ignore[arg-type]
    )


@pytest.mark.asyncio
async def test_health() -> None:
    with respx.mock(assert_all_called=True) as mock:
        mock.get(f"{URL}/health").mock(
            return_value=httpx.Response(200, json={"status": "healthy"})
        )
        async with make_client() as c:
            h = await c.health()
    assert h.status == "healthy"


@pytest.mark.asyncio
async def test_search_round_trip() -> None:
    payload = {
        "results": [{"id": "c1", "score": 0.5}, {"id": "c2", "score": 0.4}],
        "total": 2,
    }
    with respx.mock() as mock:
        route = mock.post(f"{URL}/v1/tenants/t_unit/indexes/i_1/search").mock(
            return_value=httpx.Response(200, json=payload)
        )
        async with make_client() as c:
            results = await c.search("t_unit", "i_1", query="hello")
    assert [r.id for r in results] == ["c1", "c2"]
    body = route.calls.last.request.content
    import json

    assert json.loads(body) == {"query": "hello", "k": 10}


@pytest.mark.asyncio
async def test_async_pagination() -> None:
    """``list_documents`` returns an async iterator that follows cursors."""
    page1 = {
        "documents": [
            {"id": "a", "text": "alpha"},
            {"id": "b", "text": "beta"},
        ],
        "next_cursor": "tok-1",
    }
    page2 = {"documents": [{"id": "c", "text": "gamma"}]}

    with respx.mock() as mock:
        route = mock.get(f"{URL}/v1/tenants/t_unit/indexes/i_1/documents").mock(
            side_effect=[
                httpx.Response(200, json=page1),
                httpx.Response(200, json=page2),
            ]
        )
        async with make_client() as c:
            collected: list[str] = []
            async for page in c.list_documents("t_unit", "i_1", page_size=2):
                collected.extend(d.id for d in page.items)
    assert collected == ["a", "b", "c"]
    assert route.call_count == 2


@pytest.mark.asyncio
async def test_async_singleflight() -> None:
    """Concurrent identical search calls collapse to one upstream request.

    A real upstream takes non-zero time. We simulate that with a
    side-effect that blocks on an event, ensuring all three coroutines
    arrive at the singleflight gate before any of them finish.
    """
    gate = asyncio.Event()
    upstream_calls = 0

    async def respond(_request: httpx.Request) -> httpx.Response:
        nonlocal upstream_calls
        upstream_calls += 1
        await gate.wait()
        return httpx.Response(200, json={"results": [], "total": 0})

    with respx.mock() as mock:
        mock.post(f"{URL}/v1/tenants/t_unit/indexes/i_1/search").mock(
            side_effect=respond
        )

        async with make_client() as c:
            tasks = [
                asyncio.create_task(c.search("t_unit", "i_1", query="hello"))
                for _ in range(3)
            ]
            # Yield control so all three tasks run their request setup
            # and reach the singleflight gate.
            await asyncio.sleep(0.05)
            gate.set()
            results = await asyncio.gather(*tasks)

    assert all(r == [] for r in results)
    # Singleflight collapses concurrent identical calls into one.
    assert upstream_calls == 1


@pytest.mark.asyncio
async def test_async_error_mapping() -> None:
    with respx.mock() as mock:
        mock.get(f"{URL}/v1/tenants/t_unknown").mock(
            return_value=httpx.Response(
                404,
                json={"error": {"code": "not_found", "message": "Tenant not found"}},
            )
        )
        async with make_client() as c:
            with pytest.raises(NotFoundError) as exc_info:
                await c.get_tenant("t_unknown")
    assert exc_info.value.status_code == 404
    assert exc_info.value.code == "not_found"


@pytest.mark.asyncio
async def test_async_rate_limit_carries_retry_after() -> None:
    with respx.mock() as mock:
        mock.get(f"{URL}/v1/tenants").mock(
            return_value=httpx.Response(
                429,
                headers={"Retry-After": "3"},
                json={"error": {"code": "rate_limited", "message": "slow"}},
            )
        )
        async with make_client() as c:
            with pytest.raises(RateLimitError) as exc_info:
                await c.list_tenants()
    assert exc_info.value.retry_after == 3.0


@pytest.mark.asyncio
async def test_async_auth_error() -> None:
    with respx.mock() as mock:
        mock.get(f"{URL}/v1/tenants").mock(
            return_value=httpx.Response(
                401, json={"error": {"code": "unauthorized", "message": "bad key"}}
            )
        )
        async with make_client() as c:
            with pytest.raises(AuthenticationError):
                await c.list_tenants()


@pytest.mark.asyncio
async def test_async_get_chunk_returns_typed_model() -> None:
    payload = {
        "chunk_id": 42,
        "text": "the quick brown fox",
        "document_id": 7,
        "chunk_index": 2,
        "start": 64,
        "end": 84,
    }
    with respx.mock() as mock:
        mock.get(f"{URL}/v1/tenants/t_unit/indexes/i_1/chunks/42").mock(
            return_value=httpx.Response(200, json=payload)
        )
        async with make_client() as c:
            chunk = await c.get_chunk("t_unit", "i_1", 42)
    assert chunk.chunk_id == 42
    assert chunk.text == "the quick brown fox"
    assert chunk.document_id == 7


@pytest.mark.asyncio
async def test_async_get_chunk_accepts_ingest_uuid() -> None:
    chunk_uuid = "0190f5fe-7c1a-7c3e-9a55-3f1d2b4c5d6e"
    with respx.mock() as mock:
        mock.get(f"{URL}/v1/tenants/t_unit/indexes/i_1/chunks/{chunk_uuid}").mock(
            return_value=httpx.Response(200, json={"chunk_id": 42, "text": "fox"})
        )
        async with make_client() as c:
            chunk = await c.get_chunk("t_unit", "i_1", chunk_uuid)
    assert chunk.chunk_id == 42


@pytest.mark.asyncio
async def test_async_delete_chunk_sends_uuid_without_body() -> None:
    chunk_uuid = "0190f5fe-7c1a-7c3e-9a55-3f1d2b4c5d6e"
    with respx.mock() as mock:
        route = mock.delete(
            f"{URL}/v1/tenants/t_unit/indexes/i_1/chunks/{chunk_uuid}"
        ).mock(return_value=httpx.Response(200, json={"deleted": 1, "index_id": "i_1"}))
        async with make_client() as c:
            resp = await c.delete_chunk("t_unit", "i_1", chunk_uuid)
    assert resp.deleted == 1
    sent = route.calls.last.request
    assert sent.content == b""
    # The server reads ContentLength: chunked encoding gives -1, not 0.
    assert "transfer-encoding" not in sent.headers
    assert sent.headers.get("content-length", "0") == "0"


@pytest.mark.asyncio
async def test_async_delete_chunks_is_refused_without_a_request() -> None:
    with respx.mock(assert_all_called=False) as mock:
        route = mock.delete(url__regex=r".*")
        async with make_client() as c:
            with pytest.warns(DeprecationWarning, match="delete_chunk"), pytest.raises(
                ConflictError
            ):
                await c.delete_chunks("t_unit", "i_1", [4, 5])
    assert not route.called


@pytest.mark.asyncio
async def test_async_update_llm_settings_uses_patch() -> None:
    import json

    payload = {
        "provider": "anthropic",
        "model": "claude-opus-4",
        "api_key": "***wxyz",
        "temperature": 0.1,
        "max_tokens": 2048,
    }
    with respx.mock() as mock:
        route = mock.patch(f"{URL}/v1/orgs/org_1/llm-settings").mock(
            return_value=httpx.Response(200, json=payload)
        )
        async with make_client() as c:
            merged = await c.update_llm_settings(
                "org_1", {"provider": "anthropic", "model": "claude-opus-4"}
            )
    assert merged.provider == "anthropic"
    assert merged.model == "claude-opus-4"
    body = json.loads(route.calls.last.request.content)
    assert body == {"provider": "anthropic", "model": "claude-opus-4"}


@pytest.mark.asyncio
async def test_async_get_llm_settings_uses_canonical_path() -> None:
    payload = {"provider": "openai", "model": "gpt-4", "api_key": "***abcd"}
    with respx.mock() as mock:
        mock.get(f"{URL}/v1/orgs/org_1/llm-settings").mock(
            return_value=httpx.Response(200, json=payload)
        )
        async with make_client() as c:
            s = await c.get_llm_settings("org_1")
    assert s.provider == "openai"
    assert s.api_key == "***abcd"


@pytest.mark.asyncio
async def test_async_delete_llm_settings_uses_canonical_path() -> None:
    with respx.mock() as mock:
        mock.delete(f"{URL}/v1/orgs/org_1/llm-settings").mock(
            return_value=httpx.Response(200, json={"provider": "ollama"})
        )
        async with make_client() as c:
            resp = await c.delete_llm_settings("org_1")
    assert resp == {"provider": "ollama"}


@pytest.mark.asyncio
async def test_async_upsert_resource_create() -> None:
    payload = {
        "resource_id": "doc-1",
        "chunks_added": 3,
        "chunks_tombstoned": 0,
        "operation": "create",
    }
    with respx.mock() as mock:
        route = mock.put(f"{URL}/v1/tenants/t_unit/indexes/i_1/resources/doc-1").mock(
            return_value=httpx.Response(200, json=payload)
        )
        async with make_client() as c:
            resp = await c.upsert_resource(
                "t_unit", "i_1", "doc-1", "hello world", metadata={"src": "test"}
            )
    assert resp.resource_id == "doc-1"
    assert resp.chunks_added == 3
    assert resp.chunks_tombstoned == 0
    assert resp.operation == "create"
    import json

    body = json.loads(route.calls.last.request.content)
    assert body == {"text": "hello world", "metadata": {"src": "test"}}


@pytest.mark.asyncio
async def test_async_upsert_resource_update() -> None:
    payload = {
        "resource_id": "doc-1",
        "chunks_added": 2,
        "chunks_tombstoned": 3,
        "operation": "update",
    }
    with respx.mock() as mock:
        mock.put(f"{URL}/v1/tenants/t_unit/indexes/i_1/resources/doc-1").mock(
            return_value=httpx.Response(200, json=payload)
        )
        async with make_client() as c:
            resp = await c.upsert_resource("t_unit", "i_1", "doc-1", "updated text")
    assert resp.operation == "update"
    assert resp.chunks_tombstoned == 3


@pytest.mark.asyncio
async def test_async_create_index_round_trip() -> None:
    with respx.mock() as mock:
        mock.post(f"{URL}/v1/tenants/t_unit/indexes").mock(
            return_value=httpx.Response(
                201,
                json={
                    "id": "i_1",
                    "tenant_id": "t_unit",
                    "name": "demo",
                    "status": "empty",
                    "num_docs": 0,
                    "num_chunks": 0,
                    "dimension": 0,
                    "created_at": "2026-04-25T00:00:00Z",
                    "updated_at": "2026-04-25T00:00:00Z",
                },
            )
        )
        async with make_client() as c:
            idx = await c.create_index("t_unit", "demo")
    assert idx.id == "i_1"
    assert idx.status == "empty"


@pytest.mark.asyncio
async def test_async_add_documents_vectors_and_bulk_flags() -> None:
    import json

    with respx.mock() as mock:
        route = mock.post(f"{URL}/v1/tenants/t_unit/indexes/i_1/documents").mock(
            return_value=httpx.Response(
                201,
                json={
                    "added": 1,
                    "index_id": "i_1",
                    "chunk_ids": ["c-0"],
                    "external_ids": ["minted-1"],
                },
            )
        )
        async with make_client() as c:
            resp = await c.add_documents(
                "t_unit",
                "i_1",
                [{"text": "alpha", "vector": [0.1, 0.2]}],
                defer_save=True,
                bulk=True,
            )
    assert resp.added == 1
    assert resp.external_ids == ["minted-1"]
    body = json.loads(route.calls.last.request.content)
    assert body["documents"][0]["vector"] == [0.1, 0.2]
    assert body["defer_save"] is True
    assert body["bulk"] is True


@pytest.mark.asyncio
async def test_async_flush_index_sends_json_content_type() -> None:
    with respx.mock() as mock:
        route = mock.post(f"{URL}/v1/tenants/t_unit/indexes/i_1/flush").mock(
            return_value=httpx.Response(200, json={"flushed": True})
        )
        async with make_client() as c:
            resp = await c.flush_index("t_unit", "i_1")
    assert resp.flushed is True
    sent = route.calls.last.request
    assert sent.headers["Content-Type"] == "application/json"
    assert sent.content == b"{}"


@pytest.mark.asyncio
async def test_async_rebuild_graph_round_trip() -> None:
    with respx.mock() as mock:
        mock.post(f"{URL}/v1/tenants/t_unit/indexes/i_1/rebuild-graph").mock(
            return_value=httpx.Response(
                200, json={"rebuilt": True, "chunks": 100, "wall_ms": 5}
            )
        )
        async with make_client() as c:
            resp = await c.rebuild_graph("t_unit", "i_1")
    assert resp.rebuilt is True
    assert resp.chunks == 100
    assert resp.wall_ms == 5


@pytest.mark.asyncio
async def test_async_search_full_sharded_fields_and_ef_search() -> None:
    import json

    payload = {
        "results": [{"id": "c1", "score": 0.7}],
        "total": 1,
        "partial": False,
        "shards_total": 2,
        "shards_ok": 2,
        "rerank_applied": False,
    }
    with respx.mock() as mock:
        route = mock.post(f"{URL}/v1/tenants/t_unit/indexes/i_1/search").mock(
            return_value=httpx.Response(200, json=payload)
        )
        async with make_client() as c:
            resp = await c.search_full("t_unit", "i_1", query="hello", ef_search=128)
    assert resp.partial is False
    assert resp.shards_total == 2
    assert resp.shards_ok == 2
    assert resp.degraded_shards is None  # present only when non-empty
    assert resp.rerank_applied is False
    body = json.loads(route.calls.last.request.content)
    assert body == {"query": "hello", "k": 10, "ef_search": 128}


@pytest.mark.asyncio
async def test_async_cleanup_orphans_passes_min_age_and_dry_run() -> None:
    with respx.mock() as mock:
        route = mock.post(f"{URL}/v1/admin/cleanup-orphans").mock(
            return_value=httpx.Response(
                200,
                json={
                    "removed": [
                        "/data/tenants/t/indexes/i.pre-reembed.20260101T000000Z"
                    ],
                    "freed_bytes": 0,
                    "min_age": "24h0m0s",
                    "dry_run": True,
                },
            )
        )
        async with make_client() as c:
            resp = await c.cleanup_orphans(min_age="24h", dry_run=True)
    assert resp.dry_run is True
    assert resp.min_age == "24h0m0s"
    assert len(resp.removed) == 1

    sent = route.calls[0].request
    assert sent.url.params.get("min_age") == "24h"
    assert sent.url.params.get("dry_run") == "true"


@pytest.mark.asyncio
async def test_async_create_api_key_sends_user_id_name_parses_plaintext() -> None:
    import json

    with respx.mock() as mock:
        route = mock.post(f"{URL}/v1/tenants/t_unit/api-keys").mock(
            return_value=httpx.Response(
                201,
                json={
                    "id": "k_1",
                    "name": "ci-key",
                    "user_id": "u_1",
                    "plaintext": "sk_live_secret_once",
                    "created_at": "2026-06-17T00:00:00Z",
                },
            )
        )
        async with make_client() as c:
            key = await c.create_api_key("t_unit", name="ci-key", user_id="u_1")
    assert key.id == "k_1"
    assert key.name == "ci-key"
    assert key.plaintext == "sk_live_secret_once"
    body = json.loads(route.calls.last.request.content)
    assert body == {"user_id": "u_1", "name": "ci-key"}


@pytest.mark.asyncio
async def test_async_create_api_key_requires_user_id() -> None:
    with respx.mock() as mock:
        async with make_client() as c:
            with pytest.raises(TypeError, match="user_id"):
                await c.create_api_key("t_unit", name="tenant-key")  # type: ignore[call-arg]
        assert not mock.calls


@pytest.mark.asyncio
async def test_async_list_api_keys_parses_api_keys_wrapper() -> None:
    with respx.mock() as mock:
        mock.get(f"{URL}/v1/tenants/t_unit/api-keys").mock(
            return_value=httpx.Response(
                200,
                json={
                    "api_keys": [
                        {
                            "id": "k_1",
                            "user_id": "u_1",
                            "name": "ci-key",
                            "created_at": "2026-06-17T00:00:00Z",
                            "last_used_at": "2026-06-17T01:00:00Z",
                        }
                    ]
                },
            )
        )
        async with make_client() as c:
            listing = await c.list_api_keys("t_unit")
    assert len(listing.api_keys) == 1
    item = listing.api_keys[0]
    assert item.id == "k_1"
    assert item.name == "ci-key"
    assert item.plaintext is None
