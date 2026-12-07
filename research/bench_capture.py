"""Time the capture paths the bot could use, WITHOUT the game (research).

The bot grabs the game with PrintWindow (btd6bot/screen.py) and falls back
to mss. This script times, on this machine:

  * mss: a BitBlt of the screen area of a 1920x1200 client rectangle,
    full and a small HUD-sized crop (the cash counter's box);
  * PrintWindow(PW_CLIENTONLY | PW_RENDERFULLCONTENT) of a synthetic window
    - a plain Win32 window the script creates itself, 1920x1200, placed
    off-screen and never activated, so it cannot sit over, or take focus
    from, any other window. A real Direct3D window is not the same thing
    (PrintWindow asks the compositor for the frame), so this number is the
    cost of the GDI path (DC, bitmap, GetBitmapBits, numpy copy) and not a
    promise for the game;
  * the numpy work the bot does after a grab (BGRA -> BGR copy).

It never looks at, touches or captures the game window. Sampling the
screen with mss only reads pixels of the desktop, as the recorder does.

    python research/bench_capture.py [--n 100]
"""
import argparse
import ctypes
import statistics
import time

import mss
import numpy as np
import win32api
import win32con
import win32gui
import win32ui

W, H = 1920, 1200


def stats(label, times):
    ms = sorted(t * 1000 for t in times)
    print(f"{label:<44} median {statistics.median(ms):6.2f} ms   p95 {ms[int(0.95 * (len(ms) - 1))]:6.2f} ms   "
          f"min {ms[0]:6.2f}")


def bench_mss(n):
    with mss.MSS() if hasattr(mss, "MSS") else mss.mss() as sct:
        full = {"left": 0, "top": 0, "width": W, "height": H}
        hud = {"left": 351, "top": 54, "width": 263, "height": 78}
        for name, box in (("mss full 1920x1200 (BGRA)", full), ("mss HUD crop 263x78", hud)):
            sct.grab(box)
            ts = []
            for _ in range(n):
                t0 = time.perf_counter()
                img = np.asarray(sct.grab(box))[:, :, :3]
                img = np.ascontiguousarray(img)
                ts.append(time.perf_counter() - t0)
            stats(name + " + BGR copy", ts)


def make_window():
    """A 1920x1200 window far off-screen, never activated, never shown to
    the user (WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW, SW_SHOWNOACTIVATE)."""
    cls = "PerceptionBenchWnd"
    wc = win32gui.WNDCLASS()
    wc.lpszClassName = cls
    wc.hInstance = win32api.GetModuleHandle(None)
    wc.lpfnWndProc = {}
    try:
        win32gui.RegisterClass(wc)
    except win32gui.error:
        pass
    ex = win32con.WS_EX_NOACTIVATE | win32con.WS_EX_TOOLWINDOW
    hwnd = win32gui.CreateWindowEx(ex, cls, "bench", win32con.WS_POPUP, -20000, -20000, W, H,
                                   0, 0, wc.hInstance, None)
    win32gui.ShowWindow(hwnd, win32con.SW_SHOWNOACTIVATE)
    return hwnd


def print_window(hwnd, flags=3):
    """The same GDI steps as Screen._grab_window."""
    hdc = win32gui.GetWindowDC(hwnd)
    dc = win32ui.CreateDCFromHandle(hdc)
    mem = dc.CreateCompatibleDC()
    bmp = win32ui.CreateBitmap()
    bmp.CreateCompatibleBitmap(dc, W, H)
    mem.SelectObject(bmp)
    ctypes.windll.user32.PrintWindow(hwnd, mem.GetSafeHdc(), flags)
    arr = np.frombuffer(bmp.GetBitmapBits(True), dtype=np.uint8).reshape(H, W, 4)
    img = arr[:, :, :3].copy()
    win32gui.DeleteObject(bmp.GetHandle())
    mem.DeleteDC()
    dc.DeleteDC()
    win32gui.ReleaseDC(hwnd, hdc)
    return img


def bench_printwindow(n):
    hwnd = make_window()
    try:
        print_window(hwnd)
        for flags, name in ((3, "PrintWindow client|renderfull (bot)"), (1, "PrintWindow client only")):
            ts = []
            for _ in range(n):
                t0 = time.perf_counter()
                print_window(hwnd, flags)
                ts.append(time.perf_counter() - t0)
            stats("synthetic window " + name, ts)
    finally:
        win32gui.DestroyWindow(hwnd)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=100)
    a = ap.parse_args()
    bench_mss(a.n)
    bench_printwindow(a.n)


if __name__ == "__main__":
    main()
