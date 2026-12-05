; SSTW (School Schedule Timer Widget) - Inno Setup 설치 프로그램 스크립트
; 빌드: build.bat 또는 "ISCC installer.iss"

#define MyAppName "SSTW"
; 버전은 앱의 APP_VERSION 에서 빌드 시 자동 동기화됨 — gen_ver.py 가 이 줄을 갱신한다 (사용자 제보: 2.7.0 표시 문제)
#define MyAppVersion "2.12.16"
#define MyAppPublisher "Schedule Timer Widget"
#define MyAppExeName "SSTW.exe"

[Setup]
AppId={{8F3A2C51-9D64-4E7B-B2A7-6C1D5E9F0A42}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\SSTW
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputDir=..
; 설치 파일 이름은 영문 필수 — 한글 파일명은 Inno {srcexe} 확장에서 깨진다(교훈)
OutputBaseFilename=SSTW-setup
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
Filename: "{app}\{#MyAppExeName}"; Flags: nowait; Check: ShouldAutoRun

[Code]
function ShouldAutoRun: Boolean;
begin
  // 무음 모드(= 업데이트)에서는 마법사가 없으므로 여기서 앱을 다시 띄운다
  Result := WizardSilent;
end;

// 커맨드라인에 무음 플래그가 있는지 (이 Inno 버전 호환 — GetCmdTail 사용)
function IsSilentCmd: Boolean;
var
  t: String;
begin
  t := UpperCase(GetCmdTail);
  Result := (Pos('/VERYSILENT', t) > 0) or (Pos('/SILENT', t) > 0)
            or (Pos('/NOCANCEL', t) > 0);
end;

// 이미 설치돼 있으면(= 업데이트) 마법사 없이 완전 무음 교체 후 앱 재시작
// — 무음 방식: 업데이트에 설치 창이 절대 뜨지 않는다
function InitializeSetup(): Boolean;
var
  appPath, srcexe: String;
  rc: Integer;
  alreadySilent: Boolean;
begin
  Result := True;
  alreadySilent := IsSilentCmd;
  appPath := ExpandConstant('{localappdata}\Programs\ScheduleTimerWidget\{#MyAppExeName}');
  if not FileExists(appPath) then
    appPath := ExpandConstant('{autopf}\SSTW\{#MyAppExeName}');
  if FileExists(appPath) and not alreadySilent then
  begin
    // 업데이트: 자기 자신을 완전 무음(/VERYSILENT)으로 재실행하고
    // 이 마법사는 아무것도 보여주지 않고 즉시 종료한다.
    // (자식은 alreadySilent 가드로 진짜 설치를 수행 — 재귀 없음)
    // /TASKS="" → 기존 바로가기·시작프로그램 설정을 그대로 보존
    srcexe := ExpandConstant('{srcexe}');
    // 설치 프로세스 자신의 재실행은 보안 정책으로 막히는 경우가 있어
    // cmd 를 거쳐 분리 실행한다 (start = 새 프로세스 그룹)
    // 설치 프로세스 자신의 재실행은 보안 정책으로 막힐 수 있어
    // cmd 를 거쳐 분리 실행한다 (start = 새 프로세스 그룹)
    // ※ 설치 파일 이름은 영문 필수 — 한글 파일명은 경로가 깨져 실행이 거부된다
    Exec('cmd.exe', '/C start "" "' + srcexe + '" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /TASKS=""',
         '', SW_HIDE, ewNoWait, rc);
    Result := False;
  end;
end;

// 설치 전 실행 중인 앱을 조용히 종료 — "파일 교체 실패" 오류 방지
// (앱이 안 떠 있으면 taskkill 이 실패해도 무시하고 진행)
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  Exec('taskkill', '/F /IM SSTW.exe', '', SW_HIDE,
       ewWaitUntilTerminated, ResultCode);
  Exec('taskkill', '/F /IM ScheduleTimerWidget.exe', '', SW_HIDE,
       ewWaitUntilTerminated, ResultCode);
  Sleep(500);   // 파일 핸들 해제 대기
  // 구 이름 단축아이콘 정리 (이름이 SSTW 로 바뀜)
  DeleteFile(ExpandConstant('{userdesktop}\시간표 타이머 위젯.lnk'));
  DeleteFile(ExpandConstant('{userstartup}\시간표 타이머 위젯.lnk'));
  DeleteFile(ExpandConstant('{userdesktop}\ScheduleTimerWidget.lnk'));
  DeleteFile(ExpandConstant('{userstartup}\ScheduleTimerWidget.lnk'));
  Result := '';  // 항상 설치 계속 (오류 무시)
end;


// -- 제거 시: 사용자 데이터(학교·시간표·메모·D-Day) 보관/삭제를 선택 (사용자 요청) --
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
begin
  if CurUninstallStep = usUninstall then
  begin
    DataDir := ExpandConstant('{userappdata}\SSTW');
    if DirExists(DataDir) then
    begin
      // 무음(업데이트 중 자동 제거)에는 절대 묻지 않고 데이터를 보관한다
      if UninstallSilent() then
        exit;
      if MsgBox('프로그램과 함께 저장된 데이터(학교·시간표·메모·D-Day)도 완전히 삭제할까요?'
                + #13#10#13#10 + '예 = 데이터까지 모두 삭제 (완전히 지움)'
                + #13#10 + '아니오 = 데이터는 보관 (다시 설치하면 그대로 복원)',
                mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
        DelTree(DataDir, True, True, True);
    end;
  end;
end;
