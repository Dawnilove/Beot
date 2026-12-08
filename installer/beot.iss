; 벗 설치 프로그램(Inno Setup 6). 빌드: python build_exe.py (dist\beot 를 만든 뒤 이 스크립트로 dist\beot-setup-버전.exe 를 만든다)
; 관리자 권한 없이 내 폴더(AppData\Local\Programs\Beot)에 설치한다. 프로젝트 설정·데이터(내 폴더\Beot\host)는 지우지 않는다.
#ifndef MyAppVersion
  #define MyAppVersion "0.0.0"
#endif

[Setup]
AppId={{396E5DCC-B94B-4B38-86A0-57733EC64847}
AppName=벗
AppVersion={#MyAppVersion}
AppPublisher=Dawnilove
AppPublisherURL=https://dawnilove.github.io/Beot/
AppSupportURL=https://github.com/Dawnilove/Beot/issues
DefaultDirName={localappdata}\Programs\Beot
DefaultGroupName=벗
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=beot-setup-{#MyAppVersion}
SetupIconFile=..\ui\logo\beot.ico
UninstallDisplayIcon={app}\beot.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=no
ChangesEnvironment=yes

[Languages]
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"

[Tasks]
Name: "desktopicon"; Description: "바탕화면에 바로가기를 만든다"; Flags: unchecked
Name: "addtopath"; Description: "PowerShell에서 beot 명령을 바로 쓴다(PATH에 추가)"

[Files]
Source: "..\dist\beot\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
Source: "update_prep.ps1"; Flags: dontcopy

[Icons]
Name: "{autoprograms}\벗"; Filename: "{app}\beot.exe"
Name: "{autodesktop}\벗"; Filename: "{app}\beot.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Environment"; ValueType: expandsz; ValueName: "Path"; ValueData: "{olddata};{app}"; Tasks: addtopath; Check: NeedsAddPath(ExpandConstant('{app}'))

[Run]
Filename: "{app}\beot.exe"; Description: "벗을 실행한다"; Flags: nowait postinstall skipifsilent

[Code]
// PATH에 이 폴더가 이미 있으면 다시 넣지 않는다(대소문자 무시)
function NeedsAddPath(Dir: string): Boolean;
var
  P: string;
begin
  if not RegQueryStringValue(HKCU, 'Environment', 'Path', P) then
  begin
    Result := True;
    Exit;
  end;
  Result := Pos(';' + Lowercase(Dir) + ';', ';' + Lowercase(P) + ';') = 0;
end;

// 켜진 프로젝트나 열린 런처가 파일을 쥐고 있으면 지울 수 없다
function InUse(Path: string): Boolean;
begin
  Result := FileExists(Path) and not DeleteFile(Path);
end;

// update_prep.ps1: stop = 이 설치 폴더의 벗을 끄고 켜져 있던 프로젝트를 {tmp}\resume.txt에 적는다, resume = 그 프로젝트를 다시 켠다
function RunPrep(Mode: string): Boolean;
var
  Code: Integer;
begin
  if not FileExists(ExpandConstant('{tmp}\update_prep.ps1')) then
    ExtractTemporaryFile('update_prep.ps1');
  Result := Exec('powershell.exe', '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + ExpandConstant('{tmp}\update_prep.ps1') + '" -Mode ' + Mode
    + ' -App "' + ExpandConstant('{app}') + '" -List "' + ExpandConstant('{tmp}\resume.txt') + '"', '', SW_HIDE, ewWaitUntilTerminated, Code) and (Code = 0);
end;

// stop이 끈 프로젝트를 다시 켠다. 목록을 지워 두 번 켜지 않는다
procedure Resume();
begin
  if FileExists(ExpandConstant('{tmp}\resume.txt')) then
  begin
    RunPrep('resume');
    DeleteFile(ExpandConstant('{tmp}\resume.txt'));
  end;
end;

// 서버가 켜져 있어도 업데이트한다(사용자 2026-11-18): 끄고 설치한 뒤 CurStepChanged가 다시 켠다. 팀원 접속은 설치하는 동안만 끊긴다
// 끄지 못하면 바로 다시 켠다: 설치를 멈춘 채 프로젝트만 꺼져 남지 않게(도우미가 다시 시도하면 그때 또 끈다)
function PrepareToInstall(var NeedsRestart: Boolean): string;
begin
  Result := '';
  if not RunPrep('stop') or InUse(ExpandConstant('{app}\app\beot-cli.exe')) or InUse(ExpandConstant('{app}\beot.exe')) or InUse(ExpandConstant('{app}\app\tools\cloudflared.exe')) then
  begin
    Resume();
    Result := '벗을 끄지 못했다(앱 · 프로젝트 서버 · 터널이 파일을 쥐고 있다). 트레이 아이콘에서 종료한 뒤 설치를 다시 실행한다.';
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    Resume();
end;

// 설치 중 취소 · 오류(되돌리기)로 ssPostInstall에 닿지 못해도 끈 프로젝트를 다시 켠다
procedure DeinitializeSetup();
begin
  Resume();
end;

function InitializeUninstall(): Boolean;
begin
  Result := True;
  if FileExists(ExpandConstant('{app}\app\beot-cli.exe')) and not DeleteFile(ExpandConstant('{app}\app\beot-cli.exe')) then
  begin
    MsgBox('벗이 켜져 있다(프로젝트 서버가 돌고 있다). 프로젝트를 끄고 벗을 끝낸 뒤 제거를 다시 실행한다.', mbError, MB_OK);
    Result := False;
  end;
end;

// 제거할 때 PATH에서 이 폴더만 뺀다. 앱 설정이 켠 로그인 자동 실행(BeotApp, beot/app.py)도 지운다
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  P, Dir: string;
  I: Integer;
begin
  if CurUninstallStep <> usPostUninstall then Exit;
  RegDeleteValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', 'BeotApp');
  if not RegQueryStringValue(HKCU, 'Environment', 'Path', P) then Exit;
  Dir := ExpandConstant('{app}');
  I := Pos(';' + Lowercase(Dir), Lowercase(P));
  if I > 0 then
  begin
    Delete(P, I, Length(Dir) + 1);
    RegWriteExpandStringValue(HKCU, 'Environment', 'Path', P);
  end;
end;
