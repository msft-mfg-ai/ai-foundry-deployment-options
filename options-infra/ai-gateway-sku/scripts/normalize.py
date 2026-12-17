"""Validate discovery inputs and build the native gateway's non-secret catalog."""

import hashlib
import json
import os
import re
import subprocess
from urllib.parse import urlsplit


ACCOUNT_ID = re.compile(
    r"^/subscriptions/[^/]+/resourceGroups/[^/]+/providers/"
    r"Microsoft\.CognitiveServices/accounts/[^/]+$", re.IGNORECASE
)
ARM_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$")
ALIAS_NAME = re.compile(r"^[a-zA-Z0-9_.-]+$")
CHAT = "/openai/v1/chat/completions"
MESSAGES = "/anthropic/v1/messages"


def identifier(prefix, value):
    digest = hashlib.sha256(value.lower().encode()).hexdigest()[:16]
    return f"{prefix}-{digest}"


def https_url(value):
    url = urlsplit(value)
    if url.scheme != "https" or not url.hostname or url.username or url.password or url.query or url.fragment:
        raise ValueError("Endpoints must be HTTPS URLs without embedded credentials, query, or fragment")
    return value.rstrip("/")


def integer(value, name, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"{name} must be an integer from {minimum} to {maximum}")
    return value


def normalize(instances, overrides=None, tools=None):
    overrides = {} if overrides is None else overrides
    tools = [] if tools is None else tools
    if not isinstance(instances, list) or not instances:
        raise ValueError("Select at least one backing Foundry account with model deployments")
    if not isinstance(overrides, dict) or not isinstance(tools, list):
        raise ValueError("MODEL_OVERRIDES_JSON must be an object and MCP_SERVERS_JSON an array")
    providers, models, groups, used_overrides = [], [], {}, set()
    alias_names = {}
    accounts = set()
    for instance in instances:
        rid = instance["resourceId"].rstrip("/")
        if instance.get("isApim") or not ACCOUNT_ID.fullmatch(rid):
            raise ValueError("Native Foundry providers require account resource IDs, not chained APIM inputs")
        if rid.lower() in accounts:
            raise ValueError(f"Duplicate backing account: {rid}")
        accounts.add(rid.lower())
        auth_type = instance.get("authType", "managedIdentity")
        if auth_type not in ("managedIdentity", "apiKey"):
            raise ValueError("Foundry provider authType must be managedIdentity or apiKey")
        private_endpoint = instance.get("privateEndpoint", True)
        if type(private_endpoint) is not bool:
            raise ValueError("Foundry provider privateEndpoint must be a boolean")
        api_key_header = instance.get("apiKeyHeader", "api-key")
        if not isinstance(api_key_header, str) or not re.fullmatch(r"[A-Za-z0-9-]+", api_key_header):
            raise ValueError("Foundry provider apiKeyHeader must be an HTTP header name")
        if any(field in instance for field in ("apiKey", "credentials", "key")):
            raise ValueError("Backend keys belong only in the secure NATIVE_GATEWAY_BACKEND_KEYS_JSON parameter")
        provider = identifier("foundry", rid)
        provider_models = []
        seen = set()
        for deployment in instance["deployments"]:
            name = deployment["modelName"]
            if not isinstance(name, str) or not ALIAS_NAME.fullmatch(name):
                raise ValueError("Deployment names must contain only letters, digits, dot, underscore, or hyphen")
            model_id = f"{rid}/deployments/{name}"
            if name.lower() in seen:
                raise ValueError(f"Duplicate deployment: {model_id}")
            seen.add(name.lower())
            override = overrides.get(model_id, {})
            if model_id in overrides:
                used_overrides.add(model_id)
            if not isinstance(override, dict) or set(override) - {
                "enabled", "priority", "weight", "tokenLimit", "monthlyCostLimit"
            }:
                raise ValueError(f"Unknown model override fields for {model_id}")
            if type(override.get("enabled", True)) is not bool:
                raise ValueError(f"enabled must be a boolean for {model_id}")
            if not override.get("enabled", True):
                continue
            if name.lower() in alias_names and alias_names[name.lower()] != name:
                raise ValueError("Alias names cannot differ only by case across accounts")
            alias_names[name.lower()] = name
            catalog = deployment.get("modelCatalogName") or name
            model_format = deployment.get("modelFormat")
            openai_chat = (
                model_format == "OpenAI"
                and catalog.startswith(("gpt-", "o1", "o3", "o4"))
                and not any(word in catalog.lower() for word in ("image", "realtime", "audio", "transcribe", "tts"))
            )
            anthropic_messages = model_format == "Anthropic" and catalog.startswith("claude-")
            if not (openai_chat or anthropic_messages):
                raise ValueError(
                    f"{model_id} is not a supported OpenAI text chat or Anthropic Claude model; "
                    "exclude it with enabled=false in MODEL_OVERRIDES_JSON"
                )
            token_limit = override.get("tokenLimit")
            if token_limit is None:
                capacity = deployment.get("skuCapacity")
                if (
                    not catalog.startswith(("gpt-4", "gpt-35", "gpt-5", "gpt-6"))
                    or deployment.get("skuName") not in ("Standard", "GlobalStandard", "DataZoneStandard")
                    or type(capacity) is not int or capacity <= 0
                ):
                    raise ValueError(f"Set an explicit tokenLimit override for {model_id}; capacity conversion is unknown")
                token_limit = capacity * 1000
            entry = {
                "name": identifier("model", model_id),
                "resourceId": model_id,
                "deploymentName": name,
                "catalogName": catalog,
                "version": deployment.get("modelVersion") or "",
                "tokenLimit": integer(token_limit, "tokenLimit", 1, 2147483647),
                "monthlyCostLimit": integer(override.get("monthlyCostLimit", 10), "monthlyCostLimit", 1, 2147483647),
                "supportedEndpoints": [MESSAGES if anthropic_messages else CHAT],
            }
            provider_models.append(entry)
            models.append(entry)
            group = groups.setdefault(name, {"format": model_format, "catalogName": catalog, "targets": []})
            if group["catalogName"] != catalog or group["format"] != model_format:
                raise ValueError(f"Alias {name} has incompatible catalog models; use separate deployment names")
            group["targets"].append({
                "providerName": provider,
                "modelName": entry["name"],
                "priority": integer(override.get("priority", 0), "priority", 0, 100),
                "weight": integer(override.get("weight", 100), "weight", 1, 100),
            })
        if provider_models:
            providers.append({
                "name": provider, "resourceId": rid,
                "endpoint": https_url(instance["endpoint"]) + "/",
                "authType": auth_type, "apiKeyHeader": api_key_header,
                "privateEndpoint": private_endpoint,
                "models": provider_models,
            })
    if set(overrides) != used_overrides:
        raise ValueError("MODEL_OVERRIDES_JSON contains unknown deployment resource IDs")
    if not models:
        raise ValueError("No usable model deployments remain")
    aliases = []
    for name, group in sorted(groups.items()):
        if len(group["targets"]) > 30:
            raise ValueError(f"Alias {name} exceeds the native limit of 30 backends")
        aliases.append({
            "name": name, "catalogName": group["catalogName"], "format": group["format"], "targets": group["targets"],
        })
    servers, private_backends, server_names = [], {}, set()
    for tool in tools:
        if not isinstance(tool, dict) or set(tool) - {
            "name", "url", "namespace", "authType", "audience", "privateLink"
        }:
            raise ValueError("Unknown MCP fields; backend secrets belong in MCP_BACKEND_HEADERS_JSON")
        name = tool["name"]
        namespace = tool.get("namespace", name)
        if not ARM_NAME.fullmatch(name) or not ARM_NAME.fullmatch(namespace) or name in server_names:
            raise ValueError("MCP names/namespaces must be unique ARM-safe lowercase names (3-63 characters)")
        server_names.add(name)
        auth = tool.get("authType", "none")
        if auth not in ("none", "header", "managedIdentity"):
            raise ValueError(f"Unsupported MCP authType for {name}")
        audience = tool.get("audience", "")
        if (auth == "managedIdentity") != bool(audience):
            raise ValueError(f"Only managedIdentity authentication requires an audience for {name}")
        servers.append({
            "name": name, "namespace": namespace, "url": https_url(tool["url"]),
            "authType": auth, "audience": audience,
        })
        if "privateLink" in tool:
            link = tool["privateLink"]
            if set(link) != {"resourceId", "groupId", "dnsZoneName"}:
                raise ValueError("privateLink requires resourceId, groupId, and dnsZoneName")
            if not re.fullmatch(r"/subscriptions/[^/]+/resourceGroups/[^/]+/providers/[^/]+/[^/]+/[^/]+", link["resourceId"], re.I):
                raise ValueError(f"Invalid MCP hosting resource ID for {name}")
            if not re.fullmatch(r"[a-zA-Z0-9-]+", link["groupId"]) or not re.fullmatch(r"privatelink\.[a-z0-9.-]+", link["dnsZoneName"]):
                raise ValueError(f"Invalid MCP private-link group or DNS zone for {name}")
            key = link["resourceId"].lower()
            if key in private_backends and private_backends[key] != link:
                raise ValueError("Conflicting private-link configuration for a shared MCP hosting resource")
            private_backends[key] = link
    return {
        "providers": providers, "aliases": aliases, "servers": servers,
        "privateBackends": list(private_backends.values()),
    }


def validate_headers(servers, headers):
    required = {server["name"] for server in servers if server["authType"] == "header"}
    if not isinstance(headers, dict) or set(headers) != required:
        raise ValueError("MCP_BACKEND_HEADERS_JSON must contain exactly the servers configured for header authentication")
    for values in headers.values():
        if not isinstance(values, dict) or not values:
            raise ValueError("Each MCP header configuration must be a non-empty object")
        for name, entries in values.items():
            if not re.fullmatch(r"[A-Za-z0-9-]+", name):
                raise ValueError("Invalid MCP authentication header name")
            if not isinstance(entries, list) or not entries or any(
                not isinstance(entry, str) or not entry or "\r" in entry or "\n" in entry for entry in entries
            ):
                raise ValueError("MCP authentication headers require non-empty arrays of single-line strings")


def validate_provider_keys(providers, keys):
    required = {provider["resourceId"] for provider in providers if provider["authType"] == "apiKey"}
    if not isinstance(keys, dict) or set(keys) != required:
        raise ValueError("NATIVE_GATEWAY_BACKEND_KEYS_JSON must contain exactly the API-key-authenticated Foundry accounts")
    if any(not isinstance(value, str) or not value or "\r" in value or "\n" in value for value in keys.values()):
        raise ValueError("Backend API keys must be non-empty single-line strings")


def env_value(name, default=None):
    if name in os.environ:
        return os.environ[name]
    return azd_value(name, default)


def azd_value(name, default=None):
    result = subprocess.run(["azd", "env", "get-value", name], capture_output=True, text=True)
    if result.returncode == 0:
        return result.stdout.strip()
    if default is not None and "not found" in result.stdout.lower():
        return default
    raise RuntimeError(f"Cannot read azd value {name}: {result.stderr.strip() or result.stdout.strip()}")


def main():
    external = json.loads(env_value("EXTERNAL_FOUNDRY_INSTANCES_JSON", "[]"))
    if not isinstance(external, list):
        raise ValueError("EXTERNAL_FOUNDRY_INSTANCES_JSON must be an array of explicit Foundry inventories")
    config = normalize(
        # Discovery updates azd storage, not the environment inherited by this hook.
        json.loads(azd_value("FOUNDRY_INSTANCES_JSON")) + external,
        json.loads(env_value("MODEL_OVERRIDES_JSON", "{}")),
        json.loads(env_value("MCP_SERVERS_JSON", "[]")),
    )
    validate_headers(config["servers"], json.loads(env_value("MCP_BACKEND_HEADERS_JSON", "{}")))
    validate_provider_keys(config["providers"], json.loads(env_value("NATIVE_GATEWAY_BACKEND_KEYS_JSON", "{}")))
    subprocess.run(["azd", "env", "set", "NATIVE_GATEWAY_CONFIG_JSON", json.dumps(config, separators=(",", ":"))], check=True)
    print(f"Validated {len(config['aliases'])} aliases and {len(config['servers'])} MCP servers")


if __name__ == "__main__":
    main()
