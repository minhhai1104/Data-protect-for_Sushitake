@echo off
rem ============================================================================
rem DATA PROTECT v3.2.0 - BO CAI DAT 1-CLICK TU DONG
rem Tu dong cai dat vao C:\DataProtect, tao Shortcut Desktop va Khoi chay cung Windows
rem ============================================================================
setlocal EnableExtensions
title DATA PROTECT v3.2.0 - Cai Dat Tu Dong 1-Click
color 0A

cls
echo ============================================================================
echo        BO CAI DAT TU DONG - DATA PROTECT v3.2.0
echo ============================================================================
echo.
echo   Quy trinh cai dat tu dong:
echo   1. Tat tien trinh cu neu dang chay.
echo   2. Trien khai ung dung vao C:\DataProtect\
echo   3. Dang ky tu khoi dong ngam cung Windows (Khay Taskbar).
echo   4. Tao Shortcut "DATA PROTECT" tren man hinh Desktop.
echo   5. Khoi chay ung dung ngay sau khi cai xong.
echo.
echo ============================================================================
echo.

set "TARGET_DIR=C:\DataProtect"
set "SRC_DIR=%~dp0"

echo [1/5] Dang kiem tra tien trinh dang chay...
taskkill /F /IM DataProtect.exe >nul 2>&1
timeout /t 1 /nobreak >nul

echo [2/5] Dang sao chep ung dung vao %TARGET_DIR%...
if not exist "%TARGET_DIR%" mkdir "%TARGET_DIR%"

robocopy "%SRC_DIR%\" "%TARGET_DIR%\" /E /NP /R:2 /W:1 /XD "%TARGET_DIR%" >nul
copy /y "%SRC_DIR%DataProtect.exe" "%TARGET_DIR%\DataProtect.exe" >nul 2>&1
copy /y "%SRC_DIR%uninstall.bat" "%TARGET_DIR%\uninstall.bat" >nul 2>&1
copy /y "%SRC_DIR%uninstall.ps1" "%TARGET_DIR%\uninstall.ps1" >nul 2>&1
copy /y "%SRC_DIR%HuongDan-SuDung.txt" "%TARGET_DIR%\HuongDan-SuDung.txt" >nul 2>&1

if not exist "%TARGET_DIR%\DataProtect.exe" (
    echo.
    echo   [LOI] Khong tim thay DataProtect.exe trong thu muc nguon!
    pause
    exit /b 1
)

echo [3/5] Dang dang ky khoi chay cung Windows (Registry)...
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v DataProtect /t REG_SZ /d "\"%TARGET_DIR%\DataProtect.exe\" --minimized" /f >nul 2>&1

echo [4/5] Dang tao Shortcut tren man hinh Desktop...
set "SHORTCUT_PATH=%USERPROFILE%\Desktop\DATA PROTECT.lnk"
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
    "$ws = New-Object -ComObject WScript.Shell; " ^
    "$s = $ws.CreateShortcut('%SHORTCUT_PATH%'); " ^
    "$s.TargetPath = '%TARGET_DIR%\DataProtect.exe'; " ^
    "$s.WorkingDirectory = '%TARGET_DIR%'; " ^
    "$s.IconLocation = '%TARGET_DIR%\DataProtect.exe,0'; " ^
    "$s.Description = 'DATA PROTECT v3.2.0 - Bao Ve Du Lieu va Zalo'; " ^
    "$s.Save()" >nul 2>&1

echo [5/5] Cai dat hoan tat! Dang khoi chay DATA PROTECT...
start "" "%TARGET_DIR%\DataProtect.exe"

echo.
echo ============================================================================
echo   CHUC MUNG: BAN DA CAI DAT THANH CONG DATA PROTECT v3.2.0!
echo   - Thu muc cai dat   : %TARGET_DIR%
echo   - Bieu tuong Desktop: DATA PROTECT
echo   - Tu khoi dong      : Da bat ngam o khay Taskbar
echo ============================================================================
echo.
timeout /t 4 >nul
exit /b 0