"""Cursor-based pagination iterators.

Both iterators are thin wrappers around a fetch callable that returns one
page at a time. The fetcher receives the previous page's cursor (or
``None`` for the initial fetch) and returns ``(items, next_cursor)``.
The iterator stops only when ``next_cursor`` is empty or ``None``. A page can
be empty before that. After an error, the next step of the same iterator
repeats the request with the same cursor.

Usage (sync)::

    for page in client.list_documents(index_id="i_..."):
        for entry in page.items:
            ...

Usage (async)::

    async for page in async_client.list_documents(index_id="i_..."):
        ...
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass
from typing import Generic, TypeVar

from . import models as M

__all__ = ["AsyncPageIterator", "Page", "PageIterator"]


T = TypeVar("T")


@dataclass(slots=True)
class Page(Generic[T]):
    """One page of paginated results.

    ``items`` holds the page contents; ``cursor`` is the cursor that
    fetched this page (``None`` for the first page). ``next_cursor`` is
    the value the iterator passes to the fetcher for the next call.
    ``shards`` is set only by ``list_documents`` on an index with more than
    one shard.
    """

    items: list[T]
    cursor: str | None
    next_cursor: str | None
    shards: M.ListShardStatus | None = None

    def __iter__(self) -> Iterator[T]:
        return iter(self.items)

    def __len__(self) -> int:
        return len(self.items)


_Fetched = tuple[list[T], str | None] | Page[T]
_FetchSync = Callable[[str | None], _Fetched[T]]
_FetchAsync = Callable[[str | None], Awaitable[_Fetched[T]]]


def _as_page(fetched: _Fetched[T], cursor: str | None) -> Page[T]:
    if isinstance(fetched, Page):
        return fetched
    items, next_cursor = fetched
    return Page(items=items, cursor=cursor, next_cursor=next_cursor)


class DocumentPages:
    """Turns the listing responses of one iterator into pages without repeats.

    Only an ID of a partial page or a later page can come again, so this holds
    no ID before the first partial page.
    """

    def __init__(self) -> None:
        self._seen: set[str] | None = None

    def page(
        self, response: M.DocumentListPage, cursor: str | None
    ) -> Page[M.DocumentListEntry]:
        shards = None
        if response.partial is not None:
            shards = M.ListShardStatus(
                partial=response.partial,
                shards_total=response.shards_total or 0,
                shards_ok=response.shards_ok or 0,
                degraded_shards=response.degraded_shards or [],
            )
            if response.partial and self._seen is None:
                self._seen = set()
        items = response.documents
        if self._seen is not None:
            items = [d for d in items if self._is_new(d.id, self._seen)]
        return Page(
            items=items,
            cursor=cursor,
            next_cursor=response.next_cursor,
            shards=shards,
        )

    @staticmethod
    def _is_new(doc_id: str, seen: set[str]) -> bool:
        if doc_id in seen:
            return False
        seen.add(doc_id)
        return True


class PageIterator(Generic[T]):
    """Iterator that fetches one page per ``__next__`` call."""

    def __init__(self, fetch: _FetchSync[T]) -> None:
        self._fetch = fetch
        self._cursor: str | None = None
        self._exhausted = False
        self._first = True

    def __iter__(self) -> PageIterator[T]:
        return self

    def __next__(self) -> Page[T]:
        if self._exhausted:
            raise StopIteration
        prev_cursor = self._cursor
        fetched = self._fetch(prev_cursor if not self._first else None)
        page = _as_page(fetched, prev_cursor)
        self._first = False
        if not page.next_cursor:
            self._exhausted = True
        self._cursor = page.next_cursor
        return page


class AsyncPageIterator(Generic[T]):
    """Async counterpart of :class:`PageIterator`."""

    def __init__(self, fetch: _FetchAsync[T]) -> None:
        self._fetch = fetch
        self._cursor: str | None = None
        self._exhausted = False
        self._first = True

    def __aiter__(self) -> AsyncPageIterator[T]:
        return self

    async def __anext__(self) -> Page[T]:
        if self._exhausted:
            raise StopAsyncIteration
        prev_cursor = self._cursor
        fetched = await self._fetch(prev_cursor if not self._first else None)
        page = _as_page(fetched, prev_cursor)
        self._first = False
        if not page.next_cursor:
            self._exhausted = True
        self._cursor = page.next_cursor
        return page
