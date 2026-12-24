"""Parameter workspace plus an independent display window."""
import os
import tkinter as tk
from tkinter import ttk
from display_dpi import ui_pixels


def build_layout(app, root):
    px = lambda value: ui_pixels(root, value)
    from metric_dashboard import apply_theme, MetricDashboard
    apply_theme(root)
    cpu_only = os.environ.get('FPGA_CPU_ONLY') == '1'
    root.title('FPGA 图像矫正 · 独立 / 联动控制 · ' + ('CPU 独立版' if cpu_only else '效果分析'))
    root.geometry(f'{px(1280)}x{px(860)}+20+20')
    root.minsize(px(960), px(640))
    if os.name == 'nt':
        root.state('zoomed')
    root.columnconfigure(1, weight=1)
    root.rowconfigure(0, weight=1)

    app.sidebar = side = ttk.Frame(root, width=px(350), padding=(10, 10, 8, 10))
    side.grid(row=0, column=0, sticky='nsew')
    side.grid_propagate(False)
    side.columnconfigure(0, weight=1)
    side.rowconfigure(1, weight=1)
    title = ttk.Frame(side)
    title.grid(row=0, column=0, sticky='ew', pady=(0, 10))
    ttk.Label(title, text='图像矫正效果分析', font=('Microsoft YaHei', 18, 'bold')).pack(anchor='w')

    # Long hardware pages scroll without pushing the metrics off screen.
    controls = ttk.Frame(side)
    controls.grid(row=1, column=0, sticky='nsew')
    controls.columnconfigure(0, weight=1)
    controls.rowconfigure(0, weight=1)
    app.controls_canvas = canvas = tk.Canvas(controls, bg='#edf2f7', highlightthickness=0, width=1)
    canvas.grid(row=0, column=0, sticky='nsew')
    scroll = ttk.Scrollbar(controls, orient='vertical', command=canvas.yview)
    scroll.grid(row=0, column=1, sticky='ns')
    def update_scroll(first, last):
        scroll.set(first, last)
        if float(first) <= 0 and float(last) >= 1:
            scroll.grid_remove()
        else:
            scroll.grid()
    canvas.configure(yscrollcommand=update_scroll)
    app.control_tabs = tabs = ttk.Notebook(canvas)
    item = canvas.create_window(0, 0, window=tabs, anchor='nw')
    canvas.bind('<Configure>', lambda event: canvas.itemconfigure(item, width=event.width))
    tabs.bind('<Configure>', lambda event: canvas.configure(scrollregion=canvas.bbox('all')))
    source, settings = ttk.Frame(tabs, padding=8), ttk.Frame(tabs, padding=8)
    tabs.add(source, text='采集')
    tabs.add(settings, text='测量')
    from arm_panel import ArmPanel
    from fpga_rotation_panel import FpgaRotationPanel
    app.fpga_rotation = FpgaRotationPanel(tabs)
    app.arm = ArmPanel(tabs)
    tabs.insert(2, app.arm.frame)
    tabs.tab(app.arm.frame, text='云台')
    tabs.tab(app.fpga_rotation.frame, text='FPGA')
    app.arm.fpga_device = lambda: app.fpga_rotation.link.info[0] if app.fpga_rotation.link.info else None
    app.fpga_rotation.arm_device = lambda: (app.arm.port.port if app.arm.port is not None and app.arm.port.is_open else None)
    from linked_panel import LinkedPanel
    app.linked = LinkedPanel(tabs, app.arm, app.fpga_rotation)
    app.device = tk.StringVar(value='1')
    app.backend = tk.StringVar(value='DirectShow')
    app.resolution = tk.StringVar(value='1920x1080')
    app.capture_fps = tk.StringVar(value='60')
    source.columnconfigure(1, weight=1)
    for row, (name, var, values) in enumerate([
        ('设备编号', app.device, tuple(map(str, range(10)))),
        ('驱动', app.backend, ('DirectShow', 'MSMF', '自动')),
        ('分辨率', app.resolution, ('1920x1080', '1280x720', '640x480')),
        ('帧率', app.capture_fps, ('60', '30', '25', '50', '15'))]):
        ttk.Label(source, text=name).grid(row=row, column=0, sticky='w', pady=5)
        ttk.Combobox(source, textvariable=var, values=values, width=14,
                     state='normal' if row == 0 else 'readonly').grid(row=row, column=1, sticky='ew', padx=(8, 0))
    ttk.Label(source, text='视频格式').grid(row=4, column=0, sticky='w', pady=5)
    ttk.Label(source, text='MJPG（固定）').grid(row=4, column=1, sticky='w', padx=(8, 0))
    capture_buttons = ttk.Frame(source)
    capture_buttons.grid(row=5, column=0, columnspan=2, sticky='ew', pady=(8, 10))
    for text, fn in [('连接采集卡', app.open_camera), ('停止采集', app.stop)]:
        ttk.Button(capture_buttons, text=text, command=fn).pack(side='left', fill='x', expand=True, padx=2)
    ttk.Separator(source).grid(row=6, column=0, columnspan=2, sticky='ew', pady=(0, 8))
    files = ttk.Frame(source)
    files.grid(row=7, column=0, columnspan=2, sticky='ew')
    files.columnconfigure((0, 1), weight=1, uniform='files')
    for index, (name, fn) in enumerate([
        ('打开照片', app.open_image), ('打开视频', app.open_video)]):
        ttk.Button(files, text=name, command=fn).grid(row=0, column=index,
            sticky='ew', padx=2, pady=3)

    app.cols, app.rows = tk.StringVar(value='11'), tk.StringVar(value='8')
    app.tolerance = tk.StringVar(value='1.0')
    for row, (name, var) in enumerate([('内角点列', app.cols), ('内角点行', app.rows), ('零分阈值 (%)', app.tolerance)]):
        ttk.Label(settings, text=name).grid(row=row, column=0, sticky='w', pady=7)
        ttk.Entry(settings, textvariable=var, width=9).grid(row=row, column=1, padx=5)
    app.analysis_rate = tk.StringVar(value='不限')
    ttk.Label(settings, text='分析频率').grid(row=3, column=0, sticky='w', pady=7)
    ttk.Combobox(settings, textvariable=app.analysis_rate, values=('5', '10', '15', '30', '不限'), state='readonly', width=9).grid(row=3, column=1)
    app.allow_partial = tk.BooleanVar(value=True)
    app.gpu_detection = tk.BooleanVar(value=False)
    ttk.Checkbutton(settings, text='允许局部网格测量', variable=app.allow_partial).grid(row=4, column=0, columnspan=2, sticky='w', pady=10)
    if not cpu_only:
        ttk.Checkbutton(settings, text='GPU 候选检测（实验）', variable=app.gpu_detection).grid(row=5, column=0, columnspan=2, sticky='w')

    def fit_controls(event=None):
        selected = tabs.nametowidget(tabs.select())
        selected.update_idletasks()
        tabs.configure(height=selected.winfo_reqheight())
        canvas.yview_moveto(0)
    tabs.bind('<<NotebookTabChanged>>', lambda event: root.after_idle(fit_controls))
    root.after_idle(fit_controls)
    def bind_wheel(widget):
        def wheel(event):
            region = canvas.bbox('all')
            if region and region[3] > canvas.winfo_height():
                canvas.yview_scroll(-int(event.delta / 120), 'units')
        widget.bind('<MouseWheel>', wheel, add='+')
        for child in widget.winfo_children():
            bind_wheel(child)
    bind_wheel(tabs)

    main = ttk.Frame(root, padding=(2, 10, 10, 8))
    main.grid(row=0, column=1, sticky='nsew')
    main.columnconfigure(0, weight=1)
    main.rowconfigure(1, weight=1)
    head = ttk.Frame(main)
    head.grid(row=0, column=0, sticky='ew', pady=(0, 8))
    app.workspace = ttk.Notebook(main)
    app.workspace.grid(row=1, column=0, sticky='nsew')
    app.live_page = ttk.Frame(app.workspace)
    app.details_page = ttk.Frame(app.workspace)
    for page, name in [(app.live_page, '参数总览'), (app.details_page, '运行详情')]:
        app.workspace.add(page, text=name)
    app.show_annotations = tk.BooleanVar(value=False)
    app.show_annotations.trace_add('write', app.refresh_annotations)
    from display_window import DisplayWindow
    app.display = DisplayWindow(app, app.live_page)
    from sfr_panel import SfrPanel
    app.sfr = SfrPanel(app)
    ttk.Button(head, text='MTF / SFR 测试', command=app.sfr.show).pack(side='right')

    app.status = tk.StringVar(value='就绪')
    app.telemetry = tk.StringVar(value='未连接')
    app.capture_mode_text = tk.StringVar(value='等待输入 · MJPG 固定格式')
    footer = ttk.Frame(main, padding=(6, 6))
    footer.grid(row=2, column=0, sticky='ew')
    footer.columnconfigure(0, weight=1)
    for row, (var, height) in enumerate([(app.status, 28)]):
        box = ttk.Frame(footer, height=px(height))
        box.grid(row=row, column=0, sticky='ew')
        box.pack_propagate(False)
        label = ttk.Label(box, textvariable=var, anchor='nw', foreground='#52677f' if row == 0 else '#172b45')
        label.pack(fill='both', expand=True)
        box.bind('<Configure>', lambda event, label=label: label.configure(wraplength=max(100, event.width)))

    app.metrics = tk.StringVar(value='等待测量\n完整棋盘格与局部网格结果将分别标记。')
    app.dashboard = MetricDashboard(app.display.frame, app, details_parent=app.details_page)
    app.dashboard.frame.pack(fill='both', expand=True, padx=8, pady=8)
    capture_info = ttk.LabelFrame(app.details_page, text='采集信息', padding=10)
    capture_info.pack(side='bottom', fill='x', padx=8, pady=(0, 8))
    for var in (app.capture_mode_text, app.telemetry, app.arm.preview,
                app.fpga_rotation.preview, app.fpga_rotation.image_status, app.linked.preview):
        label = ttk.Label(capture_info, textvariable=var)
        label.pack(fill='x', pady=2)
        capture_info.bind('<Configure>', lambda event, label=label:
                          label.configure(wraplength=max(100, event.width - px(24))), add='+')
    root.protocol('WM_DELETE_WINDOW', app.close)
    app.poll_job = root.after(15, app.poll)

