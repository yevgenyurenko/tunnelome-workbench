; Reusable Inno Setup 6 installer script for Tunnelome Workbench
; Built via: python packaging\build_windows_installer.py
; Per-user installation without administrator privileges.

#ifndef AppVersion
  #define AppVersion "0.1.0-beta.2"
#endif
#ifndef SourceDir
  #define SourceDir "..\..\build\windows_stage"
#endif
#ifndef OutputDir
  #define OutputDir "..\..\dist"
#endif
#ifndef OutputBaseFilename
  #define OutputBaseFilename "Tunnelome_Workbench_0.1.0-beta.2_Setup"
#endif
#ifndef IconFile
  #define IconFile "..\assets\tunnelome.ico"
#endif

[Setup]
AppId={{8F54C7B2-6A1F-4B9E-9D4A-3B7E8C2F1A03}
AppName=Tunnelome Workbench
AppVersion={#AppVersion}
AppVerName=Tunnelome Workbench {#AppVersion}
AppPublisher=Tunnelome Project (Private Beta)
DefaultDirName={autopf}\Tunnelome Workbench
DefaultGroupName=Tunnelome Workbench
DisableProgramGroupPage=yes
AllowNoIcons=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutputDir}
OutputBaseFilename={#OutputBaseFilename}
SetupIconFile={#IconFile}
UninstallDisplayIcon={app}\packaging\assets\tunnelome.ico
UninstallDisplayName=Tunnelome Workbench {#AppVersion}
Compression=lzma2/normal
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
ChangesEnvironment=no
DisableWelcomePage=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Tunnelome Workbench"; Filename: "{app}\runtime\python\pythonw.exe"; Parameters: """{app}\packaging\desktop_launcher.py"""; WorkingDir: "{app}"; IconFilename: "{app}\packaging\assets\tunnelome.ico"; Comment: "Launch Tunnelome Workbench (offline local GUI)"
Name: "{group}\Stop Tunnelome Workbench"; Filename: "{app}\runtime\python\pythonw.exe"; Parameters: """{app}\packaging\desktop_launcher.py"" --stop"; WorkingDir: "{app}"; IconFilename: "{app}\packaging\assets\tunnelome.ico"; Comment: "Cleanly stop the running Tunnelome Workbench server"
Name: "{group}\Tunnelome Workbench (Terminal Diagnostics)"; Filename: "{app}\runtime\python\python.exe"; Parameters: """{app}\packaging\desktop_launcher.py"" --headless"; WorkingDir: "{app}"; IconFilename: "{app}\packaging\assets\tunnelome.ico"; Comment: "Launch with console output for troubleshooting"
Name: "{group}\Quick Start Guide"; Filename: "{app}\userdocs\Tunnelome_Workbench_Quick_Start.pdf"
Name: "{group}\Scientific Tutorial"; Filename: "{app}\userdocs\Tunnelome_Workbench_Scientific_Tutorial.pdf"
Name: "{group}\Demonstration datasets"; Filename: "{app}\demos"
Name: "{group}\{cm:UninstallProgram,Tunnelome Workbench}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Tunnelome Workbench"; Filename: "{app}\runtime\python\pythonw.exe"; Parameters: """{app}\packaging\desktop_launcher.py"""; WorkingDir: "{app}"; IconFilename: "{app}\packaging\assets\tunnelome.ico"; Tasks: desktopicon; Comment: "Launch Tunnelome Workbench (offline local GUI)"

[Run]
Filename: "{app}\runtime\python\pythonw.exe"; Parameters: """{app}\packaging\desktop_launcher.py"""; WorkingDir: "{app}"; Description: "{cm:LaunchProgram,Tunnelome Workbench}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{app}\runtime\python\pythonw.exe"; Parameters: """{app}\packaging\desktop_launcher.py"" --stop"; RunOnceId: "StopTunnelomeWorkbench"; Flags: runhidden skipifdoesntexist

[UninstallDelete]
Type: filesandordirs; Name: "{app}\tunnelome_core\__pycache__"
Type: filesandordirs; Name: "{app}\tunnelome_gui\__pycache__"
Type: filesandordirs; Name: "{app}\packaging\__pycache__"
