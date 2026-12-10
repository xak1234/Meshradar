# start-hidden.ps1 - start the Meshradar console in the background unless it is already running.
$d = $PSScriptRoot
$port = 8791
try { $cfg = Get-Content (Join-Path $d 'config.json') -Raw -ErrorAction Stop | ConvertFrom-Json; if ($cfg.port) { $port = [int]$cfg.port } } catch { }
if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) { 'already running'; return }

# Python: "python" in config.json if set, else Python 3.12 from the python.org installer, else whatever is on PATH.
$py = $null
if ($cfg -and $cfg.python -and (Test-Path $cfg.python)) { $py = $cfg.python }
if (-not $py) { $c = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'; if (Test-Path $c) { $py = $c } }
if (-not $py) { $py = (Get-Command python -ErrorAction SilentlyContinue).Source }
if (-not $py) { throw 'Python not found. Install Python 3.10+ and run: pip install -r requirements.txt' }

Start-Process -FilePath $py -ArgumentList "`"$d\mesh_console.py`"", '--no-browser' -WorkingDirectory $d -WindowStyle Hidden `
    -RedirectStandardOutput (Join-Path $d 'console.log') -RedirectStandardError (Join-Path $d 'console.err.log')
'started'
