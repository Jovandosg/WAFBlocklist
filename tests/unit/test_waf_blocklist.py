import pytest

from backend.app.integrations.aws.waf_blocklist import (
    asn_rule,
    domain_set_rule,
    normalize_ips,
    pack_regexes,
    parse_asns,
    parse_domains,
    plan_domain_sets,
    reference_rule,
)


def test_normalize_ips_converts_hosts_and_separates_versions():
    result = normalize_ips(["192.0.2.10", "2001:db8::1", "192.0.2.0/24"])
    assert result == {"4": {"192.0.2.0/24", "192.0.2.10/32"}, "6": {"2001:db8::1/128"}}


def test_parse_asns_accepts_prefix_and_deduplicates():
    assert parse_asns(["AS21859", "21859", "AS9009"]) == {21859, 9009}


@pytest.mark.parametrize("value", ["AS0", "4294967296", "not-asn"])
def test_parse_asns_rejects_invalid_values(value):
    with pytest.raises(ValueError):
        parse_asns([value])


def test_parse_domains_accepts_onion_and_strips_url_wildcard():
    assert parse_domains(["HTTPS://Example.ONION/path", "*.Example.com:443"]) == {"example.onion", "example.com"}


def test_pack_regexes_escapes_dots_and_respects_character_limit():
    result = pack_regexes({"a.example.com", "b.example.com"})
    assert result == [r"a\.example\.com|b\.example\.com"]
    assert all(len(regex) <= 200 for regex in result)


def test_domain_sets_keep_existing_domains_stable_and_fill_first_fit():
    result = plan_domain_sets({1: {"existing.example.com"}}, {"new.example.com"}, set())
    assert result[1] == {"existing.example.com", "new.example.com"}


def test_domain_sets_reject_more_than_eight_sets():
    current = {
        index: {
            f"{'a' * 55}{index}{suffix}.{'b' * 55}.{'c' * 55}.com"
            for suffix in range(10)
        }
        for index in range(1, 9)
    }
    new_domain = f"{'d' * 57}.{'e' * 55}.{'f' * 55}.com"
    with pytest.raises(ValueError, match="8"):
        plan_domain_sets(current, {new_domain}, set())


def test_waf_rules_use_expected_statements():
    asn = asn_rule(0, {21859})
    domain = domain_set_rule(1, 2, "arn:aws:wafv2:us-east-1:123:regional/regexpatternset/x")
    reference = reference_rule(2, "arn:aws:wafv2:us-east-1:123:global/rulegroup/x")
    assert asn["Statement"]["AsnMatchStatement"]["AsnList"] == [21859]
    assert len(domain["Statement"]["OrStatement"]["Statements"]) == 3
    assert reference["Statement"]["RuleGroupReferenceStatement"]["ARN"].endswith("/x")
