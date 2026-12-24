"""PC 棋盘格评估界面：文件、视频、OpenCV 采集设备。"""
import csv
from collections import deque
from datetime import datetime
from pathlib import Path
import queue
import threading
import time
from display_dpi import enable_dpi_awareness
enable_dpi_awareness()
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import cv2
from PIL import Image, ImageTk
from metrics import analyze, read_image, draw_detection
from capture_card import CaptureSettings
from capture_card import open_card, orient_frame, capture_mode, describe_capture_mode
from photo_storage import photo_directory, raw_snapshot, new_photo_path, write_snapshot


def fit_16_9(width, height):
    width, height = max(1, width), max(1, height)
    scale = min(width / 16, height / 9)
    return max(1, int(16*scale)), max(1, int(9*scale))


def latest_put(q, item):
    try:
        q.put_nowait(item)
    except queue.Full:
        try:
            q.get_nowait()
        except queue.Empty:
            pass
        q.put_nowait(item)


class Session:
    """接收和识别分线程；评分慢时覆盖待分析旧帧，不积累无限队列。"""
    def __init__(self, source, kind, pattern, tolerance, capture_settings=None, analysis_hz=5, allow_partial=True):
        self.source, self.kind = source, kind
        self.pattern, self.tolerance = pattern, tolerance
        self.capture_settings = capture_settings or CaptureSettings()
        self.analysis_hz = analysis_hz
        self.allow_partial = allow_partial
        self.last_received = None
        self.live = kind in ('camera', 'capture_card')
        self.capture_info = ''
        self.capture_metadata = {}
        self.stop = threading.Event()
        self.frames, self.results = queue.Queue(1), queue.Queue(1)
        self.previews = queue.Queue(1)
        self.receive_times = deque(maxlen=60)
        self.messages = queue.Queue()
        self.received = self.skipped = 0
        self.started = None
        self.receive_fps = 0.
        self.done = threading.Event()
        self.threads = [threading.Thread(target=self.capture, daemon=True),
                        threading.Thread(target=self.measure, daemon=True)]
        for t in self.threads:
            t.start()

    def capture(self):
        cap = None
        try:
            if self.kind == 'image':
                image = read_image(self.source)
                self.received = 1
                latest_put(self.frames, (1, time.perf_counter(), image))
                latest_put(self.previews, image)
                return
            cap = open_card(self.source, self.capture_settings) if self.live else cv2.VideoCapture(self.source)
            if not cap.isOpened():
                raise ValueError('无法打开输入，请检查设备编号、视频路径或设备占用')
            fps = cap.get(cv2.CAP_PROP_FPS)
            period = 1 / fps if self.kind == 'video' and 0 < fps <= 240 else 0
            due = time.perf_counter()
            while not self.stop.is_set():
                if period and self.stop.wait(max(0, due - time.perf_counter())):
                    break
                ok, frame = cap.read()
                if self.stop.is_set():
                    break
                if not ok:
                    self.messages.put('视频播放结束' if self.kind == 'video' else '采集断开或读取失败')
                    break
                if self.live:
                    frame = orient_frame(frame)
                now = time.perf_counter()
                self.last_received = now
                if self.live and self.received == 0:
                    self.capture_metadata = capture_mode(cap, frame, self.capture_settings)
                    self.capture_info = describe_capture_mode(self.source, self.capture_metadata)
                    self.messages.put(self.capture_info)
                if self.started is None:
                    self.started = now
                self.received += 1
                self.receive_times.append(now)
                self.receive_fps = ((len(self.receive_times) - 1) /
                                    max(now - self.receive_times[0], .001))
                latest_put(self.previews, frame)
                if self.frames.full():
                    self.skipped += 1
                latest_put(self.frames, (self.received, now, frame))
                due += period
        except Exception as exc:
            self.messages.put(str(exc))
        finally:
            if cap is not None:
                cap.release()
            self.done.set()

    def measure(self):
        next_analysis = 0.
        while not self.stop.is_set():
            if self.live and self.stop.wait(max(0., next_analysis - time.perf_counter())):
                return
            try:
                seq, received_at, frame = self.frames.get(timeout=.1)
            except queue.Empty:
                if self.done.is_set():
                    return
                continue
            try:
                next_analysis = time.perf_counter() + (1 / self.analysis_hz if self.analysis_hz else 0)
                result, overlay, corners = analyze(frame, self.pattern, self.tolerance,
                                                   self.allow_partial, return_corners=True)
                result.update(frame_id=seq, source=str(self.source),
                              input_kind=self.kind,
                              capture_backend=self.capture_settings.backend if self.live else '',
                              requested_format=self.capture_settings.pixel_format if self.live else '',
                              requested_width=self.capture_settings.width if self.live else None,
                              requested_height=self.capture_settings.height if self.live else None,
                              requested_fps=self.capture_settings.fps if self.live else None,
                              pc_receive_fps=self.receive_fps if self.kind != 'image' else None,
                              pc_analysis_skipped=self.skipped,
                              received_at_pc=received_at)
                if self.live:
                    result.update(self.capture_metadata)
                latest_put(self.results, (result, overlay, frame, corners))
            except Exception as exc:
                self.messages.put(f'分析失败：{exc}')


class App:
    def __init__(self, root, *, auto_connect=True):
        self.root, self.session = root, None
        self.current = None
        self.raw_frame = None
        self.annotation_frame = self.annotation_corners = None
        self.preview_times = deque(maxlen=60)
        self.log = self.writer = None
        self.pending_input = None
        self.auto_connections = None
        from ui_layout import build_layout
        build_layout(self, root)
        from mouse_control import MouseControl
        self.mouse_control = MouseControl(self, self.display.mouse_parent, native_enabled=auto_connect)
        if auto_connect:
            from auto_connections import AutoConnections
            self.auto_connections = AutoConnections(self)

    def start(self, source, kind, capture_settings=None, automatic=False):
        if self.auto_connections is not None:
            self.auto_connections.capture_enabled = kind in ('camera', 'capture_card')
        if self.session and any(t.is_alive() for t in self.session.threads):
            self.session.stop.set()
            self.pending_input = (source, kind, capture_settings, automatic)
            self.status.set('正在切换输入…')
            return
        self.pending_input = None
        try:
            pattern = (int(self.cols.get()), int(self.rows.get()))
            tolerance = float(self.tolerance.get())
            if min(pattern) < 3 or max(pattern) > 50 or not 0 < tolerance <= 100:
                raise ValueError('内角点数范围 3~50；阈值范围 (0, 100]')
            self.current = None
            self.raw_frame = None
            self.annotation_frame = self.annotation_corners = None
            self.capture_mode_text.set('等待输入：连接后显示实际分辨率和驱动格式。'
                                       if kind in ('camera', 'capture_card') else '文件输入：不适用采集卡驱动参数。')
            self.preview_times.clear()
            self.preview.configure(image='', text='正在打开输入，等待画面…')
            self.metrics.set('正在识别…')
            self.status.set(f'输入：{source}')
            hz = 0 if self.analysis_rate.get() == '不限' else int(self.analysis_rate.get())
            import os
            os.environ['FPGA_GPU_DETECTION'] = '1' if self.gpu_detection.get() else '0'
            self.session = Session(source, kind, pattern, tolerance, capture_settings, hz, self.allow_partial.get())
        except Exception as exc:
            if automatic:
                self.status.set(f'采集参数错误：{exc}')
            else:
                messagebox.showerror('参数错误', str(exc))

    def open_image(self):
        import sys
        folder = Path(getattr(sys, '_MEIPASS', Path(__file__).parent)) / 'examples' if getattr(sys,'frozen',False) else Path(__file__).parent/'package_assets'/'examples'
        path = filedialog.askopenfilename(initialdir=str(folder),
                                          filetypes=[('图像', '*.jpg *.jpeg *.png *.bmp')])
        if path:
            self.start(path, 'image')

    def open_video(self):
        path = filedialog.askopenfilename(filetypes=[('视频', '*.mp4 *.avi *.mkv *.mov'), ('全部文件', '*.*')])
        if path:
            self.start(path, 'video')

    def open_camera(self, *, automatic=False):
        try:
            device = int(self.device.get())
            if device < 0:
                raise ValueError()
            width, height = map(int, self.resolution.get().split('x'))
            settings = CaptureSettings(self.backend.get(), width, height,
                                       int(self.capture_fps.get()))
            self.start(device, 'capture_card', settings, automatic=automatic)
        except ValueError:
            if automatic:
                self.status.set('请检查设备编号和采集参数')
            else:
                messagebox.showerror('参数错误', '请检查设备编号和采集参数')

    def stop(self):
        self.pending_input = None
        if self.auto_connections is not None:
            self.auto_connections.capture_enabled = False
        if self.session:
            self.session.stop.set()
        self.status.set('已请求停止；当前结果为最后一次测量。')

    def live_unavailable(self):
        s = self.session
        if not s or not s.live:
            return False
        return (s.stop.is_set() or s.done.is_set() or
                (s.last_received is not None and time.perf_counter() - s.last_received > 3))

    def poll(self):
        if self.session:
            if self.session.capture_info:
                self.capture_mode_text.set(self.session.capture_info)
            try:
                frame = self.session.previews.get_nowait()
                if not self.session.stop.is_set() and not self.live_unavailable():
                    self.raw_frame = frame
                    if not self.show_annotations.get():
                        self.render_preview(frame)
            except queue.Empty:
                pass
            try:
                result, overlay, frame, corners = self.session.results.get_nowait()
                result['pc_age_ms_at_display'] = (time.perf_counter() - result['received_at_pc']) * 1000
                if self.session.stop.is_set() or self.live_unavailable():
                    raise queue.Empty
                self.current = (result, overlay)
                self.annotation_frame, self.annotation_corners = frame, corners
                if self.show_annotations.get():
                    self.refresh_annotations()
                if result['detected']:
                    local = result['measurement_scope'] == 'partial'
                    score = result['local_geometry_score'] if local else result['geometry_score']
                    scope = '局部网格（非整板）' if local else '完整棋盘格'
                    text = (f"{scope} · {result['detected_cols']}×{result['detected_rows']} 内角点 · 参考分 {score:.1f}/100\n"
                            f"直线 RMS {result['straightness_rms_px']:.3f} px    "
                            f"P95 {result['straightness_p95_px']:.3f} px    "
                            f"归一化误差 {result['straightness_pct']:.3f}%\n"
                            f"单应残差 {result['homography_rms_px']:.3f} px    "
                            f"清晰度辅助值 {result['laplacian_variance']:.1f}    "
                            f"角点覆盖 {result['board_coverage_pct']:.1f}%")
                    from pose_metrics import display_pose
                    text += display_pose(result)
                else:
                    text = '当前没有可测网格：N/A。局部测量需至少 4×4 清晰、连续内角点。'
                fps = result['pc_receive_fps']
                fps_text = '静态照片' if fps is None else f'PC 接收 {fps:.1f} fps'
                text += (f"\n{result['width']}×{result['height']}    {fps_text}    "
                         f"本帧分析 {result['analysis_ms']:.0f} ms    "
                         f"PC 帧龄 {result['pc_age_ms_at_display']:.0f} ms    "
                         f"跳过分析 {result['pc_analysis_skipped']} 帧")
                text += f"\n计算后端：{result['compute_backend']}"
                text += f" · 检测：{result.get('detector_backend', 'CPU SB')}"
                if result['gpu_error']:
                    text += f"（GPU 失败，已回退 CPU：{result['gpu_error'][:100]}）"
                self.metrics.set(text)
                if self.writer:
                    try:
                        self.writer.writerow(self.csv_record(result))
                        self.log.flush()
                    except OSError as exc:
                        try:
                            self.log.close()
                        except OSError:
                            pass
                        self.log = self.writer = None
                        self.status.set(f'记录失败，已停止写入：{exc}')
            except queue.Empty:
                pass
            while not self.session.messages.empty():
                message = self.session.messages.get_nowait()
                if message == self.session.capture_info:
                    warning = self.session.capture_metadata.get('capture_mode_warning')
                    message = f'采集参数提示：{warning}' if warning else '采集已连接'
                self.status.set(message)
            if self.live_unavailable():
                self.current = None
                self.raw_frame = None
                self.annotation_frame = self.annotation_corners = None
                self.preview.configure(image='', text='视频输入已停止或断开')
                self.metrics.set('采集已停止、断开或超过 3 秒未收到新帧；实时评分 N/A。')
                self.telemetry.set('没有有效实时输入')
            elif self.session.live:
                times = self.preview_times
                now = time.perf_counter()
                display_fps = ((len(times)-1) / max(times[-1]-times[0], .001)
                               if len(times) > 1 and now-times[-1] < 1 else 0.)
                mode = self.session.capture_metadata
                size = (f"{mode['actual_width']}×{mode['actual_height']} · "
                        f"{mode.get('driver_format') or '格式未知'} · "
                        if mode.get('actual_width') else '')
                self.telemetry.set(f'{size}接收 {self.session.receive_fps:.1f} fps · '
                                   f'预览 {display_fps:.1f} fps')
        if self.pending_input is not None and not any(t.is_alive() for t in self.session.threads):
            self.start(*self.pending_input)
        self.poll_job = self.root.after(15, self.poll)

    def refresh_annotations(self, *_):
        if self.live_unavailable():
            return
        marked = self.show_annotations.get()
        if marked and self.annotation_frame is not None and self.current is not None:
            result = self.current[0]
            frame = draw_detection(self.annotation_frame, self.annotation_corners,
                                   (result['detected_cols'], result['detected_rows']),
                                   True)
        else:
            frame = self.raw_frame
        if frame is not None:
            self.render_preview(frame)

    def render_preview(self, frame):
        # 预览尺寸仅由固定容器决定，图像不得参与父容器的尺寸请求。
        self.display_frame = frame
        self.photo = self.make_preview_photo(frame)
        self.preview.configure(image=self.photo, text='')
        self.preview_times.append(time.perf_counter())

    def make_preview_photo(self, frame):
        pic = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
        bounds = (max(1, self.preview.winfo_width()), max(1, self.preview.winfo_height()))
        if self.display.fullscreen:
            # Fullscreen output fills the available area while preserving the
            # source aspect ratio. Capture, measurements and saved PNG stay raw.
            scale = min(bounds[0] / pic.width, bounds[1] / pic.height)
            size = (max(1, round(pic.width * scale)), max(1, round(pic.height * scale)))
            if size != pic.size:
                pic = pic.resize(size, Image.Resampling.LANCZOS)
        else:
            pic.thumbnail(bounds, Image.Resampling.LANCZOS)
        return ImageTk.PhotoImage(pic)

    def resize_viewport(self, event):
        # 16:9 画幅只响应容器尺寸变化，不响应指标文本或帧内容变化。
        width, height = fit_16_9(event.width, event.height)
        self.preview.place(x=(event.width-width)//2, y=(event.height-height)//2,
                           width=width, height=height)
        # Redraw still photos after resize/fullscreen, without changing FPS statistics.
        if getattr(self, 'display_frame', None) is not None and self.preview.cget('image'):
            if getattr(self, 'display_resize_job', None):
                self.root.after_cancel(self.display_resize_job)
            self.display_resize_job = self.root.after(60, self.redraw_display)

    def redraw_display(self):
        self.display_resize_job = None
        if not self.preview.cget('image'):
            return
        self.photo = self.make_preview_photo(self.display_frame)
        self.preview.configure(image=self.photo)

    def save_raw(self):
        if self.raw_frame is None or self.live_unavailable():
            messagebox.showinfo('暂无原始帧', '请先连接采集卡并等待画面')
            return
        frame, metadata = raw_snapshot(self.raw_frame, self.session)
        path = filedialog.asksaveasfilename(defaultextension='.png', filetypes=[('原始 PNG', '*.png')])
        if path:
            try:
                warning = write_snapshot(path, frame, metadata)
            except Exception as exc:
                messagebox.showerror('保存失败', str(exc))
                return
            self.status.set(f'原始 PNG 已保存；{warning}' if warning else f'已保存：{path}')

    def take_photo(self):
        if self.raw_frame is None or self.live_unavailable():
            self.status.set('暂无可拍摄画面，请先连接采集卡或打开文件')
            return
        frame, metadata = raw_snapshot(self.raw_frame, self.session)
        try:
            folder = photo_directory()
            folder.mkdir(parents=True, exist_ok=True)
            path = new_photo_path(folder)
            warning = write_snapshot(path, frame, metadata, exclusive=True)
        except Exception as exc:
            self.status.set(f'拍照保存失败：{exc}')
            return
        self.last_photo = path
        self.status.set(f'照片已保存；{warning}' if warning else f'已拍照：{path.name} · 点击“相册”查看')
        return path

    def open_album(self):
        import os
        try:
            folder = photo_directory()
            folder.mkdir(parents=True, exist_ok=True)
            os.startfile(str(folder))
        except OSError as exc:
            self.status.set(f'无法打开相册：{exc}')

    @staticmethod
    def csv_record(result):
        return {'timestamp': datetime.now().isoformat(timespec='milliseconds'), **result}

    def export(self):
        if self.current is None:
            messagebox.showinfo('暂无结果', '请先打开图像并等待识别完成')
            return
        path = filedialog.asksaveasfilename(defaultextension='.csv', filetypes=[('CSV', '*.csv')])
        if not path:
            return
        try:
            record = self.csv_record(self.current[0])
            with open(path, 'w', newline='', encoding='utf-8-sig') as f:
                writer = csv.DictWriter(f, fieldnames=record)
                writer.writeheader()
                writer.writerow(record)
            cv2.imencode('.png', self.current[1])[1].tofile(str(Path(path).with_suffix('.png')))
            self.status.set(f'已导出 CSV 与角点标注图：{path}')
        except Exception as exc:
            messagebox.showerror('导出失败', str(exc))

    def toggle_log(self):
        if self.log:
            self.log.close()
            self.log = self.writer = None
            self.status.set('连续记录已结束')
            return
        if self.current is None:
            messagebox.showinfo('暂无结果', '请先打开输入并等待首帧结果')
            return
        path = filedialog.asksaveasfilename(defaultextension='.csv', filetypes=[('CSV', '*.csv')])
        if path:
            try:
                self.log = open(path, 'w', newline='', encoding='utf-8-sig')
                self.writer = csv.DictWriter(self.log, fieldnames=self.csv_record(self.current[0]))
                self.writer.writeheader()
                self.status.set(f'连续记录已开始：{path}')
            except OSError as exc:
                messagebox.showerror('记录失败', str(exc))

    def close(self):
        self.mouse_control.close()
        if getattr(self.display, 'place_job', None) is not None:
            self.root.after_cancel(self.display.place_job)
            self.display.place_job = None
        if self.auto_connections is not None:
            self.auto_connections.close()
        for name in ('poll_job','display_resize_job'):
            job=getattr(self,name,None)
            if job is not None:
                self.root.after_cancel(job)
                setattr(self,name,None)
        self.linked.close()
        self.sfr.close()
        self.stop()
        self.arm.close()
        self.fpga_rotation.close()
        if self.log:
            self.log.close()
        self.root.destroy()


if __name__ == '__main__':
    root = tk.Tk()
    App(root)
    root.mainloop()
