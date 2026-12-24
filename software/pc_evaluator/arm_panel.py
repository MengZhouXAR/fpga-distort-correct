"""串口操作放在单一后台线程，界面线程只收取结果。"""
import queue
import threading
import tkinter as tk
from tkinter import ttk
from display_dpi import ui_pixels
from arm_control import AXIS_DIRECTIONS, command, move_in_sequence
from serial_devices import (device_from_display, enumerate_ports, format_port,
                            matching_ports, select_port)


class ArmPanel:
    def __init__(self, tabs):
        self.fpga_device = lambda: None
        self.frame = ttk.Frame(tabs, padding=10)
        tabs.add(self.frame, text='相机云台')
        self.port = None
        self.port_records = []
        self.closed = threading.Event()
        self.jobs, self.events = queue.Queue(), queue.Queue()
        self.busy = False
        self.auto_enabled = True
        self.revision = 0
        self.controls = []
        self.motion_buttons = []
        self.connection = tk.StringVar(value='未连接')
        self.device = tk.StringVar()
        self.baud = tk.StringVar(value='115200')
        self.angles = [tk.StringVar(value='0'), tk.StringVar(value='0')]
        self.duration = tk.StringVar(value='1000')
        self.limit = tk.StringVar(value='0')
        self.status = tk.StringVar(value='等待自动连接')
        self.preview = tk.StringVar(value='尚未发送目标位置')
        def label(text):
            ttk.Label(self.frame, text=text, wraplength=ui_pixels(self.frame, 270)).pack(anchor='w', pady=(6,2))
        def entry(var, values=None):
            w = (ttk.Combobox(self.frame, textvariable=var, values=values, state='readonly')
                 if values else ttk.Entry(self.frame, textvariable=var))
            w.pack(fill='x')
            return w
        def button(text, fn):
            w = ttk.Button(self.frame, text=text, command=fn)
            w.pack(fill='x', pady=3)
            self.controls.append(w)
            return w
        label('串口 / 波特率（8N1）')
        # 串口允许手动填写；刷新按钮只枚举设备，不连接。
        self.port_box = ttk.Combobox(self.frame, textvariable=self.device)
        self.port_box.pack(fill='x')
        entry(self.baud, ('115200','9600','57600','38400','19200'))
        row = ttk.Frame(self.frame)
        row.pack(fill='x', pady=3)
        for text, fn in [('刷新', self.refresh), ('连接', self.connect), ('断开', self.disconnect)]:
            b = ttk.Button(row, text=text, command=fn, width=7)
            b.pack(side='left', expand=True, fill='x')
            self.controls.append(b)
        ttk.Label(self.frame, textvariable=self.connection, wraplength=ui_pixels(self.frame, 270)).pack(anchor='w')
        for axis, title in [(0,'倾斜'), (1,'旋转')]:
            label(title)
            entry(self.angles[axis])
        label('时间 / 范围')
        row = ttk.Frame(self.frame)
        row.pack(fill='x')
        ttk.Entry(row, textvariable=self.duration, width=10).pack(side='left', fill='x', expand=True)
        ttk.Entry(row, textvariable=self.limit, width=10).pack(side='right', fill='x', expand=True)
        for text, axes in [('倾斜到目标', (0,)), ('旋转到目标', (1,)), ('先倾斜 → 再旋转', (0,1))]:
            b = button(text, lambda a=axes:self.move(a))
            self.motion_buttons.append((b,text))
        ttk.Label(self.frame, textvariable=self.status, wraplength=ui_pixels(self.frame, 270)).pack(anchor='w')
        self.worker = threading.Thread(target=self.run, daemon=True)
        self.worker.start()
        self.timer = self.frame.after(50,self.poll)

    def submit(self, fn):
        if self.busy or self.closed.is_set():
            return
        self.busy = True
        self.revision += 1
        for b in self.controls:
            b.configure(state='disabled')
        self.jobs.put(fn)

    def run(self):
        try:
            while not self.closed.is_set():
                fn = self.jobs.get()
                if fn is None or self.closed.is_set():
                    break
                try:
                    self.events.put(('ok', fn()))
                except Exception as exc:
                    if self.port is not None:
                        try:
                            self.port.close()
                        except Exception:
                            pass
                        self.port = None
                    self.events.put(('error', str(exc)))
        finally:
            if self.port is not None:
                self.port.close()

    def poll(self):
        try:
            kind, result = self.events.get_nowait()
            if kind == 'progress':
                self.status.set(result)
                self.timer = self.frame.after(50,self.poll)
                return
            self.busy = False
            for b in self.controls:
                b.configure(state='normal')
            if self.port is not None and self.port.is_open:
                self.connection.set(f'串口已连接：{self.port.port} @ {self.port.baudrate}')
            else:
                self.connection.set('未连接')
            if isinstance(result, list):
                self.port_records = result
                values = [format_port(record) for record in result]
                self.port_box.configure(values=values)
                current = device_from_display(self.device.get())
                if current and any(record.device.casefold() == current.casefold()
                                   for record in result):
                    pass
                elif not current:
                    selected = select_port(result, 'arm')
                    if selected:
                        self.device.set(format_port(selected))
                candidates = matching_ports(result, 'arm')
                if candidates:
                    suffix = f'（匹配到 {len(candidates)} 个云台候选）' if len(candidates) > 1 else ''
                    self.status.set('云台串口：' + format_port(candidates[0]) + suffix)
                else:
                    self.status.set('串口：' + (', '.join(values) or '未发现设备') +
                                    '；未识别到 CH340 云台')
            else:
                self.status.set(('失败，连接已关闭：' if kind=='error' else '') + result)
        except queue.Empty:
            pass
        self.timer = self.frame.after(50,self.poll)

    def refresh(self):
        def work():
            return enumerate_ports()
        self.submit(work)

    def connect(self, *, automatic=False):
        if not automatic:
            self.auto_enabled = True
        device, baud = device_from_display(self.device.get()), self.baud.get()
        if not device:
            self.status.set('请先刷新或填写 COM 端口')
            return
        fpga = self.fpga_device()
        if fpga and device.casefold() == fpga.casefold():
            self.status.set('云台与 FPGA 必须使用不同 COM 口')
            return
        def work():
            import serial
            if self.port is not None:
                self.port.close()
                self.port = None
            p = serial.Serial(port=None, baudrate=int(baud), timeout=.1, write_timeout=.5)
            try:
                p.dtr = p.rts = False
                p.port = device
                p.open()
            except Exception:
                p.close()
                raise
            self.port = p
            return f'已连接 {device} @ {baud}；未发送运动指令'
        self.submit(work)

    def disconnect(self, *, automatic=False):
        if not automatic:
            self.auto_enabled = False
        def work():
            if self.port is not None:
                self.port.close()
                self.port = None
            return '已断开；断开串口不会停止已下发的运动'
        self.submit(work)

    def move(self, axes):
        if self.busy:
            return
        try:
            duration = int(self.duration.get())
            limit = float(self.limit.get())
            if limit == 0:
                limit = 135  # 0 selects the existing mechanical limit, never unlimited motion.
            commands = [command(a, self.angles[a].get(), AXIS_DIRECTIONS[a],
                                duration, limit) for a in axes]
            if self.port is None or not self.port.is_open:
                self.status.set('尚未连接串口，等待自动连接')
                return
            targets = '，'.join(f'{("倾斜", "旋转")[a]} {float(self.angles[a].get()):g}' for a in axes)
            note = ''
            if 1 in axes:
                a = float(self.angles[1].get()) * AXIS_DIRECTIONS[1]
                note = ('\n旋转超出实测范围：使用端点斜率估算。'
                        if not -90.3 <= a <= 89.8 else '\n旋转使用实测角度分段补偿。')
            self.preview.set('本次目标：' + targets + '\n' + '\n'.join(commands) + note)
            def work():
                if self.port is None or not self.port.is_open:
                    raise ValueError('请先连接串口')
                complete = move_in_sequence(self.port, axes, commands, duration, self.closed,
                                            lambda text:self.events.put(('progress',text)))
                return ('目标已发送：' + targets + '\n按时间等待已结束，无实际到位反馈。'
                        if complete else '后续步骤已取消；已发送的运动不会自动停止。')
            self.submit(work)
        except (ValueError, OverflowError) as exc:
            self.status.set(str(exc))

    def close(self):
        self.frame.after_cancel(self.timer)
        self.closed.set()
        self.jobs.put(None)
