; Instalador: "iscc /DVersion=0.2.0 tools\windows\airken.iss" cria dist\airken-instalador.exe.
; Instala só para o usuário, sem pedir administrador. O que a pessoa ensinou e ajustou fica em
; %LOCALAPPDATA%\airken e nunca é tocado.

[Setup]
AppId={{7C6E0E0B-6B0B-4B7B-9C55-5D1F0A5A1E11}
AppName=airken
AppVersion={#Version}
AppPublisher=airken
AppPublisherURL=https://github.com/alexzjss/airken
DefaultDirName={localappdata}\Programs\airken
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir=..\..\dist
OutputBaseFilename=airken-instalador
SetupIconFile=airken.ico
UninstallDisplayIcon={app}\airken.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "pt"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "desktop"; Description: "Criar um atalho na área de trabalho"; Flags: unchecked

[InstallDelete]
; Sobras da versão anterior podem ser carregadas no lugar das novas
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\..\dist\airken\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\airken"; Filename: "{app}\airken.exe"
Name: "{autodesktop}\airken"; Filename: "{app}\airken.exe"; Tasks: desktop

[Registry]
; O airken escreve isto quando a pessoa pede para iniciar com o Windows; aqui só se remove
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueName: "airken"; ValueType: none; Flags: uninsdeletevalue dontcreatekey

[Run]
Filename: "{app}\airken.exe"; Description: "Abrir o airken"; Flags: nowait postinstall
