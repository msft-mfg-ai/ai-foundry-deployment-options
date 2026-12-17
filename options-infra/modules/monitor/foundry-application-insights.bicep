param name string
param location string = resourceGroup().location
param tags object = {}
param logAnalyticsWorkspaceName string
param foundryAccountName string
param foundryProjectName string
param readerPrincipalId string = ''

resource workspace 'Microsoft.OperationalInsights/workspaces@2023-09-01' existing = {
  name: logAnalyticsWorkspaceName
}

resource appInsights 'Microsoft.Insights/components@2020-02-02' = {
  name: name
  location: location
  kind: 'web'
  tags: tags
  properties: {
    Application_Type: 'web'
    WorkspaceResourceId: workspace.id
    publicNetworkAccessForIngestion: 'Enabled'
    publicNetworkAccessForQuery: 'Enabled'
  }
}

module connection '../ai/connection-project.bicep' = {
  name: 'application-insights-project-connection'
  params: {
    aiFoundryName: foundryAccountName
    aiFoundryProjectName: foundryProjectName
    connectionName: 'applicationInsights'
    category: 'AppInsights'
    target: appInsights.id
    authType: 'ApiKey'
    subscriptionKey: appInsights.properties.ConnectionString
    metadata: {
      ApiType: 'Azure'
      ResourceId: appInsights.id
    }
  }
}

var monitoringReaderRoleId = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '43d0d8ad-25c7-4714-9337-8ba259a9fe05')

resource workspaceReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(readerPrincipalId)) {
  name: guid(workspace.id, readerPrincipalId, monitoringReaderRoleId)
  scope: workspace
  properties: {
    principalId: readerPrincipalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: monitoringReaderRoleId
  }
}

resource appInsightsReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(readerPrincipalId)) {
  name: guid(appInsights.id, readerPrincipalId, monitoringReaderRoleId)
  scope: appInsights
  properties: {
    principalId: readerPrincipalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: monitoringReaderRoleId
  }
}

var logAnalyticsReaderRoleId = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '73c42c96-874c-492b-b04d-ab87d138a893')

resource workspaceLogAnalyticsReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(readerPrincipalId)) {
  name: guid(workspace.id, readerPrincipalId, logAnalyticsReaderRoleId)
  scope: workspace
  properties: {
    principalId: readerPrincipalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: logAnalyticsReaderRoleId
  }
}

output resourceId string = appInsights.id
output name string = appInsights.name
