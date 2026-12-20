"""API key operations on a cluster: 409 and 503 with Retry-After."""

from __future__ import annotations

import pytest
from pytest_httpx import HTTPXMock

from graphann import AsyncClient, Client
from graphann.errors import ConflictError, NotFoundError, ServerError

URL = "http://test.invalid"
KEYS = f"{URL}/v1/tenants/t_a/api-keys"


def make_client() -> Client:
    return Client(base_url=URL, api_key="key", tenant_id="t_unit", max_retries=0)


def test_create_api_key_conflict_raises_conflict_error(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url=KEYS,
        method="POST",
        status_code=409,
        json={"error": {"code": "conflict", "message": "key id already exists"}},
    )
    with make_client() as c, pytest.raises(ConflictError) as exc_info:
        c.create_api_key("t_a", name="ci", user_id="u_1")
    assert exc_info.value.status_code == 409


def test_create_api_key_unavailable_keeps_retry_after(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url=KEYS,
        method="POST",
        status_code=503,
        json={"error": {"code": "service_unavailable", "message": "no leader"}},
        headers={"Retry-After": "3"},
    )
    with make_client() as c, pytest.raises(ServerError) as exc_info:
        c.create_api_key("t_a", name="ci", user_id="u_1")
    assert exc_info.value.status_code == 503
    assert exc_info.value.retry_after == 3.0


def test_revoke_api_key_unavailable_keeps_retry_after(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url=f"{KEYS}/k_1",
        method="DELETE",
        status_code=503,
        json={"error": {"code": "service_unavailable", "message": "no leader"}},
        headers={"Retry-After": "3"},
    )
    with make_client() as c, pytest.raises(ServerError) as exc_info:
        c.revoke_api_key("t_a", "k_1")
    assert exc_info.value.retry_after == 3.0


USER = f"{URL}/v1/tenants/t_a/users/u_1"


def test_delete_user_sends_delete_and_returns_nothing(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=USER, method="DELETE", status_code=204)
    with make_client() as c:
        c.delete_user("t_a", "u_1")
    request = httpx_mock.get_requests()[0]
    assert request.method == "DELETE"
    assert request.url.path == "/v1/tenants/t_a/users/u_1"
    assert request.content == b""


def test_delete_user_not_found_raises_not_found_error(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url=USER,
        method="DELETE",
        status_code=404,
        json={"error": {"code": "not_found", "message": "user not found"}},
    )
    with make_client() as c, pytest.raises(NotFoundError) as exc_info:
        c.delete_user("t_a", "u_1")
    assert exc_info.value.status_code == 404


def test_delete_user_unavailable_keeps_retry_after(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url=USER,
        method="DELETE",
        status_code=503,
        json={"error": {"code": "service_unavailable", "message": "no leader"}},
        headers={"Retry-After": "3"},
    )
    with make_client() as c, pytest.raises(ServerError) as exc_info:
        c.delete_user("t_a", "u_1")
    assert exc_info.value.status_code == 503
    assert exc_info.value.retry_after == 3.0


@pytest.mark.asyncio
async def test_async_delete_user_sends_delete_and_returns_nothing(
    httpx_mock: HTTPXMock,
) -> None:
    httpx_mock.add_response(url=USER, method="DELETE", status_code=204)
    async with AsyncClient(
        base_url=URL, api_key="key", tenant_id="t_unit", max_retries=0
    ) as c:
        await c.delete_user("t_a", "u_1")
    request = httpx_mock.get_requests()[0]
    assert request.method == "DELETE"
    assert request.url.path == "/v1/tenants/t_a/users/u_1"


@pytest.mark.asyncio
async def test_async_delete_user_not_found_raises_not_found_error(
    httpx_mock: HTTPXMock,
) -> None:
    httpx_mock.add_response(
        url=USER,
        method="DELETE",
        status_code=404,
        json={"error": {"code": "not_found", "message": "user not found"}},
    )
    async with AsyncClient(
        base_url=URL, api_key="key", tenant_id="t_unit", max_retries=0
    ) as c:
        with pytest.raises(NotFoundError):
            await c.delete_user("t_a", "u_1")


@pytest.mark.asyncio
async def test_async_delete_user_unavailable_keeps_retry_after(
    httpx_mock: HTTPXMock,
) -> None:
    httpx_mock.add_response(
        url=USER,
        method="DELETE",
        status_code=503,
        json={"error": {"code": "service_unavailable", "message": "no leader"}},
        headers={"Retry-After": "3"},
    )
    async with AsyncClient(
        base_url=URL, api_key="key", tenant_id="t_unit", max_retries=0
    ) as c:
        with pytest.raises(ServerError) as exc_info:
            await c.delete_user("t_a", "u_1")
    assert exc_info.value.retry_after == 3.0
