"""Entrypoints separados para permitir Lambdas por responsabilidade."""

import json

from backend.handler import handler as api_handler
from backend.app.integrations.aws.waf_blocklist import WafBlocklistExecutor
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
    """Executa somente um payload emitido pelo workflow após aprovação distinta.

    Este handler não é uma rota HTTP. O workflow deve fornecer ``status=QUEUED``,
    ``approved=True``, os atores e a requisição imutável. Mesmo aprovado, o
    ambiente permanece em DRY-RUN até ``EXECUTION_MODE=apply`` ser explicitamente
    configurado na Lambda de execução.
    """
    if not isinstance(event, dict):
        return {"statusCode": 400, "body": json.dumps({"detail": "Evento inválido"})}
    request_id = event.get("request_id", "workflow-execution")
    requested_by = event.get("requested_by", {}) or {}
    approved_by = event.get("approved_by", {}) or {}
    if event.get("status") != "QUEUED" or event.get("approved") is not True:
        return {"statusCode": 409, "body": json.dumps({"status": "blocked", "detail": "Plano não está aprovado para execução"})}
    if not approved_by.get("actor_id") or approved_by.get("actor_id") == requested_by.get("actor_id"):
        return {"statusCode": 409, "body": json.dumps({"status": "blocked", "detail": "Aprovação ausente ou feita pelo solicitante"})}
    request = event.get("request")
    account_ids = event.get("account_ids", [])
    if not isinstance(request, dict) or not account_ids:
        return {"statusCode": 400, "body": json.dumps({"detail": "request e account_ids são obrigatórios"})}

    actor = Actor(actor_id=event.get("executor_id", "workflow-executor"))
    audit_context = AuditContext(request_id=request_id, actor=actor)
    audit_store.record("BLOCK_EXECUTION_STARTED", audit_context, plan_id=event.get("plan_id"), requested_by=requested_by, approved_by=approved_by)
    try:
        result = WafBlocklistExecutor(plan_service.adapter).execute(request, account_ids)
    except (PermissionError, ValueError) as exc:
        audit_store.record("BLOCK_EXECUTION_FAILED", audit_context, plan_id=event.get("plan_id"), detail=str(exc))
        return {"statusCode": 409, "body": json.dumps({"status": "FAILED", "detail": str(exc)})}
    audit_store.record("BLOCK_EXECUTION_COMPLETED", audit_context, plan_id=event.get("plan_id"), result=result)
    return {"statusCode": 200, "body": json.dumps({"status": "COMPLETED", "request_id": request_id, "result": result}, default=str)}
