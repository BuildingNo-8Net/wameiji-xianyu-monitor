; 由 build.py 调用。装到当前用户目录，不需要管理员权限。
#define Ver "2.0.0"
[Setup]
AppId={{6B0C4B0E-6B0B-4B53-9C55-9E0B7C2D4A17}
AppName=Kuro 闲鱼猎手
AppVersion={#Ver}
AppPublisher=Kuro
DefaultDirName={localappdata}\Programs\Kuro
DefaultGroupName=Kuro
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
MinVersion=10.0
OutputDir=..\dist
OutputBaseFilename=Kuro-Setup-{#Ver}
SetupIconFile=..\app\kuro.ico
UninstallDisplayIcon={app}\app\kuro.ico
UninstallDisplayName=Kuro 闲鱼猎手
WizardStyle=modern
WizardImageFile=..\build\side.bmp
WizardSmallImageFile=..\build\small.bmp
DisableWelcomePage=no
Compression=lzma2/max
SolidCompression=yes
CloseApplications=no
VersionInfoVersion={#Ver}

[Languages]
Name: "zh"; MessagesFile: "ChineseSimplified.isl"

[Messages]
WelcomeLabel1=你好，我是 Kuro
WelcomeLabel2=我每天去挖煤姬找日版 CD，再到闲鱼比价，把有利润的摆给你看。%n%n装好后还要做两件事：装 ego lite，再登录一次挖煤姬和闲鱼。打开后我会一步步带你做。
FinishedHeadingLabel=装好了
FinishedLabelNoIcons=以后双击桌面的 Kuro 图标就能打开。
FinishedLabel=以后双击桌面的 Kuro 图标就能打开。

[Tasks]
Name: "desktop"; Description: "在桌面放一个 Kuro 图标"

[Files]
Source: "..\app\*.py"; DestDir: "{app}\app"; Excludes: "test_*.py"; Flags: ignoreversion
Source: "..\app\collect.mjs"; DestDir: "{app}\app"; Flags: ignoreversion
Source: "..\app\kuro.ico"; DestDir: "{app}\app"; Flags: ignoreversion
Source: "..\app\web\*"; DestDir: "{app}\app\web"; Flags: ignoreversion
Source: "..\build\runtime\*"; DestDir: "{app}\runtime"; Flags: ignoreversion recursesubdirs
Source: "..\kuro.cmd"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\启动 Kuro.cmd"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\AGENTS.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\CLAUDE.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autodesktop}\Kuro 闲鱼猎手"; Filename: "{app}\runtime\pythonw.exe"; Parameters: """{app}\app\server.py"""; WorkingDir: "{app}\app"; IconFilename: "{app}\app\kuro.ico"; Comment: "打开 Kuro 选货台"; Tasks: desktop
Name: "{group}\Kuro 闲鱼猎手"; Filename: "{app}\runtime\pythonw.exe"; Parameters: """{app}\app\server.py"""; WorkingDir: "{app}\app"; IconFilename: "{app}\app\kuro.ico"; Comment: "打开 Kuro 选货台"
Name: "{group}\卸载 Kuro"; Filename: "{uninstallexe}"

[Run]
Filename: "{app}\runtime\pythonw.exe"; Parameters: """{app}\app\server.py"""; WorkingDir: "{app}\app"; Description: "现在打开 Kuro"; Flags: postinstall nowait skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\app\__pycache__"

[Code]
procedure StopKuro;
var R: Integer;
begin
  if FileExists(ExpandConstant('{app}\app\cli.py')) then
    if Exec(ExpandConstant('{app}\runtime\python.exe'), ExpandConstant('-X utf8 "{app}\app\cli.py" stop'), '', SW_HIDE, ewWaitUntilTerminated, R) then
      Sleep(2500);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  StopKuro;  { 升级时先退出旧的，找货记录不动 }
  Result := '';
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
var S: AnsiString; F: String;
begin
  if Step = usUninstall then begin
    StopKuro;
    F := ExpandConstant('{userstartup}\Kuro.cmd');
    if LoadStringFromFile(F, S) and (Pos(ExpandConstant('{app}'), UTF8Decode(S)) > 0) then DeleteFile(F);
  end;
  if (Step = usPostUninstall) and DirExists(ExpandConstant('{app}\app\data')) then
    if SuppressibleMsgBox('要一起删除找货记录和箱子记录吗？' + #13#10 + '选“否”会留着，以后重装还能接着用。', mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then
      DelTree(ExpandConstant('{app}'), True, True, True);
end;
