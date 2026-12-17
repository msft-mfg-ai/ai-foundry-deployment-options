param accountName string
param projectName string
param target string
@secure()
param probeKey string

resource account 'Microsoft.CognitiveServices/accounts@2025-06-01' existing = {
  name: accountName
}
resource project 'Microsoft.CognitiveServices/accounts/projects@2025-06-01' existing = {
  parent: account
  name: projectName
}
resource connection 'Microsoft.CognitiveServices/accounts/projects/connections@2025-06-01' = {
  parent: project
  name: 'caller-header-probe'
  properties: {
    category: 'ApiManagement'
    authType: 'ApiKey'
    target: target
    isSharedToAll: false
    credentials: {
      key: probeKey
    }
    metadata: {
      deploymentInPath: 'false'
      customHeaders: string({ 'x-probe-connection': 'static-connection-marker' })
      models: string([
        {
          name: 'gpt-5-nano'
          properties: {
            model: {
              format: 'OpenAI'
              name: 'gpt-5-nano'
              version: '2025-08-07'
            }
          }
        }
        {
          name: 'header-probe-image'
          properties: {
            model: {
              format: 'OpenAI'
              name: 'gpt-image-1-mini'
              version: '2025-10-06'
            }
          }
        }
      ])
    }
  }
}
