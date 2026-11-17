from __future__ import annotations

import os
import tempfile
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="imrelay-test-")
os.environ["IM_RELAY_DB_URL"] = f"sqlite:///{(Path(TMP) / 'test.db').as_posix()}"
os.environ["IM_RELAY_DATA_DIR"] = TMP
os.environ["IM_RELAY_AGENT_TOKEN"] = "test-agent"
os.environ["IM_RELAY_ADMIN_TOKEN"] = "test-admin"

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

AGENT_HEADERS = {"Authorization": "Bearer test-agent"}
ADMIN_HEADERS = {"Authorization": "Bearer test-admin"}


def test_delivery_flow() -> None:
    with TestClient(app) as client:
        register = client.post(
            "/v1/clients/register",
            headers=AGENT_HEADERS,
            json={
                "agent_id": "a1",
                "client_id": "c1",
                "account_id": "acc1",
                "supported_actions": ["send_text"],
                "groups": [{"conversation_id": "R:g1", "group_name": "测试群"}],
            },
        )
        assert register.status_code == 200, register.text
        client_uid = register.json()["client_uid"]
        assert client_uid == "a1:c1"

        send = client.post(
            "/api/send",
            headers=ADMIN_HEADERS,
            json={
                "client_uid": client_uid,
                "conversation_id": "R:g1",
                "conversation_type": "group",
                "action_type": "send_text",
                "content": "你好",
                "idempotency_key": "k1",
            },
        )
        assert send.status_code == 200, send.text
        delivery_id = send.json()["delivery_id"]

        duplicate = client.post(
            "/api/send",
            headers=ADMIN_HEADERS,
            json={
                "client_uid": client_uid,
                "conversation_id": "R:g1",
                "conversation_type": "group",
                "action_type": "send_text",
                "content": "你好",
                "idempotency_key": "k1",
            },
        )
        assert duplicate.json()["delivery_id"] == delivery_id

        claim = client.post(
            "/v1/deliveries/claim",
            headers=AGENT_HEADERS,
            json={
                "client_uid": client_uid,
                "owner_token": "owner-1",
                "lease_seconds": 60,
                "supported_action_types": ["send_text"],
            },
        )
        delivery = claim.json()["delivery"]
        assert delivery["delivery_id"] == delivery_id
        assert delivery["payload"]["content"] == "你好"

        started = client.post(
            f"/v1/deliveries/{delivery_id}/start",
            headers=AGENT_HEADERS,
            json={
                "owner_token": "owner-1",
                "payload_sha256": delivery["payload_sha256"],
                "lease_seconds": 120,
            },
        )
        assert started.status_code == 200, started.text
        attempt_id = started.json()["attempt_id"]
        assert attempt_id == 1

        mismatch = client.post(
            f"/v1/deliveries/{delivery_id}/start",
            headers=AGENT_HEADERS,
            json={"owner_token": "owner-1", "payload_sha256": "bad", "lease_seconds": 120},
        )
        assert mismatch.status_code == 409

        ack = client.post(
            f"/v1/deliveries/{delivery_id}/ack",
            headers=AGENT_HEADERS,
            json={
                "owner_token": "owner-1",
                "attempt_id": attempt_id,
                "outcome": "performed",
                "provider_reference": "mock",
            },
        )
        assert ack.status_code == 200, ack.text
        assert ack.json()["status"] == "completed"

        status = client.get(f"/v1/deliveries/{delivery_id}", headers=AGENT_HEADERS)
        body = status.json()
        assert body["status"] == "completed"
        assert body["outcome"] == "performed"


def test_auth_required() -> None:
    with TestClient(app) as client:
        assert client.get("/api/overview").status_code == 401
        assert client.get("/api/overview", headers={"Authorization": "Bearer nope"}).status_code == 403


def test_uncertain_does_not_retry() -> None:
    with TestClient(app) as client:
        client.post(
            "/v1/clients/register",
            headers=AGENT_HEADERS,
            json={"agent_id": "a2", "client_id": "c2", "supported_actions": ["send_text"]},
        )
        send = client.post(
            "/api/send",
            headers=ADMIN_HEADERS,
            json={
                "client_uid": "a2:c2",
                "conversation_id": "R:g2",
                "conversation_type": "group",
                "content": "x",
                "idempotency_key": "k2",
            },
        )
        delivery_id = send.json()["delivery_id"]
        client.post(
            "/v1/deliveries/claim",
            headers=AGENT_HEADERS,
            json={"client_uid": "a2:c2", "owner_token": "o2", "lease_seconds": 60},
        )
        client.post(
            f"/v1/deliveries/{delivery_id}/start",
            headers=AGENT_HEADERS,
            json={"owner_token": "o2", "lease_seconds": 120},
        )
        ack = client.post(
            f"/v1/deliveries/{delivery_id}/ack",
            headers=AGENT_HEADERS,
            json={"owner_token": "o2", "attempt_id": 1, "outcome": "uncertain"},
        )
        assert ack.json()["status"] == "failed"
        again = client.post(
            "/v1/deliveries/claim",
            headers=AGENT_HEADERS,
            json={"client_uid": "a2:c2", "owner_token": "o3", "lease_seconds": 60},
        )
        assert again.json()["delivery"] is None