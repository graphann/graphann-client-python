"""Index.cluster totals and the cluster scope of the job list."""

from __future__ import annotations

import pytest
from pytest_httpx import HTTPXMock

from graphann import Client

BASE = "http://graphann.test"

INDEX = {
    "id": "idx1",
    "tenant_id": "t1",
    "name": "docs",
    "status": "ready",
    "num_docs": 120,
    "num_chunks": 900,
    "dimension": 384,
}

CLUSTER_JOBS = {
    "jobs": [
        {
            "job_id": "j2",
            "kind": "compaction",
            "tenant_id": "t1",
            "index_id": "idx1",
            "status": "running",
            "progress": {"chunks_done": 5, "chunks_total": 10},
            "node": "node-b",
        },
        {"job_id": "j1", "kind": "backup", "status": "completed", "node": "node-a"},
    ],
    "nodes_down": ["node-c"],
    "total": 2,
    "nodes_total": 3,
    "nodes_ok": 2,
    "partial": True,
}


def test_get_index_decodes_cluster_totals(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url=f"{BASE}/v1/tenants/t1/indexes/idx1",
        json={
            **INDEX,
            "cluster": {
                "documents": 240,
                "chunks": 1800,
                "bytes": 73400320,
                "shards_total": 2,
                "shards_ok": 1,
                "partial": True,
            },
        },
    )
    with Client(base_url=BASE) as c:
        got = c.get_index("t1", "idx1")
    assert got.cluster is not None
    assert (got.cluster.documents, got.cluster.chunks, got.cluster.bytes) == (
        240,
        1800,
        73400320,
    )
    assert (got.cluster.shards_total, got.cluster.shards_ok) == (2, 1)
    assert got.cluster.partial is True


def test_get_index_cluster_absent_on_older_server(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=f"{BASE}/v1/tenants/t1/indexes/idx1", json=INDEX)
    with Client(base_url=BASE) as c:
        got = c.get_index("t1", "idx1")
    assert got.cluster is None


def test_list_cluster_jobs_sends_scope_and_decodes_nodes(
    httpx_mock: HTTPXMock,
) -> None:
    httpx_mock.add_response(
        url=f"{BASE}/v1/jobs?scope=cluster&status=running&limit=25",
        json=CLUSTER_JOBS,
    )
    with Client(base_url=BASE) as c:
        got = c.list_cluster_jobs(status="running", limit=25)
    assert [j.job_id for j in got.jobs] == ["j2", "j1"]
    assert [j.node for j in got.jobs] == ["node-b", "node-a"]
    assert got.jobs[0].progress is not None
    assert got.jobs[0].progress.chunks_done == 5
    assert got.nodes_down == ["node-c"]
    assert (got.total, got.nodes_total, got.nodes_ok, got.partial) == (2, 3, 2, True)
    request = httpx_mock.get_requests()[0]
    assert "cursor" not in request.url.params


@pytest.mark.parametrize("body", [{"jobs": [], "total": 0}], ids=["single-node"])
def test_list_cluster_jobs_single_node_local_list(
    httpx_mock: HTTPXMock, body: dict
) -> None:
    httpx_mock.add_response(url=f"{BASE}/v1/jobs?scope=cluster", json=body)
    with Client(base_url=BASE) as c:
        got = c.list_cluster_jobs()
    assert got.jobs == []
    assert (got.total, got.nodes_total, got.nodes_ok, got.partial) == (0, 0, 0, False)
    assert got.nodes_down == []
