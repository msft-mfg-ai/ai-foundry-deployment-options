using 'main.bicep'

param location = readEnvironmentVariable('AZURE_LOCATION')
param aiSearchLocation = readEnvironmentVariable('AI_SEARCH_LOCATION', readEnvironmentVariable('AZURE_LOCATION'))
param projectsCount = int(readEnvironmentVariable('PROJECTS_COUNT', '1'))
param gatewayConfig = json(readEnvironmentVariable('NATIVE_GATEWAY_CONFIG_JSON'))
param runtimeUserPrincipalId = readEnvironmentVariable('GATEWAY_RUNTIME_USER_OBJECT_ID', '')
param mcpBackendHeaders = json(readEnvironmentVariable('MCP_BACKEND_HEADERS_JSON', '{}'))
param providerApiKeys = json(readEnvironmentVariable('NATIVE_GATEWAY_BACKEND_KEYS_JSON', '{}'))
param modelDeploymentAccountResourceId = readEnvironmentVariable('MODEL_DEPLOYMENT_ACCOUNT_RESOURCE_ID', '')
param modelDeployments = json(readEnvironmentVariable('MODEL_DEPLOYMENTS_JSON', '[]'))
param modelProviderData = json(readEnvironmentVariable('MODEL_PROVIDER_DATA_JSON', '{}'))
param acceptAnthropicTerms = bool(readEnvironmentVariable('ACCEPT_ANTHROPIC_TERMS', 'false'))
