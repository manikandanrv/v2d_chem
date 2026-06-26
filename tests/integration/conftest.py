"""Helpers for integration tests: spin up a tenant and yield an authed client."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient

from scripts.bootstrap import bootstrap


@dataclass
class AuthedClient:
    client: TestClient
    tenant_id: str
    user_id: str
    token: str
    device_token: str | None = None

    def headers(self) -> dict:
        h = {"Authorization": f"Bearer {self.token}"}
        if self.device_token:
            h["X-Device-Token"] = self.device_token
        return h

    def get(self, url, **kw):
        kw.setdefault("headers", self.headers())
        return self.client.get(url, **kw)

    def post(self, url, **kw):
        kw.setdefault("headers", self.headers())
        return self.client.post(url, **kw)

    def patch(self, url, **kw):
        kw.setdefault("headers", self.headers())
        return self.client.patch(url, **kw)

    def delete(self, url, **kw):
        kw.setdefault("headers", self.headers())
        return self.client.delete(url, **kw)

    def enroll_device(self, code: str | None = None) -> str:
        """Convenience for Phase 2k+ tests that exercise the
        dual-token capture endpoints. Bootstraps a fleet device under
        the current tenant and pins the device JWT onto this client
        so subsequent calls carry ``X-Device-Token`` automatically."""
        import uuid as _uuid

        code = code or f"DEV-{_uuid.uuid4().hex[:6].upper()}"
        r = self.post(
            "/api/v1/mes/devices",
            json={"code": code, "name": code},
        )
        assert r.status_code == 201, r.text
        payload = r.json()["enrollment_payload"]
        r = self.client.post(
            "/api/v1/mes/devices/enroll",
            json={
                "enrollment_payload": payload,
                "device_uuid": f"hw-{_uuid.uuid4().hex[:8]}",
                "model": "TestDevice",
                "os_version": "test",
                "app_version": "test",
            },
        )
        assert r.status_code == 200, r.text
        self.device_token = r.json()["device_token"]
        return self.device_token


@pytest.fixture()
def authed(client, reset_db) -> Iterator[AuthedClient]:
    code = f"INT_{uuid.uuid4().hex[:6].upper()}"
    email = f"admin+{uuid.uuid4().hex[:6]}@v2d.local"
    password = "v2d-passw0rd"
    info = bootstrap(code=code, name="Integration Tenant", admin_email=email, admin_password=password)

    r = client.post(
        "/api/v1/auth/token",
        json={"tenant_code": code, "email": email, "password": password},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    yield AuthedClient(
        client=client,
        tenant_id=info["tenant_id"],
        user_id=info["user_id"],
        token=body["access_token"],
    )
