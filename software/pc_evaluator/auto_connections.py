"""Hot-plug connection management. Opening a connection never sends commands."""
import queue
import threading
import time

from serial_devices import enumerate_ports, matching_ports, format_port, device_from_display


class AutoConnections:
    def __init__(self, app, *, start=True, scan_ports=enumerate_ports):
        self.app = app
        self.capture_enabled = True
        self.closed = threading.Event()
        self.snapshots = queue.Queue(maxsize=1)
        self.records = None
        self.next_attempt = {'capture': 0., 'arm': 0., 'fpga': 0.}
        self.job = None
        self.worker = None
        if start:
            self.worker = threading.Thread(target=self.scan, args=(scan_ports,), daemon=True)
            self.worker.start()
            self.job = app.root.after(200, self.tick)

    def scan(self, scan_ports):
        while not self.closed.is_set():
            try:
                snapshot = scan_ports()
            except Exception:
                # An enumeration failure is not evidence that all devices disappeared.
                snapshot = None
            try:
                self.snapshots.get_nowait()
            except queue.Empty:
                pass
            self.snapshots.put_nowait(snapshot)
            self.closed.wait(1.)

    def tick(self):
        self.job = None
        if self.closed.is_set():
            return
        try:
            self.records = self.snapshots.get_nowait()
        except queue.Empty:
            pass
        now = time.monotonic()
        if self.records is not None:
            self.check_serials(self.records, now)
        self.check_capture(now)
        self.job = self.app.root.after(250, self.tick)

    def check_serials(self, records, now):
        available = {record.device.casefold() for record in records}
        for role, panel in [('arm', self.app.arm), ('fpga', self.app.fpga_rotation)]:
            if panel.closed.is_set():
                continue
            panel.port_records = records
            panel.port_box.configure(values=[format_port(record) for record in records])
            port = panel.port if role == 'arm' else panel.link.port
            active = str(port.port) if port is not None and port.is_open else None
            selected = device_from_display(panel.device.get())
            # A deliberate disconnect is respected until this device is unplugged.
            if not panel.auto_enabled and selected and selected.casefold() not in available:
                panel.auto_enabled = True
            if active and active.casefold() not in available:
                if self.app.linked.busy:
                    self.app.linked.cancel.set()
                if not panel.busy:
                    panel.disconnect(automatic=True)
                continue
            if active or panel.busy or not panel.auto_enabled or now < self.next_attempt[role]:
                continue
            other = self.app.fpga_rotation.link.port if role == 'arm' else self.app.arm.port
            occupied = str(other.port).casefold() if other is not None and other.is_open else None
            candidates = [record for record in matching_ports(records, role)
                          if record.device.casefold() != occupied]
            target = next((record for record in candidates
                           if record.device.casefold() == selected.casefold()),
                          candidates[0] if candidates else None)
            if target is None:
                continue
            panel.device.set(format_port(target))
            panel.status.set('正在自动连接…')
            self.next_attempt[role] = now + 3.
            panel.connect(automatic=True)

    def check_capture(self, now):
        if not self.capture_enabled or now < self.next_attempt['capture']:
            return
        session = self.app.session
        if session is not None:
            if not session.live:
                return
            if any(thread.is_alive() for thread in session.threads):
                if self.app.live_unavailable():
                    session.stop.set()
                return
        self.next_attempt['capture'] = now + 3.
        self.app.open_camera(automatic=True)

    def close(self):
        self.closed.set()
        if self.job is not None:
            self.app.root.after_cancel(self.job)
            self.job = None
