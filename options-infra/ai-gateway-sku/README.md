# Native Azure AI Gateway with Foundry Standard

This option deploys the native `Microsoft.ApiManagement/aigateways` resource,
not a classic API Management service. It retains `ai-gateway-pe`'s Foundry
Standard projects, capability hosts, private dependencies, and upstream private
endpoints, but uses native model providers, aliases, and MCP tool servers.

## Architecture

```text
Foundry prompt agent -- project managed identity --> public native gateway
    / native-gateway-models/<alias>                  |
                                                    +--> model private endpoint --> existing Foundry
Foundry MCP connection -- project managed identity ->|
                                                    +--> existing MCP server (optional private endpoint)

VNet: Foundry agent subnet | exclusive native-gateway subnet | private endpoints
Private dependencies: Storage, Cosmos DB, AI Search, Key Vault
Telemetry: native OTLP exporter --> Application Insights / Log Analytics
```

**Ingress is public and authenticated.** This is not an inbound Private Link
replacement for `ai-gateway-pe`. The native gateway has its own outbound subnet
delegated to `Microsoft.App/environments`; the Foundry agent subnet is separate.
Choose the subnet carefully: the current gateway contract does not allow
changing VNet/subnet after creation. The Foundry account retains the baseline's
public endpoint setting.

The option supports **OpenAI text Chat Completions** and **Anthropic Claude
Messages** models. Protocols use separate native endpoints; the gateway does not
translate OpenAI payloads into Anthropic requests. Embeddings, images,
audio/realtime, arbitrary external providers,
classic OpenAPI publishing, and automatic OpenAPI-to-MCP conversion are not
configured. Unsupported discovered deployments must be explicitly excluded.
Matching deployment names with different underlying catalog models are rejected.

## Prerequisites

- Azure CLI, azd, Python 3.13+, and `uv` for tests.
- Native AI Gateway access in the subscription. This option conservatively
  permits `eastus2` and `swedencentral`, matching the quickstart's documented
  availability; provider metadata may list more regions.
- Existing Foundry model deployments and permission to create private endpoints
  and assign the gateway identity **Foundry User** on each backing account,
  including across subscriptions. Explicit API-key providers can instead use
  their existing reachable endpoint without source-side RBAC/private-endpoint changes.
- Permission to create Foundry dependencies, subscription policy definitions,
  project connections, and **AI Gateway User** role assignments.
- `Microsoft.Monitor` registered and permission to assign **Monitoring Metrics
  Publisher** at Application Insights' managed DCR scope.
- For private MCP backends, permission to create/approve their private endpoints.
  Cross-subscription endpoints can require manual approval.

The native resource uses `2026-09-01-preview`; native workspace children use the
quickstart's live `2025-09-01-preview` contract. The gateway requests `Standard`:
the live service rejects the quickstart's older `Premium` value with
`InvalidSkuName`.
Hostnames are read from `properties.frontend.defaultHostname`, never constructed.

## Provision with azd

```bash
cd options-infra/ai-gateway-sku
AZD_DISABLE_AGENT_DETECT=1 azd env new <environment> --location eastus2
AZD_DISABLE_AGENT_DETECT=1 azd env set EXISTING_FOUNDRY_RESOURCE_IDS \
  "/subscriptions/<subscription>/resourceGroups/<rg>/providers/Microsoft.CognitiveServices/accounts/<models>"
AZD_DISABLE_AGENT_DETECT=1 azd provision
```

`azd up` also works; this option has no application service to package.
`PROJECTS_COUNT` defaults to `1`. POSIX provisioning can use the shared
interactive account selector; Windows operators set existing account IDs
before provisioning.

All new resources default to the selected region. If AI Search has no capacity
there, explicitly set `AI_SEARCH_LOCATION` to another supported Search region
before provisioning. Only Search moves; its private endpoint remains in the
deployment VNet. This can introduce cross-region latency and data-residency
considerations. Changing this value does not relocate an existing Search service.

Shared discovery produces `FOUNDRY_INSTANCES_JSON`. The option's standard-library
Python normalizer validates it and saves non-secret `NATIVE_GATEWAY_CONFIG_JSON`
into the current azd environment. Don't hand-edit that generated catalog.
No new models are deployed by default.

### Existing models in another tenant

The gateway can call a real Foundry provider in another tenant using its
account API key. The gateway's managed identity does not directly authenticate
across tenants. The caller-to-gateway Entra/RBAC configuration stays unchanged.

Shared discovery uses the current Azure CLI context. For a source account that
isn't available in that context, set a non-secret
`EXTERNAL_FOUNDRY_INSTANCES_JSON` inventory:

```json
[
  {
    "resourceId": "/subscriptions/<source-sub>/resourceGroups/<rg>/providers/Microsoft.CognitiveServices/accounts/<source>",
    "endpoint": "https://<source>.services.ai.azure.com/",
    "authType": "apiKey",
    "apiKeyHeader": "x-api-key",
    "privateEndpoint": false,
    "deployments": [
      {
        "modelName": "claude-haiku-4-5",
        "modelCatalogName": "claude-haiku-4-5",
        "modelFormat": "Anthropic",
        "modelVersion": "20251001"
      }
    ]
  }
]
```

Verify actual deployment names/versions using the source tenant's control plane.
Set explicit token-limit overrides as described below. Keep the existing
`EXISTING_FOUNDRY_RESOURCE_IDS` selection for ordinary same-tenant discovery.
External inventories are combined with discovery and use the same validation.

Supply `NATIVE_GATEWAY_BACKEND_KEYS_JSON`, keyed by each API-key provider's
account resource ID, from a secure source in the **provisioning process
environment**. It flows through secure Bicep parameters and is not included in
the normalized catalog or outputs. The variable must be supplied again for
reprovisioning/rotation; do not put a literal key in shell history, source files,
or inventory JSON. Missing/extra provider keys fail validation.
For the tested Claude endpoint, the required header is `x-api-key`; `api-key`
returned HTTP 401. Configure the header actually accepted by your source.

API-key providers do not get source-side managed-identity role assignments.
`privateEndpoint: false` explicitly skips private-endpoint creation for that
provider. It uses the source's already-enabled public endpoint; it does not
change its network settings or provide private connectivity. Other providers
retain their private endpoints by default. Private cross-tenant sources need
separately approved, working connectivity before use.

This registers a **Foundry** provider, not an APIM proxy disguised as Foundry.
Native **Custom** providers currently support API-key authentication only;
an Entra-only APIM upstream cannot use Custom-provider managed identity.

### Optional Claude deployments

To create models in an existing backing Foundry account, set
`MODEL_DEPLOYMENT_ACCOUNT_RESOURCE_ID` and `MODEL_DEPLOYMENTS_JSON`. These are
opt-in; existing deployments and account network settings are not replaced.

```json
[
  {
    "name": "claude-haiku-5-5",
    "properties": {
      "model": {"format": "Anthropic", "name": "claude-haiku-5-5", "version": "2"},
      "versionUpgradeOption": "NoAutoUpgrade",
      "raiPolicyName": "Microsoft.DefaultV2"
    },
    "sku": {"name": "GlobalStandard", "capacity": 10}
  }
]
```

Confirm model/version availability and quota on the target account first.
Catalog visibility and quota do not establish Marketplace purchase eligibility.
Subscriptions restricted to free/test offers cannot deploy paid Claude offerings,
even when the models appear in their catalog.
Version `2` denotes Azure-hosted Claude for the families that offer it; it does
not imply that every Claude model has that version or deployment type.

Claude deployment accepts Anthropic Marketplace terms and incurs usage charges.
After reviewing the terms, explicitly set `ACCEPT_ANTHROPIC_TERMS=true` and
provide `MODEL_PROVIDER_DATA_JSON` containing the real customer's
`organizationName`, two-letter `countryCode`, and lowercase `industry`.
These attestation values are forwarded to Anthropic. Keep them in the ignored
azd environment or a secure configuration source, never tracked parameter files.
The deployment passes this object as a secure parameter and never outputs it.
See [Microsoft's Claude deployment guidance](https://learn.microsoft.com/azure/developer/ai/how-to/deploy-claude-foundry).

Discovery runs **before** model creation. Provision once to create requested
models, then set explicit `tokenLimit` overrides for their deployment resource
IDs and provision again to discover/register them. This avoids inventing a
universal quota-to-gateway-policy conversion for Claude.

### Routing and policies

Each backing account becomes a native provider. Each deployment gets a
deterministic catalog registration. Deployments with the same name and
compatible catalog model become a single alias, with equal priority `0` and
weight `100`. Weights distribute traffic within a priority; lower priorities
are preferred. There is no implicit classic APIM PTU/PAYG priority translation.

Every model registration has a per-identity minute token limit and a **$10
monthly per-identity cost limit**. These budgets are per registration, not a
single budget aggregated across all deployments behind an alias. They can reject
otherwise valid requests after the budget is exhausted.

For the GPT Standard/GlobalStandard/DataZoneStandard families handled by the
normalizer, the sample-derived default is deployment capacity times 1,000.
For Claude, PTU, reasoning models, missing capacity, or other unknown conversion profiles,
provide a token-limit override. This is a gateway policy limit, not a promise of
backend throughput or a universal Azure quota conversion.

`MODEL_OVERRIDES_JSON` is keyed by full deployment resource ID:

```json
{
  "/subscriptions/<sub>/resourceGroups/<rg>/providers/Microsoft.CognitiveServices/accounts/<models>/deployments/chat": {
    "priority": 0,
    "weight": 75,
    "tokenLimit": 20000,
    "monthlyCostLimit": 25
  },
  "/subscriptions/<sub>/resourceGroups/<rg>/providers/Microsoft.CognitiveServices/accounts/<models>/deployments/images": {
    "enabled": false
  }
}
```

Set this as an azd environment value before provisioning. Priorities are 0-100,
weights 1-100, and limits positive integers. Unknown override keys, chained
classic APIM inputs, and empty usable catalogs fail validation.

**No gateway content-safety policies are added.** Use the backing models'
configured safety controls; this option does not change them or claim that all
backends provide equivalent safety behavior.

### Native MCP

Set `MCP_SERVERS_JSON` to an array of existing Streamable HTTP endpoints:

```json
[
  {
    "name": "weather",
    "namespace": "weather",
    "url": "https://<app>.<environment>.<region>.azurecontainerapps.io/mcp",
    "authType": "none",
    "privateLink": {
      "resourceId": "/subscriptions/<sub>/resourceGroups/<rg>/providers/Microsoft.App/managedEnvironments/<environment>",
      "groupId": "managedEnvironments",
      "dnsZoneName": "privatelink.<region>.azurecontainerapps.io"
    }
  }
]
```

`privateLink` is optional if routing/DNS already exists or the backend is public.
Hosting-resource private endpoints and DNS zones are deduplicated. A backend
must expose ingress reachable from the gateway's VNet; this option does not
change its ingress configuration, grant source-side access, or create a server.

Backend `authType` can be `none`, `managedIdentity` (also provide `audience` and
grant the gateway identity access at the backend), or `header`.
For `header`, supply `MCP_BACKEND_HEADERS_JSON` through a secure environment or
secret-store mechanism:

```json
{"weather": {"Authorization": ["Bearer <backend-token>"]}}
```

This value flows only into a secure Bicep parameter, not the normalized catalog
or deployment outputs. Do not commit credentials, embed them in URLs, or put
them in `MCP_SERVERS_JSON`. No GitHub token is collected.
Gateway callers always authenticate separately using Entra identity/RBAC.
Servers use `failureMode: failClosed`, and each backend is marked `required`
so an unavailable source is not silently treated as an empty tool catalog.
Backends scaled to zero can exceed the gateway's upstream initialization
deadline while starting. Verify source readiness and keep latency-sensitive
MCP backends warm; this option does not change existing backend scaling.

## Foundry integration

Each project gets:

- `native-gateway-models`: category `ApiManagement`,
  `ProjectManagedIdentity`, audience `https://azure-api.net/aigateway`,
  static model metadata, and `deploymentInPath: false`.
- `native-gateway-anthropic`, when Claude aliases are configured: the same
  identity/audience contract and Anthropic model metadata. Agent Service
  supplies `anthropic-version`; do not add it again as a custom header, because
  duplicated values are rejected by Anthropic.
- `native-mcp-<server>`: category `RemoteTool`, the same gateway audience,
  `ProjectManagedIdentity`, and metadata `type: custom_MCP`.

The first project retains the connection names above. Additional projects append
their project number, for example `native-gateway-models-2` and
`native-mcp-weather-2`, because Foundry enforces connection-name ownership across
the account. Set `PROJECTS_COUNT` before provisioning to create more projects.

The model connection target is
`https://<gateway-host>/default/models/openai/v1`. Agent Service appends
`chat/completions` and sends the alias in the body. The separate Anthropic
connection targets `https://<gateway-host>/default/models/anthropic/v1`, with
the native `messages` route. OpenAI connections do not advertise Claude aliases.
Claude agent references use `native-gateway-anthropic/<alias>` (append the
project suffix to the connection name for additional projects).
Validate this connection with the live Claude agent checks before depending on
it; deployment of the connection alone does not establish runtime compatibility.
The MCP target is
`https://<gateway-host>/default/toolservers/<server>/mcp`.
There is no lookup of a classic APIM API, subscription, or key.

A real prompt-agent call verified this managed-identity BYOM contract against
an existing native gateway before implementation. Prompt agents reference
`native-gateway-models/<alias>`; a direct OpenAI SDK call alone does not validate
this integration. Responses API BYOM parity is not claimed.

Account/project user-assigned identities receive the native gateway's
**AI Gateway User** role. Developer runtime access is not granted automatically:
grant your test identity that role explicitly if running direct gateway checks.

## Outputs and observability

| Output | Purpose |
|---|---|
| `AZURE_AI_GATEWAY_RESOURCE_ID`, `AZURE_AI_GATEWAY_PRINCIPAL_ID` | Gateway management/RBAC |
| `AZURE_AI_GATEWAY_ENDPOINT`, `AZURE_AI_GATEWAY_MODEL_BASE_URL` | Native runtime URLs |
| `AZURE_AI_GATEWAY_ANTHROPIC_BASE_URL`, `AZURE_AI_GATEWAY_MODEL_FORMATS` | Messages base URL and alias protocol map |
| `AZURE_AI_GATEWAY_ALIASES` | Client-facing model names |
| `AZURE_AI_GATEWAY_MCP_ENDPOINTS` | Governed MCP endpoint map |
| `FOUNDRY_NAME`, `FOUNDRY_PROJECT_NAMES`, `FOUNDRY_PROJECT_ENDPOINTS` | Foundry resources |
| `FOUNDRY_MODEL_CONNECTION_NAME`, `FOUNDRY_PROJECT_CONNECTION_STRINGS` | Agent configuration |
| `FOUNDRY_MODEL_CONNECTION_NAMES`, `FOUNDRY_MCP_CONNECTION_NAMES` | Connection names by project, in `FOUNDRY_PROJECT_NAMES` order |
| `FOUNDRY_ANTHROPIC_CONNECTION_NAMES` | Claude connection names by project; empty strings when not configured |
| `APPLICATION_INSIGHTS_RESOURCE_ID`, `LOG_ANALYTICS_WORKSPACE_RESOURCE_ID` | Telemetry destinations |

The postprovision hook uses one cross-platform Python implementation to wait for
Application Insights' managed DCR/OTLP endpoints, assign scoped ingestion access,
and configure the native OpenTelemetry exporter. Payload capture is disabled.
Permission errors are surfaced, not treated as missing resources. Reruns use
stable role-assignment names; an exporter with a different immutable kind
requires explicit migration instead of automatic deletion.
Provisioning does not prove that telemetry arrived: verify ingestion after
generating gateway traffic. MCP usage-dashboard parity is not claimed.

## Validate

```bash
az bicep build --file main.bicep --stdout > /tmp/ai-gateway-sku.json
az bicep lint --file main.bicep
cd tests
uv run --locked pytest -q
# From this directory, azd can resolve the parent deployment environment.
uv run --locked pytest --live -q
```

The local run deliberately skips live tests. `--live` requires Azure credentials
and configured outputs; missing required settings fail instead of skipping.
Direct gateway tests need runtime **AI Gateway User** access. To opt in, set
`GATEWAY_RUNTIME_USER_OBJECT_ID` to your Entra user object ID before provisioning;
the role is scoped only to this gateway. Set `TEST_MODEL`
to select a low-cost OpenAI alias, or `TEST_ANTHROPIC_MODEL` for Claude.
Claude checks run only when Anthropic aliases are configured and cover native
Messages authentication/inference plus prompt-agent model/tool calls.
Smoke prompts repeat the expected reply in the user message. Haiku 4.5 returned
a generic greeting when that requirement appeared only in agent instructions;
these routing checks do not establish agent-instruction fidelity.
For MCP, set `TEST_MCP_SERVER`, `TEST_MCP_TOOL`, and
`TEST_MCP_ARGUMENTS_JSON` for a safe/read-only invocation. MCP is skipped only
when no servers are configured.
Set `TEST_PROJECT_INDEX=1` to exercise the second project (zero-based; default
`0`). Tests use that project's endpoint and exported connection names.

Live tests check anonymous rejection, ARM alias discovery and runtime inference,
prompt-agent BYOM, direct MCP initialization/discovery/call, and a real agent
tool invocation using the MCP project connection.
The discovery check requires management read access. The current native runtime
does not provide an OpenAI `GET /models` catalog; Foundry uses the static
model metadata provisioned by this option.
Additionally verify private backend traffic with upstream public access disabled
or concrete runtime evidence, telemetry arrival, and repeat provisioning.
Weighted failover requires multiple backends and a controlled failure test;
one successful request is not proof of traffic distribution.

## Lifecycle and limitations

This creates billable Foundry Standard dependencies, including Cosmos DB, AI
Search, networking, monitoring, and a native gateway. Existing model accounts
and MCP hosting resources are not owned by this deployment.
Opt-in model deployments create billable resources in an existing backing
account. Review and remove only those explicitly created models when cleaning up;
never delete the shared account or its pre-existing deployments.

Before `azd down`, remove project/account capability hosts using the repository's
`destroy-caphost` procedure. Confirm the environment/resource group carefully;
never run `azd down` against an existing shared/reference resource group.
Cross-subscription private endpoint connections might need source-side cleanup
or approval. To change the native gateway integration subnet, provision a new
gateway and migrate callers.

Reference: [official IaC quickstart](https://ai.gateway.azure.com/docs/quickstarts/iac),
[native resource migration](https://learn.microsoft.com/azure/ai-gateway/ai-gateway-resource),
[Foundry BYOM](https://learn.microsoft.com/azure/foundry/agents/how-to/ai-gateway).
The sample's older child-resource API is retained where the newer published
schema has not reached the live service; Bicep compilation alone is insufficient
to validate preview API behavior.
