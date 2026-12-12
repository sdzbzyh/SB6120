# relay/put.ps1 -- copy a file from this PC to the box over SSH + base64.
#   .\put.ps1 local.bin /var/tmp/local.bin
# The box has no scp/sftp-server, so the file travels as base64 on ssh's stdin.
param(
    [Parameter(Mandatory=$true)][string]$Local,
    [Parameter(Mandatory=$true)][string]$Remote,
    [string]$Box = "192.168.3.200",
    [string]$User = "cm"
)
$ErrorActionPreference = "Stop"
if (-not (Test-Path $Local)) { Write-Host "no such file: $Local"; exit 1 }
$bytes = [IO.File]::ReadAllBytes((Resolve-Path $Local))
$b64   = [Convert]::ToBase64String($bytes)
$tmp   = [IO.Path]::GetTempFileName()
[IO.File]::WriteAllText($tmp, $b64, [Text.Encoding]::ASCII)
Write-Host ("put {0} ({1} bytes -> {2} base64 chars) -> {3}:{4}" -f $Local, $bytes.Length, $b64.Length, $Box, $Remote)
$opts = @(
    "-o","KexAlgorithms=+diffie-hellman-group1-sha1",
    "-o","Ciphers=+aes128-cbc",
    "-o","HostKeyAlgorithms=+ssh-rsa",
    "-o","StrictHostKeyChecking=no",
    "-o","UserKnownHostsFile=NUL"
)
$cmdline = "base64 -d > $Remote; chmod +x $Remote; ls -l $Remote; md5sum $Remote"
Get-Content -Path $tmp -Raw | & ssh @opts "$User@$Box" $cmdline
$rc = $LASTEXITCODE
Remove-Item $tmp -Force
# PowerShell reports -1 for piped stdin; the md5 line above is the real check.
if ($rc -ne 0 -and $rc -ne -1) { Write-Host "ssh exited $rc"; exit $rc }
Write-Host "done."
