"""Full-circle image rotation sender. Omit --port to print the packet only."""
import argparse
import math
import struct


def encode_angle(angle):
    angle = float(angle)
    if not math.isfinite(angle):
        raise ValueError('angle must be finite')
    wrapped = angle % 360.0
    radians = math.radians(wrapped)
    c, s = (max(-32768, min(32767, round(v * 32768)))
            for v in (math.cos(radians), math.sin(radians)))
    # Command 3 explicitly selects rotation, even if yaw was previously selected.
    body = b'\xa5\x5a\x03' + struct.pack('<hh', c, s)
    return wrapped, c, s, body + bytes([(-sum(body)) & 255])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('angle', type=float, help='degrees, including fractions; wraps at 360')
    parser.add_argument('--port', help='FPGA serial port, e.g. COM5')
    args = parser.parse_args()
    try:
        angle, c, s, packet = encode_angle(args.angle)
    except ValueError as exc:
        parser.error(str(exc))
    print(f'Rotation={angle:.6f} degrees C={c} S={s}')
    print(packet.hex(' ').upper())
    if args.port:
        import serial
        with serial.Serial(port=None, baudrate=115200, timeout=.1,
                           write_timeout=1, xonxoff=False, rtscts=False,
                           dsrdtr=False) as port:
            port.dtr = port.rts = False
            port.port = args.port
            port.open()
            if port.write(packet) != len(packet):
                raise IOError('incomplete serial write')
            port.flush()
        print('Packet sent; FPGA does not provide an acknowledgement.')


if __name__ == '__main__':
    main()
