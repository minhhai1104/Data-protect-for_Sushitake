[Setup]
AppId=DataProtect
AppName=DATA PROTECT
AppVersion=3.1.1
AppVerName=DATA PROTECT v3.1.1
AppPublisher=DATA PROTECT Security
DefaultDirName=C:\DataProtect
DefaultGroupName=DATA PROTECT
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputBaseFilename=DataProtect_Setup_v3.1.1
OutputDir=..\dist
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\DataProtect.exe
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
CloseApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Messages]
WelcomeLabel1=Chào mừng bạn đến với bộ cài đặt [name]
WelcomeLabel2=Ứng dụng sẽ được cài đặt vào máy tính của bạn.%n%nKhuyến nghị đóng các ứng dụng khác trước khi tiếp tục.
ClickNext=Bấm Tiếp tục để bắt đầu, hoặc Hủy bỏ để thoát.
ButtonNext=&Tiếp tục >
ButtonBack=< &Quay lại
ButtonInstall=&Cài đặt
ButtonFinish=&Hoàn tất
ButtonCancel=&Hủy bỏ
FinishedHeadingLabel=Cài đặt [name] hoàn tất
FinishedLabel=Ứng dụng [name] đã được cài đặt thành công vào máy tính của bạn.%n%nBảo vệ thời gian thực và khay Taskbar sẵn sàng.

[Tasks]
Name: "desktopicon"; Description: "Tạo biểu tượng DATA PROTECT ngoài màn hình Desktop"; GroupDescription: "Tùy chọn bổ sung:"; Flags: checkedonce
Name: "startup"; Description: "Khởi chạy ngầm bảo vệ cùng Windows ở khay Taskbar"; GroupDescription: "Tùy chọn bổ sung:"; Flags: checkedonce

[Files]
Source: "..\dist\DataProtect\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\DATA PROTECT"; Filename: "{app}\DataProtect.exe"
Name: "{group}\Gỡ cài đặt DATA PROTECT"; Filename: "{uninstallexe}"
Name: "{userdesktop}\DATA PROTECT"; Filename: "{app}\DataProtect.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "DataProtect"; ValueData: """{app}\DataProtect.exe"" --minimized"; Tasks: startup; Flags: uninsdeletevalue

[Run]
Filename: "{app}\DataProtect.exe"; Description: "Mở ứng dụng DATA PROTECT ngay sau khi hoàn tất"; Flags: nowait postinstall skipifsilent

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  Result := '';
  Exec('taskkill.exe', '/F /IM DataProtect.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

function InitializeUninstall(): Boolean;
var
  ResultCode: Integer;
  ExePath: String;
begin
  Result := True;
  ExePath := ExpandConstant('{app}\DataProtect.exe');
  if FileExists(ExePath) then
  begin
    if Exec(ExePath, '--uninstall --yes', ExpandConstant('{tmp}'), SW_SHOWNORMAL, ewWaitUntilTerminated, ResultCode) then
    begin
      if ResultCode <> 0 then
      begin
        Result := False;
      end;
    end
    else
    begin
      Result := True;
    end;
  end;
end;
