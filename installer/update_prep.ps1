# 설치기(beot.iss)가 부른다. 켜진 벗을 끄고 설치한 뒤 다시 켠다(사용자 2026-11-18: 서버가 켜져 있어도 업데이트).
#  -Mode stop  : 이 설치 폴더의 beot.exe와 app\ 아래 실행 파일로 돈 프로세스만 찾는다(포터블 · 다른 설치 · 같은 폴더의 다른 프로그램은 건드리지 않는다).
#                켜진 프로젝트(start ... --detached)와 토큰 대리(proxy)를 -List에 적고, 프로젝트는 start --stop으로 끈 뒤 남은 것을 끝낸다.
#                자식까지(/T) 끝내는 것은 무인 도우미(agent)뿐이다: 앱이 연 사용자의 Claude 콘솔(join.py open_agent)은 앱의 자식이라 /T면 같이 죽는다.
#                끝내지 못한 것이 남으면 exit 1(설치기가 resume으로 되돌린다).
#                무인 도우미(agent)와 안내봇(guide serve)은 켜져 있던 것만 실행 파일 · 작업 폴더 · 인수를 -List에 적는다(사용자 2026-11-19).
#  -Mode resume: -List의 프로젝트를 start --background로, 대리를 proxy로, 도우미 · 안내봇을 같은 인수 · 같은 작업 폴더로 다시 켠다. 앱 창은 설치기 · 업데이트 도우미가 연다.
#                도우미의 --accept-terms는 사용자가 켤 때 준 동의를 같은 실행에 다시 붙인 것이다. 동의 · 토큰은 따로 저장하지 않는다.
param([string]$Mode, [string]$App, [string]$List)
$ErrorActionPreference = 'SilentlyContinue'
$dir = [IO.Path]::GetFullPath($App).TrimEnd('\') + '\'
$cli = Join-Path $dir 'app\beot-cli.exe'

function Get-Ours {
    Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -and ($_.ExecutablePath -ieq "${dir}beot.exe" -or $_.ExecutablePath.StartsWith("${dir}app\", [StringComparison]::OrdinalIgnoreCase)) }
}

function Get-Arg([string]$line, [string]$name) {
    if ($line -match "--$name\s+(`"([^`"]*)`"|(\S+))") { if ($Matches[2]) { return $Matches[2] } else { return $Matches[3] } }
    return $null
}

if ($Mode -eq 'stop') {
# 다른 프로세스의 작업 폴더: Win32_Process에 없어 PEB(RTL_USER_PROCESS_PARAMETERS.CurrentDirectory)를 읽는다. 64비트만(설치기는 64비트 모드로 부른다). stop에서만 컴파일한다
Add-Type -TypeDefinition @'
using System; using System.Runtime.InteropServices;
public static class BeotCwd {
    [DllImport("ntdll.dll")] static extern int NtQueryInformationProcess(IntPtr h, int c, IntPtr[] info, int len, out int ret);
    [DllImport("kernel32.dll")] static extern IntPtr OpenProcess(int access, bool inherit, int pid);
    [DllImport("kernel32.dll")] static extern bool ReadProcessMemory(IntPtr h, IntPtr addr, byte[] buf, IntPtr n, out IntPtr read);
    [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr h);
    static byte[] Read(IntPtr h, long addr, int n) { var b = new byte[n]; IntPtr r; return ReadProcessMemory(h, (IntPtr)addr, b, (IntPtr)n, out r) ? b : null; }
    public static string Get(int pid) {
        if (IntPtr.Size != 8) return null;
        IntPtr h = OpenProcess(0x0410, false, pid);
        if (h == IntPtr.Zero) return null;
        try {
            var pbi = new IntPtr[6]; int len;
            if (NtQueryInformationProcess(h, 0, pbi, 48, out len) != 0) return null;
            var peb = Read(h, (long)pbi[1], 0x28); if (peb == null) return null;
            var cd = Read(h, BitConverter.ToInt64(peb, 0x20) + 0x38, 16); if (cd == null) return null;
            var s = Read(h, BitConverter.ToInt64(cd, 8), BitConverter.ToUInt16(cd, 0)); if (s == null) return null;
            return System.Text.Encoding.Unicode.GetString(s);
        } finally { CloseHandle(h); }
    }
}
'@
    $rooms = @()
    $proxy = $false
    $helpers = @()
    foreach ($p in Get-Ours) {
        $c = [string]$p.CommandLine
        if ($c -match '^("[^"]*"|\S+)\s+(agent|guide\s+serve)(\s|$)') {
            $rest = $c -replace '^("[^"]*"|\S+)\s+', ''
            $cwd = $null  # 읽기가 실패하면(Add-Type 실패 포함) 앞 프로세스의 폴더가 남지 않게
            try { $cwd = [BeotCwd]::Get([int]$p.ProcessId) } catch { }
            # 비밀값 옵션은 파일에 쓰지 않는다(지금 두 명령에는 그런 옵션이 없다). 작업 폴더를 모르면 같은 곳에서 켤 수 없어 적지 않는다
            if ($cwd -and $rest -notmatch '(?i)--(token|key|secret|password)\b') { $helpers += "helper`t$($p.ExecutablePath)`t$cwd`t$rest" }
        } elseif ($c -match '\sstart\s' -and $c -match '\s--detached(\s|$)') {
            $room = Get-Arg $c 'room'
            $rhome = Get-Arg $c 'home'
            if ($room -and $rhome) { $rooms += "$room`t$rhome" }
        } elseif ($c -match '\sproxy(\s|$)') { $proxy = $true }
    }
    $rooms = @($rooms | Sort-Object -Unique)
    $lines = $rooms + @(if ($proxy) { 'proxy' }) + @($helpers | Sort-Object -Unique)  # 도우미는 프로젝트 서버 · 대리 뒤에 켠다
    Set-Content -LiteralPath $List -Value $lines -Encoding UTF8
    foreach ($r in $rooms) {
        $room, $rhome = $r -split "`t"
        $s = Start-Process -FilePath $cli -ArgumentList @('start', '--room', $room, '--home', "`"$rhome`"", '--stop') -WindowStyle Hidden -PassThru
        if ($s) { $s | Wait-Process -Timeout 60 }
    }
    foreach ($p in Get-Ours) {
        if ([string]$p.CommandLine -match '^("[^"]*"|\S+)\s+agent(\s|$)') { taskkill.exe /PID $p.ProcessId /T /F | Out-Null }
        else { taskkill.exe /PID $p.ProcessId /F | Out-Null }
    }
    Start-Sleep -Seconds 1
    if (@(Get-Ours).Count) { exit 1 }
    exit 0
}

if ($Mode -eq 'resume') {
    foreach ($line in Get-Content -LiteralPath $List -Encoding UTF8) {
        if ($line -eq 'proxy') {
            Start-Process -FilePath $cli -ArgumentList 'proxy' -WindowStyle Hidden
            continue
        }
        if ($line.StartsWith("helper`t")) {
            $null, $exe, $cwd, $rest = $line -split "`t", 4
            # 안내봇은 사람이 터미널에서 켠 것이라 끌 수 있게 최소화 창으로, 도우미는 앱이 켤 때처럼 창 없이 켠다
            $style = if ($rest -match '^guide\s') { 'Minimized' } else { 'Hidden' }
            Start-Process -FilePath $exe -ArgumentList $rest -WorkingDirectory $cwd -WindowStyle $style
            continue
        }
        $room, $rhome = $line -split "`t"
        if ($room -and $rhome) {
            Start-Process -FilePath $cli -ArgumentList @('start', '--room', $room, '--home', "`"$rhome`"", '--background', '--no-browser') -WindowStyle Hidden
        }
    }
    exit 0
}
exit 2
