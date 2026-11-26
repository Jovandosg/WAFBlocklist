import json

from backend.handlers import execute_approved_handler


def _event(**overrides):
    event = {
        "request_id": "req_test_execution",
        "plan_id": "pln_test",
        "status": "QUEUED",
        "approved": True,
        "requested_by": {"actor_id": "requester"},
        "approved_by": {"actor_id": "approver"},
        "account_ids": ["123456789012"],
        "request": {
            "account_ids": ["123456789012"],
            "add_ipv4": ["192.0.2.10"],
            "reason": "Teste de execução aprovada",
        },
    }
    event.update(overrides)
    return event


def test_execution_is_blocked_without_approval():
    response = execute_approved_handler(_event(approved=False), None)
    assert response["statusCode"] == 409
    assert "não está aprovado" in json.loads(response["body"])["detail"]


def test_requester_cannot_execute_own_approval():
    response = execute_approved_handler(_event(approved_by={"actor_id": "requester"}), None)
    assert response["statusCode"] == 409
    assert "solicitante" in json.loads(response["body"])["detail"]


def test_approved_execution_stays_dry_run_in_mock_mode():
    response = execute_approved_handler(_event(), None)
    payload = json.loads(response["body"])
    assert response["statusCode"] == 200
    assert payload["result"]["mode"] == "DRY_RUN"
    assert payload["result"]["results"][0]["status"] == "DRY_RUN"
