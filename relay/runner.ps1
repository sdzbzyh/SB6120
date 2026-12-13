# SB6120 relay runner (Windows PowerShell, no Python / no git needed)
#
#   powershell -ExecutionPolicy Bypass -File runner.ps1 -DryRun
#   powershell -ExecutionPolicy Bypass -File runner.ps1
#   powershell -ExecutionPolicy Bypass -File runner.ps1 -Token <PAT>
#
# NOTE: this file is deliberately pure ASCII. Windows PowerShell 5.1 reads
# .ps1 files as ANSI (GBK on Chinese systems) unless they carry a UTF-8 BOM,
# so non-ASCII comments get mangled and break the parser.
#
# Reads relay/inbox/*.json from GitHub, executes the steps against the box,
# writes results to .\relay-out\<id>.json.
# The repo is PUBLIC: every job asks for confirmation unless -Yes is given.

param(
    [string]$Repo    = "sdzbzyh/SB6120",
    [string]$Branch  = "arena/8c1fe336-sb6120",
    [string]$BoxIP   = "auto",
    [int]$TelnetPort = 2323,
    [int]$HttpPort   = 0,          # 0 = auto: probe 8080, then 80
    [string]$Token   = "",
    [string]$OutDir  = "relay-out",
    [string]$Jobs    = "",
    [switch]$Yes,
    [switch]$DryRun,
    [switch]$NoPush
)

$VERSION = "2026-12-13 v19 (empty-output marker; body-less POST)"
Write-Host ("runner " + $VERSION)

$ErrorActionPreference = "Stop"
try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch { }

function Say($m) { Write-Host $m }

# The box may sit at two addresses: 192.168.100.1 when plugged straight into
# this PC, or a static one on the home LAN (192.168.3.200) when on a switch.
# Default "-BoxIP auto" tries both and keeps the first that answers on 2323.
function Test-Tcp($ip, $port, $ms) {
    $t = New-Object Net.Sockets.TcpClient
    try {
        $r = $t.BeginConnect($ip, $port, $null, $null)
        if ($r.AsyncWaitHandle.WaitOne($ms)) { $t.EndConnect($r); $t.Close(); return $true }
    } catch { } finally { try { $t.Close() } catch { } }
    return $false
}

function Resolve-Box($want) {
    if ($want -and $want -ne "auto") { return $want }
    # prefer an address that answers on telnet, then one that answers on http
    foreach ($c in @("192.168.3.200", "192.168.100.1")) {
        if (Test-Tcp $c $TelnetPort 1500) { return $c }
    }
    foreach ($c in @("192.168.3.200", "192.168.100.1")) {
        if ((Test-Tcp $c 80 800) -or (Test-Tcp $c 8080 800)) { return $c }
    }
    return "192.168.100.1"
}

# r75: the box stopped listening on 8080 (r74 merged that console into :80), so a
# hardcoded 8080 default made every http step die with "cannot connect to the
# remote server" while the web UI was perfectly reachable in a browser. Probe
# both ports over TCP and keep the one that accepts a connection.
function Resolve-HttpPort($want) {
    if ($want -gt 0) { return $want }
    foreach ($p in @(8080, 80)) {
        if (Test-Tcp $BoxIP $p 1200) { return $p }
    }
    return 80
}

# ---------------------------------------------------------------- GitHub
function Get-Listing($path) {
    $uri = "https://api.github.com/repos/${Repo}/contents/${path}?ref=${Branch}"
    try { return @(Invoke-RestMethod -Uri $uri -Headers @{ "User-Agent" = "sb6120-relay" }) }
    catch { Say ("  [api] list ${path} failed: " + $_.Exception.Message); return @() }
}

# raw.githubusercontent.com is behind a CDN with a few minutes of caching, so a
# freshly pushed index.json can come back stale. Every raw URL carries a unique
# query string to bust it (GitHub ignores unknown query parameters on raw).
$BUSTNUM = ([int64](Get-Date).Ticks).ToString()
$BUST = "?nocache=" + $BUSTNUM

# Fetch one file. The contents API is authoritative and never cached, so it is
# tried first; raw.githubusercontent.com is only a fallback (it sits behind a CDN
# that ignores our cache-buster query and can serve a few-minutes-old index).
$script:apiWarned = $false

function Get-File($path) {
    $hdr = @{ "User-Agent" = "sb6120-relay" }
    try {
        $uri = "https://api.github.com/repos/${Repo}/contents/${path}?ref=${Branch}&x=$BUSTNUM"
        $r = Invoke-RestMethod -Uri $uri -Headers $hdr
        if ($r.content) {
            $b64 = ($r.content -replace "\s", "")
            return [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($b64))
        }
    } catch {
        if (-not $script:apiWarned) { Say ("  [api] unavailable, falling back to raw: " + $_.Exception.Message); $script:apiWarned = $true }
    }
    $uri2 = "https://raw.githubusercontent.com/${Repo}/${Branch}/${path}${BUST}"
    return (Invoke-WebRequest -Uri $uri2 -UseBasicParsing -Headers $hdr).Content
}

function Put-Result($name, $json) {
    if (-not $Token) { return $false }
    $path = "relay/out/$name"
    $api  = "https://api.github.com/repos/${Repo}/contents/${path}"
    $hdr  = @{ "User-Agent" = "sb6120-relay"; Authorization = "Bearer $Token" }
    $sha  = $null
    try { $sha = (Invoke-RestMethod -Uri "${api}?ref=${Branch}" -Headers $hdr).sha } catch { }
    $body = @{
        message = "relay: $name"
        content = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($json))
        branch  = $Branch
    }
    if ($sha) { $body.sha = $sha }
    $b = $body | ConvertTo-Json -Compress
    Invoke-RestMethod -Method Put -Uri $api -Headers $hdr -Body $b -ContentType "application/json" | Out-Null
    return $true
}

# ---------------------------------------------------------------- backends
function Invoke-TelnetStep($cmd, $timeout) {
    $marker = "__RELAY_" + [int](Get-Random -Maximum 999999) + "__"
    $client = New-Object Net.Sockets.TcpClient
    try { $client.Connect($BoxIP, $TelnetPort) }
    catch { return "TELNET FAILED: cannot connect to ${BoxIP}:${TelnetPort} ($($_.Exception.Message))" }
    $stream = $client.GetStream()
    $stream.ReadTimeout = $timeout * 1000
    Start-Sleep -Milliseconds 600
    $enc = [Text.Encoding]::ASCII
    # r58: one line, CRLF.
    #   0034/0035 lesson: feeding "", cmd and "echo marker" as three separate lines
    #   makes the session EOF after 0.4 s, while the very same commands sent from
    #   inside the box with nc work fine.  Send "cmd; echo marker" as ONE line and
    #   terminate with CRLF, so a step never spans more than one prompt cycle.
    $line = $cmd + "; echo " + $marker
    $b = $enc.GetBytes($line + "`r`n")
    $stream.Write($b, 0, $b.Length)
    $stream.Flush()
    $sb = New-Object Text.StringBuilder
    $buf = New-Object byte[] 4096
    $deadline = (Get-Date).AddSeconds($timeout)
    while ((Get-Date) -lt $deadline) {
        try { $n = $stream.Read($buf, 0, $buf.Length) } catch { break }
        if ($n -le 0) { break }
        [void]$sb.Append($enc.GetString($buf, 0, $n))
        if ($sb.ToString().Contains($marker)) { break }
    }
    $client.Close()
    $text = $sb.ToString() -replace "`r", ""
    # telnet negotiation bytes + login banner + the echoed command line.
    # Without this every result starts with "??\x01??!??\x01??" and a BusyBox banner.
    $text = $text -replace "(?s)^.*Enter 'help' for a list of built-in commands\.", ""
    $text = $text -replace "[^\x09\x0a\x20-\x7e]", ""
    $text = $text -replace "(?m)^\s*#\s*$", ""
    $text = $text -replace ("(?m)^\s*#\s*" + [regex]::Escape($line) + "\s*$"), ""
    $text = $text -replace "\s*#\s*echo\s*$", ""
    $i = $text.IndexOf($marker)
    if ($i -ge 0) { $text = $text.Substring(0, $i) }
    $lines = $text -split "`n"
    if ($lines.Count -gt 0 -and $lines[0].Trim() -eq $line.Trim()) {
        if ($lines.Count -gt 1) { $lines = $lines[1..($lines.Count - 1)] } else { $lines = @() }
    }
    return ($lines -join "`n").Trim()
}

function Invoke-HttpStep($query, $timeout) {
    $uri = "http://${BoxIP}:${HttpPort}/cgi-bin/api?$query"
    $hdr = @{ "X-Requested-With" = "sb6120" }
    try { return (Invoke-WebRequest -Uri $uri -Headers $hdr -UseBasicParsing -TimeoutSec $timeout).Content }
    catch {
        return ("HTTP failed on $uri : " + $_.Exception.Message +
                "  (port auto-detect tried 8080 then 80 - override with -HttpPort N)")
    }
}

function Invoke-PostStep($path, $body, $bodyB64, $timeout) {
    if (-not $path) { $path = "/cgi-bin/sh" }
    $uri = "http://${BoxIP}:${HttpPort}${path}"
    $hdr = @{ "X-Requested-With" = "sb6120" }
    # body_b64 is byte-exact (no PowerShell string/encoding surprises); body is plain text.
    # v18: POST with no body used to crash (GetBytes($null) -> ArgumentNullException).
    # A body-less POST is legitimate: the gate only wants the verb + Host + same-origin.
    if ($bodyB64) { $bytes = [Convert]::FromBase64String($bodyB64) }
    elseif ($body) { $bytes = [Text.Encoding]::UTF8.GetBytes($body) }
    else { $bytes = [byte[]]@() } 
    try {
        return (Invoke-WebRequest -Uri $uri -Method POST -Headers $hdr -Body $bytes `
                -ContentType "application/octet-stream" -UseBasicParsing -TimeoutSec $timeout).Content
    } catch {
        return ("POST failed on $uri : " + $_.Exception.Message + "  (body " + $bytes.Length + " bytes)")
    }
}

function Invoke-LocalStep($cmd) {
    try { return (& cmd /c $cmd 2>&1 | Out-String).Trim() }
    catch { return "local command failed: $($_.Exception.Message)" }
}

function Invoke-Step($step) {
    $via = $step.via
    if (-not $via) { $via = "telnet" }
    $t = 15
    if ($step.timeout) { $t = [int]$step.timeout }
    if ($via -eq "telnet") { return @{ rc = 0; out = (Invoke-TelnetStep $step.cmd $t) } }
    if ($via -eq "http")   { return @{ rc = 0; out = (Invoke-HttpStep $step.cmd $t) } }
    if ($via -eq "post")   { return @{ rc = 0; out = (Invoke-PostStep $step.path $step.body $step.body_b64 $t) } }
    if ($via -eq "local")  { return @{ rc = 0; out = (Invoke-LocalStep $step.cmd) } }
    return @{ rc = 1; out = "REFUSED: unknown via=$via (only telnet/http/post/local)" }
}

# ---------------------------------------------------------------- inbox / done
# Reading never touches api.github.com: a static index.json lists the job files,
# and "already done" is decided by whether relay/out/<id>.json exists on raw.
# (raw.githubusercontent.com is the same host the script itself was downloaded
# from, so if the script runs at all, this works.)
function Test-RawExists($path) {
    $hdr = @{ "User-Agent" = "sb6120-relay" }
    $uri = "https://raw.githubusercontent.com/${Repo}/${Branch}/${path}${BUST}"
    try {
        Invoke-WebRequest -Uri $uri -UseBasicParsing -Headers $hdr -TimeoutSec 10 | Out-Null
        return $true
    } catch { return $false }
}

# Job list, three sources, unioned (v14).  A hand-maintained index.json is easy
# to forget: 0057 was pushed but never added, and the runner kept saying
# "inbox: ... 0056" for ever.  So:
#   1) the contents API lists the directory (authoritative, never cached) -- one
#      request, unauthenticated rate limit is 60/h and this uses 1-2;
#   2) index.json (static fallback, one raw request);
#   3) a bounded probe on raw above the highest id known so far, which also
#      covers the case where both 1 and 2 are stale.
function Get-InboxList {
    $out = @()
    if ($Jobs) {
        foreach ($j in ($Jobs -split ",")) {
            $n = $j.Trim()
            if ($n -eq "") { continue }
            if ($n -notmatch "\.json$") { $n = "$n.json" }
            $out += $n
        }
        return $out
    }
    # 1) directory listing
    try {
        foreach ($it in (Get-Listing "relay/inbox")) {
            $n = "$($it.name)"
            if ($n -match "\.json$" -and $n -ne "index.json") { $out += $n }
        }
    } catch { }
    # 2) static index
    if ($out.Count -eq 0) {
        try {
            $txt = Get-File "relay/inbox/index.json"
            foreach ($n in ($txt | ConvertFrom-Json)) {
                if ("$n" -match "\.json$") { $out += "$n" }
            }
        } catch { }
    }
    # 3) nothing at all? probe from the start, else probe past the highest id
    $max = 0
    foreach ($n in $out) {
        if ($n -match "^(\d{4})\.json$") {
            $v = [int]$Matches[1]
            if ($v -gt $max) { $max = $v }
        }
    }
    if ($out.Count -eq 0) {
        Say "  [index] unavailable, probing 0001..0050"
        for ($i = 1; $i -le 50; $i++) {
            $n = "{0:D4}.json" -f $i
            if (Test-RawExists "relay/inbox/$n") { $out += $n }
        }
    } else {
        $miss = 0
        for ($i = $max + 1; $i -le $max + 12 -and $miss -lt 3; $i++) {
            $n = "{0:D4}.json" -f $i
            if (Test-RawExists "relay/inbox/$n") { $out += $n; $miss = 0 } else { $miss++ }
        }
    }
    return $out | Sort-Object -Unique
}

function Test-Done($id) {
    try { $null = Get-File "relay/out/${id}.json"; return $true } catch { return $false }
}

# ---------------------------------------------------------------- main
# A token may sit next to this script as token.txt, so it only has to be pasted once.
if (-not $Token -and (Test-Path "token.txt")) {
    $Token = (Get-Content "token.txt" -Raw).Trim()
}
if ($Token) { Say ("token: loaded (" + $Token.Length + " chars)") } else { Say "token: none (results stay local)" }

$BoxIP = Resolve-Box $BoxIP
$HttpPort = Resolve-HttpPort $HttpPort
if (-not (Test-Tcp $BoxIP $HttpPort 1200) -and -not (Test-Tcp $BoxIP $TelnetPort 1200)) {
    foreach ($c in @("192.168.3.200", "192.168.100.1")) {
        if ($c -eq $BoxIP) { continue }
        if ((Test-Tcp $c 80 800) -or (Test-Tcp $c 8080 800) -or (Test-Tcp $c $TelnetPort 800)) {
            Say "box moved: $BoxIP -> $c"
            $BoxIP = $c
            $HttpPort = Resolve-HttpPort 0
            break
        }
    }
}
Say "box: $BoxIP   telnet: $TelnetPort   http: $HttpPort"

New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

# Flatten defensively: ConvertFrom-Json may hand back a nested array, and then
# "$names -join" prints System.Object[] and Get-Raw gets the wrong path.
$names = @()
foreach ($x in @(Get-InboxList)) {
    foreach ($y in @($x)) {
        $n = "$y"
        if ($n -like "*.json" -and $n -ne "index.json") { $names += $n }
    }
}
if ($names.Count -eq 0) { Say "cannot read relay/inbox/index.json (network or branch name)"; exit 1 }
Say ("inbox: " + ($names -join ", "))

$done = @{}
foreach ($f in (Get-ChildItem $OutDir -Filter *.json -ErrorAction SilentlyContinue)) {
    $done[$f.BaseName] = $true
}
foreach ($n in $names) {
    $b = [IO.Path]::GetFileNameWithoutExtension($n)
    if (-not $done.ContainsKey($b) -and (Test-Done $b)) { $done[$b] = $true }
}

$todo = @($names | Where-Object { -not $done.ContainsKey([IO.Path]::GetFileNameWithoutExtension($_)) })
if ($todo.Count -eq 0) { Say "nothing to do"; exit 0 }

foreach ($name in $todo) {
    $job = Get-File "relay/inbox/$name" | ConvertFrom-Json
    Say ""
    Say ("===== {0}  {1} =====" -f $job.id, $job.note)
    $i = 0
    foreach ($s in $job.steps) {
        $v = $s.via
        if (-not $v) { $v = "telnet" }
        Say ("  [{0}] via={1}  {2}" -f $i, $v, $s.cmd)
        $i++
    }
    if ($DryRun) { continue }
    if (-not $Yes) {
        $a = Read-Host "run these? [y/N]"
        if ($a -ne "y") { Say "  skipped"; continue }
    }

    $results = @()
    $i = 0
    foreach ($s in $job.steps) {
        $t0 = Get-Date
        $r  = Invoke-Step $s
        $dt = [math]::Round(((Get-Date) - $t0).TotalSeconds, 1)
        $out = $r.out
        if (-not $out) { $out = "" }
        if ($out.Length -gt 65536) { $out = $out.Substring(0, 65536) }
        # v19: "0 bytes" used to look like a failure. A local wait step has no output by
        # design (e.g. `timeout /t 10 /nobreak`), so say what it means instead.
        $note = ""
        if ($out.Length -eq 0) {
            if ($s.via -eq "local") { $note = "   (local step, no output = normal)" }
            else { $note = "   (no output from the device - look at out/*.json)" }
        }
        Say ("  [{0}] {1}s  {2} bytes{3}" -f $i, $dt, $out.Length, $note)
        $results += [ordered]@{ via = $s.via; cmd = $s.cmd; rc = $r.rc; sec = $dt; out = $out }
        $i++
    }

    $rec = [ordered]@{
        id = $job.id; note = $job.note; host = $BoxIP; http = ($BoxIP + ":" + $HttpPort)
        at = (Get-Date).ToString("yyyy-MM-ddTHH:mm:ss"); steps = $results
    }
    $json = $rec | ConvertTo-Json -Depth 6
    $abs  = (Resolve-Path $OutDir).Path
    $path = Join-Path $abs ("{0}.json" -f $job.id)
    [IO.File]::WriteAllText($path, $json, (New-Object Text.UTF8Encoding($false)))
    Say "  wrote $path"

    if (-not $NoPush -and $Token) {
        if (Put-Result ("{0}.json" -f $job.id) $json) { Say "  pushed relay/out/$($job.id).json" }
        else { Say "  push failed (token/permission); kept locally only" }
    } elseif (-not $Token) {
        Say "  no -Token: kept locally. Drag the file into relay/out/ on the GitHub web UI."
    }
}

Say ""
Say "done."
