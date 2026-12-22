[Setup]
AppId=HOSPRO-Prolabs
AppName=HOS Pro
AppVersion={#Version}
AppPublisher=Prolabs Robotics
DefaultDirName={localappdata}\Programs\HOS Pro
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=out
OutputBaseFilename=HOS-Pro-Setup
SetupIconFile=app\icon.ico
UninstallDisplayIcon={app}\icon.ico
Compression=lzma2/ultra64
SolidCompression=yes
[Files]
Source: "app\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
[Icons]
Name: "{autoprograms}\HOS Pro"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\start.py"""; WorkingDir: "{app}"; IconFilename: "{app}\icon.ico"
Name: "{autodesktop}\HOS Pro"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\start.py"""; WorkingDir: "{app}"; IconFilename: "{app}\icon.ico"
[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\start.py"""; Description: "Open HOS Pro"; Flags: postinstall nowait skipifsilent
