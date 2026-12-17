targetScope = 'resourceGroup'

import { configType } from '../modules/ai-gateway/types.bicep'
import { aiModelTDeploymentType } from '../modules/ai/ai-foundry.bicep'

@allowed(['eastus2', 'swedencentral'])
param location string
@description('Optional region for a newly created AI Search service when primary-region capacity is unavailable.')
param aiSearchLocation string = location
@minValue(1)
param projectsCount int = 1
param gatewayConfig configType
@description('Optional Entra user object ID for direct runtime smoke tests. No developer access is granted by default.')
param runtimeUserPrincipalId string = ''
@secure()
param mcpBackendHeaders object = {}
@secure()
param providerApiKeys object = {}
@description('Optional existing Foundry account receiving explicitly requested model deployments.')
param modelDeploymentAccountResourceId string = ''
param modelDeployments aiModelTDeploymentType[] = []
@secure()
param modelProviderData object = {}
param acceptAnthropicTerms bool = false

var validConfig = empty(gatewayConfig.providers) || empty(gatewayConfig.aliases)
  ? fail('No native models configured. Run the azd preprovision hooks with EXISTING_FOUNDRY_RESOURCE_IDS.')
  : true
var resourceToken = toLower(uniqueString(resourceGroup().id, location))
var tags = {
  'created-by': 'option-ai-gateway-sku'
  'hidden-title': 'Foundry - native AI Gateway'
}

module requestedModels '../modules/ai/model-deployments.bicep' = if (!empty(modelDeployments)) {
  name: 'requested-model-deployments'
  scope: resourceGroup(split(modelDeploymentAccountResourceId, '/')[2], split(modelDeploymentAccountResourceId, '/')[4])
  params: {
    accountName: last(split(modelDeploymentAccountResourceId, '/'))
    deployments: modelDeployments
    modelProviderData: modelProviderData
    acceptAnthropicTerms: acceptAnthropicTerms
  }
}

module identity '../modules/iam/identity.bicep' = {
  name: 'foundry-identity'
  params: {
    tags: tags
    location: location
    identityName: 'foundry-${resourceToken}-identity'
  }
}
module vnet '../modules/networking/vnet.bicep' = {
  name: 'vnet'
  params: {
    tags: tags
    location: location
    vnetName: 'project-vnet-${resourceToken}'
    extraAgentSubnets: 1
    vnetAddressPrefix: '192.168.0.0/20'
  }
}
module dependencies '../modules/ai/ai-dependencies-with-dns.bicep' = {
  name: 'foundry-dependencies'
  params: {
    tags: tags
    location: location
    aiSearchLocation: aiSearchLocation
    peSubnetName: vnet.outputs.VIRTUAL_NETWORK_SUBNETS.peSubnet.name
    vnetResourceId: vnet.outputs.VIRTUAL_NETWORK_RESOURCE_ID
    resourceToken: resourceToken
    aiServicesName: ''
    aiAccountNameResourceGroupName: ''
  }
}
module upstreamEndpoints '../modules/networking/ai-pe-dns.bicep' = [
  for (provider, i) in gatewayConfig.providers: if (provider.?privateEndpoint ?? true) {
    name: 'model-pe-${i}'
    params: {
      tags: tags
      location: location
      aiAccountName: last(split(provider.resourceId, '/'))
      aiAccountNameResourceGroup: split(provider.resourceId, '/')[4]
      aiAccountSubscriptionId: split(provider.resourceId, '/')[2]
      peSubnetId: vnet.outputs.VIRTUAL_NETWORK_SUBNETS.peSubnet.resourceId
      resourceToken: '${resourceToken}-${i}'
      existingDnsZones: dependencies.outputs.DNS_ZONES
    }
  }
]
module monitoring '../modules/monitor/loganalytics.bicep' = {
  name: 'monitoring'
  params: {
    tags: tags
    location: location
    newLogAnalyticsName: 'log-analytics-${resourceToken}'
    newApplicationInsightsName: 'app-insights-${resourceToken}'
    enableOtlpIngestion: true
  }
}
module keyVault '../modules/kv/key-vault.bicep' = {
  name: 'foundry-key-vault'
  params: {
    tags: tags
    location: location
    name: take('kv-foundry-${resourceToken}', 24)
    logAnalyticsWorkspaceId: monitoring.outputs.LOG_ANALYTICS_WORKSPACE_RESOURCE_ID
    doRoleAssignments: true
    secrets: []
    publicAccessEnabled: false
    privateEndpointSubnetId: vnet.outputs.VIRTUAL_NETWORK_SUBNETS.peSubnet.resourceId
    privateEndpointName: 'pe-kv-foundry-${resourceToken}'
    privateDnsZoneResourceId: dependencies.outputs.DNS_ZONES['privatelink.vaultcore.azure.net']!.resourceId
  }
}
module foundry '../modules/ai/ai-foundry.bicep' = {
  name: 'foundry'
  params: {
    tags: tags
    location: location
    name: 'ai-foundry-${resourceToken}'
    managedIdentityResourceId: identity.outputs.MANAGED_IDENTITY_RESOURCE_ID
    disableLocalAuth: false
    publicNetworkAccess: 'Enabled'
    agentSubnetResourceId: vnet.outputs.VIRTUAL_NETWORK_SUBNETS.agentSubnet.resourceId
    deployments: []
    keyVaultResourceId: keyVault.outputs.KEY_VAULT_RESOURCE_ID
    keyVaultConnectionEnabled: true
  }
}
module projectIdentities '../modules/iam/identity.bicep' = [
  for i in range(1, projectsCount): {
    name: 'project-identity-${i}'
    params: {
      tags: tags
      location: location
      identityName: 'ai-project-${i}-${resourceToken}'
    }
  }
]
@batchSize(1)
module projects '../modules/ai/ai-project-with-caphost.bicep' = [
  for i in range(1, projectsCount): {
    name: 'project-${i}'
    params: {
      tags: tags
      location: location
      foundryName: foundry.outputs.FOUNDRY_NAME
      project_name: 'ai-project-${resourceToken}-${i}'
      project_description: 'Native AI Gateway project ${i}'
      display_name: 'AI Project ${i}'
      projectId: i
      aiDependencies: dependencies.outputs.AI_DEPENDECIES
      existingAiResourceId: null
      managedIdentityResourceId: projectIdentities[i - 1].outputs.MANAGED_IDENTITY_RESOURCE_ID
      appInsightsResourceId: monitoring.outputs.APPLICATION_INSIGHTS_RESOURCE_ID
    }
  }
]
module privateTools '../modules/ai-gateway/private-backends.bicep' = {
  name: 'private-mcp-backends'
  params: {
    tags: tags
    location: location
    vnetResourceId: vnet.outputs.VIRTUAL_NETWORK_RESOURCE_ID
    subnetResourceId: vnet.outputs.VIRTUAL_NETWORK_SUBNETS.peSubnet.resourceId
    backends: gatewayConfig.privateBackends
  }
}
module gateway '../modules/ai-gateway/gateway.bicep' = {
  name: 'native-gateway'
  dependsOn: [upstreamEndpoints, privateTools]
  params: {
    tags: tags
    location: location
    gatewayName: 'aigw-${resourceToken}'
    subnetResourceId: vnet.outputs.VIRTUAL_NETWORK_SUBNETS.extraAgentSubnets[0].resourceId
    config: gatewayConfig
    accountPrincipalId: identity.outputs.MANAGED_IDENTITY_PRINCIPAL_ID
    mcpBackendHeaders: mcpBackendHeaders
    providerApiKeys: providerApiKeys
  }
}
module projectAccess '../modules/ai-gateway/runtime-access.bicep' = [
  for i in range(1, projectsCount): {
    name: 'project-gateway-access-${i}'
    params: {
      gatewayName: gateway.outputs.name
      principalId: projectIdentities[i - 1].outputs.MANAGED_IDENTITY_PRINCIPAL_ID
    }
  }
]
module runtimeUserAccess '../modules/ai-gateway/runtime-access.bicep' = if (!empty(runtimeUserPrincipalId)) {
  name: 'runtime-test-user-access'
  params: {
    gatewayName: gateway.outputs.name
    principalId: runtimeUserPrincipalId
    principalType: 'User'
  }
}
module connections '../modules/ai/connection-native-gateway.bicep' = [
  for i in range(1, projectsCount): {
    name: 'native-connections-${i}'
    dependsOn: [projectAccess]
    params: {
      foundryName: foundry.outputs.FOUNDRY_NAME
      projectName: projects[i - 1].outputs.FOUNDRY_PROJECT_NAME
      gatewayEndpoint: gateway.outputs.endpoint
      connectionNameSuffix: i == 1 ? '' : '-${i}'
      aliases: gatewayConfig.aliases
      servers: gatewayConfig.servers
    }
  }
]
module modelsPolicy '../modules/policy/models-policy.bicep' = {
  scope: subscription()
  name: 'models-policy-${resourceToken}'
}
module modelsPolicyAssignment '../modules/policy/models-policy-assignment.bicep' = {
  name: 'models-policy-assignment'
  params: {
    cognitiveServicesPolicyDefinitionId: modelsPolicy.outputs.cognitiveServicesPolicyDefinitionId
    allowedCognitiveServicesModels: []
  }
}

output config_validation_result bool = validConfig
output AZURE_AI_GATEWAY_RESOURCE_ID string = gateway.outputs.resourceId
output AZURE_AI_GATEWAY_PRINCIPAL_ID string = gateway.outputs.principalId
output AZURE_AI_GATEWAY_ENDPOINT string = gateway.outputs.endpoint
output AZURE_AI_GATEWAY_MODEL_BASE_URL string = gateway.outputs.modelBaseUrl
output AZURE_AI_GATEWAY_ANTHROPIC_BASE_URL string = gateway.outputs.anthropicBaseUrl
output AZURE_AI_GATEWAY_ALIASES string[] = map(gatewayConfig.aliases, alias => alias.name)
output AZURE_AI_GATEWAY_MODEL_FORMATS object = toObject(gatewayConfig.aliases, alias => alias.name, alias => alias.?format ?? 'OpenAI')
output AZURE_AI_GATEWAY_MCP_ENDPOINTS object = gateway.outputs.mcpEndpoints
output APPLICATION_INSIGHTS_RESOURCE_ID string = monitoring.outputs.APPLICATION_INSIGHTS_RESOURCE_ID
output LOG_ANALYTICS_WORKSPACE_RESOURCE_ID string = monitoring.outputs.LOG_ANALYTICS_WORKSPACE_RESOURCE_ID
output FOUNDRY_NAME string = foundry.outputs.FOUNDRY_NAME
output FOUNDRY_MODEL_CONNECTION_NAME string = 'native-gateway-models'
output FOUNDRY_MODEL_CONNECTION_NAMES string[] = [for i in range(1, projectsCount): connections[i - 1].outputs.modelConnectionName]
output FOUNDRY_ANTHROPIC_CONNECTION_NAMES string[] = [for i in range(1, projectsCount): connections[i - 1].outputs.anthropicConnectionName]
output FOUNDRY_MCP_CONNECTION_NAMES object[] = [for i in range(1, projectsCount): connections[i - 1].outputs.mcpConnectionNames]
output FOUNDRY_PROJECT_NAMES string[] = [for i in range(1, projectsCount): projects[i - 1].outputs.FOUNDRY_PROJECT_NAME]
output FOUNDRY_PROJECT_ENDPOINTS string[] = [for i in range(1, projectsCount): uri(replace(foundry.outputs.FOUNDRY_ENDPOINT, '.cognitiveservices.azure.com', '.services.ai.azure.com'), 'api/projects/${projects[i - 1].outputs.FOUNDRY_PROJECT_NAME}')]
output FOUNDRY_PROJECT_CONNECTION_STRINGS string[] = [for i in range(1, projectsCount): projects[i - 1].outputs.FOUNDRY_PROJECT_CONNECTION_STRING]
