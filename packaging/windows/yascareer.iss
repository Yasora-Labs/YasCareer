; Inno Setup. iscc /DAppVersion=0.1.0 /DSourceDir=..\..\dist-desktop\YasCareer yascareer.iss
#define AppExe "YasCareer.exe"
[Setup]
AppId={{6B0E5F4A-3C1D-4E8B-9A57-0A1B2C3D4E5F}
AppName=YasCareer
AppVersion={#AppVersion}
AppPublisher=Yasora Labs
DefaultDirName={autopf}\YasCareer
DefaultGroupName=YasCareer
OutputDir=..\..\dist-desktop
OutputBaseFilename=YasCareer-{#AppVersion}-windows-x64-setup
ArchitecturesInstallIn64BitMode=x64compatible
ArchitecturesAllowed=x64compatible
; Per-user by default (no admin prompt); the user may choose all users.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
Compression=lzma2
SolidCompression=yes
ChangesAssociations=yes
[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
[Icons]
Name: "{group}\YasCareer"; Filename: "{app}\{#AppExe}"
; 'Send to' shortcut (trivial: one shortcut, removed on uninstall)
Name: "{sendto}\YasCareer"; Filename: "{app}\{#AppExe}"
[Registry]
; Registers YasCareer as an 'Open with' candidate only; it never becomes the default handler.
Root: HKA; Subkey: "Software\Classes\Applications\{#AppExe}"; ValueType: string; ValueName: "FriendlyAppName"; ValueData: "YasCareer"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\Applications\{#AppExe}\shell\open\command"; ValueType: string; ValueData: """{app}\{#AppExe}"" ""%1"""
Root: HKA; Subkey: "Software\Classes\Applications\{#AppExe}\SupportedTypes"; ValueType: string; ValueName: ".pdf"; ValueData: ""
Root: HKA; Subkey: "Software\Classes\Applications\{#AppExe}\SupportedTypes"; ValueType: string; ValueName: ".txt"; ValueData: ""
Root: HKA; Subkey: "Software\Classes\Applications\{#AppExe}\SupportedTypes"; ValueType: string; ValueName: ".md"; ValueData: ""
Root: HKA; Subkey: "Software\Classes\Applications\{#AppExe}\SupportedTypes"; ValueType: string; ValueName: ".json"; ValueData: ""
Root: HKA; Subkey: "Software\Classes\.pdf\OpenWithList\{#AppExe}"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\.txt\OpenWithList\{#AppExe}"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\.md\OpenWithList\{#AppExe}"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\.json\OpenWithList\{#AppExe}"; Flags: uninsdeletekey
[Run]
Filename: "{app}\{#AppExe}"; Description: "Launch YasCareer"; Flags: nowait postinstall skipifsilent
