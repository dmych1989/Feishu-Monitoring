# -*- coding: utf-8 -*-
"""Mirra 式 UIA 激活（2026-12-16 替代 NVDA 常驻读屏）。

微信 4.x / QQNT 均为 Chromium 内核，检测到读屏客户端后才展开 UIA 无障碍树。
NVDA 方案靠真实读屏进程常驻（~313MB 内存）；本模块改用 MirraAccessibilityNative
同款"标志位模拟"，零常驻进程：

  1. SystemParametersInfoW(SPI_SETSCREENREADER=0x0047, 1, NULL, 0)   （fWinIni=0，同 Mirra）
  2. HKCU\\Software\\Microsoft\\Narrator\\NoRoam\\RunningState = 1   （REG_DWORD）

用法：
  .venv312\\Scripts\\python.exe scripts\\uia_activate.py     # 激活并打印前后状态
被 import 时只提供 activate()，不自动执行；重复调用幂等无副作用。
"""
import ctypes
import winreg

SPI_GETSCREENREADER = 0x0046
SPI_SETSCREENREADER = 0x0047
_NARRATOR_KEY = r"Software\Microsoft\Narrator\NoRoam"
_U = ctypes.windll.user32


def spi_get():
    v = ctypes.c_int(0)
    _U.SystemParametersInfoW(SPI_GETSCREENREADER, 0, ctypes.byref(v), 0)
    return v.value


def narrator_get():
    try:
        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, _NARRATOR_KEY)
        try:
            return winreg.QueryValueEx(k, "RunningState")[0]
        finally:
            winreg.CloseKey(k)
    except OSError:
        return None


def activate():
    """幂等激活：SPI_SETSCREENREADER=1 + Narrator RunningState=1。返回 (spi, narrator)。"""
    _U.SystemParametersInfoW(SPI_SETSCREENREADER, 1, None, 0)
    k = winreg.CreateKey(winreg.HKEY_CURRENT_USER, _NARRATOR_KEY)
    try:
        winreg.SetValueEx(k, "RunningState", 0, winreg.REG_DWORD, 1)
    finally:
        winreg.CloseKey(k)
    return spi_get(), narrator_get()


if __name__ == "__main__":
    before = (spi_get(), narrator_get())
    after = activate()
    print("SPI_SCREENREADER %s -> %s | Narrator RunningState %s -> %s"
          % (before[0], after[0], before[1], after[1]))
    print("✅ Mirra 式 UIA 激活完成（无需 NVDA 常驻）")
