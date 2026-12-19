"""API key operations on a cluster: 409 and 503 with Retry-After."""

from __future__ import annotations

import pytest
from pytest_httpx import HTTPXMock

from graphann import Client
from graphann.errors import ConflictError, ServerError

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
