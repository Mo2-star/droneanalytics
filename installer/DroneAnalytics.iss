[Setup]
AppName=DroneAnalytics Offline
AppVersion=1.0
DefaultDirName={localappdata}\Programs\DroneAnalytics
DefaultGroupName=DroneAnalytics
OutputDir=..\release
OutputBaseFilename=DroneAnalytics_Setup
Compression=lzma2
SolidCompression=yes
PrivilegesRequired=lowest
UninstallDisplayIcon={app}\DroneOversight.exe

[Files]
Source: "..\release\DroneOversight\*"; DestDir: "{app}"; Excludes: "maps\*"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\release\DroneOversight\maps\*.mbtiles"; DestDir: "{app}\maps"; Flags: onlyifdoesntexist uninsneveruninstall skipifsourcedoesntexist

[Dirs]
Name: "{app}\maps"; Flags: uninsneveruninstall

[Icons]
Name: "{group}\DroneAnalytics"; Filename: "{app}\DroneOversight.exe"; WorkingDir: "{app}"
Name: "{group}\DroneAnalytics (Offline Only)"; Filename: "{app}\DroneOversight.exe"; Parameters: "--offline"; WorkingDir: "{app}"
Name: "{autodesktop}\DroneAnalytics"; Filename: "{app}\DroneOversight.exe"; WorkingDir: "{app}"

[Run]
Filename: "{app}\DroneOversight.exe"; Description: "Launch DroneAnalytics"; Flags: nowait postinstall skipifsilent
