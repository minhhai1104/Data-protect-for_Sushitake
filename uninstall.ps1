# ============================================================================
# DATA PROTECT — FULL UNINSTALL SCRIPT (POWERSHELL VERSION)
# Tự động giải mã khôi phục toàn bộ két dữ liệu về PC trước khi gỡ sạch sẽ
# ============================================================================
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$Host.UI.RawUI.WindowTitle = "DATA PROTECT — Gỡ Cài Đặt Toàn Diện"

Clear-Host
Write-Host "============================================================================" -ForegroundColor Red
Write-Host "       🗑️ TRÌNH GỠ CÀI ĐẶT TOÀN DIỆN — DATA PROTECT (BƯỚC 0 -> 7)" -ForegroundColor Yellow
Write-Host "============================================================================" -ForegroundColor Red
Write-Host ""
Write-Host "  Quy trình sẽ tự động thực hiện tuần tự:" -ForegroundColor Cyan
Write-Host "  [Bước 0] 🔍 Giải mã và KHÔI PHỤC TOÀN BỘ Két Dữ Liệu và Zalo về máy tính."
Write-Host "           (Nếu mở khóa thất bại, hệ thống tự động DỪNG để bảo vệ dữ liệu)"
Write-Host "  [Bước 1] 🛑 Đóng toàn bộ tiến trình ứng dụng đang chạy ngầm / System Tray."
Write-Host "  [Bước 2] ⚙️ Xóa ứng dụng khỏi khởi động cùng Windows (Registry Startup)."
Write-Host "  [Bước 3] 📁 Xóa sạch thư mục cài đặt ứng dụng (C:\DataProtect)."
Write-Host "  [Bước 4] 🗃️ Xóa dữ liệu cấu hình, cơ sở dữ liệu và khóa máy (AppData)."
Write-Host "  [Bước 5] 🔐 Dọn sạch thông tin mật khẩu trong Windows Credential Manager."
Write-Host "  [Bước 6] 🗄️ Dọn dẹp các tệp két mã hóa (.dat) trên ổ đĩa."
Write-Host "  [Bước 7] 🌐 Hủy đăng ký thiết bị trên Cloud Relay & báo về Telegram."
Write-Host ""
Write-Host "============================================================================" -ForegroundColor Red
Write-Host ""

$confirm = Read-Host "Bạn có chắc chắn muốn gỡ cài đặt không? (Nhập 'Y' để tiếp tục, phím khác để hủy)"
if ($confirm -ne 'Y' -and $confirm -ne 'y') {
    Write-Host "`n  ❌ Đã hủy thao tác gỡ cài đặt." -ForegroundColor Yellow
    exit 0
}

Write-Host "`n  ⏳ Đang khởi động trình gỡ cài đặt...`n" -ForegroundColor Green

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path

# Nhả khóa thư mục hiện tại trước khi gọi uninstaller
Set-Location $env:TEMP

$exeTarget = $null
$isPython = $false

# 1. Ưu tiên DataProtect.exe trong cùng thư mục
$localExe = Join-Path $scriptDir "DataProtect.exe"
if (Test-Path $localExe) {
    $exeTarget = $localExe
} elseif (Test-Path "C:\DataProtect\DataProtect.exe") {
    $exeTarget = "C:\DataProtect\DataProtect.exe"
} elseif (Test-Path (Join-Path $scriptDir "dist\DataProtect\DataProtect.exe")) {
    $exeTarget = Join-Path $scriptDir "dist\DataProtect\DataProtect.exe"
} else {
    $pythonCmd = Get-Command python -ErrorAction SilentlyContinue
    if ($pythonCmd -and (Test-Path (Join-Path $scriptDir "main.py"))) {
        $isPython = $true
        $exeTarget = Join-Path $scriptDir "main.py"
    }
}

if (-not $exeTarget) {
    Write-Host "  ❌ KHÔNG TÌM THẤY DataProtect.exe hoặc môi trường Python để chạy trình gỡ cài đặt!" -ForegroundColor Red
    Read-Host "Bấm Enter để thoát..."
    exit 1
}

if ($isPython) {
    $proc = Start-Process -FilePath "python" -ArgumentList @($exeTarget, "--uninstall", "--yes") -Wait -PassThru -NoNewWindow
} else {
    $proc = Start-Process -FilePath $exeTarget -ArgumentList @("--uninstall", "--yes") -Wait -PassThru
}

if ($proc.ExitCode -ne 0) {
    Write-Host "`n============================================================================" -ForegroundColor Red
    Write-Host "  ❌ LỖI: QUÁ TRÌNH GỠ CÀI ĐẶT ĐÃ BỊ DỪNG LẠI ĐỂ BẢO VỆ DỮ LIỆU!" -ForegroundColor Yellow
    Write-Host "  Lỗi mở khóa két ở Bước 0 hoặc người dùng hủy bỏ. Dữ liệu trên PC được giữ an toàn." -ForegroundColor Yellow
    Write-Host "============================================================================" -ForegroundColor Red
    Read-Host "`nBấm Enter để thoát..."
    exit $proc.ExitCode
}

exit 0