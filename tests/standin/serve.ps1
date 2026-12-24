# Puts the simulated SAP GUI where a real one is found: into Windows' table of running programs, under the name SAPGUI.
# Needs a process of its own, started with -MTA. It ends when its standard input is closed.
$app = & (Join-Path $PSScriptRoot 'standin.ps1')
$place = [StandIn.Running]::Add('SAPGUI', $app)
[Console]::Out.WriteLine('ready')
[void][Console]::In.ReadToEnd()
[StandIn.Running]::Remove($place)
