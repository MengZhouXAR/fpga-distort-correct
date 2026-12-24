"""核对实验 GPU 候选检测与 CPU 全图检测；包含传输和回退时间。"""
import os
from pathlib import Path
from time import perf_counter
import json
import cv2
import numpy as np
from metrics import analyze, read_image

cv2.setNumThreads(4)
os.environ['FPGA_EVAL_GPU'] = '1'
paths = sorted((Path(__file__).parent.parent/'ph').rglob('*.jpg'))
times = {0:[],1:[]}
counts = {0:0,1:0}
diffs = []
for enabled in [0,1]:
    os.environ['FPGA_GPU_DETECTION'] = str(enabled)
    analyze(read_image(paths[0]))
for i,p in enumerate(paths):
    frame = read_image(p)
    results={}
    for enabled in ([0,1] if i%2 else [1,0]):
        os.environ['FPGA_GPU_DETECTION'] = str(enabled)
        start=perf_counter()
        r,_=analyze(frame)
        times[enabled].append((perf_counter()-start)*1000)
        counts[enabled]+=int(r['detected'])
        if r['detector_error'] or r['gpu_error']:
            raise RuntimeError(r['detector_error'] or r['gpu_error'])
        results[enabled]=r
    if results[0]['detected'] != results[1]['detected']:
        raise AssertionError(f'Detection mismatch: {p}')
    if results[0]['detected']:
        diffs.append([abs(results[0][k]-results[1][k]) for k in ['straightness_rms_px','geometry_score']])
print(json.dumps({'photos':len(paths), 'detected':counts,
                  'p50_ms':{k:float(np.median(v)) for k,v in times.items()},
                  'p95_ms':{k:float(np.percentile(v,95)) for k,v in times.items()},
                  'max_rms_px_and_score_difference':np.max(diffs,axis=0).tolist()},indent=2))
