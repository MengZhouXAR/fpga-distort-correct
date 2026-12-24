"""Optional cursor confinement to the parameter window's screen."""
import ctypes
import os
from ctypes import wintypes as W
import tkinter as tk
from tkinter import ttk
from display_monitors import monitors


class WindowsMouse:
    RETURN_ID, RELEASE_ID = 0x5141, 0x5142

    def __init__(self):
        self.api = ctypes.WinDLL('user32', use_last_error=True)
        self.api.ClipCursor.argtypes = [ctypes.POINTER(W.RECT)]
        self.api.ClipCursor.restype = W.BOOL
        self.api.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
        self.api.SetCursorPos.restype = W.BOOL
        self.api.GetForegroundWindow.restype = W.HWND
        self.api.GetWindowThreadProcessId.argtypes = [W.HWND, ctypes.POINTER(W.DWORD)]
        self.api.RegisterHotKey.argtypes = [W.HWND, ctypes.c_int, W.UINT, W.UINT]
        self.api.UnregisterHotKey.argtypes = [W.HWND, ctypes.c_int]
        self.api.PeekMessageW.argtypes = [ctypes.POINTER(W.MSG), W.HWND, W.UINT, W.UINT, W.UINT]
        self.hotkeys = []

    def register(self):
        for identity, key in [(self.RETURN_ID, ord('M')), (self.RELEASE_ID, ord('U'))]:
            if self.api.RegisterHotKey(None, identity, 0x4003, key):  # Ctrl+Alt, no repeat
                self.hotkeys.append(identity)
        return len(self.hotkeys) == 2

    def events(self):
        msg = W.MSG()
        # Only consume this thread's hotkey messages, leaving Tk events intact.
        while self.api.PeekMessageW(ctypes.byref(msg), None, 0x0312, 0x0312, 1):
            if msg.wParam in self.hotkeys:
                yield 'return' if msg.wParam == self.RETURN_ID else 'release'

    def active(self):
        pid = W.DWORD()
        self.api.GetWindowThreadProcessId(self.api.GetForegroundWindow(), ctypes.byref(pid))
        return pid.value == os.getpid()

    def clip(self, bounds):
        rect = W.RECT(*bounds) if bounds else None
        if not self.api.ClipCursor(ctypes.byref(rect) if rect is not None else None):
            raise ctypes.WinError(ctypes.get_last_error())

    def move(self, x, y):
        if not self.api.SetCursorPos(x, y):
            raise ctypes.WinError(ctypes.get_last_error())

    def close(self):
        for identity in self.hotkeys:
            self.api.UnregisterHotKey(None, identity)
        self.hotkeys.clear()


class MouseControl:
    def __init__(self, app, parent, *, native_enabled=True, backend=None):
        self.app, self.root = app, app.root
        self.backend = backend if backend is not None else (
            WindowsMouse() if os.name == 'nt' and native_enabled else None)
        self.locked = tk.BooleanVar(value=False)
        self.applied = None
        self.job = None
        self.closed = False
        row = ttk.Frame(parent, padding=(8, 2))
        row.pack(fill='x')
        ttk.Button(row, text='鼠标回电脑', command=self.return_mouse).pack(side='left', padx=(0, 6))
        ttk.Checkbutton(row, text='锁定电脑屏', variable=self.locked,
                        command=self.change_lock).pack(side='left', padx=(0, 12))
        ttk.Label(row, text='返回 Ctrl+Alt+M · 释放 Ctrl+Alt+U',
                  foreground='#52677f').pack(side='left')
        self.root.bind_all('<Escape>', self.release, add='+')
        if self.backend is not None:
            if not self.backend.register():
                self.app.status.set('鼠标快捷键被占用，可使用界面按钮或 Esc 释放')
            self.job = self.root.after(100, self.tick)

    def screen(self):
        choices = monitors(self.root)
        x, y = self.root.winfo_rootx(), self.root.winfo_rooty()
        right, bottom = x + self.root.winfo_width(), y + self.root.winfo_height()
        def overlap(m):
            return max(0, min(right, m.x+m.width)-max(x, m.x)) * max(0, min(bottom, m.y+m.height)-max(y, m.y))
        return max(choices, key=lambda m: (overlap(m), m.primary))

    def unclip(self):
        if self.applied is not None:
            self.backend.clip(None)
            self.applied = None

    def update_clip(self):
        if self.backend is None:
            return
        if not self.locked.get() or not self.backend.active() or self.root.state() in ('iconic', 'withdrawn'):
            self.unclip()
            return
        m = self.screen()
        bounds = (m.x, m.y, m.x+m.width, m.y+m.height)
        if bounds != self.applied:
            self.backend.clip(bounds)
            self.applied = bounds

    def change_lock(self):
        try:
            self.update_clip()
        except OSError as exc:
            self.release()
            self.app.status.set(f'鼠标限制未生效：{exc}')

    def return_mouse(self):
        if self.backend is None:
            return
        try:
            self.unclip()
            m = self.screen()
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
            self.backend.move(m.x+m.width//2, m.y+m.height//2)
            self.locked.set(True)
            self.update_clip()
            self.app.status.set('鼠标已回到电脑屏；Ctrl+Alt+U 或 Esc 释放')
        except OSError as exc:
            self.release()
            self.app.status.set(f'鼠标返回失败：{exc}')

    def release(self, event=None):
        self.locked.set(False)
        try:
            self.unclip()
        except OSError:
            self.app.status.set('鼠标释放失败，请切换到其他窗口或退出程序')

    def tick(self):
        self.job = None
        if self.closed:
            return
        try:
            for action in self.backend.events():
                self.return_mouse() if action == 'return' else self.release()
            self.update_clip()
        except OSError:
            self.release()
        if not self.closed:
            self.job = self.root.after(100, self.tick)

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self.job is not None:
            self.root.after_cancel(self.job)
            self.job = None
        try:
            self.release()
        finally:
            if self.backend is not None:
                self.backend.close()
