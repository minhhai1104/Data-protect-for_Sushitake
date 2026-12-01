[Setup]
AppId=DataProtect
AppName=DATA PROTECT
AppVersion=3.1.3
AppVerName=DATA PROTECT v3.1.3
AppPublisher=DATA PROTECT Security
VersionInfoVersion=3.1.3.0
VersionInfoProductVersion=3.1.3.0
DefaultDirName=C:\DataProtect
DefaultGroupName=DATA PROTECT
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
CreateUninstallRegKey=not IsPortableTest
OutputBaseFilename=DataProtect_Setup_v3.1.3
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
Name: "desktopicon"; Description: "Tạo biểu tượng DATA PROTECT ngoài màn hình Desktop"; GroupDescription: "Tùy chọn bổ sung:"; Flags: checkedonce; Check: not IsPortableTest
Name: "startup"; Description: "Khởi chạy ngầm bảo vệ cùng Windows ở khay Taskbar"; GroupDescription: "Tùy chọn bổ sung:"; Flags: checkedonce; Check: not IsPortableTest

[Files]
Source: "..\dist\DataProtect\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\DATA PROTECT"; Filename: "{app}\DataProtect.exe"; Check: not IsPortableTest
Name: "{group}\Gỡ cài đặt DATA PROTECT"; Filename: "{uninstallexe}"; Check: not IsPortableTest
Name: "{userdesktop}\DATA PROTECT"; Filename: "{app}\DataProtect.exe"; Tasks: desktopicon; Check: not IsPortableTest

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "DataProtect"; ValueData: """{app}\DataProtect.exe"" --minimized"; Tasks: startup; Flags: uninsdeletevalue; Check: not IsPortableTest

[Run]
Filename: "{app}\DataProtect.exe"; Description: "Mở ứng dụng DATA PROTECT ngay sau khi hoàn tất"; Flags: nowait postinstall skipifsilent
Filename: "{app}\DataProtect.exe"; Flags: nowait; Check: ShouldRestartUI
Filename: "{app}\DataProtect.exe"; Parameters: "--minimized"; Flags: nowait; Check: ShouldRestartMinimized

[Code]
const
  SYNCHRONIZE = $00100000;
  PROCESS_TERMINATE = $0001;
  WAIT_OBJECT_0 = 0;

function OpenProcess(dwDesiredAccess: DWORD; bInheritHandle: BOOL; dwProcessId: DWORD): THandle;
  external 'OpenProcess@kernel32.dll stdcall';
function WaitForSingleObject(hHandle: THandle; dwMilliseconds: DWORD): DWORD;
  external 'WaitForSingleObject@kernel32.dll stdcall';
function TerminateProcess(hProcess: THandle; uExitCode: UINT): BOOL;
  external 'TerminateProcess@kernel32.dll stdcall';
function CloseHandle(hObject: THandle): BOOL;
  external 'CloseHandle@kernel32.dll stdcall';

function IsPortableTest(): Boolean;
begin
  Result := (ExpandConstant('{param:PORTABLETEST|0}') = '1');
end;

function ShouldRestartUI(): Boolean;
begin
  Result := WizardSilent and (ExpandConstant('{param:NOAUTORESTART|0}') <> '1') and (ExpandConstant('{param:OPENUI|0}') = '1');
end;

function ShouldRestartMinimized(): Boolean;
begin
  Result := WizardSilent and (ExpandConstant('{param:NOAUTORESTART|0}') <> '1') and (ExpandConstant('{param:OPENUI|0}') <> '1');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
  WaitPidStr: String;
  WaitPid: Integer;
  ProcHandle: THandle;
  WaitRes: DWORD;
begin
  Result := '';
  WaitPidStr := Trim(ExpandConstant('{param:WAITPID|}'));
  if WaitPidStr <> '' then
  begin
    WaitPid := StrToIntDef(WaitPidStr, 0);
    if WaitPid > 0 then
    begin
      ProcHandle := OpenProcess(SYNCHRONIZE or PROCESS_TERMINATE, False, WaitPid);
      if ProcHandle <> 0 then
      begin
        WaitRes := WaitForSingleObject(ProcHandle, 3000);
        if WaitRes <> WAIT_OBJECT_0 then
        begin
          TerminateProcess(ProcHandle, 0);
          WaitForSingleObject(ProcHandle, 2000);
          Exec('taskkill.exe', '/F /PID ' + IntToStr(WaitPid), '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
        end;
        CloseHandle(ProcHandle);
      end
      else
      begin
        Exec('taskkill.exe', '/F /PID ' + IntToStr(WaitPid), '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
      end;
      Sleep(500);
    end;
  end
  else if not IsPortableTest() then
  begin
    Exec('taskkill.exe', '/F /IM DataProtect.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    Sleep(800);
  end;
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
