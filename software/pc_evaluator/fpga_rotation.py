"""FPGA serial ownership and linkage to an exact gimbal PWM command."""
import re
import threading
import time

from rotation_uart_control import encode_pwm, write_command


def rotation_from_motion(axis, text, requested_angle, direction=1, polarity=1):
    angle = float(requested_angle)
    if not angle.is_integer() or not -135 <= angle <= 135:
        raise ValueError('联动绕光轴角度必须是 -135~+135 的整数')
    match = re.fullmatch(r'#(\d{3})P(\d{4})T(\d{4})!', text)
    if match is None or int(match[1]) != axis:
        raise ValueError('云台命令通道或格式不匹配')
    return encode_pwm(int(match[2]), direction, polarity)


class FpgaSerialLink:
    def __init__(self):
        self.port = None
        self.info = None
        self.lock = threading.Lock()
        self.last_write = 0.0

    def connect(self, device):
        import serial
        with self.lock:
            self._close()
            port = serial.Serial(port=None, baudrate=115200, timeout=.1, write_timeout=.5,
                                 xonxoff=False, rtscts=False, dsrdtr=False)
            try:
                port.dtr = port.rts = False
                port.port = device
                port.open()
            except Exception:
                port.close()
                raise
            self.port = port
            self.info = (device, 115200)

    def _close(self):
        port, self.port = self.port, None
        self.info = None
        if port is not None:
            port.close()

    def disconnect(self):
        with self.lock:
            self._close()

    def send(self, target, *, streaming=False):
        self.send_packet(target.packet, streaming=streaming)

    def send_packet(self, packet, *, streaming=False):
        """Write a complete raw FPGA command packet on the same owned port."""
        packet = bytes(packet)
        if not packet:
            raise ValueError('FPGA 串口数据包不能为空')
        with self.lock:
            if self.port is None or not self.port.is_open:
                raise ValueError('FPGA 串口尚未连接')
            # Following has its own absolute schedule. Keep only a small
            # guard here, rather than adding another full 20 ms to every update.
            delay = (.002 if streaming else .02) - (time.perf_counter() - self.last_write)
            if delay > 0:
                time.sleep(delay)
            try:
                if streaming:
                    # 8 bytes at 115200 8N1 take 0.695 ms. No per-packet flush:
                    # Windows USB driver draining can otherwise stall the loop.
                    if self.port.write(packet) != len(packet):
                        raise IOError('incomplete FPGA serial write')
                else:
                    if self.port.write(packet) != len(packet):
                        raise IOError('incomplete FPGA serial write')
                    self.port.flush()
                self.last_write = time.perf_counter()
            except Exception:
                self._close()
                raise


def target_status(target):
    return (f'PWM={target.pwm}，对应角度 {target.effective_deg:+.3f}°\n'
            f'画面目标 {target.map_deg:+.3f}°；已发送，无 FPGA 回执')
