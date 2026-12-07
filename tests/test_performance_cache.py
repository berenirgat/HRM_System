"""Verification tests for Performance (PER-01, PER-02/03) and Caching (PER-06)."""

from __future__ import annotations

import time


def test_per01_standard_api_p95_under_300ms(env_bundle, employee_headers):
    client = env_bundle["client"]
    latencies_ms: list[float] = []
    # Warm-up
    assert client.get("/api/core-hr/org/tree", headers=employee_headers).status_code == 200

    for _ in range(50):
        t0 = time.perf_counter()
        res = client.get("/api/core-hr/org/tree", headers=employee_headers)
        assert res.status_code == 200
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)

    latencies_ms.sort()
    p95 = latencies_ms[int(len(latencies_ms) * 0.95) - 1]
    assert p95 < 300.0, f"p95 latency too high: {p95:.2f}ms"


def test_per06_org_cache_hits_and_invalidation(env_bundle, hr_headers):
    client = env_bundle["client"]
    cache = env_bundle["core_hr_app"].state.cache
    cache.clear()

    # First call populates cache (miss)
    assert client.get("/api/core-hr/org/tree", headers=hr_headers).status_code == 200
    misses_after_first = cache.misses
    # Second call hits cache
    assert client.get("/api/core-hr/org/tree", headers=hr_headers).status_code == 200
    assert cache.hits >= 1
    assert cache.misses == misses_after_first

    # Mutating org structure invalidates org:* cache
    assert client.post(
        "/api/core-hr/org/departments",
        headers=hr_headers,
        json={"code": "MKT", "name": "Marketing", "parent_department_id": "dept-exec"},
    ).status_code == 201
    prev_misses = cache.misses
    tree = client.get("/api/core-hr/org/tree", headers=hr_headers).json()
    assert cache.misses > prev_misses
    assert any(c["code"] == "MKT" for c in tree[0]["children"])

