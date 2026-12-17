param displayName string
param location string = resourceGroup().location
param workspaceResourceId string
param serializedData string
param tags object = {}

resource workbook 'Microsoft.Insights/workbooks@2023-06-01' = {
  name: guid(resourceGroup().id, displayName)
  location: location
  kind: 'shared'
  tags: union(tags, {
    'hidden-title': displayName
  })
  properties: {
    displayName: displayName
    serializedData: serializedData
    version: '1.0'
    sourceId: workspaceResourceId
    category: 'workbook'
  }
}

output resourceId string = workbook.id
