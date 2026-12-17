import { aiModelTDeploymentType } from 'ai-foundry.bicep'

param accountName string
param deployments aiModelTDeploymentType[]
@secure()
param modelProviderData object = {}
@description('Explicit authorization to deploy Anthropic models under their Marketplace terms.')
param acceptAnthropicTerms bool = false

var hasAnthropic = !empty(filter(deployments, deployment => deployment.properties.model.format == 'Anthropic'))
var hasOrganization = !empty(modelProviderData.?organizationName ?? '')
var hasCountry = length(modelProviderData.?countryCode ?? '') == 2
var hasIndustry = contains(['technology', 'finance', 'healthcare', 'education', 'retail', 'manufacturing', 'government', 'media', 'other'], modelProviderData.?industry ?? '')
var validAttestation = !hasAnthropic || (acceptAnthropicTerms && hasOrganization && hasCountry && hasIndustry)
  ? true
  : fail('Anthropic deployments require explicit Marketplace authorization and valid customer attestation.')

resource account 'Microsoft.CognitiveServices/accounts@2025-06-01' existing = {
  name: accountName
}

@batchSize(1)
resource models 'Microsoft.CognitiveServices/accounts/deployments@2025-10-01-preview' = [
  for deployment in deployments: if (validAttestation) {
    parent: account
    name: deployment.name
    sku: deployment.?sku ?? { name: 'GlobalStandard', capacity: 10 }
    properties: union(deployment.properties, deployment.properties.model.format == 'Anthropic'
      ? {
          modelProviderData: modelProviderData
        }
      : {})
  }
]

output validation_result bool = validAttestation
