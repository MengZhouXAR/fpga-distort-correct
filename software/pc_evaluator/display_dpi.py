"""Native pixel rendering on Windows; call before creating any Tk windows."""
import sys


def enable_dpi_awareness():
    if sys.platform != 'win32':
        return
    import ctypes
    try:
        # The packaged manifest normally establishes this before Python starts.
        # Also cover source launches and older Windows versions.
        if ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return
    except (AttributeError, OSError):
        pass
    try:
        if ctypes.windll.shcore.SetProcessDpiAwareness(2) == 0:
            return
    except (AttributeError, OSError):
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except (AttributeError, OSError):
        pass


def ui_pixels(widget, value):
    """Keep fixed layout dimensions proportional to Tk's native DPI fonts."""
    return max(1, round(value * widget.winfo_fpixels('1i') / 96))


def dpi_info(window):
    if sys.platform != 'win32':
        return {}
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    user32.GetDpiForWindow.argtypes = [wintypes.HWND]
    awareness = ctypes.c_int(-1)
    ctypes.windll.shcore.GetProcessDpiAwareness(None, ctypes.byref(awareness))
    return {'dpi_awareness': awareness.value,
            'window_dpi': user32.GetDpiForWindow(window.winfo_id())}
