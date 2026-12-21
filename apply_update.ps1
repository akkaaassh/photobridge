param([int]$WaitPid,[string]$Installer,[int]$TargetBuild,[string]$Digest)
$ErrorActionPreference='Stop'
$exe=Join-Path $env:LOCALAPPDATA 'Programs\PhotoBridge\PhotoBridge.exe'
$log=Join-Path $env:TEMP 'PhotoBridge-update.log'
function Log([string]$s){ Add-Content -LiteralPath $log -Value ("{0:yyyy-MM-dd HH:mm:ss} {1}" -f (Get-Date),$s) }
function File-SHA256([string]$path){
  $alg=[System.Security.Cryptography.SHA256]::Create()
  $stream=[System.IO.File]::OpenRead($path)
  try { return ([System.BitConverter]::ToString($alg.ComputeHash($stream))).Replace('-','').ToLowerInvariant() }
  finally { $stream.Dispose();$alg.Dispose() }
}
$success=$false
try {
    Log "Starting update to build-$TargetBuild; waiting for PID $WaitPid"
    $proc=Get-Process -Id $WaitPid -ErrorAction SilentlyContinue
    if ($proc -and -not $proc.WaitForExit(120000)) { throw 'PhotoBridge did not exit. No installer was run.' }
    if (Get-Process -Name PhotoBridge -ErrorAction SilentlyContinue) { throw 'Another PhotoBridge instance is running.' }
    if ((Get-Item -LiteralPath $Installer).Length -lt 102400) { throw 'Installer too small' }
    if ((File-SHA256 $Installer) -ne $Digest) { throw 'Installer checksum changed' }
    Log 'Checksum rechecked. Starting silent installer /S'
    $p=Start-Process -FilePath $Installer -ArgumentList '/S' -Wait -PassThru -WindowStyle Hidden
    Log "Installer exit code $($p.ExitCode)"
    if ($p.ExitCode -ne 0) { throw "Installer failed with code $($p.ExitCode)." }
    $cfg=Get-Content -LiteralPath (Join-Path (Split-Path $exe) '_internal\release_config.json') -Raw | ConvertFrom-Json
    if ([int]$cfg.build -ne $TargetBuild -or -not (Test-Path -LiteralPath $exe)) { throw 'Installed build does not match expected build.' }
    Log 'Installed build verified. Relaunching PhotoBridge.'
    Start-Process -FilePath $exe -WorkingDirectory (Split-Path $exe)
    $success=$true
    Log 'Relaunch requested successfully.'
} catch {
    Log ("FAILED: "+$_.Exception.Message)
    if (-not (Get-Process -Name PhotoBridge -ErrorAction SilentlyContinue) -and (Test-Path -LiteralPath $exe)) {
        try { Start-Process -FilePath $exe -WorkingDirectory (Split-Path $exe); Log 'Previous/current installed app relaunched' } catch { Log "Relaunch failed: $_" }
    }
    try { Add-Type -AssemblyName System.Windows.Forms; [System.Windows.Forms.MessageBox]::Show("PhotoBridge update failed. Details: $log",'PhotoBridge') | Out-Null } catch {}
} finally {
    if ($success) { try { Remove-Item -LiteralPath $Installer -Force; Log 'Downloaded installer removed' } catch { Log "Installer cleanup deferred: $_" } }
}
