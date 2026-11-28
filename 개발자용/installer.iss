; 시간표 타이머 위젯 - Inno Setup 설치 프로그램 스크립트
; 빌드: build.bat 또는 "ISCC installer.iss"

#define MyAppName "시간표 타이머 위젯"
#define MyAppVersion "2.4.0"
#define MyAppPublisher "Schedule Timer Widget"
#define MyAppExeName "ScheduleTimerWidget.exe"

[Setup]
AppId={{8F3A2C51-9D64-4E7B-B2A7-6C1D5E9F0A42}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\ScheduleTimerWidget
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputDir=..
OutputBaseFilename=시간표타이머-위젯-설치
SetupIconFile=assets\icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"

[Tasks]
Name: "desktopicon"; Description: "바탕화면 바로가기 만들기"; GroupDescription: "추가 작업:"
Name: "startup"; Description: "Windows 시작 시 자동 실행하기"; GroupDescription: "추가 작업:"

[Files]
Source: "dist\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\{#MyAppName} 삭제"; Filename: "{uninstallexe}"
Name: "{userdesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon
Name: "{userstartup}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: startup

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{#MyAppName} 실행"; Flags: nowait postinstall skipifsilent

[Code]
// 설치 전 실행 중인 앱을 조용히 종료 — "파일 교체 실패" 오류 방지
// (앱이 안 떠 있으면 taskkill 이 실패해도 무시하고 진행)
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  Exec('taskkill', '/F /IM ScheduleTimerWidget.exe', '', SW_HIDE,
       ewWaitUntilTerminated, ResultCode);
  Sleep(500);   // 파일 핸들 해제 대기
  Result := '';  // 항상 설치 계속 (오류 무시)
end;
