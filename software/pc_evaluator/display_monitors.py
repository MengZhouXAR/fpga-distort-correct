"""Read monitor bounds without moving the pointer or changing desktop settings."""
from dataclasses import dataclass
import os


@dataclass(frozen=True)
class Monitor:
    name: str
    x: int
    y: int
    width: int
    height: int
    primary: bool = False

    @property
    def label(self):
        return f'{self.name}{"（主屏）" if self.primary else ""} · {self.width}×{self.height}'


def monitors(window):
    if os.name == 'nt':
        import ctypes
        from ctypes import wintypes as W
        class Info(ctypes.Structure):
            _fields_ = [('size', W.DWORD), ('bounds', W.RECT),
                        ('work', W.RECT), ('flags', W.DWORD), ('device', W.WCHAR * 32)]
        result = []
        callback_type = ctypes.WINFUNCTYPE(W.BOOL, W.HANDLE, W.HDC,
                                           ctypes.POINTER(W.RECT), W.LPARAM)
        user32 = ctypes.windll.user32
        user32.GetMonitorInfoW.argtypes = [W.HANDLE, ctypes.POINTER(Info)]
        user32.EnumDisplayMonitors.argtypes = [W.HDC, ctypes.c_void_p, callback_type, W.LPARAM]
        def visit(handle, dc, rect, data):
            info = Info()
            info.size = ctypes.sizeof(info)
            if user32.GetMonitorInfoW(handle, ctypes.byref(info)):
                r = info.bounds
                name = info.device.replace('\\\\.\\DISPLAY', '显示屏 ')
                result.append(Monitor(name, r.left, r.top, r.right-r.left,
                                      r.bottom-r.top, bool(info.flags & 1)))
            return True
        if user32.EnumDisplayMonitors(None, None, callback_type(visit), 0) and result:
            return sorted(result, key=lambda m: (not m.primary, m.name))
    return [Monitor('显示屏 1', 0, 0, window.winfo_screenwidth(),
                    window.winfo_screenheight(), True)]


def place_borderless(window, monitor):
    """Cover the selected monitor, including its taskbar, without taking focus."""
    window.geometry(f'{monitor.width}x{monitor.height}+{monitor.x}+{monitor.y}')
    window.update_idletasks()
    if os.name == 'nt':
        import ctypes
        from ctypes import wintypes as W
        user32 = ctypes.WinDLL('user32', use_last_error=True)
        user32.GetAncestor.argtypes = [W.HWND, W.UINT]
        user32.GetAncestor.restype = W.HWND
        user32.SetWindowPos.argtypes = [W.HWND, W.HWND, ctypes.c_int, ctypes.c_int,
                                       ctypes.c_int, ctypes.c_int, W.UINT]
        user32.SetWindowPos.restype = W.BOOL
        # Tk's client HWND has a native wrapper. Position that outer window using
        # physical monitor bounds, also for negative coordinates and mixed DPI.
        handle = user32.GetAncestor(window.winfo_id(), 2)  # GA_ROOT
        if not user32.SetWindowPos(handle, None, monitor.x, monitor.y,
                                  monitor.width, monitor.height,
                                  0x0010 | 0x0020 | 0x0040):
            raise ctypes.WinError(ctypes.get_last_error())
