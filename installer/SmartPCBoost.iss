; Instalador do Smart PC Boost (Inno Setup). Não exige administrador: instala por usuário.
[Setup]
AppName=Smart PC Boost
AppVersion=0.1.0
DefaultDirName={autopf}\SmartPCBoost
PrivilegesRequired=lowest
OutputBaseFilename=SmartPCBoost-Setup
OutputDir=Output
Compression=lzma2
DefaultGroupName=Smart PC Boost
[Files]
Source: "..\dist\SmartPCBoost\*"; DestDir: "{app}"; Flags: recursesubdirs
[Icons]
Name: "{group}\Smart PC Boost"; Filename: "{app}\SmartPCBoost.exe"
Name: "{autodesktop}\Smart PC Boost"; Filename: "{app}\SmartPCBoost.exe"
[Run]
Filename: "{app}\SmartPCBoost.exe"; Description: "Abrir Smart PC Boost"; Flags: nowait postinstall skipifsilent
