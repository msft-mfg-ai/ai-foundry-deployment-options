"""Configure native OTLP export after Application Insights creates its managed DCR."""

import json
import subprocess
import time
import uuid

from normalize import env_value


ROOT_API = "2026-09-01-preview"
CHILD_API = "2025-09-01-preview"
METRICS_PUBLISHER = "3913510d-42f4-4e42-8a64-420c390055eb"


def rest(method, resource_id, version, body=None, allow_missing=False):
    command = [
        "az", "rest", "--method", method, "--url",
        f"https://management.azure.com{resource_id}?api-version={version}", "--output", "json",
    ]
    if body is not None:
        command.extend(["--body", json.dumps(body)])
    result = subprocess.run(command, capture_output=True, text=True, timeout=120)
    if result.returncode:
        if allow_missing and any(
            code in result.stderr
            for code in ("(ResourceNotFound)", "(NotFound)", '"code":"ResourceNotFound"', '"code":"NotFound"')
        ):
            return None
        raise RuntimeError(f"ARM {method} failed for {resource_id}: {result.stderr.strip()}")
    return json.loads(result.stdout) if result.stdout.strip() else {}


def wait_for(description, read, ready, attempts=60, interval=10):
    for attempt in range(attempts):
        value = read()
        if value is not None and ready(value):
            return value
        if attempt + 1 < attempts:
            print(f"Waiting for {description} ({attempt + 1}/{attempts})", flush=True)
            time.sleep(interval)
    raise TimeoutError(f"{description} did not become ready after {attempts} checks")


def exporter_properties(properties, app_insights_id):
    metrics = properties.get("MetricsIngestionEndpoint") or properties.get("OTLPMetricsEndpoint")
    logs = properties.get("LogsIngestionEndpoint") or properties.get("OTLPLogsEndpoint")
    traces = properties.get("TracesIngestionEndpoint") or properties.get("OTLPTracesEndpoint")
    dcr = properties.get("DefaultDataCollectionRuleResourceId") or properties.get("DataCollectionRuleResourceId")
    if not metrics or not logs or not dcr:
        return None
    otlp = {
        "metricsEndpoint": metrics, "logsEndpoint": logs,
        "credentials": {"managedIdentity": {"resource": "https://monitor.azure.com"}},
    }
    if traces:
        otlp["tracesEndpoint"] = traces
    return dcr, {
        "kind": "OpenTelemetry", "payloadCapture": False,
        "applicationInsights": {"resourceId": app_insights_id},
        "openTelemetry": otlp,
    }


def main():
    gateway_id = env_value("AZURE_AI_GATEWAY_RESOURCE_ID")
    insights_id = env_value("APPLICATION_INSIGHTS_RESOURCE_ID")
    workspace_id = env_value("LOG_ANALYTICS_WORKSPACE_RESOURCE_ID")
    gateway = wait_for(
        "native gateway",
        lambda: rest("get", gateway_id, ROOT_API),
        lambda value: value["properties"].get("provisioningState") == "Succeeded",
    )
    wait_for(
        "default workspace",
        lambda: rest("get", f"{gateway_id}/workspaces/default", CHILD_API, allow_missing=True),
        lambda value: value.get("properties", {}).get("provisioningState", "Succeeded") == "Succeeded",
    )
    insights = wait_for(
        "Application Insights managed DCR and OTLP endpoints",
        lambda: rest("get", insights_id, "2020-02-02"),
        lambda value: exporter_properties(value["properties"], insights_id) is not None,
    )
    if insights["properties"]["WorkspaceResourceId"].lower() != workspace_id.lower():
        raise ValueError("Application Insights uses an unexpected Log Analytics workspace")
    dcr, exporter = exporter_properties(insights["properties"], insights_id)
    principal_id = gateway["identity"]["principalId"]
    role_name = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{dcr.lower()}|{principal_id}|{METRICS_PUBLISHER}"))
    subscription = gateway_id.split("/")[2]
    rest("put", f"{dcr}/providers/Microsoft.Authorization/roleAssignments/{role_name}", "2022-04-01", {
        "properties": {
            "principalId": principal_id, "principalType": "ServicePrincipal",
            "roleDefinitionId": f"/subscriptions/{subscription}/providers/Microsoft.Authorization/roleDefinitions/{METRICS_PUBLISHER}",
        }
    })
    exporter_id = f"{gateway_id}/workspaces/default/telemetryExporters/applicationInsights"
    existing = rest("get", exporter_id, CHILD_API, allow_missing=True)
    if existing is not None and existing["properties"]["kind"] != "OpenTelemetry":
        raise ValueError("Existing exporter has a different immutable kind; migrate it explicitly before reprovisioning")
    current = existing["properties"] if existing is not None else {}
    unchanged = all(
        current.get(key) == value for key, value in exporter.items() if key != "openTelemetry"
    ) and all(
        current.get("openTelemetry", {}).get(key) == value for key, value in exporter["openTelemetry"].items()
    )
    if not unchanged:
        rest("put", exporter_id, CHILD_API, {"properties": exporter})
    wait_for(
        "native OpenTelemetry exporter",
        lambda: rest("get", exporter_id, CHILD_API),
        lambda value: value["properties"].get("openTelemetry", {}).get("metricsEndpoint")
        == exporter["openTelemetry"]["metricsEndpoint"],
        attempts=30, interval=4,
    )
    print("Native OpenTelemetry exporter configured; payload capture is disabled.")


if __name__ == "__main__":
    main()
