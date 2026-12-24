"""CPU 独立发布入口；禁用 GPU，支持附带样例预览及打包自检。"""
import os
import sys
import json
from pathlib import Path

os.environ['FPGA_EVAL_GPU'] = '0'
os.environ['FPGA_GPU_DETECTION'] = '0'
os.environ['FPGA_CPU_ONLY'] = '1'

import cv2
import tkinter as tk
from app import App
from metrics import analyze, read_image


def main():
    from display_dpi import enable_dpi_awareness
    enable_dpi_awareness()
    cv2.setNumThreads(4)
    assets = (Path(sys._MEIPASS) / 'examples' if getattr(sys, 'frozen', False)
              else Path(__file__).parent / 'package_assets' / 'examples')
    example = assets / 'corrected.jpg'
    if '--self-test' in sys.argv:
        out = Path(sys.argv[sys.argv.index('--self-test') + 1])
        frame = read_image(example)
        full, _ = analyze(frame)
        partial, _ = analyze(frame[300:, :1400])
        assert full['measurement_scope'] == 'full'
        assert partial['measurement_scope'] == 'partial'
        assert full['compute_backend'] == 'CPU'
        root = tk.Tk()
        root.attributes('-alpha', 0)
        app = App(root, auto_connect=False)
        root.update()
        app.render_preview(frame)
        root.update()
        assert root.title().endswith('CPU 独立版')
        assert app.preview.winfo_toplevel() is app.display.window
        assert app.display.shutter.winfo_toplevel() is root
        assert len({row.winfo_rootx() for row in app.dashboard.metric_rows}) == 1
        assert len(app.dashboard.metric_rows) == 3
        assert 'sharpness' not in app.dashboard.values
        assert not app.mouse_control.locked.get()
        assert app.mouse_control.backend is None  # Self-tests never control the real cursor.
        source_page=app.control_tabs.nametowidget(app.control_tabs.select())
        assert source_page.winfo_height() >= source_page.winfo_reqheight()
        app.sfr.show()
        root.update()
        assert app.sfr.canvas.winfo_toplevel() is app.sfr.top
        assert app.workspace.select() == str(app.live_page)
        assert sum(isinstance(widget,tk.Toplevel) for widget in root.winfo_children()) == 2
        app.display.show()
        root.update()
        from display_dpi import dpi_info
        display_checks = dpi_info(root)
        output_monitor = next(m for m in app.display.monitors
                              if m.label == app.display.monitor_choice.get())
        assert app.display.fullscreen
        assert (app.display.window.winfo_rootx(), app.display.window.winfo_rooty(),
                app.display.window.winfo_width(), app.display.window.winfo_height()) == (
                    output_monitor.x, output_monitor.y, output_monitor.width, output_monitor.height)
        if sys.platform == 'win32':
            assert app.display.window.overrideredirect()
        display_checks['selected_monitor_fullscreen_passed'] = True
        if sys.platform == 'win32':
            assert display_checks['dpi_awareness'] == 2, display_checks
            assert display_checks['window_dpi'] >= 96, display_checks
        # A source that fits must reach Tk unchanged, even with 150% desktop scaling.
        app.display.set_fullscreen(False)
        root.update()
        import numpy as np
        pixel_frame = np.zeros((120, 240, 3), np.uint8)
        pixel_frame[:, 1::2] = (11, 127, 239)
        app.render_preview(pixel_frame)
        root.update()
        assert (app.photo.width(), app.photo.height()) == (240, 120)
        photo = app.photo._PhotoImage__photo
        assert photo.get(0, 40) == (0, 0, 0)
        assert photo.get(1, 40) == (239, 127, 11)
        display_checks['native_preview_pixels_passed'] = True
        display_checks['dual_window_layout_passed'] = True
        display_checks['vertical_metric_column_passed'] = True
        assert app.capture_fps.get() == '60'
        assert app.device.get() == '1'
        assert app.arm.limit.get() == '0'
        assert app.display.shutter.itemcget('disc', 'fill') == 'white'
        import tempfile
        import app as app_module
        original_directory = app_module.photo_directory
        try:
            with tempfile.TemporaryDirectory() as photo_folder:
                app_module.photo_directory = lambda: Path(photo_folder)
                app.raw_frame = pixel_frame.copy()
                first_photo = app.take_photo()
                second_photo = app.take_photo()
                assert first_photo != second_photo
                saved = cv2.imdecode(np.fromfile(first_photo, dtype=np.uint8), cv2.IMREAD_COLOR)
                assert np.array_equal(saved, pixel_frame)
                assert first_photo.with_suffix('.capture.json').exists()
        finally:
            app_module.photo_directory = original_directory
        display_checks['camera_shutter_autosave_passed'] = True
        # Exercise the actual capture/analysis queues without camera or serial access.
        import time
        app.start(str(example), 'image')
        deadline = time.monotonic() + 15
        while app.current is None and time.monotonic() < deadline:
            root.update()
            time.sleep(.02)
        assert app.current is not None and app.current[0]['detected']
        measured = app.current[0]
        assert measured['perspective_difference_px'] >= 0
        assert app.dashboard.values['perspective'].get().endswith(' px')
        display_checks['perspective_difference_pixels_passed'] = True
        app.show_annotations.set(True)
        assert np.array_equal(app.display_frame, app.current[1])
        assert not np.array_equal(app.display_frame, app.raw_frame)
        app.show_annotations.set(False)
        assert np.array_equal(app.display_frame, app.raw_frame)
        assert app.current[0] is measured
        app.display.hide()
        root.update()
        assert app.display.window.state() == 'withdrawn'
        assert app.current[0] is measured
        app.display.show()
        root.update()
        display_checks['original_annotations_passed'] = True
        display_checks['image_session_and_output_reopen_passed'] = True
        display_checks['default_requested_fps'] = 60
        display_checks['default_capture_device'] = 1
        display_checks['default_gimbal_range'] = 0
        import serial
        import numpy as np
        from capture_card import orient_frame
        from geometry_validation import run_gui_checks
        marker = np.arange(18, dtype=np.uint8).reshape(2, 3, 3)
        assert np.array_equal(orient_frame(marker), marker)
        geometry_checks = run_gui_checks(app, root)
        from linked_validation import run_linked_checks
        geometry_checks.update(run_linked_checks(app, root))
        from sfr_engine import default_executable, run_measurement
        import threading, math
        sfr_checks = {'sfr_engine_available': default_executable().exists()}
        from siemens_engine import analyze_siemens_frame
        y, x = np.mgrid[:520, :720]
        star_frame = np.full((520, 720), 100, np.uint8)
        star_specs = [(170, 160, 100, 28), (550, 360, 110, 32)]
        for cx, cy, radius, cycles in star_specs:
            mask = np.hypot(x - cx, y - cy) < radius
            pattern = np.where(np.sin(cycles * np.arctan2(y - cy, x - cx)) > 0, 225, 30)
            star_frame[mask] = pattern[mask]
        star_frame = cv2.GaussianBlur(star_frame, (0, 0), 1.5)
        star_result = analyze_siemens_frame(star_frame, encoding='linear')
        assert len(star_result['stars']) == 2
        for cx, cy, radius, cycles in star_specs:
            star = min(star_result['stars'], key=lambda s: np.linalg.norm(
                np.asarray(s['overlay_center']) - [cx, cy]))
            assert np.linalg.norm(np.asarray(star['overlay_center']) - [cx, cy]) < 3
            assert star['cycles'] == cycles and star['mtf50_cpp'] is not None
        sfr_checks.update(siemens_auto_detection_passed=True, siemens_detected_count=2)
        if '--sfr-self-test' in sys.argv:
            y, x = np.mgrid[:256, :256]
            distance = (x-128+.0875*(y-128)) / math.sqrt(1+.0875**2)
            gray = np.round(128+75*np.vectorize(math.erf)(distance/(math.sqrt(2)*1.5))).astype('uint8')
            target = np.repeat(gray[:,:,None],3,axis=2)
            result, _ = run_measurement(default_executable(),target,(0,0,256,256),'linear',threading.Event())
            assert abs(result['mtf50_cpp']-.124927)<.0063
            sfr_checks.update(sfr_real_engine_passed=True,mtf50_cpp=result['mtf50_cpp'])
        app.close()
        out.write_text(json.dumps({'passed': True, 'frozen': bool(getattr(sys,'frozen',False)),
                                  'python':sys.version, 'opencv':cv2.__version__,
                                  'cpu_backend':full['compute_backend'],
                                  'full_score':full['geometry_score'],
                                  'partial_scope':partial['measurement_scope'],
                                  'cupy_loaded':'cupy' in sys.modules,
                                  'vertical_flip_passed':True,
                                  **display_checks, **geometry_checks, **sfr_checks},ensure_ascii=False,indent=2),encoding='utf-8')
        return
    root = tk.Tk()
    app = App(root)
    if '--demo' in sys.argv:
        app.show_annotations.set(True)
        root.after(200, lambda: app.start(str(example), 'image'))
    root.mainloop()


if __name__ == '__main__':
    try:
        main()
    except Exception:
        if '--self-test' in sys.argv:
            import traceback
            out = Path(sys.argv[sys.argv.index('--self-test') + 1])
            out.with_suffix('.error.txt').write_text(traceback.format_exc(), encoding='utf-8')
        raise
