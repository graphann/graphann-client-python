"""The server encodes an unset list as ``null``. Every call reads it as empty."""

from __future__ import annotations

import inspect
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from graphann import AsyncClient, Client
from graphann import models as M
from graphann.pagination import AsyncPageIterator, PageIterator

CASES: dict[str, tuple[Any, Callable[[Any], Any], Callable[[Any], list[Any]]]] = {
    "list_tenants": ({"tenants": None}, lambda c: c.list_tenants(), lambda r: [r]),
    "list_indexes": ({"indexes": None}, lambda c: c.list_indexes("t"), lambda r: [r]),
    "add_documents": (
        {"added": 0, "index_id": "i", "chunk_ids": None},
        lambda c: c.add_documents("t", "i", [{"text": "a"}]),
        lambda r: [r.chunk_ids],
    ),
    "import_documents": (
        {"imported": 0, "index_id": "i", "document_ids": None},
        lambda c: c.import_documents("t", "i", [{"text": "a"}]),
        lambda r: [r.document_ids],
    ),
    "process_pending": (
        {"processed": 0, "chunks_created": 0, "index_id": "i", "chunk_ids": None},
        lambda c: c.process_pending("t", "i"),
        lambda r: [r.chunk_ids],
    ),
    "get_document": (
        {"chunks": None},
        lambda c: c.get_document("t", "i", 1),
        lambda r: [r.chunks],
    ),
    "list_documents": (
        {"documents": None},
        lambda c: c.list_documents("t", "i"),
        lambda r: [r.items],
    ),
    "list_jobs": ({"jobs": None}, lambda c: c.list_jobs(), lambda r: [r.items]),
    "list_cluster_jobs": (
        {"jobs": None, "nodes_down": None},
        lambda c: c.list_cluster_jobs(),
        lambda r: [r.jobs, r.nodes_down],
    ),
    "batch_search": (
        {"responses": None},
        lambda c: c.batch_search("t", "i", [{"query": "q"}]),
        lambda r: [r.responses],
    ),
    "batch_search_results": (
        {"responses": [{"results": None}]},
        lambda c: c.batch_search("t", "i", [{"query": "q"}]),
        lambda r: [r.responses[0].results],
    ),
    "compact_all_indexes": (
        {"queued": None, "skipped": None},
        lambda c: c.compact_all_indexes("t"),
        lambda r: [r.queued, r.skipped],
    ),
    "cleanup_orphans": (
        {
            "removed": None,
            "reembed_spills": None,
            "stale_files": {"removed": None},
        },
        lambda c: c.cleanup_orphans(),
        lambda r: [r.removed, r.reembed_spills, r.stale_files.removed],
    ),
    "list_shared_indexes": (
        {"indexes": None},
        lambda c: c.list_shared_indexes("o"),
        lambda r: [r.indexes],
    ),
    "get_cluster_nodes": (
        {"nodes": None},
        lambda c: c.get_cluster_nodes(),
        lambda r: [r.nodes],
    ),
    "get_cluster_shards": (
        {"shards": [{"id": "s", "replicas": None}]},
        lambda c: c.get_cluster_shards(),
        lambda r: [r.shards[0].replicas],
    ),
    "list_api_keys": (
        {"api_keys": None},
        lambda c: c.list_api_keys("t"),
        lambda r: [r.api_keys],
    ),
    "create_backup": (
        {"manifest": {"chunks": None}},
        lambda c: c.create_backup("t", "i"),
        lambda r: [r.manifest.chunks],
    ),
    "list_backups": (
        {"backups": None},
        lambda c: c.list_backups("t"),
        lambda r: [r.backups],
    ),
    "get_embed_space_admin": (
        {"indexes": None},
        lambda c: c.get_embed_space_admin(),
        lambda r: [r.indexes],
    ),
    "get_api_key_status": (
        {
            "tenants": None,
            "strict_auth": False,
            "admin_token_configured": False,
            "metrics_public": False,
            "tenant_key_enforcement": True,
        },
        lambda c: c.get_api_key_status(),
        lambda r: [r.tenants],
    ),
    "get_license_audit": (None, lambda c: c.get_license_audit(), lambda r: [r]),
}


@pytest.mark.parametrize("client_type", [Client, AsyncClient])
@pytest.mark.parametrize("name", sorted(CASES))
async def test_null_list_reads_as_empty(name: str, client_type: Any) -> None:
    body, call, lists = CASES[name]
    client = client_type(
        base_url="http://test.invalid",
        max_retries=0,
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=body)),
    )
    try:
        result = call(client)
        if inspect.isawaitable(result):
            result = await result
        if isinstance(result, PageIterator):
            result = next(result)
        elif isinstance(result, AsyncPageIterator):
            result = await result.__anext__()
        got = lists(result)
        assert got == ([[]] * len(got))
    finally:
        closed = client.close() if client_type is Client else client.aclose()
        if inspect.isawaitable(closed):
            await closed


def test_admin_backup_list_accepts_null() -> None:
    page = M.AdminBackupList.model_validate(
        {"backups": None, "next_cursor": "", "total": 0}
    )
    assert page.backups == []


def test_request_lists_still_refuse_none() -> None:
    with pytest.raises(ValueError, match="valid list"):
        M.BulkDeleteRequest(document_ids=None)  # type: ignore[arg-type]
