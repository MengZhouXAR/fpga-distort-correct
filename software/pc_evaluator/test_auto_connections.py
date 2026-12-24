"""Hot-plug checks use simulated ports/camera, never physical device handles."""
import queue
import threading
import time
import tkinter as tk
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from app import App
from auto_connections import AutoConnections
from serial_devices import SerialDevice


class FakePort:
    def __init__(self, port=None, baudrate=115200, **kwargs):
        self.port, self.baudrate = port, baudrate
        self.is_open = False
        self.writes = []

    def open(self):
        self.is_open = True

    def close(self):
        self.is_open = False

    def write(self, data):
        self.writes.append(data)
        return len(data)

    def flush(self):
        pass


class FakeSession:
    def __init__(self, source, kind, pattern, tolerance, settings, *args):
        self.source, self.kind, self.capture_settings = source, kind, settings
        self.live = kind == 'capture_card'
        self.stop, self.done = threading.Event(), threading.Event()
        self.last_received = time.perf_counter()
        self.capture_info, self.capture_metadata = '', {}
        self.previews, self.results, self.messages = queue.Queue(), queue.Queue(), queue.Queue()
        self.receive_fps, self.analysis_hz = 0., 0
        self.threads = [SimpleNamespace(is_alive=lambda: not self.stop.is_set())]


class AutoConnectionTests(unittest.TestCase):
    def test_default_start_hotplug_reconnect_and_manual_stop(self):
        records = [SerialDevice('COM11', 'USB-SERIAL CH340'),
                   SerialDevice('COM14', 'Silicon Labs CP210x')]
        ports = []

        def make_port(*args, **kwargs):
            port = FakePort(*args, **kwargs)
            ports.append(port)
            return port

        root = tk.Tk()
        root.attributes('-alpha', 0)
        errors = []
        root.report_callback_exception = lambda *args: errors.append(args)
        app = None
        try:
            with patch('serial.Serial', side_effect=make_port), \
                    patch('app.Session', side_effect=FakeSession) as sessions, \
                    patch('auto_connections.AutoConnections', side_effect=lambda app:
                          AutoConnections(app, scan_ports=lambda: list(records))):
                app = App(root)  # Production default, with fake device backends.

                def finish(predicate):
                    deadline = time.monotonic() + 4
                    while not predicate() and time.monotonic() < deadline:
                        root.update()
                        time.sleep(.01)
                    root.update()
                    self.assertTrue(predicate())

                finish(lambda: app.arm.port is not None and app.fpga_rotation.link.info is not None
                       and not app.arm.busy and not app.fpga_rotation.busy and app.session is not None)
                controller = app.auto_connections
                # Drive subsequent snapshots deterministically, without background timing races.
                controller.close()
                self.assertEqual(app.session.source, 1)
                self.assertEqual(app.session.capture_settings.fps, 60)
                self.assertEqual(app.arm.port.port, 'COM11')
                self.assertEqual(app.fpga_rotation.link.info[0], 'COM14')
                self.assertTrue(all(not port.dtr and not port.rts and not port.writes for port in ports))
                first_session = app.session
                first_session.stop.set()
                controller.check_capture(time.monotonic()+10)
                self.assertIsNot(app.session, first_session)
                self.assertEqual(sessions.call_count, 2)

                # Deliberate stops remain stopped; an opened file is never replaced by a retry.
                app.stop()
                controller.check_capture(time.monotonic()+20)
                self.assertEqual(sessions.call_count, 2)
                app.start('test.png', 'image')
                controller.check_capture(time.monotonic()+30)
                self.assertEqual(sessions.call_count, 3)
                self.assertEqual(app.session.kind, 'image')

                original_ports = list(ports)
                controller.check_serials([], time.monotonic()+40)
                finish(lambda: not app.arm.busy and not app.fpga_rotation.busy)
                self.assertTrue(all(not port.is_open for port in original_ports))
                records[:] = [SerialDevice('COM21', 'USB-SERIAL CH340'),
                              SerialDevice('COM24', 'Silicon Labs CP210x')]
                controller.check_serials(records, time.monotonic()+45)
                finish(lambda: not app.arm.busy and not app.fpga_rotation.busy)
                self.assertEqual(app.arm.port.port, 'COM21')
                self.assertEqual(app.fpga_rotation.link.info[0], 'COM24')
                self.assertTrue(all(not port.writes for port in ports))

                app.arm.disconnect()
                finish(lambda: not app.arm.busy)
                controller.check_serials(records, time.monotonic()+50)
                self.assertIsNone(app.arm.port)
                controller.check_serials([], time.monotonic()+55)
                finish(lambda: not app.fpga_rotation.busy)
                controller.check_serials(records, time.monotonic()+60)
                finish(lambda: not app.arm.busy and not app.fpga_rotation.busy)
                self.assertEqual(app.arm.port.port, 'COM21')
                self.assertTrue(all(not port.writes for port in ports))
                self.assertFalse(errors, errors)
        finally:
            if app:
                app.close()
                app.arm.worker.join(1)
                app.fpga_rotation.worker.join(1)
                if app.auto_connections.worker:
                    app.auto_connections.worker.join(1)
            else:
                root.destroy()

    def test_failed_open_has_retry_backoff_and_no_command_retry(self):
        def panel():
            return SimpleNamespace(closed=threading.Event(), port=None, busy=False,
                auto_enabled=True, device=Mock(get=lambda: ''), port_box=Mock(),
                status=Mock(), connect=Mock(), disconnect=Mock())
        arm, fpga = panel(), panel()
        fpga.link = SimpleNamespace(port=None)
        app = SimpleNamespace(arm=arm, fpga_rotation=fpga,
                              linked=SimpleNamespace(busy=False))
        controller = AutoConnections(app, start=False)
        records = [SerialDevice('COM1', 'CH340'), SerialDevice('COM2', 'CP210x')]
        controller.check_serials(records, 0.)
        controller.check_serials(records, 1.)
        self.assertEqual(arm.connect.call_count, 1)
        self.assertEqual(fpga.connect.call_count, 1)
        controller.check_serials(records, 3.)
        self.assertEqual(arm.connect.call_count, 2)
        self.assertEqual(fpga.connect.call_count, 2)
        arm.connect.assert_called_with(automatic=True)
        self.assertFalse(hasattr(app, 'move'))


if __name__ == '__main__':
    unittest.main()
