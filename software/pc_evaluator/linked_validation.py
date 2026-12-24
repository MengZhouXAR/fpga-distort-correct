"""No hardware: dual loopbacks exercise the exact integrated controls."""
import time
import serial
from arm_control import command
from fpga_geometry import encode_geometry_angle


def run_linked_checks(app, root):
    arm, fpga, linked = app.arm, app.fpga_rotation, app.linked
    if fpga.link.port is not None:
        fpga.link.disconnect()
    fpga.link.port = serial.serial_for_url('loop://', timeout=.2)
    fpga.link.info = ('FPGA-loopback', 115200)
    arm.port.reset_input_buffer()
    assert linked.speed.get() == '20' and linked.sync_offset.get() == '0'
    assert not hasattr(linked, 'duration') and not hasattr(linked, 'auto_time')

    def finish():
        deadline = time.monotonic() + 5
        while (linked.busy or arm.busy or fpga.busy) and time.monotonic() < deadline:
            root.update()
            time.sleep(.005)
        root.update()
        assert not linked.busy and not arm.busy and not fpga.busy, 'linked worker timed out'

    def packets():
        data = fpga.link.port.read(fpga.link.port.in_waiting)
        assert len(data) % 8 == 0
        values = [data[i:i+8] for i in range(0, len(data), 8)]
        assert all(sum(packet) & 255 == 0 for packet in values)
        return values

    # Unknown origin and invalid input must not write either serial.
    linked.angle.set('30')
    linked.send()
    assert not linked.busy
    assert fpga.link.port.in_waiting == arm.port.in_waiting == 0
    linked.send(zero=True)
    finish()
    home = b'#000P1500T2000!#001P1500T2000!'
    assert arm.port.read(len(home)) == home
    assert packets() == [encode_geometry_angle(0).packet]
    assert linked.known == {'rotation': 0.0, 'perspective': 0.0}
    linked.angle.set('nan')
    linked.send()
    assert not linked.busy and arm.port.in_waiting == fpga.link.port.in_waiting == 0

    # One full-duration servo target while FPGA follows the estimated motion.
    linked.angle.set('30')
    linked.speed.set('30')
    linked.send()
    assert linked.busy and arm.busy and fpga.busy
    assert '实际偏移-200ms' in linked.preview.get()
    arm.move((0,))
    fpga.send()
    finish()
    expected = b'#001P1710T1000!'
    arm_data = arm.port.read(arm.port.in_waiting)
    assert arm_data == expected
    rotation_packets = packets()
    assert len(rotation_packets) >= 2
    assert rotation_packets[0] == encode_geometry_angle(0).packet
    assert rotation_packets[-1] == encode_geometry_angle(30).packet
    assert all(packet[2] == 3 for packet in rotation_packets)
    # Always derive duration from angular travel; UI offset is a relative trim.
    linked.speed.set('40'); linked.sync_offset.set('50')
    linked.angle.set('60')
    linked.send()
    assert '实际偏移-150ms' in linked.preview.get()
    finish()
    arm_data = arm.port.read(arm.port.in_waiting)
    final_rotation_command = command(1, 60, duration=750).encode('ascii')
    assert arm_data == final_rotation_command
    assert packets()[-1] == encode_geometry_angle(60).packet
    assert linked.known['rotation'] == 60

    # Prevent leaving the other mechanical axis tilted in single-mode FPGA.
    linked.mode.set('perspective'); linked.change_mode()
    assert linked.speed.get() == '20'
    assert linked.sync_offset.get() == '0'
    linked.speed.set('6'); linked.sync_offset.set('-70')
    linked.mode.set('rotation'); linked.change_mode()
    assert linked.speed.get() == '40'
    assert linked.sync_offset.get() == '50'
    linked.mode.set('perspective'); linked.change_mode()
    assert linked.speed.get() == '6'
    assert linked.sync_offset.get() == '-70'
    linked.sync_offset.set('0')
    linked.angle.set('15')
    linked.send()
    assert not linked.busy and arm.port.in_waiting == fpga.link.port.in_waiting == 0
    linked.speed.set('60')
    linked.send(zero=True); finish()
    assert arm.port.read(arm.port.in_waiting) == b'#000P1500T1000!#001P1500T1000!'
    assert packets() == [encode_geometry_angle(0, 'perspective').packet]
    linked.smooth.set(False)
    linked.polarity.set(-1)
    linked.angle.set('15')
    linked.send(); finish()
    assert arm.port.read(arm.port.in_waiting) == command(0, 15, duration=250).encode('ascii')
    assert packets() == [encode_geometry_angle(15, 'perspective', -1).packet]

    # S0 auto-time is based on the full travel, including crossing zero.
    linked.speed.set('30'); linked.smooth.set(True)
    linked.angle.set('-15')
    linked.send()
    assert '实际偏移-240ms' in linked.preview.get()
    finish()
    arm_data = arm.port.read(arm.port.in_waiting)
    assert arm_data == command(0, -15, duration=1000).encode('ascii')
    perspective_packets = packets()
    assert len(perspective_packets) >= 2
    assert perspective_packets[0] == encode_geometry_angle(15, 'perspective', -1).packet
    assert perspective_packets[-1] == encode_geometry_angle(-15, 'perspective', -1).packet
    assert all(packet[2] == 2 for packet in perspective_packets)

    # An independent move invalidates the remembered linked starting position.
    arm.duration.set('100')
    arm.angles[0].set('0')
    arm.move((0,)); finish()
    arm.port.read(arm.port.in_waiting)
    linked.angle.set('10')
    linked.send()
    assert not linked.busy and not linked.known
    assert arm.port.in_waiting == fpga.link.port.in_waiting == 0
    assert linked.stop_button.instate(['disabled'])
    return {'linked_controls_passed': True, 'linked_following_passed': True,
            'linked_dual_axis_home_passed': True, 'linked_interlock_passed': True,
            'linked_origin_invalidation_passed': True,
            'linked_auto_speed_passed': True,
            'linked_per_mode_settings_passed': True,
            'linked_calibrated_zero_passed': True,
            'linked_manual_time_removed_passed': True,
            'linked_perspective_auto_speed_passed': True,
            'linked_following_model': 'one full-duration gimbal target; FPGA open-loop estimate at 200 Hz'}
