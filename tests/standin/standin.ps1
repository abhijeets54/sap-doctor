# Returns a simulated SAP GUI. The world comes from the JSON file named in SAP_DOCTOR_WORLD.
# Compiling takes seconds, so the result is kept for the next test.
$source = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'SapGui.cs'))
$sha = [Security.Cryptography.SHA256]::Create().ComputeHash([Text.Encoding]::UTF8.GetBytes($source))
$name = 'sap-doctor-standin-' + $PSVersionTable.PSVersion.Major + '-' + [BitConverter]::ToString($sha, 0, 8).Replace('-', '') + '.dll'
$dll = Join-Path ([IO.Path]::GetTempPath()) $name
if (-not [IO.File]::Exists($dll)) {
    $new = $dll + '.' + $PID
    Add-Type -TypeDefinition $source -OutputAssembly $new
    try { [IO.File]::Move($new, $dll) } catch { [IO.File]::Delete($new) }          # another test was faster
}
Add-Type -Path $dll

function ConvertTo-Table($Value) {
    if ($Value -is [System.Management.Automation.PSCustomObject]) {
        $out = [System.Collections.Hashtable]::new()                # case sensitive, unlike @{}
        foreach ($p in $Value.PSObject.Properties) { $out[$p.Name] = ConvertTo-Table $p.Value }
        return $out
    }
    if ($Value -is [System.Collections.IEnumerable] -and $Value -isnot [string]) {
        $list = @(foreach ($v in $Value) { ConvertTo-Table $v })
        return , $list
    }
    return $Value
}

$world = ConvertTo-Table (ConvertFrom-Json ([IO.File]::ReadAllText($env:SAP_DOCTOR_WORLD)))
return [StandIn.GuiApp]::new([System.Collections.IDictionary]$world)
