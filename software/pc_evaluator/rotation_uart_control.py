"""Staged FPGA rotation sender. No gimbal commands are sent by this module."""
import argparse
from dataclasses import dataclass
import math
import struct


@dataclass(frozen=True)
class RotationCommand:
    pwm: int
    effective_deg: float
    map_deg: float
    cos_q15: int
    sin_q15: int
    packet: bytes


def _signs(direction, polarity):
    if type(direction) is not int or direction not in (-1, 1):
        raise ValueError("direction must be +1 or -1")
    if type(polarity) is not int or polarity not in (-1, 1):
        raise ValueError("polarity must be +1 or -1")


def encode_pwm(pwm, direction=1, polarity=1):
    """Use the exact PWM integer sent to the gimbal, not a rounded angle."""
    _signs(direction, polarity)
    if type(pwm) is not int or not 500 <= pwm <= 2500:
        raise ValueError("PWM must be an integer in [500, 2500] for +/-135 degrees")
    effective = direction * (pwm - 1500) * 135 / 1000
    mapped = polarity * effective
    radians = math.radians(mapped)
    c = max(-32768, min(32767, round(math.cos(radians) * 32768)))
    s = max(-32768, min(32767, round(math.sin(radians) * 32768)))
    body = b"\xA5\x5A\x01" + struct.pack("<hh", c, s)
    packet = body + bytes([(-sum(body)) & 255])
    return RotationCommand(pwm, effective, mapped, c, s, packet)


def encode_angle(angle, direction=1, polarity=1):
    """Keep integer UI input, using the evaluator's Python round convention."""
    _signs(direction, polarity)
    if type(angle) is not int or not -135 <= angle <= 135:
        raise ValueError("requested angle must be an integer in [-135, 135]")
    pwm = round(1500 + direction * angle * 1000 / 135)
    return encode_pwm(pwm, direction, polarity)


def write_command(fpga_port, command):
    """Call on an already-open FPGA port; write completion is not an ACK."""
    if fpga_port.write(command.packet) != len(command.packet):
        raise IOError("incomplete FPGA serial write")
    fpga_port.flush()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("angle", type=int, nargs="?")
    parser.add_argument("--pwm", type=int, help="exact integer already sent to the gimbal")
    parser.add_argument("--direction", type=int, choices=(-1, 1), default=1)
    parser.add_argument("--polarity", type=int, choices=(-1, 1), default=1)
    parser.add_argument("--port", help="FPGA COM port; omitted = print HEX without sending")
    args = parser.parse_args()
    if (args.angle is None) == (args.pwm is None):
        parser.error("provide either integer angle or --pwm, but not both")
    try:
        cmd = (encode_pwm(args.pwm, args.direction, args.polarity)
               if args.pwm is not None else
               encode_angle(args.angle, args.direction, args.polarity))
    except ValueError as exc:
        parser.error(str(exc))
    print(f"PWM={cmd.pwm} nominal={cmd.effective_deg:+.3f} deg "
          f"map={cmd.map_deg:+.3f} deg C={cmd.cos_q15} S={cmd.sin_q15}")
    print("HEX:", cmd.packet.hex(" ").upper())
    if args.port:
        try:
            import serial
        except ImportError:
            parser.error("pyserial is required for --port")
        with serial.Serial(port=None, baudrate=115200, timeout=.1, write_timeout=1,
                           xonxoff=False, rtscts=False, dsrdtr=False) as port:
            port.dtr = port.rts = False
            port.port = args.port
            port.open()
            write_command(port, cmd)
        print("8 bytes written to FPGA; no ACK or mechanical feedback")


if __name__ == "__main__":
    main()
