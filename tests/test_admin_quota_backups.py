"""Tests for the quota / API-key-status / admin-backup operations and their
request and response fields."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
import respx
from pydantic import ValidationError as PydanticValidationError
from pytest_httpx import HTTPXMock

from graphann import AsyncClient, Client
from graphann import models as M
from graphann.errors import AuthorizationError, ServerError

URL = "http://test.invalid"

QUOTA = {"max_storage_gb": 5, "used_storage_gb": 1.25}
KEY_STATUS = {
    "tenants": [
        {"tenant_id": "t_a", "tenant_name": "Acme", "active_keys": 3, "locked": True}
    ],
    "strict_auth": True,
    "admin_token_configured": True,
    "metrics_public": False,
    "tenant_key_enforcement": True,
}
BACKUP_ROW = {
    "id": "t_a/i_1/20260101",
    "tenant_id": "t_a",
    "tenant_name": "Acme",
    "index_id": "i_1",
    "index_name": "docs",
    "created_at": "2026-01-01T00:00:00Z",
    "total_size": 1024,
    "num_chunks": 7,
}
BACKUP_LIST = {"backups": [BACKUP_ROW], "next_cursor": "cur2", "total": 3}
SCHEDULE = {
    "enabled": True,
    "schedule": "0 2 * * *",
    "keep": 5,
    "interval_seconds": 86400,
    "next_run": "2026-01-02T02:00:00Z",
    "last_run_ok": True,
    "runs_ok": 4,
    "runs_failed": 1,
}
SCHEDULE_DISABLED = {"enabled": False, "keep": 0, "runs_ok": 0, "runs_failed": 0}


def make_client(**kwargs: Any) -> Client:
    return Client(
        base_url=URL, api_key="key", tenant_id="t_unit", max_retries=0, **kwargs
    )


def make_async_client() -> AsyncClient:
    return AsyncClient(base_url=URL, api_key="key", tenant_id="t_unit", max_retries=0)


def last_body(httpx_mock: HTTPXMock) -> dict[str, Any]:
    req = httpx_mock.get_requests()[-1]
    body: dict[str, Any] = json.loads(req.content)
    return body


# --------------------------------------------------------------------------
# Tenant quota
# --------------------------------------------------------------------------


def test_get_tenant_quota(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=f"{URL}/v1/tenants/t_a/quota", method="GET", json=QUOTA)
    with make_client() as c:
        q = c.get_tenant_quota("t_a")
    assert q.max_storage_gb == 5
    assert q.used_storage_gb == 1.25


def test_update_tenant_quota_puts_body(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=f"{URL}/v1/tenants/t_a/quota", method="PUT", json=QUOTA)
    with make_client() as c:
        q = c.update_tenant_quota("t_a", 5)
    assert last_body(httpx_mock) == {"max_storage_gb": 5}
    assert q.max_storage_gb == 5


def test_update_tenant_quota_zero_removes_quota_and_is_sent(
    httpx_mock: HTTPXMock,
) -> None:
    httpx_mock.add_response(
        url=f"{URL}/v1/tenants/t_a/quota",
        method="PUT",
        json={"max_storage_gb": 0, "used_storage_gb": 0.0},
    )
    with make_client() as c:
        q = c.update_tenant_quota("t_a", 0)
    assert last_body(httpx_mock) == {"max_storage_gb": 0}
    assert q.max_storage_gb == 0


def test_update_tenant_quota_rejects_negative_before_http() -> None:
    with make_client() as c, pytest.raises(PydanticValidationError):
        c.update_tenant_quota("t_a", -1)


def test_update_tenant_quota_needs_node_admin(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url=f"{URL}/v1/tenants/t_a/quota",
        method="PUT",
        status_code=403,
        json={"error": {"code": "forbidden", "message": "node admin required"}},
    )
    with make_client() as c, pytest.raises(AuthorizationError) as ei:
        c.update_tenant_quota("t_a", 1)
    assert ei.value.code == "forbidden"


def test_quota_exceeded_ingest_507_maps_to_server_error(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url=f"{URL}/v1/tenants/t_a/indexes/i_1/documents",
        method="POST",
        status_code=507,
        json={"error": {"code": "insufficient_storage", "message": "quota"}},
    )
    with make_client() as c, pytest.raises(ServerError) as ei:
        c.add_documents("t_a", "i_1", [{"id": "d", "text": "x"}])
    assert ei.value.status_code == 507
    assert ei.value.code == M.ErrorCode.insufficient_storage.value


def test_update_tenant_quota_invalidates_cached_reads(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url=f"{URL}/v1/tenants/t_a/indexes", method="GET", json={"indexes": []}
    )
    httpx_mock.add_response(url=f"{URL}/v1/tenants/t_a/quota", method="PUT", json=QUOTA)
    with make_client(cache_ttl=60) as c:
        c.list_indexes("t_a")
        c.list_indexes("t_a")  # served from cache
        c.update_tenant_quota("t_a", 5)
        httpx_mock.add_response(
            url=f"{URL}/v1/tenants/t_a/indexes", method="GET", json={"indexes": []}
        )
        c.list_indexes("t_a")
    gets = [r for r in httpx_mock.get_requests() if r.method == "GET"]
    assert len(gets) == 2


# --------------------------------------------------------------------------
# API-key status
# --------------------------------------------------------------------------


def test_get_api_key_status(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url=f"{URL}/v1/admin/api-key-status", method="GET", json=KEY_STATUS
    )
    with make_client() as c:
        s = c.get_api_key_status()
    assert s.strict_auth is True
    assert s.admin_token_configured is True
    assert s.metrics_public is False
    assert s.tenant_key_enforcement is True
    assert s.tenants[0].tenant_id == "t_a"
    assert s.tenants[0].active_keys == 3
    assert s.tenants[0].locked is True


# --------------------------------------------------------------------------
# Admin backups
# --------------------------------------------------------------------------


def test_list_all_backups_without_filters_sends_no_query(
    httpx_mock: HTTPXMock,
) -> None:
    httpx_mock.add_response(
        url=f"{URL}/v1/admin/backups", method="GET", json=BACKUP_LIST
    )
    with make_client() as c:
        page = c.list_all_backups()
    req = httpx_mock.get_requests()[0]
    assert req.url.query == b""
    assert page.total == 3
    assert page.next_cursor == "cur2"
    assert page.backups[0].id == "t_a/i_1/20260101"
    assert page.backups[0].num_chunks == 7
    assert page.backups[0].total_size == 1024


def test_list_all_backups_sends_filters_and_cursor(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        method="GET",
        json={"backups": [], "next_cursor": "", "total": 0},
    )
    with make_client() as c:
        page = c.list_all_backups(
            tenant_id="t_a", index_id="i_1", limit=50, cursor="cur1"
        )
    params = dict(httpx_mock.get_requests()[0].url.params)
    assert params == {
        "tenant_id": "t_a",
        "index_id": "i_1",
        "limit": "50",
        "cursor": "cur1",
    }
    assert page.backups == []
    assert page.next_cursor == ""


def test_list_all_backups_forbidden(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url=f"{URL}/v1/admin/backups",
        method="GET",
        status_code=403,
        json={"error": {"code": "forbidden", "message": "admin only"}},
    )
    with make_client() as c, pytest.raises(AuthorizationError):
        c.list_all_backups()


def test_get_backup_status_enabled(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url=f"{URL}/v1/admin/backups/status", method="GET", json=SCHEDULE
    )
    with make_client() as c:
        s = c.get_backup_status()
    assert s.enabled is True
    assert s.schedule == "0 2 * * *"
    assert s.keep == 5
    assert s.interval_seconds == 86400
    assert s.last_run_ok is True
    assert s.runs_ok == 4
    assert s.runs_failed == 1
    assert s.last_run is None


def test_get_backup_status_disabled_zero_values(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url=f"{URL}/v1/admin/backups/status", method="GET", json=SCHEDULE_DISABLED
    )
    with make_client() as c:
        s = c.get_backup_status()
    assert s.enabled is False
    assert s.schedule is None
    assert (s.keep, s.runs_ok, s.runs_failed) == (0, 0, 0)


def test_restore_backup_sends_name_only_when_set(httpx_mock: HTTPXMock) -> None:
    for _ in range(2):
        httpx_mock.add_response(
            method="POST",
            json={"status": "restored", "index_id": "i_new", "num_chunks": 7},
        )
    with make_client() as c:
        c.restore_backup("t_a", "t_a/i_1/20260101", "i_new", name="Docs copy")
        c.restore_backup("t_a", "t_a/i_1/20260101", "i_new")
    first, second = (json.loads(r.content) for r in httpx_mock.get_requests())
    assert first == {"dest_index": "i_new", "name": "Docs copy"}
    assert second == {"dest_index": "i_new"}


def test_restore_backup_applies_later_deletes(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        method="POST",
        json={
            "status": "restored",
            "index_id": "i_new",
            "later_deletes": "applied",
            "warning": "w",
            "deleted_ids": 3,
        },
    )
    with make_client() as c:
        resp = c.restore_backup("t_a", "b1", "i_new", apply_later_deletes=True)
    assert last_body(httpx_mock) == {"dest_index": "i_new", "apply_later_deletes": True}
    assert resp.later_deletes is not None
    assert resp.later_deletes.value == "applied"
    assert (resp.warning, resp.deleted_ids) == ("w", 3)


# --------------------------------------------------------------------------
# New request fields
# --------------------------------------------------------------------------


def test_create_index_sends_chunker_overrides(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url=f"{URL}/v1/tenants/t_a/indexes",
        method="POST",
        json={"id": "i_1", "chunk_size": 256, "chunk_overlap": 32},
    )
    with make_client() as c:
        idx = c.create_index("t_a", "docs", chunk_size=256, chunk_overlap=32)
    assert last_body(httpx_mock) == {
        "name": "docs",
        "chunk_size": 256,
        "chunk_overlap": 32,
    }
    assert idx.chunk_size == 256
    assert idx.chunk_overlap == 32


def test_create_index_omits_chunker_by_default(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url=f"{URL}/v1/tenants/t_a/indexes", method="POST", json={"id": "i_1"}
    )
    with make_client() as c:
        c.create_index("t_a", "docs")
    assert last_body(httpx_mock) == {"name": "docs"}


def test_search_group_by_and_max_per_doc_sent(httpx_mock: HTTPXMock) -> None:
    for _ in range(2):
        httpx_mock.add_response(method="POST", json={"results": [], "total": 0})
    with make_client() as c:
        c.search("t_a", "i_1", query="q", group_by="document", max_per_doc=2)
        c.search_full("t_a", "i_1", query="q", group_by="document", max_per_doc=1)
    for req, n in zip(httpx_mock.get_requests(), (2, 1), strict=True):
        body = json.loads(req.content)
        assert body["group_by"] == "document"
        assert body["max_per_doc"] == n


def test_search_omits_grouping_by_default(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(method="POST", json={"results": [], "total": 0})
    with make_client() as c:
        c.search("t_a", "i_1", query="q")
    body = last_body(httpx_mock)
    assert "group_by" not in body
    assert "max_per_doc" not in body


def test_search_request_rejects_unknown_group_by() -> None:
    with pytest.raises(PydanticValidationError):
        M.SearchRequest(query="q", group_by="tenant")  # type: ignore[arg-type]


def test_create_api_key_sends_role(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url=f"{URL}/v1/tenants/t_a/api-keys",
        method="POST",
        json={"id": "k_1", "name": "boot", "user_id": "u_new", "plaintext": "s"},
        status_code=201,
    )
    with make_client() as c:
        c.create_api_key("t_a", name="boot", user_id="u_new", role="admin")
    assert last_body(httpx_mock) == {
        "user_id": "u_new",
        "name": "boot",
        "role": "admin",
    }


def test_create_api_key_request_rejects_unknown_role() -> None:
    with pytest.raises(PydanticValidationError):
        M.CreateApiKeyRequest(user_id="u_1", name="x", role="owner")  # type: ignore[arg-type]


# --------------------------------------------------------------------------
# New response fields and enum values
# --------------------------------------------------------------------------


def test_add_documents_response_warnings(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        method="POST",
        json={
            "added": 1,
            "index_id": "i_1",
            "chunk_ids": ["c1"],
            "warnings": ["document d1 exceeds the embedder token limit"],
        },
    )
    with make_client() as c:
        r = c.add_documents("t_a", "i_1", [{"id": "d1", "text": "x"}])
    assert r.warnings == ["document d1 exceeds the embedder token limit"]


def test_add_documents_response_without_warnings_is_none() -> None:
    r = M.AddDocumentsResponse.model_validate({"added": 1, "index_id": "i"})
    assert r.warnings is None


def test_index_status_embed_space_empty_state(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url=f"{URL}/v1/tenants/t_a/indexes/i_1/status",
        method="GET",
        json={
            "index_id": "i_1",
            "status": "ready",
            "embed_space_state": "empty",
            "embed_space_policy": "warn",
            "embed_space_detail": "",
        },
    )
    with make_client() as c:
        s = c.get_index_status("t_a", "i_1")
    assert s.embed_space_state == "empty"
    assert s.embed_space_policy == "warn"


def test_index_status_rejects_unknown_embed_space_state() -> None:
    with pytest.raises(PydanticValidationError):
        M.IndexStatus.model_validate(
            {"index_id": "i", "status": "ready", "embed_space_state": "bogus"}
        )


def test_embed_space_admin_seven_count_keys_and_num_chunks(
    httpx_mock: HTTPXMock,
) -> None:
    counts = {
        "unknown": 0,
        "verified": 1,
        "mismatch": 0,
        "external_unverified": 0,
        "external_agree": 0,
        "external_diverged": 0,
        "empty": 2,
    }
    httpx_mock.add_response(
        url=f"{URL}/v1/admin/embed-space",
        method="GET",
        json={
            "server_model": "m",
            "server_dimension": 8,
            "server_embed_fingerprint": "fp",
            "policy": "warn",
            "counts": counts,
            "indexes": [
                {
                    "index_id": "i_1",
                    "tenant_id": "t_a",
                    "loaded": False,
                    "state": "empty",
                    "num_chunks": 0,
                }
            ],
        },
    )
    with make_client() as c:
        r = c.get_embed_space_admin()
    assert r.counts is not None
    assert len(r.counts) == 7
    assert r.counts["empty"] == 2
    assert r.indexes is not None
    assert r.indexes[0].num_chunks == 0
    assert r.indexes[0].state is not None
    assert r.indexes[0].state.value == "empty"


def test_error_code_enum_matches_spec_values() -> None:
    assert {c.value for c in M.ErrorCode} == {
        "internal_error",
        "bad_request",
        "unauthorized",
        "forbidden",
        "not_found",
        "chunk_uuid_unknown",
        "conflict",
        "quota_exceeded",
        "rate_limited",
        "validation_error",
        "index_not_ready",
        "index_building",
        "service_unavailable",
        "payload_too_large",
        "insufficient_storage",
        "not_implemented",
        "bad_gateway",
        "unprocessable_entity",
    }
    err = M.APIError(code=M.ErrorCode.not_implemented, message="m", details=None)
    assert err.code is M.ErrorCode.not_implemented
    for value in ("bad_gateway", "unprocessable_entity"):
        parsed = M.APIError.model_validate({"code": value, "message": "m"})
        assert parsed.code is M.ErrorCode(value)


def test_quota_and_key_status_required_fields() -> None:
    quota = M.TenantQuotaResponse(max_storage_gb=0, used_storage_gb=0.0)
    assert quota.max_storage_gb == 0
    with pytest.raises(PydanticValidationError):
        M.TenantQuotaResponse.model_validate({"max_storage_gb": 1})
    with pytest.raises(PydanticValidationError):
        M.APIKeyStatusTenantRow.model_validate({"tenant_id": "t_a"})
    with pytest.raises(PydanticValidationError):
        M.APIKeyStatusResponse.model_validate({"tenants": []})
    ok = M.APIKeyStatusResponse.model_validate({**KEY_STATUS, "tenants": []})
    assert ok.tenants == []


def test_live_stats_and_upsert_response_new_fields() -> None:
    stats = M.LiveIndexStats.model_validate(
        {
            "index_id": "i",
            "is_live": True,
            "frozen_chunks": 1,
            "index_size_bytes": 10,
            "compression_ratio": 4.0,
            "rebuild_recommended": True,
        }
    )
    assert stats.frozen_chunks == 1
    assert stats.rebuild_recommended is True
    up = M.UpsertResourceResponse.model_validate(
        {
            "resource_id": "r",
            "index_id": "i",
            "chunks_added": 1,
            "chunks_tombstoned": 0,
            "operation": "create",
        }
    )
    assert up.index_id == "i"


def test_index_model_exposes_new_info_fields() -> None:
    idx = M.Index.model_validate(
        {
            "id": "i",
            "last_compacted_at": "2026-01-01T00:00:00Z",
            "vectors_external": True,
            "chunk_size": 256,
            "chunk_overlap": 32,
            "embedding_backend": "ollama",
            "metadata": {"k": "v"},
        }
    )
    assert idx.last_compacted_at is not None
    assert idx.vectors_external is True
    assert (idx.chunk_size, idx.chunk_overlap) == (256, 32)
    assert idx.embedding_backend == "ollama"
    assert idx.metadata == {"k": "v"}


# --------------------------------------------------------------------------
# Async parity
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_async_quota_round_trip() -> None:
    with respx.mock(assert_all_called=True) as mock:
        mock.get(f"{URL}/v1/tenants/t_a/quota").mock(
            return_value=httpx.Response(200, json=QUOTA)
        )
        put = mock.put(f"{URL}/v1/tenants/t_a/quota").mock(
            return_value=httpx.Response(200, json=QUOTA)
        )
        async with make_async_client() as c:
            got = await c.get_tenant_quota("t_a")
            upd = await c.update_tenant_quota("t_a", 5)
    assert got.used_storage_gb == 1.25
    assert upd.max_storage_gb == 5
    assert json.loads(put.calls.last.request.content) == {"max_storage_gb": 5}


@pytest.mark.asyncio
async def test_async_api_key_status() -> None:
    with respx.mock(assert_all_called=True) as mock:
        mock.get(f"{URL}/v1/admin/api-key-status").mock(
            return_value=httpx.Response(200, json=KEY_STATUS)
        )
        async with make_async_client() as c:
            s = await c.get_api_key_status()
    assert s.tenants[0].locked is True


@pytest.mark.asyncio
async def test_async_admin_backups_and_status() -> None:
    with respx.mock(assert_all_called=True) as mock:
        lst = mock.get(f"{URL}/v1/admin/backups").mock(
            return_value=httpx.Response(200, json=BACKUP_LIST)
        )
        mock.get(f"{URL}/v1/admin/backups/status").mock(
            return_value=httpx.Response(200, json=SCHEDULE)
        )
        async with make_async_client() as c:
            page = await c.list_all_backups(tenant_id="t_a", limit=10, cursor="c")
            status = await c.get_backup_status()
    assert dict(lst.calls.last.request.url.params) == {
        "tenant_id": "t_a",
        "limit": "10",
        "cursor": "c",
    }
    assert page.next_cursor == "cur2"
    assert status.enabled is True


@pytest.mark.asyncio
async def test_async_new_request_fields() -> None:
    with respx.mock(assert_all_called=True) as mock:
        create = mock.post(f"{URL}/v1/tenants/t_a/indexes").mock(
            return_value=httpx.Response(200, json={"id": "i_1"})
        )
        search = mock.post(f"{URL}/v1/tenants/t_a/indexes/i_1/search").mock(
            return_value=httpx.Response(200, json={"results": [], "total": 0})
        )
        key = mock.post(f"{URL}/v1/tenants/t_a/api-keys").mock(
            return_value=httpx.Response(
                201, json={"id": "k", "name": "n", "user_id": "u", "plaintext": "p"}
            )
        )
        restore = mock.post(f"{URL}/v1/tenants/t_a/backups/b1/restore").mock(
            return_value=httpx.Response(
                200, json={"status": "restored", "index_id": "i2", "num_chunks": 1}
            )
        )
        async with make_async_client() as c:
            await c.create_index("t_a", "docs", chunk_size=128, chunk_overlap=8)
            await c.search("t_a", "i_1", query="q", group_by="document", max_per_doc=3)
            await c.create_api_key("t_a", name="n", user_id="u", role="viewer")
            await c.restore_backup(
                "t_a", "b1", "i2", name="Copy", apply_later_deletes=True
            )
    assert json.loads(create.calls.last.request.content) == {
        "name": "docs",
        "chunk_size": 128,
        "chunk_overlap": 8,
    }
    sbody = json.loads(search.calls.last.request.content)
    assert (sbody["group_by"], sbody["max_per_doc"]) == ("document", 3)
    assert json.loads(key.calls.last.request.content)["role"] == "viewer"
    assert json.loads(restore.calls.last.request.content) == {
        "dest_index": "i2",
        "name": "Copy",
        "apply_later_deletes": True,
    }
