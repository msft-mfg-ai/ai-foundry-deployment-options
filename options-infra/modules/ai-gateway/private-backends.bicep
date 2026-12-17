import { privateBackendType } from 'types.bicep'

param location string = resourceGroup().location
param tags object = {}
param vnetResourceId string
param subnetResourceId string
param backends privateBackendType[]

var zoneNames = union(map(backends, backend => backend.dnsZoneName), [])
resource zones 'Microsoft.Network/privateDnsZones@2024-06-01' = [
  for zoneName in zoneNames: {
    name: zoneName
    location: 'global'
    tags: tags
  }
]
resource links 'Microsoft.Network/privateDnsZones/virtualNetworkLinks@2024-06-01' = [
  for (zoneName, i) in zoneNames: {
    parent: zones[i]
    name: 'native-gateway-${uniqueString(vnetResourceId)}'
    location: 'global'
    properties: {
      registrationEnabled: false
      virtualNetwork: {
        id: vnetResourceId
      }
    }
  }
]

module endpoints '../networking/private-endpoint.bicep' = [
  for backend in backends: {
    name: 'mcp-pe-${uniqueString(backend.resourceId)}'
    params: {
      location: location
      tags: tags
      privateEndpointName: 'mcp-pe-${uniqueString(backend.resourceId)}'
      subnetId: subnetResourceId
      targetResourceId: backend.resourceId
      groupIds: [backend.groupId]
      zoneConfigs: [
        {
          name: backend.dnsZoneName
          privateDnsZoneId: resourceId('Microsoft.Network/privateDnsZones', backend.dnsZoneName)
        }
      ]
    }
    dependsOn: [zones, links]
  }
]
