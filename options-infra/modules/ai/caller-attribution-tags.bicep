param accountName string
param existingTags object
param allowedTags object

resource account 'Microsoft.CognitiveServices/accounts@2025-06-01' existing = {
  name: accountName
}

resource tags 'Microsoft.Resources/tags@2021-04-01' = {
  name: 'default'
  scope: account
  properties: {
    tags: union(existingTags, allowedTags)
  }
}
