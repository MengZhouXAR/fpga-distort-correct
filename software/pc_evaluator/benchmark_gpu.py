"""独立逐帧检测的 CPU/GPU 同条件测试，含传输及同步，排除预热。"""
import os
import json
from pathlib import Path
from time import perf_counter
import cv2
import numpy as np
from metrics import analyze, read_image
from gpu_metrics import CudaSharpness


def main():
    cv2.setNumThreads(4)
    gpu = CudaSharpness()
    photos = sorted((Path(__file__).parent.parent / 'ph' / '效果').rglob('*.jpg'))
    images = [read_image(p) for p in photos]
    if not images:
        raise ValueError('没有测试照片')
    gray = cv2.cvtColor(images[0], cv2.COLOR_BGR2GRAY)
    mask = np.ones_like(gray)
    gpu.variance(gray, mask)
    timings = {'cpu_sharpness': [], 'gpu_sharpness': [], 'cpu_total': [], 'gpu_total': []}
    errors = []
    for i in range(30):
        for mode in (['cpu', 'gpu'] if i % 2 else ['gpu', 'cpu']):
            start = perf_counter()
            if mode == 'cpu':
                value = float(cv2.Laplacian(gray, cv2.CV_64F)[mask > 0].var())
            else:
                value = gpu.variance(gray, mask)
            timings[mode+'_sharpness'].append((perf_counter()-start)*1000)
    for mode in ['cpu', 'gpu']:
        os.environ['FPGA_EVAL_GPU'] = '1' if mode == 'gpu' else '0'
        analyze(images[0])
    for im in images * 3:
        values = {}
        for mode in ['cpu', 'gpu']:
            os.environ['FPGA_EVAL_GPU'] = '1' if mode == 'gpu' else '0'
            start = perf_counter()
            result, _ = analyze(im)
            timings[mode+'_total'].append((perf_counter()-start)*1000)
            if mode == 'gpu' and result['detected'] and 'CUDA' not in result['compute_backend']:
                raise RuntimeError(result['gpu_error'] or 'GPU 未启用')
            values[mode] = result
        for key in ['straightness_rms_px', 'geometry_score', 'laplacian_variance']:
            errors.append(abs(values['cpu'][key]-values['gpu'][key]))
    print(json.dumps({'device': gpu.cp.cuda.runtime.getDeviceProperties(0)['name'].decode(),
                      'photos':len(images), 'max_metric_abs_difference':max(errors),
                      'timings_ms':{k:{'p50':float(np.median(v)), 'p95':float(np.percentile(v,95))}
                                    for k,v in timings.items()}}, indent=2))


if __name__ == '__main__':
    main()
