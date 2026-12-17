from copy import deepcopy
import json
import subprocess

import pytest

import normalize as normalizer
from normalize import normalize, validate_headers, validate_provider_keys


RID = "/subscriptions/test/resourceGroups/models/providers/Microsoft.CognitiveServices/accounts/primary"


def account(rid=RID, **deployment):
    return {
        "resourceId": rid, "endpoint": "https://primary.services.ai.azure.com/",
        "deployments": [{
            "modelName": "chat", "modelCatalogName": "gpt-4.1-mini",
            "modelFormat": "OpenAI", "modelVersion": "2025-04-14",
            "skuName": "GlobalStandard", "skuCapacity": 20, **deployment,
        }],
    }


def test_aliases_group_matching_deployments_with_stable_identifiers():
    first, second = account(), account(RID + "-secondary")
    config = normalize([first, second])
    assert len(config["aliases"]) == 1
    assert len(config["aliases"][0]["targets"]) == 2
    assert config["aliases"][0]["targets"][0]["priority"] == 0
    assert len({p["name"] for p in config["providers"]}) == 2
    assert normalize([second, first])["providers"][1] == config["providers"][0]
    assert config["providers"][0]["models"][0]["tokenLimit"] == 20000


def test_explicit_native_routing_and_ptu_token_override():
    config = normalize([account(skuName="ProvisionedManaged")], {
        RID + "/deployments/chat": {"priority": 2, "weight": 25, "tokenLimit": 60000, "monthlyCostLimit": 30}
    })
    assert config["aliases"][0]["targets"][0]["weight"] == 25
    assert config["aliases"][0]["targets"][0]["priority"] == 2
    assert config["providers"][0]["models"][0]["tokenLimit"] == 60000


def test_claude_uses_native_messages_and_compatible_pool():
    first = account(modelName="claude-haiku-5-5", modelCatalogName="claude-haiku-5-5", modelFormat="Anthropic")
    second = deepcopy(first)
    second["resourceId"] = RID + "-secondary"
    overrides = {
        source["resourceId"] + "/deployments/claude-haiku-5-5": {"tokenLimit": 10000}
        for source in (first, second)
    }
    first["deployments"].append(account()["deployments"][0])
    config = normalize([first, second], overrides)
    alias = next(entry for entry in config["aliases"] if entry["format"] == "Anthropic")
    assert len(alias["targets"]) == 2
    assert config["providers"][0]["models"][0]["supportedEndpoints"] == ["/anthropic/v1/messages"]
    assert config["providers"][0]["models"][1]["supportedEndpoints"] == ["/openai/v1/chat/completions"]


def test_claude_requires_explicit_token_limit():
    with pytest.raises(ValueError, match="explicit tokenLimit"):
        normalize([account(modelCatalogName="claude-haiku-5-5", modelFormat="Anthropic")])


def test_external_foundry_api_key_configuration_keeps_credentials_separate():
    source = {
        **account(modelCatalogName="claude-haiku-4-5", modelFormat="Anthropic"),
        "authType": "apiKey", "apiKeyHeader": "x-api-key", "privateEndpoint": False,
    }
    config = normalize([source], {RID + "/deployments/chat": {"tokenLimit": 10000}})
    provider = config["providers"][0]
    assert provider["authType"] == "apiKey"
    assert provider["apiKeyHeader"] == "x-api-key"
    assert provider["privateEndpoint"] is False
    validate_provider_keys(config["providers"], {RID: "private-test-token"})
    assert "private-test-token" not in json.dumps(config)
    with pytest.raises(ValueError, match="exactly"):
        validate_provider_keys(config["providers"], {})
    with pytest.raises(ValueError, match="single-line"):
        validate_provider_keys(config["providers"], {RID: "private-test-token\n"})
    with pytest.raises(ValueError, match="exactly"):
        validate_provider_keys(normalize([account()])["providers"], {RID: "private-test-token"})


@pytest.mark.parametrize("fields", [
    {"authType": "bearer"}, {"privateEndpoint": "false"},
    {"apiKeyHeader": "x-api-key\r\nInjected"},
    {"apiKey": "private-test-token"},
])
def test_invalid_external_foundry_authentication_is_rejected(fields):
    with pytest.raises(ValueError) as error:
        normalize([{**account(), **fields}])
    assert "private-test-token" not in str(error.value)


@pytest.mark.parametrize("field,value,message", [
    ("modelCatalogName", "text-embedding-3-small", "not a supported"),
    ("modelFormat", "Anthropic", "not a supported"),
    ("modelCatalogName", "gpt-image-1", "not a supported"),
    ("skuCapacity", None, "explicit tokenLimit"),
    ("skuName", "ProvisionedManaged", "explicit tokenLimit"),
    ("modelCatalogName", "o3", "explicit tokenLimit"),
])
def test_unknown_capabilities_or_capacity_require_explicit_configuration(field, value, message):
    with pytest.raises(ValueError, match=message):
        normalize([account(**{field: value})])


def test_exclusion_is_explicit_and_unknown_overrides_fail():
    source = account()
    source["deployments"].append({**source["deployments"][0], "modelName": "image", "modelCatalogName": "gpt-image-1"})
    assert len(normalize([source], {RID + "/deployments/image": {"enabled": False}})["aliases"]) == 1
    with pytest.raises(ValueError, match="unknown deployment"):
        normalize([account()], {"unknown": {}})


def test_incompatible_alias_backends_and_duplicates_fail():
    with pytest.raises(ValueError, match="incompatible"):
        normalize([account(), account(RID + "-second", modelCatalogName="gpt-4.1")])
    with pytest.raises(ValueError, match="Duplicate backing"):
        normalize([account(), deepcopy(account())])
    with pytest.raises(ValueError, match="not chained APIM"):
        normalize([{**account(), "isApim": True}])


@pytest.mark.parametrize("override", [
    {"priority": 101}, {"weight": 0}, {"tokenLimit": True}, {"monthlyCostLimit": 0}, {"enabled": "false"}
])
def test_invalid_override_values_fail(override):
    with pytest.raises(ValueError):
        normalize([account()], {RID + "/deployments/chat": override})


def test_private_mcp_hosting_resources_are_deduplicated():
    private = {
        "resourceId": "/subscriptions/test/resourceGroups/tools/providers/Microsoft.App/managedEnvironments/shared",
        "groupId": "managedEnvironments", "dnsZoneName": "privatelink.eastus2.azurecontainerapps.io",
    }
    config = normalize([account()], tools=[
        {"name": name, "url": f"https://{name}.example/mcp", "privateLink": private}
        for name in ("weather", "calculator")
    ])
    assert len(config["privateBackends"]) == 1
    assert len(config["servers"]) == 2


@pytest.mark.parametrize("tool", [
    {"name": "weather", "url": "https://user:private-test-token@example.com/mcp"},
    {"name": "weather", "url": "https://example.com/mcp?token=private-test-token"},
    {"name": "weather", "url": "https://example.com/mcp", "headers": {"Authorization": "private-test-token"}},
    {"name": "weather", "url": "https://example.com/mcp", "authType": "managedIdentity"},
])
def test_mcp_credentials_cannot_leak_into_public_config(tool):
    with pytest.raises(ValueError) as error:
        normalize([account()], tools=[tool])
    assert "private-test-token" not in str(error.value)


def test_empty_models_and_duplicate_tools_fail():
    with pytest.raises(ValueError, match="at least one"):
        normalize([])
    with pytest.raises(ValueError, match="No usable"):
        normalize([account()], {RID + "/deployments/chat": {"enabled": False}})
    tool = {"name": "weather", "url": "https://example.com/mcp"}
    with pytest.raises(ValueError, match="unique"):
        normalize([account()], tools=[tool, tool])


def test_alias_names_differing_only_in_case_are_rejected():
    with pytest.raises(ValueError, match="only by case"):
        normalize([account(), account(RID + "-second", modelName="Chat")])


def test_header_credentials_are_validated_separately_and_not_in_catalog():
    config = normalize([account()], tools=[{
        "name": "weather", "url": "https://example.com/mcp", "authType": "header",
    }])
    validate_headers(config["servers"], {"weather": {"Authorization": ["Bearer private-test-token"]}})
    assert "private-test-token" not in str(config)
    with pytest.raises(ValueError, match="exactly"):
        validate_headers(config["servers"], {})
    with pytest.raises(ValueError, match="single-line"):
        validate_headers(config["servers"], {"weather": {"Authorization": ["private-test-token\n"]}})
    with pytest.raises(ValueError, match="exactly"):
        validate_headers([], {"weather": {"Authorization": ["private-test-token"]}})


def test_hook_uses_refreshed_discovery_not_inherited_environment(monkeypatch):
    monkeypatch.setenv("FOUNDRY_INSTANCES_JSON", json.dumps([account()]))
    monkeypatch.setenv("MODEL_OVERRIDES_JSON", "{}")
    monkeypatch.setenv("MCP_SERVERS_JSON", "[]")
    monkeypatch.setenv("MCP_BACKEND_HEADERS_JSON", "{}")
    monkeypatch.setenv("EXTERNAL_FOUNDRY_INSTANCES_JSON", "[]")
    monkeypatch.setenv("NATIVE_GATEWAY_BACKEND_KEYS_JSON", "{}")
    saved = []

    def run(command, **kwargs):
        if command[:3] == ["azd", "env", "get-value"]:
            return subprocess.CompletedProcess(command, 0, json.dumps([account(), account(RID + "-second")]), "")
        saved.append(json.loads(command[4]))
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(normalizer.subprocess, "run", run)
    normalizer.main()
    assert len(saved[0]["providers"]) == 2
    assert len(saved[0]["aliases"][0]["targets"]) == 2


def test_hook_combines_external_inventory_without_persisting_backend_key(monkeypatch):
    source_id = RID + "-external"
    source = {
        **account(source_id, modelName="claude", modelCatalogName="claude-haiku-4-5", modelFormat="Anthropic"),
        "authType": "apiKey", "apiKeyHeader": "x-api-key", "privateEndpoint": False,
    }
    monkeypatch.setenv("EXTERNAL_FOUNDRY_INSTANCES_JSON", json.dumps([source]))
    monkeypatch.setenv("MODEL_OVERRIDES_JSON", json.dumps({source_id + "/deployments/claude": {"tokenLimit": 10000}}))
    monkeypatch.setenv("NATIVE_GATEWAY_BACKEND_KEYS_JSON", json.dumps({source_id: "private-test-token"}))
    monkeypatch.setenv("MCP_SERVERS_JSON", "[]")
    monkeypatch.setenv("MCP_BACKEND_HEADERS_JSON", "{}")
    saved = []

    def run(command, **kwargs):
        if command[:3] == ["azd", "env", "get-value"]:
            return subprocess.CompletedProcess(command, 0, json.dumps([account()]), "")
        saved.append(json.loads(command[4]))
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(normalizer.subprocess, "run", run)
    normalizer.main()
    assert len(saved[0]["providers"]) == 2
    assert saved[0]["providers"][1]["privateEndpoint"] is False
    assert "private-test-token" not in json.dumps(saved)
