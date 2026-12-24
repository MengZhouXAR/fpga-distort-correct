"""Independent FPGA geometry controls; gimbal commands never enter this tab."""
import queue
import threading
import tkinter as tk
from tkinter import ttk
from display_dpi import ui_pixels

from fpga_rotation import FpgaSerialLink
from fpga_geometry import encode_geometry_angle, geometry_status, MODE_LIMITS
from fpga_image_mode import encode_image_mode, MODE_LABELS as IMAGE_MODE_LABELS
from serial_devices import (device_from_display, enumerate_ports, format_port,
                            matching_ports, select_port)


class FpgaRotationPanel:
    def __init__(self, tabs):
        self.frame = ttk.Frame(tabs, padding=10)
        tabs.add(self.frame, text='FPGA 变换')
        self.link = FpgaSerialLink()
        self.port_records = []
        self.closed = threading.Event()
        self.jobs, self.events = queue.Queue(), queue.Queue()
        self.busy = False
        self.auto_enabled = True
        self.revision = 0
        self.controls = []
        self.arm_device = lambda: None
        self.device = tk.StringVar()
        self.mode = tk.StringVar(value='rotation')
        self._active_mode = 'rotation'
        self._angles = {'rotation': '0', 'perspective': '0'}
        self._polarities = {'rotation': 1, 'perspective': 1}
        self.angle = tk.StringVar(value='0')
        self.polarity = tk.IntVar(value=1)
        self.range_text = tk.StringVar(value='旋转角度 ±135°')
        self.connection = tk.StringVar(value='FPGA 串口未连接')
        self.status = tk.StringVar(value='尚未发送角度')
        self.preview = tk.StringVar(value='选择模式并点击发送后生效')
        self.image_mode = tk.StringVar(value='0：关闭后级增强')
        self.image_status = tk.StringVar(value='图像增强：未发送')

        def label(text):
            ttk.Label(self.frame, text=text, wraplength=ui_pixels(self.frame, 270)).pack(anchor='w', pady=(6, 2))
        def control(widget, state='normal'):
            self.controls.append((widget, state))
            return widget
        label('FPGA 串口 / 115200 · 8N1')
        self.port_box = control(ttk.Combobox(self.frame, textvariable=self.device))
        self.port_box.pack(fill='x')
        row = ttk.Frame(self.frame)
        row.pack(fill='x', pady=3)
        for text, action in [('刷新', self.refresh), ('连接', self.connect), ('断开', self.disconnect)]:
            control(ttk.Button(row, text=text, command=action, width=7)).pack(
                side='left', expand=True, fill='x')
        ttk.Label(self.frame, textvariable=self.connection, wraplength=ui_pixels(self.frame, 270)).pack(anchor='w')
        label('处理模式')
        row = ttk.Frame(self.frame)
        row.pack(fill='x')
        for text, value in [('旋转', 'rotation'), ('透视', 'perspective')]:
            control(ttk.Radiobutton(row, text=text, variable=self.mode, value=value,
                                    command=self.change_mode)).pack(side='left', expand=True)
        ttk.Label(self.frame, textvariable=self.range_text, wraplength=ui_pixels(self.frame, 270)).pack(
            anchor='w', pady=(8, 2))
        self.angle_box = control(ttk.Spinbox(self.frame, from_=-135, to=135, increment=1,
                                            textvariable=self.angle))
        self.angle_box.pack(fill='x')
        label('发送角度方向')
        row = ttk.Frame(self.frame)
        row.pack(fill='x')
        for text, value in [('正向', 1), ('反向', -1)]:
            control(ttk.Radiobutton(row, text=text, variable=self.polarity,
                                    value=value)).pack(side='left', expand=True)
        row = ttk.Frame(self.frame)
        row.pack(fill='x', pady=8)
        control(ttk.Button(row, text='发送模式＋角度', command=self.send)).pack(
            side='left', expand=True, fill='x')
        control(ttk.Button(row, text='发送 0°', command=lambda: self.send(zero=True))).pack(
            side='left', expand=True, fill='x')
        label('图像增强')
        image_row = ttk.Frame(self.frame)
        image_row.pack(fill='x')
        image_values = tuple(f'{mode}：{label}' for mode, label in IMAGE_MODE_LABELS.items())
        self.image_box = control(ttk.Combobox(
            image_row, state='readonly', width=18,
            textvariable=self.image_mode, values=image_values))
        self.image_box.pack(side='left', fill='x', expand=True)
        control(ttk.Button(image_row, text='发送挡位', command=self.send_image_mode,
                           width=9)).pack(side='left', padx=(6, 0))
        ttk.Separator(self.frame).pack(fill='x', pady=6)
        ttk.Label(self.frame, textvariable=self.status, wraplength=ui_pixels(self.frame, 270)).pack(anchor='w')
        self.worker = threading.Thread(target=self.run, daemon=True)
        self.worker.start()
        self.timer = self.frame.after(50, self.poll)

    def change_mode(self):
        mode = self.mode.get()
        if mode not in MODE_LIMITS:
            self.mode.set(self._active_mode)
            return
        if mode != self._active_mode:
            self._angles[self._active_mode] = self.angle.get()
            self._polarities[self._active_mode] = self.polarity.get()
            self._active_mode = mode
            self.angle.set(self._angles[mode])
            self.polarity.set(self._polarities[mode])
        limit = MODE_LIMITS[mode]
        title = '旋转' if mode == 'rotation' else '透视'
        self.angle_box.configure(from_=-limit, to=limit)
        self.range_text.set(f'{title}角度 ±{limit}°')
        self.preview.set(f'已选择{title}，点击发送后生效')

    def update_controls(self):
        for widget, normal in self.controls:
            widget.configure(state='disabled' if self.busy else normal)

    def submit(self, job):
        if self.busy or self.closed.is_set():
            return
        self.busy = True
        self.revision += 1
        self.update_controls()
        self.jobs.put(job)

    def run(self):
        try:
            while not self.closed.is_set():
                job = self.jobs.get()
                if job is None or self.closed.is_set():
                    break
                try:
                    self.events.put(('ok', job()))
                except Exception as exc:
                    self.events.put(('error', str(exc)))
        finally:
            self.link.disconnect()

    def poll(self):
        while True:
            try:
                kind, result = self.events.get_nowait()
            except queue.Empty:
                break
            self.busy = False
            if isinstance(result, list):
                self.port_records = result
                values = [format_port(record) for record in result]
                self.port_box.configure(values=values)
                current = device_from_display(self.device.get())
                if current and any(record.device.casefold() == current.casefold()
                                   for record in result):
                    pass
                elif not current:
                    selected = select_port(result, 'fpga')
                    if selected:
                        self.device.set(format_port(selected))
                candidates = matching_ports(result, 'fpga')
                if candidates:
                    suffix = f'（匹配到 {len(candidates)} 个 FPGA 候选）' if len(candidates) > 1 else ''
                    self.status.set('FPGA 串口：' + format_port(candidates[0]) + suffix)
                else:
                    self.status.set('可用串口：' + (', '.join(values) or '未发现设备') +
                                    '；未识别到 CP210x FPGA')
            else:
                self.status.set(('失败：' if kind == 'error' else '') + result)
        info = self.link.info
        self.connection.set(f'FPGA 已连接：{info[0]} @ {info[1]}' if info else 'FPGA 串口未连接')
        self.update_controls()
        self.timer = self.frame.after(50, self.poll)

    def refresh(self):
        def job():
            return enumerate_ports()
        self.submit(job)

    def connect(self, *, automatic=False):
        if not automatic:
            self.auto_enabled = True
        device = device_from_display(self.device.get())
        if not device:
            self.status.set('请填写或选择 FPGA COM 口')
            return
        arm = self.arm_device()
        if arm and device.casefold() == arm.casefold():
            self.status.set('FPGA 与云台必须使用不同 COM 口')
            return
        def job():
            self.link.connect(device)
            return f'已连接 {device}；未发送角度'
        self.submit(job)

    def disconnect(self, *, automatic=False):
        if not automatic:
            self.auto_enabled = False
        def job():
            self.link.disconnect()
            return 'FPGA 串口已断开；画面保持此前目标角度'
        self.submit(job)

    def send(self, zero=False):
        if self.busy or self.closed.is_set():
            return
        try:
            target = encode_geometry_angle('0' if zero else self.angle.get(),
                                           mode=self.mode.get(), polarity=self.polarity.get())
            if self.link.info is None:
                raise ValueError('请先连接 FPGA 串口')
            if zero:
                self.angle.set('0')
            self._angles[self.mode.get()] = self.angle.get()
            self.preview.set(f'指令 {target.angle_deg:+g}° → 发送 {target.map_deg:+g}°\n'
                             + target.packet.hex(' ').upper())
            def job():
                self.link.send(target)
                return geometry_status(target)
            self.submit(job)
        except ValueError as exc:
            self.status.set(str(exc))

    def send_image_mode(self):
        if self.busy or self.closed.is_set():
            return
        try:
            target = encode_image_mode(self.image_mode.get().split('：', 1)[0])
            if self.link.info is None:
                raise ValueError('请先连接 FPGA 串口')
            self.image_status.set(f'准备发送：{target.label} · {target.packet.hex(" ").upper()}')

            def job():
                self.link.send_packet(target.packet)
                return f'图像挡位已发送：{target.label}（无 FPGA 回执）'

            self.submit(job)
        except ValueError as exc:
            self.status.set(str(exc))

    def close(self):
        self.frame.after_cancel(self.timer)
        self.closed.set()
        self.jobs.put(None)
