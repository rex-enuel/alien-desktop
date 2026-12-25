; AlienBot MT5 Trading Application - NSI Installer
; Requires NSIS (Nullsoft Scriptable Install System)

!define PRODUCT_NAME "AlienBot MT5 Trading Application"
!define PRODUCT_VERSION "1.0.0"
!define PRODUCT_PUBLISHER "Alien Trading Systems"
!define PRODUCT_WEB_SITE "https://alienbot.example.com"
!define PRODUCT_DIR "AlienBot"

!include "MUI2.nsh"

; Interface Settings
!define MUI_ABORTWARNING
!define MUI_ICON "installer_icon.ico"
!define MUI_UNICON "installer_icon.ico"

; General
Name "${PRODUCT_NAME} v${PRODUCT_VERSION}"
OutFile "AlienBot_Installer.exe"
InstallDir "$PROGRAMFILES64\${PRODUCT_DIR}"
ShowInstDetails show
ShowUninstDetails show

; Pages
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_LICENSE "LICENSE.txt"
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_LANGUAGE "English"

Section "Main Application" SecMain
  SectionIn RO
  
  SetOutPath "$INSTDIR"
  
  ; Copy all application files
  File /r "alien_operational_app.py"
  File /r "alien_bot.py"
  File /r "market_data_collector.py"
  File /r "market_analysis_engine.py"
  File /r "position_monitor.py"
  File /r "alien_safety.py"
  File /r "alien_risk_engine.py"
  File /r "alien_sim_lab.py"
  File /r "demo_alien_bot.py"
  
  ; Create directories
  CreateDirectory "$INSTDIR\logs"
  CreateDirectory "$INSTDIR\reports"
  CreateDirectory "$INSTDIR\specifications"
  CreateDirectory "$INSTDIR\tests"
  CreateDirectory "$INSTDIR\__pycache__"
  
  ; Copy logs (if exist)
  CreateDirectory "$INSTDIR\logs"
  File /r "logs\*.*"
  
  ; Create uninstall key
  WriteRegDef UNINSTALLED "Software\Microsoft\Windows\CurrentVersion\Uninstall\${PRODUCT_NAME}" "DisplayName" "${PRODUCT_NAME}"
  WriteRegDef UNINSTALLED "Software\Microsoft\Windows\CurrentVersion\Uninstall\${PRODUCT_NAME}" "UninstallString" '"$INSTDIR\uninstall.exe"'
  WriteRegDef UNINSTALLED "Software\Microsoft\Windows\CurrentVersion\Uninstall\${PRODUCT_NAME}" "DisplayVersion" "${PRODUCT_VERSION}"
  WriteRegDef UNINSTALLED "Software\Microsoft\Windows\CurrentVersion\Uninstall\${PRODUCT_NAME}" "Publisher" "${PRODUCT_PUBLISHER}"
  
  ; Create start menu shortcut
  CreateDirectory "$SMPROGRAMS\${PRODUCT_NAME}"
  CreateShortCut "$SMPROGRAMS\${PRODUCT_NAME}\${PRODUCT_NAME}.lnk" "$INSTDIR\launch_alienbot.bat"
  CreateShortCut "$SMPROGRAMS\${PRODUCT_NAME}\Uninstall ${PRODUCT_NAME}.lnk" "$INSTDIR\uninstall.exe"
  
  ; Create desktop shortcut
  CreateShortCut "$DESKTOP\${PRODUCT_NAME}.lnk" "$INSTDIR\launch_alienbot.bat"
  
SectionEnd

Section "Desktop Shortcut" SecDesktop
  CreateShortCut "$DESKTOP\${PRODUCT_NAME}.lnk" "$INSTDIR\launch_alienbot.bat"
SectionEnd

Section "Uninstall" SecUninst
  Delete "$INSTDIR\alien_operational_app.py"
  Delete "$INSTDIR\alien_bot.py"
  Delete "$INSTDIR\market_data_collector.py"
  Delete "$INSTDIR\market_analysis_engine.py"
  Delete "$INSTDIR\position_monitor.py"
  Delete "$INSTDIR\alien_safety.py"
  Delete "$INSTDIR\alien_risk_engine.py"
  Delete "$INSTDIR\alien_sim_lab.py"
  Delete "$INSTDIR\demo_alien_bot.py"
  Delete "$INSTDIR\launch_alienbot.bat"
  
  RMDir /r "$INSTDIR\logs"
  RMDir /r "$INSTDIR\reports"
  RMDir /r "$INSTDIR\specifications"
  RMDir /r "$INSTDIR\tests"
  RMDir /r "$INSTDIR\__pycache__"
  
  Delete "$INSTDIR\uninstall.exe"
  
  RMDir "$INSTDIR"
  
  Delete "$DESKTOP\${PRODUCT_NAME}.lnk"
  Delete "$SMPROGRAMS\${PRODUCT_NAME}\${PRODUCT_NAME}.lnk"
  Delete "$SMPROGRAMS\${PRODUCT_NAME}\Uninstall ${PRODUCT_NAME}.lnk"
  RMDir "$SMPROGRAMS\${PRODUCT_NAME}"
  
  ClearRegKey UNINSTALLED "Software\Microsoft\Windows\CurrentVersion\Uninstall\${PRODUCT_NAME}"
SectionEnd