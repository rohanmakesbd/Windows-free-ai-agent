#define AppName "ROHAN DESKTOP AI"
#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif
#define AppExeName "ROHAN_DESKTOP_AI.exe"

[Setup]
AppId={{8B5E5A73-76C1-4C73-962A-85A4BE3D741A}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=rohanmakesbd
AppPublisherURL=https://github.com/rohanmakesbd/Windows-free-ai-agent
AppSupportURL=https://github.com/rohanmakesbd/Windows-free-ai-agent/issues
DefaultDirName={localappdata}\Programs\ROHAN_DESKTOP_AI
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
UninstallDisplayIcon={app}\{#AppExeName}
SetupIconFile=assets\app.ico
OutputDir=installer-output
OutputBaseFilename=ROHAN_DESKTOP_AI-{#AppVersion}-Setup
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
Uninstallable=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: unchecked

[Files]
Source: "dist\ROHAN_DESKTOP_AI\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExeName}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExeName}"; Description: "Launch {#AppName}"; Flags: postinstall nowait skipifsilent
