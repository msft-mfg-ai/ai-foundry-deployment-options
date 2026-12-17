import { aliasType, serverType } from '../ai-gateway/types.bicep'

param foundryName string
param projectName string
param gatewayEndpoint string
@description('Account-wide unique suffix for connections in additional projects.')
param connectionNameSuffix string = ''
param aliases aliasType[]
param servers serverType[]

resource account 'Microsoft.CognitiveServices/accounts@2025-06-01' existing = {
  name: foundryName
}
resource project 'Microsoft.CognitiveServices/accounts/projects@2025-06-01' existing = {
  parent: account
  name: projectName
}

var openaiAliases = filter(aliases, alias => (alias.?format ?? 'OpenAI') == 'OpenAI')
var anthropicAliases = filter(aliases, alias => alias.?format == 'Anthropic')
var models = [
  for alias in openaiAliases: {
    name: alias.name
    properties: {
      model: {
        format: 'OpenAI'
        name: alias.catalogName
        version: ''
      }
    }
  }
]

// Verified with a prompt-agent call; no classic APIM service/API lookup is needed.
resource modelConnection 'Microsoft.CognitiveServices/accounts/projects/connections@2025-06-01' = if (!empty(openaiAliases)) {
  parent: project
  name: 'native-gateway-models${connectionNameSuffix}'
  properties: {
    category: 'ApiManagement'
    #disable-next-line BCP036
    authType: 'ProjectManagedIdentity'
    audience: 'https://azure-api.net/aigateway'
    target: '${gatewayEndpoint}/default/models/openai/v1'
    isSharedToAll: false
    metadata: {
      deploymentInPath: 'false'
      customHeaders: string({ 'x-ms-foundry-models': 'byom' })
      models: string(models)
    }
  }
}

resource anthropicConnection 'Microsoft.CognitiveServices/accounts/projects/connections@2025-06-01' = if (!empty(anthropicAliases)) {
  parent: project
  name: 'native-gateway-anthropic${connectionNameSuffix}'
  properties: {
    category: 'ApiManagement'
    #disable-next-line BCP036
    authType: 'ProjectManagedIdentity'
    audience: 'https://azure-api.net/aigateway'
    target: '${gatewayEndpoint}/default/models/anthropic/v1'
    isSharedToAll: false
    metadata: {
      deploymentInPath: 'false'
      customHeaders: string({ 'x-ms-foundry-models': 'byom' })
      models: string(map(anthropicAliases, alias => {
        name: alias.name
        properties: {
          model: {
            format: 'Anthropic'
            name: alias.catalogName
            version: ''
          }
        }
      }))
    }
  }
}

resource mcpConnections 'Microsoft.CognitiveServices/accounts/projects/connections@2025-06-01' = [
  for server in servers: {
    parent: project
    name: 'native-mcp-${server.name}${connectionNameSuffix}'
    properties: {
      category: 'RemoteTool'
      #disable-next-line BCP036
      authType: 'ProjectManagedIdentity'
      audience: 'https://azure-api.net/aigateway'
      target: '${gatewayEndpoint}/default/toolservers/${server.name}/mcp'
      isSharedToAll: true
      metadata: {
        type: 'custom_MCP'
      }
    }
  }
]

output modelConnectionName string = !empty(openaiAliases) ? modelConnection!.name : ''
output anthropicConnectionName string = !empty(anthropicAliases) ? anthropicConnection!.name : ''
output mcpConnectionNames object = toObject(servers, server => server.name, server => 'native-mcp-${server.name}${connectionNameSuffix}')
