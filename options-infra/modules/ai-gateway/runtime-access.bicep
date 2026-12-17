param gatewayName string
param principalId string
@allowed(['ServicePrincipal', 'User'])
param principalType string = 'ServicePrincipal'

#disable-next-line BCP081
resource gateway 'Microsoft.ApiManagement/aigateways@2026-09-01-preview' existing = {
  name: gatewayName
}
var roleId = 'caad7a21-134e-43f4-a550-c5ffc17e051c'
resource access 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: gateway
  name: guid(gateway.id, principalId, roleId)
  properties: {
    principalId: principalId
    principalType: principalType
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleId)
  }
}
