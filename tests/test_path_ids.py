"""An ID stays one path segment in every operation of both clients."""

from __future__ import annotations

import importlib
import inspect
import re
from typing import Any
from urllib.parse import quote

import httpx
import pytest

from graphann import AsyncClient, Client
from graphann.errors import ValidationError
from graphann.pagination import AsyncPageIterator, PageIterator

table = importlib.import_module("test_spec_coverage")

BASE = "http://test.invalid"
PARAMS = {
    "tenantID": "T",
    "indexID": "IDX",
    "orgID": "ORG",
    "userID": "U",
    "docID": "DOC",
    "chunkID": "CHUNK",
    "resourceID": "RES",
    "backupID": "BKP",
    "keyID": "KEY",
    "jobID": "JOB",
}
ESCAPED = ["#", "a#b", "?", "a?b=c", "/", "a/b", "../", "../../t_2", "%2e%2e", "a b"]
REFUSED = ["", ".", ".."]

OPS = table.load_spec_operations()

# delete_chunks sends the placeholder 0 and carries the IDs in the body.
CASES = [
    (op_id, param)
    for op_id, (_, path) in sorted(OPS.items())
    for param in re.findall(r"{(\w+)}", path)
    if (op_id, param) != ("deleteChunk", "chunkID")
]


async def _call(client: Client | AsyncClient, op_id: str) -> None:
    result: Any = table.OPERATIONS[op_id](client)
    if inspect.isawaitable(result):
        result = await result
    if isinstance(result, PageIterator):
        next(result)
    elif isinstance(result, AsyncPageIterator):
        await result.__anext__()


@pytest.mark.parametrize("client_type", [Client, AsyncClient])
@pytest.mark.parametrize(("op_id", "param"), CASES)
async def test_id_cannot_change_the_path(
    monkeypatch: pytest.MonkeyPatch, op_id: str, param: str, client_type: Any
) -> None:
    template = OPS[op_id][1]
    if op_id == "deleteChunk":
        template = template.replace("{chunkID}", "0")
    rec = table.Recorder(table.RESPONSES.get(op_id, {}))
    client = client_type(
        base_url=BASE, max_retries=0, transport=httpx.MockTransport(rec)
    )
    try:
        for value in ESCAPED:
            monkeypatch.setattr(table, PARAMS[param], value)
            rec.requests.clear()
            try:
                await _call(client, op_id)
            except ValidationError:
                pass  # canned body vs response model; only the request is asserted
            want = re.sub(
                r"{(\w+)}",
                lambda m: quote(getattr(table, PARAMS[m.group(1)]), safe=""),
                template,
            )
            assert rec.requests[0].url.raw_path.split(b"?")[0].decode() == want

        rec.requests.clear()
        for value in REFUSED:
            monkeypatch.setattr(table, PARAMS[param], value)
            with pytest.raises(ValueError, match="URL path"):
                await _call(client, op_id)
        assert rec.requests == []
    finally:
        closed = client.close() if client_type is Client else client.aclose()
        if inspect.isawaitable(closed):
            await closed
