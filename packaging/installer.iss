; ISCC /DAppVersion=1.0.0 packaging\installer.iss
#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif
#define Exe "KB-POKER-MIND.exe"

[Setup]
AppId={{6B0E7C1B-5E0B-4B53-9B5D-9E1C7A2F4D10}
AppName=KB POKER MIND
AppVersion={#AppVersion}
AppPublisher=Castro Labs
DefaultDirName={autopf}\KB POKER MIND
DefaultGroupName=KB POKER MIND
DisableProgramGroupPage=yes
; Instalación por usuario: no pide permisos de administrador.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir=..\dist
OutputBaseFilename=KB-POKER-MIND-Setup-x64
SetupIconFile=..\src\kbpoker\data\icon.ico
UninstallDisplayIcon={app}\{#Exe}
UninstallDisplayName=KB POKER MIND
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; Al actualizar no deben quedar bibliotecas de la versión anterior.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\KB-POKER-MIND\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\docs\MANUAL.md"; DestDir: "{app}"; DestName: "Manual.txt"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\KB POKER MIND\KB POKER MIND"; Filename: "{app}\{#Exe}"
Name: "{autoprograms}\KB POKER MIND\Manual"; Filename: "{app}\Manual.txt"
Name: "{autoprograms}\KB POKER MIND\Desinstalar KB POKER MIND"; Filename: "{uninstallexe}"
Name: "{autodesktop}\KB POKER MIND"; Filename: "{app}\{#Exe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#Exe}"; Description: "{cm:LaunchProgram,KB POKER MIND}"; Flags: nowait postinstall skipifsilent

[Code]
procedure CurUninstallStepChanged(Step: TUninstallStep);
var
  Prefs: String;
begin
  if Step = usPostUninstall then
  begin
    Prefs := ExpandConstant('{userappdata}\Castro Labs\KB POKER MIND');
    if DirExists(Prefs) and not UninstallSilent then
      if MsgBox('¿Eliminar también tus preferencias?', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      begin
        DelTree(Prefs, True, True, True);
        RemoveDir(ExpandConstant('{userappdata}\Castro Labs'));
      end;
  end;
end;
