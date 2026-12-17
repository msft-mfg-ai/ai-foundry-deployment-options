param apimServiceName string
param backendName string
param backendUrl string
param poolName string

resource service 'Microsoft.ApiManagement/service@2024-05-01' existing = {
  name: apimServiceName
}

resource backend 'Microsoft.ApiManagement/service/backends@2024-05-01' = {
  parent: service
  name: backendName
  properties: {
    protocol: 'http'
    url: backendUrl
  }
}

resource pool 'Microsoft.ApiManagement/service/backends@2024-05-01' = {
  parent: service
  name: poolName
  properties: {
    type: 'Pool'
    pool: {
      services: [
        {
          id: backend.id
          priority: 1
          weight: 1
        }
      ]
    }
  }
}
