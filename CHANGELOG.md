# Changelog

All notable changes to the `graphann` Python SDK are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
and the project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.21.0] - 2026-12-23

### Added

- `delete_chunk` on `Client` and `AsyncClient` deletes one chunk by the UUID from the `chunk_ids` of `add_documents`. It sends no body. It needs server v4.177.19 or later; an older server answers 400 and deletes nothing. `NotFoundError` with the code `chunk_uuid_unknown` means that compaction dropped the UUID. The text can still exist, so delete the document by external ID. After a retry, it can also mean that an earlier attempt deleted the chunk. `ErrorCode` has the member `chunk_uuid_unknown`.
- `ImportDocumentsResponse.external_ids` names each imported document, in the order of the request. Keep it to list, replace or delete the documents. `document_ids` are numbers of the import queue. Servers before v4.177.19 do not send `external_ids`, and the list is then empty.
- `Chunk.external_id` is set for an index with more than one shard.
- `Page.shards` holds the new model `ListShardStatus` for a page of `list_documents`. `partial` is true when a shard did not answer. `DocumentListPage` has the fields `partial`, `shards_total`, `shards_ok` and `degraded_shards`.
- The documentation shows how to continue a listing after an error: the same iterator repeats the request with the same cursor.

### Changed

- **Breaking:** `delete_chunks` no longer sends a request. It always raises `ConflictError`.
- The docstrings of `get_chunk`, `get_document`, `delete_document` and `bulk_delete_documents` state that the integer ID is for display. From server v4.177.19 these calls raise `ConflictError` when the ID names more than one item, and always on an index with more than one shard.
- `get_chunk` with a UUID on an index with more than one shard asks every replica from server v4.177.19. It raises `ServerError` (503 with `Retry-After`, retried) when a replica did not answer.
- `create_tenant` documents the 409 for an existing `id`. Only a call with the node admin token gets the existing tenant.
- The document listing drops an ID that the server sends again after a partial page. From the first partial page on, it keeps the returned IDs in memory. A listing without a partial page keeps none.
- The document listing by prefix now covers every shard of an index. The merged listing needs server v4.174.43 or later. An older server lists only the shard of the node that answers, and it sends no shard status.
- The vendored spec is from server commit `032c3198` (release v4.177.19).

### Deprecated

- `delete_chunks`. From server v4.177.19 every delete by integer chunk ID answers 409, and on an older server the ID can name a chunk of another document. `delete_chunks` now emits a `DeprecationWarning`, sends no request and raises `ConflictError`. The message names `delete_chunk` and `bulk_delete_by_external_ids`.


## [0.20.0] - 2026-12-22

### Security

- `Client` and `AsyncClient` escape every ID that they put in a URL path. Version 0.19.1 and older did not. An ID such as `../../t_2` could address another resource: `delete_index("t_1", "../../t_2")` sent `DELETE /v1/tenants/t_2`. Upgrade if an ID can come from untrusted input.
- An ID of `""`, `"."` or `".."` raises `ValueError`, and the client sends no request. `list_jobs("")` also raises. It listed the jobs of the node before.
- `repr` of `ApiKey`, `LLMSettings` and `HotModelSwitchRequest` does not show the key. The attribute and the JSON body keep it.

### Added

- `restore_backup` on `Client` and `AsyncClient` accepts `apply_later_deletes`. The server then removes from the restored index the document IDs that the source index no longer holds. The SDK sends the field only when you set it, because servers before v4.174.21 answer 400 to it.
- The restore response has the fields `later_deletes`, `warning` and `deleted_ids`.

### Changed

- The vendored spec is from server commit `dc7f198c` (release v4.174.24). It adds the restore fields and the chunk UUID form of get-chunk.
- The documentation of `get_chunk` states that it accepts the integer chunk ID or the UUID that ingest returns. The server accepts both. This needs server v4.174.24 or later: an older server answers 400 to a UUID. A UUID stops working after compaction, and the server then answers 404. On a sharded index a UUID can also answer 404 when another node holds the chunk. The response chunk ID stays an integer.
- **Breaking:** `user_id` is now a required argument of `create_api_key` on `Client` and `AsyncClient`, and a required field of `CreateApiKeyRequest`. The old default `""` always failed, because the server rejects an empty `user_id` with HTTP 400. A call without `user_id` now raises `TypeError` and sends no request. `user_id` stays keyword-only, so positional arguments do not change.

### Fixed

- `examples/quickstart.py` prints newlines, not a literal `\n`.
- It sends `GRAPHANN_ADMIN_KEY` as the node admin token, not as an API key.
- It sends `endpoint_override` only when `OLLAMA_URL` is set, because the server refuses a private address by default.
- The precomputed-vector example in `AGENTS.md` is valid input.
- The quickstart example now creates its API key. It passes a `user_id` with the `u_` prefix and `role="admin"`, which the server requires for a new user.
- The API key snippet in `AGENTS.md` does not print the key.
- A `null` list in a response reads as an empty list. The server sends `null` for a list that it does not set. `process_pending` and most other list calls raised `ValidationError`.
- `ListBackupsResponse.backups`, `BatchSearchResponse.responses`, `BatchSearchResult.results`, `CompactAllResponse.queued` and `skipped`, `EmbedSpaceAdminResponse.indexes` and `BackupManifest.chunks` are always lists. They were `None` when the server sent `null` or no list.

## [0.19.1] - 2026-12-21

### Fixed

- The SDK does not retry HTTP 429 with the error code `quota_exceeded`, because a retry cannot clear a quota. It still retries other 429 responses. The error type does not change.

### Changed

- The vendored spec is from server commit `5c925133` (release v4.172.49). It adds the 429 `QuotaExceeded` response to two operations.

## [0.19.0] - 2026-12-20

### Added

- `delete_user(tenant_id, user_id)` on `Client` and `AsyncClient` calls `DELETE /v1/tenants/{tenantID}/users/{userID}`. It removes the user record and every API key of the user. It returns `None` on HTTP 204 and raises `NotFoundError` on HTTP 404. On HTTP 503 it raises `ServerError` with `retry_after`. A retry finishes the delete.

### Changed

- The vendored spec is from server release v4.167.5 (commit `65f49a70`). It also holds the corrected `reembed_spills` and `Retry-After` text. The only contract change is the new operation `deleteUser`.

## [0.18.0] - 2026-12-19

### Added

- `ServerError.retry_after` carries the `Retry-After` header, in seconds, on HTTP 503. It is `None` when the header is absent and for every other 5xx status. `create_api_key` raises `ConflictError` on HTTP 409. `create_api_key` and `revoke_api_key` raise `ServerError` with `retry_after` on HTTP 503.

### Changed

- The vendored spec is from server commit `15f43538`. The spec text of the two API key operations did not change. A 409 or 503 on them needs a server from v4.154.4 or later.

## [0.17.0] - 2026-12-19

### Added

- `CleanupOrphansResponse.reembed_spills`: the abandoned re-embed spill directories that the server sweep removed. Under a dry run it lists the directories the sweep would remove. A response without the field decodes to an empty list.

### Changed

- The vendored spec is from server commit `c28465a1`. It documents that a backup of an index with no data answers 400.

## [0.16.0] - 2026-12-18

### Added

- `Index.cluster` (`ClusterIndexCounts`): documents, chunks, bytes, shards total, shards ok and partial. A cluster node sets it on an index read.
- `Client.list_cluster_jobs` and `AsyncClient.list_cluster_jobs` send `GET /v1/jobs?scope=cluster` and return `ClusterJobList`: the jobs of every node with `node`, plus `nodes_down`, `nodes_total`, `nodes_ok` and `partial`. They send no cursor, because the server refuses one.
- `tests/test_schema_fields.py` fails when a spec response property has no model field.

## [0.15.0] - 2026-12-18

### Added

- `compact_index` returns the optional `shards` list in its result: the shard keys (`<index_id>#<seq>`) that the call queued next to the index. The list is absent when the node hosts no sibling shard. The server sends it since v4.159.6.

### Changed

- `_generated.py` follows the server spec at `b69f9a84`. It adds `ClusterIndexCounts`, `ClusterJobs` and the `cluster` field of an index read.

## [0.14.0] - 2026-12-14

### Changed (breaking)

- No type change in this SDK.

### Added

- Client-side validation before a search is sent, and for each query of a batch: `min_score_on` without `min_score`, `min_score` without a valid `min_score_on`, a non-finite `min_score`, and `context_budget.tokens` outside 1 to 32768 now fail at once. `SearchRequest` raises the pydantic `ValidationError`. The SDKs do not check the combinations that need server state.

### Fixed

- Servers before v4.151.90 send `"results": null` for a search, a related search and an org multi-search that find nothing. Batch search is not affected: since server v4.91.35 a failed batch entry has `"results": []`, so the 0.13.0 note about batch `null` was wrong. `SearchResponse` and `MultiSearchResponse` now read `null` as an empty list. Before, `search`, `search_full` and `multi_search` raised `ValidationError`.

### Changed

- AGENTS.md lists the options the server refuses together in one table, and explains `recency.half_life`, `recency.field` and `context`.
- The tests pass `mypy .` and `ruff check .` on the whole python directory.

## [0.13.0] - 2026-12-14

### Added

- Search request fields `context_budget`, `min_score`, `min_score_on` and `recency` on `SearchRequest`, `Client.search`, `Client.search_full` and the async equivalents (models `ContextBudget` and `RecencyBoost`). Each is sent only when set.
- Search response fields `SearchResponse.answerable`, `min_score_applied`, `recency_applied` and `context`; `SearchResult.tokens` and `cite`.
- `BatchSearchResult.answerable`, `min_score_applied` and `context` in a batch search.
- `Index`, `CreateIndexRequest` and `UpdateIndexRequest` gain `chunker_url`, `chunker_api_key_env`, `chunker_max_chunks`, `chunker_timeout_ms` (milliseconds), `reranker_url`, `reranker_api_key_env` and `reranker_model`. `Client.create_index`, `Client.update_index` and the async equivalents accept the seven fields as keyword arguments. An empty `reranker_url` or `chunker_url` clears the group. The reranker and chunker are per-index services the server calls.
- `cleanup_orphans(stale_files=...)` on both clients sends `stale_files`; `CleanupOrphansResponse.stale_files` carries the sweep result.
- `ExternalChunkerRequest` and `ExternalChunkerResponse` describe the webhook that the server calls on an index with `chunker_url`. Use them to implement a chunker endpoint.
- `metadata_filter` accepts operator objects (`$eq`, `$ne`, `$gt`, `$gte`, `$lt`, `$lte`, `$in`, `$nin`, `$exists`).

### Notes

- The vendored spec comes from server commit `bb69c00c`. The server answers 502 `bad_gateway` for a failed external chunker and 429 `rate_limited` with `Retry-After` for a cluster search over its rate limit.

## [0.12.0] - 2026-11-06

### Added

- `SearchFilter.omit_metadata` drops the `metadata` field from every result. The server refuses it with 400 together with `group_by` or `recency`.

### Notes

- Note: the server spec has further fields (metadata_filter operators, recency, context_budget, min_score) that these SDKs do not yet type.

## [0.11.0] - 2026-11-03

### Added

- Related search and walks on `search` / `search_full` (sync and async):
  `related_to`, `hops` (1-3), `fanout` (1-50), `novel_only`, `diversity`
  (0-1). `related_to` needs no `query` or `vector`. `SearchRequest` carries
  the same fields, so `batch_search` entries accept them plus
  `group_by` / `max_per_doc`.
- `SearchResult.path` (list of new `RelatedHop` models), `support` and
  `direct_score`; `SearchResponse.exhaustive` and `shards_probed`;
  `BatchSearchResult.exhaustive`.
- `admin_token` client option (sync and async), sent as the
  `X-GraphANN-Admin-Token` header for node-level routes.
- `tests/test_spec_coverage.py`: fails by operationId when a spec operation
  has no SDK method call, for both clients.

### Changed

- Regenerated types from the spec (server c1834e3b). Constraint metadata
  (`k` <= 10000, `candidate_k` <= 1000, `ef_search` <= 2000) and the new
  job kinds `compaction`, `backup` and `restore`.

## [0.10.1] - 2026-09-30

### Changed

- Regenerated types from the refreshed spec. `ErrorCode` gains `bad_gateway`
  and `unprocessable_entity`. `TenantQuotaResponse`, `APIKeyStatusTenantRow`
  and `APIKeyStatusResponse` fields are now required (no longer `None`).

## [0.10.0] - 2026-09-30

### Added

- Quota, security and backup admin operations (sync and async):
  `get_tenant_quota`, `update_tenant_quota`, `get_api_key_status`,
  `list_all_backups` (filters `tenant_id`, `index_id`; keyset `limit` /
  `cursor`, returns `AdminBackupList` with `next_cursor` and `total`) and
  `get_backup_status`. New models `TenantQuotaResponse`,
  `UpdateTenantQuotaRequest`, `AdminBackupRow`, `AdminBackupList`,
  `BackupScheduleStatus`, `APIKeyStatusTenantRow`, `APIKeyStatusResponse`.
- Request options: `create_index(chunk_size=, chunk_overlap=)`,
  `search` / `search_full(group_by="document", max_per_doc=)`,
  `create_api_key(role=)` and `restore_backup(name=)`.
- Response fields: `AddDocumentsResponse.warnings`; `Index` chunker,
  embedding-override, `vectors_external`, `last_compacted_at`, `created_by`,
  `path`, `metadata` and `error`; `IndexStatus` embed-space fields;
  `LiveIndexStats` size and rebuild-advisory fields;
  `UpsertResourceResponse.index_id`; `MultiSearchRequest.max_results`
  (deprecated server alias of `k`).
- `models.APIError` and `models.ErrorCode` (adds `quota_exceeded`,
  `insufficient_storage`, `not_implemented` and the other server codes).

### Changed

- Regenerated `_generated.py` from the refreshed spec: `EmbedSpaceState`
  gains `empty`, `EmbedSpaceAdminResponse.counts` carries seven keys and
  `EmbedSpaceIndexRow.num_chunks` is exposed.

### Fixed

- README listed `5xx` as retried; the retry policy covers `429`, `502`,
  `503` and `504`.

## [0.9.1] - 2026-09-07

### Fixed

- Keep requests uncompressed by default; positive `gzip_threshold` remains opt-in.
- Encode resource identifiers as one URL segment in sync and async clients.
- Invalidate cached reads after successful mutations and prevent older in-flight
  reads from refilling the cache or serving post-mutation callers.
- Expose `rerank_applied` and regenerate types from the corrected search response
  and compression schemas.
- Support schema generation and staleness checks in standalone SDK checkouts.

### Changed

- Distribute v0.9.1 through GitHub tags and release assets, not PyPI.

## [0.9.0] - 2026-08-11

### Added

- Spec-generated request/response types in `src/graphann/_generated.py`
  (`datamodel-codegen` against `api/openapi/spec.yaml`; regenerate with
  `scripts/generate_types.sh`, staleness enforced by
  `tests/test_generated_staleness.py`).
- Nine previously-unreachable endpoints: `list_backups`, `create_backup`,
  `restore_backup`, `delete_backup`, `batch_search`, `compact_all_indexes`,
  `get_license_status`, `get_license_audit`, `get_embed_space_admin` (sync
  and async clients).
- Six request fields the server accepted but the SDK couldn't send:
  `SearchFilter.omit_text`, `SearchRequest.vector_b64` /
  `SearchRequest.hybrid`, `DocumentInput.content` /
  `DocumentInput.vector_b64`, plus the `update_index` `embedding_*`
  override kwargs and full `upsert_resource` metadata kwargs
  (`external_id`, `repo_id`, `file_path`, `commit_sha`, `source_type`,
  `owner_user_id`, `title`, `url`).

### Changed

- `search()` / `search_full()` gained `vector_b64` and `hybrid` kwargs;
  the "query or vector" `ValueError` now also accepts `vector_b64`.
- `DocumentInput.text` is now optional (server accepts `content` alone,
  matching the spec) — existing callers that always pass `text` are
  unaffected.

## [0.8.0] - 2026-06-17

### Fixed

- API-key wire contract corrected to match the server. The previous request/response
  field names were wrong:
  - `create_api_key` now sends `{ "user_id", "name" }`. The signature is
    `create_api_key(tenant_id, *, name, user_id="")` — `name` is the
    key's label and is required; `user_id` is optional (empty scopes the
    key to the tenant). It previously sent a `description` field and made
    `user_id` a required positional argument.
  - The create response one-time secret is read from `plaintext`
    (`ApiKey.plaintext`), not `key`.
  - `list_api_keys` reads the `api_keys` wrapper key
    (`ApiKeyList.api_keys`), not `keys`.
  - Removed invented fields that the server does not emit:
    `ApiKey.description`, `ApiKey.revoked`, `ApiKey.tenant_id`,
    `ApiKey.key`, and `ApiKeyList.total`.

  This is mildly breaking: code that read `ApiKey.key`,
  `ApiKey.description`, `ApiKeyList.keys`, or passed `description=`/a
  positional `user_id` to `create_api_key` must be updated to the new
  field and argument names.

### Added

- `AGENTS.md` — an LLM-usage guide for coding agents, with code-first
  examples grounded in the current SDK surface.

## [0.7.0] - 2026-06-10

### Added

- Precomputed-vector ingest: `DocumentInput.vector: list[float] | None`.
  When **every** document in a batch carries a vector the server skips
  embedding entirely; mixed batches (some with, some without) are
  rejected with HTTP 400. Vector length must match the index dimension
  once set; a fresh index adopts the dimension of the first ingest.
  Precomputed inserts upsert by external ID (the per-document `upsert`
  flag only applies on the text path). The 16 MB request-body cap limits
  precomputed batches to roughly 1700 documents.
- Bulk-load ingest options: `Client.add_documents` /
  `AsyncClient.add_documents` accept `defer_save: bool | None` (skip the
  per-batch save; data stays searchable, persist via `flush_index`) and
  `bulk: bool | None` (implies `defer_save` and defers the per-document
  HNSW insert — the delta graph is built once at flush; bulk data is not
  searchable until then, except that the first search against a pending
  build triggers it server-side, "build-on-read"). Defaults (`None`,
  omitted from the wire) preserve the per-batch, immediately-searchable
  behavior.
- `Client.flush_index` / `AsyncClient.flush_index` — `POST .../flush`.
  Persists the live index's in-memory delta and builds any pending
  bulk-deferred graph in the same flush. Returns the new `FlushResponse`
  model (`flushed: bool`). Safe to call on a clean index.
- `Client.rebuild_graph` / `AsyncClient.rebuild_graph` — `POST
  .../rebuild-graph`. In-place delta-HNSW rebuild for indexes ingested
  before the 2026-06 neighbor-selection fix. Returns the new
  `RebuildGraphResponse` model (`rebuilt`, `chunks`, `wall_ms`); raises
  `ConflictError` (409) while a compaction is in progress.
- Per-query `ef_search`: new field on `SearchRequest` and keyword
  argument on `search`. `0`/omitted uses the server default
  (`--search-ef`, 64). The server clamps rather than rejects (negative →
  default, cap 2000); binary/PQ flat-scan modes ignore it.
- `Client.search_full` / `AsyncClient.search_full` — identical signature
  to `search` but returns the full `SearchResponse` envelope instead of
  just `results`.
- Sharded-search metadata on `SearchResponse` (optional, `None` outside
  sharded cluster deployments): `partial: bool | None`,
  `shards_total: int | None`, `shards_ok: int | None`, and
  `degraded_shards: list[str] | None` (present only when non-empty).
  `partial=True` means at least one shard contributed nothing. Caveats
  per the server contract: rerank options are not applied on the sharded
  path, and results are deduped by external ID keeping the highest
  score.
- `AddDocumentsResponse.external_ids: list[str] | None` — populated only
  when the server minted external IDs (sharded ingest of id-less
  documents; the external ID is the shard routing key). One entry per
  submitted document, positionally aligned with the request array —
  persist these as the durable document IDs.

### Fixed

- Body-less mutating requests (`compact_index`, `clear_index`,
  `process_pending`, `run_index_gc`, `run_admin_gc`, `cleanup_orphans`,
  and the new `flush_index` / `rebuild_graph`) now send an empty JSON
  object `{}` with `Content-Type: application/json`. Current servers
  reject any POST without that header (HTTP 400), so these calls were
  broken against 2026-06 servers.

### Changed

- `update_index` docstring documents the compression semantics: the
  change persists metadata only (no rebuild) and takes effect at the
  next compaction; `""` and `"none"` both fold to the server's
  `--default-compression`.
- `compact_index` docstring clarifies the server replies `200 OK` with
  `{"index_id", "status": "compacting", "message"}` and that compaction
  completes asynchronously (no poll endpoint — observe via live-stats).

## [0.6.0] - 2026-05-01

### Added

- `SearchRequest.rerank`, `SearchRequest.candidate_k`, `SearchRequest.rerank_k`
  fields wire the optional cross-encoder reranker. `Client.search` /
  `AsyncClient.search` accept matching `rerank`, `candidate_k`, and
  `rerank_k` keyword arguments. When the server has a reranker
  configured (via `--reranker-url`), set `rerank=True` to rescore the
  top-`candidate_k` HNSW candidates and return the top-`rerank_k`
  (or top-`k`). Defaults: `candidate_k = max(4*k, 50)` (server clamps
  to `[k, 1000]`), `rerank_k = k`. No-op against non-rerank-aware
  servers — safe to roll out unconditionally.
- `SearchResult.rerank_score: float | None` — populated only when the
  server actually applied the reranker. Carries the cross-encoder's
  native relevance score (different scale from cosine, typically
  -10..10 for bge-reranker-v2-m3). When non-`None` it also reflects
  the result ordering; when `None`, ordering is by `score` (cosine).

### Unchanged

- `SearchResult.score` is still always the first-stage cosine
  similarity, regardless of rerank state. Existing client code that
  only reads `score` keeps working — even when accidentally hitting a
  rerank-enabled endpoint.

## [0.5.0] - 2026-04-30

### Changed

- `Client.cleanup_orphans` / `AsyncClient.cleanup_orphans` accept new
  optional keyword arguments: `min_age: str = ""` (Go duration string,
  e.g. `"1h"`, `"24h"`, `"30m"`; empty uses server default of 1h) and
  `dry_run: bool = False` (preview mode — server enumerates without
  removing). Pre-existing call sites that pass no arguments are
  unaffected.
- `CleanupOrphansResponse` gains `min_age: str` and `dry_run: bool`
  fields echoing what the server applied. Both default to empty/false
  when the server omits them (older servers).

## [0.3.0] - 2026-04-28

### Removed (BREAKING)

- `Client.search_text` / `AsyncClient.search_text` — deleted server-side
  (`POST .../search/text` no longer exists). Use `Client.search` with the
  `query` parameter instead.
- `Client.search_vector` / `AsyncClient.search_vector` — deleted
  server-side (`POST .../search/vector` no longer exists). Use
  `Client.search` with the `vector` parameter instead.
- `Client.build_index` / `AsyncClient.build_index` — was a stub no-op on
  the server; endpoint removed.

### Added

- `Client.upsert_resource` / `AsyncClient.upsert_resource` — `PUT
  /v1/tenants/{tenantID}/indexes/{indexID}/resources/{resourceID}`. Atomic
  create-or-replace: parses the text, chunks it, embeds it, and swaps out
  any prior chunks for that resource in one request. Returns
  `UpsertResourceResponse` with `resource_id`, `chunks_added`,
  `chunks_tombstoned`, and `operation` (`"create"` or `"update"`).
- `UpsertResourceRequest` and `UpsertResourceResponse` Pydantic models
  exported from `graphann.models`.

### Changed

- `CreateIndexRequest` and `UpdateIndexRequest` gain two optional fields:
  `compression` (`"none" | "scalar" | "binary" | "pq" | "recompute" | ""`)
  and `approximate` (`bool`).
- `Index` response model gains `compression` (`str | None`) and
  `approximate` (`bool | None`).
- `SearchFilter` gains `equals` (`dict[str, str] | None`) for generic
  metadata pre-filtering.
- `compact_index` now raises `ConflictError` (HTTP 409) when a compaction
  is already running — callers should catch and retry after a backoff.

## [0.2.0] - 2026-04-26

### Changed

No code changes in the Python SDK. Version bumped to maintain alignment
with sibling SDKs (Go, Rust, TypeScript) after a cross-SDK
naming-standardization pass. Python's existing names were already the
canonical form, so callers see no API change.

## [0.1.1] - 2026-04-25

### Added

- `Client.get_chunk` / `AsyncClient.get_chunk` — `GET
  /v1/tenants/{tenantID}/indexes/{indexID}/chunks/{chunkID}`. Returns the
  new `Chunk` model.
- `Client.delete_chunks` / `AsyncClient.delete_chunks` — `DELETE
  /v1/tenants/{tenantID}/indexes/{indexID}/chunks/{chunkID}`. Sends the
  full id list in the request body in a single call (matches the Go SDK
  `DeleteChunks` semantics; the path id is a placeholder).

### Changed

- LLM settings now hit the canonical `/v1/orgs/{orgID}/llm-settings`
  routes instead of the unwired `/v1/orgs/{orgID}/settings/llm` paths.
- `update_llm_settings` switched from `PUT` to `PATCH` (partial-merge)
  and now returns the raw `LLMSettings` payload — the previous envelope
  (`message` / `org_id` / `settings`) is no longer emitted by the
  server. Function signatures are unchanged.

## [0.1.0] - 2026-04-25

### Added

- Initial public release of the synchronous `Client` and asynchronous
  `AsyncClient`.
- Full surface coverage for the v1 HTTP API: tenants, indexes, documents,
  search (hybrid / text / vector), batch import, index maintenance
  (compact / clear / build), live stats, hot model switching, async jobs,
  cluster introspection, org-level multi-source sync, LLM settings,
  API-key administration.
- Hardened HTTP transport: tunable timeouts, connection pooling, automatic
  gzip on request bodies larger than 64 KiB, exponential backoff with
  full jitter, and `Retry-After` header handling on 429/503.
- Pydantic v2 request and response models with strict validation.
- Typed exception hierarchy (`GraphANNError`, `AuthenticationError`,
  `AuthorizationError`, `NotFoundError`, `ConflictError`,
  `PayloadTooLargeError`, `RateLimitError`, `ServerError`,
  `NetworkError`, `ValidationError`).
- Cursor pagination via `PageIterator` and `AsyncPageIterator` for
  `list_documents` and `list_jobs`.
- Singleflight coalescing of duplicate concurrent search calls (sync and
  async variants) plus an opt-in LRU + TTL response cache.
- Optional `metrics_hook` callable for Prometheus / OpenTelemetry
  integration.
- `examples/quickstart.py` demonstrating tenant / index / ingest / search
  / hot-model-switch round-trips.
