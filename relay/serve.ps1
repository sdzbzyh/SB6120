# relay/serve.ps1 -- serve a folder over HTTP so the box can pull files itself.
#   powershell -ExecutionPolicy Bypass -File serve.ps1 -Dir . -Port 8000
# On the box:
#   wget -O /var/tmp/x http://<PC-IP>:8000/<file>
# Why this exists: the box has no TLS-capable wget and its DNS answers with
# bogus 198.18.x addresses, so it can never fetch from github directly.
# Plain HTTP on the LAN works, and needs no login on either side.
param(
    [string]$Dir = ".",
    [int]$Port = 8000
)
$ErrorActionPreference = "Stop"
$root = (Resolve-Path $Dir).Path
try {
    $ips = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction Stop |
           Where-Object { $_.IPAddress -notlike "127.*" } |
           Select-Object -ExpandProperty IPAddress
} catch {
    $ips = @()
}
Write-Host "serving $root"
foreach ($ip in $ips) { Write-Host ("  box can use:  http://{0}:{1}/<file>" -f $ip, $Port) }
Write-Host "Ctrl+C to stop."

$listener = New-Object Net.Sockets.TcpListener([Net.IPAddress]::Any, $Port)
$listener.Start()
while ($true) {
    $client = $listener.AcceptTcpClient()
    try {
        $stream = $client.GetStream()
        $reader = New-Object IO.StreamReader($stream)
        $request = $reader.ReadLine()
        if (-not $request) { $client.Close(); continue }
        $parts = $request -split " "
        $path  = $parts[1]
        if ($path -eq "/" -or $path -eq "") { $path = "/index.txt" }
        $path = $path.TrimStart("/")
        $path = $path -replace "\?.*$", ""
        while ($true) {
            $line = $reader.ReadLine()
            if ($null -eq $line -or $line -eq "") { break }
        }
        $full = Join-Path $root $path
        if (Test-Path -LiteralPath $full -PathType Leaf) {
            $bytes = [IO.File]::ReadAllBytes($full)
            $hdr = "HTTP/1.0 200 OK`r`nContent-Length: $($bytes.Length)`r`nContent-Type: application/octet-stream`r`nConnection: close`r`n`r`n"
            $hb = [Text.Encoding]::ASCII.GetBytes($hdr)
            $stream.Write($hb, 0, $hb.Length)
            $stream.Write($bytes, 0, $bytes.Length)
            Write-Host ("200 {0} {1} bytes" -f $path, $bytes.Length)
        } else {
            $msg = "HTTP/1.0 404 Not Found`r`nContent-Length: 0`r`nConnection: close`r`n`r`n"
            $mb = [Text.Encoding]::ASCII.GetBytes($msg)
            $stream.Write($mb, 0, $mb.Length)
            Write-Host ("404 {0}" -f $path)
        }
        $stream.Flush()
    } catch {
        Write-Host ("error: " + $_.Exception.Message)
    } finally {
        $client.Close()
    }
}
