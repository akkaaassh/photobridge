Unicode True
!include "MUI2.nsh"
!ifndef BUILD
  !define BUILD 0
!endif
!ifndef OUTFILE
  !define OUTFILE "PhotoBridge-Windows-Setup-build-${BUILD}.exe"
!endif
Name "PhotoBridge"
OutFile "${OUTFILE}"
InstallDir "$LOCALAPPDATA\Programs\PhotoBridge"
RequestExecutionLevel user
SetCompressor /SOLID lzma
ShowInstDetails show
!define MUI_ICON "assets\PhotoBridge.ico"
!define MUI_UNICON "assets\PhotoBridge.ico"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"
Section "PhotoBridge"
  InitPluginsDir
  SetOutPath "$PLUGINSDIR\payload"
  File /r "dist\PhotoBridge\*"
  WriteUninstaller "$PLUGINSDIR\payload\Uninstall.exe"
  SetOutPath "$PLUGINSDIR"
  File "installer\install_payload.ps1"
  ExecWait 'powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$PLUGINSDIR\install_payload.ps1" -Payload "$PLUGINSDIR\payload" -TargetBuild ${BUILD}' $0
  StrCmp $0 0 done
  SetErrorLevel 1
  Abort "Installation failed. See %TEMP%\PhotoBridge-install.log."
  done:
  IfSilent +2 0
  Exec '"$LOCALAPPDATA\Programs\PhotoBridge\PhotoBridge.exe"'
SectionEnd
Section "Uninstall"
  InitPluginsDir
  SetOutPath "$PLUGINSDIR"
  File "installer\install_payload.ps1"
  ExecWait 'powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$PLUGINSDIR\install_payload.ps1" -Uninstall' $0
  StrCmp $0 0 done
  SetErrorLevel 1
  Abort "Uninstall failed. Exit PhotoBridge first; see %TEMP%\PhotoBridge-install.log."
  done:
SectionEnd
