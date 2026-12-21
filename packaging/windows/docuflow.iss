; Inno Setup script for the Docuflow Windows installer.
; Built by build.ps1 -Installer (which passes the version from docuflow/__init__.py):
;   ISCC.exe /DAppVersion=1.2.3 /DNumericVersion=1.2.3 packaging\windows\docuflow.iss
; Input: the PyInstaller folder dist\Docuflow. Output: dist\Docuflow-<version>-windows-x64-setup.exe
;
; Installs per user by default (no administrator rights, %LOCALAPPDATA%\Programs\Docuflow); the first
; page lets the user choose "install for all users" instead. Settings and history in
; %LOCALAPPDATA%\Docuflow are never touched by the installer or the uninstaller.

#ifndef AppVersion
  #error Pass the version: ISCC /DAppVersion=1.2.3 /DNumericVersion=1.2.3 docuflow.iss
#endif
#ifndef NumericVersion
  #define NumericVersion AppVersion
#endif
#define SourceDir "..\..\dist\Docuflow"

[Setup]
; AppId identifies the installation for upgrades and uninstall - never change it.
AppId={{6B0F7E5C-3D1A-4C55-9C1B-5E2A8F0D7A41}
AppName=Docuflow
AppVersion={#AppVersion}
AppVerName=Docuflow {#AppVersion}
#ifdef RepoUrl
AppPublisherURL={#RepoUrl}
AppSupportURL={#RepoUrl}/issues
AppUpdatesURL={#RepoUrl}/releases
#endif
VersionInfoVersion={#NumericVersion}
VersionInfoProductVersion={#NumericVersion}
VersionInfoProductName=Docuflow
VersionInfoDescription=Docuflow Setup
DefaultDirName={autopf}\Docuflow
DefaultGroupName=Docuflow
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; Windows 10 1809 - the oldest version Qt 6 supports
MinVersion=10.0.17763
OutputDir=..\..\dist
OutputBaseFilename=Docuflow-{#AppVersion}-windows-x64-setup
SetupIconFile=..\..\docuflow\assets\icons\app.ico
UninstallDisplayIcon={app}\Docuflow.exe
UninstallDisplayName=Docuflow
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[InstallDelete]
; Remove the previous version's libraries first so an upgrade never mixes old and new files.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Docuflow"; Filename: "{app}\Docuflow.exe"
Name: "{autodesktop}\Docuflow"; Filename: "{app}\Docuflow.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Docuflow.exe"; Description: "{cm:LaunchProgram,Docuflow}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Files the app may create next to itself (not user data, which lives in %LOCALAPPDATA%\Docuflow).
Type: filesandordirs; Name: "{app}\_internal\__pycache__"
