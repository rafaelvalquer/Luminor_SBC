[Setup]
AppId=Luminor.SBC.Support
AppName=Luminor Suporte SSH
AppPublisher=Luminor
AppVersion=1.0.0
DefaultDirName={localappdata}\Programs\Luminor\Suporte SSH
DefaultGroupName=Luminor
PrivilegesRequired=lowest
OutputBaseFilename=Luminor-Suporte-Setup
OutputDir=dist
WizardStyle=modern
SignedUninstaller=yes
SignTool=LuminorSign

[Languages]
Name: "ptbr"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Files]
Source: "dist\Luminor-Suporte.exe"; DestDir: "{app}"; Flags: ignoreversion signcheck

Source: "{#CertPath}"; DestDir: "{app}"; DestName: "authority.cer"; Flags: ignoreversion

[Icons]
Name: "{group}\Luminor Suporte SSH"; Filename: "{app}\Luminor-Suporte.exe"
