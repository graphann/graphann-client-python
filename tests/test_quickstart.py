"""The quickstart runs as printed against a mocked server."""

from __future__ import annotations

import json
import runpy
from pathlib import Path

import httpx
import pytest
import respx

QUICKSTART = Path(__file__).resolve().parents[1] / "examples" / "quickstart.py"
BASE = "http://quickstart.test"
TENANT_KEY = "ak_quickstart_secret_0123456789"
ADMIN_TOKEN = "node-admin-token"


@pytest.mark.parametrize("key_refused", [False, True])
def test_quickstart_output_and_requests(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    key_refused: bool,
) -> None:
    monkeypatch.setenv("GRAPHANN_BASE_URL", BASE)
    monkeypatch.setenv("GRAPHANN_ADMIN_KEY", ADMIN_TOKEN)
    monkeypatch.delenv("OLLAMA_URL", raising=False)
    monkeypatch.setattr("time.sleep", lambda _: None)

    with respx.mock(base_url=BASE) as mock:
        tenants = mock.post("/v1/tenants").respond(201, json={"id": "t_1", "name": "n"})
        keys = mock.post(path__regex=r"/api-keys$")
        if key_refused:
            keys.respond(403, json={"error": {"code": "forbidden", "message": "no"}})
        else:
            keys.respond(201, json={"id": "key_1", "plaintext": TENANT_KEY})
        indexes = mock.post(path__regex=r"/indexes$").respond(201, json={"id": "i_1"})
        mock.post(path__regex=r"/documents$").respond(
            200, json={"added": 10, "index_id": "i_1", "chunk_ids": []}
        )
        mock.post(path__regex=r"/search$").respond(
            200, json={"results": [], "total": 0}
        )
        switch = mock.patch(path__regex=r"/embedding-model$").respond(
            202, json={"job_id": "j_1", "status": "queued"}
        )
        mock.get("/v1/jobs/j_1").mock(
            return_value=httpx.Response(
                200, json={"job_id": "j_1", "status": "completed"}
            )
        )
        runpy.run_path(str(QUICKSTART), run_name="__main__")

    out, err = capsys.readouterr()
    assert TENANT_KEY not in out + err
    assert ADMIN_TOKEN not in out + err
    assert "\\n" not in out
    assert "\n=== initial search ===" in out
    admin = tenants.calls.last.request.headers
    assert admin["X-GraphANN-Admin-Token"] == ADMIN_TOKEN
    assert "X-API-Key" not in admin
    scoped = indexes.calls.last.request.headers
    if key_refused:
        assert scoped["X-GraphANN-Admin-Token"] == ADMIN_TOKEN
        assert "X-API-Key" not in scoped
    else:
        assert scoped["X-API-Key"] == TENANT_KEY
        assert "X-GraphANN-Admin-Token" not in scoped
    assert "endpoint_override" not in json.loads(switch.calls.last.request.content)
