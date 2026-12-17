@export()
type modelType = {
  name: string
  resourceId: string
  deploymentName: string
  catalogName: string
  version: string
  tokenLimit: int
  monthlyCostLimit: int
  supportedEndpoints: string[]
}

@export()
type providerType = {
  name: string
  resourceId: string
  endpoint: string
  authType: ('managedIdentity' | 'apiKey')?
  apiKeyHeader: string?
  privateEndpoint: bool?
  models: modelType[]
}

@export()
type aliasType = {
  name: string
  catalogName: string
  format: ('OpenAI' | 'Anthropic')?
  targets: {
    providerName: string
    modelName: string
    priority: int
    weight: int
  }[]
}

@export()
type serverType = {
  name: string
  namespace: string
  url: string
  authType: 'none' | 'header' | 'managedIdentity'
  audience: string
}

@export()
type privateBackendType = {
  resourceId: string
  groupId: string
  dnsZoneName: string
}

@export()
type configType = {
  providers: providerType[]
  aliases: aliasType[]
  servers: serverType[]
  privateBackends: privateBackendType[]
}
