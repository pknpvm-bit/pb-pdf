; Inno Setup script for PB PDF  (compiled by GitHub Actions)
#define MyAppName "PB PDF"
#define MyAppVersion "1.3.0"
#define MyAppExe "PBPDF.exe"

[Setup]
AppId={{8F4E2B1C-6D3A-4E5F-9B7C-1A2B3C4D5E6F}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher=PB
DefaultDirName={autopf}\PB PDF
DefaultGroupName=PB PDF
DisableProgramGroupPage=yes
OutputDir=..\dist_installer
OutputBaseFilename=PB-PDF-Setup
SetupIconFile=..\assets\pbpdf.ico
UninstallDisplayIcon={app}\{#MyAppExe}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ChangesAssociations=yes

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "assoc"; Description: "Open PDF files with PB PDF (then choose PB PDF as default in Windows Settings)"; GroupDescription: "File types:"; Flags: unchecked

[Files]
Source: "..\dist\PBPDF\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "..\build\tesseract\*"; DestDir: "{app}\tesseract"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\PB PDF"; Filename: "{app}\{#MyAppExe}"
Name: "{autodesktop}\PB PDF"; Filename: "{app}\{#MyAppExe}"; Tasks: desktopicon

[Registry]
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.pdf\shell\PBPDFCompress"; ValueType: string; ValueName: ""; ValueData: "PB PDF: Compress"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.pdf\shell\PBPDFCompress\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExe}"" --compress ""%1"""
Root: HKA; Subkey: "Software\Classes\PBPDF.pdf"; ValueType: string; ValueName: ""; ValueData: "PDF Document"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\PBPDF.pdf\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\{#MyAppExe},0"
Root: HKA; Subkey: "Software\Classes\PBPDF.pdf\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExe}"" ""%1"""
Root: HKA; Subkey: "Software\Classes\.pdf\OpenWithProgids"; ValueType: string; ValueName: "PBPDF.pdf"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\.pdf"; ValueType: string; ValueName: ""; ValueData: "PBPDF.pdf"; Tasks: assoc
; make PB PDF show up in Settings > Apps > Default apps
Root: HKA; Subkey: "Software\Classes\Applications\{#MyAppExe}"; ValueType: string; ValueName: "FriendlyAppName"; ValueData: "PB PDF"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\Applications\{#MyAppExe}\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExe}"" ""%1"""
Root: HKA; Subkey: "Software\Classes\Applications\{#MyAppExe}\SupportedTypes"; ValueType: string; ValueName: ".pdf"; ValueData: ""
Root: HKA; Subkey: "Software\PBSoft\PBPDF\Capabilities"; ValueType: string; ValueName: "ApplicationName"; ValueData: "PB PDF"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\PBSoft\PBPDF\Capabilities"; ValueType: string; ValueName: "ApplicationDescription"; ValueData: "PDF reader and editor (Bangla + English)"
Root: HKA; Subkey: "Software\PBSoft\PBPDF\Capabilities\FileAssociations"; ValueType: string; ValueName: ".pdf"; ValueData: "PBPDF.pdf"
Root: HKA; Subkey: "Software\RegisteredApplications"; ValueType: string; ValueName: "PBPDF"; ValueData: "Software\PBSoft\PBPDF\Capabilities"; Flags: uninsdeletevalue

[Run]
Filename: "{app}\{#MyAppExe}"; Description: "Start PB PDF"; Flags: nowait postinstall skipifsilent
