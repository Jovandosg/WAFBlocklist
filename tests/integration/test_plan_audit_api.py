from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.services.plans import plan_service


client = TestClient(app)


def _payload():
    return {
        "account_ids": ["123456789012"],
        "add_ipv4": ["192.0.2.10"],
        "reason": "Incidente INC-1234 confirmado",
    }


def test_plan_records_authenticated_actor_and_request_id():
    response = client.post(
        "/api/v1/plans",
        json=_payload(),
        headers={
            "x-amzn-oidc-identity": "user-creator",
            "x-actor-email": "creator@example.com",
            "x-amzn-trace-id": "Root=1-plan-audit",
        },
    )

    assert response.status_code == 201
    body = response.json()
    assert body["request_id"] == "Root=1-plan-audit"
    assert body["requested_by"]["actor_id"] == "user-creator"
    audit = client.get(f"/api/v1/plans/{body['id']}/audit")
    assert audit.status_code == 200
    assert audit.json()["items"][0]["event_type"] == "BLOCK_PLAN_CREATED"


def test_plan_cannot_be_approved_by_requester():
    created = client.post(
        "/api/v1/plans",
        json=_payload(),
        headers={"x-amzn-oidc-identity": "same-user"},
    ).json()

    response = client.post(
        f"/api/v1/plans/{created['id']}/approve",
        json={"reason": "Aprovação para teste controlado"},
        headers={"x-amzn-oidc-identity": "same-user"},
    )
    assert response.status_code == 409
    assert "próprio plano" in response.json()["detail"]


def test_plan_approval_records_different_actor():
    created = client.post(
        "/api/v1/plans",
        json=_payload(),
        headers={"x-amzn-oidc-identity": "requester"},
    ).json()

    response = client.post(
        f"/api/v1/plans/{created['id']}/approve",
        json={"reason": "Aprovação pelo time de segurança"},
        headers={"x-amzn-oidc-identity": "approver", "x-actor-email": "approver@example.com"},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "QUEUED"
    audit = client.get(f"/api/v1/plans/{created['id']}/audit").json()["items"]
    assert [item["event_type"] for item in audit] == ["BLOCK_PLAN_CREATED", "BLOCK_PLAN_APPROVED"]
