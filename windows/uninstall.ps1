# Désinstalle LocalMCP Connector. Les données sont conservées, sauf confirmation explicite.
$ErrorActionPreference = 'Stop'

$App = Join-Path $env:LOCALAPPDATA 'Programs\localmcp-connector'
$Data = Join-Path $env:LOCALAPPDATA 'localmcp-connector'
$AppId = 'org.localmcp.Connector'
$python = Join-Path $App 'backend\.venv\Scripts\python.exe'
$start = Join-Path $App 'backend\start.pyw'

if ((Read-Host 'Désinstaller LocalMCP Connector ? [o/N]') -notmatch '^[oOyY]') { exit 0 }
Set-Location -LiteralPath $env:TEMP

if (Test-Path -LiteralPath $python) { & $python $start stop | Out-Host }
Get-CimInstance Win32_Process -Filter "Name = 'python.exe' OR Name = 'pythonw.exe'" |
    Where-Object { $_.CommandLine -and $_.CommandLine.Contains($start) } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }

$erase = $false
if (Test-Path -LiteralPath $Data) {
    Write-Host "Tes données sont dans $Data (services, clés, journal)."
    $erase = (Read-Host 'Pour les supprimer définitivement, écris SUPPRIMER. Sinon, appuie sur Entrée') -ceq 'SUPPRIMER'
}
if ($erase) {
    # Les secrets d'abord : l'application est nécessaire pour les retrouver.
    if (Test-Path -LiteralPath $python) {
        & $python $start forget-secrets
        if ($LASTEXITCODE -ne 0) { Write-Warning "Des secrets restent dans le Gestionnaire d'identification de Windows." }
    }
    Remove-Item -LiteralPath $Data -Recurse -Force
}

Remove-ItemProperty -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -Name 'LocalMCP Connector' -ErrorAction SilentlyContinue
$leftovers = @(
    (Join-Path ([Environment]::GetFolderPath('Programs')) 'LocalMCP Connector.lnk'),
    "HKCU:\Software\Classes\AppUserModelId\$AppId",
    "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\$AppId",
    $App, "$App.new", "$App.old"
)
foreach ($path in $leftovers) {
    if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -Recurse -Force }
}

Write-Host "L'application est désinstallée."
if ($erase) { Write-Host 'Données et secrets supprimés.' } else { Write-Host 'Données conservées.' }
