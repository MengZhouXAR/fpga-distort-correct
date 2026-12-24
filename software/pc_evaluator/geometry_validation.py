"""Packaged GUI checks; only in-memory serial loopbacks are opened."""
import math
import struct
import time
import serial
from arm_control import command
from fpga_geometry import encode_geometry_angle


def run_gui_checks(app, root):
    panel, arm = app.fpga_rotation, app.arm
    panel.link.port = serial.serial_for_url('loop://', timeout=.2)
    panel.link.info = ('FPGA-loopback', 115200)
    arm.port = serial.serial_for_url('loop://', timeout=.2)
    arm.duration.set('100')

    def finish():
        deadline = time.monotonic() + 5
        while (panel.busy or arm.busy) and time.monotonic() < deadline:
            root.update()
            time.sleep(.005)
        root.update()
        assert not panel.busy and not arm.busy, 'GUI worker timed out'

    assert not hasattr(panel, 'linked')
    assert not hasattr(panel, 'prepare_linked')
    for mode, angles in [('rotation', (-135, -90, -30, 0, 7.5, 30, 90, 135)),
                         ('perspective', (-30, -15, 0, 7.5, 15, 30))]:
        panel.mode.set(mode)
        panel.change_mode()
        assert panel.link.port.in_waiting == 0
        for angle in angles:
            panel.angle.set(str(angle))
            panel.send()
            finish()
            packet = panel.link.port.read(8)
            assert packet == encode_geometry_angle(angle, mode).packet
            assert packet[2] == (3 if mode == 'rotation' else 2)
            assert sum(packet) & 255 == 0
            assert arm.port.in_waiting == 0
        for bad in ('nan', 'inf', 'abc', str(135.1 if mode == 'rotation' else 30.1)):
            panel.angle.set(bad)
            panel.send()
            assert not panel.busy and panel.link.port.in_waiting == 0

    # Preserve independent inputs and directions; merely selecting never transmits.
    panel.mode.set('rotation'); panel.change_mode()
    panel.angle.set('120'); panel.polarity.set(-1)
    panel.mode.set('perspective'); panel.change_mode()
    panel.angle.set('15'); panel.polarity.set(1)
    panel.mode.set('rotation'); panel.change_mode()
    assert panel.angle.get() == '120' and panel.polarity.get() == -1
    panel.mode.set('perspective'); panel.change_mode()
    assert panel.angle.get() == '15' and panel.polarity.get() == 1
    assert panel.link.port.in_waiting == 0
    panel.send(zero=True); finish()
    assert panel.link.port.read(8) == encode_geometry_angle(0, 'perspective').packet
    assert panel.angle.get() == '0'
    panel.mode.set('rotation'); panel.change_mode()
    assert panel.angle.get() == '120'

    # FPGA can transmit while gimbal is waiting for its own motion duration.
    arm.angles[0].set('15'); arm.angles[1].set('-7')
    arm.move((0, 1))
    assert arm.busy
    panel.angle.set('45'); panel.polarity.set(1)
    panel.send()
    assert panel.busy
    finish()
    expected = (command(0, 15, duration=100) + command(1, -7, duration=100)).encode('ascii')
    assert arm.port.read(len(expected)) == expected
    assert panel.link.port.read(8) == encode_geometry_angle(45, 'rotation').packet
    assert panel.link.port.in_waiting == arm.port.in_waiting == 0

    # Literal calibrated S1 packets verify that the packaged GUI uses the new map.
    for angle, expected in [('30', b'#001P1710T0100!'),
                            ('-30', b'#001P1288T0100!'),
                            ('0', b'#001P1500T0100!')]:
        arm.angles[1].set(angle)
        arm.move((1,)); finish()
        assert arm.port.read(len(expected)) == expected
        assert panel.link.port.in_waiting == 0
    arm.angles[1].set('100')
    arm.move((1,)); finish()
    assert '估算' in arm.preview.get()
    assert arm.port.read(15) == b'#001P2182T0100!'
    assert panel.link.port.in_waiting == 0

    # A disconnected FPGA never blocks gimbal motion.
    panel.link.disconnect()
    arm.move((0,)); finish()
    expected = command(0, 15, duration=100).encode('ascii')
    assert arm.port.read(len(expected)) == expected
    for mode, limit in [('rotation', 135), ('perspective', 30)]:
        for angle in range(-limit, limit + 1):
            for polarity in (-1, 1):
                target = encode_geometry_angle(angle, mode, polarity)
                radians = math.radians(angle * polarity)
                c, s = struct.unpack('<hh', target.packet[3:7])
                assert c == max(-32768, min(32767, round(math.cos(radians) * 32768)))
                assert s == max(-32768, min(32767, round(math.sin(radians) * 32768)))
                assert sum(target.packet) & 255 == 0
    return {'serial_loopback_passed': True, 'independent_serials_passed': True,
            'simultaneous_controls_passed': True, 'explicit_mode_opcodes_passed': True,
            'mode_angle_memory_passed': True, 'no_automatic_linkage': True,
            'rotation_range': [-135, 135], 'perspective_range': [-30, 30],
            'fractional_angles_passed': True, 's1_calibration_passed': True,
            's1_calibration_id': 'S1-roll-20261020'}
