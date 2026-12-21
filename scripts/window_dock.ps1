# window_dock.ps1 — 发送期窗口固定与停靠（SKILL.md §5.11）
# 规则（2026-12-18 曹徽定）：拉起后窗口自动固定右下角，尺寸固定 1800高x400宽（W=400, H=1800），
#   固定后自动点击一律用固定坐标（window_dock.py screen_point 换算），提高效率。
# 选窗自动忽略 296×388 微信登录窗口（拿不到画面，是登录窗）。
# 动作：DockRightBottom / Undock / Status / SelfTest。只读/几何操作，不发消息、不抢鼠标。
# 编码铁律：UTF-8 with BOM，ParseFile parseErrors=0。
param(
  [Parameter(Mandatory = $true)]
  [ValidateSet('DockRightBottom', 'Undock', 'Status', 'SelfTest')]
  [string]$Action,
  [ValidateSet('wx', 'wx_work', 'qq')]
  [string]$Channel = 'wx_work',
  [int]$Width = 400,     # 2026-12-18 定案：1800高x400宽
  [int]$Height = 1800,
  [int]$Margin = 8
)

Add-Type @"
using System;
using System.Runtime.InteropServices;
using System.Text;
public class DockWin {
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumWindowsProc cb, IntPtr lp);
  [DllImport("user32.dll")] public static extern bool EnumChildWindows(IntPtr h, EnumWindowsProc cb, IntPtr lp);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetClassNameW(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetWindowTextW(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int w, int t, uint flags);
  [DllImport("user32.dll")] public static extern IntPtr MonitorFromWindow(IntPtr h, uint flags);
  [DllImport("user32.dll")] public static extern bool GetMonitorInfoW(IntPtr m, ref MONITORINFO info);
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool BringWindowToTop(IntPtr h);
  public delegate bool EnumWindowsProc(IntPtr h, IntPtr lp);
  public struct RECT { public int L, T, R, B; }
  [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
  public struct MONITORINFO {
    public int cbSize; public RECT rcMonitor; public RECT rcWork; public uint dwFlags;
  }
}
"@

$HWND_TOPMOST = [IntPtr]::new(-1)
$HWND_NOTOPMOST = [IntPtr]::new(-2)
$SWP_NOSIZE = 0x0001
$SWP_NOMOVE = 0x0002

function Out-Json($obj) {
  $obj | ConvertTo-Json -Compress -Depth 5
}

function Test-LoginWindow([int]$w, [int]$h) {
  # 296×388 微信登录窗口（拿不到画面），自动忽略（2026-12-18 曹徽口径）。
  # 宽高两个方向都算：296x388 / 388x296，容差 ±10。
  if ([math]::Abs($w - 296) -le 10 -and [math]::Abs($h - 388) -le 10) { return $true }
  if ([math]::Abs($w - 388) -le 10 -and [math]::Abs($h - 296) -le 10) { return $true }
  return $false
}

function Get-DockWindow {
  # 选窗：进程名 + 类名/标题全等 + 面积>=300x300 + 忽略 296×388 登录窗，只取可见最大主窗。
  # 微信号双开防串：wx 渠道出现两个可见主窗直接报错（§5.11 禁止两号同时可见时固定）。
  param([string]$Ch, [switch]$AllowHidden)
  $procs = @('Weixin', 'WeChat')
  $classes = @('Qt51514QWindowIcon', 'WeChatMainWndForPC')
  $titles = @('微信', 'Weixin')
  if ($Ch -eq 'qq') {
    $procs = @('QQ')
    $classes = @('Chrome_WidgetWin_1')
    $titles = @('QQ')
  }
  $script:cands = New-Object System.Collections.ArrayList
  $cb = [DockWin+EnumWindowsProc]{
    param($h, $lp)
    $c = New-Object System.Text.StringBuilder 256
    [void][DockWin]::GetClassNameW($h, $c, 256)
    if ($classes -notcontains $c.ToString()) { return $true }
    $t = New-Object System.Text.StringBuilder 256
    [void][DockWin]::GetWindowTextW($h, $t, 256)
    if ($titles -notcontains $t.ToString()) { return $true }
    if (-not $AllowHidden -and -not [DockWin]::IsWindowVisible($h)) { return $true }
    $r = New-Object DockWin+RECT
    [void][DockWin]::GetWindowRect($h, [ref]$r)
    $w = $r.R - $r.L; $ht = $r.B - $r.T
    if (Test-LoginWindow $w $ht) { return $true }        # 忽略 296×388 登录窗
    if ($w -lt 300 -or $ht -lt 300) { return $true }     # 排除迷你窗/弹窗
    $pid2 = 0
    [void][DockWin]::GetWindowThreadProcessId($h, [ref]$pid2)
    $p = Get-Process -Id $pid2 -ErrorAction SilentlyContinue
    if ($null -eq $p -or $procs -notcontains $p.ProcessName) { return $true }
    $area = [int64]$w * [int64]$ht
    [void]$script:cands.Add([PSCustomObject]@{ Hwnd = $h; Rect = $r; Pid = $pid2; Area = $area })
    return $true
  }
  [void][DockWin]::EnumWindows($cb, [IntPtr]::Zero)
  if ($script:cands.Count -eq 0) {
    return @{ ok = $false; error = "没找到可见的 $Ch 主窗口（先按 §5.1 热键拉起；296×388 登录窗不计）" }
  }
  if ($Ch -ne 'qq' -and $script:cands.Count -gt 1) {
    return @{ ok = $false; error = "两个微信主窗同时可见，禁止固定（防串号，§5.11）" }
  }
  $win = ($script:cands | Sort-Object Area -Descending)[0]
  return @{ ok = $true; hwnd = $win.Hwnd; rect = $win.Rect; pid = $win.Pid }
}

function Get-WorkArea($hwnd) {
  $m = [DockWin]::MonitorFromWindow($hwnd, 2)  # MONITOR_DEFAULTTONEAREST
  $mi = New-Object DockWin+MONITORINFO
  $mi.cbSize = [System.Runtime.InteropServices.Marshal]::SizeOf($mi)
  if (-not [DockWin]::GetMonitorInfoW($m, [ref]$mi)) { return $null }
  return $mi.rcWork
}

switch ($Action) {
  'DockRightBottom' {
    $sel = Get-DockWindow $Channel
    if (-not $sel.ok) { Out-Json @{ ok = $false; error = $sel.error; channel = $Channel }; exit 1 }
    $r = $sel.rect
    $work = Get-WorkArea $sel.hwnd
    if ($null -eq $work) { Out-Json @{ ok = $false; error = "取工作区失败" }; exit 1 }
    # 右下角钉死：x = workR - margin - W；y = workB - margin - H（H 大于屏高时 y 为负，顶部出屏，按定案执行）
    $x = $work.R - $Margin - $Width
    $y = $work.B - $Margin - $Height
    [void][DockWin]::SetWindowPos($sel.hwnd, $HWND_TOPMOST, $x, $y, $Width, $Height, 0)
    [void][DockWin]::BringWindowToTop($sel.hwnd)
    [void][DockWin]::SetForegroundWindow($sel.hwnd)
    Start-Sleep -Milliseconds 200
    $r2 = New-Object DockWin+RECT
    [void][DockWin]::GetWindowRect($sel.hwnd, [ref]$r2)
    $aw = $r2.R - $r2.L; $ah = $r2.B - $r2.T
    $matched = ([math]::Abs($aw - $Width) -le 2 -and [math]::Abs($ah - $Height) -le 2)
    Out-Json @{
      ok = $true; channel = $Channel; hwnd = $sel.hwnd
      requested = @{ w = $Width; h = $Height; x = $x; y = $y; margin = $Margin }
      rect = @($r2.L, $r2.T, $r2.R, $r2.B); actual = @{ w = $aw; h = $ah }
      matched = $matched; clamped = (-not $matched)
      work = @($work.L, $work.T, $work.R, $work.B); topmost = $true
    }
  }
  'Undock' {
    $sel = Get-DockWindow $Channel
    if (-not $sel.ok) { Out-Json @{ ok = $false; error = $sel.error; channel = $Channel }; exit 1 }
    [void][DockWin]::SetWindowPos($sel.hwnd, $HWND_NOTOPMOST, 0, 0, 0, 0, ($SWP_NOMOVE -bor $SWP_NOSIZE))
    Out-Json @{ ok = $true; channel = $Channel; hwnd = $sel.hwnd; topmost = $false }
  }
  'Status' {
    # 只读探测：隐藏态/找不到窗口一律 fail-closed（ok=false）
    $sel = Get-DockWindow $Channel
    if (-not $sel.ok) { Out-Json @{ ok = $false; error = $sel.error; channel = $Channel }; exit 1 }
    $r = $sel.rect
    Out-Json @{
      ok = $true; channel = $Channel; hwnd = $sel.hwnd
      rect = @($r.L, $r.T, $r.R, $r.B); w = ($r.R - $r.L); h = ($r.B - $r.T)
    }
  }
  'SelfTest' {
    # 纯几何 + 登录窗谓词，不碰真实窗口
    $cases = @()
    $fail = 0
    function Case($name, $got, $want) {
      $ok = ($got -eq $want)
      if (-not $ok) { $script:fail++ }
      $script:cases += @{ name = $name; got = $got; want = $want; ok = $ok }
    }
    # 几何：右下角锚定（1800高 > 屏高 1440 时 y 越界也要锚定右下角）
    $workR = 2560; $workB = 1440
    Case 'x_400x1800' ($workR - 8 - 400) 2152
    Case 'y_400x1800' ($workB - 8 - 1800) -368
    Case 'anchor_right' (($workR - 8 - 400) + 400 + 8) $workR
    Case 'anchor_bottom' (($workB - 8 - 1800) + 1800 + 8) $workB
    Case 'x_760x620' ($workR - 8 - 760) 1792
    Case 'y_760x620' ($workB - 8 - 620) 812
    # 登录窗谓词
    Case 'login_296x388' (Test-LoginWindow 296 388) $true
    Case 'login_388x296' (Test-LoginWindow 388 296) $true
    Case 'login_300x400' (Test-LoginWindow 300 400) $false
    Case 'login_823x956' (Test-LoginWindow 823 956) $false
    Out-Json @{ ok = ($fail -eq 0); cases = $cases }
  }
}
