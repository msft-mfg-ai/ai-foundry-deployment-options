import json
import os
from pathlib import Path
import shutil
import subprocess
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "preprovision-list-foundry-models.ps1"
PWSH = shutil.which("pwsh")


@unittest.skipUnless(PWSH, "PowerShell is not installed")
class FoundryDiscoveryPowerShellTests(unittest.TestCase):
    def test_foundry_instance_returns_only_data_and_displays_deployments(self):
        command = r"""
$ast = [System.Management.Automation.Language.Parser]::ParseFile($env:DISCOVERY_SCRIPT, [ref]$null, [ref]$null)
$functions = $ast.FindAll({ param($node) $node -is [System.Management.Automation.Language.FunctionDefinitionAst] }, $false)
foreach ($function in $functions) { Invoke-Expression $function.Extent.Text }
$script:UseColor = $false
function az {
  $global:LASTEXITCODE = 0
  if ($args -contains 'show') {
    return '{"endpoint":"https://example.test","location":"eastus2"}'
  }
  if ($args -contains 'table') {
    return 'Name  Model', 'chat  gpt-4o'
  }
  $deployments = @(for ($i = 1; $i -le [int]$env:DEPLOYMENT_COUNT; $i++) {
    @{modelName = "chat-$i"; modelCatalogName = 'gpt-4o'; modelVersion = '2024-05-13'; modelFormat = 'OpenAI'; skuName = 'Standard'; skuCapacity = 10}
  })
  return ConvertTo-Json -InputObject $deployments -Compress
}
$result = @(Get-FoundryInstance '/subscriptions/sub/resourceGroups/rg/providers/Microsoft.CognitiveServices/accounts/example' 6>&1)
$messages = @($result | Where-Object { $_ -is [System.Management.Automation.InformationRecord] } | ForEach-Object { $_.ToString() })
$data = @($result | Where-Object { $_ -isnot [System.Management.Automation.InformationRecord] })
ConvertTo-Json -InputObject @{data = $data; messages = $messages} -Depth 8 -Compress
"""
        for count in (0, 1, 2):
            with self.subTest(count=count):
                result = subprocess.run(
                    [PWSH, "-NoProfile", "-NonInteractive", "-Command", command],
                    env={**os.environ, "DISCOVERY_SCRIPT": str(SCRIPT), "DEPLOYMENT_COUNT": str(count)},
                    text=True,
                    capture_output=True,
                    check=True,
                )
                output = json.loads(result.stdout)
                self.assertEqual(len(output["data"]), 1)
                instance = output["data"][0]
                self.assertEqual(instance["name"], "example")
                self.assertEqual(instance["_depCount"], count)
                self.assertEqual(len(instance["deployments"]), count)
                if count:
                    self.assertEqual(instance["deployments"][0]["skuName"], "Standard")
                    self.assertTrue(any("chat  gpt-4o" in line for line in output["messages"]))
                else:
                    self.assertTrue(any("No deployments found" in line for line in output["messages"]))


if __name__ == "__main__":
    unittest.main()
