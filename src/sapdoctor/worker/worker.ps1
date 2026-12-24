<#
The part of SAP Doctor that talks to SAP GUI, through SAP GUI Scripting.

  SAP GUI on the same PC   the agent starts this script; requests and answers are lines on standard input and output
  SAP GUI over RDP         you start it inside the remote desktop with start-worker.cmd; requests and answers are signed
                           files in a folder of your PC that the remote desktop can see

It reads any SAP window. It types and presses only in windows that it opened itself.
Written for Windows PowerShell 5.1, which is part of Windows. It installs nothing.
#>
param(
    [string]$Folder = '',        # the shared folder; empty: standard input and output
    [string]$StandIn = ''        # tests only: a script that returns a simulated SAP GUI
)
Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'

$Version = '0.9.6'              # changes only when this file does
$Read = [Reflection.BindingFlags]'InvokeMethod, GetProperty'
$Write = [Reflection.BindingFlags]'SetProperty'
$Utf8 = New-Object System.Text.UTF8Encoding $false
$Mine = @{}                      # windows this script opened: key -> run, last use, hold
$MostWindows = 6                 # SAP's usual limit per logon; one more would raise a popup in the user's window
$Keys = 0, 2, 3, 8, 11, 12, 15, 81, 82
$App = $null                     # SAP GUI's scripting engine, once it is found
$Held = @{}                      # files on the shared drive that stay open
$Again = $false                  # start-worker.cmd starts a renewed worker again
$Way = 'ElementAt'               # how this version of SAP GUI hands out the elements of a collection

# ---------------------------------------------------------------- problems
function New-Problem([string]$Code, [string]$Text) {
    $problem = New-Object System.Exception $Text
    $problem.Data['code'] = $Code
    return $problem
}

function Get-Cause([Exception]$Exception) {
    while ($Exception.InnerException -and -not $Exception.Data.Contains('code')) { $Exception = $Exception.InnerException }
    $code = if ($Exception.Data.Contains('code')) { [string]$Exception.Data['code'] } else { 'SAP_GUI' }
    return @{ code = $code; text = $Exception.Message }
}

# ---------------------------------------------------------------- SAP GUI objects
function Get-Sap($Object, [string]$Member, [object[]]$With = $null) {
    # A property or the result of a method. SAP GUI's objects are late bound, so PowerShell's own dot does not reach them.
    if ($null -eq $Object) { throw (New-Problem 'NOT_ON_SCREEN' "There is nothing to read $Member from.") }
    $type = if ([Runtime.InteropServices.Marshal]::IsComObject($Object)) { [System.__ComObject] } else { $Object.GetType() }
    return , $type.InvokeMember($Member, $Read, $null, $Object, $With)
}

function Set-Sap($Object, [string]$Member, $Value) {
    $type = if ([Runtime.InteropServices.Marshal]::IsComObject($Object)) { [System.__ComObject] } else { $Object.GetType() }
    [void]$type.InvokeMember($Member, $Write, $null, $Object, @($Value))
}

function Invoke-Sap($Object, [string]$Method, [object[]]$With = $null) { [void](Get-Sap $Object $Method $With) }

function Get-Text($Object, [string]$Member = 'Text') {
    try { return [string](Get-Sap $Object $Member) } catch { return '' }
}

function Test-Sap($Object, [string]$Member) {
    try { return [bool](Get-Sap $Object $Member) } catch { return $false }
}

function Get-Element($All, [int]$At) {
    # SAP GUI versions differ in the way they allow: a method with one of two names, or the default member.
    try { return , (Get-Sap $All $script:Way @($At)) }
    catch {
        $problem = $_
        foreach ($other in @('ElementAt', 'Item', '[DISPID=0]' | Where-Object { $_ -ne $script:Way })) {
            $one = $null
            try { $one = Get-Sap $All ([string]$other) @($At) } catch { continue }
            $script:Way = [string]$other
            return , $one
        }
        throw $problem
    }
}

function Get-Items($Object, [string]$Member = 'Children') {
    $list = New-Object System.Collections.ArrayList
    $all = $null
    try { $all = Get-Sap $Object $Member } catch { $all = $null }
    if ($null -ne $all) {
        $count = [int](Get-Sap $all 'Count')
        for ($i = 0; $i -lt $count; $i++) { [void]$list.Add((Get-Element $all $i)) }
    }
    return , $list
}

function Get-Choice($Combo) {
    # The key of the chosen entry. Some dropdown lists give out only its text, such as the grouping in transaction BP.
    $key = Get-Text $Combo 'Key'
    $text = if ($key) { '' } else { Get-Text $Combo 'Value' }
    if ($text.Trim()) {
        foreach ($entry in (Get-Items $Combo 'Entries')) { if ((Get-Text $entry 'Value') -ceq $text) { return (Get-Text $entry 'Key').Trim() } }
    }
    return $key.Trim()
}

function Set-Choice($Combo, [string]$Key) {
    try { Set-Sap $Combo 'Key' $Key }
    catch {
        $problem = $_
        foreach ($entry in (Get-Items $Combo 'Entries')) {
            if ((Get-Text $entry 'Key') -ceq $Key) { Set-Sap $Combo 'Value' (Get-Text $entry 'Value'); return }
        }
        throw $problem
    }
}

function Get-ShortId($Object) { return ([string](Get-Sap $Object 'Id')) -replace '^/app/con\[\d+\]/ses\[\d+\]/', '' }

function Find-Control($Session, [string]$Id) { return , (Get-Sap $Session 'FindById' @($Id, $false)) }

function Get-Control($Session, [string]$Id) {
    $control = Find-Control $Session $Id
    if ($null -eq $control) { throw (New-Problem 'NOT_ON_SCREEN' "$Id is not on the screen.") }
    return , $control
}

# ---------------------------------------------------------------- windows
function Get-App {
    if ($StandIn) { return , $script:Pretended }
    # Asked for only once, because SAP Logon may show the user a warning each time. It is gone when SAP Logon was closed.
    if ($null -ne $script:App -and (Get-Text $script:App 'MajorVersion')) { return , $script:App }
    $script:App = $null
    $gui = $null
    try { $gui = [Microsoft.VisualBasic.Interaction]::GetObject('SAPGUI') } catch { $gui = $null }
    if ($null -eq $gui) { throw (New-Problem 'NO_SAP_GUI' 'SAP Logon is not running here.') }
    $app = Get-Sap $gui 'GetScriptingEngine'
    if ($null -eq $app) {
        throw (New-Problem 'SCRIPTING_OFF' 'Scripting is switched off in SAP GUI (Options, Accessibility & Scripting, Scripting).')
    }
    $script:App = $app
    return , $app
}

function Wait-Ready($Session, [int]$Seconds = 900) {
    $until = (Get-Date).AddSeconds($Seconds)
    while ([bool](Get-Sap $Session 'Busy')) {
        if ((Get-Date) -gt $until) { throw (New-Problem 'BUSY' 'SAP is still working in this window.') }
        Start-Sleep -Milliseconds 50
    }
}

function Get-Place($Connection) { return ([string](Get-Sap $Connection 'Id')) -replace '^/app/', '' }

function Get-Key([string]$Place, $Session) {
    # The name of a window. Its handle tells it from an older one with the same number. A busy window answers nothing.
    for ($i = 0; [bool](Get-Sap $Session 'Busy'); $i++) {
        if ($i -ge 5) { return '' }
        Start-Sleep -Milliseconds 100
    }
    return "$Place/$([int](Get-Sap (Get-Sap $Session 'Info') 'SessionNumber'))/$(Get-Text (Get-Control $Session 'wnd[0]') 'Handle')"
}

function Get-Facts([string]$Place, $Session) {
    # What a window is and where it stands.
    $facts = [ordered]@{ key = (Get-Key $Place $Session); connection = $Place; busy = $true }
    if (-not $facts.key) { return $facts }
    $info = Get-Sap $Session 'Info'
    $facts.busy = $false
    $facts.number = [int](Get-Sap $info 'SessionNumber')
    foreach ($pair in ('system', 'SystemName'), ('client', 'Client'), ('user', 'User'), ('language', 'Language'),
        ('transaction', 'Transaction'), ('program', 'Program'), ('screen', 'ScreenNumber')) {
        $facts[$pair[0]] = (Get-Text $info $pair[1]).Trim()
    }
    $facts.title = Get-Text (Get-Control $Session 'wnd[0]')
    $facts.mine = $Mine.ContainsKey($facts.key)
    $facts.look_only = Test-Sap $info 'ScriptingModeReadOnly'
    return $facts
}

function Get-AllWindows {
    # Every window with its session object, and what stands in the way of the others.
    $found = New-Object System.Collections.ArrayList
    $notes = New-Object System.Collections.ArrayList
    foreach ($connection in (Get-Items (Get-App))) {
        if (Test-Sap $connection 'DisabledByServer') {
            [void]$notes.Add("Scripting is switched off on the server of '$(Get-Text $connection 'Description')'.")
            continue
        }
        $place = Get-Place $connection
        foreach ($session in (Get-Items $connection)) { [void]$found.Add(@{ session = $session; facts = (Get-Facts $place $session) }) }
    }
    return @{ windows = $found; notes = $notes }
}

function Get-WindowList {
    $all = Get-AllWindows
    $list = New-Object System.Collections.ArrayList
    foreach ($w in $all.windows) { [void]$list.Add($w.facts) }
    return @{ windows = $list; notes = $all.notes }
}

function Find-Window([string]$Key) {
    $busy = $false
    foreach ($connection in (Get-Items (Get-App))) {
        $place = Get-Place $connection
        if (-not $Key.StartsWith("$place/")) { continue }
        foreach ($session in (Get-Items $connection)) {
            $found = Get-Key $place $session
            if ($found -eq $Key) { return @{ connection = $connection; session = $session; place = $place } }
            if (-not $found) { $busy = $true }
        }
    }
    if ($busy) { throw (New-Problem 'BUSY' 'SAP is still working in a window.') }
    [void]$Mine.Remove($Key)
    throw (New-Problem 'WINDOW_GONE' 'This SAP window is not open any more.')
}

function Use-Window([string]$Key) {
    if (-not $Mine.ContainsKey($Key)) { throw (New-Problem 'NOT_MY_WINDOW' 'SAP Doctor works only in a window that it opened itself.') }
    $session = (Find-Window $Key).session
    $Mine[$Key].used = Get-Date
    return , $session
}

function Open-Window([string]$From, [string]$Run) {
    # A window of our own on the same logon. The user's windows are left as they are.
    $source = Find-Window $From
    $askable = New-Object System.Collections.ArrayList             # one with a popup comes last: it may not open another one
    foreach ($w in (Get-AllWindows).windows) {
        if ($w.facts.busy -or $w.facts.connection -ne $source.place) { continue }
        $old = $Mine[[string]$w.facts.key]
        if ($old -and -not $old.hold -and ($old.run -eq $Run -or $old.used -lt (Get-Date).AddMinutes(-15))) {
            $old.run = $Run
            $old.used = Get-Date
            return $w.facts
        }
        if ((Get-Items $w.session).Count -gt 1) { [void]$askable.Add($w.session) } else { $askable.Insert(0, $w.session) }
    }
    $before = @{}
    foreach ($s in (Get-Items $source.connection)) { $before[[string](Get-Sap $s 'Id')] = $true }
    if ($before.Count -ge $MostWindows) {
        throw (New-Problem 'TOO_MANY_WINDOWS' "All $MostWindows SAP windows of this logon are open. Close one that you do not need.")
    }
    foreach ($session in $askable) {
        try { Invoke-Sap $session 'CreateSession' } catch { continue }
        for ($i = 0; $i -lt 150; $i++) {
            Start-Sleep -Milliseconds 100
            foreach ($s in (Get-Items $source.connection)) {
                if ($before.ContainsKey([string](Get-Sap $s 'Id')) -or [bool](Get-Sap $s 'Busy')) { continue }
                $facts = Get-Facts $source.place $s
                if (-not $facts.key -or -not $facts.transaction) { continue }
                $Mine[$facts.key] = @{ run = $Run; used = Get-Date; hold = $false }
                $facts.mine = $true
                return $facts
            }
        }
    }
    throw (New-Problem 'NO_NEW_WINDOW' ('SAP did not open another window. If your SAP window shows a popup, open a second window ' +
            'without one. If many windows are open, close one.'))
}

function Close-Window([string]$Key) {
    $session = Use-Window $Key
    $w = Find-Window $Key
    if ((Get-Items $w.connection).Count -lt 2) { return @{ closed = $false } }          # the last window would log the user off
    # First back to the menu, because closing a window in the middle of a transaction can leave SAP GUI waiting for an answer.
    try { Close-Popups $session; Invoke-Sap $session 'EndTransaction'; Wait-Ready $session 20 } catch { $w.left = $false }
    Invoke-Sap $w.connection 'CloseSession' @([string](Get-Sap $session 'Id'))
    [void]$Mine.Remove($Key)
    return @{ closed = $true }
}

# ---------------------------------------------------------------- reading a screen
function Close-Ours {
    foreach ($key in @($Mine.Keys)) { if (-not $Mine[$key].hold) { try { [void](Close-Window $key) } catch { continue } } }
}

function Read-Status($Session) {
    $bar = Find-Control $Session 'wnd[0]/sbar'
    $out = [ordered]@{ type = ''; class = ''; number = ''; text = ''; values = (New-Object System.Collections.ArrayList) }
    if ($null -eq $bar) { return $out }
    $out.type = Get-Text $bar 'MessageType'
    $out.text = (Get-Text $bar).Trim()
    if ($out.type -or $out.text) {
        $out.class = (Get-Text $bar 'MessageId').Trim()
        $out.number = (Get-Text $bar 'MessageNumber').Trim()
        for ($i = 0; $i -lt 4; $i++) {
            try { [void]$out.values.Add(([string](Get-Sap $bar 'MessageParameter' @($i))).Trim()) } catch { break }
        }
    }
    return $out
}

function Read-State($Session) {
    $info = Get-Sap $Session 'Info'
    $windows = New-Object System.Collections.ArrayList
    foreach ($w in (Get-Items $Session)) { [void]$windows.Add([ordered]@{ id = (Get-ShortId $w); title = (Get-Text $w) }) }
    return [ordered]@{
        system = (Get-Text $info 'SystemName').Trim(); client = (Get-Text $info 'Client').Trim(); user = (Get-Text $info 'User').Trim()
        transaction = (Get-Text $info 'Transaction').Trim(); program = (Get-Text $info 'Program').Trim()
        screen = (Get-Text $info 'ScreenNumber').Trim(); windows = $windows; status = (Read-Status $Session)
    }
}

function Read-Cell($Cell, [string]$Kind) {
    if ($Kind -eq 'chk' -or $Kind -eq 'rad') { if (Test-Sap $Cell 'Selected') { return 'X' } else { return '' } }
    if ($Kind -eq 'cmb') { return (Get-Choice $Cell) }
    return (Get-Text $Cell).TrimEnd()
}

function Get-ColumnCell($Table, [int]$Column, [int]$Seen) {
    # A cell that tells what a column is. The first line does not always have one: SE16N shows no input for the client.
    for ($r = 0; $r -lt [Math]::Min($Seen, 4); $r++) {
        try { $cell = Get-Sap $Table 'GetCell' @($r, $Column) } catch { $cell = $null }
        if ($null -ne $cell) { return , $cell }
    }
    return $null
}

function Read-TableControl($Table, [string]$Id, [int]$MostRows) {
    # A table that is part of the screen. Only the rows that are visible can be read; scrolling changes the screen.
    $out = [ordered]@{ id = $Id; rows = [int](Get-Sap $Table 'RowCount'); seen = [int](Get-Sap $Table 'VisibleRowCount'); top = 0
        columns = (New-Object System.Collections.ArrayList); cells = (New-Object System.Collections.ArrayList) }
    try { $out.top = [int](Get-Sap (Get-Sap $Table 'VerticalScrollbar') 'Position') } catch { $out.top = 0 }
    $c = 0
    foreach ($column in (Get-Items $Table 'Columns')) {
        $first = Get-ColumnCell $Table $c $out.seen
        if ($null -ne $first) {
            $last = (Get-ShortId $first) -replace '^.*/', ''
            [void]$out.columns.Add([ordered]@{ at = $c; kind = ($last -creplace '^([a-z]+).*$', '$1'); name = (Get-Text $first 'Name')
                    title = (Get-Text $column 'Title'); input = (Test-Sap $first 'Changeable') })
        }
        $c++
    }
    for ($r = 0; $r -lt [Math]::Min($out.seen, $MostRows); $r++) {
        $row = New-Object System.Collections.ArrayList
        foreach ($column in $out.columns) {
            $cell = $null
            try { $cell = Get-Sap $Table 'GetCell' @($r, $column.at) } catch { $cell = $null }
            if ($null -eq $cell) { [void]$row.Add($null) } else { [void]$row.Add((Read-Cell $cell $column.kind)) }
        }
        if (-not @($row | Where-Object { $null -ne $_ }).Count) { break }                  # behind the last line
        [void]$out.cells.Add($row)
    }
    return $out
}

function Read-Tools($Shell, [string]$Prefix, [string]$Id, $Buttons) {
    # The buttons of a list or of a toolbar inside the screen.
    $count = 0
    try { $count = [int](Get-Sap $Shell "${Prefix}Count") } catch { return }
    $get = "Get$Prefix"
    for ($i = 0; $i -lt $count; $i++) {
        try {
            $text = [string](Get-Sap $Shell "${get}Text" @($i))
            $tip = [string](Get-Sap $Shell "${get}Tooltip" @($i))
            if (($text -or $tip) -and [bool](Get-Sap $Shell "${get}Enabled" @($i))) {
                [void]$Buttons.Add([ordered]@{ id = $Id; tool = [string](Get-Sap $Shell "${get}Id" @($i)); text = $text; tip = $tip })
            }
        }
        catch { continue }
    }
}

function Get-Top($Shell) {
    # The first row that is visible now.
    try { return [Math]::Max(0, [int](Get-Sap $Shell 'FirstVisibleRow')) } catch { return 0 }
}

function Read-ListShell($Shell, [string]$Id, [int]$First, [int]$Count, $Columns, [bool]$Titles) {
    # An ALV list. Rows outside the visible part are loaded by moving the list to them.
    $total = [int](Get-Sap $Shell 'RowCount')
    $all = @(); foreach ($name in (Get-Items $Shell 'ColumnOrder')) { $all += [string]$name }
    $wanted = $all; if ($Columns) { $wanted = @($Columns) }
    $missing = @($wanted | Where-Object { $all -notcontains $_ })
    if ($missing.Count) { return [ordered]@{ id = $Id; rows = $total; missing = $missing; all_columns = $all } }
    $out = [ordered]@{ id = $Id; rows = $total; first = $First; columns = $wanted; cells = (New-Object System.Collections.ArrayList) }
    if ($Titles) {
        $names = New-Object System.Collections.ArrayList
        foreach ($name in $wanted) { try { [void]$names.Add([string](Get-Sap $Shell 'GetDisplayedColumnTitle' @($name))) } catch { [void]$names.Add('') } }
        $out.titles = $names
    }
    $page = 1; try { $page = [Math]::Max(1, [int](Get-Sap $Shell 'VisibleRowCount')) } catch { $page = 1 }
    $was = Get-Top $Shell
    $top = $was
    for ($r = $First; $r -lt [Math]::Min($total, $First + $Count); $r++) {
        if (($r - $First) % $page -eq 0 -and $r -ne $top) { try { Set-Sap $Shell 'FirstVisibleRow' $r; $top = $r } catch { $top = $r } }
        $row = New-Object System.Collections.ArrayList
        foreach ($name in $wanted) { [void]$row.Add([string](Get-Sap $Shell 'GetCellValue' @($r, $name))) }
        [void]$out.cells.Add($row)
    }
    if ($top -ne $was) { try { Set-Sap $Shell 'FirstVisibleRow' $was } catch { $top = $was } }
    return $out
}

function Get-TreeColumns($Tree) {
    # Only a column tree (type 2) has them. There a node's texts are items with the name of the column.
    $names = @()
    if ((Get-Text $Tree 'GetTreeType') -eq '2') { foreach ($name in (Get-Items $Tree 'GetColumnNames')) { $names += [string]$name } }
    return , $names
}

function Read-TreeShell($Tree, [string]$Id, [int]$Most) {
    $out = [ordered]@{ id = $Id; nodes = (New-Object System.Collections.ArrayList); total = 0 }
    $columns = Get-TreeColumns $Tree
    $keys = Get-Items $Tree 'GetAllNodeKeys'
    $out.total = $keys.Count
    foreach ($key in $keys) {
        if ($out.nodes.Count -ge $Most) { break }
        $key = [string]$key
        $texts = @()
        try { $texts += [string](Get-Sap $Tree 'GetNodeTextByKey' @($key)) } catch { $texts = @() }
        foreach ($name in $columns) { try { $texts += [string](Get-Sap $Tree 'GetItemText' @($key, $name)) } catch { continue } }
        if (-not $columns.Count) { foreach ($n in '1', '2', '3') { try { $texts += [string](Get-Sap $Tree 'GetItemText' @($key, $n)) } catch { break } } }
        $node = [ordered]@{ key = $key; text = ((@($texts | Where-Object { $_ -and $_.Trim() } | Select-Object -Unique)) -join ' | ') }
        try { if ([bool](Get-Sap $Tree 'IsFolder' @($key))) { $node.folder = $true; $node.open = [bool](Get-Sap $Tree 'IsFolderExpanded' @($key)) } } catch { $node.folder = $false }
        try { $node.level = [int](Get-Sap $Tree 'GetHierarchyLevel' @($key)) } catch { $node.level = 0 }
        [void]$out.nodes.Add($node)
    }
    return $out
}

function Read-WebPage($Shell) {
    # The old browser control hands out its text. The new one (Edge) does not, so its text is read the way a screen reader does.
    $text = ''
    try { $text = [string](Get-Sap (Get-Sap (Get-Sap (Get-Sap $Shell 'BrowserHandle') 'Document') 'body') 'innerText') } catch { }
    if ($text.Trim() -or $StandIn) { return $text }
    try { return Read-Aloud ([int64](Get-Sap $Shell 'Handle')) } catch { return '' }
}

function Read-Aloud([int64]$Handle) {
    if (-not $Handle) { return '' }
    Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
    $page = [Windows.Automation.AutomationElement]::FromHandle([IntPtr]$Handle)
    $words = New-Object System.Windows.Automation.PropertyCondition ([Windows.Automation.AutomationElement]::ControlTypeProperty), ([Windows.Automation.ControlType]::Text)
    foreach ($try in 1..4) {                                       # the browser prepares its text only once somebody asks for it
        $found = @($page.FindAll([Windows.Automation.TreeScope]::Descendants, $words) | ForEach-Object { $_.Current.Name } | Where-Object { $_.Trim() })
        if ($found.Count) { return $found -join "`n" }
        Start-Sleep -Milliseconds 300
    }
    return ''
}

function Read-Shell($Shell, [string]$Id, $Out, $Limits) {
    $kind = Get-Text $Shell 'SubType'
    switch ($kind) {
        'GridView' {
            [void]$Out.lists.Add((Read-ListShell $Shell $Id (Get-Top $Shell) $Limits.rows $null $true))
            Read-Tools $Shell 'ToolbarButton' $Id $Out.buttons
        }
        'Tree' { [void]$Out.trees.Add((Read-TreeShell $Shell $Id $Limits.nodes)) }
        'Toolbar' { Read-Tools $Shell 'Button' $Id $Out.buttons }
        'TextEdit' {
            $text = Get-Text $Shell
            [void]$Out.texts.Add([ordered]@{ id = $Id; text = $text.Substring(0, [Math]::Min($text.Length, $Limits.text)); input = (Test-Sap $Shell 'Changeable') })
        }
        'AbapEditor' {
            $lines = New-Object System.Collections.ArrayList
            try {
                $count = [Math]::Min([int](Get-Sap $Shell 'GetLineCount'), 400)
                for ($i = 0; $i -lt $count; $i++) { [void]$lines.Add([string](Get-Sap $Shell 'GetLineText' @($i))) }
            }
            catch { [void]$lines.Add((Get-Text $Shell)) }
            [void]$Out.texts.Add([ordered]@{ id = $Id; text = ($lines -join "`n"); input = $false })
        }
        'HTMLViewer' {
            $text = (Read-WebPage $Shell).Trim()
            if ($text) { [void]$Out.texts.Add([ordered]@{ id = $Id; text = $text.Substring(0, [Math]::Min($text.Length, $Limits.text)); input = $false }) }
            else { [void]$Out.unread.Add('web page') }
        }
        default {
            $children = Get-Items $Shell
            foreach ($child in $children) { Read-Part $child $Out $Limits 0 }
            if (-not $children.Count -and $kind -and $kind -ne 'Splitter') { [void]$Out.unread.Add($kind) }
        }
    }
}

function Read-Part($Part, $Out, $Limits, [int]$Depth) {
    # One control of a screen, with everything inside it. SAP's own id says what kind of control it is.
    if ($Out.controls.Count -ge $Limits.controls) { $Out.cut = $true; return }
    $id = Get-ShortId $Part
    $last = $id.Substring($id.LastIndexOf('/') + 1)
    $kind = $last -creplace '^(okcd|ctxt|txt|pwd|lbl|btn|chk|rad|cmb|tabp|tabs|tbl|shellcont|shell|sbar|titl|mbar)?.*$', '$1'
    switch -CaseSensitive ($kind) {
        { $_ -in 'okcd', 'sbar', 'titl', 'mbar' } { return }
        'btn' {
            if (Test-Sap $Part 'Changeable') {
                [void]$Out.buttons.Add([ordered]@{ id = $id; tool = ''; text = (Get-Text $Part); tip = (Get-Text $Part 'Tooltip') })
            }
            return
        }
        'lbl' { [void]$Out.controls.Add([ordered]@{ id = $id; kind = $kind; text = (Get-Text $Part) }); return }
        'pwd' { [void]$Out.controls.Add([ordered]@{ id = $id; kind = $kind; text = '' }); return }
        { $_ -in 'txt', 'ctxt', 'chk', 'rad', 'cmb' } {
            $one = [ordered]@{ id = $id; kind = $kind; text = (Get-Text $Part); input = (Test-Sap $Part 'Changeable'); tip = (Get-Text $Part 'Tooltip') }
            if ($kind -eq 'chk' -or $kind -eq 'rad') { $one.on = Test-Sap $Part 'Selected' }
            if ($kind -eq 'cmb') { $one.key = Get-Choice $Part }
            if ($one.input -and -not $one.text.Trim('_', ' ', '?')) { $one.need = Test-Sap $Part 'Required' }
            if ($kind -ne 'chk' -and $kind -ne 'rad' -and $last -notmatch '\]$') {
                try { $one.label = Get-Text (Get-Sap $Part 'LeftLabel') } catch { $one.label = '' }
            }
            [void]$Out.controls.Add($one)
            return
        }
        'tbl' { [void]$Out.tables.Add((Read-TableControl $Part $id $Limits.rows)); return }
        'tabs' {
            $open = ''; try { $open = Get-ShortId (Get-Sap $Part 'SelectedTab') } catch { $open = '' }
            foreach ($tab in (Get-Items $Part)) {
                $tid = Get-ShortId $tab
                [void]$Out.tabs.Add([ordered]@{ id = $tid; text = (Get-Text $tab); on = ($tid -eq $open) })
                if ($tid -eq $open) { foreach ($child in (Get-Items $tab)) { Read-Part $child $Out $Limits ($Depth + 1) } }
            }
            return
        }
        'shell' { Read-Shell $Part $id $Out $Limits; return }
    }
    if ($Depth -gt 40) { $Out.cut = $true; return }
    foreach ($child in (Get-Items $Part)) { Read-Part $child $Out $Limits ($Depth + 1) }
    if ($last -eq 'usr') {
        try {
            $bar = Get-Sap $Part 'VerticalScrollbar'
            if ([int](Get-Sap $bar 'Maximum') -gt 0) { $Out.scroll = [ordered]@{ at = [int](Get-Sap $bar 'Position'); most = [int](Get-Sap $bar 'Maximum') } }
        }
        catch { $Out.scroll = $null }
    }
}

function Read-Menu($Menu, [string]$Path, $List) {
    foreach ($item in (Get-Items $Menu)) {
        $text = (Get-Text $item).Trim()
        if (-not $text -or $List.Count -ge 400) { continue }
        $below = Get-Items $item
        $full = if ($Path) { "$Path > $text" } else { $text }
        if ($below.Count) { Read-Menu $item $full $List }
        elseif (Test-Sap $item 'Changeable') { [void]$List.Add([ordered]@{ id = (Get-ShortId $item); text = $full }) }
    }
}

function Read-Screen($Session, $Wish) {
    $limits = @{ rows = 25; nodes = 120; text = 6000; controls = 1500 }
    foreach ($name in @($limits.Keys)) { if ($Wish -and $Wish[$name]) { $limits[$name] = [int]$Wish[$name] } }
    $state = Read-State $Session
    $state.parts = New-Object System.Collections.ArrayList
    $windows = Get-Items $Session
    foreach ($w in $windows) {
        $out = [ordered]@{ id = (Get-ShortId $w); title = (Get-Text $w); dialog = ''; cut = $false; scroll = $null }
        foreach ($name in 'controls', 'buttons', 'tabs', 'tables', 'lists', 'trees', 'texts', 'menus', 'unread') { $out[$name] = New-Object System.Collections.ArrayList }
        if ($out.id -ne 'wnd[0]' -and (Test-Sap $w 'IsPopupDialog')) { $out.dialog = Get-Text $w 'PopupDialogText' }
        foreach ($child in (Get-Items $w)) { Read-Part $child $out $limits 0 }
        if ($Wish -and $Wish['menus'] -and $out.id -eq 'wnd[0]') {
            $bar = Find-Control $Session 'wnd[0]/mbar'
            if ($null -ne $bar) { Read-Menu $bar '' $out.menus }
        }
        [void]$state.parts.Add($out)
    }
    return $state
}

# ---------------------------------------------------------------- acting, only in our own window
function Close-Popups($Session) {
    for ($i = 0; $i -lt 4; $i++) {
        $windows = Get-Items $Session
        if ($windows.Count -lt 2) { return }
        try { Invoke-Sap $windows[$windows.Count - 1] 'SendVKey' @(12) } catch { break }
        Wait-Ready $Session
    }
    if ((Get-Items $Session).Count -gt 1) { throw (New-Problem 'POPUP' 'An SAP popup in the window of SAP Doctor does not close.') }
}

function Start-Code($Session, [string]$Code) {
    if ($Code -notmatch '^[A-Za-z0-9_/]{1,20}$') { throw (New-Problem 'BAD_CODE' "'$Code' is not a transaction code.") }
    Close-Popups $Session
    Invoke-Sap $Session 'StartTransaction' @($Code)
    Wait-Ready $Session
}

function Test-Same($Control, $Step) {
    # The button must still be the one that was seen when the step was planned.
    foreach ($pair in ('text', 'Text'), ('tip', 'Tooltip')) {
        if ($Step.ContainsKey($pair[0]) -and (Get-Text $Control $pair[1]) -ne [string]$Step[$pair[0]]) {
            throw (New-Problem 'SCREEN_CHANGED' "The button is now '$(Get-Text $Control)', not '$($Step['text'])'.")
        }
    }
}

function Assert-Input($Control, [string]$Id) {
    if ($Id -match '/(okcd|pwd)[^/]*$') { throw (New-Problem 'NOT_ALLOWED' 'Passwords and commands are never typed.') }
    if (-not (Test-Sap $Control 'Changeable')) { throw (New-Problem 'NO_INPUT' "$Id does not take a value.") }
}

function Invoke-Step($Session, $Step) {
    $id = [string]$Step['id']
    switch ([string]$Step['do']) {
        'goto' { Start-Code $Session ([string]$Step['code']); return @{} }
        'leave' { Close-Popups $Session; Invoke-Sap $Session 'EndTransaction'; return @{} }
        'key' {
            $key = [int]$Step['key']
            if ($Keys -notcontains $key) { throw (New-Problem 'NOT_ALLOWED' "Key $key is not used.") }
            Invoke-Sap (Get-Control $Session ([string]$Step['window'])) 'SendVKey' @($key)
            return @{}
        }
        'type' {
            $c = Get-Control $Session $id
            Assert-Input $c $id
            $was = Get-Text $c
            Set-Sap $c 'Text' ([string]$Step['text'])
            return @{ was = $was; now = (Get-Text $c) }
        }
        'tick' {
            $c = Get-Control $Session $id
            Assert-Input $c $id
            $was = Test-Sap $c 'Selected'
            Set-Sap $c 'Selected' ([bool]$Step['on'])
            return @{ was = $was; now = (Test-Sap $c 'Selected') }
        }
        'choose' {
            $c = Get-Control $Session $id
            Assert-Input $c $id
            $was = Get-Choice $c
            Set-Choice $c ([string]$Step['key'])
            return @{ was = $was; now = (Get-Choice $c) }
        }
        'choices' {
            $list = New-Object System.Collections.ArrayList
            foreach ($entry in (Get-Items (Get-Control $Session $id) 'Entries')) {
                [void]$list.Add([ordered]@{ key = (Get-Text $entry 'Key'); text = (Get-Text $entry 'Value') })
            }
            return @{ choices = $list }
        }
        'pick' { Invoke-Sap (Get-Control $Session $id) 'Select'; return @{} }              # an option, a tab or a menu entry
        'press' {
            $c = Get-Control $Session $id
            Test-Same $c $Step
            Invoke-Sap $c 'Press'
            return @{}
        }
        'focus' { Invoke-Sap (Get-Control $Session $id) 'SetFocus'; return @{} }
        'write' {
            $c = Get-Control $Session $id
            if (-not (Test-Sap $c 'Changeable')) { throw (New-Problem 'NO_INPUT' 'This text cannot be changed.') }
            Set-Sap $c 'Text' ([string]$Step['text'])
            return @{ now = (Get-Text $c) }
        }
        'scroll' {
            $c = Get-Control $Session $id
            Set-Sap (Get-Sap $c 'VerticalScrollbar') 'Position' ([int]$Step['to'])
            Wait-Ready $Session
            return @{ now = [int](Get-Sap (Get-Sap (Get-Control $Session $id) 'VerticalScrollbar') 'Position') }
        }
        'row' {
            $row = Get-Sap (Get-Control $Session $id) 'GetAbsoluteRow' @([int]$Step['row'])
            Set-Sap $row 'Selected' ([bool]$Step['on'])
            return @{}
        }
        'cell' {
            $list = Get-Control $Session $id
            $row = [int]$Step['row']; $column = [string]$Step['column']
            switch ([string]$Step['act']) {
                'open' { Invoke-Sap $list 'SetCurrentCell' @($row, $column); Invoke-Sap $list 'DoubleClickCurrentCell' }
                'click' { Invoke-Sap $list 'SetCurrentCell' @($row, $column); Invoke-Sap $list 'ClickCurrentCell' }
                'select' { Set-Sap $list 'SelectedRows' "$row" }
                'type' {
                    if (-not [bool](Get-Sap $list 'GetCellChangeable' @($row, $column))) { throw (New-Problem 'NO_INPUT' "$column in row $row does not take a value.") }
                    $was = [string](Get-Sap $list 'GetCellValue' @($row, $column))
                    Invoke-Sap $list 'ModifyCell' @($row, $column, [string]$Step['text'])
                    return @{ was = $was; now = [string](Get-Sap $list 'GetCellValue' @($row, $column)) }
                }
                'enter' { Invoke-Sap $list 'PressEnter' }
                default { throw (New-Problem 'UNKNOWN_STEP' "cell $($Step['act'])") }
            }
            return @{}
        }
        'tool' {
            $c = Get-Control $Session $id
            if ((Get-Text $c 'SubType') -eq 'GridView') { Invoke-Sap $c 'PressToolbarButton' @([string]$Step['tool']) }
            else { Invoke-Sap $c 'PressButton' @([string]$Step['tool']) }
            return @{}
        }
        'node' {
            $tree = Get-Control $Session $id
            $key = [string]$Step['key']
            switch ([string]$Step['act']) {
                'expand' { Invoke-Sap $tree 'ExpandNode' @($key) }
                'select' { Invoke-Sap $tree 'SelectNode' @($key) }
                'open' {
                    # A column tree, as in a view cluster, takes a double click only on an item of the node.
                    $columns = Get-TreeColumns $tree
                    if ($columns.Count) { Invoke-Sap $tree 'SelectItem' @($key, $columns[0]); Invoke-Sap $tree 'DoubleClickItem' @($key, $columns[0]) }
                    else { Invoke-Sap $tree 'SelectNode' @($key); Invoke-Sap $tree 'DoubleClickNode' @($key) }
                }
                default { throw (New-Problem 'UNKNOWN_STEP' "node $($Step['act'])") }
            }
            return @{}
        }
        'list' {
            return Read-ListShell (Get-Control $Session $id) $id ([int]$Step['first']) ([int]$Step['count']) $Step['columns'] $false
        }
        default { throw (New-Problem 'UNKNOWN_STEP' "'$($Step['do'])' is not a step.") }
    }
}

function Invoke-Steps([string]$Key, $Arguments) {
    # Runs steps one after the other and stops at the first one that SAP answers with an error or a popup.
    $session = Use-Window $Key
    Wait-Ready $session
    $done = New-Object System.Collections.ArrayList
    $out = [ordered]@{ done = $done; stopped = ''; problem = $null }
    $before = Read-State $session
    $when = $Arguments['when']
    if ($when) {
        foreach ($name in 'transaction', 'program', 'screen') {
            if ($when.ContainsKey($name) -and [string]$when[$name] -ne $before[$name]) { throw (New-Problem 'SCREEN_CHANGED' 'The SAP window shows another screen now.') }
        }
        if ($when.ContainsKey('windows') -and [int]$when['windows'] -ne $before.windows.Count) { throw (New-Problem 'SCREEN_CHANGED' 'A popup was opened or closed in the SAP window.') }
    }
    $count = $before.windows.Count
    $steps = @($Arguments['steps'])
    $script:Acted = $true
    for ($i = 0; $i -lt $steps.Count; $i++) {
        $step = $steps[$i]
        try { [void]$done.Add((Invoke-Step $session $step)) }
        catch { $out.problem = Get-Cause $_.Exception; $out.stopped = 'problem'; break }
        Wait-Ready $session
        if ($step['do'] -in 'type', 'tick', 'choose', 'choices', 'focus', 'list', 'write') { continue }
        if ($i -lt $steps.Count - 1) {
            $now = Read-State $session
            if ($now.windows.Count -gt $count) { $out.stopped = 'popup'; break }
            if ($now.status.type -cin 'E', 'A', 'X') { $out.stopped = 'message'; break }
            $count = $now.windows.Count
        }
    }
    if ($Arguments['look']) { $out.screen = Read-Screen $session $Arguments['look'] } else { $out.screen = Read-State $session }
    return $out
}

# ---------------------------------------------------------------- reading a table with SE16N
function Find-Part($Part, [string]$Pattern, [int]$Depth = 0) {
    if ((Get-ShortId $Part) -match $Pattern) { return , $Part }
    if ($Depth -lt 12) {
        foreach ($child in (Get-Items $Part)) {
            $hit = Find-Part $child $Pattern ($Depth + 1)
            if ($null -ne $hit) { return , $hit }
        }
    }
    return $null
}

function Find-List($Part, [int]$Depth = 0) {
    $id = Get-ShortId $Part
    if ($id -match '/shell$' -and (Get-Text $Part 'SubType') -eq 'GridView') { return , $Part }
    if ($id -match '/(tbar\[\d\]|mbar|sbar|titl)$' -or $Depth -gt 12) { return $null }
    foreach ($child in (Get-Items $Part)) {
        $hit = Find-List $child ($Depth + 1)
        if ($null -ne $hit) { return , $hit }
    }
    return $null
}

function Get-FieldList($Session) {
    # SE16N's list of fields, and what tells whether it belongs to another table than before.
    $out = @{ table = (Get-Text (Get-Control $Session 'wnd[0]/usr/ctxtGD-TAB')).Trim(); fields = ''; grid = $null; at = @{} }
    $out.grid = Find-Part (Get-Control $Session 'wnd[0]/usr') '/tbl[^/]*SELFIELDS_TC$'
    if ($null -eq $out.grid) { return $out }
    $seen = [int](Get-Sap $out.grid 'VisibleRowCount')
    for ($c = 0; $c -lt (Get-Items $out.grid 'Columns').Count; $c++) {
        $cell = Get-ColumnCell $out.grid $c $seen
        if ($null -ne $cell) { $out.at[((Get-Text $cell 'Name') -replace '^.*-', '')] = $c }
    }
    if (-not $out.at.ContainsKey('FIELDNAME')) { return $out }
    $names = for ($r = 0; $r -lt $seen; $r++) { try { (Get-Text (Get-Sap $out.grid 'GetCell' @($r, $out.at['FIELDNAME']))).Trim('_', ' ') } catch { break } }
    $names = ($names -join ' ').Trim()
    if ($names) { $out.fields = "$names $(Get-Text $out.grid 'RowCount') $(Get-Text (Find-Control $Session 'wnd[0]/usr/txtGD_TABL_TEXT'))" }
    return $out
}

function Read-Table([string]$Key, $Arguments) {
    # One read: open the table, fill the filters, run it, return the rows. Everything is looked up on the live screen.
    $session = Use-Window $Key
    $table = [string]$Arguments['table']
    $code = [string]$Arguments['transaction']
    $stop = { param($Reason, $State) return [ordered]@{ problem = $Reason; screen = $State } }
    Start-Code $session $code                                      # a fresh start has no filters from the last read
    $state = Read-State $session
    if ($state.transaction -ne $code -or $state.windows.Count -gt 1) { return & $stop 'NOT_OPEN' $state }
    $name = Find-Control $session 'wnd[0]/usr/ctxtGD-TAB'
    if ($null -eq $name) { return & $stop 'NOT_OPEN' $state }
    $before = Get-FieldList $session                               # SE16N starts with the table of the last time
    Set-Sap $name 'Text' $table
    Invoke-Sap (Get-Control $session 'wnd[0]') 'SendVKey' @(0)
    Wait-Ready $session
    $state = Read-State $session
    if ($state.windows.Count -gt 1) { return & $stop 'POPUP' $state }
    if ($state.status.type -cin 'E', 'A') { return & $stop 'TABLE_NOT_SHOWN' $state }
    $list = Get-FieldList $session
    if (-not $list.fields -or ($before.table -ne $table -and $list.fields -ceq $before.fields)) { return & $stop 'TABLE_NOT_SHOWN' $state }
    $limit = 500
    $most = Find-Control $session 'wnd[0]/usr/txtGD-MAX_LINES'
    if ($null -ne $most) {
        try { if (Test-Sap $most 'Changeable') { Set-Sap $most 'Text' ([string]$Arguments['hits']) } } catch { $limit = 500 }
        $digits = (Get-Text $most) -replace '\D', ''
        if ($digits) { $limit = [int]$digits }
    }

    $grid = $list.grid
    $gridId = Get-ShortId $grid
    $at = $list.at
    if (-not ($at.ContainsKey('FIELDNAME') -and $at.ContainsKey('LOW'))) { return & $stop 'NO_FIELDS' $state }

    $open = @{}
    foreach ($f in @($Arguments['filters'])) { $open[[string]$f['field']] = $f }
    $names = New-Object System.Collections.ArrayList
    $locked = New-Object System.Collections.ArrayList
    $typed = 0
    $position = 0
    while ($open.Count) {
        $seen = [int](Get-Sap $grid 'VisibleRowCount')
        $end = $false
        for ($r = 0; $r -lt $seen -and $open.Count; $r++) {
            $field = ''
            try { $field = (Get-Text (Get-Sap $grid 'GetCell' @($r, $at['FIELDNAME']))).Trim('_', ' ') } catch { $field = '' }
            if (-not $field) { $end = $true; break }
            if (-not $names.Contains($field)) { [void]$names.Add($field) }
            if (-not $open.ContainsKey($field)) { continue }
            $filter = $open[$field]
            $open.Remove($field)
            $low = $null
            try { $low = Get-Sap $grid 'GetCell' @($r, $at['LOW']) } catch { $low = $null }
            if ($null -eq $low -or -not (Test-Sap $low 'Changeable')) { [void]$locked.Add($field); continue }
            Set-Sap $low 'Text' ([string]$filter['low'])
            if ((Get-Text $low).Trim('_', ' ') -ne ([string]$filter['low']).Trim('_', ' ')) { throw (New-Problem 'VALUE_CUT' "SAP took '$(Get-Text $low)' instead of '$($filter['low'])' for $field.") }
            if ([string]$filter['high']) { Set-Sap (Get-Sap $grid 'GetCell' @($r, $at['HIGH'])) 'Text' ([string]$filter['high']) }
            $typed++
        }
        if ($end -or -not $open.Count) { break }
        $bar = Get-Sap $grid 'VerticalScrollbar'
        $next = [Math]::Min($position + $seen, [int](Get-Sap $bar 'Maximum'))
        if ($next -le $position) { break }
        Set-Sap $bar 'Position' $next
        Wait-Ready $session
        $grid = Get-Control $session $gridId                       # the old object is not valid after a round trip
        $now = [int](Get-Sap (Get-Sap $grid 'VerticalScrollbar') 'Position')
        if ($now -le $position) { break }
        $position = $now
    }
    if ($open.Count) {
        $out = & $stop 'NO_SUCH_FIELD' (Read-State $session)
        $out.missing = @($open.Keys)
        $out.fields = $names
        return $out
    }
    if (-not $typed) {
        $out = & $stop 'FILTER_LOCKED' (Read-State $session)
        $out.locked = $locked
        return $out
    }

    Invoke-Sap (Get-Control $session 'wnd[0]') 'SendVKey' @(8)
    Wait-Ready $session
    $state = Read-State $session
    if ($state.windows.Count -gt 1) { return & $stop 'POPUP' $state }
    $out = [ordered]@{ problem = ''; screen = $state; locked = $locked; limit = $limit; total = 0; columns = @(); cells = @() }
    $list = Find-List (Get-Control $session 'wnd[0]')
    if ($null -eq $list) {
        if ($state.status.class -ne 'WUSL' -or $state.status.number -ne '002') { $out.problem = 'NOT_RUN' }      # WUSL 002: no values found
        return $out
    }
    $rows = Read-ListShell $list (Get-ShortId $list) 0 ([int]$Arguments['rows']) $Arguments['columns'] $false
    if ($rows.Contains('missing')) { $out.problem = 'NO_SUCH_FIELD'; $out.missing = $rows.missing; $out.fields = $rows.all_columns; return $out }
    $out.total = $rows.rows; $out.columns = $rows.columns; $out.cells = $rows.cells
    return $out
}

function Get-Picture([string]$Key) {
    $session = (Find-Window $Key).session
    $windows = Get-Items $session
    $file = [IO.Path]::GetTempPath() + 'sap-doctor-' + [guid]::NewGuid().ToString('N') + '.png'
    try {
        Invoke-Sap $windows[$windows.Count - 1] 'HardCopy' @($file, 2)
        return @{ png = [Convert]::ToBase64String([IO.File]::ReadAllBytes($file)) }
    }
    finally { if ([IO.File]::Exists($file)) { [IO.File]::Delete($file) } }
}

function Get-Greeting {
    $out = [ordered]@{ version = $Version; powershell = $PSVersionTable.PSVersion.ToString(); sap_gui = ''; problem = $null }
    try {
        $app = Get-App
        $out.sap_gui = "$(Get-Text $app 'MajorVersion').$(Get-Text $app 'MinorVersion').$(Get-Text $app 'Patchlevel')"
    }
    catch { $out.problem = Get-Cause $_.Exception }
    return $out
}

# ---------------------------------------------------------------- requests
function Invoke-Request($Request) {
    $a = $Request['args']
    $key = [string]$a['window']
    $script:Acted = $false
    $answer = [ordered]@{ run = $Request['run']; n = $Request['n']; ok = $true; result = $null; problem = $null; acted = $false }
    try {
        $answer.result = switch ([string]$Request['op']) {
            'hello' { Get-Greeting }
            'windows' { Get-WindowList }
            'open' { Open-Window ([string]$a['from']) ([string]$Request['run']) }
            'close' { Close-Window $key }
            'hold' { [void](Use-Window $key); $Mine[$key].hold = [bool]$a['on']; @{} }
            'look' { Read-Screen (Find-Window $key).session $a['wish'] }
            'steps' { Invoke-Steps $key $a }
            'table' { Read-Table $key $a }
            'picture' { Get-Picture $key }
            'restart' { Close-Ours; $script:Again = $true; @{} }
            default { throw (New-Problem 'UNKNOWN_REQUEST' "This worker does not know '$($Request['op'])'. Update it.") }
        }
    }
    catch {
        $answer.ok = $false
        $answer.acted = $script:Acted                              # steps had begun, so SAP may have done something
        $answer.problem = Get-Cause $_.Exception
    }
    return $answer
}

function ConvertTo-Plain($Value) {
    # The parts of a JSON request as hashtables and arrays, the same in every PowerShell version.
    if ($Value -is [System.Management.Automation.PSCustomObject]) {
        $out = @{}
        foreach ($p in $Value.PSObject.Properties) { $out[$p.Name] = ConvertTo-Plain $p.Value }
        return $out
    }
    if ($Value -is [System.Collections.IEnumerable] -and $Value -isnot [string]) {
        $list = @(foreach ($v in $Value) { ConvertTo-Plain $v })
        return , $list
    }
    return $Value
}

function ConvertTo-JsonText([string]$Text) {
    if ($Text -notmatch '[\x00-\x1f"\\]') { return '"' + $Text + '"' }
    $escape = { param($m) '\u{0:x4}' -f [int][char]$m.Value }
    return '"' + [regex]::Replace($Text, '[\x00-\x1f"\\]', $escape) + '"'
}

function Add-Json($Value, [Text.StringBuilder]$Out) {
    # ConvertTo-Json differs between PowerShell versions in how it writes lists, and it is slow in 5.1.
    if ($null -eq $Value) { [void]$Out.Append('null') }
    elseif ($Value -is [string]) { [void]$Out.Append((ConvertTo-JsonText $Value)) }
    elseif ($Value -is [bool]) { [void]$Out.Append($(if ($Value) { 'true' } else { 'false' })) }
    elseif ($Value -is [int] -or $Value -is [long]) { [void]$Out.Append($Value.ToString([Globalization.CultureInfo]::InvariantCulture)) }
    elseif ($Value -is [System.Collections.IDictionary]) {
        $next = '{'
        foreach ($key in @($Value.Keys)) {
            [void]$Out.Append($next).Append((ConvertTo-JsonText $key)).Append(':')
            Add-Json $Value[$key] $Out
            $next = ','
        }
        [void]$Out.Append($(if ($next -eq '{') { '{}' } else { '}' }))
    }
    elseif ($Value -is [System.Collections.IEnumerable]) {
        $next = '['
        foreach ($one in $Value) {
            [void]$Out.Append($next)
            if ($one -is [string]) { [void]$Out.Append((ConvertTo-JsonText $one)) } else { Add-Json $one $Out }
            $next = ','
        }
        [void]$Out.Append($(if ($next -eq '[') { '[]' } else { ']' }))
    }
    else { [void]$Out.Append((ConvertTo-JsonText ([string]$Value))) }
}

function ConvertTo-Line($Value) {
    $out = New-Object System.Text.StringBuilder
    Add-Json $Value $out
    return $out.ToString()
}

function Get-Mac([string]$Text) {
    $hmac = New-Object System.Security.Cryptography.HMACSHA256 (, $script:Pairing)
    try { return ([BitConverter]::ToString($hmac.ComputeHash($Utf8.GetBytes($Text))) -replace '-', '').ToLowerInvariant() } finally { $hmac.Dispose() }
}

function Get-Held([string]$Path, [string]$Access) {
    # Opening a file on a redirected drive takes more than a second, but using an open one less than a tenth. So they stay open.
    if (-not $Held[$Path]) {
        $mode = if ($Access -eq 'Read') { 'Open' } else { 'OpenOrCreate' }
        $Held[$Path] = New-Object IO.FileStream $Path, $mode, $Access, 'ReadWrite, Delete', 1
    }
    $Held[$Path].Position = 0
    return , $Held[$Path]
}

function Close-Held([string]$Path) {
    # The next use opens the file again, for example after the remote desktop was connected again.
    $file = $Held[$Path]
    $Held.Remove($Path)
    if ($file) { try { $file.Dispose() } catch { return } }
}

function Read-Held([string]$Path) {
    try {
        $file = Get-Held $Path 'Read'
        $all = New-Object IO.MemoryStream
        $part = New-Object byte[] 65536
        do { $count = $file.Read($part, 0, $part.Length); $all.Write($part, 0, $count) } while ($count -eq $part.Length)
        return $Utf8.GetString($all.ToArray())
    }
    catch { Close-Held $Path; return '' }
}

function Open-Signed([string]$Text) {
    # First line: signature. Second line: content. What follows is left over from a longer text.
    # Half-written text has no valid signature and is read again later.
    $lines = $Text.Split([char[]]"`n", 3)
    if ($lines.Count -lt 3 -or (Get-Mac $lines[1]) -cne $lines[0]) { return $null }
    return ConvertTo-Plain (ConvertFrom-Json $lines[1])
}

function Write-Signed([string]$Path, $Value) {
    # Files on a redirected drive are only ever written, never renamed or deleted: both take seconds to be seen there.
    $content = ConvertTo-Line $Value
    $bytes = $Utf8.GetBytes((Get-Mac $content) + "`n" + $content + "`n")       # in one piece, because every call takes its time there
    for ($i = 1; $true; $i++) {
        try {
            $file = Get-Held $Path 'Write'
            $file.Write($bytes, 0, $bytes.Length)
            $file.Flush()
            return
        }
        catch { Close-Held $Path; if ($i -ge 600) { throw } }      # in use, or the remote desktop is connecting again
        Start-Sleep -Milliseconds 200
    }
}

function Get-Pairing {
    # The code is asked once and then kept for this Windows user, encrypted by Windows.
    $keep = Join-Path $env:LOCALAPPDATA 'sap-doctor\pairing.txt'
    $code = ''
    if ([IO.File]::Exists($keep)) {
        try {
            $secret = ConvertTo-SecureString ([IO.File]::ReadAllText($keep).Trim())
            $code = (New-Object System.Net.NetworkCredential '', $secret).Password
        }
        catch { $code = '' }
    }
    $known = Join-Path $Folder 'code-check.txt'                    # lets a wrong or old code be noticed here at once
    while ($true) {
        if ($code) {
            $script:Pairing = [Security.Cryptography.SHA256]::Create().ComputeHash($Utf8.GetBytes('sap-doctor ' + ($code -replace '[^A-Z0-9]', '')))
            if ([IO.File]::ReadAllText($known).Trim() -ceq (Get-Mac 'sap-doctor')) { break }
            Write-Host 'This code does not fit.'
        }
        $code = (Read-Host 'Pairing code (shown by "sap-doctor setup" on your PC)').Trim().ToUpperInvariant()
    }
    try {
        [void][IO.Directory]::CreateDirectory((Split-Path $keep))
        [IO.File]::WriteAllText($keep, (ConvertFrom-SecureString (ConvertTo-SecureString $code -AsPlainText -Force)))
    }
    catch { Write-Host 'Windows could not keep the code. You will be asked for it again next time.' }
}

function Start-Folder {
    if (-not [IO.File]::Exists((Join-Path $Folder 'code-check.txt'))) {
        Write-Host "This is not SAP Doctor's shared folder: $Folder"
        Write-Host 'Run "sap-doctor setup" on your PC first, then start this file from the folder that it shows.'
        exit 1
    }
    Get-Pairing
    $me = [guid]::NewGuid().ToString('N')
    Write-Signed (Join-Path $Folder 'worker.txt') @{ worker = $me; version = $Version }
    Write-Host "SAP Doctor worker $Version is ready. Leave this window open while you use SAP Doctor. Ctrl+C ends it."
    $request, $taken, $reply = @('request.txt', 'taken.txt', 'answer.txt' | ForEach-Object { Join-Path $Folder $_ })
    $handled = @{}
    $quiet = 0
    $before = ''
    $turn = 0
    $opened = [Diagnostics.Stopwatch]::StartNew()
    while ($true) {
        $text = Read-Held $request
        $r = if ($text -cne $before) { Open-Signed $text }
        if ($r) { $before = $text }
        if ($r -and $r['worker'] -eq $me -and (-not $handled.ContainsKey($r['run']) -or [int]$r['n'] -gt $handled[$r['run']])) {
            $handled[$r['run']] = [int]$r['n']
            $quiet = 0
            try {
                Write-Signed $taken @{ run = $r['run']; n = $r['n'] }
                # In the title, because a click into the window stops everything that writes into it.
                $Host.UI.RawUI.WindowTitle = "SAP Doctor  {0:HH:mm:ss}  {1} {2}" -f (Get-Date), $r['op'], [string]$r['args']['table']
                $clock = [Diagnostics.Stopwatch]::StartNew()
                $answer = Invoke-Request $r
                $answer.ms = [int]$clock.ElapsedMilliseconds
                Write-Signed $reply $answer
                if ($Again) { exit 7 }
            }
            catch { Write-Host "An answer did not reach your PC: $((Get-Cause $_.Exception).text)" }
        }
        else {
            $quiet++
            if ($opened.Elapsed.TotalSeconds -gt 10) {
                # One after the other is opened again while there is nothing to do, in case somebody deleted it meanwhile.
                $path = @($request, $taken, $reply)[$turn++ % 3]
                Close-Held $path
                try { [void](Get-Held $path $(if ($path -eq $request) { 'Read' } else { 'Write' })) } catch { Close-Held $path }
                $opened.Restart()
            }
            Start-Sleep -Milliseconds $(if ($quiet -lt 1200) { 100 } else { 500 })
        }
    }
}

function Start-Pipe {
    $in = New-Object IO.StreamReader ([Console]::OpenStandardInput()), $Utf8
    $out = New-Object IO.StreamWriter ([Console]::OpenStandardOutput()), $Utf8
    $out.AutoFlush = $true
    while ($null -ne ($line = $in.ReadLine())) {
        if (-not $line.Trim()) { continue }
        $r = ConvertTo-Plain (ConvertFrom-Json $line)
        if ($r['op'] -eq 'bye') { break }
        $out.WriteLine((ConvertTo-Line (Invoke-Request $r)))
    }
    Close-Ours
}

if (-not $StandIn) { Add-Type -AssemblyName Microsoft.VisualBasic }
if ($StandIn) { $Pretended = & $StandIn }
if ($Folder) { Start-Folder } else { Start-Pipe }
