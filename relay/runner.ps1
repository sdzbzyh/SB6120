# SB6120 relay runner（Windows PowerShell 版，不需要 Python、不需要 git）
#
#   powershell -ExecutionPolicy Bypass -File relay\runner.ps1 -DryRun
#   powershell -ExecutionPolicy Bypass -File relay\runner.ps1
#   powershell -ExecutionPolicy Bypass -File relay\runner.ps1 -Token <PAT>   # 自动把结果推回仓库
#
# 为什么要有这一版：Windows 上装不了 Python/git，而这一台机器**同时**够得着
# 盒子（192.168.100.1）和互联网（GitHub），所以不用动任何网线、不用交换机、
# 不用第二张网卡 —— 直接把中转站跑在这里最省事。
#
# 安全：仓库是公开的，所以默认每条命令都要你敲 y。只认 relay/inbox/*.json。

param(
    [string]$Repo    = "sdzbzyh/SB6120",
    [string]$Branch  = "arena/8c1fe336-sb6120",
    [string]$BoxIP   = "auto",
    [int]$TelnetPort = 2323,
    [int]$HttpPort   = 8080,
    [string]$Token   = "",
    [string]$OutDir  = "relay-out",
    [switch]$Yes,
    [switch]$DryRun,
    [switch]$NoPush
)

$ErrorActionPreference = "Stop"
try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch {}

function Say($m) { Write-Host $m }

# 盒子可能有两个地址：直连时是 192.168.100.1，挂在家庭交换机上时常量地址是
# 192.168.3.200（ethauto staticup / 手工配的）。默认自动挑第一个能连上 2323 的。
function Resolve-Box($want) {
    if ($want -and $want -ne "auto") { return $want }
    foreach ($c in @("192.168.3.200", "192.168.100.1")) {
        $t = New-Object Net.Sockets.TcpClient
        try {
            $r = $t.BeginConnect($c, $TelnetPort, $null, $null)
            if ($r.AsyncWaitHandle.WaitOne(1500)) { $t.EndConnect($r); $t.Close(); return $c }
        } catch { } finally { try { $t.Close() } catch { } }
    }
    return "192.168.100.1"
}

# ---------------------------------------------------------------- GitHub
function Get-Listing($path) {
    $u = "https://api.github.com/repos/$Repo/contents/$path`?ref=$Branch"
    try { return @(Invoke-RestMethod -Uri $u -Headers @{ "User-Agent" = "sb6120-relay" }) }
    catch { return @() }
}

function Get-Raw($path) {
    $u = "https://raw.githubusercontent.com/$Repo/$Branch/$path"
    return (Invoke-WebRequest -Uri $u -UseBasicParsing -Headers @{ "User-Agent" = "sb6120-relay" }).Content
}

function Put-Result($name, $json) {
    if (-not $Token) { return $false }
    $path = "relay/out/$name"
    $api  = "https://api.github.com/repos/$Repo/contents/$path"
    $hdr  = @{ "User-Agent" = "sb6120-relay"; Authorization = "token $Token" }
    $sha  = $null
    try { $sha = (Invoke-RestMethod -Uri "$api`?ref=$Branch" -Headers $hdr).sha } catch {}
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

# ---------------------------------------------------------------- 执行后端
function Invoke-TelnetStep($cmd, $timeout) {
    $marker = "__RELAY_" + [int](Get-Random -Maximum 999999) + "__"
    $client = New-Object Net.Sockets.TcpClient
    $client.Connect($BoxIP, $TelnetPort)
    $stream = $client.GetStream()
    $stream.ReadTimeout = $timeout * 1000
    Start-Sleep -Milliseconds 300
    $w = [Text.Encoding]::ASCII
    $nl = "`n"
    foreach ($line in @("", $cmd, "echo $marker")) {
        $b = $w.GetBytes($line + $nl)
        $stream.Write($b, 0, $b.Length); $stream.Flush()
    }
    $sb = New-Object Text.StringBuilder
    $buf = New-Object byte[] 4096
    $deadline = (Get-Date).AddSeconds($timeout)
    while ((Get-Date) -lt $deadline) {
        try { $n = $stream.Read($buf, 0, $buf.Length) } catch { break }
        if ($n -le 0) { break }
        [void]$sb.Append($w.GetString($buf, 0, $n))
        if ($sb.ToString().Contains($marker)) { break }
    }
    $client.Close()
    $text = $sb.ToString() -replace "`r", ""
    $i = $text.IndexOf($marker)
    if ($i -ge 0) { $text = $text.Substring(0, $i) }
    $lines = $text -split "`n"
    if ($lines.Count -gt 0 -and $lines[0].Trim() -eq $cmd.Trim()) {
        $lines = $lines[1..($lines.Count - 1)]
    }
    return ($lines -join "`n").Trim()
}

function Invoke-HttpStep($query, $timeout) {
    $u = "http://${BoxIP}:$HttpPort/cgi-bin/api?$query"
    try {
        return (Invoke-WebRequest -Uri $u -UseBasicParsing -TimeoutSec $timeout).Content
    } catch { return "HTTP 失败: $($_.Exception.Message)" }
}

function Invoke-LocalStep($cmd, $timeout) {
    try {
        $o = & cmd /c $cmd 2>&1 | Out-String
        return $o.Trim()
    } catch { return "本地命令失败: $($_.Exception.Message)" }
}

function Invoke-Step($step) {
    $via = if ($step.via) { $step.via } else { "telnet" }
    $t   = if ($step.timeout) { [int]$step.timeout } else { 15 }
    switch ($via) {
        "telnet" { return @{ rc = 0; out = (Invoke-TelnetStep $step.cmd $t) } }
        "http"   { return @{ rc = 0; out = (Invoke-HttpStep  $step.cmd $t) } }
        "local"  { return @{ rc = 0; out = (Invoke-LocalStep $step.cmd $t) } }
        default  { return @{ rc = 1; out = "拒绝执行：未知的 via=$via（只认 telnet/http/local）" } }
    }
}

# ---------------------------------------------------------------- 主流程
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

$BoxIP = Resolve-Box $BoxIP
Say "盒子地址：$BoxIP"

$inbox = Get-Listing "relay/inbox"
if (-not $inbox -or $inbox.Count -eq 0) { Say "取不到 relay/inbox 列表（网络或分支名不对）"; exit 1 }
$done = @{}
foreach ($f in (Get-Listing "relay/out")) { $done[[IO.Path]::GetFileNameWithoutExtension($f.name)] = $true }
foreach ($f in (Get-ChildItem $OutDir -Filter *.json -ErrorAction SilentlyContinue)) {
    $done[$f.BaseName] = $true
}

$todo = $inbox | Where-Object { $_.name -like "*.json" -and -not $done.ContainsKey([IO.Path]::GetFileNameWithoutExtension($_.name)) }
if (-not $todo) { Say "inbox 里没有待执行的东西"; exit 0 }

foreach ($item in $todo) {
    $job = Get-Raw "relay/inbox/$($item.name)" | ConvertFrom-Json
    Say ""
    Say ("===== {0}  {1} =====" -f $job.id, $job.note)
    $i = 0
    foreach ($s in $job.steps) {
        $via = if ($s.via) { $s.via } else { "telnet" }
        Say ("  [{0}] via={1}  {2}" -f $i, $via, $s.cmd)
        $i++
    }
    if ($DryRun) { continue }
    if (-not $Yes) {
        $a = Read-Host "执行这些命令？[y/N]"
        if ($a -ne "y") { Say "  跳过"; continue }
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
        Say ("  [{0}] {1}s  {2} 字节" -f $i, $dt, $out.Length)
        $results += [ordered]@{ via = $s.via; cmd = $s.cmd; rc = $r.rc; sec = $dt; out = $out }
        $i++
    }
    $rec = [ordered]@{
        id = $job.id; note = $job.note; host = $BoxIP
        at = (Get-Date).ToString("yyyy-MM-ddTHH:mm:ss"); steps = $results
    }
    $json = $rec | ConvertTo-Json -Depth 6
    $path = Join-Path $OutDir ("{0}.json" -f $job.id)
    [IO.File]::WriteAllText((Resolve-Path $OutDir).Path + "\" + $job.id + ".json", $json, (New-Object Text.UTF8Encoding($false)))
    Say "  结果写入 $path"

    if (-not $NoPush -and $Token) {
        if (Put-Result ("{0}.json" -f $job.id) $json) { Say "  已推回仓库 relay/out/$($job.id).json" }
        else { Say "  推送失败（token 或权限问题），结果只在本地" }
    } elseif (-not $Token) {
        Say "  没有给 -Token：结果只在本地。把这个文件拖进 GitHub 网页的 relay/out/ 即可。"
    }
}
Say ""
Say "完成。"
