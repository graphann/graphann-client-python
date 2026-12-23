"""Spec-driven operation coverage.

Every operation in the vendored OpenAPI spec must be reachable through an SDK
method on both :class:`graphann.Client` and :class:`graphann.AsyncClient`.
Each entry of ``OPERATIONS`` calls the method that implements one operationId
against a recording mock transport; the recorded METHOD and path must match
the spec template. A spec operation with no table entry fails by operationId.
"""

from __future__ import annotations

import inspect
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml  # type: ignore[import-untyped]

from graphann import AsyncClient, Client
from graphann.errors import ValidationError
from graphann.pagination import AsyncPageIterator, PageIterator

PYTHON_DIR = Path(__file__).resolve().parent.parent
_spec_path = PYTHON_DIR / "api" / "openapi" / "spec.yaml"
if not _spec_path.is_file():
    _spec_path = PYTHON_DIR.parent / "api" / "openapi" / "spec.yaml"
SPEC_PATH = _spec_path

HTTP_METHODS = ("get", "post", "put", "patch", "delete")

T, IDX, ORG, U = "t1", "i1", "o1", "u1"  # tenant, index, org, user IDs
DOC, CHUNK, RES, BKP, KEY, JOB = "d1", "7", "r1", "b1", "k1", "j1"
_DOC = {"id": "d1", "text": "hello"}
_ORG_DOC = {"resource_id": "d1", "text": "hello"}

Call = Callable[[Any], Any]

# operationId -> call exercising the SDK method for it (sync or async client).
OPERATIONS: dict[str, Call] = {
    "healthCheck": lambda c: c.health(),
    "readinessCheck": lambda c: c.ready(),
    "getLicenseStatus": lambda c: c.get_license_status(),
    "getLicenseAudit": lambda c: c.get_license_audit(),
    "listTenants": lambda c: c.list_tenants(),
    "createTenant": lambda c: c.create_tenant("acme"),
    "getTenantQuota": lambda c: c.get_tenant_quota(T),
    "updateTenantQuota": lambda c: c.update_tenant_quota(T, 5),
    "getTenant": lambda c: c.get_tenant(T),
    "deleteTenant": lambda c: c.delete_tenant(T),
    "listIndexes": lambda c: c.list_indexes(T),
    "createIndex": lambda c: c.create_index(T, "idx"),
    "getIndex": lambda c: c.get_index(T, IDX),
    "deleteIndex": lambda c: c.delete_index(T, IDX),
    "updateIndex": lambda c: c.update_index(T, IDX),
    "getIndexStatus": lambda c: c.get_index_status(T, IDX),
    "listDocumentsByPrefix": lambda c: c.list_documents(T, IDX, prefix="p"),
    "addDocuments": lambda c: c.add_documents(T, IDX, [_DOC]),
    "bulkDeleteDocuments": lambda c: c.bulk_delete_documents(T, IDX, [1]),
    "bulkDeleteByExternalIDs": lambda c: c.bulk_delete_by_external_ids(T, IDX, ["d1"]),
    "upsertResource": lambda c: c.upsert_resource(T, IDX, RES, "text"),
    "getDocument": lambda c: c.get_document(T, IDX, DOC),
    "deleteDocument": lambda c: c.delete_document(T, IDX, DOC),
    "getChunk": lambda c: c.get_chunk(T, IDX, CHUNK),
    "deleteChunk": lambda c: c.delete_chunk(T, IDX, CHUNK),
    "search": lambda c: c.search(T, IDX, query="q"),
    "batchSearch": lambda c: c.batch_search(T, IDX, [{"query": "q"}]),
    "compactIndex": lambda c: c.compact_index(T, IDX),
    "compactAllIndexes": lambda c: c.compact_all_indexes(T),
    "clearIndex": lambda c: c.clear_index(T, IDX),
    "getLiveIndexStats": lambda c: c.get_live_stats(T, IDX),
    "flushIndex": lambda c: c.flush_index(T, IDX),
    "rebuildIndexGraph": lambda c: c.rebuild_graph(T, IDX),
    "importDocuments": lambda c: c.import_documents(T, IDX, [_DOC]),
    "getPendingStatus": lambda c: c.get_pending_status(T, IDX),
    "clearPending": lambda c: c.clear_pending(T, IDX),
    "processPending": lambda c: c.process_pending(T, IDX),
    "syncDocuments": lambda c: c.sync_documents(
        ORG, user_id=U, source_type="notes", shared=False, documents=[_ORG_DOC]
    ),
    "searchMultiIndex": lambda c: c.multi_search(ORG, U, "q"),
    "listUserIndexes": lambda c: c.list_user_indexes(ORG, U),
    "listSharedIndexes": lambda c: c.list_shared_indexes(ORG),
    "switchEmbeddingModel": lambda c: c.switch_embedding_model(
        T, IDX, embedding_backend="ollama", model="m", dimension=8
    ),
    "listAllJobs": lambda c: c.list_jobs(),
    "getJob": lambda c: c.get_job(JOB),
    "listTenantJobs": lambda c: c.list_jobs(T),
    "runIndexGC": lambda c: c.run_index_gc(T, IDX),
    "runGlobalGC": lambda c: c.run_admin_gc(),
    "cleanupOrphans": lambda c: c.cleanup_orphans(),
    "getEmbedSpaceAdmin": lambda c: c.get_embed_space_admin(),
    "getAPIKeyStatus": lambda c: c.get_api_key_status(),
    "listAllBackups": lambda c: c.list_all_backups(),
    "getBackupStatus": lambda c: c.get_backup_status(),
    "listClusterNodes": lambda c: c.get_cluster_nodes(),
    "listClusterShards": lambda c: c.get_cluster_shards(),
    "clusterHealth": lambda c: c.get_cluster_health(),
    "createBackup": lambda c: c.create_backup(T, IDX),
    "listBackups": lambda c: c.list_backups(T),
    "restoreBackup": lambda c: c.restore_backup(T, BKP, dest_index="dst"),
    "deleteBackup": lambda c: c.delete_backup(T, BKP),
    "createAPIKey": lambda c: c.create_api_key(T, name="ci", user_id=U),
    "listAPIKeys": lambda c: c.list_api_keys(T),
    "revokeAPIKey": lambda c: c.revoke_api_key(T, KEY),
    "deleteUser": lambda c: c.delete_user(T, U),
    "getLLMSettings": lambda c: c.get_llm_settings(ORG),
    "updateLLMSettings": lambda c: c.update_llm_settings(ORG, {"model": "m"}),
    "deleteLLMSettings": lambda c: c.delete_llm_settings(ORG),
}

# Minimal bodies where the client validates the response into a model with
# required fields or a list shape.
RESPONSES: dict[str, Any] = {
    "healthCheck": {"status": "ok"},
    "readinessCheck": {"status": "ok"},
    "listTenants": [],
    "listIndexes": [],
}


def load_spec_operations() -> dict[str, tuple[str, str]]:
    """Return ``{operationId: (METHOD, path template)}`` from the spec."""
    spec = yaml.safe_load(SPEC_PATH.read_text())
    ops: dict[str, tuple[str, str]] = {}
    for path, item in spec["paths"].items():
        for method in HTTP_METHODS:
            op = item.get(method)
            if op is not None:
                ops[op["operationId"]] = (method.upper(), path)
    return ops


def _template_regex(template: str) -> re.Pattern[str]:
    parts = re.split(r"(\{[^}]+\})", template)
    return re.compile(
        "^"
        + "".join("[^/]+" if p.startswith("{") else re.escape(p) for p in parts)
        + "$"
    )


class Recorder:
    def __init__(self, body: Any) -> None:
        self.body = body
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(200, json=self.body)


async def _drive(result: Any) -> None:
    # A canned body may not satisfy a response model; the request was already
    # recorded, and only the wire contract is under test here.
    try:
        if inspect.isawaitable(result):
            result = await result
        if isinstance(result, AsyncPageIterator):
            await result.__anext__()
        elif isinstance(result, PageIterator):
            next(result)
    except ValidationError:
        pass


def _check(op_id: str, rec: Recorder, spec_ops: dict[str, tuple[str, str]]) -> None:
    method, template = spec_ops[op_id]
    assert rec.requests, f"{op_id}: SDK call sent no request"
    req = rec.requests[0]
    assert req.method == method, f"{op_id}: sent {req.method}, spec says {method}"
    assert _template_regex(template).match(
        req.url.path
    ), f"{op_id}: path {req.url.path} does not match {template}"
    assert "{" not in req.url.path


def test_spec_present() -> None:
    assert SPEC_PATH.is_file(), f"vendored spec missing at {SPEC_PATH}"


def test_table_covers_exactly_the_spec_operations() -> None:
    spec_ops = set(load_spec_operations())
    missing = sorted(spec_ops - set(OPERATIONS))
    extra = sorted(set(OPERATIONS) - spec_ops)
    assert not missing, f"spec operations without an SDK call entry: {missing}"
    assert not extra, f"table entries not in the spec: {extra}"


@pytest.mark.parametrize("op_id", sorted(OPERATIONS))
def test_sync_client_covers_operation(op_id: str) -> None:
    spec_ops = load_spec_operations()
    assert op_id in spec_ops, f"{op_id} is not in the spec"
    rec = Recorder(RESPONSES.get(op_id, {}))
    with Client(
        base_url="http://test.invalid",
        api_key="k",
        tenant_id=T,
        max_retries=0,
        transport=httpx.MockTransport(rec),
    ) as c:
        try:
            result = OPERATIONS[op_id](c)
            if isinstance(result, PageIterator):
                next(result)
        except ValidationError:
            pass  # canned body vs response model; only the request is asserted
    _check(op_id, rec, spec_ops)


@pytest.mark.parametrize("op_id", sorted(OPERATIONS))
async def test_async_client_covers_operation(op_id: str) -> None:
    spec_ops = load_spec_operations()
    assert op_id in spec_ops, f"{op_id} is not in the spec"
    rec = Recorder(RESPONSES.get(op_id, {}))
    async with AsyncClient(
        base_url="http://test.invalid",
        api_key="k",
        tenant_id=T,
        max_retries=0,
        transport=httpx.MockTransport(rec),
    ) as c:
        await _drive(OPERATIONS[op_id](c))
    _check(op_id, rec, spec_ops)


def test_every_spec_operation_has_a_test_id() -> None:
    """Fails by operationId so a new spec operation names itself."""
    for op_id in load_spec_operations():
        assert op_id in OPERATIONS, f"no SDK coverage entry for operationId {op_id}"
