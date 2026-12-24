"""Explicit opt-in coordinated gimbal/FPGA controls; independent pages stay independent."""
import queue
import threading
import tkinter as tk
from tkinter import ttk
from display_dpi import ui_pixels

from linked_control import (make_plan, make_home_plan, execute_plan, motion_duration,
                            FollowStats, FOLLOW_HZ)
from fpga_geometry import MODE_LIMITS, MODE_LABELS

# UI zero represents the delays validated on the user's setup.
SYNC_BASELINES_MS = {'rotation': -200, 'perspective': -240}
INITIAL_HOME_MS = 2000


class LinkedPanel:
    def __init__(self, tabs, arm, fpga):
        self.arm, self.fpga = arm, fpga
        self.frame = ttk.Frame(tabs, padding=10)
        tabs.add(self.frame, text='联动')
        self.closed = threading.Event()
        self.cancel = threading.Event()
        self.events = queue.Queue()
        self.busy = False
        self.worker = None
        self.known = {}
        self.token = None
        self.controls = []
        self.mode = tk.StringVar(value='rotation')
        self.angle = tk.StringVar(value='0')
        self.speed = tk.StringVar(value='20')
        self.sync_offset = tk.StringVar(value='0')
        # Keep each axis's speed and adjustment relative to its calibrated zero.
        self.mode_settings = {
            'rotation': ('20', '0'),
            'perspective': ('20', '0'),
        }
        self.active_mode = 'rotation'
        self.motion_hint = tk.StringVar()
        self.polarity = tk.IntVar(value=1)
        self.smooth = tk.BooleanVar(value=True)
        self.status = tk.StringVar(value='等待串口连接')
        self.preview = tk.StringVar(value='仅点击本页发送按钮才联动。')
        self.range_text = tk.StringVar(value='旋转角度')
        def label(text):
            ttk.Label(self.frame, text=text, wraplength=ui_pixels(self.frame, 270)).pack(anchor='w', pady=(5, 2))
        def track(w):
            self.controls.append(w)
            return w
        row = ttk.Frame(self.frame); row.pack(fill='x')
        for name, mode in [('旋转', 'rotation'), ('倾斜', 'perspective')]:
            track(ttk.Radiobutton(row, text=name, variable=self.mode, value=mode,
                                 command=self.change_mode)).pack(side='left')
        ttk.Label(self.frame, textvariable=self.range_text, wraplength=ui_pixels(self.frame, 270)).pack(anchor='w', pady=(6, 2))
        self.angle_box = track(ttk.Spinbox(self.frame, from_=-135, to=135, increment=1, textvariable=self.angle))
        self.angle_box.pack(fill='x')
        row = ttk.Frame(self.frame); row.pack(fill='x', pady=(5, 2))
        ttk.Label(row, text='转动速度 ').pack(side='left')
        track(ttk.Entry(row, textvariable=self.speed, width=6)).pack(side='left')
        ttk.Label(row, text='°/秒').pack(side='left')
        label('同步微调 (ms)')
        baseline = SYNC_BASELINES_MS[self.active_mode]
        self.offset_box = track(ttk.Spinbox(self.frame, from_=-500-baseline,
                                          to=500-baseline, increment=10,
                                          textvariable=self.sync_offset))
        self.offset_box.pack(fill='x')
        label('FPGA 补偿方向')
        row = ttk.Frame(self.frame); row.pack(fill='x')
        for name, value in [('同号', 1), ('反号', -1)]:
            track(ttk.Radiobutton(row, text=name, variable=self.polarity, value=value)).pack(side='left')
        track(ttk.Checkbutton(self.frame, text='转动中跟随', variable=self.smooth)).pack(anchor='w', pady=5)
        row = ttk.Frame(self.frame); row.pack(fill='x', pady=5)
        track(ttk.Button(row, text='联动发送', command=self.send)).pack(side='left', expand=True, fill='x')
        track(ttk.Button(row, text='双轴回零', command=lambda: self.send(zero=True))).pack(side='left', expand=True, fill='x')
        self.stop_button = ttk.Button(self.frame, text='取消后续发送', command=self.stop, state='disabled')
        self.stop_button.pack(fill='x', pady=3)
        ttk.Label(self.frame, textvariable=self.motion_hint, wraplength=ui_pixels(self.frame, 270)).pack(anchor='w', pady=(5, 2))
        ttk.Label(self.frame, textvariable=self.status, wraplength=ui_pixels(self.frame, 270)).pack(anchor='w')
        for variable in (self.angle, self.speed):
            variable.trace_add('write', self.refresh_motion_hint)
        self.refresh_motion_hint()
        self.timer = self.frame.after(50, self.poll)

    def change_mode(self):
        mode = self.mode.get()
        if mode != self.active_mode:
            self.mode_settings[self.active_mode] = (
                self.speed.get(), self.sync_offset.get())
            speed, offset = self.mode_settings[mode]
            self.speed.set(speed)
            self.sync_offset.set(offset)
            self.active_mode = mode
        limit = MODE_LIMITS[mode]
        baseline = SYNC_BASELINES_MS[mode]
        self.offset_box.configure(from_=-500-baseline, to=500-baseline)
        self.angle.set('0')
        self.angle_box.configure(from_=-limit, to=limit)
        self.range_text.set('旋转角度' if mode == 'rotation' else '倾斜角度')
        self.refresh_motion_hint()
        self.preview.set('模式选择不发送指令；请先将非演示轴归零。')

    def refresh_motion_hint(self, *_):
        self.invalidate_if_changed()
        start = self.known.get(self.mode.get())
        if start is None:
            self.motion_hint.set('请先双轴回零')
            return
        try:
            duration = motion_duration(start, self.angle.get(), self.speed.get())
            self.motion_hint.set(f'预计运动 {duration / 1000:g} 秒')
        except (ValueError, OverflowError) as exc:
            self.motion_hint.set(str(exc))

    def revision(self):
        return self.arm.revision, self.fpga.revision

    def invalidate_if_changed(self):
        if self.token != self.revision():
            self.known.clear()
            self.token = None

    def ready(self):
        if self.busy or self.arm.busy or self.fpga.busy:
            raise ValueError('有串口任务正在执行，请等待结束')
        if self.closed.is_set() or self.arm.closed.is_set() or self.fpga.closed.is_set():
            raise ValueError('控制界面已关闭')
        if self.arm.port is None or not self.arm.port.is_open or self.fpga.link.info is None:
            raise ValueError('请先分别连接云台和FPGA串口')
        if self.fpga.link.port is None or not self.fpga.link.port.is_open:
            raise ValueError('FPGA串口已断开')
    def set_reserved(self, reserved):
        self.arm.busy = self.fpga.busy = reserved
        for button in self.arm.controls:
            button.configure(state='disabled' if reserved else 'normal')
        self.fpga.update_controls()
        for widget in self.controls:
            widget.configure(state='disabled' if reserved else 'normal')
        self.stop_button.configure(state='normal' if reserved else 'disabled')

    def send(self, zero=False):
        try:
            self.ready()
            self.invalidate_if_changed()
            mode = self.mode.get()
            other = 'perspective' if mode == 'rotation' else 'rotation'
            if not zero and self.known.get(other, 0) != 0:
                raise ValueError('请先双轴回零，再切换演示另一模式')
            angle = '0' if zero else self.angle.get()
            if zero:
                # Unknown origins cannot supply an angular travel estimate.
                duration = (max(motion_duration(start, 0, self.speed.get())
                                for start in self.known.values())
                            if len(self.known) == 2 else INITIAL_HOME_MS)
                plan = make_home_plan(mode, duration, self.polarity.get())
            else:
                if mode not in self.known:
                    raise ValueError('请先点击“双轴回零”，重新建立联动起点')
                duration = motion_duration(self.known[mode], angle, self.speed.get())
                offset = SYNC_BASELINES_MS[mode] + int(self.sync_offset.get())
                plan = make_plan(mode, angle, duration, self.polarity.get(),
                                 self.known[mode], self.smooth.get(), offset)
            if zero:
                self.angle.set('0')
            self.busy = True
            self.arm.revision += 1
            self.fpga.revision += 1
            self.set_reserved(True)
            self.cancel.clear()
            note = '\nS1超出实测范围，PWM为估算。' if mode == 'rotation' and not -90.3 <= plan.angle <= 89.8 else ''
            arm_preview = (f'\n云台回零：S0 后 S1，每轴{plan.duration_ms}ms，等待完成后再发下一轴'
                           if zero else f'\n云台单次目标 {plan.arm_text}')
            if zero:
                arm_preview += f'（总计约{2 * plan.duration_ms + 200}ms）'
            self.preview.set(f'{MODE_LABELS[mode]}目标 {plan.angle:+g}°，FPGA {plan.fpga_target.map_deg:+g}°\n'
                             + (f'跟随目标{FOLLOW_HZ}次/秒，微调{self.sync_offset.get()}ms，实际偏移{plan.sync_offset_ms:+d}ms' if plan.smooth else '直接发送目标')
                             + f'\n运动{plan.duration_ms}ms' + arm_preview + note)
            self.status.set('正在发送；两串口依次写入，不是硬件同步。')
            def work():
                try:
                    stats = FollowStats()
                    complete = execute_plan(self.arm.port, self.fpga.link, plan, self.cancel,
                                            lambda text: self.events.put(('progress', text)), stats=stats)
                    self.events.put(('done', (complete, mode, plan.angle, zero, stats.summary() if plan.smooth else '')))
                except Exception as exc:
                    self.events.put(('error', str(exc)))
            self.worker = threading.Thread(target=work, daemon=True)
            self.worker.start()
        except (ValueError, OverflowError) as exc:
            self.status.set(str(exc))

    def stop(self):
        self.cancel.set()
        self.status.set('已取消后续发送；云台仍执行最后收到的指令。起点作废，请观察停稳后回零。')

    def poll(self):
        while True:
            try:
                kind, data = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == 'progress':
                self.status.set(data)
                continue
            self.busy = False
            self.set_reserved(False)
            if kind == 'done' and data[0]:
                _, mode, angle, zero, summary = data
                if zero:
                    self.known = {'rotation': 0.0, 'perspective': 0.0}
                else:
                    self.known[mode] = angle
                self.token = self.revision()
                self.status.set('联动完成（按时间估计）。' + ('\n' + summary if summary else ''))
            else:
                self.known.clear()
                self.token = None
                self.status.set('失败：' + data + '；未自动重试，请检查两端状态。' if kind == 'error'
                                else '已取消；起点未知，下次请双轴回零，重新建立起点。')
            self.refresh_motion_hint()
        self.timer = self.frame.after(50, self.poll)

    def close(self):
        self.closed.set()
        self.cancel.set()
        self.frame.after_cancel(self.timer)
        if self.worker:
            self.worker.join(1.2)
