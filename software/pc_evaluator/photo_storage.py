"""Lossless snapshots shared by the shutter and explicit file export."""
import ctypes
from datetime import datetime
import json
import os
from pathlib import Path
import uuid

import cv2


def photo_directory():
    pictures = Path.home() / 'Pictures'
    if os.name == 'nt':
        buffer = ctypes.create_unicode_buffer(32768)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 0x27, None, 0, buffer) == 0:
            pictures = Path(buffer.value)
    return pictures / 'FPGA_Evaluator'


def raw_snapshot(frame, session):
    frame = frame.copy()
    metadata = dict(getattr(session, 'capture_metadata', {}))
    metadata.update(saved_at=datetime.now().isoformat(timespec='milliseconds'),
                    source=str(getattr(session, 'source', '')),
                    input_kind=getattr(session, 'kind', 'unknown'),
                    opencv_version=cv2.__version__,
                    saved_width=frame.shape[1], saved_height=frame.shape[0],
                    frame_processing='PNG without flipping, preview scaling or annotations')
    return frame, metadata


def new_photo_path(folder):
    return Path(folder) / f'IMG_{datetime.now():%Y%m%d_%H%M%S_%f}_{uuid.uuid4().hex[:8]}.png'


def write_snapshot(path, frame, metadata, exclusive=False):
    """Return a sidecar warning only when the PNG has already been saved."""
    path = Path(path)
    ok, encoded = cv2.imencode('.png', frame, [cv2.IMWRITE_PNG_COMPRESSION, 3])
    if not ok:
        raise ValueError('PNG 编码失败')
    with path.open('xb' if exclusive else 'wb') as stream:
        try:
            stream.write(encoded.tobytes())
        except OSError:
            stream.close()
            path.unlink(missing_ok=True)
            raise
    try:
        path.with_suffix('.capture.json').write_text(
            json.dumps(metadata, ensure_ascii=False, indent=2), encoding='utf-8')
    except OSError as exc:
        return f'采集参数保存失败：{exc}'
    return None
