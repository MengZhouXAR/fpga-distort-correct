"""No hardware COM port is opened: serial tests use mocks and loop://."""
import math
import struct
import threading
import time
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import Mock, patch

import serial

from arm_control import command, move_in_sequence
from arm_panel import ArmPanel
from fpga_rotation import FpgaSerialLink, rotation_from_motion
from fpga_rotation_panel import FpgaRotationPanel
from rotation_uart_control import encode_angle, encode_pwm
from serial_devices import (SerialDevice, device_from_display, format_port,
                            matching_ports, select_port)


class SerialDeviceTests(unittest.TestCase):
    def setUp(self):
        self.records = [
            SerialDevice('COM11', 'USB-SERIAL CH340', 'wch', 0x1A86, 0x7523),
            SerialDevice('COM14', 'Silicon Labs CP210x USB to UART Bridge',
                         'Silicon Labs', 0x10C4, 0xEA60),
        ]

    def test_role_matching_and_display_parse(self):
        arm = select_port(self.records, 'arm')
        fpga = select_port(self.records, 'fpga')
        self.assertEqual(arm.device, 'COM11')
        self.assertEqual(fpga.device, 'COM14')
        self.assertEqual(device_from_display(format_port(fpga)), 'COM14')
        self.assertEqual(device_from_display('com998'), 'com998')

    def test_multiple_candidates_are_retained(self):
        records = self.records + [SerialDevice('COM15', 'USB-SERIAL CH340')]
        self.assertEqual([r.device for r in matching_ports(records, 'arm')],
                         ['COM11', 'COM15'])

    def test_localized_drivers_match_usb_ids(self):
        records = [SerialDevice('COM7', 'USB 串行设备', vid=0x1A86, pid=0x7523),
                   SerialDevice('COM8', 'USB 串行设备', vid=0x10C4, pid=0xEA60)]
        self.assertEqual(select_port(records, 'arm').device, 'COM7')
        self.assertEqual(select_port(records, 'fpga').device, 'COM8')


class ProtocolTests(unittest.TestCase):
    def test_every_integer_angle_uses_actual_gimbal_pwm(self):
        for angle in range(-135, 136):
            for direction in (-1, 1):
                for polarity in (-1, 1):
                    text = command(1, angle, direction, limit=135)
                    target = rotation_from_motion(1, text, str(angle), direction, polarity)
                    self.assertEqual(target, encode_pwm(int(text.split("P")[1].split("T")[0]), direction, polarity))
                    self.assertEqual(sum(target.packet) & 255, 0)
        target = rotation_from_motion(1, command(1, 7), '7')
        self.assertEqual(target.pwm, 1549)
        self.assertEqual(target.effective_deg, 6.615)
        self.assertEqual(target.packet.hex(), 'a55a01267fbf0e8e')

    def test_all_2001_pwm_values(self):
        for pwm in range(500, 2501):
            for direction in (-1, 1):
                for polarity in (-1, 1):
                    target = encode_pwm(pwm, direction, polarity)
                    self.assertEqual(len(target.packet), 8)
                    self.assertEqual(sum(target.packet) & 255, 0)
                    expected_angle = polarity * direction * (pwm - 1500) * 135 / 1000
                    expected_c = max(-32768, min(32767, round(math.cos(math.radians(expected_angle)) * 32768)))
                    expected_s = max(-32768, min(32767, round(math.sin(math.radians(expected_angle)) * 32768)))
                    self.assertEqual(struct.unpack('<hh', target.packet[3:7]), (expected_c, expected_s))
                    self.assertLess(abs(math.hypot(target.cos_q15, target.sin_q15) - 32768), 1.1)

    def test_link_rejects_invalid_requests(self):
        for text, angle in [(command(1, 135), '136'), (command(1, 1.5), '1.5'),
                            (command(0, 5), '5'), ('broken', '5')]:
            with self.assertRaises(ValueError):
                rotation_from_motion(1, text, angle)

    def test_fpga_loopback_exact_and_partial_write(self):
        link = FpgaSerialLink()
        try:
            link.port = serial.serial_for_url('loop://', timeout=.2)
            link.info = ('loop://', 115200)
            for angle in (-135, -105, -90, -45, -15, -7, 0, 7, 15, 45, 90, 105, 135):
                target = encode_angle(angle)
                link.send(target)
                self.assertEqual(link.port.read(8), target.packet)
        finally:
            link.disconnect()
        port = Mock()
        port.is_open = True
        port.write.return_value = 3
        link.port, link.info = port, ('COM999', 115200)
        with self.assertRaises(IOError):
            link.send(encode_angle(5))
        port.write.assert_called_once()
        self.assertIsNone(link.info)
        self.assertIsNone(link.port)

    def test_connect_never_sends_and_uses_8n1(self):
        link = FpgaSerialLink()
        port = Mock()
        with patch('serial.Serial', return_value=port) as factory:
            link.connect('COM999')
            self.assertEqual(factory.call_args.kwargs['baudrate'], 115200)
            self.assertFalse(factory.call_args.kwargs['rtscts'])
            self.assertFalse(factory.call_args.kwargs['xonxoff'])
            port.open.assert_called_once()
            port.write.assert_not_called()
            self.assertFalse(port.dtr)
            self.assertFalse(port.rts)
        link.disconnect()
        port.close.assert_called_once()

    def test_callback_only_after_successful_gimbal_write(self):
        events = []
        cancel = Mock()
        cancel.is_set.return_value = False
        cancel.wait.return_value = False
        port = Mock()
        port.write.side_effect = lambda data: events.append(('gimbal', data)) or len(data)
        def sent(axis, text):
            if axis == 1:
                events.append(('fpga', rotation_from_motion(axis, text, '7').packet))
        commands = [command(0, 30), command(1, 7)]
        self.assertTrue(move_in_sequence(port, (0,1), commands, 100, cancel,
                                        lambda _: None, on_sent=sent))
        self.assertEqual(events, [('gimbal', commands[0].encode()),
                                  ('gimbal', commands[1].encode()),
                                  ('fpga', encode_pwm(1549).packet)])
        port.write.return_value = 2
        port.write.side_effect = None
        callback = Mock()
        with self.assertRaises(IOError):
            move_in_sequence(port, (1,), [command(1, 7)], 100, cancel,
                             lambda _: None, on_sent=callback)
        callback.assert_not_called()


    def test_fpga_failure_stops_sequence_without_retry(self):
        port = Mock()
        port.write.side_effect = lambda data: len(data)
        cancel = Mock()
        cancel.is_set.return_value = False
        callback = Mock(side_effect=IOError('FPGA write failed'))
        commands = [command(1, 7), command(0, 30)]
        with self.assertRaisesRegex(IOError, 'FPGA write failed'):
            move_in_sequence(port, (1, 0), commands, 100, cancel,
                             lambda _: None, on_sent=callback)
        port.write.assert_called_once_with(commands[0].encode())
        callback.assert_called_once_with(1, commands[0])
        cancel.wait.assert_not_called()


class PanelTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.tabs = ttk.Notebook(self.root)
        self.tabs.pack(fill='both', expand=True)
        self.fpga = FpgaRotationPanel(self.tabs)
        self.arm = ArmPanel(self.tabs)
        self.fpga.arm_device = lambda: self.arm.port.port if self.arm.port else None
        self.arm.fpga_device = lambda: self.fpga.link.info[0] if self.fpga.link.info else None
        self.arm.duration.set('100')

    def tearDown(self):
        self.arm.close()
        self.fpga.close()
        self.arm.worker.join(1)
        self.fpga.worker.join(1)
        self.assertFalse(self.arm.worker.is_alive())
        self.assertFalse(self.fpga.worker.is_alive())
        self.root.destroy()

    def test_independent_controls_and_modes(self):
        from types import SimpleNamespace
        from geometry_validation import run_gui_checks
        result = run_gui_checks(SimpleNamespace(fpga_rotation=self.fpga, arm=self.arm), self.root)
        self.assertTrue(result['independent_serials_passed'])

    def test_same_port_guard_and_layout(self):
        self.arm.port = serial.serial_for_url('loop://', timeout=.2)
        self.fpga.link.port = serial.serial_for_url('loop://', timeout=.2)
        self.fpga.link.info = ('COM998', 115200)
        self.fpga.device.set('loop://')
        self.fpga.connect()
        self.assertFalse(self.fpga.busy)
        self.assertIn('不同 COM', self.fpga.status.get())
        self.arm.device.set('com998')
        self.arm.connect()
        self.assertFalse(self.arm.busy)
        self.assertIn('不同 COM', self.arm.status.get())
        self.root.deiconify()
        self.root.attributes('-alpha', 0)
        self.root.geometry('286x660')
        self.tabs.select(self.fpga.frame)
        self.root.update()
        self.assertLessEqual(self.fpga.frame.winfo_reqheight(), 630)
        for widget, _ in self.fpga.controls:
            self.assertGreaterEqual(widget.winfo_rootx(), self.fpga.frame.winfo_rootx())
            self.assertLessEqual(widget.winfo_rootx() + widget.winfo_width(),
                                 self.fpga.frame.winfo_rootx() + self.fpga.frame.winfo_width())


class GeometryProtocolTests(unittest.TestCase):
    def test_known_vectors(self):
        from fpga_geometry import encode_geometry_angle
        for mode, angle, expected in [
                ('rotation', 0, 'a55a03ff7f000080'),
                ('rotation', 30, 'a55a03da6e004076'),
                ('perspective', 15, 'a55a02a37b21219f'),
                ('perspective', -15, 'a55a02a37bdfde24'),
                ('perspective', 0, 'a55a02ff7f000081')]:
            self.assertEqual(encode_geometry_angle(angle, mode).packet.hex(), expected)

    def test_rejects_invalid_and_out_of_range(self):
        from fpga_geometry import encode_geometry_angle
        for mode, angle in [('rotation', 135.01), ('rotation', -135.01),
                            ('perspective', 30.01), ('perspective', -30.01),
                            ('perspective', 'nan'), ('rotation', float('inf')),
                            ('rotation', True), ('other', 0), ('rotation', None)]:
            with self.assertRaises(ValueError):
                encode_geometry_angle(angle, mode)


if __name__ == '__main__':
    unittest.main()
