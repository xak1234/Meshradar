<#  flash.ps1 - flash stock Meshtastic firmware onto a Heltec WiFi LoRa 32 V3 (ESP32-S3, 8 MB) over USB.
    Usage:  .\flash.ps1 -Port COM9            (backs up the whole flash first, then erases and writes)
            .\flash.ps1 -Port COM9 -NoBackup
    Needs esptool (pip install esptool). Offsets are read from the release's .mt.json, the same way the
    official device-install script does it. Checksums are checked against the .mt.json before anything is written. #>
param(
    [Parameter(Mandatory)][string]$Port,
    [switch]$NoBackup,
    [int]$Baud = 921600
)
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$meta = Get-ChildItem $here -Filter 'firmware-heltec-v3-*.mt.json' | Select-Object -First 1
if (-not $meta) { throw "No firmware-heltec-v3-*.mt.json in $here" }
$m = Get-Content $meta.FullName -Raw | ConvertFrom-Json
$ver = $m.version

$factory = "firmware-heltec-v3-$ver.factory.bin"
$ota = 'mt-esp32s3-ota.bin'
$fs = "littlefs-heltec-v3-$ver.bin"
$otaOffset = ($m.part | Where-Object subtype -eq 'ota_1').offset
$fsOffset = ($m.part | Where-Object subtype -eq 'spiffs').offset

foreach ($f in $factory, $ota, $fs) {
    $p = Join-Path $here $f
    if (-not (Test-Path $p)) { throw "Missing $f" }
    $want = ($m.files | Where-Object name -eq $f).md5
    $got = (Get-FileHash $p -Algorithm MD5).Hash.ToLower()
    if ($want -and $got -ne $want) { throw "Checksum mismatch on $f (expected $want, got $got)" }
    "checked $f"
}

$esptool = if (Get-Command esptool -ErrorAction SilentlyContinue) { @('esptool') } else { @('python', '-m', 'esptool') }
function Run([string[]]$a) {
    $exe = $esptool[0]; $pre = @($esptool | Select-Object -Skip 1)
    & $exe @pre --port $Port --chip esp32s3 --baud $Baud @a
    if ($LASTEXITCODE -ne 0) { throw "esptool failed: $($a -join ' ')" }
}

"Flashing Meshtastic $ver (Heltec V3) on $Port"
if (-not $NoBackup) {
    $bak = Join-Path $here ("backup-{0:yyyyMMdd-HHmmss}.bin" -f (Get-Date))
    "Backing up the whole 8 MB flash to $bak (about 2 minutes)"
    Run @('read_flash', '0', '0x800000', $bak)
}
Run @('erase_flash')
Run @('write_flash', '0x0', (Join-Path $here $factory), $otaOffset, (Join-Path $here $ota), $fsOffset, (Join-Path $here $fs))
'Done. The radio reboots into Meshtastic. Next: python configure.py --port ' + $Port + ' --region EU_868'
