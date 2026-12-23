param([string]$Payload,[int]$TargetBuild=0,[switch]$Uninstall)
$ErrorActionPreference='Stop'
$programs=Join-Path $env:LOCALAPPDATA 'Programs'
$install=Join-Path $programs 'PhotoBridge'
$data=Join-Path $env:LOCALAPPDATA 'PhotoBridge'
$logs=Join-Path $env:TEMP 'PhotoBridge-install.log'
$reg='HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\PhotoBridge'
$manifest='photobridge-install-manifest.json'
function Log($s) { Add-Content -LiteralPath $logs -Value ("{0:yyyy-MM-dd HH:mm:ss} {1}" -f (Get-Date),$s) }
function Report($s){Log $s; Write-Host $s}
function Guard {
  if (Get-Process -Name PhotoBridge -ErrorAction SilentlyContinue) { throw 'Exit Sandook from its icon near the clock first.' }
  if (Test-Path -LiteralPath $install) {
    if ((Get-Item -LiteralPath $install -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Installation directory is a link; refusing to modify it.' }
  }
  $config=Join-Path $data 'settings.json'
  if (Test-Path -LiteralPath $config) {
    $saved=Get-Content -LiteralPath $config -Raw | ConvertFrom-Json
    $prefix=[IO.Path]::GetFullPath($install).TrimEnd('\')+'\'
    foreach($folder in @($saved.source,$saved.library)){
      if($folder){
        $f=[IO.Path]::GetFullPath([string]$folder).TrimEnd('\')+'\'
        if($f.StartsWith($prefix,[StringComparison]::OrdinalIgnoreCase) -or $prefix.StartsWith($f,[StringComparison]::OrdinalIgnoreCase)){throw 'Backup source or archive overlaps the installation folder. Move/configure it separately before modifying the app.'}
      }
    }
  }
}
function File-SHA256([string]$path){
  $alg=[System.Security.Cryptography.SHA256]::Create()
  $stream=[System.IO.File]::OpenRead($path)
  try { return ([System.BitConverter]::ToString($alg.ComputeHash($stream))).Replace('-','').ToLowerInvariant() }
  finally { $stream.Dispose();$alg.Dispose() }
}
function Inventory($root) {
  $prefix=$root.TrimEnd('\')+'\'
  $items=@()
  $stack=New-Object System.Collections.Stack
  $stack.Push($root)
  while($stack.Count -gt 0){
    $dir=$stack.Pop()
    foreach($entry in Get-ChildItem -LiteralPath $dir -Force){
      if($entry.Attributes -band [IO.FileAttributes]::ReparsePoint){throw "Unexpected link: $($entry.FullName)"}
      if($entry.PSIsContainer){$stack.Push($entry.FullName)}
      elseif($entry.FullName -ne (Join-Path $root $manifest)){
        $items+= [PSCustomObject]@{path=$entry.FullName.Substring($prefix.Length);sha=(File-SHA256 $entry.FullName) }
      }
    }
  }
  return @($items | Sort-Object path)
}
function Remove-Managed($root){
  if(-not (Test-Path -LiteralPath $root)){return}
  try {
    $p=Join-Path $root $manifest
    if(-not (Test-Path -LiteralPath $p)){Log "Legacy program backup retained: $root";return}
    if((Get-Item -LiteralPath $root -Force).Attributes -band [IO.FileAttributes]::ReparsePoint){throw 'Root is a link'}
    $expected=@(Get-Content -LiteralPath $p -Raw | ConvertFrom-Json)
    $actual=@(Inventory $root)
    if($expected.Count -ne $actual.Count){throw 'Unexpected files or missing files'}
    for($i=0;$i -lt $actual.Count;$i++){
      if($actual[$i].path -cne $expected[$i].path -or $actual[$i].sha -ne $expected[$i].sha){throw 'Program files differ from installation manifest'}
    }
    Remove-Item -LiteralPath $root -Recurse -Force
    Log "Removed previous managed program: $root"
  } catch {Log "Preserved directory $root : $($_.Exception.Message)"}
}
function Make-Shortcuts {
  $exe=Join-Path $install 'PhotoBridge.exe'
  $shell=New-Object -ComObject WScript.Shell
  foreach($dir in @([Environment]::GetFolderPath('Desktop'),[Environment]::GetFolderPath('Programs'))){
    if($dir -and (Test-Path -LiteralPath $dir)){
      $s=$shell.CreateShortcut((Join-Path $dir 'Sandook.lnk'));$s.TargetPath=$exe;$s.WorkingDirectory=$install;$s.IconLocation="$exe,0";$s.Save()
      # The app was called PhotoBridge. Its old shortcut goes only once the new one exists.
      Remove-Item -LiteralPath (Join-Path $dir 'PhotoBridge.lnk') -ErrorAction SilentlyContinue
    }
  }
}
$stage=$null;$old=$null
try {
  Log 'Installer operation started';Guard
  if($Uninstall){
    if(Test-Path -LiteralPath $install){
      $old=Join-Path $programs ('PhotoBridge-uninstalled-'+[Guid]::NewGuid().ToString('N'))
      Move-Item -LiteralPath $install -Destination $old
      Remove-Managed $old
    }
    foreach($dir in @([Environment]::GetFolderPath('Desktop'),[Environment]::GetFolderPath('Programs'))){
      if($dir){foreach($name in @('Sandook.lnk','PhotoBridge.lnk')){Remove-Item -LiteralPath (Join-Path $dir $name) -ErrorAction SilentlyContinue}}
    }
    Remove-ItemProperty -LiteralPath 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -Name PhotoBridge -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $reg -ErrorAction SilentlyContinue
    Log "Uninstalled program; user data at $data unchanged";exit 0
  }
  $cfg=Get-Content -LiteralPath (Join-Path $Payload '_internal\release_config.json') -Raw | ConvertFrom-Json
  if([int]$cfg.build -ne $TargetBuild -or -not (Test-Path -LiteralPath (Join-Path $Payload 'PhotoBridge.exe')) -or -not (Test-Path -LiteralPath (Join-Path $Payload 'Uninstall.exe'))){ throw 'Installer payload invalid' }
  if(Test-Path -LiteralPath (Join-Path $install '_internal\release_config.json')){
    $current=Get-Content -LiteralPath (Join-Path $install '_internal\release_config.json') -Raw | ConvertFrom-Json
    if([int]$current.build -gt $TargetBuild){throw 'Refusing to downgrade the installed Sandook build.'}
  }
  New-Item -ItemType Directory -Path $programs -Force | Out-Null
  $stage=Join-Path $programs ('PhotoBridge-new-'+[Guid]::NewGuid().ToString('N'))
  Copy-Item -LiteralPath $Payload -Destination $stage -Recurse
  $entries=@(Inventory $stage)
  ConvertTo-Json -InputObject $entries -Depth 4 | Set-Content -LiteralPath (Join-Path $stage $manifest) -Encoding UTF8
  Guard
  if(Test-Path -LiteralPath $install){
    $old=Join-Path $programs ('PhotoBridge-previous-'+[Guid]::NewGuid().ToString('N'))
    Move-Item -LiteralPath $install -Destination $old
  }
  try {Move-Item -LiteralPath $stage -Destination $install; $stage=$null}
  catch {if($old -and -not (Test-Path -LiteralPath $install)){Move-Item -LiteralPath $old -Destination $install};throw}
  try {
    New-Item -Path $reg -Force | Out-Null
    $metadata=@{DisplayName='Sandook';DisplayVersion="build-$TargetBuild";Publisher='Sandook';InstallLocation=$install;DisplayIcon=(Join-Path $install 'PhotoBridge.exe');UninstallString=('"' + (Join-Path $install 'Uninstall.exe') + '"');QuietUninstallString=('"' + (Join-Path $install 'Uninstall.exe') + '" /S')}
    foreach($key in $metadata.Keys){New-ItemProperty -Path $reg -Name $key -Value $metadata[$key] -PropertyType String -Force | Out-Null}
    New-ItemProperty -Path $reg -Name NoModify -PropertyType DWord -Value 1 -Force|Out-Null
    New-ItemProperty -Path $reg -Name NoRepair -PropertyType DWord -Value 1 -Force|Out-Null
    Make-Shortcuts
  } catch {
    Log "Registration/shortcut error: $_"
    if($old -and (Test-Path -LiteralPath $old)){
      $failed=Join-Path $programs ('PhotoBridge-failed-'+[Guid]::NewGuid().ToString('N'))
      Move-Item -LiteralPath $install -Destination $failed
      Move-Item -LiteralPath $old -Destination $install
      Log "Previous program restored; failed program retained at $failed"
    }
    throw
  }
  if($old){Remove-Managed $old}
  Report "Installed build-$TargetBuild at $install";exit 0
} catch {
  Log ("FAILED: "+$_.Exception.Message)
  if($stage -and (Test-Path -LiteralPath $stage)){try{Remove-Item -LiteralPath $stage -Recurse -Force}catch{}}
  Write-Error $_.Exception.Message -ErrorAction Continue
  exit 1
}
