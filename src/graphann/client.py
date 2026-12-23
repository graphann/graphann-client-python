"""Synchronous GraphANN client.

The client is built around an httpx ``Client`` with hardened defaults.
It is safe to share a single instance across threads, but callers that
spawn many threads should still use the context-manager form so the
underlying connection pool is closed deterministically.

All public methods return Pydantic models or primitives; raw JSON
responses are not exposed.
"""

from __future__ import annotations

import time
from collections.abc import Iterable, Mapping
from types import TracebackType
from typing import TYPE_CHECKING, Any, Literal, TypeVar

if TYPE_CHECKING:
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
from ._singleflight import Singleflight
from .errors import ValidationError, delete_chunks_refused
from .pagination import DocumentPages, Page, PageIterator

__all__ = ["Client"]

T = TypeVar("T", bound=BaseModel)


class Client:
    """Synchronous client for the GraphANN HTTP API.

    Parameters:
        base_url: Root URL (no trailing path). Defaults to
            ``http://localhost:38888`` for local development.
        api_key: Optional API key. Sent as ``X-API-Key`` and
            ``Authorization: Bearer``.
        tenant_id: Optional default tenant ID. Sent as ``X-Tenant-ID``.
            Tenant-scoped methods (``list_indexes``, ``search``, ...)
            still take a ``tenant_id`` argument; this default is a
            convenience for deployments where every request is for the
            same tenant.
        admin_token: Optional node admin token (server ``--admin-token``).
            Sent as ``X-GraphANN-Admin-Token``; bypasses tenant checks on
            node-level routes.
        timeout: Either an ``httpx.Timeout`` instance or ``None`` to use
            the SDK default (5s connect, 30s read/write, 5s pool).
        max_retries: Maximum retry attempts on retriable failures
            (429, 5xx, transport errors). Set to 0 to disable.
        retry_policy: Full :class:`RetryPolicy` override.
        cache_ttl: When set, search/list responses are cached for this
            many seconds.
        cache_max_entries: Cache size cap. Defaults to 256.
        gzip_threshold: Minimum body size (bytes) before requests are
            gzip-encoded. Disabled by default (0); opt in only when supported.
        metrics_hook: Optional callable invoked on each request with
            ``(name, value, labels)``.
        transport: Optional ``httpx.BaseTransport`` for tests.
        verify: TLS verification flag forwarded to httpx.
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
        transport: httpx.BaseTransport | None = None,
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

        self._singleflight = Singleflight()

        # httpx timeout normalisation: accept None, float, or Timeout.
        if isinstance(timeout, httpx.Timeout):
            httpx_timeout: httpx.Timeout = timeout
        elif isinstance(timeout, (int, float)):
            httpx_timeout = httpx.Timeout(float(timeout))
        else:
            httpx_timeout = DEFAULT_TIMEOUT

        self._http = httpx.Client(
            base_url=self.base_url,
            timeout=httpx_timeout,
            limits=DEFAULT_LIMITS,
            transport=transport,
            verify=verify,
        )

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def close(self) -> None:
        """Close the underlying connection pool."""
        self._http.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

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

    def _send(self, plan: RequestPlan) -> Any:
        """Send ``plan`` honouring retries, returning the parsed body.

        Retries are applied to:

        - HTTP 429 (rate-limited) — ``Retry-After`` is honoured. A
          ``quota_exceeded`` 429 is not retried.
        - HTTP 502, 503, 504 — same backoff schedule.
        - Transport errors (``httpx.ConnectError``, timeouts, etc.).
        """
        attempt = 0
        start = time.monotonic()
        while True:
            try:
                response = self._http.request(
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
                time.sleep(delay)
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
                # Buffer + close so the connection is released before sleep.
                response.close()
                time.sleep(delay)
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

    def _request(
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
            result = self._singleflight.call(sf_key, lambda: self._send(plan))
        else:
            result = self._send(plan)

        if self._cache is not None:
            if not read_only and method.upper() in {"POST", "PUT", "PATCH", "DELETE"}:
                self._cache.clear()
            elif cache_key is not None:
                self._cache.set(cache_key, result, generation=generation)
        return result

    @staticmethod
    def _validate(model: type[T], data: Any) -> T:
        """Validate ``data`` against ``model``, wrapping pydantic errors."""
        try:
            return model.model_validate(data)
        except _PydanticValidationError as exc:
            raise ValidationError(
                f"server response did not match {model.__name__}",
                pydantic_error=exc,
            ) from exc

    @staticmethod
    def _dump(model: BaseModel) -> dict[str, Any]:
        """Serialise a request model dropping None fields."""
        return model.model_dump(mode="json", exclude_none=True)

    # ==================================================================
    # Health
    # ==================================================================

    def health(self) -> M.Health:
        """``GET /health``."""
        return self._validate(M.Health, self._request("GET", "/health"))

    def ready(self) -> M.Health:
        """``GET /ready``."""
        return self._validate(M.Health, self._request("GET", "/ready"))

    # ==================================================================
    # Tenants
    # ==================================================================

    def list_tenants(self) -> list[M.Tenant]:
        """``GET /v1/tenants``. Returns the parsed tenant list."""
        data = self._request("GET", "/v1/tenants", cacheable=True)
        return self._validate(M.TenantList, data).tenants

    def create_tenant(self, name: str, *, id: str | None = None) -> M.Tenant:
        """``POST /v1/tenants``.

        An ``id`` that exists raises ``ConflictError``. With the node admin
        token the server returns the existing tenant instead.
        """
        body = self._dump(M.CreateTenantRequest(name=name, id=id))
        data = self._request("POST", "/v1/tenants", body=body)

        return self._validate(M.Tenant, data)

    def get_tenant(self, tenant_id: str) -> M.Tenant:
        """``GET /v1/tenants/{tenantID}``."""
        data = self._request(
            "GET", f"/v1/tenants/{path_segment(tenant_id)}", cacheable=True
        )
        return self._validate(M.Tenant, data)

    def delete_tenant(self, tenant_id: str) -> dict[str, Any]:
        """``DELETE /v1/tenants/{tenantID}``."""
        data = self._request("DELETE", f"/v1/tenants/{path_segment(tenant_id)}")

        return data if isinstance(data, dict) else {}

    # ==================================================================
    # Indexes
    # ==================================================================

    def get_tenant_quota(self, tenant_id: str) -> M.TenantQuotaResponse:
        """``GET /v1/tenants/{tenantID}/quota``.

        ``max_storage_gb == 0`` means the tenant has no quota.
        """
        data = self._request("GET", f"/v1/tenants/{path_segment(tenant_id)}/quota")
        return self._validate(M.TenantQuotaResponse, data)

    def update_tenant_quota(
        self, tenant_id: str, max_storage_gb: int
    ) -> M.TenantQuotaResponse:
        """``PUT /v1/tenants/{tenantID}/quota`` — needs the node admin token
        when the node requires one.

        ``max_storage_gb=0`` removes the quota; ingest over the quota
        answers HTTP 507 (:class:`graphann.errors.ServerError`, code
        ``insufficient_storage``).
        """
        body = self._dump(M.UpdateTenantQuotaRequest(max_storage_gb=max_storage_gb))
        data = self._request(
            "PUT", f"/v1/tenants/{path_segment(tenant_id)}/quota", body=body
        )
        return self._validate(M.TenantQuotaResponse, data)

    def list_indexes(self, tenant_id: str) -> list[M.Index]:
        data = self._request(
            "GET", f"/v1/tenants/{path_segment(tenant_id)}/indexes", cacheable=True
        )
        return self._validate(M.IndexList, data).indexes

    def create_index(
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
        """``POST /v1/tenants/{tenantID}/indexes``.

        ``chunk_size`` (64..8192 bytes) and ``chunk_overlap`` (``>= 0``,
        below ``chunk_size``) override the server chunker for this index;
        supply both or neither.

        ``reranker_*`` and ``chunker_*`` set a per-index reranker and external
        chunker (admin role). ``*_api_key_env`` is an ENV VAR NAME on the
        server, never the key. ``chunker_timeout_ms`` is in milliseconds.
        """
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
        data = self._request(
            "POST", f"/v1/tenants/{path_segment(tenant_id)}/indexes", body=body
        )

        return self._validate(M.Index, data)

    def get_index(self, tenant_id: str, index_id: str) -> M.Index:
        data = self._request(
            "GET",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}",
            cacheable=True,
        )
        return self._validate(M.Index, data)

    def update_index(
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
        """``PATCH .../indexes/{indexID}`` — partial merge; omitted
        (``None``) fields are untouched.

        Set ``compression`` to ``"scalar"``, ``"binary"``, ``"pq"``, or
        ``"recompute"`` to select a mode. Leave it ``None`` to retain the
        current setting. A compression change persists metadata only —
        no rebuild; it takes effect at the next compaction. ``approximate``
        changes propagate to a loaded live index immediately.

        The ``embedding_*`` fields set a per-index embedding backend
        override (remote backends only — ``""`` | ``"ollama"`` |
        ``"openai"``; ``""`` clears the override back to the process-wide
        embedder). ``embedding_endpoint`` is SSRF-validated server-side.
        ``embedding_api_key_env`` names an ENV VAR holding the backend key
        — never send the key itself.

        ``reranker_*`` and ``chunker_*`` as in :meth:`create_index`; ``""``
        for ``reranker_url`` or ``chunker_url`` clears that whole group.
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
        data = self._request(
            "PATCH",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}",
            body=body,
        )

        return self._validate(M.Index, data)

    def delete_index(self, tenant_id: str, index_id: str) -> None:
        self._request(
            "DELETE",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}",
        )

    def get_index_status(self, tenant_id: str, index_id: str) -> M.IndexStatus:
        data = self._request(
            "GET",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/status",
        )
        return self._validate(M.IndexStatus, data)

    def get_live_stats(self, tenant_id: str, index_id: str) -> M.LiveIndexStats:
        data = self._request(
            "GET",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/live-stats",
        )
        return self._validate(M.LiveIndexStats, data)

    def compact_index(self, tenant_id: str, index_id: str) -> dict[str, Any]:
        """``POST .../compact``.

        Compaction runs asynchronously server-side; the 200 ack carries
        ``{"index_id", "status": "compacting", "message"}`` plus an optional
        ``shards`` list of the shard keys queued next to the index. This
        endpoint provides no completion poll — observe progress via
        live-stats. Raises :class:`graphann.errors.ConflictError`
        (HTTP 409) when a compaction is already in flight — treat as
        retryable after a backoff.
        """
        data = self._request(
            "POST",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/compact",
        )
        return data if isinstance(data, dict) else {}

    def compact_all_indexes(self, tenant_id: str) -> M.CompactAllResponse:
        """``POST /v1/tenants/{tenantID}/indexes/compact-all``.

        Queues every index owned by the tenant onto the compaction
        scheduler; indexes compact one at a time. An index already
        queued or in flight is reported in ``skipped`` rather than
        re-queued. Raises :class:`graphann.errors.ConflictError` (HTTP
        409) if the server has no compaction scheduler wired. Track
        progress via :meth:`list_jobs`.
        """
        data = self._request(
            "POST", f"/v1/tenants/{path_segment(tenant_id)}/indexes/compact-all"
        )

        return self._validate(M.CompactAllResponse, data)

    def flush_index(self, tenant_id: str, index_id: str) -> M.FlushResponse:
        """``POST .../flush`` — persist the live index's in-memory delta.

        Pairs with the ``defer_save`` / ``bulk`` ingest options: any
        pending bulk-deferred HNSW graph is built once (concurrently)
        inside the flush and persisted with it. Safe to call on a clean
        index (no-op-ish rewrite).
        """
        data = self._request(
            "POST",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/flush",
        )

        return self._validate(M.FlushResponse, data)

    def rebuild_graph(self, tenant_id: str, index_id: str) -> M.RebuildGraphResponse:
        """``POST .../rebuild-graph`` — in-place delta-HNSW rebuild.

        Migration endpoint for indexes ingested before the 2026-06
        neighbor-selection fix (fragmented live graphs capping recall).
        Raises :class:`graphann.errors.ConflictError` (HTTP 409) while a
        compaction is in progress.
        """
        data = self._request(
            "POST",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/rebuild-graph",
        )

        return self._validate(M.RebuildGraphResponse, data)

    def clear_index(self, tenant_id: str, index_id: str) -> dict[str, Any]:
        data = self._request(
            "POST",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/clear",
        )

        return data if isinstance(data, dict) else {}

    # ==================================================================
    # Documents
    # ==================================================================

    @staticmethod
    def _document_payload(
        documents: Iterable[M.DocumentInput | dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Coerce mixed input (models or dicts) into JSON dicts."""
        out: list[dict[str, Any]] = []
        for doc in documents:
            if isinstance(doc, M.DocumentInput):
                out.append(doc.model_dump(mode="json", exclude_none=True))
            elif isinstance(doc, dict):
                # Validate via model to surface schema errors early.
                model = M.DocumentInput.model_validate(doc)
                out.append(model.model_dump(mode="json", exclude_none=True))
            else:
                raise TypeError(f"unsupported document type: {type(doc).__name__}")
        return out

    def add_documents(
        self,
        tenant_id: str,
        index_id: str,
        documents: Iterable[M.DocumentInput | dict[str, Any]],
        *,
        defer_save: bool | None = None,
        bulk: bool | None = None,
    ) -> M.AddDocumentsResponse:
        """``POST /v1/tenants/{tenantID}/indexes/{indexID}/documents``.

        Documents may carry a precomputed ``vector`` to skip server-side
        embedding — but it is all-or-nothing per batch: mixing vector and
        non-vector documents yields HTTP 400. Precomputed inserts upsert
        by external ID; the per-document ``upsert`` flag only applies on
        the text (embedding) path.

        :param defer_save: Skip the per-batch full-delta save. Data stays
            in memory (index dirty) but is still searchable; persist with
            :meth:`flush_index`.
        :param bulk: Implies ``defer_save`` and additionally defers the
            per-document HNSW insert — the delta graph is built once,
            concurrently, at flush time. Bulk-ingested data is not
            searchable until the graph is built; as a safety net the
            first search against a pending build triggers it
            (build-on-read).

        Both default to ``None`` (omitted), preserving the server's
        per-batch, immediately-searchable behavior. The response's
        ``external_ids`` is populated only when the server minted IDs
        (sharded ingest of id-less documents) — persist those as the
        durable document IDs. Note the 16 MB request-body cap, which
        limits precomputed batches to roughly 1700 documents.
        """
        payload: dict[str, Any] = {"documents": self._document_payload(documents)}
        if defer_save is not None:
            payload["defer_save"] = defer_save
        if bulk is not None:
            payload["bulk"] = bulk
        data = self._request(
            "POST",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/documents",
            body=payload,
        )

        return self._validate(M.AddDocumentsResponse, data)

    def import_documents(
        self,
        tenant_id: str,
        index_id: str,
        documents: Iterable[M.DocumentInput | dict[str, Any]],
    ) -> M.ImportDocumentsResponse:
        """``POST .../import`` — async ingest with auto-processing."""
        payload = {"documents": self._document_payload(documents)}
        data = self._request(
            "POST",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/import",
            body=payload,
        )

        return self._validate(M.ImportDocumentsResponse, data)

    def get_pending_status(self, tenant_id: str, index_id: str) -> M.PendingStatus:
        data = self._request(
            "GET",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/pending",
        )
        return self._validate(M.PendingStatus, data)

    def process_pending(
        self, tenant_id: str, index_id: str
    ) -> M.ProcessPendingResponse:
        data = self._request(
            "POST",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/process",
        )

        return self._validate(M.ProcessPendingResponse, data)

    def clear_pending(self, tenant_id: str, index_id: str) -> dict[str, Any]:
        data = self._request(
            "DELETE",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/pending",
        )
        return data if isinstance(data, dict) else {}

    def get_document(
        self, tenant_id: str, index_id: str, document_id: int | str
    ) -> M.Document:
        """``GET .../documents/{docID}``. The integer document ID is for display.

        The server raises ``ConflictError`` (409) when several documents have
        the ID, and always on an index with more than one shard. Use
        ``list_documents(prefix=...)`` with the external ID.
        """
        data = self._request(
            "GET",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/documents/{path_segment(document_id)}",
        )
        return self._validate(M.Document, data)

    def delete_document(
        self, tenant_id: str, index_id: str, document_id: int | str
    ) -> dict[str, Any]:
        """``DELETE .../documents/{docID}``. The integer document ID is for display.

        The server raises ``ConflictError`` (409) and deletes nothing when
        several documents have the ID, and always on an index with more than
        one shard. Use :meth:`bulk_delete_by_external_ids`.
        """
        data = self._request(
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
    ) -> PageIterator[M.DocumentListEntry]:
        """Iterate documents by external-id prefix.

        Returns a :class:`PageIterator` so callers can write ``for page
        in client.list_documents(...): ...``.

        On an index with more than one shard, ``page.shards`` tells whether
        the page lacks the documents of a shard. A later page returns them, so
        a listing that reaches its end is complete. From the first partial
        page on, the iterator keeps the returned IDs in memory and drops an ID
        that comes again.
        """
        pages = DocumentPages()

        def fetch(cursor: str | None) -> Page[M.DocumentListEntry]:
            params: dict[str, Any] = {"limit": page_size}
            if prefix:
                params["prefix"] = prefix
            if cursor:
                params["cursor"] = cursor
            data = self._request(
                "GET",
                f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/documents",
                params=params,
            )
            return pages.page(self._validate(M.DocumentListPage, data), cursor)

        return PageIterator(fetch)

    def bulk_delete_documents(
        self, tenant_id: str, index_id: str, document_ids: list[int]
    ) -> M.BulkDeleteResponse:
        """``DELETE .../documents`` by integer document IDs.

        Each ID has the limits of :meth:`delete_document`: the server raises
        ``ConflictError`` (409) and deletes nothing when one ID names several
        documents or the index has more than one shard. Use
        :meth:`bulk_delete_by_external_ids`.
        """
        body = self._dump(M.BulkDeleteRequest(document_ids=document_ids))
        data = self._request(
            "DELETE",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/documents",
            body=body,
        )

        return self._validate(M.BulkDeleteResponse, data)

    def bulk_delete_by_external_ids(
        self, tenant_id: str, index_id: str, external_ids: list[str]
    ) -> M.BulkDeleteByExternalIdsResponse:
        body = self._dump(M.BulkDeleteByExternalIdsRequest(external_ids=external_ids))
        data = self._request(
            "DELETE",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/documents/by-external-id",
            body=body,
        )

        return self._validate(M.BulkDeleteByExternalIdsResponse, data)

    def cleanup_orphans(
        self,
        min_age: str = "",
        dry_run: bool = False,
        stale_files: bool | None = None,
    ) -> M.CleanupOrphansResponse:
        """``POST /v1/admin/cleanup-orphans`` — admin only.

        Sweeps stale compaction artifacts (``*.old`` / ``*.compact`` /
        ``*.backup`` / ``*.failed``) and pre-reembed snapshots
        (``*.pre-reembed.<timestamp>``) from every tenant's data tree.

        :param min_age: Go-style duration string controlling the
            minimum age before an artifact is eligible for removal
            (e.g. ``"1h"``, ``"24h"``, ``"30m"``). Empty string ``""``
            uses the server default (1h). The server enforces a
            5-minute floor — passing a smaller positive value yields
            HTTP 400.
        :param dry_run: When ``True``, the server enumerates what
            *would* have been removed without touching disk.
        :param stale_files: Switch the stale ``.part`` / temporary file sweep
            on or off for this call. ``None`` leaves it to the server (on
            unless ``GRAPHANN_SWEEP_STALE_FILES`` turns it off). When it
            runs, the response carries ``stale_files``.
        """
        params: dict[str, str] = {}
        if min_age:
            params["min_age"] = min_age
        if dry_run:
            params["dry_run"] = "true"
        if stale_files is not None:
            params["stale_files"] = "true" if stale_files else "false"
        data = self._request("POST", "/v1/admin/cleanup-orphans", params=params or None)
        return self._validate(M.CleanupOrphansResponse, data)

    def run_index_gc(self, tenant_id: str, index_id: str) -> M.GCResponse:
        """``POST /v1/tenants/{tenantID}/indexes/{indexID}/gc``.

        Sweeps every document whose sidecar ``ExpiresAt`` has passed and
        returns the count reclaimed. Idempotent — calling twice in a row
        returns 0 the second time.
        """
        data = self._request(
            "POST",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/gc",
        )
        return self._validate(M.GCResponse, data)

    def run_admin_gc(self) -> M.GCResponse:
        """``POST /v1/admin/gc`` — sweep expired documents across every
        loaded index in one shot. Admin only."""
        data = self._request("POST", "/v1/admin/gc")
        return self._validate(M.GCResponse, data)

    # ==================================================================
    # Chunks
    # ==================================================================

    def get_chunk(self, tenant_id: str, index_id: str, chunk_id: int | str) -> M.Chunk:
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
        data = self._request(
            "GET",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/chunks/{path_segment(chunk_id)}",
        )
        return self._validate(M.Chunk, data)

    def delete_chunk(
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
        data = self._request(
            "DELETE",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/chunks/{path_segment(chunk_uuid)}",
        )
        return self._validate(M.DeleteChunksResponse, data)

    def delete_chunks(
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

    def search(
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

        When ``rerank=True`` and the server has a reranker configured
        (via ``--reranker-url``), the top-``candidate_k`` HNSW
        candidates are rescored with the cross-encoder and the
        top-``rerank_k`` (or top-``k``) by reranker score is returned.
        ``candidate_k`` defaults to ``max(4*k, 50)``; the server clamps
        to ``[k, 1000]``. ``rerank_k`` defaults to ``k``. No-op on
        servers without a reranker — safe to set unconditionally.

        Vector-only requests ignore ``rerank`` (cross-encoders need
        the raw query text).

        ``ef_search`` overrides the server's default HNSW beam width
        (``--search-ef``, default 64) for this query only. The server
        clamps rather than rejects: negative → default, > 2000 → 2000.
        Binary / PQ flat-scan modes ignore it.

        ``group_by="document"`` caps chunks per source document at
        ``max_per_doc`` (required, ``>= 1``); not supported on sharded
        indexes.

        ``related_to=<external doc ID>`` runs a related search from a stored
        document (no ``query``/``vector``); ``hops`` (1-3), ``fanout`` (1-50),
        ``novel_only`` and ``diversity`` (0-1) shape a related walk, whose
        results carry ``path``, ``support`` and ``direct_score``.

        ``context_budget`` (``{"tokens": N}``) returns the passages of the
        pool that fit the budget; each result gains ``tokens`` and ``cite``.
        ``min_score`` with ``min_score_on`` (``"score"`` or ``"rerank_score"``)
        drops weak results. ``recency`` (``field``, ``half_life``, ``weight``)
        boosts fresh documents. ``answerable``, ``min_score_applied``,
        ``recency_applied`` and ``context`` are on the envelope: use
        :meth:`search_full` to read them.

        Use :meth:`search_full` to also receive the response envelope
        (sharded-search metadata such as ``partial``).
        """
        return self.search_full(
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
        ).results

    def search_full(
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

        On sharded cluster deployments (index ``shard_count > 1``) the
        envelope additionally carries ``partial`` / ``shards_total`` /
        ``shards_ok`` and — when non-empty — ``degraded_shards``. Those
        fields stay ``None`` on other deployments.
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
        data = self._request(
            "POST",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/search",
            body=self._dump(body),
            read_only=True,
            cacheable=cache,
            coalesce=coalesce,
        )
        return self._validate(M.SearchResponse, data)

    def batch_search(
        self,
        tenant_id: str,
        index_id: str,
        queries: Iterable[M.SearchRequest | dict[str, Any]],
    ) -> M.BatchSearchResponse:
        """``POST .../search/batch`` — up to 128 independent queries in one request.

        Each entry in ``queries`` is a full :class:`~graphann.models.SearchRequest`
        (text or vector, filters, rerank, hybrid — anything valid on
        :meth:`search` is valid here). One failing query does not fail the
        batch: its slot in the response carries ``error`` instead of
        ``results``/``total``. Intended for offline/pipeline callers; the
        result cache used by :meth:`search` does not apply here.

        ``recency`` is refused in a batch: the server answers 400 for the whole batch. When an entry has ``error`` set, its ``results`` is empty.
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
        data = self._request(
            "POST",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/search/batch",
            body={"queries": payload},
            read_only=True,
        )
        return self._validate(M.BatchSearchResponse, data)

    def upsert_resource(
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
        data = self._request(
            "PUT",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/resources/{path_segment(resource_id)}",
            body=body,
        )

        return self._validate(M.UpsertResourceResponse, data)

    # ------------------------------------------------------------------
    # Org-level
    # ------------------------------------------------------------------

    def sync_documents(
        self,
        org_id: str,
        *,
        user_id: str,
        source_type: str,
        shared: bool,
        documents: Iterable[M.OrgSyncDocument | dict[str, Any]],
    ) -> M.OrgSyncResponse:
        """``POST /v1/orgs/{orgID}/documents`` — org-level sync."""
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
        data = self._request(
            "POST", f"/v1/orgs/{path_segment(org_id)}/documents", body=body
        )

        return self._validate(M.OrgSyncResponse, data)

    def multi_search(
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
        data = self._request(
            "POST",
            f"/v1/orgs/{path_segment(org_id)}/users/{path_segment(user_id)}/search",
            body=self._dump(body),
            read_only=True,
            cacheable=cache,
            coalesce=coalesce,
        )
        return self._validate(M.MultiSearchResponse, data)

    def list_user_indexes(self, org_id: str, user_id: str) -> M.OrgIndexList:
        data = self._request(
            "GET",
            f"/v1/orgs/{path_segment(org_id)}/users/{path_segment(user_id)}/indexes",
            cacheable=True,
        )
        return self._validate(M.OrgIndexList, data)

    def list_shared_indexes(self, org_id: str) -> M.OrgIndexList:
        data = self._request(
            "GET", f"/v1/orgs/{path_segment(org_id)}/shared/indexes", cacheable=True
        )
        return self._validate(M.OrgIndexList, data)

    # ==================================================================
    # Hot model switching / jobs
    # ==================================================================

    def switch_embedding_model(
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
        """``PATCH /v1/tenants/{tenantID}/indexes/{indexID}/embedding-model``."""
        body = self._dump(
            M.HotModelSwitchRequest(
                embedding_backend=embedding_backend,  # type: ignore[arg-type]
                model=model,
                dimension=dimension,
                endpoint_override=endpoint_override,
                api_key=api_key,
            )
        )
        data = self._request(
            "PATCH",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/embedding-model",
            body=body,
        )

        return self._validate(M.HotModelSwitchResponse, data)

    def get_job(self, job_id: str) -> M.Job:
        data = self._request("GET", f"/v1/jobs/{path_segment(job_id)}")
        return self._validate(M.Job, data)

    def list_jobs(
        self,
        tenant_id: str | None = None,
        *,
        status: str | None = None,
        page_size: int | None = None,
    ) -> PageIterator[M.Job]:
        path = (
            f"/v1/tenants/{path_segment(tenant_id)}/jobs"
            if tenant_id is not None
            else "/v1/jobs"
        )

        def fetch(cursor: str | None) -> tuple[list[M.Job], str | None]:
            params: dict[str, Any] = {}
            if status:
                params["status"] = status
            if page_size:
                params["limit"] = page_size
            if cursor:
                params["cursor"] = cursor
            data = self._request("GET", path, params=params)
            page = self._validate(M.JobList, data)
            return list(page.jobs), page.next_cursor

        return PageIterator(fetch)

    def list_cluster_jobs(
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
        data = self._request("GET", "/v1/jobs", params=params)
        return self._validate(M.ClusterJobList, data)

    # ==================================================================
    # Cluster
    # ==================================================================

    def get_cluster_nodes(self) -> M.ClusterNodeList:
        data = self._request("GET", "/v1/cluster/nodes", cacheable=True)
        return self._validate(M.ClusterNodeList, data)

    def get_cluster_shards(self) -> M.ClusterShardList:
        data = self._request("GET", "/v1/cluster/shards", cacheable=True)
        return self._validate(M.ClusterShardList, data)

    def get_cluster_health(self) -> M.ClusterHealth:
        data = self._request("GET", "/v1/cluster/health")
        return self._validate(M.ClusterHealth, data)

    # ==================================================================
    # LLM settings
    # ==================================================================

    def get_llm_settings(self, org_id: str) -> M.LLMSettings:
        """``GET /v1/orgs/{orgID}/llm-settings`` (api_key returned masked)."""
        data = self._request(
            "GET", f"/v1/orgs/{path_segment(org_id)}/llm-settings", cacheable=True
        )
        return self._validate(M.LLMSettings, data)

    def update_llm_settings(
        self, org_id: str, settings: M.LLMSettings | dict[str, Any]
    ) -> M.LLMSettings:
        """``PATCH /v1/orgs/{orgID}/llm-settings`` — partial-merge update.

        Only fields present in ``settings`` are overwritten; omitted fields
        keep their server-side values. Returns the merged settings with
        ``api_key`` masked.
        """
        if isinstance(settings, dict):
            settings = M.LLMSettings.model_validate(settings)
        body = settings.model_dump(mode="json", exclude_none=True)
        data = self._request(
            "PATCH", f"/v1/orgs/{path_segment(org_id)}/llm-settings", body=body
        )

        return self._validate(M.LLMSettings, data)

    def delete_llm_settings(self, org_id: str) -> dict[str, Any]:
        """``DELETE /v1/orgs/{orgID}/llm-settings`` — reset to defaults."""
        data = self._request("DELETE", f"/v1/orgs/{path_segment(org_id)}/llm-settings")

        return data if isinstance(data, dict) else {}

    # ==================================================================
    # API keys
    # ==================================================================

    def create_api_key(
        self,
        tenant_id: str,
        *,
        name: str,
        user_id: str,
        role: Literal["admin", "editor", "viewer"] | None = None,
    ) -> M.ApiKey:
        """``POST /v1/tenants/{tenantID}/api-keys``.

        ``role`` is required when ``user_id`` names no existing user, and
        must equal that user's role when it does. Once a tenant has a key,
        only an admin key of that tenant can create or revoke keys.
        """
        body = self._dump(M.CreateApiKeyRequest(user_id=user_id, name=name, role=role))
        data = self._request(
            "POST", f"/v1/tenants/{path_segment(tenant_id)}/api-keys", body=body
        )
        return self._validate(M.ApiKey, data)

    def list_api_keys(self, tenant_id: str) -> M.ApiKeyList:
        data = self._request(
            "GET", f"/v1/tenants/{path_segment(tenant_id)}/api-keys", cacheable=True
        )
        return self._validate(M.ApiKeyList, data)

    def revoke_api_key(self, tenant_id: str, key_id: str) -> dict[str, Any]:
        data = self._request(
            "DELETE",
            f"/v1/tenants/{path_segment(tenant_id)}/api-keys/{path_segment(key_id)}",
        )
        return data if isinstance(data, dict) else {}

    def delete_user(self, tenant_id: str, user_id: str) -> None:
        """``DELETE /v1/tenants/{tenantID}/users/{userID}`` — admin only.

        Removes the user record and every API key of the user. Returns nothing
        on HTTP 204. Raises :class:`graphann.errors.NotFoundError` when the
        tenant holds no record and no key of the user. On HTTP 503 the
        :class:`graphann.errors.ServerError` carries ``retry_after``, and a
        retry finishes the delete.
        """
        self._request(
            "DELETE",
            f"/v1/tenants/{path_segment(tenant_id)}/users/{path_segment(user_id)}",
        )

    # ==================================================================
    # License
    # ==================================================================

    def get_license_status(self) -> M.LicenseStatus:
        """``GET /v1/license/status``. Unauthenticated, like ``/health``.

        Only mounted when the server was started with a license manager
        — raises :class:`graphann.errors.NotFoundError` (HTTP 404)
        otherwise.
        """
        data = self._request("GET", "/v1/license/status")
        return self._validate(M.LicenseStatus, data)

    def get_license_audit(
        self, *, limit: int | None = None
    ) -> list[M.LicenseAuditEvent]:
        """``GET /v1/license/audit`` — this node's license state-transition
        history, newest first. ``limit`` is clamped server-side to 1000."""
        params: dict[str, Any] = {}
        if limit is not None:
            params["limit"] = limit
        data = self._request("GET", "/v1/license/audit", params=params or None)
        items = data if isinstance(data, list) else []
        return [self._validate(M.LicenseAuditEvent, item) for item in items]

    # ==================================================================
    # Admin
    # ==================================================================

    def get_embed_space_admin(self) -> M.EmbedSpaceAdminResponse:
        """``GET /v1/admin/embed-space`` — admin only.

        Fleet-wide embedding-space observability: one row per catalog
        index (cold indexes included, peeked from their on-disk header
        without loading).
        """
        data = self._request("GET", "/v1/admin/embed-space")
        return self._validate(M.EmbedSpaceAdminResponse, data)

    def get_api_key_status(self) -> M.APIKeyStatusResponse:
        """``GET /v1/admin/api-key-status`` — per-tenant active-key counts
        plus the node's security posture. Never carries key material.

        Rows follow the node-wide listing scope: a node admin sees every
        tenant, a tenant caller only its own.
        """
        data = self._request("GET", "/v1/admin/api-key-status")
        return self._validate(M.APIKeyStatusResponse, data)

    # ==================================================================
    # Backups
    # ==================================================================

    def create_backup(self, tenant_id: str, index_id: str) -> M.CreateBackupResponse:
        """``POST .../indexes/{indexID}/backups`` — admin only.

        Snapshots the index into the server's configured backup storage
        (``--backup-dir`` or ``--backup-s3-bucket``). Raises
        :class:`graphann.errors.GraphANNError` with ``status_code=501``
        when backups are registered but disabled.
        """
        data = self._request(
            "POST",
            f"/v1/tenants/{path_segment(tenant_id)}/indexes/{path_segment(index_id)}/backups",
        )
        return self._validate(M.CreateBackupResponse, data)

    def list_backups(self, tenant_id: str) -> M.ListBackupsResponse:
        """``GET /v1/tenants/{tenantID}/backups`` — admin only.

        Note: ``BackupSummary`` fields are Go-cased (``ID``, ``TenantID``,
        ``IndexID``, ``CreatedAt``, ``TotalSize``, ``NumChunks``) — the
        server has no JSON tags on this struct, unlike the rest of the API.
        """
        data = self._request(
            "GET", f"/v1/tenants/{path_segment(tenant_id)}/backups", cacheable=True
        )
        return self._validate(M.ListBackupsResponse, data)

    def list_all_backups(
        self,
        *,
        tenant_id: str | None = None,
        index_id: str | None = None,
        limit: int | None = None,
        cursor: str | None = None,
    ) -> M.AdminBackupList:
        """``GET /v1/admin/backups`` — one page of backups across tenants.

        Admin only; the route exists only when the server runs with
        ``--backup-dir`` or ``--backup-s3-bucket``. Ordered newest first. Pass the previous page's
        ``next_cursor`` as ``cursor`` to continue; an empty ``next_cursor``
        marks the last page. ``limit`` is 1..1000 (server default 200).
        A tenant-authenticated caller sees only its own tenant.
        """
        data = self._request(
            "GET",
            "/v1/admin/backups",
            params=backup_list_params(tenant_id, index_id, limit, cursor),
            cacheable=True,
        )
        return self._validate(M.AdminBackupList, data)

    def get_backup_status(self) -> M.BackupScheduleStatus:
        """``GET /v1/admin/backups/status`` — scheduled-backup loop state.

        Admin only; the route exists only when the server runs with
        ``--backup-dir`` or ``--backup-s3-bucket``. ``enabled`` is ``False`` when no
        ``--backup-cron`` schedule is configured.
        """
        data = self._request("GET", "/v1/admin/backups/status")
        return self._validate(M.BackupScheduleStatus, data)

    def restore_backup(
        self,
        tenant_id: str,
        backup_id: str,
        dest_index: str,
        *,
        name: str | None = None,
        apply_later_deletes: bool = False,
    ) -> M.RestoreBackupResponse:
        """``POST /v1/tenants/{tenantID}/backups/{backupID}/restore`` — admin only.

        Restores into ``dest_index`` within the given tenant; the
        destination directory must be empty. ``backup_id`` is
        percent-encoded (it contains slashes). ``name`` is the restored
        index's display name (server default: ``"<source name> (restored)"``).
        ``apply_later_deletes`` also removes from the restored index the
        document IDs that the source index no longer holds. Check
        ``later_deletes`` and ``warning`` in the response: the server can
        restore without applying them.
        """
        body = self._dump(
            M.RestoreBackupRequest(
                dest_index=dest_index,
                name=name,
                # None keeps the field off the wire: older servers reject it.
                apply_later_deletes=apply_later_deletes or None,
            )
        )
        data = self._request(
            "POST",
            f"/v1/tenants/{path_segment(tenant_id)}/backups/{path_segment(backup_id)}/restore",
            body=body,
        )

        return self._validate(M.RestoreBackupResponse, data)

    def delete_backup(self, tenant_id: str, backup_id: str) -> M.DeleteBackupResponse:
        """``DELETE /v1/tenants/{tenantID}/backups/{backupID}`` — admin only.

        ``backup_id`` is percent-encoded (it contains slashes).
        """
        data = self._request(
            "DELETE",
            f"/v1/tenants/{path_segment(tenant_id)}/backups/{path_segment(backup_id)}",
        )
        return self._validate(M.DeleteBackupResponse, data)


# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------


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
