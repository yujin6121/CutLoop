; CutLoop Windows 설치 프로그램 스크립트 (Inno Setup 6)
#ifndef MyAppVersion
  #define MyAppVersion "0.1.0"
#endif

[Setup]
AppId={{C7B8E42A-6F31-4D8B-9B73-8F24C6A3D912}
AppName=CutLoop
AppVersion={#MyAppVersion}
AppPublisher=CutLoop
AppPublisherURL=https://github.com/yujin6121/CutLoop
AppSupportURL=https://github.com/yujin6121/CutLoop/issues
DefaultDirName={localappdata}\Programs\CutLoop
DefaultGroupName=CutLoop
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist
OutputBaseFilename=CutLoop-Windows-Setup
; LZMA2 + 64MB 사전으로 Qt/FFmpeg 바이너리까지 한 덩어리로 압축한다.
; SolidCompression=yes 로 파일 간 중복 문자열/코드 조각도 함께 압축된다.
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
RestartApplications=yes
UninstallDisplayIcon={app}\CutLoop.exe

[Tasks]
Name: "desktopicon"; Description: "바탕화면에 바로 가기 만들기"; GroupDescription: "추가 아이콘:"; Flags: unchecked

[Files]
Source: "..\dist\CutLoop\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\CutLoop"; Filename: "{app}\CutLoop.exe"
Name: "{group}\CutLoop 제거"; Filename: "{uninstallexe}"
Name: "{autodesktop}\CutLoop"; Filename: "{app}\CutLoop.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\CutLoop.exe"; Description: "CutLoop 실행"; Flags: nowait postinstall skipifsilent
