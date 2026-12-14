$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
function Invoke-Checked($exe, $arguments) {
    & $exe @arguments
    if ($LASTEXITCODE -ne 0) { throw "$exe exited with $LASTEXITCODE" }
}
Invoke-Checked python @('-m','pip','install','-r','requirements-build.txt')
Invoke-Checked python @('-m','PyInstaller','--clean','--noconfirm','--onefile','--name','1688-collector','collector/sourcing_collector.py')
Invoke-Checked python @('-m','PyInstaller','--clean','--noconfirm','--onefile','--windowed','--name','1688-cloud','launcher.py')
$iscc = Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe'
if ($env:SOURCING_ISCC) { $iscc = $env:SOURCING_ISCC }
Invoke-Checked $iscc @('setup.iss')
$installDir = Join-Path ([System.IO.Path]::GetTempPath()) ('1688 CI ' + [guid]::NewGuid())
$p = Start-Process -FilePath 'dist/1688-cloud-windows-x64-setup.exe' -ArgumentList '/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART',"/DIR=`"$installDir`"" -PassThru -Wait
if ($p.ExitCode -ne 0) { throw "Installer failed: $($p.ExitCode)" }
$p = Start-Process -FilePath (Join-Path $installDir '1688-cloud.exe') -ArgumentList '--self-test' -WorkingDirectory $env:windir -PassThru
if (!$p.WaitForExit(45000)) { $p.Kill(); throw 'Installed app smoke test timed out' }
if ($p.ExitCode -ne 0) {
    $report = Join-Path $installDir 'self-test-error.txt'
    if (Test-Path $report) { Get-Content $report -Encoding utf8 }
    throw "Installed app smoke test failed: $($p.ExitCode)" }
Get-FileHash 'dist/1688-cloud-windows-x64-setup.exe' -Algorithm SHA256 | ForEach-Object { "$($_.Hash.ToLower())  1688-cloud-windows-x64-setup.exe" } | Set-Content 'dist/SHA256SUMS.txt' -Encoding ascii
