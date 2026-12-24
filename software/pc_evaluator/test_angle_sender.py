import time
import tkinter as tk
import unittest

import serial

from angle_sender_main import AngleSender
from fpga_rotation import FpgaSerialLink
from rotation_uart_control import encode_angle


class AngleSenderTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.link = FpgaSerialLink()
        self.app = AngleSender(self.root, self.link)
        self.link.port = serial.serial_for_url('loop://', timeout=.2)
        self.link.info = ('loop://', 115200)
        self.app._update_controls()

    def tearDown(self):
        self.app.close()

    def wait(self):
        deadline = time.monotonic() + 3
        while self.app.busy and time.monotonic() < deadline:
            self.root.update()
            time.sleep(.01)
        self.root.update()
        self.assertFalse(self.app.busy)

    def test_sends_only_requested_angle_packet(self):
        for angle in (-135, -90, -15, -7, 0, 7, 15, 90, 135):
            self.app.angle.set(str(angle))
            self.app.send()
            self.wait()
            self.assertEqual(self.link.port.read(8), encode_angle(angle).packet)
            self.assertEqual(self.link.port.in_waiting, 0)
        self.assertIn('135.000', self.app.status.get())

    def test_rejects_noninteger_and_out_of_range(self):
        for text in ('15.5', '136', '-136', 'abc'):
            self.app.angle.set(text)
            self.app.send()
            self.assertFalse(self.app.busy)
            self.assertEqual(self.link.port.in_waiting, 0)


if __name__ == '__main__':
    unittest.main()
