# AGENTS.md — graphann Python SDK

Usage guide for coding agents working against the `graphann` Python SDK.
Every snippet below uses real method names and signatures from the
current source (`src/graphann/`). Do not invent methods or fields.

The SDK is a typed wrapper over the GraphANN HTTP API. Both `Client`
(sync) and `AsyncClient` (async) expose the same method set; the async
variant returns awaitables and yields async iterators for pagination.

## Install

```bash
python -m pip install 'graphann @ git+https://github.com/graphann/graphann-client-python.git@v0.21.0'
```

Requires Python 3.10+, httpx 0.27+, Pydantic 2.5+.

## Client construction and auth

```python
from graphann import Client

client = Client(
    base_url="https://api.graphann.com",
    api_key="sk_live_...",   # sent as the X-API-Key header
    tenant_id="t_abc",       # default tenant; methods still take tenant_id explicitly
    admin_token="...",       # optional node admin token, sent as X-GraphANN-Admin-Token
    timeout=30.0,
    max_retries=3,
)
```

`Client` and `AsyncClient` are context managers — use `with` / `async
with` so the underlying httpx client is closed:

```python
with Client(base_url="https://api.graphann.com", api_key="sk_live_...") as client:
    client.health()

import asyncio
from graphann import AsyncClient

async def main() -> None:
    async with AsyncClient(base_url="https://api.graphann.com", api_key="sk_live_...") as client:
        await client.health()

asyncio.run(main())
```

Every method takes `tenant_id` (and `index_id` where relevant) as
explicit positional arguments. The `tenant_id` passed to the constructor
is a default used for auth scoping, not an implicit argument.

## Create tenant -> create index

```python
tenant = client.create_tenant(name="demo", id="t_abc")   # id optional; deterministic when set

index = client.create_index(
    "t_abc",
    name="docs",
    description="Demo index",
    compression="pq",       # "scalar" | "binary" | "pq" | "recompute" | "" ; optional
    approximate=True,       # enable HNSW; None defers to server default
)
print(index.id)
```

`create_tenant` raises `ConflictError` if the id already exists and the call
carries no node admin token (with the token, the server returns the tenant).
Catch the error and call `client.get_tenant(tenant_id)` to make the call
idempotent.

## Ingest text documents

`add_documents` accepts dicts or `DocumentInput` models:

```python
resp = client.add_documents(
    "t_abc",
    index.id,
    [
        {"id": "doc-1", "text": "GraphANN is a storage-efficient vector database."},
        {"id": "doc-2", "text": "It supports incremental indexing and hot model swaps.",
         "metadata": {"section": "intro"}, "upsert": True},
    ],
)
print(resp.added, resp.index_id, resp.chunk_ids)
# resp.external_ids is populated ONLY when the server minted IDs
# (sharded ingest of id-less documents). Persist those as durable IDs.
```

## Ingest precomputed vectors

Put a `vector` on each document to skip server-side embedding. This is
all-or-nothing per batch: mixing vector and non-vector documents in one
call returns HTTP 400 (`ValidationError`). On the precomputed path the
per-document `upsert` flag is ignored — precomputed inserts always upsert
by external id.

```python
resp = client.add_documents(
    "t_abc",
    index.id,
    [
        {"id": "v-1", "text": "anchor text", "vector": [0.01, 0.02, 0.03]},
        {"id": "v-2", "text": "another",     "vector": [0.04, 0.05, 0.06]},
    ],
)
```

The vectors above are shortened. Send the full output of your model.
Vector length must match the index dimension once it is fixed; a fresh
index adopts the dimension of its first ingest.

## Search (rerank + ef_search)

`search` returns `list[SearchResult]`. Pass either `query` (text) or
`vector` — not neither (raises `ValueError`).

```python
for hit in client.search("t_abc", index.id, query="vector database", k=5):
    print(hit.id, hit.score, hit.metadata)
```

`hit.score` is always the first-stage cosine similarity. With reranking,
`hit.rerank_score` is non-None only when the server actually reranked the
hit, and when set it drives ordering:

```python
for hit in client.search(
    "t_abc",
    index.id,
    query="what does the standard say about audit trails?",
    k=10,
    rerank=True,        # opt-in; no-op when server has no --reranker-url
    candidate_k=50,     # HNSW pool fed to the reranker (default max(4*k, 50))
    rerank_k=10,        # how many to return after rerank (default = k)
    ef_search=128,      # per-query HNSW beam width; server clamps, default 64
):
    print(hit.id, hit.score, hit.rerank_score)
```

Vector-only requests ignore `rerank` (the cross-encoder needs query
text). Use `search_full(...)` instead of `search(...)` to get the full
`SearchResponse` envelope, including the sharded-cluster fields
`partial` / `shards_total` / `shards_ok` / `degraded_shards` (all `None`
on non-sharded deployments).

Filtering via `SearchFilter` (or a plain dict):

```python
from graphann.models import SearchFilter

hits = client.search(
    "t_abc", index.id, query="audit",
    filter=SearchFilter(
        repo_ids=["repo-1"],
        exclude_external_ids=["doc-9"],
        equals={"section": "intro"},          # string equality, all pairs must match
    ),
)
```

Related search from a stored document needs no `query`/`vector`. `hops`
(1-3), `fanout` (1-50), `novel_only` and `diversity` (0-1) shape a walk
(`hops` of 2 or 3). Walk results carry `path` (list of `RelatedHop`),
`support` and `direct_score`; `search_full` also returns `exhaustive` and
`shards_probed`. Not supported on sharded indexes; exclusive with
`query`, `vector`, `hybrid`, `rerank` and `group_by`.

```python
resp = client.search_full("t_abc", index.id, related_to="doc-123", hops=2, fanout=10)
for hit in resp.results:
    print(hit.id, hit.score, hit.support, hit.direct_score, hit.path)
```

### Context budget, min_score, recency, citations

Answer-grounding options (each sent only when set):

- `context_budget` returns the passages of the `k`-result pool that fit a token budget (1 to 32768), with exact duplicates dropped. Each kept result gains `tokens` and, for a text query, `cite` (up to 2 best-matching sentences with UTF-8 byte offsets). The response gains `context`.
- `min_score` drops results below a score; `min_score_on` (`score` or `rerank_score`) is required with it. The response gains `answerable` (false when nothing reached the threshold) and `min_score_applied` (false when `rerank_score` was asked but the reranker did not run, so results are unfiltered).
- `recency` boosts fresh documents: `weight * 2^(-age/half_life)` is added to the score, where `age` comes from an RFC3339 string in the sidecar `field`. The response sets `recency_applied`.

Options the server refuses together (each row is a 400 from the server; wire names are shown):

| Option | Refused with | Rule |
|---|---|---|
| `context_budget` | `related_to` | not supported with related search |
| `context_budget` | `group_by` | cannot be combined |
| `context_budget` | `filter.omit_text` | needs passage text |
| `context_budget` | a sharded index | not supported on sharded indexes yet |
| `context_budget.tokens` | outside 1 to 32768 | must be between 1 and 32768 |
| `min_score_on` | no `min_score` | requires `min_score` |
| `min_score` | no `min_score_on`, or a value other than `score` or `rerank_score` | `min_score_on` must be `score` or `rerank_score`; `min_score` must be finite |
| `min_score_on: "score"` | `hybrid: true` | the hybrid order is RRF, not the order of `score`; use `rerank_score` with `rerank` |
| `min_score_on: "rerank_score"` | `rerank` not true | requires `rerank=true` |
| `min_score` | `related_to` | not supported with related search |
| `recency` | `related_to` | not supported with related search |
| `recency` | a sharded index | not supported on sharded indexes yet |
| `recency` | `search/batch` | not supported in a batch; the whole batch gets 400 |
| `recency` | `filter.omit_metadata` | `omit_metadata` cannot be combined with `recency` |
| `recency.half_life` | not a positive Go duration | for example `"720h"` |
| `recency.weight` | not a finite number above 0 | must be positive |
| `recency.field` | empty | required |
| `group_by` | a sharded index | not supported on sharded indexes yet |
| `filter.omit_metadata` | `group_by` | `chunk_count` is reported in the metadata |
| `search/batch` | a sharded index | send each query to `/search` |

The SDK raises the pydantic `ValidationError` when it builds `SearchRequest` before it sends a request for `min_score_on` without `min_score`, `min_score` without a valid `min_score_on`, a non-finite `min_score`, and `context_budget.tokens` outside 1 to 32768. For a batch, the error names the query index. It does not check the other rows, which need server state.

`recency.half_life` is a Go `time.ParseDuration` string such as `"720h"` or `"90m"`; units are `ns`, `us`, `ms`, `s`, `m` and `h` (there is no day unit). `recency.field` is a key of the document's metadata (the sidecar metadata you ingest) whose value is an RFC3339 timestamp such as `"2026-11-03T00:00:00Z"`. A row whose field is missing or not RFC3339 keeps its score.

`context` (response, set with `context_budget`) has `token_count_source` (`local_tokenizer`, `byte_bound` or `mixed`), `budget`, `tokens_used` (at most `budget`), `candidates` (the pool size), `dropped_duplicates` and `dropped_over_budget`.

Limits: a request with `context_budget` or `recency` skips the server's result cache. The `tokens` counts come from the server's tokenizer (`context.token_count_source` says which), not from your model, so leave headroom.

Compatibility: an older server returns 400 for an option it does not know, because it decodes requests with `DisallowUnknownFields`. The SDKs do not send unset options. The options below need server v4.151.81 or later, the first tag that contains `bb69c00c`.

`search()` returns only the results. Use `search_full()` to read `answerable`,
`min_score_applied`, `recency_applied` and `context`.

```python
resp = client.search_full(
    "t_abc",
    index.id,
    query="refund policy",
    k=20,
    context_budget={"tokens": 2000},
    min_score=0.35,
    min_score_on="score",
    recency={"field": "published_at", "half_life": "720h", "weight": 0.05},
)
if resp.answerable is False:
    ...  # nothing relevant by this measure: do not answer from this index
for hit in resp.results:
    for c in hit.cite or []:
        print(hit.id, hit.tokens, c.text, c.start, c.end)
```

### Per-index chunker and reranker

Set them on `CreateIndexRequest` at create, or change them with `UpdateIndexRequest`. Setting `chunker_url` or `reranker_url` to `""` clears that whole group. `*_api_key_env` is the NAME of an environment variable on the server, never the key. `chunker_timeout_ms` (milliseconds, 0 = 10000, max 120000) and `chunker_max_chunks` (0 = 2000, max 100000) bound one chunker call. Index create is admin-only, and changing these fields on update needs the admin role. Operators should set the server flag `--embedding-key-env-allowlist` to limit which env vars a caller can name. A chunker endpoint built from the exported `ExternalChunkerRequest` and `ExternalChunkerResponse` types must authenticate the server's key and must not trust the request body.

```python
index = client.create_index(
    "t_abc",
    "docs",
    chunker_url="https://chunker.internal/split",
    chunker_api_key_env="CHUNKER_KEY",  # env var NAME on the server
    chunker_timeout_ms=5000,
)
```

### Orphan sweep: stale files

The orphan sweep also removes stale `.part` and `.tmp.<digits>` files that are at least 24 h old. The server default is on; pass `stale_files=false` to skip it. Call `client.cleanup_orphans(stale_files=False)` to skip it. The result `stale_files` has `removed`, `freed_bytes`, `failed`, `protected` and `error`.

## Bulk ingest with defer_save / bulk + flush

For large loads, defer the per-batch save (and optionally the per-doc
HNSW insert), then persist once with `flush_index`:

```python
# bulk=True implies defer_save and defers the HNSW graph build to flush.
for batch in batches:
    client.add_documents("t_abc", index.id, batch, bulk=True)

flushed = client.flush_index("t_abc", index.id)   # builds deferred graph + persists
print(flushed.flushed)
```

`defer_save=True` keeps data searchable in memory but unsaved (flush to
persist). `bulk=True` data is not searchable until the graph is built;
as a safety net the first search against a pending build triggers it
server-side ("build-on-read"). Both default to omitted, preserving the
per-batch, immediately-searchable behavior.

## API keys: create / list / revoke

```python
# create_api_key(tenant_id, *, name, user_id, role=None)
key = client.create_api_key("t_abc", name="ci-key", user_id="u_1", role="admin")
secret = key.plaintext   # one-time secret: store it now, do not print it
print(key.id, key.name)
```

The request body is `{"user_id": ..., "name": ...}` plus `role`
(`"admin"` | `"editor"` | `"viewer"`) when given; `role` is required when
`user_id` names no existing user. `name` (the key's label) and `user_id` are
both required by the server and by the signature. `user_id` must start with
`u_`. The server rejects an empty or malformed value with 400.

```python
listing = client.list_api_keys("t_abc")
for item in listing.api_keys:          # wrapper field is "api_keys"
    print(item.id, item.name, item.user_id, item.last_used_at)

client.revoke_api_key("t_abc", key.id)
client.delete_user("t_abc", "u_1")     # removes the user record and all its keys; returns None
```

`ApiKey` fields: `id`, `name`, `user_id`, `created_at`, `last_used_at`,
and `plaintext` (populated only by `create_api_key`).

## List documents

```python
import time
from graphann.errors import RateLimitError, ServerError

pages = client.list_documents("t_abc", "i_xyz", prefix="notes/")
while True:
    try:
        for page in pages:
            if page.shards and page.shards.partial:
                print("missing for now:", page.shards.degraded_shards)
            for entry in page.items:
                print(entry.id)
        break
    except (RateLimitError, ServerError) as exc:
        if exc.retry_after is None or exc.code == "quota_exceeded":
            raise
        time.sleep(exc.retry_after)  # the same iterator repeats the same cursor
```

`AsyncClient.list_documents` works the same with `async for` and `asyncio.sleep`.

- **End.** Only an absent `next_cursor` ends a listing. A page can be short or empty before that. The cursor is opaque: do not build one from an external ID.
- **Partial pages.** `page.shards` is the shard status of the page. It is `None` for an index with one shard. `partial` is true when a shard did not answer. The documents of the missing shard come on a later page, possibly after higher IDs. A listing that reaches its end is complete.
- **Repeats.** After a partial page the server can send an ID again. The iterator drops it. It holds no IDs before the first partial page. After it, the memory grows with the number of IDs that the listing returns.
- **429 and 503.** The client waits for `Retry-After` and repeats the same cursor, up to its retry limit. After that it raises `RateLimitError` or `ServerError`. `details` of a 503 can hold the shard status. Continue with the same iterator object to repeat the same cursor: a new `list_documents` call starts from the beginning.
- **Server upgrade.** Start a listing again if it ran during a server upgrade. An older node can end it early without an error.
- **Empty pages are falsy.** `len(page)` is 0, so `if not page: break` ends a listing too early.
- **Server version.** The merged listing needs server v4.174.43 or later. An older server lists only the shard of the node that answers, and it sends no shard status.

## Error handling

Every SDK error derives from `graphann.errors.GraphANNError`. HTTP
failures map to typed subclasses:

```python
from graphann.errors import (
    AuthenticationError,
    AuthorizationError,
    ConflictError,
    NotFoundError,
    PayloadTooLargeError,
    RateLimitError,
    ServerError,
    ValidationError,
)

try:
    client.search("t_abc", "i_missing", query="hello")
except NotFoundError:
    ...
except RateLimitError as exc:
    print(exc.retry_after)            # seconds; already retried, except quota_exceeded
except ValidationError:
    ...                               # 400, e.g. mixed vector/non-vector batch
```

`graphann.models.ErrorCode` lists every server error `code` (including
`bad_gateway` and `unprocessable_entity`); `ServerError.code` carries the
raw string.

`create_index` / `create_tenant` raise `ConflictError` on duplicate ids;
`compact_index` and `rebuild_graph` raise `ConflictError` when an
operation is already in progress.

## Key gotchas

- The `plaintext` secret from `create_api_key` is returned ONCE. Persist
  it immediately; the server cannot reveal it again. List responses never
  carry it.
- List response wrapper is `api_keys`, not `keys`. The one-time secret
  field is `plaintext`, not `key`.
- Precomputed-vector ingest is all-or-nothing per batch; mixing
  vector and non-vector documents returns HTTP 400.
- 16 MB request-body cap. Precomputed batches are limited to roughly
  1700 documents — chunk large loads.
- `get_chunk` accepts the integer chunk ID or a UUID from the ingest
  `chunk_ids`. A UUID stops working after compaction: the server then answers
  404 (`NotFoundError`). The response `chunk_id` is always the integer ID.
  Servers before v4.174.24 answer 400 to a UUID.
- **Integer IDs are for display.** The server gives a chunk ID or a document
  ID to another chunk or document after a compaction, a delete or a restart.
  From server v4.177.19, `get_chunk` with an integer, `get_document`,
  `delete_document` and `bulk_delete_documents` raise `ConflictError` (409)
  when the ID names more than one item, and always on an index with more than
  one shard. Store the external ID and use `list_documents(prefix=...)` or
  `bulk_delete_by_external_ids`.
- `get_chunk` with a UUID on an index with more than one shard asks every
  replica and sets `external_id`. It raises `ServerError` (503, retried) when
  a replica did not answer.
- `delete_chunk` deletes one chunk by the UUID from ingest. It sends no body.
  `NotFoundError` with code `chunk_uuid_unknown` means that compaction dropped
  the UUID; the text can still exist, so delete the document by external ID.
  After a retry, it can also mean that an earlier attempt deleted the chunk.
  The server raises `ConflictError` on an index with more than one shard. It
  needs server v4.177.19 or later.
- `delete_chunks` is deprecated. It warns, sends no request and raises
  `ConflictError`, because the server refuses every delete by integer chunk ID.
- The `document_ids` of `import_documents` are numbers of the import queue.
  Keep `external_ids` (server v4.177.19 or later) to find the documents.
- `bulk`-ingested data is not searchable until `flush_index` (or the
  first build-on-read search) runs.
- `search` requires either `query` or `vector`; passing neither raises
  `ValueError` before any HTTP call.
