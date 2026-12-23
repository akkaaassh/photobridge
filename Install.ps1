$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
function Find-Python {
    $known = @(
        (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'),
        (Join-Path $env:ProgramFiles 'Python312\python.exe')
    )
    foreach ($p in $known) { if (Test-Path -LiteralPath $p) { return $p } }
    if (Get-Command py.exe -ErrorAction SilentlyContinue) {
        try {
            $p = & py.exe -3.12 -c 'import sys; print(sys.executable)' 2>$null
            if ($LASTEXITCODE -eq 0 -and $p -and (Test-Path -LiteralPath $p)) { return [string]$p }
        } catch {}
    }
    return $null
}
function Check-Native($message) {
    if ($LASTEXITCODE -ne 0) { throw "$message (exit code $LASTEXITCODE)." }
}
try {
    if (Get-Process PhotoBridge -ErrorAction SilentlyContinue) { throw 'Exit Sandook from its icon near the clock before installing an update.' }
    Write-Host 'Sandook | Windows installation' -ForegroundColor Cyan
    $python = Find-Python
    if (-not $python) {
        if (-not (Get-Command winget.exe -ErrorAction SilentlyContinue)) { throw 'Windows Package Manager (winget) is required for automatic Python setup. Install or update App Installer from Microsoft Store, then retry.' }
        Write-Host 'Installing Python 3.12 for the local application build...'
        & winget.exe install --id Python.Python.3.12 --exact --scope user --accept-package-agreements --accept-source-agreements
        Check-Native 'Python installation failed'
        $python = Find-Python
        if (-not $python) { throw 'Python was installed but could not be found. Close the installer and run it again.' }
    }
    $work = Join-Path $env:LOCALAPPDATA ('PhotoBridgeBuild-' + [Guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $work | Out-Null
    Write-Host 'Preparing an isolated build environment...'
    & $python -m venv (Join-Path $work 'venv')
    Check-Native 'Virtual environment creation failed'
    $venvPython = Join-Path $work 'venv\Scripts\python.exe'
    & $venvPython -m pip install --disable-pip-version-check -r (Join-Path $PSScriptRoot 'requirements-build.txt')
    Check-Native 'Dependency installation failed'
    Write-Host 'Building Sandook. This can take a few minutes...'
    $assets = Join-Path $PSScriptRoot 'assets'
    & $venvPython -m PyInstaller --noconfirm --clean --windowed --onedir --name PhotoBridge --icon (Join-Path $assets 'Sandook.ico') --add-data "$assets;assets" --add-data "$(Join-Path $PSScriptRoot 'ui');ui" --add-data "$(Join-Path $PSScriptRoot 'release_config.json');." --add-data "$(Join-Path $PSScriptRoot 'apply_update.ps1');." --collect-all webview --collect-all pillow_heif --collect-submodules zeroconf --hidden-import pystray._win32 --distpath (Join-Path $work 'dist') --workpath (Join-Path $work 'build') --specpath $work (Join-Path $PSScriptRoot 'app.py')
    Check-Native 'Executable build failed'
    $built = Join-Path $work 'dist\PhotoBridge'
    if (-not (Test-Path (Join-Path $built 'PhotoBridge.exe'))) { throw 'The executable was not created.' }
    $programs = Join-Path $env:LOCALAPPDATA 'Programs'
    $install = Join-Path $programs 'PhotoBridge'
    New-Item -ItemType Directory -Path $programs -Force | Out-Null
    $staging = Join-Path $programs ('PhotoBridge-new-' + [Guid]::NewGuid().ToString('N'))
    Copy-Item -LiteralPath $built -Destination $staging -Recurse
    $old = $null
    if (Test-Path -LiteralPath $install) {
        $old = Join-Path $programs ('PhotoBridge-old-' + [Guid]::NewGuid().ToString('N'))
        Move-Item -LiteralPath $install -Destination $old
    }
    try { Move-Item -LiteralPath $staging -Destination $install }
    catch { if ($old -and (Test-Path $old) -and -not (Test-Path $install)) { Move-Item $old $install }; throw }
    $exe = Join-Path $install 'PhotoBridge.exe'
    $shell = New-Object -ComObject WScript.Shell
    $desktop = [Environment]::GetFolderPath('Desktop')
    $startMenu = [Environment]::GetFolderPath('Programs')
    foreach ($dir in @($desktop,$startMenu)) {
        if ($dir -and (Test-Path $dir)) {
            $shortcut = $shell.CreateShortcut((Join-Path $dir 'Sandook.lnk'))
            $shortcut.TargetPath = $exe
            $shortcut.WorkingDirectory = $install
            $shortcut.IconLocation = "$exe,0"
            $shortcut.Save()
            Remove-Item -LiteralPath (Join-Path $dir 'PhotoBridge.lnk') -ErrorAction SilentlyContinue
        }
    }
    # Only remove the randomly generated build directory created by this installer.
    Remove-Item -LiteralPath $work -Recurse -Force
    Write-Host "Installed: $exe" -ForegroundColor Green
    if ($old) { Write-Host "Previous program files retained at $old" }
    Start-Process -FilePath $exe
    exit 0
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
}
