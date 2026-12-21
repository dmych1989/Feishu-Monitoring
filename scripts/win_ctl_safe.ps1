# win_ctl_safe.ps1 — QQ/微信 窗口安全控制库（Caohui微信QQ客服 引擎专用）
# ============================ 铁律 ============================
# 1) 禁止对 QQ/微信发送 WM_SYSCOMMAND/SC_CLOSE（0x0112 / 0xF060）。
#    QQ 是 Chromium 自绘标题栏，SC_CLOSE 绕过应用层关闭处理器，会触发
#    半退出：托盘图标被注销、输入/渲染管线拆除、窗口假死（进程还在）。
# 2) "关闭到托盘"唯一安全姿势：SW_HIDE 安全隐藏（进程/托盘/渲染管线全保留）。
#    实测结论（2026-12-12）：PostMessage 后台点击 QQ 自绘标题栏 X 按钮无效
#    （主窗/渲染子窗 × 11 个候选点全部无效果）；真实鼠标点击会抢鼠标，不用。
# 3) 三条防线：①精确选窗（类名+标题全等+面积过滤+进程名校验，只取最大主窗，
#    绝不按标题散弹命中同名弹窗/辅助窗——QQ 有 5 个同名窗）；②事后校验
#    （窗口隐藏未销毁、进程存活、托盘图标数不减），校验不过立即报警/自愈；
#    ③句柄一律动态解析，禁止硬编码（QQ 重启句柄必变）。
# =============================================================
param(
  [ValidateSet('CloseToTray','WxCloseToTray','WxShow','WxShowTray','QqShowTray','Show','Health','Repair','SelfTest')]
  [string]$Action = 'Health'
)

$ErrorActionPreference = 'Stop'
$QQ_EXE  = 'D:\Program Files\Tencent\QQNT\QQ.exe'

Add-Type @"
using System;
using System.Text;
using System.Runtime.InteropServices;
public class SafeWin {
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumWindowsProc cb, IntPtr lp);
  [DllImport("user32.dll")] public static extern bool EnumChildWindows(IntPtr h, EnumWindowsProc cb, IntPtr lp);
  [DllImport("user32.dll")] public static extern int GetWindowThreadProcessId(IntPtr h, out int pid);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] public static extern bool IsWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetWindowTextW(IntPtr h, StringBuilder sb, int max);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetClassNameW(IntPtr h, StringBuilder sb, int max);
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int cmd);
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
  [DllImport("user32.dll")] public static extern void mouse_event(uint flags, uint dx, uint dy, uint data, UIntPtr extra);
  [DllImport("user32.dll")] public static extern bool GetCursorPos(out POINT p);
  public struct POINT { public int X, Y; }
  public delegate bool EnumWindowsProc(IntPtr h, IntPtr lp);
  public struct RECT { public int L, T, R, B; }
}
"@

function Get-SafeWindow {
  # 精确选窗：类名全等 + 标题全等 + 面积 >= 300x300 + 进程名校验，只取最大
  param([string]$Cls, [string]$Title, [string]$ProcName, [switch]$AllowHidden)
  $script:found = New-Object System.Collections.ArrayList
  $cb = [SafeWin+EnumWindowsProc]{
    param($h, $lp)
    $c = New-Object System.Text.StringBuilder 256
    [void][SafeWin]::GetClassNameW($h, $c, 256)
    if ($c.ToString() -ne $Cls) { return $true }
    $t = New-Object System.Text.StringBuilder 256
    [void][SafeWin]::GetWindowTextW($h, $t, 256)
    if ($t.ToString() -ne $Title) { return $true }
    if (-not $AllowHidden -and -not [SafeWin]::IsWindowVisible($h)) { return $true }
    $r = New-Object SafeWin+RECT
    [void][SafeWin]::GetWindowRect($h, [ref]$r)
    # 296×388 微信登录窗口（拿不到画面），自动忽略（2026-12-18 曹徽口径）
    $dw = $r.R - $r.L; $dh = $r.B - $r.T
    if (([math]::Abs($dw - 296) -le 10 -and [math]::Abs($dh - 388) -le 10) -or
        ([math]::Abs($dw - 388) -le 10 -and [math]::Abs($dh - 296) -le 10)) { return $true }
    if (($r.R - $r.L) -lt 300 -or ($r.B - $r.T) -lt 300) { return $true }   # 排除迷你窗/弹窗
    $pid2 = 0
    [void][SafeWin]::GetWindowThreadProcessId($h, [ref]$pid2)
    $p = Get-Process -Id $pid2 -ErrorAction SilentlyContinue
    if ($null -eq $p -or $p.ProcessName -ne $ProcName) { return $true }     # 进程名校验
    $area = [int64]($r.R - $r.L) * [int64]($r.B - $r.T)
    [void]$script:found.Add([PSCustomObject]@{ Hwnd=$h; Rect=$r; Pid=$pid2; Area=$area })
    return $true
  }
  [void][SafeWin]::EnumWindows($cb, [IntPtr]::Zero)
  if ($script:found.Count -eq 0) { throw "未找到 ${ProcName} 主窗口（类名/标题/可见性/面积/进程过滤后为空）" }
  $sorted = $script:found | Sort-Object Area -Descending
  return $sorted[0]
}

function Get-TrayIconCount {
  # 托盘图标数：UIA 数 Shell_TrayWnd + 溢出区里的按钮。
  # 2026-12-12 修正：排除 Taskbar.TaskListButtonAutomationPeer（任务栏固定/运行窗口按钮，
  # 不是托盘图标——窗口 SW_HIDE 后它消失会导致计数 -1 误报）。
  try {
    Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes | Out-Null
    $root = [System.Windows.Automation.AutomationElement]::RootElement
    $clsCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ClassNameProperty, 'Shell_TrayWnd')
    $btnCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)
    $n = 0
    $tray = $root.FindFirst([System.Windows.Automation.TreeScope]::Children, $clsCond)
    if ($tray) {
      $n += ($tray.FindAll([System.Windows.Automation.TreeScope]::Descendants, $btnCond) |
        Where-Object { $_.Current.ClassName -ne 'Taskbar.TaskListButtonAutomationPeer' }).Count
    }
    $oCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ClassNameProperty, 'NotifyIconOverflowWindow')
    $ov = $root.FindFirst([System.Windows.Automation.TreeScope]::Children, $oCond)
    if ($ov) { $n += $ov.FindAll([System.Windows.Automation.TreeScope]::Descendants, $btnCond).Count }
    return $n
  } catch { return -1 }
}

function Repair-RenderWidget {
  # 自愈：QQ 渲染子窗口 Chrome_RenderWidgetHostHWND 不可见 → 窗口表现为"点不动"。
  # 发现不可见就重新显示（引擎同款自愈逻辑）。
  param($Win)
  $script:kids = New-Object System.Collections.ArrayList
  $cb = [SafeWin+EnumWindowsProc]{
    param($h, $lp)
    $c = New-Object System.Text.StringBuilder 128
    [void][SafeWin]::GetClassNameW($h, $c, 128)
    if ($c.ToString() -eq 'Chrome_RenderWidgetHostHWND') { [void]$script:kids.Add($h) }
    return $true
  }
  [void][SafeWin]::EnumChildWindows($Win.Hwnd, $cb, [IntPtr]::Zero)
  $repaired = $false
  foreach ($k in $script:kids) {
    if (-not [SafeWin]::IsWindowVisible($k)) {
      [void][SafeWin]::ShowWindow($k, 5)   # SW_SHOW
      $repaired = $true
    }
  }
  return @{ RenderWidgets = $script:kids.Count; Repaired = $repaired }
}

function Test-PostCondition {
  # 事后校验：①窗口隐藏（未销毁）②进程存活 ③托盘图标数不减
  param($Win, [int]$TrayBefore, [string]$ProcName)
  $exists = [SafeWin]::IsWindow($Win.Hwnd)
  $visible = [SafeWin]::IsWindowVisible($Win.Hwnd)
  $alive = @(Get-Process -Name $ProcName -ErrorAction SilentlyContinue).Count -gt 0
  $trayAfter = Get-TrayIconCount
  $trayOk = ($TrayBefore -lt 0 -or $trayAfter -lt 0 -or $trayAfter -ge $TrayBefore)
  $ok = ($exists -and (-not $visible) -and $alive -and $trayOk)
  return [PSCustomObject]@{
    Ok = $ok; WindowExists = $exists; WindowHidden = (-not $visible);
    ProcessAlive = $alive; TrayBefore = $TrayBefore; TrayAfter = $trayAfter; TrayOk = $trayOk
  }
}

function Hide-ToTray {
  # ★安全隐藏（替代 SC_CLOSE / 点 X）：SW_HIDE 只是把窗口藏起来，
  # 进程、托盘图标（Shell_NotifyIcon 注册）、渲染/输入管线全部保留。
  param($Win)
  [void][SafeWin]::ShowWindow($Win.Hwnd, 0)   # SW_HIDE
  Start-Sleep -Milliseconds 600
}

function Restore-FromHidden {
  # 恢复：正常显示 + 正常激活（2026-12-12 定案改法）。
  # 旧版用 SW_SHOWNOACTIVATE(4) → 窗口"显示但从未被激活"：
  #   QQ 表现 = 物理点击全部失效（Chromium 视其为 hidden）；
  #   微信表现 = 内容区黑屏（Chromium 不恢复渲染）。
  # 用户手动点托盘图标 = 真实激活 = 一切正常。故恢复必须激活。
  # 引擎发消息时"借焦点→还原"是另一条路径，不受影响。
  param($Win)
  if ([SafeWin]::IsIconic($Win.Hwnd)) {
    [void][SafeWin]::ShowWindow($Win.Hwnd, 9)    # SW_RESTORE（最小化先还原，自带激活）
  } else {
    [void][SafeWin]::ShowWindow($Win.Hwnd, 5)    # SW_SHOW
  }
  Start-Sleep -Milliseconds 300
  [void][SafeWin]::SetForegroundWindow($Win.Hwnd)  # 正常激活（关键修复）
  Start-Sleep -Milliseconds 300
  $rep = Repair-RenderWidget -Win $Win
  return $rep
}

function Restart-Qq {
  # 用户已授权（mem://preference/p1_AQimGV225ig）：QQ 点不动/坏掉时自动重启
  Stop-Process -Name QQEX -Force -ErrorAction SilentlyContinue
  Stop-Process -Name QQ -Force -ErrorAction SilentlyContinue
  Start-Sleep -Seconds 2
  Start-Process $QQ_EXE
  Start-Sleep -Seconds 6
}

# ============================ 动作 ============================
switch ($Action) {
  'CloseToTray' {
    # 安全隐藏 QQ 主窗（等效"关到托盘"：窗口消失、托盘图标保留、进程存活）
    $before = Get-TrayIconCount
    $w = Get-SafeWindow -Cls 'Chrome_WidgetWin_1' -Title 'QQ' -ProcName 'QQ'
    Write-Output ("目标: hwnd=0x{0:X} rect=({1},{2})-({3},{4}) pid={5}" -f $w.Hwnd.ToInt64(), $w.Rect.L, $w.Rect.T, $w.Rect.R, $w.Rect.B, $w.Pid)
    Hide-ToTray -Win $w
    $post = Test-PostCondition -Win $w -TrayBefore $before -ProcName 'QQ'
    Write-Output ("事后校验: " + ($post | ConvertTo-Json -Compress))
    if (-not $post.Ok) { Write-Output 'SAFE_CLOSE_FAIL：校验不过，禁止继续破坏性尝试，需自愈（可 -Action Show 恢复）'; exit 1 }
    Write-Output 'SAFE_CLOSE_OK'
  }
  'WxCloseToTray' {
    # 同样只用 SW_HIDE，不再对 Qt 微信窗发 SC_CLOSE（Qt 侥幸映射为隐藏也是碰运气）
    $before = Get-TrayIconCount
    $proc = 'Weixin'
    try { $w = Get-SafeWindow -Cls 'Qt51514QWindowIcon' -Title '微信' -ProcName 'Weixin' }
    catch { $proc = 'WeChat'; $w = Get-SafeWindow -Cls 'Qt51514QWindowIcon' -Title '微信' -ProcName 'WeChat' }
    Write-Output ("目标: hwnd=0x{0:X} pid={1}" -f $w.Hwnd.ToInt64(), $w.Pid)
    Hide-ToTray -Win $w
    $post = Test-PostCondition -Win $w -TrayBefore $before -ProcName $proc
    Write-Output ("事后校验: 窗口隐藏=" + $post.WindowHidden + " 进程存活=" + $post.ProcessAlive + " 托盘" + $post.TrayBefore + "->" + $post.TrayAfter)
    if (-not $post.Ok) { Write-Output 'WX_SAFE_CLOSE_FAIL'; exit 1 }
    Write-Output 'WX_SAFE_CLOSE_OK'
  }
  'WxShow' {
    $proc = 'Weixin'
    try { $w = Get-SafeWindow -Cls 'Qt51514QWindowIcon' -Title '微信' -ProcName 'Weixin' -AllowHidden }
    catch { $proc = 'WeChat'; $w = Get-SafeWindow -Cls 'Qt51514QWindowIcon' -Title '微信' -ProcName 'WeChat' -AllowHidden }
    $rep = Restore-FromHidden -Win $w   # 2026-12-12：已改为正常激活（防黑屏）
    $fg = [SafeWin]::GetForegroundWindow() -eq $w.Hwnd
    Write-Output ("WXSHOW: hwnd=0x{0:X} visible={1} fg={2} 渲染子窗={3}" -f $w.Hwnd.ToInt64(), [SafeWin]::IsWindowVisible($w.Hwnd), $fg, $rep.RenderWidgets)
  }
  'WxShowTray' {
    # 2026-12-12 新增：微信托盘图标真实点击拉起（唯一不黑屏的路径）。
    # 原理：ShowWindow/SetForegroundWindow 都不走微信内部唤醒路径，Chromium 内容层不挂接
    # （实测激活后仍黑屏，颜色数 9）；用户手动点托盘图标 = 应用内部唤醒 = 画面正常。
    # 实现：UIA 定位托盘"微信"按钮 → SetCursorPos+mouse_event 真实单击 → 恢复原光标位置。
    Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes | Out-Null
    $root = [System.Windows.Automation.AutomationElement]::RootElement
    $btnCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)
    $btn = $null; $where = ''
    $clsCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ClassNameProperty, 'Shell_TrayWnd')
    $tray = $root.FindFirst([System.Windows.Automation.TreeScope]::Children, $clsCond)
    if ($tray) {
      # 2026-12-12 实测：微信托盘按钮 Name = ' 微信'（带前导空格），精确匹配会失败 → 用 Trim 后全等
      $btn = $tray.FindAll([System.Windows.Automation.TreeScope]::Descendants, $btnCond) |
        Where-Object { $_.Current.Name.Trim() -eq '微信' } | Select-Object -First 1
      if ($btn) { $where = '常驻区' }
    }
    if (-not $btn) {
      $oCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ClassNameProperty, 'NotifyIconOverflowWindow')
      $ov = $root.FindFirst([System.Windows.Automation.TreeScope]::Children, $oCond)
      if ($ov) {
        $btn = $ov.FindAll([System.Windows.Automation.TreeScope]::Descendants, $btnCond) |
          Where-Object { $_.Current.Name.Trim() -eq '微信' } | Select-Object -First 1
        if ($btn) { $where = '溢出区' }
      }
    }
    if (-not $btn) { Write-Output 'WXSHOWTRAY_FAIL: 托盘未找到微信图标（常驻区+溢出区都搜过）'; exit 1 }
    $r = $btn.Current.BoundingRectangle
    if ($r.IsEmpty) { Write-Output 'WXSHOWTRAY_FAIL: 图标矩形为空'; exit 1 }
    # 2026-12-12 实测：Win11 把微信按钮矩形标成 297px 宽（覆盖一排图标），中心会点错 →
    # 点矩形起点右侧 16px（第一个图标位的中心），图标间距 32px
    $cx = [int]($r.X + 16); $cy = [int]($r.Y + $r.Height / 2)
    $orig = New-Object SafeWin+POINT
    [void][SafeWin]::GetCursorPos([ref]$orig)
    [void][SafeWin]::SetCursorPos($cx, $cy)
    Start-Sleep -Milliseconds 120
    [SafeWin]::mouse_event(0x02, 0, 0, 0, [UIntPtr]::Zero)   # LEFTDOWN
    [SafeWin]::mouse_event(0x04, 0, 0, 0, [UIntPtr]::Zero)   # LEFTUP
    Start-Sleep -Milliseconds 250
    [void][SafeWin]::SetCursorPos($orig.X, $orig.Y)          # 恢复原光标
    Start-Sleep -Milliseconds 900
    $w = $null
    try { $w = Get-SafeWindow -Cls 'Qt51514QWindowIcon' -Title '微信' -ProcName 'Weixin' -AllowHidden } catch {}
    $vis = $false; if ($w) { $vis = [SafeWin]::IsWindowVisible($w.Hwnd) }
    Write-Output ("WXSHOWTRAY: 图标位置={0} 点击=({1},{2}) 主窗visible={3}" -f $where, $cx, $cy, $vis)
    if (-not $vis) { Write-Output 'WXSHOWTRAY_WARN: 主窗未显示，可能图标在二级溢出面板里'; exit 1 }
    Write-Output 'WXSHOWTRAY_OK'
  }
  'QqShowTray' {
    # 2026-12-12 新增：QQ 托盘图标真实点击拉起（与 WxShowTray 同款）。
    # QQ 托盘按钮 Name 形如 ' QQ: 229606863\n声音: 关闭...'（前导空格），Trim 后以 'QQ:' 开头。
    # API/ShowWindow 拉起的 QQ = 坏状态（注入点击无响应），托盘点击 = 应用内部唤醒 = 一切正常。
    Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes | Out-Null
    $root = [System.Windows.Automation.AutomationElement]::RootElement
    $btnCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)
    $btn = $null; $where = ''
    $clsCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ClassNameProperty, 'Shell_TrayWnd')
    $tray = $root.FindFirst([System.Windows.Automation.TreeScope]::Children, $clsCond)
    if ($tray) {
      $btn = $tray.FindAll([System.Windows.Automation.TreeScope]::Descendants, $btnCond) |
        Where-Object { $_.Current.Name.Trim() -like 'QQ:*' } | Select-Object -First 1
      if ($btn) { $where = '常驻区' }
    }
    if (-not $btn) {
      $oCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ClassNameProperty, 'NotifyIconOverflowWindow')
      $ov = $root.FindFirst([System.Windows.Automation.TreeScope]::Children, $oCond)
      if ($ov) {
        $btn = $ov.FindAll([System.Windows.Automation.TreeScope]::Descendants, $btnCond) |
          Where-Object { $_.Current.Name.Trim() -like 'QQ:*' } | Select-Object -First 1
        if ($btn) { $where = '溢出区' }
      }
    }
    if (-not $btn) { Write-Output 'QQSHOWTRAY_FAIL: 托盘未找到QQ图标（常驻区+溢出区都搜过）'; exit 1 }
    $r = $btn.Current.BoundingRectangle
    if ($r.IsEmpty) { Write-Output 'QQSHOWTRAY_FAIL: 图标矩形为空'; exit 1 }
    $cx = [int]($r.X + 16); $cy = [int]($r.Y + $r.Height / 2)
    $orig = New-Object SafeWin+POINT
    [void][SafeWin]::GetCursorPos([ref]$orig)
    [void][SafeWin]::SetCursorPos($cx, $cy)
    Start-Sleep -Milliseconds 120
    [SafeWin]::mouse_event(0x02, 0, 0, 0, [UIntPtr]::Zero)
    [SafeWin]::mouse_event(0x04, 0, 0, 0, [UIntPtr]::Zero)
    Start-Sleep -Milliseconds 250
    [void][SafeWin]::SetCursorPos($orig.X, $orig.Y)
    Start-Sleep -Milliseconds 900
    $w = $null
    try { $w = Get-SafeWindow -Cls 'Chrome_WidgetWin_1' -Title 'QQ' -ProcName 'QQ' -AllowHidden } catch {}
    $vis = $false; if ($w) { $vis = [SafeWin]::IsWindowVisible($w.Hwnd) }
    Write-Output ("QQSHOWTRAY: 图标位置={0} 点击=({1},{2}) 主窗visible={3}" -f $where, $cx, $cy, $vis)
    if (-not $vis) { Write-Output 'QQSHOWTRAY_WARN: 主窗未显示'; exit 1 }
    Write-Output 'QQSHOWTRAY_OK'
  }
  'Show' {
    $w = Get-SafeWindow -Cls 'Chrome_WidgetWin_1' -Title 'QQ' -ProcName 'QQ' -AllowHidden
    $rep = Restore-FromHidden -Win $w
    $fg = [SafeWin]::SetForegroundWindow($w.Hwnd)
    Write-Output ("SHOW: hwnd=0x{0:X} visible={1} fg={2} 渲染子窗={3} 自愈={4}" -f $w.Hwnd.ToInt64(), [SafeWin]::IsWindowVisible($W.Hwnd), $fg, $rep.RenderWidgets, $rep.Repaired)
  }
  'Health' {
    $w = Get-SafeWindow -Cls 'Chrome_WidgetWin_1' -Title 'QQ' -ProcName 'QQ' -AllowHidden
    $alive = @(Get-Process -Name QQ -ErrorAction SilentlyContinue).Count
    $rep = Repair-RenderWidget -Win $w
    Write-Output ("HEALTH: hwnd=0x{0:X} visible={1} iconic={2} QQ进程数={3} 渲染子窗={4} 自愈={5} tray={6}" -f $w.Hwnd.ToInt64(), [SafeWin]::IsWindowVisible($w.Hwnd), [SafeWin]::IsIconic($w.Hwnd), $alive, $rep.RenderWidgets, $rep.Repaired, (Get-TrayIconCount))
  }
  'Repair' {
    # 点击自愈：①窗口被藏/最小化 → 恢复；②渲染子窗不可见（点不动的根因）→ 重新显示；
    # ③修不好（渲染子窗缺失/窗口未启用）→ 重启 QQ（用户已授权 mem://preference/p1_AQimGV225ig）。
    $w = Get-SafeWindow -Cls 'Chrome_WidgetWin_1' -Title 'QQ' -ProcName 'QQ' -AllowHidden
    $acts = @()
    if (-not [SafeWin]::IsWindowVisible($w.Hwnd)) { $rep = Restore-FromHidden -Win $w; $acts += 'restore' }
    else { $rep = Repair-RenderWidget -Win $w }
    if ($rep.Repaired) { $acts += 'render-repair' }
    Start-Sleep -Seconds 1
    $w2 = Get-SafeWindow -Cls 'Chrome_WidgetWin_1' -Title 'QQ' -ProcName 'QQ' -AllowHidden
    $stillBad = ($rep.RenderWidgets -eq 0 -or -not [SafeWin]::IsWindowVisible($w2.Hwnd))
    if ($stillBad) {
      Write-Output 'REPAIR: 自愈无效，执行授权重启 QQ'
      Restart-Qq
      $acts += 'restart-qq'
    }
    Write-Output ("REPAIR_OK: hwnd=0x{0:X} 动作={1} 渲染子窗={2}" -f $w2.Hwnd.ToInt64(), ($acts -join ','), $rep.RenderWidgets)
  }
  'SelfTest' {
    # 自检：安全隐藏 → 三校验 → 恢复 → 体检，全程不发 SC_CLOSE
    # （子脚本用输出串判定结果，不看 $LASTEXITCODE——它可能是陈旧值）
    Write-Output '--- STEP1 基线体检 ---'
    & $PSCommandPath -Action Health
    Write-Output '--- STEP2 安全隐藏到托盘 ---'
    $o1 = & $PSCommandPath -Action CloseToTray
    $o1 | Write-Output
    if (($o1 -join "`n") -notmatch 'SAFE_CLOSE_OK') { Write-Output 'SELFTEST_FAIL@STEP2'; exit 1 }
    Start-Sleep -Seconds 2
    Write-Output '--- STEP3 恢复显示 ---'
    & $PSCommandPath -Action Show
    Start-Sleep -Seconds 2
    Write-Output '--- STEP4 收尾体检 ---'
    & $PSCommandPath -Action Health
    Write-Output 'SELFTEST_DONE'
  }
}
