# graphann

Official Python client SDK for the [GraphANN](https://graphann.com)
vector database.

`graphann` is a thin, strongly typed wrapper around the GraphANN HTTP
API. It supports both synchronous (`Client`) and asynchronous
(`AsyncClient`) workflows with full surface parity, hardened HTTP
defaults, and the cross-cutting concerns you would otherwise hand-roll
yourself: retries, request coalescing, response caching, gzip,
metrics hooks, and Pydantic v2 models for every payload.

- Python 3.10+
- httpx 0.27+ (sync + async)
- Pydantic 2.5+ for request/response validation
- Zero other runtime dependencies

## Installation

Install v0.21.0 from GitHub in an active virtual environment:

```bash
python -m pip install 'graphann @ git+https://github.com/graphann/graphann-client-python.git@v0.21.0'
```

Releases are distributed through GitHub, not PyPI. The
[v0.21.0 release](https://github.com/graphann/graphann-client-python/releases/tag/v0.21.0)
also provides a wheel and source distribution.

## Quickstart

```python
from graphann import Client

with Client(
    base_url="https://api.graphann.com",
    api_key="sk_live_...",
    tenant_id="t_abc",
    # admin_token="...",  # node admin token, sent as X-GraphANN-Admin-Token
    timeout=30.0,
    max_retries=3,
) as client:
    # Health check
    health = client.health()
    assert health.status == "healthy"

    # Create an index and ingest a couple of documents
    index = client.create_index("t_abc", name="docs", description="Demo index")
    client.add_documents(
        "t_abc",
        index.id,
        [
            {"id": "doc-1", "text": "GraphANN is a storage-efficient vector database."},
            {"id": "doc-2", "text": "It supports incremental indexing and hot model swaps."},
        ],
    )

    # Search
    for hit in client.search("t_abc", index.id, query="vector database", k=5):
        print(hit.id, hit.score)

    # Optional cross-encoder reranking (no-op against servers without
    # --reranker-url configured)
    for hit in client.search(
        "t_abc",
        index.id,
        query="what does the standard say about audit trails?",
        k=10,
        rerank=True,        # opt-in per query
        candidate_k=50,     # HNSW pool fed to reranker (default max(4*k, 50))
    ):
        # hit.score is always the cosine similarity. hit.rerank_score
        # is non-None only when the server actually reranked this hit
        # — and when set, it drives the ordering.
        print(hit.id, hit.score, hit.rerank_score)
```

## Search grouping, chunker overrides and API-key roles

```python
# At most 2 chunks per source document; max_per_doc is required with group_by.
client.search("t_abc", "i_xyz", query="audit", group_by="document", max_per_doc=2)

# Related search from a stored document (no query); hops=2 or 3 walks the graph.
hits = client.search("t_abc", "i_xyz", related_to="doc-123", hops=2, fanout=10, diversity=0.3)
# hits[i].path, .support and .direct_score describe how a walk reached each document.

# Per-index chunker override in bytes (set both or neither).
client.create_index("t_abc", "docs", chunk_size=256, chunk_overlap=32)

# role is required when user_id names no existing user.
client.create_api_key("t_abc", name="bootstrap", user_id="u_new", role="admin")
```

`AddDocumentsResponse.warnings` carries advisory messages; the ingest still
succeeded.

## Admin: quota, key status and backups

```python
quota = client.update_tenant_quota("t_abc", 50)   # GB; 0 removes the quota
print(client.get_tenant_quota("t_abc").used_storage_gb)

status = client.get_api_key_status()              # counts and posture, never keys
print(status.strict_auth, [(t.tenant_id, t.locked) for t in status.tenants])

# Cross-tenant backups, keyset-paginated (server needs --backup-dir or --backup-s3-bucket).
cursor = None
while True:
    page = client.list_all_backups(tenant_id="t_abc", limit=100, cursor=cursor)
    for row in page.backups:
        print(row.id, row.index_name, row.total_size)
    cursor = page.next_cursor
    if not cursor:
        break

print(client.get_backup_status().enabled)         # scheduled-backup loop state
client.restore_backup("t_abc", backup_id, "i_new", name="Docs (restored)", apply_later_deletes=True)
```

Ingest over a tenant quota answers HTTP 507, raised as `ServerError` with
`code == "insufficient_storage"`. `graphann.models.ErrorCode` lists every
server error code.

```python
client.delete_user("t_abc", "u_1")   # user record and all its API keys; returns None
```

`delete_user` raises `NotFoundError` when the tenant holds no record and no
key of the user. On HTTP 503 the `ServerError` carries `retry_after`, and a
retry finishes the delete.

## Asynchronous usage

```python
import asyncio
from graphann import AsyncClient

async def main() -> None:
    async with AsyncClient(api_key="sk_live_...", tenant_id="t_abc") as client:
        results = await client.search("t_abc", "i_xyz", query="hello")
        for r in results:
            print(r.id, r.score)

        # Cursor pagination is also async-native:
        async for page in client.list_documents("t_abc", "i_xyz", page_size=100):
            for entry in page.items:
                print(entry.id)

asyncio.run(main())
```

## Listing documents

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

## Errors

Every error raised by the SDK derives from `graphann.errors.GraphANNError`.
HTTP failures map to typed subclasses so you can write narrow `except`
clauses:

```python
from graphann.errors import (
    AuthenticationError,
    NotFoundError,
    RateLimitError,
)

try:
    client.search("t_abc", "i_missing", query="hello")
except NotFoundError:
    print("index missing")
except RateLimitError as exc:
    print(f"slow down, retry after {exc.retry_after}s")
except AuthenticationError:
    print("invalid credentials")
```

## Cross-cutting features

- **Retries.** Exponential backoff with full jitter on `429`, `502`, `503`,
  `504` and transport errors. The server's `Retry-After` header is honoured.
  A 429 with the code `quota_exceeded` is not retried.
- **Singleflight.** Identical concurrent search calls collapse to a
  single upstream request so a thundering herd never reaches the
  database.
- **Response cache.** Opt-in LRU + TTL cache, automatically invalidated
  on writes from the same client.
- **gzip.** Request compression is disabled by default. Set
  `gzip_threshold=64 * 1024` only when your deployment accepts gzip requests.
- **Metrics hook.** Pass `metrics_hook=callable(name, value, labels)` to
  feed Prometheus or OpenTelemetry from any HTTP boundary.

## Type safety

The package ships with `py.typed` and is `mypy --strict` clean. All
request and response payloads round-trip through Pydantic v2 models.

## Development

From the Python SDK root, install development dependencies and regenerate types:

```bash
python -m pip install -e '.[dev]'
bash scripts/generate_types.sh
python -m pytest tests/test_generated_staleness.py
```

Generation and staleness checks prefer `api/openapi/spec.yaml` in a standalone
checkout, then `../api/openapi/spec.yaml` in the SDK monorepo.
Set `GRAPHANN_SPEC_PATH` to use another schema. Generated files use a fixed
header without machine-specific paths.

## License

Commercial — see [LICENSE](./LICENSE).
