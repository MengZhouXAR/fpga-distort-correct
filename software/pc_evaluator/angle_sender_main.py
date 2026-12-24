"""Standalone FPGA rotation angle sender."""
import sys
import threading
from queue import Empty, SimpleQueue
import tkinter as tk
from tkinter import ttk

from serial.tools import list_ports

from fpga_rotation import FpgaSerialLink
from rotation_uart_control import encode_angle


class AngleSender:
    def __init__(self, root, link=None):
        self.root = root
        self.link = link or FpgaSerialLink()
        self.busy = False
        self.results = SimpleQueue()
        self.device = tk.StringVar()
        self.angle = tk.StringVar(value='0')
        self.status = tk.StringVar(value='未连接')
        root.title('FPGA 旋转角度发送')
        root.resizable(False, False)
        root.protocol('WM_DELETE_WINDOW', self.close)

        panel = ttk.Frame(root, padding=16)
        panel.grid(sticky='nsew')
        panel.columnconfigure(1, weight=1)
        ttk.Label(panel, text='FPGA 串口').grid(row=0, column=0, sticky='w', pady=5)
        self.ports = ttk.Combobox(panel, textvariable=self.device, width=15, state='readonly')
        self.ports.grid(row=0, column=1, sticky='ew', padx=8)
        self.refresh_button = ttk.Button(panel, text='刷新', command=self.refresh)
        self.refresh_button.grid(row=0, column=2)
        self.connect_button = ttk.Button(panel, text='连接', command=self.toggle_connection)
        self.connect_button.grid(row=1, column=1, sticky='ew', padx=8, pady=6)
        ttk.Label(panel, text='旋转角度').grid(row=2, column=0, sticky='w', pady=5)
        self.angle_entry = ttk.Spinbox(panel, from_=-135, to=135, increment=1,
                                       textvariable=self.angle, width=8)
        self.angle_entry.grid(row=2, column=1, sticky='ew', padx=8)
        ttk.Label(panel, text='°').grid(row=2, column=2, sticky='w')
        self.send_button = ttk.Button(panel, text='发送角度', command=self.send)
        self.send_button.grid(row=3, column=1, sticky='ew', padx=8, pady=6)
        ttk.Label(panel, textvariable=self.status, wraplength=300).grid(
            row=4, column=0, columnspan=3, sticky='w', pady=(8, 0))
        self.refresh()
        self._update_controls()

    def refresh(self):
        devices = [item.device for item in list_ports.comports()]
        self.ports['values'] = devices
        if self.device.get() not in devices:
            self.device.set(devices[0] if len(devices) == 1 else '')

    def _update_controls(self):
        connected = self.link.info is not None
        self.ports.configure(state='disabled' if connected or self.busy else 'readonly')
        self.refresh_button.configure(state='disabled' if connected or self.busy else 'normal')
        self.connect_button.configure(state='disabled' if self.busy else 'normal',
                                      text='断开' if connected else '连接')
        self.send_button.configure(state='normal' if connected and not self.busy else 'disabled')

    def _run(self, operation, done):
        self.busy = True
        self._update_controls()
        self.root.after(20, self._poll_result)

        def worker():
            try:
                operation()
                result = None
            except Exception as exc:
                result = str(exc)
            self.results.put((result, done))

        threading.Thread(target=worker, daemon=True).start()

    def _poll_result(self):
        try:
            error, done = self.results.get_nowait()
        except Empty:
            self.root.after(20, self._poll_result)
            return
        self._finish(error, done)

    def _finish(self, error, done):
        self.busy = False
        self.status.set(f'操作失败：{error}' if error else done)
        self._update_controls()

    def toggle_connection(self):
        if self.busy:
            return
        if self.link.info is not None:
            self._run(self.link.disconnect, '已断开')
        elif self.device.get():
            device = self.device.get()
            self._run(lambda: self.link.connect(device), f'已连接 {device}，115200 8N1')
        else:
            self.status.set('请选择 FPGA 串口')

    def send(self):
        if self.busy:
            return
        try:
            text = self.angle.get().strip()
            angle = int(text)
            if str(angle) != text and f'+{angle}' != text:
                raise ValueError()
            target = encode_angle(angle)
        except ValueError:
            self.status.set('请输入 -135 至 +135 的整数角度')
            return
        self._run(lambda: self.link.send(target),
                  f'已发送 {angle:+d}°；PWM {target.pwm} 对应 {target.effective_deg:+.3f}°（无 FPGA 回执）')

    def close(self):
        if not self.busy:
            self.link.disconnect()
            self.root.destroy()


def main():
    root = tk.Tk()
    AngleSender(root)
    root.mainloop()


if __name__ == '__main__':
    main()
