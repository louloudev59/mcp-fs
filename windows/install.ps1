# Installe ou met à jour LocalMCP Connector pour l'utilisateur courant, sans droits administrateur.
# Les données (%LOCALAPPDATA%\localmcp-connector) ne sont jamais modifiées par ce script.
[CmdletBinding()]
param([switch]$FilesOnly)  # ne lance pas le gestionnaire à la fin

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$Source = $PSScriptRoot
$App = Join-Path $env:LOCALAPPDATA 'Programs\localmcp-connector'
$Stage = "$App.new"
$Previous = "$App.old"
$AppId = 'org.localmcp.Connector'

function Write-Step([string]$Text) { Write-Host "==> $Text" -ForegroundColor Magenta }

function Invoke-Checked([string]$File, [string[]]$Arguments, [string]$Failure) {
    & $File @Arguments | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "$Failure (code $LASTEXITCODE)" }
}

function Update-SessionPath {
    $machine = [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $user = [Environment]::GetEnvironmentVariable('Path', 'User')
    $env:Path = "$machine;$user"
}

function Find-Python {
    $check = 'import sys; ok = (3, 11) <= sys.version_info[:2] <= (3, 14) and sys.maxsize > 2**32; print(sys.executable if ok else str())'
    $candidates = @(
        @('py', '-3.13'), @('py', '-3.14'), @('py', '-3.12'), @('py', '-3.11'), @('python')
    )
    foreach ($candidate in $candidates) {
        $command = Get-Command $candidate[0] -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $command) { continue }
        $arguments = @($candidate | Select-Object -Skip 1) + @('-c', $check)
        # Une version absente écrit sur la sortie d'erreur : ce n'est pas un échec du script.
        $previousPreference = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        $found = & $command.Source @arguments 2>$null | Select-Object -First 1
        $ErrorActionPreference = $previousPreference
        if ($LASTEXITCODE -eq 0 -and $found) { return [string]$found }
    }
    return ''
}

function Test-Node {
    if (-not (Get-Command 'node.exe' -ErrorAction SilentlyContinue)) { return $false }
    $major = & node.exe -p 'process.versions.node.split(String.fromCharCode(46))[0]'
    return ($LASTEXITCODE -eq 0) -and ([int]$major -ge 20)
}

function Install-Missing([string]$Name, [string]$Package) {
    if (-not (Get-Command 'winget.exe' -ErrorAction SilentlyContinue)) {
        throw "$Name est nécessaire. Installe-le, puis relance ce script."
    }
    $answer = Read-Host "$Name est nécessaire. L'installer avec winget ? [o/N]"
    if ($answer -notmatch '^[oOyY]') { throw "Installe $Name, puis relance ce script." }
    Invoke-Checked 'winget.exe' @('install', '--id', $Package, '-e', '--source', 'winget') "Installation de $Name impossible"
    Update-SessionPath
}

function Stop-Application([string]$Folder) {
    $python = Join-Path $Folder 'backend\.venv\Scripts\python.exe'
    $start = Join-Path $Folder 'backend\start.pyw'
    if ((Test-Path -LiteralPath $python) -and (Test-Path -LiteralPath $start)) {
        & $python $start stop | Out-Host
    }
    # Fenêtre et surveillant : leur ligne de commande contient le dossier de l'application.
    Get-CimInstance Win32_Process -Filter "Name = 'python.exe' OR Name = 'pythonw.exe'" |
        Where-Object { $_.CommandLine -and $_.CommandLine.Contains($start) } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

function Start-Application {
    $scripts = Join-Path $App 'backend\.venv\Scripts'
    $start = Join-Path $App 'backend\start.pyw'
    Start-Process -FilePath (Join-Path $scripts 'pythonw.exe') -ArgumentList "`"$start`" background"
    foreach ($attempt in 1..40) {
        Start-Sleep -Seconds 1
        & (Join-Path $scripts 'python.exe') $start status
        if ($LASTEXITCODE -eq 0) { return $true }
    }
    return $false
}

function Move-Folder([string]$From, [string]$To) {
    # Un antivirus peut garder un fichier ouvert quelques instants.
    foreach ($attempt in 1..10) {
        try { Move-Item -LiteralPath $From -Destination $To; return }
        catch { if ($attempt -eq 10) { throw }; Start-Sleep -Seconds 1 }
    }
}

if (-not [Environment]::Is64BitProcess -or $env:PROCESSOR_ARCHITECTURE -ne 'AMD64') {
    throw 'Seul Windows 10 ou 11 en x64 est pris en charge.'
}

Write-Step 'Vérification des dépendances'
$python = Find-Python
if (-not $python) {
    Install-Missing 'Python 3.13' 'Python.Python.3.13'
    $python = Find-Python
    if (-not $python) { throw 'Python reste introuvable : ouvre un nouveau terminal et relance ce script.' }
}
if (-not (Test-Node)) {
    Install-Missing 'Node.js 20 ou plus récent' 'OpenJS.NodeJS.LTS'
    if (-not (Test-Node)) { throw 'Node.js reste introuvable : ouvre un nouveau terminal et relance ce script.' }
}

Write-Step "Construction de l'interface"
Push-Location (Join-Path $Source 'frontend')
try {
    Invoke-Checked 'npm.cmd' @('ci', '--no-fund', '--no-audit', '--loglevel=error') "Dépendances de l'interface impossibles à installer"
    Invoke-Checked 'npm.cmd' @('run', '--silent', 'build') "Construction de l'interface impossible"
}
finally { Pop-Location }

Write-Step "Préparation de l'application"
if (Test-Path -LiteralPath $Stage) { Remove-Item -LiteralPath $Stage -Recurse -Force }
foreach ($folder in 'backend', 'frontend', 'gateway', 'config') {
    New-Item -ItemType Directory -Force -Path (Join-Path $Stage $folder) | Out-Null
}
Copy-Item -LiteralPath "$Source\backend\localmcp" -Destination "$Stage\backend" -Recurse
Copy-Item -LiteralPath "$Source\backend\start.pyw", "$Source\backend\requirements.txt" -Destination "$Stage\backend"
Copy-Item -LiteralPath "$Source\frontend\dist" -Destination "$Stage\frontend" -Recurse
Copy-Item -LiteralPath "$Source\gateway\package.json", "$Source\gateway\package-lock.json" -Destination "$Stage\gateway"
Copy-Item -LiteralPath "$Source\config\localmcp-connector.ico" -Destination "$Stage\config"
Copy-Item -LiteralPath "$Source\uninstall.ps1" -Destination $Stage
Push-Location (Join-Path $Stage 'gateway')
try { Invoke-Checked 'npm.cmd' @('ci', '--omit=dev', '--no-fund', '--no-audit', '--loglevel=error') 'Installation de supergateway impossible' }
finally { Pop-Location }
Invoke-Checked $python @('-m', 'venv', "$Stage\backend\.venv") "Création de l'environnement Python impossible"
Invoke-Checked "$Stage\backend\.venv\Scripts\python.exe" @(
    '-m', 'pip', 'install', '-q', '--disable-pip-version-check', '-r', "$Stage\backend\requirements.txt"
) 'Installation des modules Python impossible'

Write-Step "Installation dans $App"
Stop-Application $App
if (Test-Path -LiteralPath $Previous) { Remove-Item -LiteralPath $Previous -Recurse -Force }
if (Test-Path -LiteralPath $App) { Move-Folder $App $Previous }
try { Move-Folder $Stage $App }
catch {
    if (Test-Path -LiteralPath $Previous) { Move-Folder $Previous $App }
    throw
}

$pythonw = Join-Path $App 'backend\.venv\Scripts\pythonw.exe'
$icon = Join-Path $App 'config\localmcp-connector.ico'
$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut(
    (Join-Path ([Environment]::GetFolderPath('Programs')) 'LocalMCP Connector.lnk')
)
$shortcut.TargetPath = $pythonw
$shortcut.Arguments = "`"$App\backend\start.pyw`" window"
$shortcut.WorkingDirectory = Join-Path $App 'backend'
$shortcut.IconLocation = $icon
$shortcut.Description = 'Gérer les serveurs MCP locaux et leur accès distant'
$shortcut.Save()

# Nom et icône des notifications.
$identity = "HKCU:\Software\Classes\AppUserModelId\$AppId"
New-Item -Path $identity -Force | Out-Null
New-ItemProperty -Path $identity -Name DisplayName -Value 'LocalMCP Connector' -Force | Out-Null
New-ItemProperty -Path $identity -Name IconUri -Value $icon -Force | Out-Null

# Entrée dans Paramètres > Applications installées.
$entry = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\$AppId"
$version = (Select-String -LiteralPath "$App\backend\localmcp\__init__.py" -Pattern '__version__ = "(.+)"').Matches[0].Groups[1].Value
New-Item -Path $entry -Force | Out-Null
$values = @{
    DisplayName     = 'LocalMCP Connector'
    DisplayVersion  = $version
    DisplayIcon     = $icon
    InstallLocation = $App
    UninstallString = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$App\uninstall.ps1`""
}
foreach ($name in $values.Keys) { New-ItemProperty -Path $entry -Name $name -Value $values[$name] -Force | Out-Null }
foreach ($name in 'NoModify', 'NoRepair') { New-ItemProperty -Path $entry -Name $name -Value 1 -PropertyType DWord -Force | Out-Null }

if (-not $FilesOnly) {
    Write-Step 'Démarrage du gestionnaire'
    if (-not (Start-Application)) {
        $log = Join-Path $env:LOCALAPPDATA 'localmcp-connector\manager.log'
        if (Test-Path -LiteralPath $log) { Get-Content -LiteralPath $log -Tail 20 -Encoding UTF8 | Out-Host }
        if (Test-Path -LiteralPath $Previous) {
            Stop-Application $App
            Remove-Item -LiteralPath $App -Recurse -Force
            Move-Folder $Previous $App
            Start-Application | Out-Null
            throw 'La nouvelle version ne démarre pas : la précédente a été rétablie.'
        }
        throw 'Le gestionnaire ne démarre pas.'
    }
}
if (Test-Path -LiteralPath $Previous) { Remove-Item -LiteralPath $Previous -Recurse -Force }

Write-Step 'Terminé. Ouvre « LocalMCP Connector » depuis le menu Démarrer.'
