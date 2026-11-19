from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

try:
    import boto3
except ImportError:  # pragma: no cover - boto3 existe no pacote Lambda
    boto3 = None


logger = logging.getLogger("wafblocklist.audit")
logger.setLevel(logging.INFO)


@dataclass(frozen=True)
class Actor:
    actor_id: str
    email: str | None = None
    display_name: str | None = None
    groups: tuple[str, ...] = ()
    actor_type: str = "human"

    @property
    def label(self) -> str:
        return self.email or self.display_name or self.actor_id


@dataclass(frozen=True)
class AuditContext:
    request_id: str
    actor: Actor
    source_ip: str | None = None
    user_agent: str | None = None


def actor_from_request(request: Any) -> Actor:
    """Read identity headers injected by the authenticated ALB/OIDC layer.

    Direct local requests intentionally use a clearly marked local actor. In a
    production deployment REQUIRE_AUTH must be enabled so an absent identity
    is rejected by the API layer instead of being silently accepted.
    """
    actor_id = request.headers.get("x-amzn-oidc-identity") or request.headers.get("x-actor-id")
    email = request.headers.get("x-actor-email")
    display_name = request.headers.get("x-actor-name")
    groups = tuple(filter(None, (request.headers.get("x-actor-groups") or "").split(",")))
    if actor_id:
        return Actor(actor_id=actor_id, email=email, display_name=display_name, groups=groups)
    if os.getenv("REQUIRE_AUTH", "false").lower() == "true":
        raise PermissionError("Identidade autenticada não encontrada")
    return Actor(actor_id="local-development", email="local@development", actor_type="local")


def context_from_request(request: Any) -> AuditContext:
    forwarded_for = request.headers.get("x-forwarded-for", "").split(",")[0].strip() or None
    trace_id = request.headers.get("x-amzn-trace-id")
    return AuditContext(
        request_id=trace_id or f"req_{uuid4().hex[:16]}",
        actor=actor_from_request(request),
        source_ip=forwarded_for,
        user_agent=request.headers.get("user-agent"),
    )


class AuditStore:
    def __init__(self) -> None:
        self._events: dict[str, list[dict[str, Any]]] = {}
        self._table_name = os.getenv("AUDIT_TABLE_NAME", "")
        self._table: Any = None
        if self._table_name and boto3 is not None:
            boto3_client: Any = boto3
            self._table = boto3_client.resource("dynamodb").Table(self._table_name)

    def record(self, event_type: str, context: AuditContext, **details: Any) -> dict[str, Any]:
        now = datetime.now(UTC).isoformat()
        event_id = f"evt_{uuid4().hex[:16]}"
        event = {
            "pk": f"REQUEST#{context.request_id}",
            "sk": f"EVENT#{now}#{event_id}",
            "event_id": event_id,
            "event_type": event_type,
            "request_id": context.request_id,
            "created_at": now,
            "actor_id": context.actor.actor_id,
            "actor_type": context.actor.actor_type,
            "actor_email": context.actor.email,
            "actor_display_name": context.actor.display_name,
            "actor_groups": list(context.actor.groups),
            "source_ip": context.source_ip,
            "user_agent": context.user_agent,
            **details,
        }
        self._events.setdefault(context.request_id, []).append(event)
        logger.info(json.dumps(event, default=str, ensure_ascii=False))
        if self._table is not None:
            item = {key: value for key, value in event.items() if value is not None}
            self._table.put_item(Item=item, ConditionExpression="attribute_not_exists(pk) AND attribute_not_exists(sk)")
        return event

    def list_events(self, request_id: str) -> list[dict[str, Any]]:
        return list(self._events.get(request_id, []))


audit_store = AuditStore()
