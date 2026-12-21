# Source Generated with Decompyle++
# File: C:\Users\Administrator\.workbuddy\skills\自动微信QQ客服\scripts\_real_click.pyc (Python 3.12)

'''用 SendInput 做真实鼠标移动+点击（比 mouse_event 更像真人操作）。'''
import ctypes
import sys
import time
from ctypes import wintypes
user32 = ctypes.WinDLL('user32', use_last_error = True)
INPUT_MOUSE = 0
MOUSEEVENTF_MOVE = 1
MOUSEEVENTF_ABSOLUTE = 32768
MOUSEEVENTF_LEFTDOWN = 2
MOUSEEVENTF_LEFTUP = 4

class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ('dx', wintypes.LONG),
        ('dy', wintypes.LONG),
        ('mouseData', wintypes.DWORD),
        ('dwFlags', wintypes.DWORD),
        ('time', wintypes.DWORD),
        ('dwExtraInfo', ctypes.POINTER(wintypes.ULONG))]


class _INPUTunion(ctypes.Union):
    _fields_ = [
        ('mi', MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [
        ('type', wintypes.DWORD),
        ('u', _INPUTunion)]


def screen_size():
    return (user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))


def move(x, y):
    (w, h) = screen_size()
    ax = int(x * 65535 / (w - 1))
    ay = int(y * 65535 / (h - 1))
    mi = MOUSEINPUT(ax, ay, 0, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE, 0, None)
    inp = INPUT(INPUT_MOUSE, _INPUTunion(mi))
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def click(x, y, hold=0.08):
    move(x, y)
    time.sleep(0.25)
    mi = MOUSEINPUT(0, 0, 0, MOUSEEVENTF_LEFTDOWN, 0, None)
    user32.SendInput(1, ctypes.byref(INPUT(INPUT_MOUSE, _INPUTunion(mi))), ctypes.sizeof(INPUT))
    time.sleep(hold)
    mi = MOUSEINPUT(0, 0, 0, MOUSEEVENTF_LEFTUP, 0, None)
    user32.SendInput(1, ctypes.byref(INPUT(INPUT_MOUSE, _INPUTunion(mi))), ctypes.sizeof(INPUT))

if __name__ == '__main__':
    pts = [ tuple((int(v) for v in a.split(','))) for a in sys.argv[1:] ]
    for i, (x, y) in enumerate(pts):
        click(x, y)
        print('clicked (%d,%d)' % (x, y))
        time.sleep(0.6)
