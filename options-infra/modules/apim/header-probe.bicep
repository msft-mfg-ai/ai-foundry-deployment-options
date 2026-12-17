param serviceName string
@secure()
param probeKey string

var headers = [
  'x-header-probe-id'
  'apim-probe-id'
  'x-apim-probe-id'
  'x-ms-foundry-cost-context'
  'apim-cost-context'
  'x-apim-cost-context'
  'x-probe-connection'
]

resource service 'Microsoft.ApiManagement/service@2024-05-01' existing = {
  name: serviceName
}

resource key 'Microsoft.ApiManagement/service/namedValues@2024-05-01' = {
  parent: service
  name: 'caller-header-probe-key'
  properties: {
    displayName: 'caller-header-probe-key'
    secret: true
    value: probeKey
  }
}

resource api 'Microsoft.ApiManagement/service/apis@2024-05-01' = {
  parent: service
  name: 'caller-header-probe'
  properties: {
    displayName: 'Isolated caller header propagation probe'
    path: 'caller-header-probe/openai/v1'
    protocols: ['https']
    subscriptionRequired: false
    serviceUrl: 'https://aif-7svmo7z5cmxlm.openai.azure.com/openai/v1'
  }
}

resource chat 'Microsoft.ApiManagement/service/apis/operations@2024-05-01' = {
  parent: api
  name: 'chat'
  properties: {
    displayName: 'Chat completions'
    method: 'POST'
    urlTemplate: '/chat/completions'
    responses: []
  }
}

resource responses 'Microsoft.ApiManagement/service/apis/operations@2024-05-01' = {
  parent: api
  name: 'responses'
  properties: {
    displayName: 'Responses'
    method: 'POST'
    urlTemplate: '/responses'
    responses: []
  }
}

resource images 'Microsoft.ApiManagement/service/apis/operations@2024-05-01' = {
  parent: api
  name: 'images'
  properties: {
    displayName: 'Image generation'
    method: 'POST'
    urlTemplate: '/images/generations'
    responses: []
  }
}

resource policy 'Microsoft.ApiManagement/service/apis/policies@2024-05-01' = {
  parent: api
  name: 'policy'
  properties: {
    format: 'rawxml'
    value: loadTextContent('header-probe.xml')
  }
  dependsOn: [key]
}

resource diagnostic 'Microsoft.ApiManagement/service/apis/diagnostics@2024-05-01' = {
  parent: api
  name: 'applicationinsights'
  properties: {
    loggerId: '${service.id}/loggers/appinsights'
    alwaysLog: 'allErrors'
    verbosity: 'information'
    logClientIp: false
    httpCorrelationProtocol: 'W3C'
    sampling: {
      samplingType: 'fixed'
      percentage: 100
    }
    frontend: {
      request: { headers: headers, body: { bytes: 0 } }
      response: { headers: ['x-header-probe-apim-id'], body: { bytes: 0 } }
    }
    backend: {
      request: { headers: headers, body: { bytes: 0 } }
      response: { headers: [], body: { bytes: 0 } }
    }
  }
}

output endpoint string = 'https://${serviceName}.azure-api.net/caller-header-probe/openai/v1'
