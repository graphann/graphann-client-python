"""Pydantic v2 models for every GraphANN request and response shape.

The models accept extra fields (``model_config = {"extra": "allow"}``) so
forward-compatible server changes do not break existing clients. Outbound
request bodies are strict — ``model_dump(exclude_none=True)`` is used by
the HTTP layer so optional knobs default to whatever the server picks.

Most classes here are hand-written for ergonomics (stable names, tolerant
parsing, docstrings) and are kept in sync with ``_generated.py`` by hand
when the spec drifts. The models for the backup / batch-search / license /
embed-space-admin endpoints have no hand-written counterpart, so they are
re-exported directly from the spec-generated module instead of being
duplicated by hand -- see ``_generated.py`` for their field definitions.
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any, Literal, get_origin

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationInfo,
    field_validator,
    model_validator,
)

from . import _generated as _gen
from ._generated import AdminBackupRow as AdminBackupRow
from ._generated import APIError as APIError
from ._generated import APIKeyStatusTenantRow as APIKeyStatusTenantRow
from ._generated import BackupChunkInfo as BackupChunkInfo
from ._generated import BackupMeta as BackupMeta
from ._generated import BackupScheduleStatus as BackupScheduleStatus
from ._generated import BackupSummary as BackupSummary
from ._generated import BatchSearchRequest as BatchSearchRequest
from ._generated import Code as ErrorCode
from ._generated import CompactAllSkipped as CompactAllSkipped
from ._generated import DeleteBackupResponse as DeleteBackupResponse
from ._generated import EmbedSpaceIndexRow as EmbedSpaceIndexRow
from ._generated import ExternalChunkerRequest as ExternalChunkerRequest
from ._generated import ExternalChunkerResponse as ExternalChunkerResponse
from ._generated import LicenseAuditEvent as LicenseAuditEvent
from ._generated import LicenseEntitlements as LicenseEntitlements
from ._generated import LicenseStatus as LicenseStatus
from ._generated import RestoreBackupRequest as RestoreBackupRequest
from ._generated import RestoreBackupResponse as RestoreBackupResponse
from ._generated import TenantQuotaResponse as TenantQuotaResponse
from ._generated import UpdateTenantQuotaRequest as UpdateTenantQuotaRequest

__all__ = [
    "APIError",
    "APIKeyStatusResponse",
    "APIKeyStatusTenantRow",
    "AddDocumentsResponse",
    "AdminBackupList",
    "AdminBackupRow",
    "ApiKey",
    "ApiKeyList",
    "BackupChunkInfo",
    "BackupManifest",
    "BackupMeta",
    "BackupScheduleStatus",
    "BackupSummary",
    "BatchSearchRequest",
    "BatchSearchResponse",
    "BatchSearchResult",
    "BulkDeleteByExternalIdsRequest",
    "BulkDeleteByExternalIdsResponse",
    "BulkDeleteRequest",
    "BulkDeleteResponse",
    "Chunk",
    "Citation",
    "CleanupOrphansResponse",
    "CleanupStaleFiles",
    "ClusterHealth",
    "ClusterIndexCounts",
    "ClusterJob",
    "ClusterJobList",
    "ClusterNode",
    "ClusterNodeList",
    "ClusterShard",
    "ClusterShardList",
    "CompactAllResponse",
    "CompactAllSkipped",
    "ContextBudget",
    "ContextInfo",
    "CreateApiKeyRequest",
    "CreateBackupResponse",
    "CreateIndexRequest",
    "CreateTenantRequest",
    "DeleteBackupResponse",
    "DeleteChunksResponse",
    "Document",
    "DocumentInput",
    "DocumentListEntry",
    "DocumentListPage",
    "EmbedSpaceAdminResponse",
    "EmbedSpaceIndexRow",
    "ErrorCode",
    "ExternalChunkerRequest",
    "ExternalChunkerResponse",
    "FlushResponse",
    "GCResponse",
    "Health",
    "HotModelSwitchRequest",
    "HotModelSwitchResponse",
    "ImportDocumentsResponse",
    "Index",
    "IndexList",
    "IndexStatus",
    "Job",
    "JobList",
    "LLMSettings",
    "LLMSettingsResponse",
    "LicenseAuditEvent",
    "LicenseEntitlements",
    "LicenseStatus",
    "ListBackupsResponse",
    "ListShardStatus",
    "LiveIndexStats",
    "MultiSearchRequest",
    "MultiSearchResponse",
    "MultiSearchResult",
    "OrgIndexEntry",
    "OrgIndexList",
    "OrgSyncDocument",
    "OrgSyncRequest",
    "OrgSyncResponse",
    "PendingStatus",
    "ProcessPendingResponse",
    "RebuildGraphResponse",
    "RecencyBoost",
    "RelatedHop",
    "RestoreBackupRequest",
    "RestoreBackupResponse",
    "SearchRequest",
    "SearchResponse",
    "SearchResult",
    "Tenant",
    "TenantList",
    "TenantQuotaResponse",
    "UpdateIndexRequest",
    "UpdateTenantQuotaRequest",
    "UpsertResourceRequest",
    "UpsertResourceResponse",
]


class _NullLists(BaseModel):
    """Reads ``null`` as empty for each list or dict field of a response.

    The server encodes an unset list as ``null``. A field declared ``| None``
    keeps ``None``.
    """

    @field_validator("*", mode="before")
    @classmethod
    def _null_as_empty(cls, value: Any, info: ValidationInfo) -> Any:
        if value is None and info.field_name is not None:
            kind = get_origin(cls.model_fields[info.field_name].annotation)
            if kind in (list, dict):
                return kind()
        return value


class _Loose(_NullLists):
    """Base model that tolerates unknown fields and trims surplus types."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------


class Health(_Loose):
    """Server health probe response."""

    status: str
    reason: str | None = None


# ---------------------------------------------------------------------------
# Tenants
# ---------------------------------------------------------------------------


class Tenant(_Loose):
    """Tenant resource."""

    id: str
    name: str
    created_at: datetime | None = None
    updated_at: datetime | None = None
    index_count: int | None = None
    metadata: dict[str, str] | None = None


class TenantList(_Loose):
    """Listing envelope returned by ``GET /v1/tenants``."""

    tenants: list[Tenant] = Field(default_factory=list)
    total: int = 0


class CreateTenantRequest(BaseModel):
    """Body for ``POST /v1/tenants``."""

    model_config = ConfigDict(extra="forbid")

    name: str
    id: str | None = None  # optional deterministic id


# ---------------------------------------------------------------------------
# Indexes
# ---------------------------------------------------------------------------


IndexStatusValue = Literal["pending", "building", "ready", "error", "deleted"]
EmbedSpaceStateValue = Literal[
    "unknown",
    "verified",
    "mismatch",
    "external_unverified",
    "external_agree",
    "external_diverged",
    "empty",
]
EmbedSpacePolicyValue = Literal["warn", "refuse_search", "refuse_open"]


class ClusterIndexCounts(_Loose):
    """Index content summed over its shards in cluster mode.

    ``partial`` is true when a shard had no replica that answered, so the
    totals leave that shard out.
    """

    documents: int
    chunks: int
    bytes: int
    shards_total: int
    shards_ok: int
    partial: bool


class Index(_Loose):
    """Index resource."""

    id: str
    tenant_id: str | None = None
    name: str | None = None
    description: str | None = None
    status: str | None = None
    num_docs: int | None = None
    num_chunks: int | None = None
    dimension: int | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    # Compression strategy configured for this index (e.g. "scalar", "pq").
    compression: str | None = None
    # Whether approximate (HNSW) search is enabled.
    approximate: bool | None = None
    error: str | None = None
    last_compacted_at: datetime | None = None
    created_by: str | None = None
    path: str | None = None
    metadata: dict[str, str] | None = None
    # True once the index ingested a client-supplied (precomputed) vector.
    vectors_external: bool | None = None
    # Totals over every shard. Set on index reads from a cluster node.
    cluster: ClusterIndexCounts | None = None
    # Per-index chunker overrides; absent/0 means the server default.
    chunk_size: int | None = None
    chunk_overlap: int | None = None
    embedding_backend: str | None = None
    embedding_model: str | None = None
    embedding_endpoint: str | None = None
    embedding_dimension: int | None = None
    embedding_api_key_env: str | None = None
    # Per-index reranker; absent for an index on the server-wide reranker.
    reranker_url: str | None = None
    reranker_model: str | None = None
    reranker_api_key_env: str | None = None
    # Per-index external chunker; absent for the in-process chunker.
    chunker_url: str | None = None
    chunker_api_key_env: str | None = None
    chunker_timeout_ms: int | None = None
    chunker_max_chunks: int | None = None


class IndexList(_Loose):
    indexes: list[Index] = Field(default_factory=list)
    total: int = 0


class CreateIndexRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    description: str | None = None
    id: str | None = None
    # Optional compression strategy: "scalar", "binary", "pq", "recompute", or "".
    compression: str | None = None
    # Optional: enable approximate (HNSW) search. None defers to server default.
    approximate: bool | None = None
    # Per-index chunker override in bytes: chunk_size in [64, 8192],
    # 0 <= chunk_overlap < chunk_size. Set both or neither.
    chunk_size: int | None = None
    chunk_overlap: int | None = None
    # Per-index reranker (llama.cpp-compatible /v1/rerank endpoint); needs the
    # admin role. ``*_api_key_env`` is an ENV VAR NAME, never the key.
    reranker_url: str | None = None
    reranker_model: str | None = None
    reranker_api_key_env: str | None = None
    # Per-index external chunker called at ingest (wire contract:
    # ExternalChunkerRequest / ExternalChunkerResponse). Timeout is in
    # milliseconds (0-120000, 0 = 10000); max chunks 0-100000 (0 = 2000).
    chunker_url: str | None = None
    chunker_api_key_env: str | None = None
    chunker_timeout_ms: int | None = Field(default=None, ge=0, le=120000)
    chunker_max_chunks: int | None = Field(default=None, ge=0, le=100000)


class UpdateIndexRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    description: str | None = None
    # Optional compression strategy update.
    compression: str | None = None
    # Optional approximate-search flag update.
    approximate: bool | None = None
    # Per-index embedding backend override. Remote backends only ("" |
    # "ollama" | "openai"); "" clears the override back to the
    # process-wide embedder.
    embedding_backend: str | None = None
    embedding_model: str | None = None
    # SSRF-validated at PATCH time (public http/https hosts only).
    embedding_endpoint: str | None = None
    embedding_dimension: int | None = None
    # ENV VAR NAME holding the backend key -- never the key itself.
    embedding_api_key_env: str | None = None
    # Reranker / chunker groups as in CreateIndexRequest; "" for reranker_url
    # or chunker_url clears the whole group. Needs the admin role.
    reranker_url: str | None = None
    reranker_model: str | None = None
    reranker_api_key_env: str | None = None
    chunker_url: str | None = None
    chunker_api_key_env: str | None = None
    chunker_timeout_ms: int | None = Field(default=None, ge=0, le=120000)
    chunker_max_chunks: int | None = Field(default=None, ge=0, le=100000)


class IndexStatus(_Loose):
    index_id: str
    status: str
    error: str | None = None
    # "empty" means zero chunks: nothing to compare, not a risk signal.
    embed_space_state: EmbedSpaceStateValue | None = None
    embed_fingerprint: str | None = None
    server_embed_fingerprint: str | None = None
    embed_space_policy: EmbedSpacePolicyValue | None = None
    embed_space_detail: str | None = None
    embed_space_checked_at: datetime | None = None


# ---------------------------------------------------------------------------
# Documents
# ---------------------------------------------------------------------------


class DocumentInput(BaseModel):
    """A document to ingest into an index.

    Either ``text`` or ``content`` is accepted by the server -- ``content``
    is an alias for ``text``; if both are set, ``text`` takes precedence.
    Supply at least one. ``id`` becomes the document's external ID.
    """

    model_config = ConfigDict(extra="forbid")

    id: str | None = None
    # Optional because the server accepts ``content`` alone.
    text: str | None = None
    # Alias for ``text``. If both are set, ``text`` wins server-side.
    content: str | None = None
    metadata: dict[str, Any] | None = None
    upsert: bool = False
    expires_at: datetime | None = None
    repo_id: str | None = None
    file_path: str | None = None
    commit_sha: str | None = None
    # Precomputed embedding vector. When EVERY document in a batch carries
    # a vector the server skips embedding entirely (precomputed-ingest
    # path); a MIXED batch — some with, some without — is rejected with
    # HTTP 400. Vector length must match the index dimension once it is
    # set (a fresh index accepts any length; first ingest fixes it).
    vector: list[float] | None = None
    # Same embedding as ``vector``, base64-encoded little-endian float32.
    # Cheaper to decode for bulk loads. Set one or the other, never both.
    vector_b64: str | None = None


class AddDocumentsResponse(_Loose):
    added: int
    index_id: str
    # Server emits []store.ChunkID (= []string), not integers.
    chunk_ids: list[str] = Field(default_factory=list)
    # Present only when the server minted at least one external ID
    # (sharded ingest of id-less documents — the external ID is the shard
    # routing key). One entry per submitted document, positionally aligned
    # with the request array; persist these as the durable document IDs.
    # ``None`` on unsharded deployments and when every document supplied
    # its own ``id``.
    external_ids: list[str] | None = None
    # Advisory only: the request still succeeded and every document was
    # ingested (e.g. precomputed-vector text longer than the embedder limit).
    warnings: list[str] | None = None


class ImportDocumentsResponse(_Loose):
    imported: int
    index_id: str
    # Numbers of the import queue, not document IDs of the index.
    document_ids: list[int] = Field(default_factory=list)
    # One per document, in the order of the request: the ``id`` of the
    # document or an ID that the server made. Empty from servers before
    # v4.177.19, which do not send it.
    external_ids: list[str] = Field(default_factory=list)
    pending_total: int | None = None
    status: str | None = None
    message: str | None = None


class Document(_Loose):
    """Document detail returned by ``GET /documents/{docID}``."""

    index_id: str | None = None
    document_id: int | None = None
    external_id: str | None = None
    chunks: list[dict[str, Any]] = Field(default_factory=list)
    total_chunks: int | None = None


class DocumentListEntry(_Loose):
    id: str
    text: str | None = None
    metadata: dict[str, Any] | None = None


class ListShardStatus(_Loose):
    """How many shards answered a page of a document listing.

    ``partial`` is true when a shard did not answer, so the page can lack its
    documents. A later page returns them. The ``details`` of a 503 listing error
    have the same fields.
    """

    partial: bool
    shards_total: int
    shards_ok: int
    degraded_shards: list[str] = Field(default_factory=list)


class DocumentListPage(_Loose):
    """The shard fields are set only for an index with more than one shard."""

    documents: list[DocumentListEntry] = Field(default_factory=list)
    next_cursor: str | None = None
    partial: bool | None = None
    shards_total: int | None = None
    shards_ok: int | None = None
    degraded_shards: list[str] | None = None


class BulkDeleteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_ids: list[int]


class BulkDeleteResponse(_Loose):
    index_id: str
    documents_deleted: int
    chunks_deleted: int
    deleted_per_doc: dict[str, int] = Field(default_factory=dict)


class BulkDeleteByExternalIdsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    external_ids: list[str]


class BulkDeleteByExternalIdsResponse(_Loose):
    index_id: str
    documents_deleted: int
    chunks_deleted: int
    deleted_per_id: dict[str, int] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Chunks
# ---------------------------------------------------------------------------


class Chunk(_Loose):
    """Chunk detail returned by ``GET /chunks/{chunkID}``."""

    chunk_id: int
    text: str | None = None
    document_id: int | None = None
    chunk_index: int | None = None
    start: int | None = None
    end: int | None = None
    # Set only for an index with more than one shard.
    external_id: str | None = None


class DeleteChunksResponse(_Loose):
    """Response for ``DELETE /chunks/{chunkUUID}``."""

    deleted: int = 0
    index_id: str | None = None


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------


class SearchFilter(BaseModel):
    model_config = ConfigDict(extra="forbid")

    repo_ids: list[str] | None = None
    exclude_external_ids: list[str] | None = None
    # Exact match per key, or an operator object whose keys all start with
    # "$" ($eq, $ne, $gt, $gte, $lt, $lte, $in, $nin, $exists), e.g.
    # {"at": {"$gte": "2026-11-03T00:00:00Z"}, "severity": {"$in": [3, 4]}}.
    metadata_filter: dict[str, Any] | None = None
    # Generic metadata pre-filter: every key/value pair must match (string equality).
    equals: dict[str, str] | None = None
    # Drops chunk text from every result. At k=10, text is ~75% of the
    # response body; skipping it also skips the per-result zstd
    # decompression of the chunk text store. Off by default.
    omit_text: bool | None = None
    # Drops the metadata field from every result. Off by default; the server
    # refuses it with 400 together with group_by or recency.
    omit_metadata: bool | None = None


class ContextBudget(BaseModel):
    """Token budget for ``context_budget`` (1-32768)."""

    model_config = ConfigDict(extra="forbid")

    tokens: int = Field(ge=1, le=32768)


class RecencyBoost(BaseModel):
    """Freshness boost: ``weight * 2^(-age/half_life)`` added to the score."""

    model_config = ConfigDict(extra="forbid")

    # Sidecar metadata key that holds an RFC3339 timestamp.
    field: str
    # Go duration such as "24h"; must be positive.
    half_life: str
    # Boost for a row of age zero, in score units; must be positive.
    weight: float


class SearchRequest(BaseModel):
    """Body for ``POST /search``.

    The ``rerank``/``candidate_k``/``rerank_k`` fields opt in to
    cross-encoder reranking when the server has a reranker configured
    (via ``--reranker-url``). Silently no-ops on servers without one.
    """

    model_config = ConfigDict(extra="forbid")

    query: str | None = None
    vector: list[float] | None = None
    k: int | None = None
    filter: SearchFilter | None = None

    # Cross-encoder reranker controls. Effective only when the server has
    # a reranker configured AND ``rerank`` is True. Vector-only requests
    # ignore ``rerank`` (no text query to feed the cross-encoder).
    rerank: bool | None = None
    candidate_k: int | None = None  # default max(4*k, 50); server clamps to [k, 1000]
    rerank_k: int | None = None  # default = k

    # Per-query HNSW beam width. 0 / omitted = server default (the
    # ``--search-ef`` flag, default 64). The server clamps rather than
    # rejects: negative values fall back to the default, values above
    # 2000 are capped. Binary / PQ flat-scan modes ignore it entirely.
    ef_search: int | None = None

    # Query vector as base64-encoded little-endian float32 -- cheaper to
    # decode than ``vector`` (query JSON decoding measured at 17.5% of
    # server CPU under load). Mutually exclusive with ``vector``: set one
    # or the other, never both.
    vector_b64: str | None = None

    # Fuses dense (semantic) results with a BM25 lexical ranking via
    # Reciprocal Rank Fusion. Text-query searches only; ignored for
    # vector-only requests. Falls back to dense-only if the lexical
    # index can't be built. Default False preserves prior behavior.
    hybrid: bool | None = None

    # Caps chunks per source document; ``max_per_doc`` (>= 1) is then
    # required. Unsupported on sharded indexes (HTTP 400).
    group_by: Literal["document"] | None = None
    max_per_doc: int | None = None

    # Related search from a stored document (external ID) instead of a
    # query; exclusive with query/vector/hybrid/rerank/group_by.
    related_to: str | None = None
    # Related walk (needs ``related_to``): ``hops`` 1-3; ``fanout``,
    # ``novel_only`` and ``diversity`` need ``hops`` of 2 or 3.
    hops: int | None = Field(default=None, ge=1, le=3)
    fanout: int | None = Field(default=None, ge=1, le=50)
    novel_only: bool | None = None
    diversity: float | None = Field(default=None, ge=0.0, le=1.0)

    # Return the passages of the k-result pool that fit a token budget, with
    # duplicates dropped and citations added. Unset keeps the legacy response.
    context_budget: ContextBudget | None = None
    # Drop results whose ``min_score_on`` score is below ``min_score``.
    # ``min_score_on`` is required with it and has no default.
    min_score: float | None = None
    min_score_on: Literal["score", "rerank_score"] | None = None
    # Freshness boost applied to the reranked pool before the cut to k.
    recency: RecencyBoost | None = None

    @model_validator(mode="after")
    def _check_min_score(self) -> SearchRequest:
        # Mirrors the server: a threshold names its scale, and a scale needs a threshold.
        if self.min_score is None:
            if self.min_score_on is not None:
                raise ValueError("min_score_on requires min_score")
            return self
        if not math.isfinite(self.min_score):
            raise ValueError("min_score must be a finite number")
        if self.min_score_on is None:
            raise ValueError(
                'min_score requires min_score_on ("score" or "rerank_score")'
            )
        return self


class RelatedHop(_Loose):
    """One hop of a related-walk path: a document ID and the hop's score."""

    id: str | None = None
    score: float | None = None


class Citation(_Loose):
    """A best-matching sentence of a passage; offsets are UTF-8 bytes."""

    text: str = ""
    start: int = 0
    end: int = 0


class ContextInfo(_Loose):
    """How a ``context_budget`` was spent."""

    token_count_source: str = ""
    budget: int = 0
    tokens_used: int = 0
    candidates: int = 0
    dropped_duplicates: int = 0
    dropped_over_budget: int = 0


class SearchResult(_Loose):
    """One hit in a search response.

    ``score`` is always the first-stage cosine similarity (higher is
    better). ``rerank_score`` is populated only when the server
    actually applied the cross-encoder reranker — it carries the
    reranker's native relevance score (different scale from cosine,
    typically -10..10 for bge-reranker-v2-m3). When ``rerank_score``
    is set, the result ordering reflects it; when ``None``, ordering
    is by ``score``.
    """

    id: str
    text: str | None = None
    score: float = 0.0
    rerank_score: float | None = None
    metadata: Any = None
    # Set by a related walk (``hops`` of 2 or 3): best path from the source
    # (source omitted), number of paths found, direct similarity to source.
    path: list[RelatedHop] | None = None
    support: int | None = None
    direct_score: float | None = None
    # Set with ``context_budget``: token count of ``text`` and up to 2
    # best-matching sentences (text query only).
    tokens: int | None = None
    cite: list[Citation] | None = None


class SearchResponse(_Loose):
    """Search response envelope.

    The ``partial`` / ``shards_total`` / ``shards_ok`` /
    ``degraded_shards`` fields are emitted only on the sharded
    scatter-gather path (cluster deployments where the index has more
    than one shard) — they are ``None`` everywhere else. ``partial`` is
    ``True`` when at least one shard contributed nothing.
    ``degraded_shards`` lists the failing shard IDs and is present only
    when non-empty. ``rerank_applied`` reports whether the server applied
    cross-encoder reranking, including coordinator-side sharded reranking.
    """

    results: list[SearchResult] = Field(default_factory=list)
    total: int = 0
    partial: bool | None = None
    shards_total: int | None = None
    shards_ok: int | None = None
    degraded_shards: list[str] | None = None
    rerank_applied: bool | None = None
    shards_probed: int | None = None
    # Related walk only: true when no unexplored path can beat the k-th result.
    exhaustive: bool | None = None
    # Set only when the request carried ``recency``.
    recency_applied: bool | None = None
    # Set only when the request carried ``min_score``. ``answerable`` is False
    # when no result reached the threshold; ``min_score_applied`` is False when
    # ``min_score_on`` was ``rerank_score`` and the reranker did not run.
    answerable: bool | None = None
    min_score_applied: bool | None = None
    # Set when the request carried ``context_budget``.
    context: ContextInfo | None = None


# ---------------------------------------------------------------------------
# Live stats / pending / cleanup
# ---------------------------------------------------------------------------


class LiveIndexStats(_Loose):
    index_id: str
    is_live: bool
    base_chunks: int | None = None
    delta_chunks: int | None = None
    total_chunks: int | None = None
    deleted_chunks: int | None = None
    live_chunks: int | None = None
    documents: int | None = None
    dimension: int | None = None
    is_dirty: bool | None = None
    num_chunks: int | None = None
    num_docs: int | None = None
    frozen_chunks: int | None = None
    base_bytes: int | None = None
    delta_bytes: int | None = None
    embedding_sidecar_bytes: int | None = None
    raw_bytes: int | None = None
    index_size_bytes: int | None = None
    compression_ratio: float | None = None
    base_deleted_chunks: int | None = None
    base_deleted_fraction: float | None = None
    # Advisory only: the server never auto-compacts on it.
    rebuild_recommended: bool | None = None


class PendingStatus(_Loose):
    index_id: str
    pending_count: int


class FlushResponse(_Loose):
    """Body returned by ``POST .../indexes/{id}/flush``."""

    flushed: bool = False


class RebuildGraphResponse(_Loose):
    """Body returned by ``POST .../indexes/{id}/rebuild-graph``."""

    rebuilt: bool = False
    chunks: int = 0
    wall_ms: int = 0


class ProcessPendingResponse(_Loose):
    index_id: str
    processed: int
    chunks_created: int
    # Server emits []store.ChunkID (= []string), not integers.
    chunk_ids: list[str] = Field(default_factory=list)


class CleanupStaleFiles(_Loose):
    """Result of the stale ``.part`` / temporary file sweep."""

    removed: list[str] = Field(default_factory=list)
    freed_bytes: int = 0
    failed: int = 0
    protected: int = 0
    error: str | None = None


class CleanupOrphansResponse(_Loose):
    """Body returned by ``POST /v1/admin/cleanup-orphans``.

    ``min_age`` is a Go-style duration string echoing the cutoff the
    server actually applied (e.g. ``"1h0m0s"``, ``"24h0m0s"``).
    ``dry_run`` echoes the dry-run flag — when ``True``, ``removed`` is
    what would have been deleted, not what was deleted.
    """

    removed: list[str] = Field(default_factory=list)
    freed_bytes: int = 0
    min_age: str = ""
    dry_run: bool = False
    # Directories of abandoned re-embed spills that the sweep removed.
    reembed_spills: list[str] = Field(default_factory=list)
    # Present only when the stale-file sweep ran.
    stale_files: CleanupStaleFiles | None = None


class GCResponse(_Loose):
    """Body returned by both ``POST .../indexes/{id}/gc`` and
    ``POST /v1/admin/gc``. Reports the count of expired documents reclaimed."""

    index_id: str = ""
    deleted_count: int = 0


# ---------------------------------------------------------------------------
# Hot model switching / jobs
# ---------------------------------------------------------------------------


class HotModelSwitchRequest(BaseModel):
    """Body for ``PATCH /indexes/{id}/embedding-model``."""

    model_config = ConfigDict(extra="forbid")

    embedding_backend: Literal["ollama", "openai", "local_onnx"]
    model: str
    dimension: int = Field(..., ge=1, le=8192)
    endpoint_override: str | None = None
    api_key: str | None = Field(default=None, repr=False)


class HotModelSwitchResponse(_Loose):
    job_id: str
    status: str


class JobProgress(_Loose):
    chunks_done: int = 0
    chunks_total: int = 0


class Job(_Loose):
    job_id: str
    kind: str
    tenant_id: str | None = None
    index_id: str | None = None
    status: str
    progress: JobProgress | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime | None = None
    error: str | None = None


class JobList(_Loose):
    jobs: list[Job] = Field(default_factory=list)
    total: int = 0
    next_cursor: str | None = None


class ClusterJob(Job):
    """A job in the cluster view; ``node`` names the node that holds it."""

    node: str | None = None


class ClusterJobList(_Loose):
    """Body of ``GET /v1/jobs?scope=cluster`` on a cluster node.

    ``nodes_down`` lists the nodes that did not answer, and ``partial`` is true
    when there is one. A single node answers with its local list, so the node
    counts stay 0.
    """

    jobs: list[ClusterJob] = Field(default_factory=list)
    nodes_down: list[str] = Field(default_factory=list)
    total: int = 0
    nodes_total: int = 0
    nodes_ok: int = 0
    partial: bool = False


# ---------------------------------------------------------------------------
# Cluster
# ---------------------------------------------------------------------------


class ClusterNode(_Loose):
    id: str
    addr: str | None = None
    zone: str | None = None
    state: str | None = None
    last_seen: datetime | None = None


class ClusterNodeList(_Loose):
    nodes: list[ClusterNode] = Field(default_factory=list)
    leader: str = ""


class ClusterShard(_Loose):
    id: str
    primary: str | None = None
    replicas: list[str] = Field(default_factory=list)
    zone_placement: dict[str, str] | None = None


class ClusterShardList(_Loose):
    shards: list[ClusterShard] = Field(default_factory=list)
    rf: int = 0


class ClusterHealth(_Loose):
    status: str
    cluster_size: int = 0
    alive_nodes: int = 0
    raft_has_leader: bool = False
    under_replicated_shards: int = 0


# ---------------------------------------------------------------------------
# Org-level
# ---------------------------------------------------------------------------


class OrgSyncDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resource_id: str | None = None
    text: str
    metadata: dict[str, str] | None = None


class OrgSyncRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: str
    source_type: str
    shared: bool
    documents: list[OrgSyncDocument]


class OrgSyncResponse(_Loose):
    synced: int
    org_id: str
    user_id: str
    source_type: str
    index_type: str


class MultiSearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str
    k: int | None = None
    sources: list[str] | None = None
    ef_search: int | None = None
    include_text: bool | None = None
    start_time: int | None = None
    end_time: int | None = None
    distance_threshold: float | None = None
    # Deprecated server-side alias of ``k``.
    max_results: int | None = None


class MultiSearchResult(_Loose):
    chunk_id: int
    text: str | None = None
    distance: float = 0.0
    source_type: str | None = None
    repo_id: str | None = None
    created_at: int | None = None
    shared: bool | None = None
    metadata: dict[str, Any] | None = None


class MultiSearchResponse(_Loose):
    results: list[MultiSearchResult] = Field(default_factory=list)
    total: int = 0
    query: str | None = None
    org_id: str | None = None
    user_id: str | None = None


class OrgIndexEntry(_Loose):
    id: str
    name: str | None = None
    status: str | None = None
    num_chunks: int | None = None


class OrgIndexList(_Loose):
    indexes: list[OrgIndexEntry] = Field(default_factory=list)
    total: int = 0
    org_id: str | None = None
    user_id: str | None = None


# ---------------------------------------------------------------------------
# LLM settings
# ---------------------------------------------------------------------------


class LLMSettings(BaseModel):
    """LLM settings stored on a tenant.

    The server masks the API key on read responses (``***xxxx``); send the
    full key on writes — the server preserves the existing key when a
    masked value is sent back.
    """

    model_config = ConfigDict(extra="allow")

    provider: Literal["openai", "ollama", "anthropic"] | None = None
    model: str | None = None
    api_key: str | None = Field(default=None, repr=False)
    base_url: str | None = None
    temperature: float | None = None
    max_tokens: int | None = None


class LLMSettingsResponse(_Loose):
    """Response envelope used by the update endpoint."""

    message: str | None = None
    org_id: str | None = None
    settings: LLMSettings | None = None


# ---------------------------------------------------------------------------
# API keys
# ---------------------------------------------------------------------------


class CreateApiKeyRequest(BaseModel):
    """Body for ``POST /v1/tenants/{tid}/api-keys``.

    ``user_id`` and ``name`` are always sent, and the server rejects an empty
    value for either. ``name`` is the key's label. ``role`` is required when ``user_id`` names no existing
    user, and must equal that user's role when it does.
    """

    model_config = ConfigDict(extra="forbid")

    user_id: str
    name: str = ""
    role: Literal["admin", "editor", "viewer"] | None = None


class ApiKey(_Loose):
    """API key resource.

    ``plaintext`` is only ever populated by ``create_api_key`` — the
    server returns the one-time secret once and cannot reveal it again.
    List responses leave it ``None``.
    """

    id: str
    name: str | None = None
    user_id: str | None = None
    created_at: datetime | None = None
    last_used_at: datetime | None = None
    # One-time plaintext secret. Returned only by ``create_api_key``;
    # persist it client-side immediately.
    plaintext: str | None = Field(default=None, repr=False)


class ApiKeyList(_Loose):
    api_keys: list[ApiKey] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Resource upsert
# ---------------------------------------------------------------------------


class UpsertResourceRequest(BaseModel):
    """Body for ``PUT /v1/tenants/{tid}/indexes/{iid}/resources/{resID}``."""

    model_config = ConfigDict(extra="forbid")

    text: str
    metadata: dict[str, str] | None = None
    # Optional stable external ID (e.g. document UUID), passed through to
    # chunk metadata. Distinct from the path ``resource_id``.
    external_id: str | None = None
    repo_id: str | None = None
    file_path: str | None = None
    commit_sha: str | None = None
    source_type: str | None = None
    owner_user_id: str | None = None
    title: str | None = None
    url: str | None = None


class UpsertResourceResponse(_Loose):
    """Response from ``PUT .../resources/{resID}``."""

    resource_id: str
    index_id: str | None = None
    chunks_added: int
    chunks_tombstoned: int
    # "create" on first upsert, "update" on subsequent ones.
    operation: str


# ---------------------------------------------------------------------------
# Generated responses that hold lists
# ---------------------------------------------------------------------------


class APIKeyStatusResponse(_NullLists, _gen.APIKeyStatusResponse):
    """API key and enforcement status per tenant."""


class AdminBackupList(_NullLists, _gen.AdminBackupList):
    """One page of the backups of every tenant."""


class BackupManifest(_NullLists, _gen.BackupManifest):
    """Contents of one backup."""

    chunks: list[BackupChunkInfo] = Field(default_factory=list)


class CreateBackupResponse(_gen.CreateBackupResponse):
    """Result of a new backup."""

    manifest: BackupManifest | None = None


class ListBackupsResponse(_NullLists, _gen.ListBackupsResponse):
    """Backups of one tenant."""

    backups: list[BackupSummary] = Field(default_factory=list)


class BatchSearchResult(_NullLists, _gen.BatchSearchResult):
    """Result of one query in a batch."""

    results: list[_gen.SearchResult] = Field(default_factory=list)


class BatchSearchResponse(_NullLists, _gen.BatchSearchResponse):
    """One entry for each query, in the same order."""

    responses: list[BatchSearchResult] = Field(default_factory=list)  # type: ignore[assignment]


class CompactAllResponse(_NullLists, _gen.CompactAllResponse):
    """Indexes that a compact-all request queued or skipped."""

    queued: list[str] = Field(default_factory=list)
    skipped: list[CompactAllSkipped] = Field(default_factory=list)


class EmbedSpaceAdminResponse(_NullLists, _gen.EmbedSpaceAdminResponse):
    """Embedding-space state of every index."""

    indexes: list[EmbedSpaceIndexRow] = Field(default_factory=list)
