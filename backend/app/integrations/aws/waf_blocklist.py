"""Executor seguro da blocklist CloudFront WAFv2.

A lógica mutável foi separada do adapter de consulta. O módulo suporta o mesmo
modelo do script operacional recebido: IP Sets, Regex Pattern Sets, Rule Group,
migração de regras inline e associação opcional às distribuições CloudFront.

Nenhuma chamada mutável é feita quando ``apply=False``. A camada de workflow é
responsável por exigir aprovação e por habilitar ``apply`` em ambiente controlado.
"""
from __future__ import annotations

import ipaddress
import math
import re
import time
from typing import Any, Callable

from botocore.exceptions import ClientError

from backend.app.core.config import settings
from backend.app.models.schemas import ChangePlanRequest

REGION = "us-east-1"
SCOPE = "CLOUDFRONT"
ROLE = "OrganizationAccountAccessRole"
IPSET_NAMES = {"4": "ccoe-blocklist-ipv4", "6": "ccoe-blocklist-ipv6"}
ACL_NAME = "ccoe-cloudfront-blocklist"
ASN_RULE = "block-asn"
DOMAIN_RULE = "block-domains"
DOMAIN_HEADERS = ("referer", "origin", "host")
DOMAIN_SET_PREFIX = "ccoe-blocklist-domains-"
DOMAIN_SETS_MAX = 8
REGEX_MAX_LEN = 200
REGEX_PER_SET = 10
DOMAIN_SET_WCU = 3 * (25 + 10)
RG_NAME = "ccoe-blocklist-rg"
RG_REF_RULE = "ref-ccoe-blocklist-rg"
RG_HEADROOM = 1.25
RG_CAP_MAX = 5000
ASN_MAX = 100
LIST_KEYS = {"ip_sets": "IPSets", "web_acls": "WebACLs", "rule_groups": "RuleGroups", "regex_pattern_sets": "RegexPatternSets"}


def normalize_ips(items: list[str]) -> dict[str, set[str]]:
    result = {"4": set(), "6": set()}
    for raw in items:
        try:
            network = ipaddress.ip_network(raw.strip(), strict=False)
        except ValueError as exc:
            raise ValueError(f"IP ou CIDR inválido: {raw}") from exc
        result[str(network.version)].add(str(network))
    return result


def parse_asns(items: list[str]) -> set[int]:
    result: set[int] = set()
    for raw in items:
        try:
            number = int(raw.strip().upper().removeprefix("AS"))
        except ValueError as exc:
            raise ValueError(f"ASN inválido: {raw}") from exc
        if not 1 <= number <= 4_294_967_295:
            raise ValueError(f"ASN fora do intervalo válido: {raw}")
        result.add(number)
    return result


def parse_domains(items: list[str]) -> set[str]:
    result: set[str] = set()
    pattern = re.compile(r"([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]{2,63}")
    for raw in items:
        domain = raw.strip().lower().split("://", 1)[-1].split("/", 1)[0].split(":", 1)[0].removeprefix("*.")
        if not pattern.fullmatch(domain):
            raise ValueError(f"Domínio inválido: {raw}")
        result.add(domain)
    return result


def pack_regexes(domains: set[str]) -> list[str]:
    regexes: list[str] = []
    current = ""
    for domain in sorted(domains):
        escaped = domain.replace(".", r"\.")
        if len(escaped) > REGEX_MAX_LEN:
            raise ValueError(f"Domínio longo demais para uma regex ({len(escaped)} > {REGEX_MAX_LEN}): {domain}")
        candidate = f"{current}|{escaped}" if current else escaped
        if len(candidate) <= REGEX_MAX_LEN:
            current = candidate
        else:
            regexes.append(current)
            current = escaped
    if current:
        regexes.append(current)
    if len(regexes) > REGEX_PER_SET:
        raise ValueError(f"Conjunto de domínios excede {REGEX_PER_SET} regexes")
    return regexes


def domains_from_regexes(items: list[dict[str, str]]) -> set[str]:
    return {part.replace(r"\.", ".") for item in items for part in item["RegexString"].split("|") if part}


def plan_domain_sets(current: dict[int, set[str]], add: set[str], remove: set[str]) -> dict[int, set[str]]:
    """Mantém domínios existentes no mesmo set e distribui novos por first-fit."""
    sets = {index: set(domains) - remove for index, domains in current.items()}
    present = set().union(*sets.values()) if sets else set()
    for domain in sorted(add - present):
        for index in sorted(sets):
            try:
                fits = len(pack_regexes(sets[index] | {domain})) <= REGEX_PER_SET
            except ValueError as exc:
                if "excede 10 regexes" not in str(exc):
                    raise
                fits = False
            if fits:
                sets[index].add(domain)
                break
        else:
            free = [index for index in range(1, DOMAIN_SETS_MAX + 1) if index not in sets]
            if not free:
                raise ValueError(f"limite de {DOMAIN_SETS_MAX} sets de domínios atingido (não coube {domain})")
            sets[free[0]] = {domain}
    return sets


def visibility(name: str) -> dict[str, Any]:
    return {"SampledRequestsEnabled": True, "CloudWatchMetricsEnabled": True, "MetricName": name}


def list_all(waf: Any, kind: str) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    marker: dict[str, str] = {}
    while True:
        page = getattr(waf, f"list_{kind}")(Scope=SCOPE, Limit=100, **marker)
        result.extend(page.get(LIST_KEYS[kind], []))
        if not page.get("NextMarker"):
            return result
        marker = {"NextMarker": page["NextMarker"]}


def find(waf: Any, kind: str, name: str) -> dict[str, Any] | None:
    return next((item for item in list_all(waf, kind) if item["Name"] == name), None)


def asn_rule(priority: int, asns: set[int]) -> dict[str, Any]:
    return {"Name": ASN_RULE, "Priority": priority, "Action": {"Block": {}}, "Statement": {"AsnMatchStatement": {"AsnList": sorted(asns)}}, "VisibilityConfig": visibility(ASN_RULE)}


def domain_set_rule(priority: int, index: int, arn: str) -> dict[str, Any]:
    statements = [{"RegexPatternSetReferenceStatement": {"ARN": arn, "FieldToMatch": {"SingleHeader": {"Name": header}}, "TextTransformations": [{"Priority": 0, "Type": "LOWERCASE"}]}} for header in DOMAIN_HEADERS]
    name = f"{DOMAIN_RULE}-{index}"
    return {"Name": name, "Priority": priority, "Action": {"Block": {}}, "Statement": {"OrStatement": {"Statements": statements}}, "VisibilityConfig": visibility(name)}


def rule_group_rules(asns: set[int], set_arns: dict[int, str]) -> list[dict[str, Any]]:
    rules: list[dict[str, Any]] = []
    if asns:
        rules.append(asn_rule(len(rules), asns))
    for index in sorted(set_arns):
        rules.append(domain_set_rule(len(rules), index, set_arns[index]))
    return rules


def reference_rule(priority: int, arn: str) -> dict[str, Any]:
    return {"Name": RG_REF_RULE, "Priority": priority, "OverrideAction": {"None": {}}, "Statement": {"RuleGroupReferenceStatement": {"ARN": arn}}, "VisibilityConfig": visibility(RG_REF_RULE)}


def _retry(fn: Callable[..., Any], retry_codes: tuple[str, ...] = ("WAFUnavailableEntityException",), **kwargs: Any) -> Any:
    for attempt in range(6):
        try:
            return fn(**kwargs)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") not in retry_codes or attempt == 5:
                raise
            time.sleep(5)
    raise RuntimeError("retry loop terminou inesperadamente")


class WafBlocklistExecutor:
    """Aplica um plano por conta; por padrão somente lê e calcula o plano."""

    def __init__(self, adapter: Any, apply: bool | None = None) -> None:
        self.adapter = adapter
        self.apply = settings.execution_mode.lower() == "apply" if apply is None else apply

    def execute(self, plan: ChangePlanRequest | dict[str, Any], account_ids: list[str]) -> dict[str, Any]:
        request = plan if isinstance(plan, ChangePlanRequest) else ChangePlanRequest.model_validate(plan)
        if self.apply and settings.execution_mode.lower() != "apply":
            raise PermissionError("EXECUTION_MODE não permite mutações AWS")
        results = []
        for account_id in account_ids:
            try:
                results.append(self._execute_account(account_id, request))
            except (ClientError, ValueError) as exc:
                results.append({"account_id": account_id, "status": "FAILED", "detail": str(exc)})
        return {"mode": "APPLY" if self.apply else "DRY_RUN", "results": results}

    def _execute_account(self, account_id: str, request: ChangePlanRequest) -> dict[str, Any]:
        if getattr(self.adapter, "mock_mode", False):
            return {"account_id": account_id, "status": "DRY_RUN", "detail": "Conta mockada; nenhuma mutação foi feita."}
        session = self._execution_session(account_id)
        waf = session.client("wafv2", region_name=REGION)
        cloudfront = session.client("cloudfront", region_name=REGION)
        add = normalize_ips(request.add_ipv4 + request.add_ipv6)
        remove = normalize_ips(request.remove_ipv4 + request.remove_ipv6)
        asn_add, asn_remove = parse_asns(request.add_asns), parse_asns(request.remove_asns)
        domain_add, domain_remove = parse_domains(request.add_domains), parse_domains(request.remove_domains)
        ip_arns = {version: self._ensure_ip_set(waf, version, add[version], remove[version]) for version in ("4", "6")}
        _, seed_asns, seed_domains = self._acl_state(waf)
        rg_arn = self._ensure_rule_group(waf, asn_add, asn_remove, domain_add, domain_remove, seed_asns, seed_domains)
        acl_arn = self._ensure_acl(waf, ip_arns, rg_arn)
        self._handle_distributions(cloudfront, acl_arn, request.attach_to_distributions)
        return {"account_id": account_id, "status": "APPLIED" if self.apply else "DRY_RUN", "web_acl_arn": acl_arn}

    def _execution_session(self, account_id: str) -> Any:
        """Assume uma role própria para escrita, distinta da role de consulta."""
        master = self.adapter._master_session()
        if account_id == self.adapter.master_account_id:
            return master
        source_identity = f"waf-exec-{account_id}-{int(time.time())}"
        credentials = master.client("sts", region_name=REGION).assume_role(
            RoleArn=f"arn:aws:iam::{account_id}:role/{settings.aws_execution_role_name}",
            RoleSessionName=source_identity,
            SourceIdentity=source_identity,
            DurationSeconds=900,
        )["Credentials"]
        import boto3
        return boto3.Session(
            aws_access_key_id=credentials["AccessKeyId"],
            aws_secret_access_key=credentials["SecretAccessKey"],
            aws_session_token=credentials["SessionToken"],
            region_name=REGION,
        )

    def _ensure_ip_set(self, waf: Any, version: str, add: set[str], remove: set[str]) -> str | None:
        found = find(waf, "ip_sets", IPSET_NAMES[version])
        if not found:
            if not self.apply:
                return None
            response = waf.create_ip_set(Name=IPSET_NAMES[version], Scope=SCOPE, IPAddressVersion=f"IPV{version}", Addresses=sorted(add), Description="CCoE CloudFront blocklist")
            return response["Summary"]["ARN"]
        detail = waf.get_ip_set(Name=found["Name"], Scope=SCOPE, Id=found["Id"])
        current = set(detail["IPSet"].get("Addresses", []))
        updated = (current | add) - remove
        if self.apply and updated != current:
            waf.update_ip_set(Name=found["Name"], Scope=SCOPE, Id=found["Id"], Addresses=sorted(updated), LockToken=detail["LockToken"])
        return found["ARN"]

    def _load_domain_sets(self, waf: Any) -> dict[int, dict[str, Any]]:
        result = {}
        for item in list_all(waf, "regex_pattern_sets"):
            suffix = item["Name"][len(DOMAIN_SET_PREFIX):]
            if item["Name"].startswith(DOMAIN_SET_PREFIX) and suffix.isdigit():
                detail = waf.get_regex_pattern_set(Name=item["Name"], Scope=SCOPE, Id=item["Id"])
                result[int(suffix)] = {"id": item["Id"], "arn": item["ARN"], "lock": detail["LockToken"], "domains": domains_from_regexes(detail["RegexPatternSet"].get("RegularExpressionList", []))}
        return result

    def _ensure_rule_group(self, waf: Any, asn_add: set[int], asn_remove: set[int], domain_add: set[str], domain_remove: set[str], seed_asns: set[int], seed_domains: set[str]) -> str | None:
        found = find(waf, "rule_groups", RG_NAME)
        current_asns: set[int] = set()
        current_indexes: set[int] = set()
        lock = None
        group = None
        if found:
            detail = waf.get_rule_group(Name=RG_NAME, Scope=SCOPE, Id=found["Id"])
            group, lock = detail["RuleGroup"], detail["LockToken"]
            assert group is not None
            for rule in group.get("Rules", []):
                if rule["Name"] == ASN_RULE:
                    current_asns = set(rule["Statement"]["AsnMatchStatement"]["AsnList"])
                if rule["Name"].startswith(DOMAIN_RULE + "-"):
                    current_indexes.add(int(rule["Name"].rsplit("-", 1)[1]))
        current_sets = self._load_domain_sets(waf)
        new_asns = ((current_asns | seed_asns) | asn_add) - asn_remove
        if len(new_asns) > ASN_MAX:
            raise ValueError(f"{len(new_asns)} ASNs excede o limite de {ASN_MAX} por regra")
        new_sets = plan_domain_sets({i: item["domains"] for i, item in current_sets.items()}, (seed_domains | domain_add) - domain_remove, domain_remove)
        used = sorted(index for index, domains in new_sets.items() if domains)
        if not new_asns and not used and not found:
            return None
        asn_capacity = waf.check_capacity(Scope=SCOPE, Rules=[asn_rule(0, new_asns or {1})])["Capacity"]
        needed = (asn_capacity if new_asns else 0) + len(used) * DOMAIN_SET_WCU
        if found and group is not None and needed > group["Capacity"]:
            raise ValueError(f"regras precisam de ~{needed} WCU e o rule group tem {group['Capacity']}")
        capacity = group["Capacity"] if found and group is not None else min(RG_CAP_MAX, math.ceil((asn_capacity + DOMAIN_SETS_MAX * DOMAIN_SET_WCU) * RG_HEADROOM))
        if capacity < needed:
            raise ValueError(f"capacidade {capacity} é menor que as ~{needed} WCU necessárias")
        if not self.apply:
            return found["ARN"] if found else None
        arns: dict[int, str] = {}
        description = "CCoE blocklist de dominios - Referer, Origin e Host"
        for index in used:
            regexes = [{"RegexString": value} for value in pack_regexes(new_sets[index])]
            if index not in current_sets:
                arns[index] = _retry(waf.create_regex_pattern_set, Name=f"{DOMAIN_SET_PREFIX}{index}", Scope=SCOPE, Description=description, RegularExpressionList=regexes)["Summary"]["ARN"]
            else:
                arns[index] = current_sets[index]["arn"]
                if current_sets[index]["domains"] != new_sets[index]:
                    waf.update_regex_pattern_set(Name=f"{DOMAIN_SET_PREFIX}{index}", Scope=SCOPE, Id=current_sets[index]["id"], Description=description, RegularExpressionList=regexes, LockToken=current_sets[index]["lock"])
        rules = rule_group_rules(new_asns, arns)
        if found:
            if new_asns != current_asns or set(used) != current_indexes:
                assert group is not None and lock is not None
                _retry(waf.update_rule_group, Name=RG_NAME, Scope=SCOPE, Id=found["Id"], Rules=rules, VisibilityConfig=group["VisibilityConfig"], LockToken=lock)
            group_arn = found["ARN"]
        else:
            group_arn = _retry(waf.create_rule_group, Name=RG_NAME, Scope=SCOPE, Capacity=capacity, Rules=rules, VisibilityConfig=visibility(RG_NAME))["Summary"]["ARN"]
        for index, item in current_sets.items():
            if not new_sets.get(index):
                _retry(waf.delete_regex_pattern_set, ("WAFAssociatedItemException", "WAFUnavailableEntityException"), Name=f"{DOMAIN_SET_PREFIX}{index}", Scope=SCOPE, Id=item["id"], LockToken=item["lock"])
        return group_arn

    def _acl_state(self, waf: Any) -> tuple[bool, set[int], set[str]]:
        found = find(waf, "web_acls", ACL_NAME)
        if not found:
            return False, set(), set()
        acl = waf.get_web_acl(Name=ACL_NAME, Scope=SCOPE, Id=found["Id"])["WebACL"]
        if any(rule["Name"] == RG_REF_RULE for rule in acl.get("Rules", [])):
            return True, set(), set()
        asns, domains = set(), set()
        for rule in acl.get("Rules", []):
            if rule["Name"] == ASN_RULE:
                asns = set(rule["Statement"]["AsnMatchStatement"]["AsnList"])
            elif rule["Name"] == DOMAIN_RULE:
                statements = rule["Statement"].get("OrStatement", {}).get("Statements", [rule["Statement"]])
                domains |= {item["ByteMatchStatement"]["SearchString"].decode() for item in statements}
        return False, asns, domains

    def _ensure_acl(self, waf: Any, ip_arns: dict[str, str | None], rg_arn: str | None) -> str | None:
        found = find(waf, "web_acls", ACL_NAME)
        if not found:
            if not self.apply or not all(ip_arns.values()):
                return None
            rules = [{"Name": f"block-ipv{version}", "Priority": priority, "Action": {"Block": {}}, "Statement": {"IPSetReferenceStatement": {"ARN": ip_arns[version]}}, "VisibilityConfig": visibility(f"block-ipv{version}")} for priority, version in enumerate(("4", "6"))]
            if rg_arn:
                rules.append(reference_rule(len(rules), rg_arn))
            return _retry(waf.create_web_acl, Name=ACL_NAME, Scope=SCOPE, DefaultAction={"Allow": {}}, Rules=rules, VisibilityConfig=visibility(ACL_NAME))["Summary"]["ARN"]
        detail = waf.get_web_acl(Name=ACL_NAME, Scope=SCOPE, Id=found["Id"])
        acl, rules = detail["WebACL"], detail["WebACL"].get("Rules", [])
        inline = [rule for rule in rules if rule["Name"] in (ASN_RULE, DOMAIN_RULE)]
        if any(rule["Name"] == RG_REF_RULE for rule in rules) or not rg_arn:
            return found["ARN"]
        if self.apply:
            priority = min((rule["Priority"] for rule in inline), default=max((rule["Priority"] for rule in rules), default=-1) + 1)
            new_rules = [rule for rule in rules if rule["Name"] not in {item["Name"] for item in inline}] + [reference_rule(priority, rg_arn)]
            kwargs = {"Name": ACL_NAME, "Scope": SCOPE, "Id": found["Id"], "DefaultAction": acl["DefaultAction"], "Rules": new_rules, "VisibilityConfig": acl["VisibilityConfig"], "LockToken": detail["LockToken"]}
            for key in ("CustomResponseBodies", "CaptchaConfig", "ChallengeConfig", "TokenDomains", "AssociationConfig"):
                if key in acl:
                    kwargs[key] = acl[key]
            _retry(waf.update_web_acl, **kwargs)
        return found["ARN"]

    def _handle_distributions(self, cloudfront: Any, acl_arn: str | None, attach: bool) -> None:
        for page in cloudfront.get_paginator("list_distributions").paginate():
            for distribution in page.get("DistributionList", {}).get("Items", []):
                current = distribution.get("WebACLId", "")
                if current or not attach or not acl_arn:
                    continue
                if self.apply:
                    config = cloudfront.get_distribution_config(Id=distribution["Id"])
                    config["DistributionConfig"]["WebACLId"] = acl_arn
                    cloudfront.update_distribution(Id=distribution["Id"], IfMatch=config["ETag"], DistributionConfig=config["DistributionConfig"])
