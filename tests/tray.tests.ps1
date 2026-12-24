# Prueft die reinen Funktionen aus tray.ps1, ohne Icon, Fenster oder Netz.
# Laeuft ohne Pester: pwsh -File tests/tray.tests.ps1 (oder powershell.exe -File ...)
$ErrorActionPreference = 'Stop'
$trayPath = Join-Path (Split-Path $PSScriptRoot -Parent) 'tray.ps1'
$tokens = $null; $parseErrors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile($trayPath, [ref]$tokens, [ref]$parseErrors)
if ($parseErrors) { $parseErrors | ForEach-Object { Write-Host $_ }; exit 1 }

# Nur die Funktionsdefinitionen laden - das Skript selbst wuerde das Tray-Icon starten.
$ast.FindAll({ param($node) $node -is [System.Management.Automation.Language.FunctionDefinitionAst] }, $false) |
    ForEach-Object { . ([scriptblock]::Create($_.Extent.Text)) }

$script:failed = 0; $script:count = 0
function Assert-Equal($expected, $actual, [string]$name) {
    $script:count++
    if ("$expected" -ceq "$actual") { return }
    $script:failed++
    Write-Host "FEHLER ${name}: erwartet '$expected', erhalten '$actual'"
}

# Der Zuschlag von 5 s faengt die Laufzeit bis zum Aufruf ab; aufgerundet wird auf volle Minuten.
function Countdown([double]$minutes) { Get-CountdownText ([DateTimeOffset]::Now.AddMinutes($minutes).AddSeconds(-5)) }
Assert-Equal 'noch 40m' (Countdown 40) 'unter einer Stunde'
Assert-Equal 'noch 1h 40m' (Countdown 100) 'Stunden werden abgeschnitten, nicht gerundet'
Assert-Equal 'noch 4h 59m' (Countdown 299) 'kurz vor fuenf Stunden'
Assert-Equal 'noch 1h 0m' (Countdown 60) 'volle Stunde'
Assert-Equal 'noch 6T 23h' (Countdown (7 * 1440 - 30)) 'Tage'
Assert-Equal 'faellig' (Get-CountdownText ([DateTimeOffset]::Now.AddMinutes(-1))) 'abgelaufen'

function Age([double]$minutes) { Get-AgeText ([DateTimeOffset]::Now.AddMinutes(-$minutes).AddSeconds(-5)) }
Assert-Equal '' (Age 5) 'frische Daten ohne Hinweis'
Assert-Equal '' (Get-AgeText $null) 'unbekanntes Alter'
Assert-Equal 'Stand: vor 45 Min.' (Age 45) 'Minuten'
Assert-Equal 'Stand: vor 1 Std.' (Age 119) 'Stunden'
Assert-Equal 'Stand: vor 2 Tg.' (Age (3 * 1440 - 10)) 'Tage'

$claudeJsonPath = Join-Path ([System.IO.Path]::GetTempPath()) "claude-tray-test-$PID.json"
try {
    Assert-Equal 'no-data' (Get-ClaudeUsage).Status 'Datei fehlt'

    # Derselbe Projektpfad in zwei Schreibweisen: genau daran scheiterte das Einlesen.
    $fetched = [DateTimeOffset]::Now.AddHours(-2).ToUnixTimeMilliseconds()
    [System.IO.File]::WriteAllText($claudeJsonPath, @"
{"projects":{"C:/Dev/x":{"a":1},"c:/dev/x":{"a":2}},"cachedUsageUtilization":{"fetchedAtMs":$fetched,
"utilization":{"five_hour":{"utilization":12.4,"resets_at":"2030-01-01T10:00:00+00:00"},"seven_day":{"utilization":81.6,"resets_at":"2030-01-05T10:00:00+00:00"}}}}
"@)
    $usage = Get-ClaudeUsage
    Assert-Equal 'ok' $usage.Status "Schluessel, die sich nur in der Schreibweise unterscheiden ($($usage.Message))"
    Assert-Equal 82 (Get-MainPct $usage) 'Wochenwert gerundet'
    Assert-Equal 'Stand: vor 2 Std.' (Get-AgeText $usage.FetchedAt) 'Alter aus fetchedAtMs'
    Assert-Equal 1893492000 ([DateTimeOffset]$usage.SessionReset).ToUnixTimeSeconds() 'Reset-Zeit mit Zeitzone'

    [System.IO.File]::WriteAllText($claudeJsonPath, '{"projects":{}}')
    Assert-Equal 'no-data' (Get-ClaudeUsage).Status 'noch keine Nutzungsdaten'
    [System.IO.File]::WriteAllText($claudeJsonPath, '{"cachedUsage')
    $broken = Get-ClaudeUsage
    Assert-Equal 'error' $broken.Status 'halb geschriebene Datei'
} finally {
    Remove-Item $claudeJsonPath -ErrorAction SilentlyContinue
}

$merged = Merge-Usage $usage $broken
Assert-Equal 'ok' $merged.Status 'letzte Werte bleiben bei einem Aussetzer stehen'
Assert-Equal $broken.Message $merged.LastError 'der Fehler wird genannt'
Assert-Equal '' $usage.LastError 'das Original bleibt unveraendert'
Assert-Equal '' (Merge-Usage $merged $usage).LastError 'nach Erfolg ist der Fehler weg'
Assert-Equal 'expired' (Merge-Usage $usage ([PSCustomObject]@{ Status = 'expired' })).Status 'Abmeldung wird nicht verdeckt'
Assert-Equal 'error' (Merge-Usage ([PSCustomObject]@{ Status = 'loading' }) $broken).Status 'Fehler beim ersten Laden'

Assert-Equal '' (Get-FlooredPct $null) 'fehlendes Fenster ist nicht 0 %'
Assert-Equal 41 (Get-FlooredPct 41.9) 'abgerundet'
Assert-Equal 30 (Get-MainPct ([PSCustomObject]@{ Status = 'ok'; SessionPct = 30; WeeklyPct = $null })) 'Tarif ohne Wochenfenster'
Assert-Equal '' (Get-MainPct ([PSCustomObject]@{ Status = 'expired' })) 'kein Wert ohne Daten'

$payload = [Convert]::ToBase64String([System.Text.Encoding]::UTF8.GetBytes('{"exp":1893456000,"n":"a?>~"}')).TrimEnd('=').Replace('+', '-').Replace('/', '_')
Assert-Equal 1893456000 (Get-JwtExpiry "x.$payload.y").ToUnixTimeSeconds() 'Ablauf aus dem Token'
Assert-Equal '' (Get-JwtExpiry 'kein-jwt') 'kaputtes Token'

if ($env:OS -eq 'Windows_NT') {
    # Nur unter Windows: das Popup fuer jeden Zustand wirklich aufbauen (ohne es anzuzeigen).
    Add-Type -AssemblyName System.Windows.Forms, System.Drawing
    $grayColor = [System.Drawing.Color]::Gray
    function Get-PopupText {
        $popup = New-UsagePopup
        try {
            $labels = @($popup.Controls | Where-Object { $_ -is [System.Windows.Forms.Label] })
            foreach ($label in $labels) {
                if ($label.Right -gt $popup.Width) { throw "Text ragt aus dem Popup: $($label.Text)" }
                if ($label.Bottom -gt $popup.Height) { throw "Popup zu niedrig fuer: $($label.Text)" }
            }
            ($labels | ForEach-Object { $_.Text }) -join '|'
        } finally { $popup.Dispose() }
    }
    $codex = [PSCustomObject]@{ Status = 'ok'; SessionPct = 41; SessionReset = 1893492000; WeeklyPct = $null; WeeklyReset = $null; FetchedAt = [DateTimeOffset]::Now }
    $script:claudeUsage = $merged; $script:codexUsage = $codex
    $text = Get-PopupText
    Assert-Equal $true ($text -like '*Woche (7 Tage) - 82%*Stand: vor 2 Std.*Nicht aktualisiert:*Codex*Session (5h) - 41%*') "Popup mit Werten: $text"
    Assert-Equal 1 ([regex]::Matches($text, 'Woche').Count) 'fehlendes Wochenfenster wird ausgelassen'
    foreach ($status in 'loading', 'no-data', 'no-auth', 'expired', 'error') {
        $script:claudeUsage = [PSCustomObject]@{ Status = $status; Message = 'lange Meldung ' * 20 }
        $script:codexUsage = $script:claudeUsage
        Assert-Equal $true ((Get-PopupText) -like 'Claude Code|*') "Popup im Zustand $status"
        Assert-Equal $grayColor (Get-StatusColor $script:claudeUsage) "Farbe im Zustand $status"
    }
}

if ($script:failed) { Write-Host "$($script:failed) von $($script:count) Pruefungen fehlgeschlagen."; exit 1 }
Write-Host "$($script:count) Pruefungen bestanden (PowerShell $($PSVersionTable.PSVersion))."
