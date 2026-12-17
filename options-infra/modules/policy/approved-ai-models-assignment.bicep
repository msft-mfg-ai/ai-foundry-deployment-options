param assignmentName string = 'approved-ai-models'
param allowedAssetIds array
param displayName string = 'Only approved AI models can be deployed'
param description string = ''

@allowed([
  'Default'
  'DoNotEnforce'
])
param enforcementMode string = 'Default'

resource assignment 'Microsoft.Authorization/policyAssignments@2024-04-01' = {
  name: assignmentName
  properties: {
    policyDefinitionId: '/providers/Microsoft.Authorization/policyDefinitions/aafe3651-cb78-4f68-9f81-e7e41509110f'
    definitionVersion: '1.*.*'
    displayName: displayName
    description: description
    enforcementMode: enforcementMode
    parameters: {
      allowedAssetIds: {
        value: allowedAssetIds
      }
      effect: {
        value: 'Deny'
      }
    }
  }
}

output assignmentId string = assignment.id
