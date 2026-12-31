# Map cabinet keys to file names using the read-only MSI tables.
param([string]$Extracted, [Parameter(ValueFromRemainingArguments)] [string[]]$Tables)
$ErrorActionPreference = 'Stop'
$reader = New-Object -ComObject WindowsInstaller.Installer

foreach ($table in $Tables) {
    $db = $reader.OpenDatabase($table, 0)
    $dirs = @{}
    $view = $db.OpenView('SELECT `Directory`, `Directory_Parent`, `DefaultDir` FROM `Directory`')
    $view.Execute()
    while ($row = $view.Fetch()) {
        $dirs[$row.StringData(1)] = @($row.StringData(2), ($row.StringData(3).Split(':')[0].Split('|')[-1]))
    }
    $view.Close()
    $view = $db.OpenView('SELECT `File`.`File`, `File`.`FileName`, `Component`.`Directory_` FROM `File`, `Component` WHERE `File`.`Component_` = `Component`.`Component`')
    $view.Execute()
    while ($row = $view.Fetch()) {
        $source = Join-Path $Extracted $row.StringData(1)
        if (![IO.File]::Exists($source)) { continue }
        $name = $row.StringData(2).Split('|')[-1]
        if ($name -in 'vctip.exe', 'vcvars64.bat') { continue }
        $folder = ''
        $id = $row.StringData(3)
        while ($id) {
            $id, $part = $dirs[$id]
            if ($part -ne '.') { $folder = "$part/$folder" }
        }
        $dest = switch -Regex ($folder) {
            '/VC/include/(.*)$' { "vc/include/$($Matches[1])" }
            '/VC/(bin|lib)/amd64/(.*)$' { "vc/$($Matches[1])/$($Matches[2])" }
            '/Windows Kits/[^/]+/Include/(?:10.0.10240.0/)?(.*)$' { "sdk/include/$($Matches[1])" }
            '/(um|ucrt)/x64/$' { 'sdk/lib/' }
            '/bin/x64/$' { if ($name -in 'rc.exe','rcdll.dll','mt.exe','midl.exe','midlc.exe') { 'sdk/bin/' } }
        }
        if ($dest) {
            [void][IO.Directory]::CreateDirectory("$PWD/$dest")
            [IO.File]::Copy($source, "$PWD/$dest$name", $true)
        }
    }
    $view.Close()
}
