import { providerType } from 'types.bicep'

param gatewayName string
param gatewayPrincipalId string
param provider providerType
@secure()
param providerApiKey string = ''

var useApiKey = provider.?authType == 'apiKey'

// Native workspace child types are not yet included in the installed Bicep types.
#disable-next-line BCP081
resource gateway 'Microsoft.ApiManagement/aigateways@2026-09-01-preview' existing = {
  name: gatewayName
}

#disable-next-line BCP081
resource workspace 'Microsoft.ApiManagement/aigateways/workspaces@2025-09-01-preview' existing = {
  parent: gateway
  name: 'default'
}

module access '../iam/role-assignment-cognitiveServices.bicep' = if (!useApiKey) {
  name: 'foundry-user-${provider.name}'
  scope: resourceGroup(split(provider.resourceId, '/')[2], split(provider.resourceId, '/')[4])
  params: {
    accountName: last(split(provider.resourceId, '/'))
    principalId: gatewayPrincipalId
    roleName: 'Foundry User'
  }
}

#disable-next-line BCP081
resource registration 'Microsoft.ApiManagement/aigateways/workspaces/modelProviders@2025-09-01-preview' = {
  parent: workspace
  name: provider.name
  dependsOn: [access]
  properties: {
    kind: 'Foundry'
    displayName: last(split(provider.resourceId, '/'))
    foundry: {
      endpoint: provider.endpoint
      resourceIds: [provider.resourceId]
      authentication: useApiKey
        ? {
            kind: 'ApiKey'
            apiKey: {
              headerName: provider.?apiKeyHeader ?? 'api-key'
              value: !empty(providerApiKey) ? providerApiKey : fail('Missing secure backend API key for ${provider.name}.')
            }
          }
        : {
            kind: 'ManagedIdentity'
            managedIdentity: {
              resource: 'https://cognitiveservices.azure.com/'
            }
          }
    }
  }
}

#disable-next-line BCP081
resource models 'Microsoft.ApiManagement/aigateways/workspaces/modelProviders/models@2025-09-01-preview' = [
  for model in provider.models: {
    parent: registration
    name: model.name
    properties: {
      displayName: model.catalogName
      deployment: {
        resourceId: resourceId(split(provider.resourceId, '/')[2], split(provider.resourceId, '/')[4], 'Microsoft.CognitiveServices/accounts/deployments', last(split(provider.resourceId, '/')), model.deploymentName)
        modelName: model.deploymentName
        modelVersion: empty(model.version) ? null : model.version
      }
      supportedEndpoints: model.supportedEndpoints
      policies: [
        {
          type: 'tokenLimit'
          count: model.tokenLimit
          period: 'minute'
          counterKey: ['identity']
        }
        {
          type: 'costLimit'
          id: 'monthly-caller-budget'
          amount: model.monthlyCostLimit
          period: 'month'
          counterKey: ['identity']
        }
      ]
    }
  }
]
