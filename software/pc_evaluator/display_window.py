"""Independent image output; all controls stay in the parameter window."""
import tkinter as tk
import os
from tkinter import ttk
from display_dpi import ui_pixels
from display_monitors import monitors, place_borderless


class DisplayWindow:
    def __init__(self, app, parent):
        self.app = app
        self.window = tk.Toplevel(app.root)
        self.window.withdraw()
        self.window.title('FPGA 图像画面')
        self.window.configure(bg='#14202b')
        self.window.minsize(320, 180)
        self.window.protocol('WM_DELETE_WINDOW', self.hide)
        self.frame = ttk.Frame(parent)
        self.frame.pack(fill='both', expand=True)
        self.fullscreen = False
        self.toolbar = ttk.Frame(self.frame, padding=(8, 5))
        self.toolbar.pack(side='top', fill='x')
        self.toolbar.columnconfigure(1, weight=1)
        ttk.Label(self.toolbar, text='画面输出').grid(row=0, column=0, sticky='w', padx=(0, 8))
        self.monitor_choice = tk.StringVar()
        self.monitor_box = ttk.Combobox(self.toolbar, textvariable=self.monitor_choice, state='readonly')
        self.monitor_box.grid(row=0, column=1, sticky='ew')
        self.monitor_box.bind('<<ComboboxSelected>>', lambda e: self.place_on_monitor())
        ttk.Button(self.toolbar, text='刷新显示屏', command=self.refresh_and_place).grid(row=0, column=2, padx=(6, 0))
        buttons = ttk.Frame(self.frame, padding=(8, 2))
        buttons.pack(fill='x')
        for text, fn in [('显示画面', self.show), ('画面全屏', self.toggle)]:
            ttk.Button(buttons, text=text, command=fn).pack(side='left', padx=(0, 6))
        ttk.Checkbutton(buttons, text='显示检测标注', variable=app.show_annotations).pack(side='left', padx=(12, 0))
        self.mouse_parent = ttk.Frame(self.frame)
        self.mouse_parent.pack(fill='x')
        self.actions = tk.Frame(self.frame, bg='#edf2f7')
        self.actions.pack(side='bottom', anchor='e', padx=8, pady=(0, 4))
        self.album_button = tk.Button(self.actions, text='相册', command=app.open_album,
            bg='#edf2f7', fg='#52677f', activebackground='#dceafa', activeforeground='#172b45',
            bd=0, padx=6, pady=4, font=('Microsoft YaHei', 10), cursor='hand2')
        self.album_button.pack(side='left')
        self.more_menu = tk.Menu(self.actions, tearoff=False)
        for name, command in [('原始帧另存为…', app.save_raw), ('导出测量结果…', app.export),
                               ('开始 / 结束记录…', app.toggle_log)]:
            self.more_menu.add_command(label=name, command=command)
        more = tk.Menubutton(self.actions, text='更多 ▾', menu=self.more_menu,
            bg='#edf2f7', fg='#52677f', activebackground='#dceafa', activeforeground='#172b45',
            bd=0, padx=6, pady=4, font=('Microsoft YaHei', 10), cursor='hand2')
        more.pack(side='right')
        px = lambda value: ui_pixels(app.root, value)
        self.shutter = tk.Canvas(self.actions, width=px(36), height=px(36),
            bg='#edf2f7', highlightthickness=1, highlightbackground='#edf2f7',
            highlightcolor='#73b9ff', takefocus=True, cursor='hand2')
        self.shutter.pack(side='left', padx=6)
        self.shutter.create_oval(px(3), px(3), px(33), px(33), outline='#8fa1b5', width=px(1))
        self.shutter.create_oval(px(7), px(7), px(29), px(29), fill='white', outline='white', tags='disc')
        self.shutter.bind('<Button-1>', self.shoot)
        self.shutter.bind('<space>', self.shoot)
        self.shutter.bind('<Return>', self.shoot)
        app.viewport = tk.Frame(self.window, bg='#14202b')
        app.viewport.pack(fill='both', expand=True)
        app.preview = tk.Label(app.viewport, bg='#14202b', fg='#dce5ed', borderwidth=0,
                               highlightthickness=0, text='等待画面')
        app.viewport.bind('<Configure>', app.resize_viewport)
        app.preview.bind('<Double-Button-1>', self.toggle)
        self.window.bind('<F11>', self.toggle)
        self.window.bind('<Escape>', lambda event: self.set_fullscreen(False))
        self.refresh_monitors()
        self.place_job = app.root.after_idle(self.place_on_monitor)

    def refresh_monitors(self):
        previous = self.monitor_choice.get()
        self.monitors = monitors(self.window)
        labels = [m.label for m in self.monitors]
        self.monitor_box.configure(values=labels)
        default = next((m.label for m in self.monitors if not m.primary), labels[0])
        self.monitor_choice.set(previous if previous in labels else default)

    def place_on_monitor(self):
        self.place_job = None
        monitor = next((m for m in self.monitors if m.label == self.monitor_choice.get()), self.monitors[0])
        self.set_fullscreen(False)
        # Negative virtual-desktop coordinates must be passed as actual positions,
        # not Tk's negative offsets relative to the right/bottom screen edge.
        width, height = min(1280, monitor.width), min(720, monitor.height)
        x, y = monitor.x + (monitor.width-width)//2, monitor.y + (monitor.height-height)//2
        self.window.geometry(f'{width}x{height}+{x}+{y}')
        self.window.deiconify()
        self.window.update_idletasks()
        self.set_fullscreen(True)
        self.app.root.lift()

    def refresh_and_place(self):
        self.refresh_monitors()
        self.place_on_monitor()

    def shoot(self, event=None):
        self.app.take_photo()
        return 'break'

    def set_fullscreen(self, enabled):
        enabled = bool(enabled)
        if enabled and not self.fullscreen:
            self.windowed_geometry = self.window.geometry()
        self.fullscreen = enabled
        if enabled:
            self.window.deiconify()
        if os.name == 'nt':
            # Tk's -fullscreen can use the primary screen or restore old window
            # dimensions on a second display. Use explicit borderless bounds.
            self.window.overrideredirect(enabled)
            if enabled:
                monitor = next((m for m in self.monitors if m.label == self.monitor_choice.get()), self.monitors[0])
                place_borderless(self.window, monitor)
            else:
                self.window.geometry(getattr(self, 'windowed_geometry', '1280x720'))
        else:
            self.window.attributes('-fullscreen', enabled)
        return 'break'

    def toggle(self, event=None):
        return self.set_fullscreen(not self.fullscreen)

    def show(self):
        self.app.workspace.select(self.app.live_page)
        self.place_on_monitor()

    def hide(self):
        self.set_fullscreen(False)
        self.window.withdraw()

