Unicode true
SetCompressor /SOLID lzma
RequestExecutionLevel user
Name "Helldivers Discord RPC (unofficial)"
OutFile "Helldivers Discord RPC (unofficial).exe"
Icon "app.ico"
UninstallIcon "app.ico"
Caption "Helldivers Discord RPC (unofficial): getting ready (first start only)"
BrandingText " "
AutoCloseWindow true
ShowInstDetails nevershow
InstallColors FFD84A 1F242C
VIProductVersion 1.7.0.0
VIAddVersionKey "FileDescription" "Helldivers Discord RPC (unofficial)"
VIAddVersionKey "ProductName" "Helldivers Discord RPC (unofficial)"
VIAddVersionKey "FileVersion" "1.7.0.0"
VIAddVersionKey "ProductVersion" "1.7.0.0"
VIAddVersionKey "LegalCopyright" "Unofficial fan-made tool"
!define FOLDER "$LOCALAPPDATA\Helldivers Discord RPC (unofficial)"
!define KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\Helldivers Discord RPC (unofficial)"
; The name before 1.7. An app installed under it moves along, with its settings.
!define OLDNAME "HD2 Discord Status"
!define OLDFOLDER "$LOCALAPPDATA\${OLDNAME}"
!define OLDKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\${OLDNAME}"
ReserveFile /plugin System.dll
Page instfiles
UninstPage uninstConfirm
UninstPage instfiles

!macro WaitUntilClosed
  again:
    System::Call 'kernel32::OpenMutexW(i 0x100000, i 0, w "hd2-discord-status") p .r0'
    ${If} $0 P<> 0
      System::Call 'kernel32::CloseHandle(p r0)'
      MessageBox MB_RETRYCANCEL|MB_ICONINFORMATION "Helldivers Discord RPC (unofficial) is still open. Close it, then press Retry." IDRETRY again
      Quit
    ${EndIf}
!macroend
!include LogicLib.nsh

Function .onInit
  StrCpy $INSTDIR "${FOLDER}"
  ; Already unpacked, same version: just start it.
  StrCpy $1 ""
  ${If} ${FileExists} "$INSTDIR\version.txt"
    FileOpen $0 "$INSTDIR\version.txt" r
    FileRead $0 $1
    FileClose $0
  ${EndIf}
  ${If} $1 == "${VERSION}"
  ${AndIf} ${FileExists} "$INSTDIR\Helldivers Discord RPC (unofficial).exe"
  ${AndIf} ${FileExists} "$INSTDIR\runtime\python313.dll"
    SetOutPath "$INSTDIR"
    Exec '"$INSTDIR\Helldivers Discord RPC (unofficial).exe"'
    Quit
  ${EndIf}
  !insertmacro WaitUntilClosed
FunctionEnd

Section
  ${If} ${FileExists} "${OLDFOLDER}\version.txt"
  ${AndIfNot} ${FileExists} "$INSTDIR\*.*"
    SetOutPath "$TEMP"
    ClearErrors
    Rename "${OLDFOLDER}" "$INSTDIR"
    ${IfNot} ${Errors}
      Delete "$INSTDIR\${OLDNAME}.exe"
      Delete "$INSTDIR\runtime\${OLDNAME}.exe"
      DeleteRegKey HKCU "${OLDKEY}"
    ${Else}
      ; The old folder is in use. Leave it alone and only copy what the user changed.
      CreateDirectory "$INSTDIR\lists"
      CopyFiles /SILENT "${OLDFOLDER}\config.json" "$INSTDIR"
      CopyFiles /SILENT "${OLDFOLDER}\lists\lines*.txt" "$INSTDIR\lists"
    ${EndIf}
  ${EndIf}
  ; Without this file a half finished unpacking is simply done again next time.
  Delete "$INSTDIR\version.txt"
  SetOutPath "$INSTDIR"
  SetOverwrite on
  File /r /x lines*.txt "files\*.*"
  ; Keep lines that people wrote themselves.
  SetOutPath "$INSTDIR\lists"
  SetOverwrite off
  File "files\lists\lines*.txt"
  SetOverwrite on
  SetOutPath "$INSTDIR"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  WriteRegStr HKCU "${KEY}" "DisplayName" "Helldivers Discord RPC (unofficial)"
  WriteRegStr HKCU "${KEY}" "DisplayIcon" "$INSTDIR\Helldivers Discord RPC (unofficial).exe"
  WriteRegStr HKCU "${KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegDWORD HKCU "${KEY}" "EstimatedSize" 145000
  WriteRegDWORD HKCU "${KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${KEY}" "NoRepair" 1
  FileOpen $0 "$INSTDIR\version.txt" w
  FileWrite $0 "${VERSION}"
  FileClose $0
SectionEnd

Function .onInstSuccess
  SetOutPath "$INSTDIR"
  Exec '"$INSTDIR\Helldivers Discord RPC (unofficial).exe"'
FunctionEnd

Function un.onInit
  !insertmacro WaitUntilClosed
FunctionEnd

Section "Uninstall"
  ; The fixed folder, never the place this file happens to be in.
  SetOutPath "$TEMP"
  RMDir /r "${FOLDER}"
  DeleteRegKey HKCU "${KEY}"
SectionEnd
