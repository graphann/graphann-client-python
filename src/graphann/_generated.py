# GENERATED FILE -- DO NOT HAND-EDIT.
#
# Source:  api/openapi/spec.yaml
# Command: datamodel-codegen --input <spec.yaml> --input-file-type openapi \
#            --output src/graphann/_generated.py --target-python-version 3.10 \
#            --formatters black --disable-timestamp --field-constraints \
#            --custom-file-header-path scripts/_generated_header.txt
# Regenerate from the SDK root via: scripts/generate_types.sh
# Staleness is enforced by tests/test_generated_staleness.py -- it fails the
# suite if this file no longer matches what the generator currently produces.
#
# Any hand edit made to this file will be silently discarded on the next
# regeneration. Add ergonomics/aliases in models.py instead.

from __future__ import annotations

from enum import Enum
from typing import Any, Dict

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class Code(Enum):
    internal_error = "internal_error"
    bad_request = "bad_request"
    unauthorized = "unauthorized"
    forbidden = "forbidden"
    not_found = "not_found"
    chunk_uuid_unknown = "chunk_uuid_unknown"
    conflict = "conflict"
    quota_exceeded = "quota_exceeded"
    rate_limited = "rate_limited"
    validation_error = "validation_error"
    index_not_ready = "index_not_ready"
    index_building = "index_building"
    service_unavailable = "service_unavailable"
    payload_too_large = "payload_too_large"
    insufficient_storage = "insufficient_storage"
    not_implemented = "not_implemented"
    bad_gateway = "bad_gateway"
    unprocessable_entity = "unprocessable_entity"


class APIError(BaseModel):
    code: Code = Field(..., description="Machine-readable error code.")
    message: str = Field(..., description="Human-readable error message.")
    details: Any | None = Field(
        None, description="Optional structured details about the error."
    )


class Status(Enum):
    healthy = "healthy"


class HealthResponse(BaseModel):
    status: Status | None = None


class Status1(Enum):
    ready = "ready"
    not_ready = "not ready"


class ReadyResponse(BaseModel):
    status: Status1 | None = None
    reason: str | None = Field(None, description="Reason when not ready.")


class CreateTenantRequest(BaseModel):
    id: str | None = Field(
        None,
        description="Optional custom tenant ID. An ID that exists gets 409, or the existing tenant when the request carries the node admin token.",
    )
    name: str = Field(..., description="Human-readable tenant name.")


class TenantResponse(BaseModel):
    id: str | None = None
    name: str | None = None
    created_at: AwareDatetime | None = None


class TenantQuotaResponse(BaseModel):
    max_storage_gb: int = Field(
        ..., description="Storage quota in GB. 0 means no quota."
    )
    used_storage_gb: float = Field(
        ..., description="Current on-disk usage in GB, refreshed periodically."
    )


class UpdateTenantQuotaRequest(BaseModel):
    max_storage_gb: int = Field(..., ge=0)


class TenantDetailResponse(BaseModel):
    id: str | None = None
    name: str | None = None
    created_at: AwareDatetime | None = None
    updated_at: AwareDatetime | None = None


class TenantListEntry(BaseModel):
    id: str | None = None
    name: str | None = None
    created_at: AwareDatetime | None = None
    updated_at: AwareDatetime | None = None
    index_count: int | None = Field(
        None,
        description="Number of indexes owned by this tenant. Best-effort: a failed\nlookup reports 0 for that tenant rather than failing the listing.\n",
    )
    metadata: dict[str, str] | None = Field(
        None,
        description="Operator-set tenant metadata, with any embedded credentials\nmasked. Absent when the tenant has none.\n",
    )


class ListTenantsResponse(BaseModel):
    tenants: list[TenantListEntry] | None = None
    total: int | None = None


class Compression(Enum):
    field_ = ""
    scalar = "scalar"
    binary = "binary"
    pq = "pq"
    recompute = "recompute"


class CreateIndexRequest(BaseModel):
    id: str | None = Field(
        None,
        description="Optional custom index ID for deterministic creation (idempotent).",
    )
    name: str = Field(..., description="Human-readable index name.")
    description: str | None = Field(None, description="Optional description.")
    compression: Compression | None = Field(
        None,
        description="Compression mode for the new index. Optional; when omitted the\nserver's `--default-compression` value is used. Once set,\ncontrols the on-disk format produced by every subsequent\ncompaction. To change mode after creation use the offline\n`graphann recompact` CLI tool.\n",
    )
    approximate: bool | None = Field(
        None,
        description='If true, skip the exact rerank step during PQ-mode search\n(TwoLevelSearcher.RerankRatio = 0). Recall drops ~1-2%;\nlatency drops 10-50x on the rerank-bound path. No-op for\nnon-PQ compression modes (`recompute`, `none`, `scalar`,\n`binary`) — those have no rerank step to skip. Defaults to\nfalse. See `docs/COMPRESSION.md` § "Approximate-only mode".\n',
    )
    chunk_size: int | None = Field(
        None,
        description="Optional per-index override of the server-wide chunker default\n(512 bytes). Bounded to [64, 8192]; must be supplied together\nwith `chunk_overlap` (both omitted/zero means \"use the server\ndefault\"). Applied the next time this index's LiveIndex is\nopened; does not retroactively rechunk data ingested before the\noverride was set, and survives restarts and compaction.\n\nThe EFFECTIVE chunk size actually used may be smaller than this\nvalue: it is also capped by the configured embedding model's\ntoken limit (for example, a local_onnx model with a short input limit), so no chunk is ever built that the model would silently\ntruncate. This bound is independent of the [64, 8192] range\nchecked here — it depends on which embedding model the index\nuses — so a chunk_size accepted by this validation can still be\nclamped down at chunking time.\n",
        ge=64,
        le=8192,
    )
    chunk_overlap: int | None = Field(
        None,
        description="Optional per-index override of the server-wide chunker overlap\ndefault (50 bytes). Must be `>= 0` and strictly less than\n`chunk_size`.\n\nValidated here only against `chunk_size`, not against the\nembedding model's token-limited EFFECTIVE chunk size (see\n`chunk_size` above). The chunker separately caps the overlap it\nactually uses to at most a quarter of the effective chunk size,\nso an overlap that looks valid against a large `chunk_size` can\nstill be reduced once the model's token budget shrinks the\neffective size.\n",
        ge=0,
    )
    reranker_url: str | None = Field(
        None,
        description="Per-index cross-encoder reranker, a llama.cpp-compatible\n`/v1/rerank` endpoint. When set, searches on this index with\n`rerank=true` use it instead of the server-wide `--reranker-url`.\nMust be an `http` or `https` URL with a host, at most 2048 bytes.\nThe URL is operator-provided and is not restricted to public\naddresses. Logs show it without credentials, query or fragment.\nEmpty (the default) uses the server-wide reranker. Creating or\nchanging it needs the admin role.\n",
    )
    reranker_model: str | None = Field(
        None,
        description="Model name sent in the reranker request body. Requires `reranker_url`. At most 256 bytes.",
    )
    reranker_api_key_env: str | None = Field(
        None,
        description="ENV VAR NAME holding the reranker bearer key, sent as\n`Authorization: Bearer <value>`. Never send the key itself. The\nsame name rules and `--embedding-key-env-allowlist` policy as\n`embedding_api_key_env` apply. Requires `reranker_url`. A named\nvariable that is empty at search time counts as a rerank failure.\n",
        pattern="^[A-Z_][A-Z0-9_]{0,127}$",
    )
    chunker_url: str | None = Field(
        None,
        description="Per-index external chunker. When set, ingest posts each document\nto this URL instead of using the in-process chunker (wire\ncontract: `ExternalChunkerRequest`, `ExternalChunkerResponse`).\nSame URL rules as `reranker_url`. `chunk_size` and\n`chunk_overlap` are sent as hints. A failed call fails the whole\ningest request with `502`; the server never falls back to the\nin-process chunker. Empty (the default) keeps the in-process\nchunker. Not replicated by `--raft`: set it on every node.\n",
    )
    chunker_api_key_env: str | None = Field(
        None,
        description="ENV VAR NAME holding the chunker bearer key. Same rules as `reranker_api_key_env`. Requires `chunker_url`.",
        pattern="^[A-Z_][A-Z0-9_]{0,127}$",
    )
    chunker_timeout_ms: int | None = Field(
        None,
        description="Total timeout of one chunker call in milliseconds. 0 means 10000. Requires `chunker_url`.",
        ge=0,
        le=120000,
    )
    chunker_max_chunks: int | None = Field(
        None,
        description="Largest number of chunks one document may yield. More is an error. 0 means 2000. Requires `chunker_url`.",
        ge=0,
        le=100000,
    )


class EmbeddingBackend(Enum):
    field_ = ""
    ollama = "ollama"
    openai = "openai"


class UpdateIndexRequest(BaseModel):
    name: str | None = Field(None, description="New index name.")
    description: str | None = Field(None, description="New description.")
    approximate: bool | None = Field(
        None,
        description="When true, enables approximate-only PQ-mode search: the exact\nrerank step is skipped (TwoLevelSearcher.RerankRatio = 0).\nRecall drops ~1-2%; latency drops 10-50x on the rerank-bound\npath. No-op for non-PQ compression modes. Change propagates to\na loaded LiveIndex immediately — no restart required.\n",
    )
    compression: Compression | None = Field(
        None,
        description="Advisory compression preference for the next compaction. Updating\nthis field does NOT migrate existing on-disk data — it only sets\nthe mode that LiveIndex.Compact will use the next time it runs.\nTo migrate existing data immediately, run `graphann recompact`\noffline or trigger a manual compaction.\n",
    )
    embedding_backend: EmbeddingBackend | None = Field(
        None,
        description='Per-index embedding backend override. Remote backends only --\nper-index local_onnx instances are deliberately unsupported;\nuse the process embedder for local models. Setting this to ""\nclears the override back to the process-wide embedder.\n',
    )
    embedding_model: str | None = Field(
        None,
        description='Backend model identifier (e.g. "text-embedding-3-small",\n"intfloat/multilingual-e5-small"). e5-family models get the\nquery:/passage: intent prefixes applied automatically by the\nopenai backend preset.\n',
        pattern="^[A-Za-z0-9._:/\\-]{1,256}$",
    )
    embedding_endpoint: str | None = Field(
        None,
        description="Optional override of the backend base URL. SSRF-validated at\nPATCH time (public http/https hosts only) and re-guarded at\nconnect time, so it cannot point at loopback/RFC1918/metadata\nranges, unless the server runs with\n`--allow-private-embedding-endpoints`.\n",
    )
    embedding_dimension: int | None = Field(
        None,
        description="Expected output dimension for the per-index embedding override.",
        ge=0,
        le=8192,
    )
    embedding_api_key_env: str | None = Field(
        None,
        description="ENV VAR NAME holding the backend key -- never send the key\nitself in this field.\n",
        pattern="^[A-Z_][A-Z0-9_]{0,127}$",
    )
    reranker_url: str | None = Field(
        None,
        description="Per-index cross-encoder reranker, a llama.cpp-compatible\n`/v1/rerank` endpoint. When set, searches on this index with\n`rerank=true` use it instead of the server-wide `--reranker-url`.\nMust be an `http` or `https` URL with a host, at most 2048 bytes.\nThe URL is operator-provided and is not restricted to public\naddresses. Logs show it without credentials, query or fragment.\nSet to an empty string to clear the whole\nreranker group. Empty (the default) uses the server-wide reranker. Setting any of these\nfields needs the admin role.\n",
    )
    reranker_model: str | None = Field(
        None,
        description="Model name sent in the reranker request body. Requires `reranker_url`. At most 256 bytes.",
    )
    reranker_api_key_env: str | None = Field(
        None,
        description="ENV VAR NAME holding the reranker bearer key, sent as\n`Authorization: Bearer <value>`. Never send the key itself. The\nsame name rules and `--embedding-key-env-allowlist` policy as\n`embedding_api_key_env` apply. Requires `reranker_url`. A named\nvariable that is empty at search time counts as a rerank failure.\n",
        pattern="^[A-Z_][A-Z0-9_]{0,127}$",
    )
    chunker_url: str | None = Field(
        None,
        description="Per-index external chunker. When set, ingest posts each document\nto this URL instead of using the in-process chunker (wire\ncontract: `ExternalChunkerRequest`, `ExternalChunkerResponse`).\nSame URL rules as `reranker_url`. `chunk_size` and\n`chunk_overlap` are sent as hints. A failed call fails the whole\ningest request with `502`; the server never falls back to the\nin-process chunker. Set to an empty string to clear the whole\nchunker group. Empty (the default) keeps the in-process chunker. Not replicated by `--raft`: set it on every node.\n",
    )
    chunker_api_key_env: str | None = Field(
        None,
        description="ENV VAR NAME holding the chunker bearer key. Same rules as `reranker_api_key_env`. Requires `chunker_url`.",
        pattern="^[A-Z_][A-Z0-9_]{0,127}$",
    )
    chunker_timeout_ms: int | None = Field(
        None,
        description="Total timeout of one chunker call in milliseconds. 0 means 10000. Requires `chunker_url`.",
        ge=0,
        le=120000,
    )
    chunker_max_chunks: int | None = Field(
        None,
        description="Largest number of chunks one document may yield. More is an error. 0 means 2000. Requires `chunker_url`.",
        ge=0,
        le=100000,
    )


class Status2(Enum):
    pending = "pending"
    building = "building"
    ready = "ready"
    error = "error"
    deleted = "deleted"


class ClusterIndexCounts(BaseModel):
    documents: int
    chunks: int
    bytes: int
    shards_total: int
    shards_ok: int = Field(
        ..., description="Shards with at least one replica that answered."
    )
    partial: bool = Field(
        ...,
        description="True when a shard had no replica that answered, so the totals leave it out.",
    )


class ExternalChunkerRequest(BaseModel):
    text: str = Field(..., description="The document text.")
    chunk_size: int = Field(
        ..., description="The index's `chunk_size` (hint). 0 when the index sets none."
    )
    chunk_overlap: int = Field(
        ...,
        description="The index's `chunk_overlap` (hint). 0 when the index sets none.",
    )


class Chunk(BaseModel):
    text: str = Field(..., description="Chunk text. Must not be empty.")
    start: int | None = Field(
        None,
        description="Optional start offset in the document. Stored as given, 0 when absent.",
    )
    end: int | None = Field(
        None,
        description="Optional end offset in the document. Stored as given, 0 when absent.",
    )


class ExternalChunkerResponse(BaseModel):
    chunks: list[Chunk]


class EmbedSpaceState(Enum):
    unknown = "unknown"
    verified = "verified"
    mismatch = "mismatch"
    external_unverified = "external_unverified"
    external_agree = "external_agree"
    external_diverged = "external_diverged"
    empty = "empty"


class EmbedSpacePolicy(Enum):
    warn = "warn"
    refuse_search = "refuse_search"
    refuse_open = "refuse_open"


class IndexStatusResponse(BaseModel):
    index_id: str | None = None
    status: Status2 | None = None
    error: str | None = None
    embed_space_state: EmbedSpaceState | None = Field(
        None,
        description="Embedding-space classification of this index. empty means the\nindex holds no vectors (0 chunks), so there is nothing to\ncompare -- not a risk signal. It takes precedence over every\nother state.\n",
    )
    embed_fingerprint: str | None = Field(
        None, description="The index's own stored embedding fingerprint."
    )
    server_embed_fingerprint: str | None = Field(
        None,
        description="Fingerprint of the embedder this server is currently serving with.",
    )
    embed_space_policy: EmbedSpacePolicy | None = Field(
        None,
        description="Mismatch policy in force for THIS index, i.e. the global policy\nafter any per-index allow-list override.\n",
    )
    embed_space_detail: str | None = Field(
        None,
        description="Human-readable detail for the state. Empty string when there is none.",
    )
    embed_space_checked_at: AwareDatetime | None = Field(
        None, description="When the state was last resolved. Absent if never checked."
    )


class Document(BaseModel):
    id: str | None = Field(
        None,
        description="Your external ID for the document. Set it when you want to replace, read or delete the\ndocument later: it is the only name that all replicas share and that compaction keeps. A\ndocument that you add with a vector and no `id` has no name after compaction, and it can\nthen not be deleted alone.\n",
    )
    text: str | None = Field(None, description="Document text content.")
    content: str | None = Field(
        None,
        description="Alias for `text`. If both are provided, `text` takes precedence.",
    )
    metadata: Any | None = Field(
        None, description="Arbitrary metadata attached to the document."
    )
    repo_id: str | None = Field(None, description="Repository ID for RBAC filtering.")
    file_path: str | None = Field(None, description="File path within the repository.")
    commit_sha: str | None = Field(None, description="Git commit SHA.")
    upsert: bool | None = Field(
        None,
        description="When true, existing chunks with the same external ID are\ndeleted before this document is queued, making ingest\nidempotent by key. Replaces the semantic\nDeleteByQuery-then-Import pattern for clients that want\nreplace-on-reimport semantics.\n",
    )
    expires_at: AwareDatetime | None = Field(
        None,
        description="Optional RFC3339 timestamp after which this document's\nchunks are hidden from search and eligible for GC. Absent\nmeans never.\n",
    )
    vector: list[float] | None = Field(
        None,
        description="Optional precomputed embedding. When every document in the\nrequest carries a vector, ingest skips internal embedding\nand inserts the vectors directly.\n",
    )
    vector_b64: str | None = Field(
        None,
        description="The same embedding as `vector`, base64-encoded little-endian\nfloat32 (numpy `astype('<f4').tobytes()` /\n`binary.LittleEndian`). An alternative to `vector` for bulk\nloads that is cheaper to decode. Set one or the other, never\nboth.\n",
    )


class UpsertResourceRequest(BaseModel):
    text: str = Field(..., description="Full text content for this resource version.")
    external_id: str | None = Field(
        None,
        description="Optional stable external ID (e.g. document UUID). Passed through to chunk metadata.",
    )
    metadata: dict[str, str] | None = Field(
        None, description="Optional key/value metadata attached to all chunks."
    )
    repo_id: str | None = None
    file_path: str | None = None
    commit_sha: str | None = None
    source_type: str | None = None
    owner_user_id: str | None = None
    title: str | None = None
    url: str | None = None


class Operation(Enum):
    create = "create"
    update = "update"


class UpsertResourceResponse(BaseModel):
    resource_id: str | None = Field(
        None, description="The resource ID that was upserted."
    )
    index_id: str | None = None
    chunks_added: int | None = Field(None, description="Number of new chunks created.")
    chunks_tombstoned: int | None = Field(
        None,
        description="Number of previously-live chunks now tombstoned (reclaimed at next compaction).",
    )
    operation: Operation | None = Field(
        None,
        description="`create` when no prior chunks existed; `update` when old chunks were tombstoned.",
    )


class AddDocumentsRequest(BaseModel):
    documents: list[Document] = Field(..., min_length=1)
    defer_save: bool | None = Field(
        False,
        description="Skips the per-batch full-delta save during a bulk load: data\nstays in memory (index marked dirty) and is persisted once\nthe caller POSTs to `.../flush`. Avoids an O(N^2) full-delta\nre-save on every ingest request. Also settable via the\n`?defer_save=true` query param. Default false preserves the\nper-batch save behavior.\n",
    )
    bulk: bool | None = Field(
        False,
        description="Enables bulk-ingest mode: in addition to deferring the\nper-batch save (`bulk` implies `defer_save`), the per-node\nHNSW graph insert is deferred and the delta graph is built\nonce, concurrently, when the caller POSTs to `.../flush`.\nThe fast path for large loads. IMPORTANT: bulk-ingested data\nis NOT searchable until `.../flush` builds the graph. Also\nsettable via the `?bulk=true` query param. Default false\npreserves the immediately-searchable per-node insert\nbehavior.\n",
    )


class AddDocumentsResponse(BaseModel):
    added: int | None = Field(None, description="Number of documents added.")
    index_id: str | None = None
    chunk_ids: list[str] | None = Field(
        None,
        description="IDs of created chunks. These are store.ChunkID values, which are\nSTRINGS -- earlier revisions of this document typed them as\nintegers, which no server has ever sent.\n",
    )
    external_ids: list[str] | None = Field(
        None,
        description="Present only when the server minted external IDs during this\ningest. A sharded index requires an external ID per document (it\nis the routing key), so documents that arrive without one are\ngiven one; this returns the durable IDs. Absent entirely for\nunsharded ingests and for sharded ingests where the client\nsupplied every ID.\n",
    )
    warnings: list[str] | None = Field(
        None,
        description="Advisory only -- the request still succeeds and every document is\nstill ingested. Currently populated only on the precomputed-vector\npath (every document carries `vector`) for a document whose text\nexceeds the embedder's estimated token budget. The client already\ncomputed the vector for that exact text, so the document is never\nrejected -- but any FUTURE re-embed of the stored text (a\ntext-ingested index's rerank re-embed, or a model switch/reembed)\nwill silently truncate it at the model's token limit. Chunk\ndocuments before embedding them to avoid this.\n",
    )


class GetDocumentChunk(BaseModel):
    chunk_id: int | None = Field(
        None,
        description="For display. The server can give the number to another chunk after a compaction, a delete or a\nrestart, so do not store it and do not use it to delete.\n",
    )
    uuid: str | None = None
    text: str | None = None
    chunk_index: int | None = None
    start: int | None = Field(
        None, description="Start byte offset in the original document."
    )
    end: int | None = Field(
        None, description="End byte offset in the original document."
    )
    repo_id: str | None = None
    file_path: str | None = None
    commit_sha: str | None = None


class GetDocumentResponse(BaseModel):
    index_id: str | None = None
    document_id: int | None = None
    external_id: str | None = Field(
        None,
        description="Taken from the first chunk; every chunk of a document shares it.",
    )
    chunks: list[GetDocumentChunk] | None = None
    total_chunks: int | None = None


class DeleteDocumentResponse(BaseModel):
    deleted_chunks: int | None = None
    document_id: int | None = None
    index_id: str | None = None


class BulkDeleteDocumentsRequest(BaseModel):
    document_ids: list[int] = Field(..., min_length=1)


class BulkDeleteDocumentsResponse(BaseModel):
    index_id: str | None = None
    documents_deleted: int | None = None
    chunks_deleted: int | None = None
    deleted_per_doc: dict[str, int] | None = Field(
        None, description="Map of document ID to number of chunks deleted."
    )


class BulkDeleteByExternalIDsRequest(BaseModel):
    external_ids: list[str] = Field(
        ..., description="Client-provided external IDs to delete.", min_length=1
    )


class BulkDeleteByExternalIDsResponse(BaseModel):
    index_id: str | None = None
    documents_deleted: int | None = None
    chunks_deleted: int | None = None
    deleted_per_id: dict[str, int] | None = Field(
        None, description="Map of external ID to number of chunks deleted."
    )


class ChunkResponse(BaseModel):
    chunk_id: int | None = Field(
        None,
        description="For display. The server can give the number to another chunk after a compaction, a delete or a\nrestart, so do not store it and do not use it to delete.\n",
    )
    text: str | None = None
    document_id: int | None = None
    chunk_index: int | None = None
    start: int | None = Field(
        None, description="Start byte offset in the original document."
    )
    end: int | None = Field(
        None, description="End byte offset in the original document."
    )
    external_id: str | None = Field(
        None, description="Set only for an index with more than one shard."
    )


class DeleteChunksRequest(BaseModel):
    chunk_ids: list[int] = Field(..., min_length=1)


class DeleteChunksResponse(BaseModel):
    deleted: int | None = None
    index_id: str | None = None


class SearchFilter(BaseModel):
    repo_ids: list[str] | None = Field(
        None,
        description="Filter results to only include chunks from these repository IDs.\nIf empty, no filtering is applied.\n",
    )
    equals: dict[str, str] | None = Field(
        None,
        description='Generic field-equality filter over ChunkMetadata fields. Every\nentry must match for a chunk to pass (AND semantics). An empty\nor absent map matches all chunks. An unknown key excludes all\nchunks (defensive default).\n\nSupported keys: author, author_email, title, url, content_type,\ncontent_id, thread_id, source_type, source_id, source_name,\nconnector_id, repo_id, file_path, commit_sha, owner_user_id,\nresource_id, external_id, shared ("true"/"false"),\ndocument_id (decimal string).\n',
        examples=[{"author": "alice", "content_type": "email"}],
    )
    omit_text: bool | None = Field(
        False,
        description="Drops the chunk text from every result. Off by default, so\nan existing client sees exactly what it saw before. Worth\nsetting for a caller that already holds the text -- a RAG\npipeline reading from its own store, or a reranking stage\nkeyed on ids. At k=10, text is 75% of the response body;\nskipping it also skips the per-result zstd decompression of\nthe chunk text store, not just the bytes on the wire.\n",
    )
    omit_metadata: bool | None = Field(
        False,
        description="Drops the `metadata` field from every result: the document's\nsidecar metadata and the chunk fields. Off by default, so an\nexisting client sees exactly what it saw before. Ids, scores,\norder and count equal those of the same request without it;\n`expires_at` expiry, `metadata_filter` and `exclude_external_ids`\nstill decide which rows are returned. Worth setting for a caller\nthat reads only `id` and `score`: a base row then reads no\nmetadata block, unless the block table shows an expiring entry\nin reach or the request carries a `metadata_filter`. Refused\nwith 400 when combined with `group_by` (`chunk_count` is\nreported in the metadata) or `recency` (it reads a sidecar\nfield). On a sharded index the shards build full rows and the\ncoordinator drops the metadata.\n",
    )
    exclude_external_ids: list[str] | None = Field(
        None,
        description='Removes chunks whose external ID is in this list. Use case:\nstrip well-known synthetic docs (e.g. "__seed__") from\nresults.\n',
    )
    metadata_filter: dict[str, Any] | None = Field(
        None,
        description='Requires each key to match the chunk\'s sidecar metadata.\nKeys absent from the chunk\'s sidecar fail the filter, except\nunder `$exists: false` and `$nin`. Empty/absent map disables\nthis filter. All keys, and all operators of one key, AND.\n\nA value is an exact match unless it is an object whose keys\nall start with `$`. That object is an operator object with\nthe operators `$eq`, `$ne`, `$gt`, `$gte`, `$lt`, `$lte`,\n`$in`, `$nin` and `$exists`. Example:\n`{"at": {"$gte": "2026-11-03T00:00:00Z"}, "severity": {"$in": [3, 4]}}`.\n\nComparison is type strict, with no coercion between numbers\nand strings. A number operand matches numbers only. A string\noperand that parses as RFC3339 matches stored strings that\nparse as RFC3339, as instants, so offsets and fractions\ncompare correctly. Any other string operand compares bytes\nagainst stored strings. `$in` and `$nin` take up to 64\nscalars and match scalar stored values only. `$ne` needs the\nkey to be present. `$eq` and `$ne` accept any JSON value.\n\nAn invalid operator returns 400: an unknown `$` name, an\nobject that mixes `$` keys with other keys, a bool, null,\nlist or object operand to an ordered operator, a non-list\n`$in`, a list over 64 entries, or a non-bool `$exists`. A\nliteral object value whose keys all start with `$` cannot be\nmatched exactly. Requests without operator objects behave as\nbefore. On a sharded index an operator filter needs every data\nnode at filter revision 2. The coordinator discards the rows\nof a node without it.\n',
    )


class RecencyBoost(BaseModel):
    field: str = Field(
        ..., description="Sidecar metadata key that holds an RFC3339 timestamp."
    )
    half_life: str = Field(
        ...,
        description="A Go duration such as `24h`. It must be positive.",
        examples=["24h"],
    )
    weight: float = Field(
        ...,
        description="The boost for a row of age zero, in score units. It must be positive and finite.",
    )


class GroupBy(Enum):
    document = "document"


class MinScoreOn(Enum):
    score = "score"
    rerank_score = "rerank_score"


class RelatedHop(BaseModel):
    id: str | None = Field(
        None, description="External ID of the document this hop reached."
    )
    score: float | None = Field(
        None, description="Similarity of the hop, as a related search scores it."
    )


class ContextBudget(BaseModel):
    tokens: int = Field(..., description="The token budget.", ge=1, le=32768)


class Citation(BaseModel):
    text: str = Field(
        ...,
        description="The cited sentence, equal to the bytes `[start, end)` of the passage `text`.",
    )
    start: int = Field(
        ...,
        description="UTF-8 byte offset of the sentence start in the passage `text`, on a code point boundary.",
    )
    end: int = Field(
        ..., description="UTF-8 byte offset of the sentence end, exclusive."
    )


class TokenCountSource(Enum):
    local_tokenizer = "local_tokenizer"
    byte_bound = "byte_bound"
    mixed = "mixed"


class ContextInfo(BaseModel):
    token_count_source: TokenCountSource = Field(
        ...,
        description="`local_tokenizer` counts in the vocabulary of the index's bundled\nembedding model (an index with its own vectors never uses it).\n`byte_bound` uses the text length in bytes, an upper bound for any\ntokenizer that spends at least one byte per token. `mixed` is both.\nA `local_tokenizer` count is not the count of the client's own model.\n",
    )
    budget: int
    tokens_used: int = Field(
        ..., description="Sum of `tokens` over the returned results; at most `budget`."
    )
    candidates: int = Field(
        ..., description="Size of the pool the budget was applied to."
    )
    dropped_duplicates: int
    dropped_over_budget: int = Field(
        ...,
        description="Passages skipped because they did not fit the budget left at their turn.",
    )


class Metadata(BaseModel):
    model_config = ConfigDict(
        extra="allow",
    )
    __annotations__ = {
        "__pydantic_extra__": Dict[str, Any],
    }
    document_id: int | None = Field(
        None,
        description="Internal per-batch document counter. NOT a stable or\nglobally unique document identity -- it is 0 for every\nchunk ingested through the precomputed-vector path, and\ncan repeat across compactions. `group_by` does not use\nit; use the result's own `id` to identify a document.\n",
    )
    chunk_index: int | None = Field(
        None, description="Chunk index within the document."
    )
    chunk_count: int | None = Field(
        None,
        description="How many candidates for this result's document (grouped\nby `id`) appeared in the over-fetched pool the server\nexamined before applying `max_per_doc` -- not the\ndocument's true total chunk count in the index. Present\nonly when the request set `group_by`.\n",
    )
    repo_id: str | None = Field(None, description="Repository ID for RBAC filtering.")
    file_path: str | None = Field(None, description="File path within the repository.")
    commit_sha: str | None = Field(None, description="Git commit SHA.")


class SearchResult(BaseModel):
    id: str | None = Field(
        None,
        description="Document identifier. Returns the client-provided external ID\nwhen available, otherwise falls back to the integer chunk index\nformatted as a string.\n",
    )
    text: str | None = None
    score: float | None = Field(
        None,
        description="First-stage cosine similarity (higher is better). Always\npopulated, regardless of whether reranking ran. Clients can\nrely on this single scale across rerank and non-rerank\nrequests.\n",
    )
    rerank_score: float | None = Field(
        None,
        description="Cross-encoder relevance score, in the reranker's native\nscale (typically roughly -10 to 10 for bge-reranker-v2-m3).\nPresent only when the request set `rerank=true` AND the\nserver applied the reranker successfully. Absent when the\nserver has no reranker, the request didn't ask for rerank,\nor the reranker errored and the server fell back to\nfirst-stage results. Clients that want the post-rerank\norder should sort by `rerank_score` when present and fall\nback to `score` otherwise.\n",
    )
    path: list[RelatedHop] | None = Field(
        None,
        description="Set by a related walk (`hops` of 2 or 3): the best path from the\nsource to this document, the source left out. `score` is then the\nproduct of the path's hop scores. A path of one hop marks a direct\nrelated document that fills a walk on a small index.\n",
    )
    support: int | None = Field(
        None,
        description="Set by a related walk; the number of paths the walk found to this document.",
    )
    tokens: int | None = Field(
        None,
        description="Set with `context_budget`; the token count of `text`, counted as `context.token_count_source` says.",
    )
    cite: list[Citation] | None = Field(
        None,
        description="Set with `context_budget` on a text query; up to 2 sentences of\n`text` that best match the query, in text order. Absent for a\nvector query or when no sentence shares a query term.\n",
    )
    direct_score: float | None = Field(
        None,
        description="Set by a related walk; the similarity of this document to the\nsource itself. A path score well above it marks a relation that a\ndirect related search would rank low.\n",
    )
    metadata: Metadata | None = Field(
        None, description="Chunk metadata merged with arbitrary user metadata."
    )


class SearchResponse(BaseModel):
    exhaustive: bool | None = Field(
        None,
        description="Set by a related walk: true when no path the walk left unexplored\ncan score above its k-th result, so the top k are the best paths\nof the whole walk; false when pruning may have hidden a better\npath.\n",
    )
    recency_applied: bool | None = Field(
        None, description="Set to true when the request carried a `recency` boost."
    )
    results: list[SearchResult] | None = None
    total: int | None = Field(
        None, description="Number of results returned, after any `min_score` threshold."
    )
    answerable: bool | None = Field(
        None,
        description="Set only when the request carries `min_score` and it was applied.\nFalse when no result reached the threshold, so the index holds\nnothing relevant by that measure.\n",
    )
    min_score_applied: bool | None = Field(
        None,
        description="Set only when the request carries `min_score`. False when\n`min_score_on` is `rerank_score` and the reranker did not run; the\nresults are then unfiltered and `answerable` is absent.\n",
    )
    context: ContextInfo | None = None
    partial: bool | None = Field(
        None, description="Whether one or more shards did not return complete results."
    )
    shards_total: int | None = Field(
        None, description="Total shards targeted by a sharded search."
    )
    shards_ok: int | None = Field(
        None, description="Shards that returned complete results."
    )
    shards_probed: int | None = Field(
        None,
        description="Shards the query visited. Lower than shards_total when content routing pruned shards that cannot hold a closer result.",
    )
    degraded_shards: list[str] | None = Field(
        None, description="Identifiers of degraded shards, when present."
    )
    rerank_applied: bool | None = Field(
        None,
        description="Whether the server applied reranking. Absent when reranking was not\nrequested. On a single-node response it is set only for an index with\nits own `reranker_url`: `false` means that reranker failed (or no\nresult had text) and the rows are first-stage. A sharded response always\nsets it when `rerank` was requested.\n",
    )


class Status4(Enum):
    compacting = "compacting"


class CompactResponse(BaseModel):
    index_id: str | None = None
    status: Status4 | None = Field(
        None,
        description="Always `compacting`, never `compacted`: compaction runs in the\nbackground and nothing has been merged when this returns. Track\ncompletion via GET /v1/jobs.\n",
    )
    message: str | None = None
    shards: list[str] | None = Field(
        None,
        description="Shard keys (`<index_id>#<seq>`) that this call queued next to the\nindex itself. Absent when this node hosts no sibling shard of\nthe index.\n",
    )


class Status5(Enum):
    cleared = "cleared"


class ClearResponse(BaseModel):
    index_id: str | None = None
    status: Status5 | None = None
    message: str | None = None


class LiveStatsResponse(BaseModel):
    index_id: str | None = None
    is_live: bool | None = Field(
        None, description="Whether the index is currently loaded in memory."
    )
    dimension: int | None = Field(
        None,
        description="Embedding dimension (present in both live and non-live responses).",
    )
    base_chunks: int | None = Field(
        None, description="Number of chunks in the compacted base graph."
    )
    delta_chunks: int | None = Field(
        None, description="Number of chunks in the uncompacted delta layer."
    )
    frozen_chunks: int | None = Field(
        None,
        description="Chunks rotated out of the active delta and not yet folded into the new base by an in-flight compaction (delta-A). Already counted in total_chunks/live_chunks so those totals don't visibly drop during a compaction window; reported separately so delta_chunks keeps its established meaning (active delta-B only). Always 0 in the not-loaded fallback.",
    )
    total_chunks: int | None = Field(None, description="Total chunks (base + delta).")
    deleted_chunks: int | None = Field(None, description="Number of deleted chunks.")
    live_chunks: int | None = Field(
        None, description="Active chunks (total - deleted)."
    )
    documents: int | None = Field(None, description="Number of documents.")
    is_dirty: bool | None = Field(
        None, description="Whether the delta layer has uncompacted changes."
    )
    base_bytes: int | None = Field(
        None, description="On-disk size of the compacted base index directory."
    )
    delta_bytes: int | None = Field(
        None, description="On-disk size of the uncompacted delta layer files."
    )
    embedding_sidecar_bytes: int | None = Field(
        None,
        description="On-disk size of embedding-derived files kept in the index (quantized codes/models, PCA, hub cache).",
    )
    raw_bytes: int | None = Field(
        None,
        description="Uncompressed baseline: what the live chunks' embeddings would weigh as full float32 (live_chunks * dimension * 4). Pair with index_size_bytes for the storage-savings ratio.",
    )
    index_size_bytes: int | None = Field(
        None,
        description="Persisted on-disk index size (base_bytes + delta_bytes). 0 in the not-loaded fallback where a disk walk isn't performed.",
    )
    compression_ratio: float | None = Field(
        None,
        description="raw_bytes / index_size_bytes (how many times smaller the index is than the raw float32 vectors). 0 before anything is persisted.",
    )
    base_deleted_chunks: int | None = Field(
        None,
        description="Rebuild advisory (live responses only): number of tombstoned chunks in the compacted base. Always 0 in the not-loaded fallback.",
    )
    base_deleted_fraction: float | None = Field(
        None,
        description="Rebuild advisory: fraction of the compacted base that is tombstoned (base_deleted_chunks / base size). Always 0 in the not-loaded fallback.",
    )
    rebuild_recommended: bool | None = Field(
        None,
        description="Rebuild advisory: true when base_deleted_fraction exceeds the ~5% threshold. Advisory only -- the server never auto-compacts on it. Always false in the not-loaded fallback.",
    )
    num_chunks: int | None = Field(
        None,
        description="Chunk count: the live chunk count of a loaded index, or the stored count from\nmetadata in the fallback.\n",
    )
    num_docs: int | None = Field(
        None,
        description="Document count: the live document count of a loaded index, or the stored count\nfrom metadata in the fallback.\n",
    )


class ImportDocumentsRequest(BaseModel):
    documents: list[Document] = Field(..., min_length=1)


class Status6(Enum):
    processing = "processing"


class ImportDocumentsResponse(BaseModel):
    imported: int | None = None
    document_ids: list[int] | None = Field(
        None,
        description="Numbers of the import queue, in the order of the request. They are not document IDs of the\nindex, so do not send them to another route. Use `external_ids`.\n",
    )
    external_ids: list[str] | None = Field(
        None,
        description="The external ID of each document, in the order of the request. It is the `id` of the\ndocument, or an ID that the server makes. It names the document in\n`DELETE .../documents/by-external-id` and in `GET .../documents`.\n",
    )
    index_id: str | None = None
    pending_total: int | None = None
    status: Status6 | None = None
    message: str | None = None


class PendingStatusResponse(BaseModel):
    index_id: str | None = None
    pending_count: int | None = None


class ProcessPendingResponse(BaseModel):
    index_id: str | None = None
    processed: int | None = None
    chunks_created: int | None = None
    chunk_ids: list[str] | None = Field(
        None, description="store.ChunkID values -- strings, as in AddDocumentsResponse."
    )


class Status7(Enum):
    cleared = "cleared"


class ClearPendingResponse(BaseModel):
    index_id: str | None = None
    status: Status7 | None = None
    message: str | None = None


class SyncDocumentInput(BaseModel):
    resource_id: str | None = Field(
        None, description="Deduplication key. Required when `shared` is true.\n"
    )
    text: str | None = Field(None, description="Document text content.")
    metadata: dict[str, str] | None = Field(
        None,
        description="Key-value metadata. Recognized keys include: `repo_id`,\n`file_path`, `commit_sha`, `title`, `author`, `url`,\n`resource_type`, `created_at` (RFC3339), `author_email`,\n`source_id`, `source_name`, `connector_id`, `content_id`,\n`content_type`, `thread_id`.\n",
    )


class SyncDocumentsRequest(BaseModel):
    user_id: str = Field(
        ...,
        description="ID of the user performing the sync.",
        pattern="^[a-zA-Z0-9_-]{1,64}$",
    )
    source_type: str = Field(
        ...,
        description="Integration source type (e.g. `github`, `confluence`, `slack`,\n`gmail`, `gdocs`).\n",
        pattern="^[a-zA-Z0-9_-]{1,64}$",
    )
    shared: bool | None = Field(
        False,
        description="When true, documents are added to a shared org-level index with\ndeduplication by `resource_id`. When false, documents go to the\nuser's personal index.\n",
    )
    documents: list[SyncDocumentInput] = Field(..., min_length=1)


class IndexType(Enum):
    personal = "personal"
    shared = "shared"


class SyncDocumentsResponse(BaseModel):
    synced: int | None = None
    org_id: str | None = None
    user_id: str | None = None
    source_type: str | None = None
    index_type: IndexType | None = None


class MultiSearchRequest(BaseModel):
    query: str = Field(..., description="Text query for semantic search.")
    k: int | None = Field(
        0,
        description="Maximum results. 0 (default), a negative value or a value above 10000 means 10000.\n",
    )
    max_results: int | None = Field(
        None, deprecated=True, description="Deprecated: use `k` instead."
    )
    sources: list[str] | None = Field(
        None,
        description='Filter by source types (e.g. `["github", "slack"]`). Empty\nsearches all discovered sources.\n',
    )
    ef_search: int | None = Field(
        500,
        description="Search expansion factor for HNSW traversal. 0 or a negative value means 500; above 2000 is clamped to 2000.",
        le=2000,
    )
    include_text: bool | None = Field(
        False, description="Include chunk text content in results."
    )
    start_time: int | None = Field(
        None,
        description="Unix timestamp -- only return results created after this time.",
    )
    end_time: int | None = Field(
        None,
        description="Unix timestamp -- only return results created before this time.",
    )
    distance_threshold: float | None = Field(
        0.5,
        description="Maximum cosine distance for results. Lower values mean stricter\nmatching (0 = perfect match, 1 = orthogonal). Values less than or\nequal to zero are treated as the default (0.5).\n",
    )


class MultiSearchResult(BaseModel):
    chunk_id: int | None = None
    text: str | None = Field(
        None, description="Chunk text (only when `include_text` is true)."
    )
    distance: float | None = Field(
        None, description="Cosine distance from query (lower is better)."
    )
    source_type: str | None = None
    repo_id: str | None = None
    metadata: dict[str, Any] | None = Field(
        None,
        description="Metadata fields such as `file_path`, `commit_sha`, `title`,\n`url`, `author_name`, `author_email`, `source_id`,\n`source_name`, `connector_id`, `content_id`, `content_type`,\n`thread_id`, `resource_id`, `owner_user_id`.\n",
    )
    created_at: int | None = Field(
        None, description="Unix timestamp when the content was created."
    )
    shared: bool | None = Field(
        None, description="Whether this result is from a shared index."
    )


class MultiSearchResponse(BaseModel):
    results: list[MultiSearchResult] | None = None
    total: int | None = None
    query: str | None = None
    org_id: str | None = None
    user_id: str | None = None


class Deleted(Enum):
    boolean_True = True


class DeleteTenantResponse(BaseModel):
    deleted: Deleted | None = None
    tenant_id: str | None = None
    name: str | None = None


class EmbeddingBackend1(Enum):
    ollama = "ollama"
    openai = "openai"
    local_onnx = "local_onnx"


class SwitchEmbeddingModelRequest(BaseModel):
    embedding_backend: EmbeddingBackend1 = Field(
        ...,
        description="Destination embedding backend. The HTTP API intentionally\nrejects `mock` — it is CLI-only.\n",
    )
    model: str = Field(
        ...,
        description="Destination model identifier.",
        max_length=256,
        pattern="^[A-Za-z0-9._:/\\-]{1,256}$",
    )
    dimension: int = Field(
        ...,
        description="Expected output dimension for the destination model.",
        ge=1,
        le=8192,
    )
    endpoint_override: str | None = Field(
        None,
        description="Optional URL (ollama / openai) or filesystem path\n(local_onnx) to override the default endpoint. Endpoints\nwith shell metacharacters are rejected.\n",
    )
    api_key: str | None = Field(
        None,
        description="Optional API key for the destination backend. Carried in\nmemory only — never echoed back in the job JSON.\n",
    )


class Status8(Enum):
    queued = "queued"


class SwitchEmbeddingModelResponse(BaseModel):
    job_id: str | None = None
    status: Status8 | None = None


class JobProgress(BaseModel):
    chunks_done: int | None = None
    chunks_total: int | None = None


class Kind(Enum):
    reembed = "reembed"
    compaction = "compaction"
    backup = "backup"
    restore = "restore"


class Status9(Enum):
    queued = "queued"
    running = "running"
    completed = "completed"
    failed = "failed"


class Job(BaseModel):
    job_id: str | None = None
    kind: Kind | None = Field(
        None,
        description="`reembed` is a hot model switch. `compaction`, `backup` and `restore` are records of\nwork the schedulers and handlers run, listed so they show in the job views.\n",
    )
    tenant_id: str | None = None
    index_id: str | None = None
    status: Status9 | None = None
    progress: JobProgress | None = None
    created_at: AwareDatetime | None = None
    started_at: AwareDatetime | None = None
    completed_at: AwareDatetime | None = None
    error: str | None = None


class JobListResponse(BaseModel):
    jobs: list[Job] | None = None
    total: int | None = Field(None, description="Number of jobs in this page.")
    next_cursor: str | None = Field(
        None, description="Cursor to pass back as `?cursor=` for the next page."
    )


class Job1(Job):
    node: str | None = Field(None, description="The node that holds the job.")


class ClusterJobs(BaseModel):
    jobs: list[Job1] = Field(
        ..., description="The jobs of every node that answered, newest first."
    )
    nodes_down: list[str] = Field(
        ..., description="Nodes that did not answer or sent an unreadable answer."
    )
    total: int = Field(..., description="Number of jobs in `jobs`.")
    nodes_total: int = Field(..., description="Number of nodes that the cluster knows.")
    nodes_ok: int = Field(..., description="Number of nodes that answered.")
    partial: bool = Field(
        ..., description="True when one or more nodes did not answer."
    )


class GCResponse(BaseModel):
    index_id: str
    deleted_count: int = Field(
        ..., description="Number of expired documents deleted by the sweep."
    )


class AdminGCResponse(BaseModel):
    deleted_count: int = Field(
        ..., description="Total expired documents deleted across all loaded indexes."
    )


class CleanupStaleFiles(BaseModel):
    removed: list[str] = Field(
        ...,
        description="Absolute paths removed (or, under dry_run, that would be removed).",
    )
    freed_bytes: int = Field(..., description="Size of the files in `removed`.")
    failed: int = Field(
        ...,
        description="Number of files whose removal or listing failed. The sweep goes on after each.",
    )
    protected: int = Field(
        ...,
        description="Number of stale-looking files kept because a running or resumable transfer uses their directory.",
    )
    error: str | None = Field(
        None,
        description="Set when the sweep did not run to the end, for example when the transfer\nstate was unreadable. Nothing is removed in that case.\n",
    )


class AdminBackupRow(BaseModel):
    id: str = Field(..., description="Opaque backup id, also the storage key prefix.")
    tenant_id: str
    tenant_name: str = Field(
        ..., description="Empty when the owning tenant no longer exists."
    )
    index_id: str
    index_name: str = Field(
        ..., description="Empty when the owning index no longer exists."
    )
    created_at: AwareDatetime
    total_size: int
    num_chunks: int


class AdminBackupList(BaseModel):
    backups: list[AdminBackupRow]
    next_cursor: str = Field(
        ..., description="Opaque cursor for the next page. Empty on the last page."
    )
    total: int = Field(
        ..., description="Count of backups matching the filters, before paging."
    )


class BackupScheduleStatus(BaseModel):
    enabled: bool = Field(
        ...,
        description="True once a scheduler is running (--backup-cron and either --backup-dir or --backup-s3-bucket set).",
    )
    schedule: str | None = Field(
        None,
        description="The cron spec the scheduler was started with.",
        examples=["0 2 * * *"],
    )
    keep: int = Field(
        ..., description="Number of backups retained per index after each run."
    )
    interval_seconds: int | None = Field(
        None, description="Cadence derived from the cron spec, in seconds."
    )
    next_run: AwareDatetime | None = Field(
        None, description="Timestamp of the next scheduled run."
    )
    last_run: AwareDatetime | None = Field(
        None, description="Timestamp of the most recent run, successful or not."
    )
    last_success: AwareDatetime | None = Field(
        None, description="Timestamp of the most recent successful run."
    )
    last_run_ok: bool | None = Field(
        None, description="Whether the most recent run succeeded."
    )
    runs_ok: int = Field(
        ..., description="Total successful runs since the process started."
    )
    runs_failed: int = Field(
        ..., description="Total failed runs since the process started."
    )


class State(Enum):
    alive = "alive"
    suspect = "suspect"
    dead = "dead"


class ClusterNodeView(BaseModel):
    id: str | None = None
    addr: str | None = None
    zone: str | None = None
    state: State | None = None
    last_seen: AwareDatetime | None = None


class ClusterShardView(BaseModel):
    id: str | None = None
    primary: str | None = None
    replicas: list[str] | None = None
    zone_placement: dict[str, str] | None = None


class ListClusterNodesResponse(BaseModel):
    nodes: list[ClusterNodeView] | None = None
    leader: str | None = None


class ListClusterShardsResponse(BaseModel):
    shards: list[ClusterShardView] | None = None
    rf: int | None = Field(None, description="Configured replication factor.")


class Status10(Enum):
    ok = "ok"
    degraded = "degraded"
    unhealthy = "unhealthy"


class ClusterHealthResponse(BaseModel):
    status: Status10 | None = None
    cluster_size: int | None = None
    alive_nodes: int | None = None
    raft_has_leader: bool | None = None
    under_replicated_shards: int | None = None


class Role(Enum):
    admin = "admin"
    editor = "editor"
    viewer = "viewer"


class CreateAPIKeyRequest(BaseModel):
    user_id: str = Field(
        ...,
        description="Owning user ID (`u_` prefix). Without `role`, it must name an\nexisting user inside the tenant. With `role`, it may name a new\nprincipal: the key record stores the role.\n",
    )
    name: str = Field(..., description="Human-readable label stored alongside the key.")
    role: Role | None = Field(
        None,
        description="Role the key carries. Required when `user_id` does not name an\nexisting user. When it names one, the role must equal that\nuser's role. Mint an `admin` key first: once a tenant has a key,\nonly an admin key of that tenant can create or revoke keys.\n",
    )


class CreateAPIKeyResponse(BaseModel):
    id: str = Field(..., description="Stable key identifier (e.g. `k_abc123`).")
    name: str
    user_id: str
    plaintext: str = Field(
        ...,
        description="The plaintext API token. RETURNED EXACTLY ONCE. The server\nstores only the argon2id hash; losing this value requires\nrotating the key.\n",
    )
    created_at: AwareDatetime


class APIKeyListItem(BaseModel):
    id: str
    user_id: str
    name: str
    created_at: AwareDatetime
    last_used_at: AwareDatetime | None = Field(
        None, description="Set when the key has been validated at least once."
    )


class ListAPIKeysResponse(BaseModel):
    api_keys: list[APIKeyListItem]


class Provider(Enum):
    openai = "openai"
    ollama = "ollama"
    anthropic = "anthropic"


class LLMSettings(BaseModel):
    provider: Provider | None = None
    model: str | None = None
    api_key: str | None = Field(
        None,
        description="On read this field is masked (`***` + last four characters).\nOn write a masked sentinel preserves the existing key.\n",
    )
    base_url: str | None = Field(
        None,
        description="Optional base URL override. SSRF-validated server-side: only\npublic http and https hosts are accepted, whatever the\nembedding-endpoint switches say.\n",
    )
    temperature: float | None = None
    max_tokens: int | None = None


class LLMSettingsPatch(BaseModel):
    provider: Provider | None = None
    model: str | None = None
    api_key: str | None = None
    base_url: str | None = None
    temperature: float | None = None
    max_tokens: int | None = None


class LicenseEntitlements(BaseModel):
    max_tenants: int | None = None
    max_memory_bytes: int | None = None
    max_cpu: int | None = None
    max_disk_bytes: int | None = None


class State1(Enum):
    unlicensed = "unlicensed"
    active = "active"
    grace = "grace"
    expired = "expired"
    mismatch = "mismatch"


class LicenseStatus(BaseModel):
    state: State1 | None = None
    license_id: str | None = None
    not_after: int | None = Field(
        None, description="Unix timestamp the license expires, if bound."
    )
    entitlements: LicenseEntitlements | None = None
    current_fingerprint: str | None = None
    bound_fingerprint: str | None = Field(
        None, description="Fingerprint the license is bound to, if activated."
    )
    fingerprint_match: bool | None = None
    grace_deadline: int | None = Field(
        None, description="Unix timestamp the grace period ends, if in the grace state."
    )
    last_error: str | None = None


class LicenseAuditEvent(BaseModel):
    time: AwareDatetime | None = None
    state: str | None = None
    detail: str | None = None


class ListDocumentEntry(BaseModel):
    id: str | None = Field(None, description="The document's external ID.")
    text: str | None = None
    metadata: dict[str, Any] | None = None


class ListDocumentsResponse(BaseModel):
    documents: list[ListDocumentEntry] | None = None
    next_cursor: str | None = Field(
        None,
        description="Cursor to pass back as `?cursor=` for the next page. Absent on the last page. A\npartial page always carries it.\n",
    )
    partial: bool | None = Field(
        None,
        description="Whether one or more shards did not answer, so the page can lack their documents.\nSet only for an index with more than one shard, like the three fields below.\n",
    )
    shards_total: int | None = Field(None, description="Shards of the index.")
    shards_ok: int | None = Field(None, description="Shards that answered this page.")
    degraded_shards: list[str] | None = Field(
        None, description="Identifiers of the shards that did not answer, when present."
    )


class ListShardStatus(BaseModel):
    partial: bool
    shards_total: int
    shards_ok: int
    degraded_shards: list[str] | None = None


class BatchSearchResult(BaseModel):
    exhaustive: bool | None = Field(
        None,
        description="As `SearchResponse.exhaustive`, for a related walk in the batch.",
    )
    results: list[SearchResult] | None = None
    total: int | None = None
    answerable: bool | None = Field(
        None,
        description="As `SearchResponse.answerable`, for a query that sets `min_score`.",
    )
    min_score_applied: bool | None = Field(
        None,
        description="As `SearchResponse.min_score_applied`, for a query that sets `min_score`.",
    )
    context: ContextInfo | None = None
    error: str | None = Field(
        None,
        description="Set when this one query failed, with an empty `results` and a `total` of 0; the rest of the batch is unaffected.",
    )


class BatchSearchResponse(BaseModel):
    responses: list[BatchSearchResult] | None = Field(
        None, description="One entry per request query, in the same order."
    )


class Flushed(Enum):
    boolean_True = True


class FlushIndexResponse(BaseModel):
    flushed: Flushed | None = None


class Rebuilt(Enum):
    boolean_True = True


class RebuildGraphResponse(BaseModel):
    rebuilt: Rebuilt | None = None
    chunks: int | None = Field(
        None, description="Number of chunks the delta graph was rebuilt from."
    )
    wall_ms: int | None = Field(
        None, description="Wall-clock rebuild time in milliseconds."
    )


class CompactAllSkipped(BaseModel):
    index_id: str | None = None
    reason: str | None = None


class CompactAllResponse(BaseModel):
    tenant_id: str | None = None
    total_indexes: int | None = None
    queued: list[str] | None = Field(
        None, description="IDs of indexes newly scheduled by this request."
    )
    queued_count: int | None = None
    skipped: list[CompactAllSkipped] | None = Field(
        None,
        description="Indexes already queued or in flight, skipped rather than re-queued.",
    )
    skipped_count: int | None = None
    message: str | None = None


class State2(Enum):
    unknown = "unknown"
    verified = "verified"
    mismatch = "mismatch"
    external_unverified = "external_unverified"
    external_agree = "external_agree"
    external_diverged = "external_diverged"
    empty = "empty"


class EmbedSpaceIndexRow(BaseModel):
    index_id: str | None = None
    tenant_id: str | None = None
    loaded: bool | None = Field(
        None,
        description="Whether this index is currently resident in memory (vs. classified by peeking its on-disk header).",
    )
    state: State2 | None = Field(
        None,
        description="empty means the index holds no vectors (num_chunks == 0), so\nthere is nothing to compare -- not a risk signal. It takes\nprecedence over every other state, including a stamped mismatch\nor an external state.\n",
    )
    embed_fingerprint: str | None = Field(
        None, description="The index's own stored embedding fingerprint."
    )
    detail: str | None = None
    num_chunks: int | None = Field(
        None,
        description='This index\'s chunk count. 0 is exactly the condition that\nresolves state to "empty".\n',
    )
    checked_at: AwareDatetime | None = Field(
        None,
        description="When this row's state was last resolved. Absent if never checked.",
    )


class Policy(Enum):
    warn = "warn"
    refuse_search = "refuse_search"
    refuse_open = "refuse_open"


class EmbedSpaceAdminResponse(BaseModel):
    server_model: str | None = Field(
        None, description="Model name of the process-wide serving embedder."
    )
    server_dimension: int | None = None
    server_embed_fingerprint: str | None = None
    policy: Policy | None = Field(
        None,
        description="Fleet-level mismatch policy resolved from\nGRAPHANN_EMBEDDER_MISMATCH_POLICY. Global only -- per-index\nallow-list overrides are visible on each index's own status\nendpoint, not here.\n",
    )
    counts: dict[str, int] | None = Field(
        None,
        description='Count of indexes per state. Always has all seven\nEmbedSpaceState keys present, even at zero, so callers can\ndistinguish "no indexes in this state" from "this state\ndoesn\'t exist". sum(counts.values()) == len(indexes).\n',
    )
    indexes: list[EmbedSpaceIndexRow] | None = None


class APIKeyStatusTenantRow(BaseModel):
    tenant_id: str
    tenant_name: str
    active_keys: int = Field(
        ..., description="Number of active (non-revoked) API keys this tenant holds."
    )
    locked: bool = Field(
        ...,
        description="Whether the tenant may be addressed only with one of its own\nkeys (the per-tenant key rule): active_keys > 0 AND the rule's\nkill switch (GRAPHANN_TENANT_KEY_ENFORCEMENT=off) is not set.\n",
    )


class APIKeyStatusResponse(BaseModel):
    tenants: list[APIKeyStatusTenantRow] = Field(
        ...,
        description="Scoped to the caller: every tenant for a node admin, only the\ncaller's own tenant for a tenant-authenticated caller, or\nevery tenant except keyed ones for an anonymous caller.\n",
    )
    strict_auth: bool
    admin_token_configured: bool = Field(
        ...,
        description="Whether the node admin token (--admin-token) is set. Never the token itself.",
    )
    metrics_public: bool
    tenant_key_enforcement: bool = Field(
        ..., description="False only when GRAPHANN_TENANT_KEY_ENFORCEMENT=off."
    )


class BackupChunkInfo(BaseModel):
    key: str | None = Field(None, description="Storage key for this chunk.")
    size: int | None = Field(None, description="Compressed on-storage size in bytes.")
    sha256: str | None = None
    uncompressed_size: int | None = None


class BackupMeta(BaseModel):
    tenant_id: str | None = None
    index_id: str | None = None
    graphann_version: str | None = None
    description: str | None = None
    labels: dict[str, str] | None = None


class BackupManifest(BaseModel):
    version: int | None = None
    id: str | None = Field(
        None, description="Same value as the backup id returned alongside the manifest."
    )
    created_at: AwareDatetime | None = None
    meta: BackupMeta | None = None
    chunks: list[BackupChunkInfo] | None = None
    total_size: int | None = None


class CreateBackupResponse(BaseModel):
    backup_id: str | None = None
    manifest: BackupManifest | None = None


class BackupSummary(BaseModel):
    ID: str | None = None
    TenantID: str | None = None
    IndexID: str | None = None
    CreatedAt: AwareDatetime | None = None
    TotalSize: int | None = None
    NumChunks: int | None = None


class ListBackupsResponse(BaseModel):
    backups: list[BackupSummary] | None = None


class RestoreBackupRequest(BaseModel):
    dest_index: str = Field(
        ...,
        description="Must be a new, unused index id -- restore creates it and refuses to overwrite an existing index (index ids are global across tenants).",
    )
    name: str | None = Field(
        None,
        description='Display name for the restored index. Defaults to "<source name> (restored)" when omitted.',
    )
    apply_later_deletes: bool | None = Field(
        False,
        description="Also remove from the restored index the document IDs that the source index no longer holds.\nThe server cannot do this when the source index is gone, was created after the backup, or\nwhen it runs with --raft. The restore still succeeds and `later_deletes` is `not_applied`.\n",
    )


class Status11(Enum):
    restored = "restored"


class LaterDeletes(Enum):
    applied = "applied"
    not_applied = "not_applied"


class RestoreBackupResponse(BaseModel):
    status: Status11 | None = None
    index_id: str | None = None
    later_deletes: LaterDeletes | None = None
    warning: str | None = Field(
        None,
        description="Always set. States what the restored index can hold that was deleted or changed after the backup.",
    )
    deleted_ids: int | None = Field(
        None, description="Number of document IDs removed by apply_later_deletes."
    )


class Status12(Enum):
    deleted = "deleted"


class DeleteBackupResponse(BaseModel):
    status: Status12 | None = None


class ErrorEnvelope(BaseModel):
    error: APIError


class IndexInfo(BaseModel):
    id: str | None = None
    tenant_id: str | None = None
    name: str | None = None
    description: str | None = None
    status: Status2 | None = None
    error: str | None = None
    num_docs: int | None = Field(
        None,
        description="In cluster mode, the cluster total when `cluster.shards_ok` is above zero.",
    )
    num_chunks: int | None = Field(
        None,
        description="In cluster mode, the cluster total when `cluster.shards_ok` is above zero.",
    )
    dimension: int | None = None
    created_at: AwareDatetime | None = None
    updated_at: AwareDatetime | None = None
    cluster: ClusterIndexCounts | None = None
    last_compacted_at: AwareDatetime | None = Field(
        None,
        description="Wall-clock time of the most recent successful compaction. Absent when the index\nwas never compacted (fresh, or compacted before this field existed); callers fall\nback to `created_at` in that case.\n",
    )
    created_by: str | None = Field(
        None, description="User ID of the index's creator, if known."
    )
    path: str | None = Field(
        None, description="On-disk directory the index is stored under."
    )
    metadata: dict[str, str] | None = Field(
        None, description="Arbitrary operator-set key/value metadata for this index."
    )
    compression: Compression | None = Field(
        None,
        description="Currently configured compression mode. Reflects the value set at\ncreation time (or the server default when the request omitted it).\nEmpty string indicates a legacy index that predates this field; it\nwill adopt the server default at the next compaction.\n",
    )
    approximate: bool | None = Field(
        None,
        description="True when this index is in approximate-only mode: PQ-mode search\nskips the exact rerank step. See `CreateIndexRequest.approximate`\nfor the full contract. Always false for non-PQ indexes.\n",
    )
    vectors_external: bool | None = Field(
        None,
        description="True once the index has ingested at least one client-supplied\n(precomputed) vector -- meaning the stored vectors/codes live\nin the CLIENT's embedding space, not the server embedder's.\nOnce set, compacted search paths rank candidates in the\nindex's own code space and never re-embed candidate texts for\nreranking.\n",
    )
    chunk_size: int | None = Field(
        None,
        description="Per-index chunker override, if set via\n`CreateIndexRequest.chunk_size`. Absent/zero means the server\ndefault (512 bytes) is used. This is the REQUESTED size; the\neffective size used at chunking time is also capped by the\nindex's embedding model's token limit (see\n`CreateIndexRequest.chunk_size`) and may be smaller.\n",
    )
    chunk_overlap: int | None = Field(
        None,
        description="Per-index chunker overlap override, if set via\n`CreateIndexRequest.chunk_overlap`. Absent/zero means the\nserver default (50 bytes) is used. See\n`CreateIndexRequest.chunk_overlap` for how this interacts with\nthe embedding model's token-capped effective chunk size.\n",
    )
    embedding_backend: str | None = Field(
        None,
        description="Per-index embedding backend override, if configured. Empty\nfor the default (process-wide embedder). See\n`UpdateIndexRequest.embedding_backend`.\n",
    )
    embedding_model: str | None = Field(
        None,
        description="Per-index embedding model identifier, if `embedding_backend` is set.",
    )
    embedding_endpoint: str | None = Field(
        None, description="Per-index embedding backend base URL override, if set."
    )
    embedding_dimension: int | None = Field(
        None,
        description="Expected output dimension for the per-index embedding override, if set.",
    )
    embedding_api_key_env: str | None = Field(
        None,
        description="ENV VAR NAME holding the per-index embedding backend key, if set.",
    )
    reranker_url: str | None = Field(
        None,
        description="Per-index reranker URL, if set. Absent for an index on the server-wide reranker. See `CreateIndexRequest.reranker_url`.",
    )
    reranker_model: str | None = Field(
        None, description="Per-index reranker model name, if set."
    )
    reranker_api_key_env: str | None = Field(
        None, description="ENV VAR NAME holding the per-index reranker key, if set."
    )
    chunker_url: str | None = Field(
        None,
        description="Per-index external chunker URL, if set. Absent for an index on the in-process chunker. See `CreateIndexRequest.chunker_url`.",
    )
    chunker_api_key_env: str | None = Field(
        None, description="ENV VAR NAME holding the external chunker key, if set."
    )
    chunker_timeout_ms: int | None = Field(
        None, description="Chunker call timeout in milliseconds. Absent means 10000."
    )
    chunker_max_chunks: int | None = Field(
        None, description="Largest chunk count per document. Absent means 2000."
    )


class ListIndexesResponse(BaseModel):
    indexes: list[IndexInfo] | None = None
    total: int | None = None


class SearchRequest(BaseModel):
    query: str | None = Field(None, description="Text query for semantic search.")
    vector: list[float] | None = Field(
        None,
        description="Raw embedding vector for nearest-neighbor search. Mutually\nexclusive with `vector_b64` -- set one or the other, never\nboth.\n",
    )
    vector_b64: str | None = Field(
        None,
        description="The query vector as base64-encoded little-endian float32,\nthe same encoding accepted on ingest -- an alternative to\n`vector` that is cheaper to decode (query JSON decoding\nmeasured at 17.5% of server CPU under load). Mutually\nexclusive with `vector` -- set one or the other, never both.\n",
    )
    k: int | None = Field(
        10,
        description="Maximum number of results to return. 0 or a negative value means 10; above 10000 returns 400.",
        le=10000,
    )
    filter: SearchFilter | None = None
    recency: RecencyBoost | None = None
    rerank: bool | None = Field(
        False,
        description="When true, rescore the top-`candidate_k` HNSW candidates with the\nserver-configured cross-encoder reranker and return the top-`rerank_k`\n(or top-`k` if `rerank_k` is unset) by reranker score. Silently no-op\nwhen the server has no reranker configured (none of `--reranker-url`, `--reranker-builtin` or\n`--reranker-onnx-model` set),\nso flipping this on a non-rerank-aware deployment is safe.\n\nReranking only applies to the text-`query` path. Vector-only\nrequests ignore this flag (no text query to feed the cross-encoder).\n",
    )
    candidate_k: int | None = Field(
        None,
        description="Size of the first-stage candidate pool fed to the reranker. Effective\nonly when `rerank=true`. Defaults to `max(4*k, 50)`. Server clamps to\n`[k, 1000]`.\n",
        le=1000,
    )
    rerank_k: int | None = Field(
        None,
        description="Number of results to return AFTER reranking. Effective only when\n`rerank=true`. Defaults to `k`.\n",
    )
    ef_search: int | None = Field(
        None,
        description="Per-query HNSW search breadth (candidate list size). 0 (the\ndefault) uses the server default. Clamped to a maximum of\n2000.\n",
        ge=0,
        le=2000,
    )
    hybrid: bool | None = Field(
        False,
        description="Fuses the dense (semantic) results with a BM25 lexical\nranking via Reciprocal Rank Fusion (RRF), so rare-token /\nkeyword matches surface alongside semantic ones. Applies to\ntext `query` searches only -- ignored for vector-only\nrequests. Default false = dense-only. Safe to flip: falls\nback to dense-only results if the lexical index can't be\nbuilt.\n",
    )
    group_by: GroupBy | None = Field(
        None,
        description="Collapses results so no more than `max_per_doc` chunks from\nthe same source document appear in the response -- a\ndocument chunked into many pieces can otherwise flood top-k\nwith near-duplicate chunks and crowd out other relevant\ndocuments. Grouped by each result's own `id` (the document's\nclient-provided external ID, shared by every chunk of one\ndocument on every ingest path), not by the internal\n`document_id` in `metadata`. Only `\"document\"` is supported.\nUnset (the default) is dense-only, byte-identical to the\npre-`group_by` behavior. Requires `max_per_doc` to also be\nset. Not currently supported on a sharded index -- returns\n400. With `rerank`, `candidate_k` bounds the rerank pool\non an index with one chunk per document.\n",
    )
    max_per_doc: int | None = Field(
        None,
        description="Maximum chunks from the same document allowed in the\nresults. Required (>= 1) when `group_by` is set; an error if\n`group_by` is set and this is unset or less than 1. Ignored\n(no effect, no validation) when `group_by` is unset.\n",
        ge=1,
    )
    context_budget: ContextBudget | None = None
    related_to: str | None = Field(
        None,
        description="The external ID of a stored document. When set, the request is a\nrelated search from that document instead of a query: the server\nsums the vectors it holds for the document's live chunks (stored\nvectors for recent writes, decoded codes for compacted rows),\nnormalises the sum and searches from it. Results hold one entry\nper document and never the source itself, whatever its number of\nchunks. No text is embedded. Must not be combined with `query`,\n`vector`, `hybrid`, `rerank` or `group_by` (400); `k` is at most\n100. `filter` and `ef_search` apply as usual, and `filter` applies\nto every hop of a walk. Unknown or deleted document: 404. Not\nsupported on a sharded index (400). Empty (the default) leaves the\nsearch unchanged. The result cache does not apply.\n",
    )
    hops: int | None = Field(
        None,
        description="Length of a related walk; needs `related_to`. 1 (the default) is\nthe direct related search. With 2 or 3 the server expands the\n`fanout` best documents of each hop, ranks each hop by codes only,\nand scores a path as the product of its hop scores, each clamped\nto [0, 1]. Results are the documents reached at hop 2 or later,\nranked by their best path, with `path`, `support` and\n`direct_score` set, and the response sets `exhaustive`. A walk of\n2 hops runs 1 + `fanout` related searches; one of 3 runs\n1 + 2 * `fanout`. On an index too small for the walk to reach `k`\ndocuments, the result is filled with the source's direct related\ndocuments, each with a one-hop `path`.\n",
        ge=1,
        le=3,
    )
    fanout: int | None = Field(
        10,
        description="Documents each hop of a walk expands, and the length of each hop's\nlist. Needs `hops` of 2 or 3.\n",
        ge=1,
        le=50,
    )
    novel_only: bool | None = Field(
        False,
        description="Drop walk results that the source's own related list of its 50\nnearest documents already holds, so only documents reached through\nother documents remain. On an index too small to hold `k` documents\npast that list, the list is shortened so that `k` can remain. Needs\n`hops` of 2 or 3.\n",
    )
    diversity: float | None = Field(
        0,
        description="Weight of the diverse frontier pick of a walk. Each hop expands\nthe documents with the best path score minus `diversity` times\ntheir largest similarity to the documents it already picked, so\na near-duplicate or a same-template sibling of a picked document\nloses to a distinct one. 0 expands the `fanout` best paths. Needs\n`hops` of 2 or 3.\n",
        ge=0.0,
        le=1.0,
    )
    min_score: float | None = Field(
        None,
        description="Drop results whose `min_score_on` score is below this value, and\nadd `answerable` and `min_score_applied` to the response. Absent\nleaves the response unchanged. The threshold runs on the final\nlist, after rerank and `group_by`, so it never changes which\ncandidates the reranker sees. Needs `min_score_on`. Refused with\n`related_to`. Applies to `/search` and `/search/batch` only; gRPC\nand org search ignore it.\n\nScores are comparable within one embedding model, one index and\none reranker. A cosine threshold tuned on one index does not carry\nto another, and a threshold stays in force after an embedding or\nreranker change, so retune it then.\n",
    )
    min_score_on: MinScoreOn | None = Field(
        None,
        description="The score `min_score` compares. Required with `min_score`, with\nno default. `rerank_score` needs `rerank: true`; if the reranker\ndid not run (none configured, a failed call, or a vector-only\nquery) the results come back unfiltered and `min_score_applied`\nis false. `score` is refused with `hybrid: true`, because the\nhybrid order is RRF and not the order of `score`.\n",
    )


class OrgIndexListResponse(BaseModel):
    indexes: list[IndexInfo] | None = None
    total: int | None = None
    org_id: str | None = None
    user_id: str | None = None


class SharedIndexListResponse(BaseModel):
    indexes: list[IndexInfo] | None = None
    total: int | None = None
    org_id: str | None = None


class AdminCleanupResponse(BaseModel):
    removed: list[str] = Field(
        ...,
        description="Absolute paths removed (or, under dry_run, that would be removed).",
    )
    freed_bytes: int
    min_age: str = Field(
        ...,
        description="Minimum-age cutoff actually applied, as a Go duration string.",
        examples=["1h"],
    )
    dry_run: bool = Field(..., description="Echoes whether the sweep was a dry run.")
    stale_files: CleanupStaleFiles | None = None
    reembed_spills: list[str] | None = Field(
        None,
        description="Absolute paths of abandoned re-embed spill directories removed (or, under dry_run, that would be removed).",
    )


class BatchSearchRequest(BaseModel):
    queries: list[SearchRequest] = Field(
        ...,
        description="Up to 128 independent queries, each valid on its own against `/search`.",
        max_length=128,
        min_length=1,
    )
