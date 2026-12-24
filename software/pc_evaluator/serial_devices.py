"""串口设备枚举、显示和按 USB-UART 芯片类型匹配。"""
from dataclasses import dataclass

from serial.tools import list_ports


@dataclass(frozen=True)
class SerialDevice:
    device: str
    description: str = ''
    manufacturer: str = ''
    vid: object = None
    pid: object = None
    serial_number: str = ''
    location: str = ''


def _text(value):
    return str(value).strip() if value not in (None, '') else ''


def enumerate_ports():
    """返回当前系统串口的稳定快照，避免把 ListPortInfo 交给 Tk 线程。"""
    records = []
    for port in list_ports.comports():
        records.append(SerialDevice(
            device=_text(port.device),
            description=_text(getattr(port, 'description', '')),
            manufacturer=_text(getattr(port, 'manufacturer', '')),
            vid=getattr(port, 'vid', None),
            pid=getattr(port, 'pid', None),
            serial_number=_text(getattr(port, 'serial_number', '')),
            location=_text(getattr(port, 'location', '')),
        ))
    return records


def format_port(record):
    """将设备记录显示为 ``COMx · USB 描述``。"""
    if isinstance(record, str):
        return record
    description = record.description or record.manufacturer
    return f'{record.device} · {description}' if description else record.device


def device_from_display(value):
    """从下拉框文本取出真实端口名，也兼容手动输入的 COM 号。"""
    text = _text(value)
    return text.split(' · ', 1)[0].strip()


def _search_text(record):
    return ' '.join((record.device, record.description, record.manufacturer,
                     _text(record.vid), _text(record.pid))).casefold()


def matching_ports(records, role):
    """按角色返回候选端口，候选顺序保持系统枚举顺序。"""
    if role == 'arm':
        keys = ('ch340', 'usb-serial ch340', 'wch')
        usb_ids = {(0x1A86, 0x7523), (0x1A86, 0x5523)}
    elif role == 'fpga':
        keys = ('cp210x', 'silicon labs', 'usb to uart bridge')
        usb_ids = {(0x10C4, 0xEA60), (0x10C4, 0xEA70), (0x10C4, 0xEA71)}
    else:
        raise ValueError(f'unknown serial role: {role}')
    return [record for record in records
            if (record.vid, record.pid) in usb_ids or any(key in _search_text(record) for key in keys)]


def select_port(records, role):
    """选择角色的第一个匹配设备；没有匹配时返回 None。"""
    candidates = matching_ports(records, role)
    return candidates[0] if candidates else None
