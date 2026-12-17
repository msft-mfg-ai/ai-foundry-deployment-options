import importlib.util
from copy import deepcopy
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "monitoring", Path(__file__).resolve().parents[1] / "scripts/configure-monitoring.py"
)
monitoring = importlib.util.module_from_spec(spec)
spec.loader.exec_module(monitoring)


@pytest.mark.parametrize("endpoint_keys", [
    ("MetricsIngestionEndpoint", "LogsIngestionEndpoint", "DefaultDataCollectionRuleResourceId"),
    ("OTLPMetricsEndpoint", "OTLPLogsEndpoint", "DataCollectionRuleResourceId"),
])
def test_exporter_waits_for_managed_endpoints_and_does_not_capture_payloads(endpoint_keys):
    assert monitoring.exporter_properties({}, "/insights") is None
    dcr, properties = monitoring.exporter_properties({
        endpoint_keys[0]: "https://metrics", endpoint_keys[1]: "https://logs",
        endpoint_keys[2]: "/dcr",
    }, "/insights")
    assert dcr == "/dcr"
    assert properties["payloadCapture"] is False
    assert "tracesEndpoint" not in properties["openTelemetry"]


def test_readiness_exhaustion_is_an_explicit_failure():
    with pytest.raises(TimeoutError):
        monitoring.wait_for("test", lambda: None, lambda value: True, attempts=1, interval=0)


def test_permission_failures_are_not_treated_as_missing(monkeypatch):
    import subprocess
    monkeypatch.setattr(monitoring.subprocess, "run", lambda *args, **kwargs: subprocess.CompletedProcess(
        args, 1, "", "ERROR: (AuthorizationFailed) access denied"
    ))
    with pytest.raises(RuntimeError, match="AuthorizationFailed"):
        monitoring.rest("get", "/exporter", "version", allow_missing=True)


@pytest.mark.parametrize("changed", [False, True])
def test_existing_exporter_is_updated_only_when_configuration_changes(monkeypatch, changed):
    gateway_id = "/subscriptions/test/resourceGroups/test/providers/Microsoft.ApiManagement/aigateways/test"
    settings = {
        "AZURE_AI_GATEWAY_RESOURCE_ID": gateway_id,
        "APPLICATION_INSIGHTS_RESOURCE_ID": "/insights",
        "LOG_ANALYTICS_WORKSPACE_RESOURCE_ID": "/workspace",
    }
    insights = {
        "WorkspaceResourceId": "/workspace", "MetricsIngestionEndpoint": "https://metrics",
        "LogsIngestionEndpoint": "https://logs", "DataCollectionRuleResourceId": "/dcr",
    }
    _, desired = monitoring.exporter_properties(insights, "/insights")
    stored = deepcopy(desired)
    stored["openTelemetry"]["managedIdentity"] = {"resource": "https://monitor.azure.com"}
    if changed:
        stored["openTelemetry"]["logsEndpoint"] = "https://old-logs"
    writes = []

    def rest(method, resource_id, version, body=None, **kwargs):
        if method == "put":
            writes.append(resource_id)
            if "/telemetryExporters/" in resource_id:
                stored.update(body["properties"])
            return {}
        if resource_id == gateway_id:
            return {"properties": {"provisioningState": "Succeeded"}, "identity": {"principalId": "principal"}}
        if resource_id == "/insights":
            return {"properties": insights}
        if "/telemetryExporters/" in resource_id:
            return {"properties": stored}
        return {"properties": {"provisioningState": "Succeeded"}}

    monkeypatch.setattr(monitoring, "env_value", settings.__getitem__)
    monkeypatch.setattr(monitoring, "rest", rest)
    monitoring.main()
    assert any("/telemetryExporters/" in resource_id for resource_id in writes) == changed
