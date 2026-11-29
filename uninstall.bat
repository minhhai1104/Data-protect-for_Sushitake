@echo off
rem ============================================================================
rem DATA PROTECT - TRINH GO CAI DAT TOAN DIEN (BUOC 0 DEN 7)
rem Tu dong giai ma khoi phuc toan bo ket du lieu ve PC truoc khi go sach se
rem ============================================================================
setlocal EnableExtensions
title DATA PROTECT - GO CAI DAT TOAN DIEN (BUOC 0 DEN 7)
color 0C

cls
echo ============================================================================
echo        DATA PROTECT - TRINH GO CAI DAT TOAN DIEN (BUOC 0 DEN 7)
echo ============================================================================
echo.
echo   Quy trinh se tu dong thuc hien tuan tu:
echo.
echo   [Buoc 0] Giai ma va KHOI PHUC TOAN BO Ket Du Lieu va Zalo ve may tinh.
echo            (Neu mo khoa that bai, he thong tu dong DUNG de bao ve du lieu)
echo   [Buoc 1] Dong toan bo tien trinh ung dung dang chay ngam / System Tray.
echo   [Buoc 2] Xoa ung dung khoi khoi dong cung Windows (Registry Startup).
echo   [Buoc 3] Xoa sach thu muc cai dat ung dung (C:\DataProtect).
echo   [Buoc 4] Xoa du lieu cau hinh, co so du lieu va khoa may (AppData).
echo   [Buoc 5] Don sach thong tin mat khau trong Windows Credential Manager.
echo   [Buoc 6] Don dep cac tep ket ma hoa (.dat) tren o dia.
echo   [Buoc 7] Huy dang ky thiet bi tren Cloud Relay va bao ve Telegram.
echo.
echo ============================================================================
echo.
echo   CANH BAO: Thao tac nay se go bo hoan toan ung dung khoi may tinh.
echo.
set /p "CONFIRM=Ban co chac chan muon tiep tuc khong? (Nhap 'Y' de go, 'N' de huy): "
if /i not "%CONFIRM%"=="Y" (
    echo.
    echo   Da huy thao tac go cai dat.
    echo.
    pause
    exit /b 0
)

echo.
echo   Dang khoi dong trinh go cai dat...
echo.

set "SCRIPT_DIR=%~dp0"
cd /d "%TEMP%"

rem 1. Uu tien DataProtect.exe trong cung thu muc voi file bat nay
if exist "%SCRIPT_DIR%DataProtect.exe" (
    start "" /wait "%SCRIPT_DIR%DataProtect.exe" --uninstall --yes
    goto :check_result
)

rem 2. Uu tien C:\DataProtect\DataProtect.exe
if exist "C:\DataProtect\DataProtect.exe" (
    start "" /wait "C:\DataProtect\DataProtect.exe" --uninstall --yes
    goto :check_result
)

rem 3. Chay qua dist/DataProtect/DataProtect.exe
if exist "%SCRIPT_DIR%dist\DataProtect\DataProtect.exe" (
    start "" /wait "%SCRIPT_DIR%dist\DataProtect\DataProtect.exe" --uninstall --yes
    goto :check_result
)

rem 4. Fallback Python (neu trong moi truong lap trinh)
where python >nul 2>&1
if %ERRORLEVEL% equ 0 (
    python "%SCRIPT_DIR%main.py" --uninstall --yes
    goto :check_result
)

echo   [LOI] Khong tim thay DataProtect.exe hoac Python de chay trinh go cai dat!
echo   Vui long kiem tra lai thu muc cai dat C:\DataProtect.
pause
exit /b 1

:check_result
if errorlevel 1 (
    color 0C
    echo.
    echo ============================================================================
    echo   [LOI] QUA TRINH GO CAI DAT DA BI DUNG LAI DE BAO VE DU LIEU!
    echo   Loi mo khoa ket o Buoc 0 hoac nguoi dung huy bo. Du lieu van an toan.
    echo ============================================================================
    echo.
    pause
    exit /b 1
)

exit /b 0