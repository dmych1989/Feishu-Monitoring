// 飞书值守启动器 —— 一键启动微信/QQ监控 + 内置看门狗（仅托盘保活）
// 无黑窗：住右下角托盘，右键退出 = 停止看门狗并清理监控组件。
// UU 相关保活/监控已全部移除（2026-12-16）。
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Management;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Forms;

namespace FeishuLauncher
{
    class Launcher
    {
        [DllImport("wtsapi32.dll", SetLastError = true)]
        static extern bool WTSLogoffSession(IntPtr hServer, int sessionId, bool bWait);

        delegate bool ConsoleCtrlDelegate(int ctrlType);
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool SetConsoleCtrlHandler(ConsoleCtrlDelegate handler, bool add);

        static readonly string BaseDir = @"E:\Soft\feishu";
        static readonly string Pyw = @"E:\Soft\feishu\.venv312\Scripts\pythonw.exe";
        static readonly string LogFile = @"E:\Soft\feishu\launcher.log";
        static bool cleaning = false;

        static NotifyIcon trayIcon;

        static void Log(string msg)
        {
            string line = string.Format("[{0:HH:mm:ss}] {1}", DateTime.Now, msg);
            try { System.IO.File.AppendAllText(LogFile, line + Environment.NewLine, new System.Text.UTF8Encoding(true)); } catch { }
        }

        // 查命令行包含指定关键词的 python 进程
        static List<KeyValuePair<int, string>> PyProcs(string keyword)
        {
            var list = new List<KeyValuePair<int, string>>();
            try
            {
                using (var s = new ManagementObjectSearcher(
                    "SELECT ProcessId, CommandLine FROM Win32_Process WHERE Name='python.exe' OR Name='pythonw.exe'"))
                {
                    foreach (ManagementObject o in s.Get())
                    {
                        string cmd = (o["CommandLine"] ?? "") + "";
                        if (keyword == "" || cmd.IndexOf(keyword, StringComparison.OrdinalIgnoreCase) >= 0)
                        {
                            int pid = 0; int.TryParse("" + o["ProcessId"], out pid);
                            list.Add(new KeyValuePair<int, string>(pid, cmd));
                        }
                    }
                }
            }
            catch { }
            return list;
        }

        static bool Paused()
        {
            try { return System.IO.File.Exists(BaseDir + @"\scripts\.keeper_pause"); }
            catch { return false; }
        }

        static void StartTray()
        {
            if (Paused()) { return; }
            var running = PyProcs("wb_tray");
            if (running.Count > 0) { return; }
            try
            {
                var psi = new ProcessStartInfo(Pyw, "scripts\\wb_tray.py");
                psi.WorkingDirectory = BaseDir;
                psi.UseShellExecute = false;
                Process.Start(psi);
                Log("监控托盘已启动 (wb_tray)");
            }
            catch (Exception ex) { Log("托盘启动失败: " + ex.Message); }
        }

        static void TrayKeeper()
        {
            if (Paused()) { return; }
            if (PyProcs("wb_tray").Count == 0)
            {
                StartTray();
                Log("看门狗: 托盘掉了，已补拉");
            }
        }

        static int ShadowCount()
        {
            int n = 0;
            try
            {
                using (var s = new ManagementObjectSearcher(
                    "SELECT SessionId FROM Win32_Process WHERE Name='winlogon.exe'"))
                {
                    foreach (ManagementObject o in s.Get())
                    {
                        int sid = 0; int.TryParse("" + o["SessionId"], out sid);
                        if (sid != 1) n++;
                    }
                }
            }
            catch { }
            return n;
        }

        // 清理：停看门狗 + 收掉全部监控组件
        static void Cleanup()
        {
            if (cleaning) return;
            cleaning = true;
            Log("正在停止并清理监控组件...");
            foreach (var kv in PyProcs(""))
            {
                string c = kv.Value;
                if (c.IndexOf("wb_tray", StringComparison.OrdinalIgnoreCase) >= 0 ||
                    c.IndexOf("db_watcher", StringComparison.OrdinalIgnoreCase) >= 0 ||
                    c.IndexOf("wb_ai_bridge", StringComparison.OrdinalIgnoreCase) >= 0 ||
                    c.IndexOf("wechat_ai_bot", StringComparison.OrdinalIgnoreCase) >= 0 ||
                    c.IndexOf("qq_ai_bot", StringComparison.OrdinalIgnoreCase) >= 0 ||
                    c.IndexOf("_start_all", StringComparison.OrdinalIgnoreCase) >= 0 ||
                    c.IndexOf("wx_wake_forwarder", StringComparison.OrdinalIgnoreCase) >= 0)
                {
                    try { Process.GetProcessById(kv.Key).Kill(); } catch { }
                }
            }
            Log("已全部停止。");
        }

        static bool OnCtrl(int type) // 0=Ctrl+C 2=关闭窗口（兼容控制台场景）
        {
            Cleanup();
            return false;
        }

        // 托盘右键：退出
        static void OnExitMenu(object sender, EventArgs e)
        {
            Cleanup();
            if (trayIcon != null) { trayIcon.Visible = false; trayIcon.Dispose(); }
            Application.Exit();
        }

        // 后台看门狗循环（只管托盘保活）
        static void WatchdogLoop()
        {
            int tick = 0;
            while (true)
            {
                System.Threading.Thread.Sleep(10000);
                tick++;
                try
                {
                    TrayKeeper();
                    if (tick % 6 == 0) // 每分钟报一次状态
                    {
                        int sh = ShadowCount();
                        bool tray = PyProcs("wb_tray").Count > 0;
                        Log(string.Format("状态: 托盘={0} 影子会话={1}", tray ? "在" : "掉", sh));
                        try
                        {
                            if (trayIcon != null)
                                trayIcon.Text = string.Format("飞书值守：托盘{0} / 影子会话{1}", tray ? "在" : "掉", sh);
                        } catch { }
                    }
                }
                catch (Exception ex) { Log("循环异常: " + ex.Message); }
            }
        }

        static void Main(string[] args)
        {
            SetConsoleCtrlHandler(new ConsoleCtrlDelegate(OnCtrl), true);
            Log("==== 飞书值守启动器 ====");
            Log("工作目录: " + BaseDir);

            // 托盘图标（无黑窗，全部住右下角）
            var menu = new ContextMenuStrip();
            var itemExit = new ToolStripMenuItem("退出（停止看门狗并清理监控）");
            itemExit.Click += OnExitMenu;
            menu.Items.Add(itemExit);

            // 画一个简单的绿色圆点图标
            Icon icon;
            try
            {
                var bmp = new Bitmap(32, 32);
                using (var g = Graphics.FromImage(bmp))
                {
                    g.Clear(Color.Transparent);
                    g.FillEllipse(new SolidBrush(Color.FromArgb(40, 160, 80)), 3, 3, 26, 26);
                    g.FillEllipse(new SolidBrush(Color.FromArgb(120, 230, 150)), 9, 9, 14, 14);
                }
                icon = Icon.FromHandle(bmp.GetHicon());
            }
            catch { icon = SystemIcons.Application; }

            trayIcon = new NotifyIcon();
            trayIcon.Icon = icon;
            trayIcon.Text = "飞书值守启动器（运行中）";
            trayIcon.ContextMenuStrip = menu;
            // 静默看门狗：不再显示第二个托盘图标（托盘统一为 wb_tray「微信/QQ 自动客服」）
            trayIcon.Visible = false;

            Log("看门狗已内置: 托盘保活(10秒)");
            Log("影子会话(虚拟桌面)不清理 —— 与UU远程共存模式");
            Log("托盘图标已就绪：右键可退出并清理");

            StartTray();

            var th = new Thread(WatchdogLoop);
            th.IsBackground = false;
            th.Start();

            Application.Run(); // 消息循环：托盘菜单保持响应
        }
    }
}
