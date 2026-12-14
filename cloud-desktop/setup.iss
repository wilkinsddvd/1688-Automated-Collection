[Setup]
AppId=wilkinsddvd.1688-cloud
AppName=1688 Cloud Sourcing
AppVersion=0.2.0
DefaultDirName={localappdata}\Programs\1688Cloud
DefaultGroupName=1688 Cloud Sourcing
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
OutputDir=dist
OutputBaseFilename=1688-cloud-windows-x64-setup

[Files]
Source: "dist\1688-cloud.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "dist\1688-collector.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\1688 Cloud Sourcing"; Filename: "{app}\1688-cloud.exe"
