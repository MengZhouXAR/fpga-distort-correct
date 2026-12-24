"""CUDA 清晰度计算。与 cv2.Laplacian(ksize=1, BORDER_REFLECT_101) 对齐。"""
import os
from pathlib import Path
import cv2
import numpy as np

_engine = None
_failure = None


class CudaSharpness:
    def __init__(self):
        # 编译缓存只写入项目环境；不改全局 CUDA 配置。
        os.environ.setdefault('CUPY_CACHE_DIR', str(Path(__file__).parent / '.venv-gpu' / 'cupy-cache'))
        import cupy as cp
        if cp.cuda.runtime.getDeviceCount() < 1:
            raise RuntimeError('未发现 CUDA 设备')
        self.cp = cp
        self.kernel = cp.ElementwiseKernel(
            'raw uint8 gray, int32 w, int32 h', 'int16 lap',
            '''
            int x = i % w, y = i / w;
            int xl = x == 0 ? 1 : x-1;
            int xr = x == w-1 ? w-2 : x+1;
            int yu = y == 0 ? 1 : y-1;
            int yd = y == h-1 ? h-2 : y+1;
            lap = (int)gray[y*w+xl] + (int)gray[y*w+xr]
                + (int)gray[yu*w+x] + (int)gray[yd*w+x] - 4*(int)gray[i];
            ''', 'checkerboard_laplacian_reflect101')

    def variance(self, gray, mask):
        if gray.dtype != np.uint8 or gray.ndim != 2 or min(gray.shape) < 2 or mask.shape != gray.shape:
            raise ValueError('GPU 输入需要至少 2×2 的 uint8 灰度图和同尺寸掩膜')
        cp = self.cp
        image = cp.asarray(np.ascontiguousarray(gray))
        selected = cp.asarray(mask) > 0
        lap = self.kernel(image, np.int32(gray.shape[1]), np.int32(gray.shape[0]), size=gray.size)
        values = lap.reshape(gray.shape)[selected]
        if not values.size:
            raise ValueError('清晰度区域为空')
        # get() 同步并包含上传、计算、回传时间，不用异步提交时间冒充耗时。
        return float(values.astype(cp.float64).var().get())


def sharpness(gray, mask):
    global _engine, _failure
    if os.environ.get('FPGA_EVAL_GPU') == '1' and _failure is None:
        try:
            if _engine is None:
                _engine = CudaSharpness()
            return _engine.variance(gray, mask), 'CUDA 清晰度 / CPU 角点', ''
        except Exception as exc:
            _failure = f'{type(exc).__name__}: {exc}'
    lap = cv2.Laplacian(gray, cv2.CV_64F)
    return float(lap[mask > 0].var()), 'CPU', _failure or ''
