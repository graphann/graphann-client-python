"""Document listing over several shards: cursors, repeats, refusals."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

import httpx
import pytest
import respx

from graphann import AsyncClient, Client
from graphann.errors import RateLimitError, ServerError

URL = "http://test.invalid"
ROUTE = f"{URL}/v1/tenants/t_unit/indexes/i_1/documents"

OK = {"partial": False, "shards_total": 2, "shards_ok": 2}
STALLED = {
    "partial": True,
    "shards_total": 2,
    "shards_ok": 0,
    "degraded_shards": ["shard-0", "shard-1"],
}

# A listing that loses shard-1 on its second page. The later pages are empty,
# repeat an ID and are short.
PAGES: dict[str | None, dict[str, Any]] = {
    None: {"documents": [{"id": "a"}, {"id": "b"}], "next_cursor": "c1", **OK},
    "c1": {
        "documents": [{"id": "c"}, {"id": "d"}],
        "next_cursor": "c2",
        "partial": True,
        "shards_total": 2,
        "shards_ok": 1,
        "degraded_shards": ["shard-1"],
    },
    "c2": {"documents": [], "next_cursor": "c3", **OK},
    "c3": {"documents": [{"id": "bb"}, {"id": "c"}], "next_cursor": "c4", **OK},
    "c4": {"documents": [{"id": "e"}], **OK},
}
UNIQUE_IDS = ["a", "b", "c", "d", "bb", "e"]


def refusal(status: int, retry_after: str = "1") -> httpx.Response:
    error: dict[str, Any] = {"code": "rate_limited", "message": "refused"}
    if status == 503:
        error = {
            "code": "service_unavailable",
            "message": "refused",
            "details": STALLED,
        }
    return httpx.Response(
        status, json={"error": error}, headers={"Retry-After": retry_after}
    )


def listing(
    cursors: list[str | None], refused: dict[int, httpx.Response] | None = None
) -> Callable[[httpx.Request], httpx.Response]:
    """Serve PAGES and record the cursors. ``refused`` maps a request number to its answer."""

    def respond(request: httpx.Request) -> httpx.Response:
        cursor = request.url.params.get("cursor")
        cursors.append(cursor)
        answer = (refused or {}).get(len(cursors))
        return answer or httpx.Response(200, json=PAGES[cursor])

    return respond


def sync_client(max_retries: int = 0) -> Client:
    return Client(base_url=URL, api_key="key", max_retries=max_retries)


def async_client(max_retries: int = 0) -> AsyncClient:
    return AsyncClient(base_url=URL, api_key="key", max_retries=max_retries)


def test_listing_follows_the_cursor_and_drops_repeats() -> None:
    cursors: list[str | None] = []
    with respx.mock() as mock, sync_client() as client:
        mock.get(ROUTE).mock(side_effect=listing(cursors))
        pages = list(client.list_documents("t_unit", "i_1"))
    assert [d.id for p in pages for d in p.items] == UNIQUE_IDS
    assert cursors == [None, "c1", "c2", "c3", "c4"]


@pytest.mark.asyncio
async def test_async_listing_follows_the_cursor_and_drops_repeats() -> None:
    cursors: list[str | None] = []
    with respx.mock() as mock:
        mock.get(ROUTE).mock(side_effect=listing(cursors))
        async with async_client() as client:
            pages = [p async for p in client.list_documents("t_unit", "i_1")]
    assert [d.id for p in pages for d in p.items] == UNIQUE_IDS
    assert cursors == [None, "c1", "c2", "c3", "c4"]


def test_listing_page_reports_the_shards() -> None:
    with respx.mock() as mock, sync_client() as client:
        mock.get(ROUTE).mock(side_effect=listing([]))
        pages = list(client.list_documents("t_unit", "i_1"))
    status = [p.shards for p in pages]
    assert all(s is not None for s in status)
    assert [s.partial for s in status if s] == [False, True, False, False, False]
    lost = status[1]
    assert lost is not None
    assert (lost.shards_total, lost.shards_ok) == (2, 1)
    assert lost.degraded_shards == ["shard-1"]


@pytest.mark.asyncio
async def test_async_listing_page_reports_the_shards() -> None:
    with respx.mock() as mock:
        mock.get(ROUTE).mock(side_effect=listing([]))
        async with async_client() as client:
            pages = [p async for p in client.list_documents("t_unit", "i_1")]
    assert [p.shards.partial for p in pages if p.shards] == [
        False,
        True,
        False,
        False,
        False,
    ]


def test_listing_of_one_shard_has_no_shard_status() -> None:
    with respx.mock() as mock, sync_client() as client:
        mock.get(ROUTE).respond(json={"documents": [{"id": "a"}]})
        (page,) = client.list_documents("t_unit", "i_1")
    assert page.shards is None


@pytest.mark.parametrize("status", [429, 503])
def test_listing_repeats_the_cursor_after_retry_after(
    status: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    waits: list[float] = []
    monkeypatch.setattr("graphann.client.time.sleep", waits.append)
    cursors: list[str | None] = []
    with respx.mock() as mock, sync_client(max_retries=1) as client:
        mock.get(ROUTE).mock(side_effect=listing(cursors, {2: refusal(status)}))
        pages = list(client.list_documents("t_unit", "i_1"))
    assert [d.id for p in pages for d in p.items] == UNIQUE_IDS
    assert cursors == [None, "c1", "c1", "c2", "c3", "c4"]
    assert waits == [1.0]


def test_listing_continues_after_the_last_retry() -> None:
    cursors: list[str | None] = []
    with respx.mock() as mock, sync_client() as client:
        mock.get(ROUTE).mock(
            side_effect=listing(cursors, {1: refusal(429), 4: refusal(503)})
        )
        pages = client.list_documents("t_unit", "i_1")
        with pytest.raises(RateLimitError):
            next(pages)
        ids = [d.id for _ in range(2) for d in next(pages).items]
        with pytest.raises(ServerError) as stalled:
            next(pages)
        ids += [d.id for p in pages for d in p.items]
    assert stalled.value.retry_after == 1.0
    assert stalled.value.details == STALLED
    assert ids == UNIQUE_IDS
    assert cursors == [None, None, "c1", "c2", "c2", "c3", "c4"]


@pytest.mark.asyncio
async def test_async_listing_cancel_stops_the_retry_after_wait() -> None:
    cursors: list[str | None] = []
    with respx.mock() as mock:
        mock.get(ROUTE).mock(side_effect=listing(cursors, {1: refusal(503, "30")}))
        async with async_client(max_retries=3) as client:
            pages = client.list_documents("t_unit", "i_1")
            with pytest.raises(asyncio.TimeoutError):
                await asyncio.wait_for(pages.__anext__(), timeout=0.05)
            assert cursors == [None]
            ids = [d.id async for p in pages for d in p.items]
    assert ids == UNIQUE_IDS
