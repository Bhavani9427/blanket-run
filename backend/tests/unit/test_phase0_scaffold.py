"""Initial Phase 0 scaffold, SAM template, and health handler tests."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from donations.handler import lambda_handler as donations_handler

TEMPLATE_PATH = Path(__file__).resolve().parents[2] / "template.yaml"


class _CfnYamlLoader(yaml.SafeLoader):
    pass


def _cfn_tag_constructor(loader: yaml.SafeLoader, tag_suffix: str, node: yaml.Node):
    if isinstance(node, yaml.ScalarNode):
        return {f"!{tag_suffix}": loader.construct_scalar(node)}
    if isinstance(node, yaml.SequenceNode):
        return {f"!{tag_suffix}": loader.construct_sequence(node)}
    return {f"!{tag_suffix}": loader.construct_mapping(node)}


_CfnYamlLoader.add_multi_constructor("!", _cfn_tag_constructor)


def test_health_endpoint_returns_ok() -> None:
    response = donations_handler({"routeKey": "GET /health"}, None)
    assert response["statusCode"] == 200
    body = json.loads(response["body"])
    assert body["status"] == "ok"
    assert body["region"] == "ap-southeast-2"


def test_sam_template_defines_six_dynamodb_tables_and_four_lambdas() -> None:
    template = yaml.load(TEMPLATE_PATH.read_text(encoding="utf-8"), Loader=_CfnYamlLoader)
    resources = template["Resources"]

    tables = [
        name
        for name, res in resources.items()
        if res.get("Type") == "AWS::DynamoDB::Table"
    ]
    assert len(tables) == 6
    assert set(tables) == {
        "DonationsTable",
        "CentreInventoryTable",
        "ShelterRequestsTable",
        "AllocationsTable",
        "IdempotencyKeysTable",
        "AuditEventsTable",
    }

    functions = [
        name
        for name, res in resources.items()
        if res.get("Type") == "AWS::Serverless::Function"
    ]
    assert {
        "DonationsFunction",
        "SheltersMatchingFunction",
        "AllocationsFunction",
        "MediaFunction",
        "PostConfirmationFunction",
    }.issubset(set(functions))


def test_audit_events_iam_policies_are_append_only() -> None:
    template = yaml.load(TEMPLATE_PATH.read_text(encoding="utf-8"), Loader=_CfnYamlLoader)
    resources = template["Resources"]
    for fn_name in (
        "DonationsFunction",
        "SheltersMatchingFunction",
        "AllocationsFunction",
        "MediaFunction",
    ):
        statements = resources[fn_name]["Properties"]["Policies"][0]["Statement"]
        for stmt in statements:
            res_str = json.dumps(stmt.get("Resource", ""))
            if "AuditEventsTable" in res_str:
                actions = set(stmt["Action"])
                assert actions == {"dynamodb:PutItem", "dynamodb:Query"}


def test_donations_function_has_condition_check_on_centre_inventory_without_wildcards() -> None:
    template = yaml.load(TEMPLATE_PATH.read_text(encoding="utf-8"), Loader=_CfnYamlLoader)
    statements = template["Resources"]["DonationsFunction"]["Properties"]["Policies"][0]["Statement"]

    condition_check_stmts = [
        stmt
        for stmt in statements
        if "dynamodb:ConditionCheckItem" in (stmt.get("Action") or [])
    ]
    assert len(condition_check_stmts) == 1
    stmt = condition_check_stmts[0]
    assert stmt["Effect"] == "Allow"
    assert stmt["Action"] == ["dynamodb:ConditionCheckItem"]
    resources = stmt["Resource"]
    assert resources == [{"!GetAtt": "CentreInventoryTable.Arn"}]
    assert "*" not in json.dumps(resources)


def test_allocations_function_has_condition_check_and_idempotency_update_without_wildcards() -> None:
    template = yaml.load(TEMPLATE_PATH.read_text(encoding="utf-8"), Loader=_CfnYamlLoader)
    statements = template["Resources"]["AllocationsFunction"]["Properties"]["Policies"][0]["Statement"]

    condition_check_stmts = [
        stmt
        for stmt in statements
        if "dynamodb:ConditionCheckItem" in (stmt.get("Action") or [])
    ]
    assert len(condition_check_stmts) == 1
    cc_stmt = condition_check_stmts[0]
    assert cc_stmt["Effect"] == "Allow"
    assert cc_stmt["Action"] == ["dynamodb:ConditionCheckItem"]
    assert cc_stmt["Resource"] == [{"!GetAtt": "CentreInventoryTable.Arn"}]
    assert "*" not in json.dumps(cc_stmt["Resource"])

    idem_stmts = [
        stmt
        for stmt in statements
        if "IdempotencyKeysTable" in json.dumps(stmt.get("Resource", ""))
    ]
    assert len(idem_stmts) == 1
    idem_stmt = idem_stmts[0]
    assert idem_stmt["Effect"] == "Allow"
    assert set(idem_stmt["Action"]) == {
        "dynamodb:GetItem",
        "dynamodb:PutItem",
        "dynamodb:UpdateItem",
    }
    assert idem_stmt["Resource"] == [{"!GetAtt": "IdempotencyKeysTable.Arn"}]
    assert "*" not in json.dumps(idem_stmt["Resource"])
