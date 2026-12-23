"""Asynchronous GraphANN client.

Mirrors :class:`graphann.client.Client` method-for-method, but is built
on ``httpx.AsyncClient`` and uses ``asyncio.sleep`` for retries. Method
signatures are identical apart from ``async def`` / ``await``.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Iterable, Mapping
from types import TracebackType
from typing import TYPE_CHECKING, Any, Literal, TypeVar

if TYPE_CHECKING:
    # ``typing.Self`` lands in 3.11; ``typing_extensions`` is shipped by
    # pydantic so it's always present at runtime, but we only need ``Self``
    # for type-checking — runtime callers see a forward-reference string
    # because of ``from __future__ import annotations``.
    from typing_extensions import Self

import httpx
from pydantic import BaseModel
from pydantic import ValidationError as _PydanticValidationError

from . import models as M
from ._cache import ResponseCache, make_cache_key
from ._http import (
    DEFAULT_GZIP_THRESHOLD,
    DEFAULT_LIMITS,
    DEFAULT_TIMEOUT,
    DEFAULT_USER_AGENT,
    MetricsHook,
    RequestPlan,
    backup_list_params,
    build_request,
    is_quota_exceeded,
    is_retriable_transport_error,
    parse_retry_after,
    path_segment,
    process_response,
    safe_metrics,
    wrap_transport_error,
)
from ._retry import RetryPolicy, compute_delay
from ._singleflight import AsyncSingleflight
from .errors import ValidationError, delete_chunks_refused
from .pagination import AsyncPageIterator, DocumentPages, Page

__all__ = ["AsyncClient"]

T = TypeVar("T", bound=BaseModel)


class AsyncClient:
    """Asynchronous client for the GraphANN HTTP API.

    Method surface matches :class:`graphann.client.Client`. Construct
    with ``async with AsyncClient(...) as ac:`` so the underlying
    ``httpx.AsyncClient`` connection pool is closed deterministically.
    """

    def __init__(
        self,
        *,
        base_url: str = "http://localhost:38888",
        api_key: str | None = None,
        tenant_id: str | None = None,
        admin_token: str | None = None,
        timeout: httpx.Timeout | float | None = None,
        max_retries: int = 3,
        retry_policy: RetryPolicy | None = None,
        cache_ttl: float | None = None,
        cache_max_entries: int = 256,
        gzip_threshold: int = DEFAULT_GZIP_THRESHOLD,
        metrics_hook: MetricsHook | None = None,
        user_agent: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        verify: bool | str = True,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.tenant_id = tenant_id
        self.admin_token = admin_token
        self.user_agent = user_agent or DEFAULT_USER_AGENT
        self.gzip_threshold = gzip_threshold
        self.metrics_hook = metrics_hook

        if retry_policy is not None:
            self._retry = retry_policy
        else:
            self._retry = RetryPolicy(max_retries=max_retries)

        self._cache: ResponseCache | None
        if cache_ttl is not None and cache_ttl > 0:
            self._cache = ResponseCache(ttl=cache_ttl, max_entries=cache_max_entries)
        else:
            self._cache = None

        self._singleflight = AsyncSingleflight()

        if isinstance(timeout, httpx.Timeout):
            httpx_timeout: httpx.Timeout = timeout
        elif isinstance(timeout, (int, float)):
            httpx_timeout = httpx.Timeout(float(timeout))
        else:
            httpx_timeout = DEFAULT_TIMEOUT

        self._http = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=httpx_timeout,
            limits=DEFAULT_LIMITS,
            transport=transport,
            verify=verify,
        )

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def aclose(self) -> None:
        """Close the underlying httpx connection pool."""
        await self._http.aclose()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.aclose()

    # ------------------------------------------------------------------
    # Internal request plumbing
    # ------------------------------------------------------------------

    def _build_plan(
        self,
        method: str,
        path: str,
        *,
        body: Any = None,
        params: Mapping[str, Any] | None = None,
        tenant_override: str | None = None,
        extra_headers: Mapping[str, str] | None = None,
    ) -> RequestPlan:
        return build_request(
            method,
            self.base_url,
            path,
            api_key=self.api_key,
            tenant_id=tenant_override or self.tenant_id,
            admin_token=self.admin_token,
            user_agent=self.user_agent,
            body=body,
            params=params,
            extra_headers=extra_headers,
            gzip_threshold=self.gzip_threshold,
        )

    async def _send(self, plan: RequestPlan) -> Any:
        attempt = 0
        start = time.monotonic()
        while True:
            try:
                response = await self._http.request(
                    plan.method,
                    plan.url,
                    headers=plan.headers,
                    params=plan.params or None,
                    content=plan.body,
                )
            except httpx.HTTPError as exc:
                if (
                    not is_retriable_transport_error(exc)
                    or attempt >= self._retry.max_retries
                ):
                    safe_metrics(
                        self.metrics_hook,
                        "graphann.http.request_error_total",
                        1.0,
                        {"method": plan.method, "kind": "transport"},
                    )
                    raise wrap_transport_error(exc) from exc
                delay = compute_delay(attempt, self._retry)
                await asyncio.sleep(delay)
                attempt += 1
                continue

            status = response.status_code
            if (
                status in self._retry.retry_on_status
                and attempt < self._retry.max_retries
                and not is_quota_exceeded(response)
            ):
                retry_after: float | None = None
                if status in (429, 503):
                    retry_after = parse_retry_after(response.headers.get("Retry-After"))
                delay = compute_delay(attempt, self._retry, retry_after=retry_after)
                await response.aclose()
                await asyncio.sleep(delay)
                attempt += 1
                continue

            duration = time.monotonic() - start
            safe_metrics(
                self.metrics_hook,
                "graphann.http.request_duration_seconds",
                duration,
                {"method": plan.method, "status": str(status)},
            )
            return process_response(response)

    async def _request(
        self,
        method: str,
        path: str,
        *,
        body: Any = None,
        params: Mapping[str, Any] | None = None,
        tenant_override: str | None = None,
        cacheable: bool = False,
        coalesce: bool = False,
        read_only: bool = False,
    ) -> Any:
        plan = self._build_plan(
            method, path, body=body, params=params, tenant_override=tenant_override
        )
        generation = self._cache.generation if self._cache is not None else 0
        cache_key: str | None = None
        if cacheable and self._cache is not None and method.upper() in {"GET", "POST"}:
            cache_key = make_cache_key(
                method, path, plan.cache_payload(), self.tenant_id
            )
            cached = self._cache.get(cache_key)
            if cached is not None:
                return cached

        if coalesce:
            sf_key = f"{generation}:" + make_cache_key(
                method, path, plan.cache_payload(), self.tenant_id
            )
            result = await self._singleflight.call(sf_key, lambda: self._send(plan))
        else:
            result = await self._send(plan)

        if self._cache is not None:
            if not read_only and method.upper() in {"POST", "PUT", "PATCH", "DELETE"}:
                self._cache.clear()
            elif cache_key is not None:
                self._cache.set(cache_key, result, generation=generation)
        return result

    @staticmethod
    def _validate(model: type[T], data: Any) -> T:
        try:
            return model.model_validate(data)
        except _PydanticValidationError as exc:
            raise ValidationError(
                f"server response did not match {model.__name__}",
                pydantic_error=exc,
            ) from exc

    @staticmethod
    def _dump(model: BaseModel) -> dict[str, Any]:
        return model.model_dump(mode="json", exclude_none=True)

    @staticmethod
    def _document_payload(
        documents: Iterable[M.DocumentInput | dict[str, Any]],
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for doc in documents:
            if isinstance(doc, M.DocumentInput):
                out.append(doc.model_dump(mode="json", exclude_none=True))
            elif isinstance(doc, dict):
                model = M.DocumentInput.model_validate(doc)
                out.append(model.model_dump(mode="json", exclude_none=True))
            else:
                raise TypeError(f"unsupported document type: {type(doc).__name__}")
        return out

    # ==================================================================
    # Health
    # ==================================================================

    async def health(self) -> M.Health:
        return self._validate(M.Health, await self._request("GET", "/health"))

    async def ready(self) -> M.Health:
        return self._validate(M.Health, await self._request("GET", "/ready"))

    # ==================================================================
    # Tenants
    # ==================================================================

    async def list_tenants(self) -> list[M.Tenant]:
        data = await self._request("GET", "/v1/tenants", cacheable=True)
        return self._validate(M.TenantList, data).tenants

    async def create_tenant(self, name: str, *, id: str | None = None) -> M.Tenant:
        """``POST /v1/tenants``. See :meth:`graphann.client.Client.create_tenant`."""
        body = self._dump(M.CreateTenantRequest(name=name, id=id))
        data = await self._request("POST", "/v1/tenants", body=body)

        return self._validate(M.Tenant, data)

    async def get_tenant(self, tenant_id: str) -> M.Tenant:
        data = await self._request(
            "GET", f"/v1/tenants/{path_segment(tenant_id)}", cacheable=True
        )
        return self._validate(M.Tenant, data)

    async def delete_tenant(self, tenant_id: str) -> dict[str, Any]:
        data = await self._request("DELETE", f"/v1/tenants/{path_segment(tenant_id)}")

        return data if isinstance(data, dict) else {}

    # ==================================================================
    # Indexes
    # ==================================================================

    async def get_tenant_quota(self, tenant_id: str) -> M.TenantQuotaResponse:
        """``GET /v1/tenants/{tenantID}/quota``. See
        :meth:`graphann.client.Client.get_tenant_quota`."""
        data = await self._request(
            "GET", f"/v1/tenants/{path_segment(tenant_id)}/quota"
        )
        return self._validate(M.TenantQuotaResponse, data)

    async def update_tenant_quota(
        self, tenant_id: str, max_storage_gb: int
    ) -> M.TenantQuotaResponse:
        """``PUT /v1/tenants/{tenantID}/quota``. See
        :meth:`graphann.client.Client.update_tenant_quota`."""
        body = self._dump(M.UpdateTenantQuotaRequest(max_storage_gb=max_storage_gb))
        data = await self._request(
            "PUT", f"/v1/tenants/{path_segment(tenant_id)}/quota", body=body
        )
        return self._validate(M.TenantQuotaResponse, data)

    async def list_indexes(self, tenant_id: str) -> list[M.Index]:
        data = await self._request(
            "GET", f"/v1/tenants/{path_segment(tenant_id)}/indexes", cacheable=True
        )
        return self._validate(M.IndexList, data).indexes

    async def create_index(
        self,
        tenant_id: str,
        name: str,
        *,
        description: str | None = None,
        id: str | None = None,
        compression: str | None = None,
        approximate: bool | None = None,
        chunk_size: int | None = None,
        chunk_overlap: int | None = None,
        reranker_url: str | None = None,
        reranker_model: str | None = None,
        reranker_api_key_env: str | None = None,
        chunker_url: str | None = None,
        chunker_api_key_env: str | None = None,
        chunker_timeout_ms: int | None = None,
        chunker_max_chunks: int | None = None,
    ) -> M.Index:
        """``POST /v1/tenants/{tenantID}/indexes``. See
        :meth:`graphann.client.Client.create_index`."""
        body = self._dump(
            M.CreateIndexRequest(
                name=name,
                description=description,
                id=id,
                compression=compression,
                approximate=approximate,
                chunk_size=chunk_size,
                chunk_overlap=chunk_overlap,
                reranker_url=reranker_url,
                reranker_model=reranker_model,
                reranker_api_key_env=reranker_api_key_env,
                chunker_url=chunker_url,
                chunker_api_key_env=chunker_api_key_env,
                chunker_timeout_ms=chunker_timeout_ms,
                chunker_max_chunks=chunker_max_chunks,
            )
        )
        data = await self._request(
            "POST", f"/v1/tenants/{path_segment(tenant_id)}/indexes", body=body
        )

        return self._validate(M.Index, data)

    async def get_index(self, tenant_id: str, index_id: str) -> M.Index:
        data = await self._request(
            "GET",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}",
            cacheable=True,
        )
        return self._validate(M.Index, data)

    async def update_index(
        self,
        tenant_id: str,
        index_id: str,
        *,
        name: str | None = None,
        description: str | None = None,
        compression: str | None = None,
        approximate: bool | None = None,
        embedding_backend: str | None = None,
        embedding_model: str | None = None,
        embedding_endpoint: str | None = None,
        embedding_dimension: int | None = None,
        embedding_api_key_env: str | None = None,
        reranker_url: str | None = None,
        reranker_model: str | None = None,
        reranker_api_key_env: str | None = None,
        chunker_url: str | None = None,
        chunker_api_key_env: str | None = None,
        chunker_timeout_ms: int | None = None,
        chunker_max_chunks: int | None = None,
    ) -> M.Index:
        """``PATCH .../indexes/{indexID}`` — partial merge.

        See :meth:`graphann.client.Client.update_index` for the
        ``compression``/``embedding_*`` semantics.
        """
        body = self._dump(
            M.UpdateIndexRequest(
                name=name,
                description=description,
                compression=compression,
                approximate=approximate,
                embedding_backend=embedding_backend,
                embedding_model=embedding_model,
                embedding_endpoint=embedding_endpoint,
                embedding_dimension=embedding_dimension,
                embedding_api_key_env=embedding_api_key_env,
                reranker_url=reranker_url,
                reranker_model=reranker_model,
                reranker_api_key_env=reranker_api_key_env,
                chunker_url=chunker_url,
                chunker_api_key_env=chunker_api_key_env,
                chunker_timeout_ms=chunker_timeout_ms,
                chunker_max_chunks=chunker_max_chunks,
            )
        )
        data = await self._request(
            "PATCH",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}",
            body=body,
        )

        return self._validate(M.Index, data)

    async def delete_index(self, tenant_id: str, index_id: str) -> None:
        await self._request(
            "DELETE",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}",
        )

    async def get_index_status(self, tenant_id: str, index_id: str) -> M.IndexStatus:
        data = await self._request(
            "GET",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/status",
        )
        return self._validate(M.IndexStatus, data)

    async def get_live_stats(self, tenant_id: str, index_id: str) -> M.LiveIndexStats:
        data = await self._request(
            "GET",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/live-stats",
        )
        return self._validate(M.LiveIndexStats, data)

    async def compact_index(self, tenant_id: str, index_id: str) -> dict[str, Any]:
        """``POST .../compact``.

        Compaction runs asynchronously server-side; the 200 ack carries
        ``{"index_id", "status": "compacting", "message"}`` plus an optional
        ``shards`` list of the shard keys queued next to the index. Raises
        :class:`graphann.errors.ConflictError` (HTTP 409) when a
        compaction is already in flight — treat as retryable.
        """
        data = await self._request(
            "POST",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/compact",
        )
        return data if isinstance(data, dict) else {}

    async def compact_all_indexes(self, tenant_id: str) -> M.CompactAllResponse:
        """``POST .../indexes/compact-all``. See
        :meth:`graphann.client.Client.compact_all_indexes`."""
        data = await self._request(
            "POST", f"/v1/tenants/{path_segment(tenant_id)}/indexes/compact-all"
        )

        return self._validate(M.CompactAllResponse, data)

    async def flush_index(self, tenant_id: str, index_id: str) -> M.FlushResponse:
        """``POST .../flush`` — persist the live index's in-memory delta.

        See :meth:`graphann.client.Client.flush_index` — pairs with the
        ``defer_save`` / ``bulk`` ingest options.
        """
        data = await self._request(
            "POST",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/flush",
        )

        return self._validate(M.FlushResponse, data)

    async def rebuild_graph(
        self, tenant_id: str, index_id: str
    ) -> M.RebuildGraphResponse:
        """``POST .../rebuild-graph`` — in-place delta-HNSW rebuild.

        See :meth:`graphann.client.Client.rebuild_graph`. Raises
        :class:`graphann.errors.ConflictError` (HTTP 409) while a
        compaction is in progress.
        """
        data = await self._request(
            "POST",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/rebuild-graph",
        )

        return self._validate(M.RebuildGraphResponse, data)

    async def clear_index(self, tenant_id: str, index_id: str) -> dict[str, Any]:
        data = await self._request(
            "POST",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/clear",
        )

        return data if isinstance(data, dict) else {}

    # ==================================================================
    # Documents
    # ==================================================================

    async def add_documents(
        self,
        tenant_id: str,
        index_id: str,
        documents: Iterable[M.DocumentInput | dict[str, Any]],
        *,
        defer_save: bool | None = None,
        bulk: bool | None = None,
    ) -> M.AddDocumentsResponse:
        """``POST .../documents``.

        See :meth:`graphann.client.Client.add_documents` for the
        precomputed-vector rules and the ``defer_save`` / ``bulk``
        semantics (persist deferred batches with :meth:`flush_index`).
        """
        payload: dict[str, Any] = {"documents": self._document_payload(documents)}
        if defer_save is not None:
            payload["defer_save"] = defer_save
        if bulk is not None:
            payload["bulk"] = bulk
        data = await self._request(
            "POST",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/documents",
            body=payload,
        )

        return self._validate(M.AddDocumentsResponse, data)

    async def import_documents(
        self,
        tenant_id: str,
        index_id: str,
        documents: Iterable[M.DocumentInput | dict[str, Any]],
    ) -> M.ImportDocumentsResponse:
        payload = {"documents": self._document_payload(documents)}
        data = await self._request(
            "POST",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/import",
            body=payload,
        )

        return self._validate(M.ImportDocumentsResponse, data)

    async def get_pending_status(
        self, tenant_id: str, index_id: str
    ) -> M.PendingStatus:
        data = await self._request(
            "GET",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/pending",
        )
        return self._validate(M.PendingStatus, data)

    async def process_pending(
        self, tenant_id: str, index_id: str
    ) -> M.ProcessPendingResponse:
        data = await self._request(
            "POST",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/process",
        )

        return self._validate(M.ProcessPendingResponse, data)

    async def clear_pending(self, tenant_id: str, index_id: str) -> dict[str, Any]:
        data = await self._request(
            "DELETE",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/pending",
        )
        return data if isinstance(data, dict) else {}

    async def get_document(
        self, tenant_id: str, index_id: str, document_id: int | str
    ) -> M.Document:
        """``GET .../documents/{docID}``. The integer document ID is for display.

        The server raises ``ConflictError`` (409) when several documents have
        the ID, and always on an index with more than one shard. Use
        ``list_documents(prefix=...)`` with the external ID.
        """
        data = await self._request(
            "GET",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/documents/{path_segment(document_id)}",
        )
        return self._validate(M.Document, data)

    async def delete_document(
        self, tenant_id: str, index_id: str, document_id: int | str
    ) -> dict[str, Any]:
        """``DELETE .../documents/{docID}``. The integer document ID is for display.

        The server raises ``ConflictError`` (409) and deletes nothing when
        several documents have the ID, and always on an index with more than
        one shard. Use :meth:`bulk_delete_by_external_ids`.
        """
        data = await self._request(
            "DELETE",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/documents/{path_segment(document_id)}",
        )

        return data if isinstance(data, dict) else {}

    def list_documents(
        self,
        tenant_id: str,
        index_id: str,
        *,
        prefix: str | None = None,
        page_size: int = 100,
    ) -> AsyncPageIterator[M.DocumentListEntry]:
        """Iterate documents by external-id prefix.

        On an index with more than one shard, ``page.shards`` tells whether
        the page lacks the documents of a shard. A later page returns them, so
        a listing that reaches its end is complete. From the first partial
        page on, the iterator keeps the returned IDs in memory and drops an ID
        that comes again.
        """
        pages = DocumentPages()

        async def fetch(cursor: str | None) -> Page[M.DocumentListEntry]:
            params: dict[str, Any] = {"limit": page_size}
            if prefix:
                params["prefix"] = prefix
            if cursor:
                params["cursor"] = cursor
            data = await self._request(
                "GET",
                f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/documents",
                params=params,
            )
            return pages.page(self._validate(M.DocumentListPage, data), cursor)

        return AsyncPageIterator(fetch)

    async def bulk_delete_documents(
        self, tenant_id: str, index_id: str, document_ids: list[int]
    ) -> M.BulkDeleteResponse:
        """``DELETE .../documents`` by integer document IDs.

        Each ID has the limits of :meth:`delete_document`: the server raises
        ``ConflictError`` (409) and deletes nothing when one ID names several
        documents or the index has more than one shard. Use
        :meth:`bulk_delete_by_external_ids`.
        """
        body = self._dump(M.BulkDeleteRequest(document_ids=document_ids))
        data = await self._request(
            "DELETE",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/documents",
            body=body,
        )

        return self._validate(M.BulkDeleteResponse, data)

    async def bulk_delete_by_external_ids(
        self, tenant_id: str, index_id: str, external_ids: list[str]
    ) -> M.BulkDeleteByExternalIdsResponse:
        body = self._dump(M.BulkDeleteByExternalIdsRequest(external_ids=external_ids))
        data = await self._request(
            "DELETE",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/documents/by-external-id",
            body=body,
        )

        return self._validate(M.BulkDeleteByExternalIdsResponse, data)

    async def cleanup_orphans(
        self,
        min_age: str = "",
        dry_run: bool = False,
        stale_files: bool | None = None,
    ) -> M.CleanupOrphansResponse:
        """``POST /v1/admin/cleanup-orphans`` — admin only.

        See :meth:`graphann.client.Client.cleanup_orphans` for parameter
        semantics — both clients share the same wire contract.
        """
        params: dict[str, str] = {}
        if min_age:
            params["min_age"] = min_age
        if dry_run:
            params["dry_run"] = "true"
        if stale_files is not None:
            params["stale_files"] = "true" if stale_files else "false"
        data = await self._request(
            "POST", "/v1/admin/cleanup-orphans", params=params or None
        )
        return self._validate(M.CleanupOrphansResponse, data)

    async def run_index_gc(self, tenant_id: str, index_id: str) -> M.GCResponse:
        """``POST /v1/tenants/{tenantID}/indexes/{indexID}/gc``."""
        data = await self._request(
            "POST",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/gc",
        )
        return self._validate(M.GCResponse, data)

    async def run_admin_gc(self) -> M.GCResponse:
        """``POST /v1/admin/gc`` — admin only."""
        data = await self._request("POST", "/v1/admin/gc")
        return self._validate(M.GCResponse, data)

    # ==================================================================
    # Chunks
    # ==================================================================

    async def get_chunk(
        self, tenant_id: str, index_id: str, chunk_id: int | str
    ) -> M.Chunk:
        """``GET /v1/tenants/{tenantID}/indexes/{indexID}/chunks/{chunkID}``.

        ``chunk_id`` is the integer chunk ID, or a UUID from the ``chunk_ids``
        that ingest returns. A UUID stops working when the server compacts the
        chunk: the call then raises ``NotFoundError``. On a sharded index, servers
        before v4.177.19 also raise ``NotFoundError`` when another node holds
        the chunk. Servers
        before v4.174.24 answer 400 to a UUID. The ``chunk_id`` of the response
        is always the integer ID.

        The integer ID is for display: the server gives the number to another
        chunk after a compaction, a delete or a restart. When two chunks have
        the number, or the index has more than one shard, the server answers
        409 (``ConflictError``). A UUID that the server does not know raises
        ``NotFoundError`` with the code ``chunk_uuid_unknown``; the text can
        still exist, so read the document by external ID. On an index with more
        than one shard, a UUID read asks every replica, sets ``external_id`` and
        raises ``ServerError`` (503, retried) when a replica did not answer.
        """
        data = await self._request(
            "GET",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/chunks/{path_segment(chunk_id)}",
        )
        return self._validate(M.Chunk, data)

    async def delete_chunk(
        self, tenant_id: str, index_id: str, chunk_uuid: str
    ) -> M.DeleteChunksResponse:
        """``DELETE /v1/tenants/{tenantID}/indexes/{indexID}/chunks/{chunkUUID}``.

        Deletes the one chunk that has a UUID from the ``chunk_ids`` of
        :meth:`add_documents`. The request has no body. ``NotFoundError`` with
        the code ``chunk_uuid_unknown`` does not mean that the text is deleted:
        after compaction a chunk has no UUID, so use
        :meth:`bulk_delete_by_external_ids`. After a retry, it can also mean
        that an earlier attempt deleted the chunk. The server raises
        ``ConflictError`` on an index with more than one shard, and on an index
        with replicas when
        the chunk is only a part of a document. It answers 503 with
        ``Retry-After`` while other writes hold the index; the client retries.
        This needs server v4.177.19 or later. An older server
        answers 400 and deletes nothing.
        """
        data = await self._request(
            "DELETE",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/chunks/{path_segment(chunk_uuid)}",
        )
        return self._validate(M.DeleteChunksResponse, data)

    async def delete_chunks(
        self, tenant_id: str, index_id: str, chunk_ids: list[int]
    ) -> M.DeleteChunksResponse:
        """Deprecated. Raises ``ConflictError`` and sends no request.

        Servers from v4.177.19 refuse every delete by integer chunk ID with
        409, and on an older server the ID can name a chunk of another document.

        .. deprecated:: 0.21.0
            Use :meth:`delete_chunk` with a chunk UUID, or
            :meth:`bulk_delete_by_external_ids`.
        """
        del tenant_id, index_id, chunk_ids
        raise delete_chunks_refused()

    # ==================================================================
    # Search
    # ==================================================================

    async def search(
        self,
        tenant_id: str,
        index_id: str,
        *,
        query: str | None = None,
        vector: list[float] | None = None,
        vector_b64: str | None = None,
        k: int | None = 10,
        filter: M.SearchFilter | dict[str, Any] | None = None,
        rerank: bool | None = None,
        candidate_k: int | None = None,
        rerank_k: int | None = None,
        ef_search: int | None = None,
        hybrid: bool | None = None,
        group_by: Literal["document"] | None = None,
        max_per_doc: int | None = None,
        related_to: str | None = None,
        hops: int | None = None,
        fanout: int | None = None,
        novel_only: bool | None = None,
        diversity: float | None = None,
        context_budget: M.ContextBudget | dict[str, Any] | None = None,
        min_score: float | None = None,
        min_score_on: Literal["score", "rerank_score"] | None = None,
        recency: M.RecencyBoost | dict[str, Any] | None = None,
        coalesce: bool = True,
        cache: bool = True,
    ) -> list[M.SearchResult]:
        """Hybrid search. Pass either ``query`` (text) or ``vector``.

        When ``rerank=True`` and the server has a reranker configured,
        the top-``candidate_k`` HNSW candidates are rescored with the
        cross-encoder. ``candidate_k`` defaults to ``max(4*k, 50)``;
        the server clamps to ``[k, 1000]``. ``rerank_k`` defaults to
        ``k``. Vector-only requests ignore ``rerank``. ``ef_search``
        overrides the server's default HNSW beam width for this query
        (clamped, never rejected). ``hybrid=True`` fuses dense results
        with a BM25 lexical ranking (text queries only).
        ``group_by="document"`` caps chunks per source document at
        ``max_per_doc`` (required, ``>= 1``). Use
        :meth:`search_full` to also receive the response envelope.
        """
        resp = await self.search_full(
            tenant_id,
            index_id,
            query=query,
            vector=vector,
            vector_b64=vector_b64,
            k=k,
            filter=filter,
            rerank=rerank,
            candidate_k=candidate_k,
            rerank_k=rerank_k,
            ef_search=ef_search,
            hybrid=hybrid,
            group_by=group_by,
            max_per_doc=max_per_doc,
            related_to=related_to,
            hops=hops,
            fanout=fanout,
            novel_only=novel_only,
            diversity=diversity,
            context_budget=context_budget,
            min_score=min_score,
            min_score_on=min_score_on,
            recency=recency,
            coalesce=coalesce,
            cache=cache,
        )
        return resp.results

    async def search_full(
        self,
        tenant_id: str,
        index_id: str,
        *,
        query: str | None = None,
        vector: list[float] | None = None,
        vector_b64: str | None = None,
        k: int | None = 10,
        filter: M.SearchFilter | dict[str, Any] | None = None,
        rerank: bool | None = None,
        candidate_k: int | None = None,
        rerank_k: int | None = None,
        ef_search: int | None = None,
        hybrid: bool | None = None,
        group_by: Literal["document"] | None = None,
        max_per_doc: int | None = None,
        related_to: str | None = None,
        hops: int | None = None,
        fanout: int | None = None,
        novel_only: bool | None = None,
        diversity: float | None = None,
        context_budget: M.ContextBudget | dict[str, Any] | None = None,
        min_score: float | None = None,
        min_score_on: Literal["score", "rerank_score"] | None = None,
        recency: M.RecencyBoost | dict[str, Any] | None = None,
        coalesce: bool = True,
        cache: bool = True,
    ) -> M.SearchResponse:
        """Like :meth:`search` but returns the full response envelope.

        See :meth:`graphann.client.Client.search_full` — on sharded
        cluster deployments the envelope carries ``partial`` /
        ``shards_total`` / ``shards_ok`` / ``degraded_shards``; they
        stay ``None`` everywhere else.
        """
        if query is None and vector is None and vector_b64 is None and not related_to:
            raise ValueError(
                "search requires query, vector, vector_b64 or related_to (query or vector required)"
            )
        body = M.SearchRequest(
            query=query,
            vector=vector,
            vector_b64=vector_b64,
            k=k,
            filter=_coerce_filter(filter),
            rerank=rerank,
            candidate_k=candidate_k,
            rerank_k=rerank_k,
            ef_search=ef_search,
            hybrid=hybrid,
            group_by=group_by,
            max_per_doc=max_per_doc,
            related_to=related_to,
            hops=hops,
            fanout=fanout,
            novel_only=novel_only,
            diversity=diversity,
            context_budget=_coerce(M.ContextBudget, context_budget),
            min_score=min_score,
            min_score_on=min_score_on,
            recency=_coerce(M.RecencyBoost, recency),
        )
        data = await self._request(
            "POST",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/search",
            body=self._dump(body),
            read_only=True,
            cacheable=cache,
            coalesce=coalesce,
        )
        return self._validate(M.SearchResponse, data)

    async def batch_search(
        self,
        tenant_id: str,
        index_id: str,
        queries: Iterable[M.SearchRequest | dict[str, Any]],
    ) -> M.BatchSearchResponse:
        """``POST .../search/batch``. See
        :meth:`graphann.client.Client.batch_search`.

        ``recency`` is refused in a batch: the server answers 400 for the
        whole batch. When an entry has ``error`` set, its ``results`` is
        null or absent.
        """
        payload: list[dict[str, Any]] = []
        for q in queries:
            if isinstance(q, M.SearchRequest):
                payload.append(q.model_dump(mode="json", exclude_none=True))
            elif isinstance(q, dict):
                payload.append(
                    M.SearchRequest.model_validate(q).model_dump(
                        mode="json", exclude_none=True
                    )
                )
            else:
                raise TypeError(f"unsupported query type: {type(q).__name__}")
        data = await self._request(
            "POST",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/search/batch",
            body={"queries": payload},
            read_only=True,
        )
        return self._validate(M.BatchSearchResponse, data)

    async def upsert_resource(
        self,
        tenant_id: str,
        index_id: str,
        resource_id: str,
        text: str,
        *,
        metadata: dict[str, str] | None = None,
        external_id: str | None = None,
        repo_id: str | None = None,
        file_path: str | None = None,
        commit_sha: str | None = None,
        source_type: str | None = None,
        owner_user_id: str | None = None,
        title: str | None = None,
        url: str | None = None,
    ) -> M.UpsertResourceResponse:
        """``PUT /v1/tenants/{tid}/indexes/{iid}/resources/{resID}``.

        Atomically creates or replaces all chunks for ``resource_id``.
        Returns operation="create" on first upsert, "update" on subsequent ones.
        """
        body = self._dump(
            M.UpsertResourceRequest(
                text=text,
                metadata=metadata,
                external_id=external_id,
                repo_id=repo_id,
                file_path=file_path,
                commit_sha=commit_sha,
                source_type=source_type,
                owner_user_id=owner_user_id,
                title=title,
                url=url,
            )
        )
        data = await self._request(
            "PUT",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/resources/{path_segment(resource_id)}",
            body=body,
        )

        return self._validate(M.UpsertResourceResponse, data)

    # ------------------------------------------------------------------
    # Org-level
    # ------------------------------------------------------------------

    async def sync_documents(
        self,
        org_id: str,
        *,
        user_id: str,
        source_type: str,
        shared: bool,
        documents: Iterable[M.OrgSyncDocument | dict[str, Any]],
    ) -> M.OrgSyncResponse:
        payload_docs: list[dict[str, Any]] = []
        for doc in documents:
            if isinstance(doc, M.OrgSyncDocument):
                payload_docs.append(doc.model_dump(mode="json", exclude_none=True))
            elif isinstance(doc, dict):
                model = M.OrgSyncDocument.model_validate(doc)
                payload_docs.append(model.model_dump(mode="json", exclude_none=True))
            else:
                raise TypeError(f"unsupported document type: {type(doc).__name__}")
        body = {
            "user_id": user_id,
            "source_type": source_type,
            "shared": shared,
            "documents": payload_docs,
        }
        data = await self._request(
            "POST", f"/v1/orgs/{path_segment(org_id)}/documents", body=body
        )

        return self._validate(M.OrgSyncResponse, data)

    async def multi_search(
        self,
        org_id: str,
        user_id: str,
        query: str,
        *,
        k: int | None = None,
        sources: list[str] | None = None,
        ef_search: int | None = None,
        include_text: bool | None = None,
        start_time: int | None = None,
        end_time: int | None = None,
        distance_threshold: float | None = None,
        coalesce: bool = True,
        cache: bool = True,
    ) -> M.MultiSearchResponse:
        body = M.MultiSearchRequest(
            query=query,
            k=k,
            sources=sources,
            ef_search=ef_search,
            include_text=include_text,
            start_time=start_time,
            end_time=end_time,
            distance_threshold=distance_threshold,
        )
        data = await self._request(
            "POST",
            f"/v1/orgs/{path_segment(org_id)}/users/{path_segment(user_id)}/search",
            body=self._dump(body),
            read_only=True,
            cacheable=cache,
            coalesce=coalesce,
        )
        return self._validate(M.MultiSearchResponse, data)

    async def list_user_indexes(self, org_id: str, user_id: str) -> M.OrgIndexList:
        data = await self._request(
            "GET",
            f"/v1/orgs/{path_segment(org_id)}/users/{path_segment(user_id)}/indexes",
            cacheable=True,
        )
        return self._validate(M.OrgIndexList, data)

    async def list_shared_indexes(self, org_id: str) -> M.OrgIndexList:
        data = await self._request(
            "GET", f"/v1/orgs/{path_segment(org_id)}/shared/indexes", cacheable=True
        )
        return self._validate(M.OrgIndexList, data)

    # ==================================================================
    # Hot model switching / jobs
    # ==================================================================

    async def switch_embedding_model(
        self,
        tenant_id: str,
        index_id: str,
        *,
        embedding_backend: str,
        model: str,
        dimension: int,
        endpoint_override: str | None = None,
        api_key: str | None = None,
    ) -> M.HotModelSwitchResponse:
        body = self._dump(
            M.HotModelSwitchRequest(
                embedding_backend=embedding_backend,  # type: ignore[arg-type]
                model=model,
                dimension=dimension,
                endpoint_override=endpoint_override,
                api_key=api_key,
            )
        )
        data = await self._request(
            "PATCH",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/embedding-model",
            body=body,
        )

        return self._validate(M.HotModelSwitchResponse, data)

    async def get_job(self, job_id: str) -> M.Job:
        data = await self._request("GET", f"/v1/jobs/{path_segment(job_id)}")
        return self._validate(M.Job, data)

    def list_jobs(
        self,
        tenant_id: str | None = None,
        *,
        status: str | None = None,
        page_size: int | None = None,
    ) -> AsyncPageIterator[M.Job]:
        path = (
            f"/v1/tenants/{path_segment(tenant_id)}/jobs"
            if tenant_id is not None
            else "/v1/jobs"
        )

        async def fetch(cursor: str | None) -> tuple[list[M.Job], str | None]:
            params: dict[str, Any] = {}
            if status:
                params["status"] = status
            if page_size:
                params["limit"] = page_size
            if cursor:
                params["cursor"] = cursor
            data = await self._request("GET", path, params=params)
            page = self._validate(M.JobList, data)
            return list(page.jobs), page.next_cursor

        return AsyncPageIterator(fetch)

    async def list_cluster_jobs(
        self,
        *,
        status: str | None = None,
        limit: int | None = None,
    ) -> M.ClusterJobList:
        """List the jobs of every cluster node, newest first.

        The server refuses a cursor with this scope, so the call returns one
        page. A node that does not answer is in ``nodes_down`` and the result is
        ``partial``.
        """
        params: dict[str, Any] = {"scope": "cluster"}
        if status:
            params["status"] = status
        if limit:
            params["limit"] = limit
        data = await self._request("GET", "/v1/jobs", params=params)
        return self._validate(M.ClusterJobList, data)

    # ==================================================================
    # Cluster
    # ==================================================================

    async def get_cluster_nodes(self) -> M.ClusterNodeList:
        data = await self._request("GET", "/v1/cluster/nodes", cacheable=True)
        return self._validate(M.ClusterNodeList, data)

    async def get_cluster_shards(self) -> M.ClusterShardList:
        data = await self._request("GET", "/v1/cluster/shards", cacheable=True)
        return self._validate(M.ClusterShardList, data)

    async def get_cluster_health(self) -> M.ClusterHealth:
        data = await self._request("GET", "/v1/cluster/health")
        return self._validate(M.ClusterHealth, data)

    # ==================================================================
    # LLM settings
    # ==================================================================

    async def get_llm_settings(self, org_id: str) -> M.LLMSettings:
        """``GET /v1/orgs/{orgID}/llm-settings`` (api_key returned masked)."""
        data = await self._request(
            "GET", f"/v1/orgs/{path_segment(org_id)}/llm-settings", cacheable=True
        )
        return self._validate(M.LLMSettings, data)

    async def update_llm_settings(
        self, org_id: str, settings: M.LLMSettings | dict[str, Any]
    ) -> M.LLMSettings:
        """``PATCH /v1/orgs/{orgID}/llm-settings`` — partial-merge update.

        Only fields present in ``settings`` are overwritten. Server returns
        the merged settings with ``api_key`` masked.
        """
        if isinstance(settings, dict):
            settings = M.LLMSettings.model_validate(settings)
        body = settings.model_dump(mode="json", exclude_none=True)
        data = await self._request(
            "PATCH", f"/v1/orgs/{path_segment(org_id)}/llm-settings", body=body
        )

        return self._validate(M.LLMSettings, data)

    async def delete_llm_settings(self, org_id: str) -> dict[str, Any]:
        """``DELETE /v1/orgs/{orgID}/llm-settings`` — reset to defaults."""
        data = await self._request(
            "DELETE", f"/v1/orgs/{path_segment(org_id)}/llm-settings"
        )

        return data if isinstance(data, dict) else {}

    # ==================================================================
    # API keys
    # ==================================================================

    async def create_api_key(
        self,
        tenant_id: str,
        *,
        name: str,
        user_id: str,
        role: Literal["admin", "editor", "viewer"] | None = None,
    ) -> M.ApiKey:
        """``POST /v1/tenants/{tenantID}/api-keys``. See
        :meth:`graphann.client.Client.create_api_key`."""
        body = self._dump(M.CreateApiKeyRequest(user_id=user_id, name=name, role=role))
        data = await self._request(
            "POST", f"/v1/tenants/{path_segment(tenant_id)}/api-keys", body=body
        )
        return self._validate(M.ApiKey, data)

    async def list_api_keys(self, tenant_id: str) -> M.ApiKeyList:
        data = await self._request(
            "GET", f"/v1/tenants/{path_segment(tenant_id)}/api-keys", cacheable=True
        )
        return self._validate(M.ApiKeyList, data)

    async def revoke_api_key(self, tenant_id: str, key_id: str) -> dict[str, Any]:
        data = await self._request(
            "DELETE",
            f"/v1/tenants/{path_segment(tenant_id)}/api-keys/{path_segment(key_id)}",
        )
        return data if isinstance(data, dict) else {}

    async def delete_user(self, tenant_id: str, user_id: str) -> None:
        """``DELETE /v1/tenants/{tenantID}/users/{userID}``. See
        :meth:`graphann.client.Client.delete_user`."""
        await self._request(
            "DELETE",
            f"/v1/tenants/{path_segment(tenant_id)}/users/{path_segment(user_id)}",
        )

    # ==================================================================
    # License
    # ==================================================================

    async def get_license_status(self) -> M.LicenseStatus:
        """``GET /v1/license/status``. See
        :meth:`graphann.client.Client.get_license_status`."""
        data = await self._request("GET", "/v1/license/status")
        return self._validate(M.LicenseStatus, data)

    async def get_license_audit(
        self, *, limit: int | None = None
    ) -> list[M.LicenseAuditEvent]:
        """``GET /v1/license/audit``. See
        :meth:`graphann.client.Client.get_license_audit`."""
        params: dict[str, Any] = {}
        if limit is not None:
            params["limit"] = limit
        data = await self._request("GET", "/v1/license/audit", params=params or None)
        items = data if isinstance(data, list) else []
        return [self._validate(M.LicenseAuditEvent, item) for item in items]

    # ==================================================================
    # Admin
    # ==================================================================

    async def get_embed_space_admin(self) -> M.EmbedSpaceAdminResponse:
        """``GET /v1/admin/embed-space``. See
        :meth:`graphann.client.Client.get_embed_space_admin`."""
        data = await self._request("GET", "/v1/admin/embed-space")
        return self._validate(M.EmbedSpaceAdminResponse, data)

    async def get_api_key_status(self) -> M.APIKeyStatusResponse:
        """``GET /v1/admin/api-key-status``. See
        :meth:`graphann.client.Client.get_api_key_status`."""
        data = await self._request("GET", "/v1/admin/api-key-status")
        return self._validate(M.APIKeyStatusResponse, data)

    # ==================================================================
    # Backups
    # ==================================================================

    async def create_backup(
        self, tenant_id: str, index_id: str
    ) -> M.CreateBackupResponse:
        """``POST .../indexes/{indexID}/backups``. See
        :meth:`graphann.client.Client.create_backup`."""
        data = await self._request(
            "POST",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/backups",
        )
        return self._validate(M.CreateBackupResponse, data)

    async def list_backups(self, tenant_id: str) -> M.ListBackupsResponse:
        """``GET /v1/tenants/{tenantID}/backups``. See
        :meth:`graphann.client.Client.list_backups`."""
        data = await self._request(
            "GET", f"/v1/tenants/{path_segment(tenant_id)}/backups", cacheable=True
        )
        return self._validate(M.ListBackupsResponse, data)

    async def list_all_backups(
        self,
        *,
        tenant_id: str | None = None,
        index_id: str | None = None,
        limit: int | None = None,
        cursor: str | None = None,
    ) -> M.AdminBackupList:
        """``GET /v1/admin/backups``. See
        :meth:`graphann.client.Client.list_all_backups`."""
        data = await self._request(
            "GET",
            "/v1/admin/backups",
            params=backup_list_params(tenant_id, index_id, limit, cursor),
            cacheable=True,
        )
        return self._validate(M.AdminBackupList, data)

    async def get_backup_status(self) -> M.BackupScheduleStatus:
        """``GET /v1/admin/backups/status``. See
        :meth:`graphann.client.Client.get_backup_status`."""
        data = await self._request("GET", "/v1/admin/backups/status")
        return self._validate(M.BackupScheduleStatus, data)

    async def restore_backup(
        self,
        tenant_id: str,
        backup_id: str,
        dest_index: str,
        *,
        name: str | None = None,
        apply_later_deletes: bool = False,
    ) -> M.RestoreBackupResponse:
        """``POST .../backups/{backupID}/restore``. See
        :meth:`graphann.client.Client.restore_backup`."""
        body = self._dump(
            M.RestoreBackupRequest(
                dest_index=dest_index,
                name=name,
                # None keeps the field off the wire: older servers reject it.
                apply_later_deletes=apply_later_deletes or None,
            )
        )
        data = await self._request(
            "POST",
            f"/v1/tenants/{path_segment(tenant_id)}/backups/{path_segment(backup_id)}/restore",
            body=body,
        )

        return self._validate(M.RestoreBackupResponse, data)

    async def delete_backup(
        self, tenant_id: str, backup_id: str
    ) -> M.DeleteBackupResponse:
        """``DELETE /v1/tenants/{tenantID}/backups/{backupID}``. See
        :meth:`graphann.client.Client.delete_backup`."""
        data = await self._request(
            "DELETE",
            f"/v1/tenants/{path_segment(tenant_id)}/backups/{path_segment(backup_id)}",
        )
        return self._validate(M.DeleteBackupResponse, data)


def _coerce(model: type[T], value: T | dict[str, Any] | None) -> T | None:
    if value is None:
        return None
    if isinstance(value, model):
        return value
    return model.model_validate(value)


def _coerce_filter(
    value: M.SearchFilter | dict[str, Any] | None,
) -> M.SearchFilter | None:
    if value is None:
        return None
    if isinstance(value, M.SearchFilter):
        return value
    return M.SearchFilter.model_validate(value)
