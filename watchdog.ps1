<#  watchdog.ps1 - periodic health check for the radio and the Meshradar console.
    Meant to run every 10 minutes from Task Scheduler (see README), hidden via hidden.vbs.
    - Console not answering on 127.0.0.1:<port> -> starts it (start-hidden.ps1).
    - Radio not linked, or linked but nothing heard for $QuietMin minutes -> counts as a fault.
    - A fault lasting $AlertAfterMin minutes -> one alert, then one "back" message when it recovers.
      No repeats while it stays down.
    Alerts go to the script named by "alert_script" in config.json. It is called as
        & <alert_script> -Text "<message>" -Source "Meshradar watchdog"
    With no alert_script, alerts are only written to watchdog.log.
    -DryRun logs what it would send without sending. Log: watchdog.log, state: watchdog.state.json. #>
param([switch]$DryRun)
$ErrorActionPreference = 'Continue'
$d = $PSScriptRoot
$stateFile = Join-Path $d 'watchdog.state.json'
$logFile = Join-Path $d 'watchdog.log'
$AlertAfterMin = 25
$QuietMin = 90

$cfg = $null
try { $cfg = Get-Content (Join-Path $d 'config.json') -Raw -ErrorAction Stop | ConvertFrom-Json } catch { }
$Port = if ($cfg -and $cfg.port) { [int]$cfg.port } else { 8791 }
$AlertScript = if ($cfg -and $cfg.alert_script) { [string]$cfg.alert_script } else { $null }

function Log([string]$m) {
    $line = '{0:yyyy-MM-dd HH:mm:ss} {1}' -f (Get-Date), $m
    Add-Content -Path $logFile -Value $line -Encoding UTF8
    $line
}
function Get-ConsoleState {
    try { $raw = & curl.exe -s -m 8 "http://127.0.0.1:$Port/api/state"; if ($raw) { $raw | ConvertFrom-Json } else { $null } } catch { $null }
}
function Send-Alert([string]$text) {
    if ($DryRun) { Log "DRY RUN, would alert: $text"; return }
    if (-not $AlertScript) { Log "ALERT (no alert_script configured): $text"; return }
    try { & $AlertScript -Text $text -Source 'Meshradar watchdog' | Out-Null; Log "alert sent: $text" }
    catch { Log "alert FAILED: $($_.Exception.Message)" }
}

$st = $null
if (Test-Path $stateFile) { try { $st = Get-Content $stateFile -Raw | ConvertFrom-Json } catch { $st = $null } }
if (-not $st) { $st = [pscustomobject]@{ down_since = $null; alerted = $false; reason = ''; radio = '' } }
if (-not ($st.PSObject.Properties.Name -contains 'radio')) { $st | Add-Member -NotePropertyName radio -NotePropertyValue '' }

$s = Get-ConsoleState
if (-not $s) {
    Log 'console not answering, starting it'
    & (Join-Path $d 'start-hidden.ps1') | Out-Null
    Start-Sleep -Seconds 40
    $s = Get-ConsoleState
}
if ($s -and $s.me -and $s.me.long) { $st.radio = [string]$s.me.long }
$radio = if ($st.radio) { "Radio $($st.radio)" } else { 'The radio' }

$now = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
$fault = $null
if (-not $s) {
    $fault = 'The Meshradar console is not running and did not start.'
} elseif (-not $s.connected) {
    $fault = "$radio is not answering at $($s.target)."
} else {
    $heard = if ($s.last_rx) { [double]$s.last_rx } elseif ($s.since) { [double]$s.since } else { $null }
    if ($heard -and ($now - $heard) -gt $QuietMin * 60) {
        $fault = "$radio is linked but has heard nothing on the mesh for $([int](($now - $heard) / 60)) min."
    }
}

if ($fault) {
    if (-not $st.down_since) { $st.down_since = $now; Log "fault: $fault" }
    $mins = [int](($now - [double]$st.down_since) / 60)
    if (-not $st.alerted -and $mins -ge $AlertAfterMin) {
        Send-Alert "$fault Down for about $mins min. Check its screen: dark means no power; lit means look at the Wi-Fi status or switch it off and on."
        $st.alerted = $true
    }
    $st.reason = $fault
} else {
    $lastHeard = if ($s.last_rx) { "$([int](($now - [double]$s.last_rx) / 60)) min ago" } else { 'nothing yet since connect' }
    Log "ok: linked to $($s.target), $($s.counts.nodes) stations, $($s.counts.packets) packets logged, last heard $lastHeard"
    if ($st.alerted) { Send-Alert "$radio is back: linked at $($s.target), $($s.counts.nodes) stations in the register." }
    elseif ($st.down_since) { Log 'recovered before the alert threshold, no alert sent' }
    $st.down_since = $null; $st.alerted = $false; $st.reason = ''
}

$st | ConvertTo-Json | Set-Content -Path $stateFile -Encoding UTF8

# keep the log to the last 3000 lines
try { $lines = Get-Content $logFile; if ($lines.Count -gt 3500) { $lines | Select-Object -Last 3000 | Set-Content $logFile -Encoding UTF8 } } catch { }
