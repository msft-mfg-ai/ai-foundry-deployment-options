import { configType } from 'types.bicep'

param location string = resourceGroup().location
param tags object = {}
param gatewayName string
param subnetResourceId string
param config configType
param accountPrincipalId string
@secure()
param mcpBackendHeaders object = {}
@secure()
param providerApiKeys object = {}

#disable-next-line BCP081
resource gateway 'Microsoft.ApiManagement/aigateways@2026-09-01-preview' = {
  name: gatewayName
  location: location
  tags: tags
  identity: {
    type: 'SystemAssigned'
  }
  sku: {
    name: 'Standard'
  }
  properties: {
    backend: {
      subnet: {
        id: subnetResourceId
      }
    }
  }
}

#disable-next-line BCP081
resource workspace 'Microsoft.ApiManagement/aigateways/workspaces@2025-09-01-preview' existing = {
  parent: gateway
  name: 'default'
}

module providers 'provider.bicep' = [
  for provider in config.providers: {
    name: 'provider-${provider.name}'
    params: {
      gatewayName: gateway.name
      gatewayPrincipalId: gateway.identity.principalId
      provider: provider
      providerApiKey: providerApiKeys[?provider.resourceId] ?? ''
    }
  }
]

#disable-next-line BCP081
resource aliases 'Microsoft.ApiManagement/aigateways/workspaces/aliases@2025-09-01-preview' = [
  for alias in config.aliases: {
    parent: workspace
    name: alias.name
    dependsOn: [providers]
    properties: {
      aliasName: alias.name
      backendModels: [
        for target in alias.targets: {
          resourceId: '${workspace.id}/modelProviders/${target.providerName}/models/${target.modelName}'
          priority: target.priority
          weight: target.weight
        }
      ]
    }
  }
]

#disable-next-line BCP081
resource tools 'Microsoft.ApiManagement/aigateways/workspaces/toolServers@2025-09-01-preview' = [
  for server in config.servers: {
    parent: workspace
    name: server.name
    properties: {
      displayName: server.name
      type: 'mcp'
      failureMode: 'failClosed'
      endpoints: [
        {
          namespace: server.namespace
          kind: 'mcp'
          required: true
          mcp: {
            url: server.url
            transport: 'streamableHttp'
          }
          credentials: server.authType == 'managedIdentity'
            ? {
                type: 'managedIdentity'
                managedIdentity: {
                  resource: server.audience
                }
              }
            : (server.authType == 'header'
                ? {
                    type: 'header'
                    headers: contains(mcpBackendHeaders, server.name) && !empty(mcpBackendHeaders[server.name])
                      ? mcpBackendHeaders[server.name]
                      : fail('Missing MCP_BACKEND_HEADERS_JSON entry for ${server.name}.')
                  }
                : {
                    type: 'none'
                  })
        }
      ]
    }
  }
]

module accountAccess 'runtime-access.bicep' = {
  name: 'account-gateway-access'
  params: {
    gatewayName: gateway.name
    principalId: accountPrincipalId
  }
}

output resourceId string = gateway.id
output name string = gateway.name
output principalId string = gateway.identity.principalId
output endpoint string = 'https://${gateway.properties.frontend.defaultHostname}'
output modelBaseUrl string = 'https://${gateway.properties.frontend.defaultHostname}/default/models/openai/v1'
output anthropicBaseUrl string = 'https://${gateway.properties.frontend.defaultHostname}/default/models/anthropic/v1'
output mcpEndpoints object = toObject(config.servers, server => server.name, server => 'https://${gateway.properties.frontend.defaultHostname}/default/toolservers/${server.name}/mcp')
