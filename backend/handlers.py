"""Entrypoints separados para permitir Lambdas por responsabilidade."""

from backend.handler import handler as api_handler
from backend.app.models.schemas import TargetLookupResponse, normalize_target
from backend.app.services.audit import Actor, AuditContext, audit_store
from backend.app.services.plans import plan_service


# Os handlers HTTP usam o mesmo contrato FastAPI e podem ser registrados em
# Lambdas independentes sem criar um segundo API público.
def collection_submit_handler(event, context):
    return api_handler(event, context)


def plan_submit_handler(event, context):
    return api_handler(event, context)


def collect_account_handler(event, context):
    """Consulta uma conta por execução; não possui caminho mutável."""
    account_id = event.get("account_id") if isinstance(event, dict) else None
    raw_target = event.get("target") if isinstance(event, dict) else None
    request_id = event.get("request_id", "worker-local") if isinstance(event, dict) else "worker-local"
    if not account_id or not raw_target:
        return {"status": "FAILED", "error_code": "InvalidWorkerInput", "request_id": request_id}
    try:
        target = raw_target if isinstance(raw_target, TargetLookupResponse) else normalize_target(raw_target)
        scope = event.get("scope", "CLOUDFRONT")
        region = event.get("region", "us-east-1")
        match = (
            plan_service.adapter.query_target_all(account_id, target)
            if scope == "ALL"
            else plan_service.adapter.query_target(account_id, target, scope, region)
        )
        actor = Actor(actor_id=event.get("actor_id", "workflow-collection"))
        audit_store.record(
            "COLLECTION_ACCOUNT_COMPLETED",
            AuditContext(request_id=request_id, actor=actor),
            account_id=account_id,
            status=match.status,
            locations=match.locations,
            errors=match.errors,
        )
        return match.model_dump()
    except ValueError as exc:
        return {"status": "FAILED", "error_code": "InvalidTarget", "detail": str(exc), "request_id": request_id}


def execute_approved_handler(event, context):
    # A execução mutável será ligada ao Step Functions após a role de escrita
    # e os controles de aprovação estarem configurados no ambiente.
    return {"statusCode": 409, "body": '{"status":"blocked","detail":"Execução mutável requer workflow aprovado"}'}
