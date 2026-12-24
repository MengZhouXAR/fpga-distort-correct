"""MTF Mapper 0.7.40 CLI adapter. Only measures an explicitly selected single edge."""
import csv
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import zipfile
import cv2
import numpy as np


def default_executable():
    base = Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(__file__).parent
    return base / 'tools' / 'mtf_mapper' / 'bin' / 'mtf_mapper.exe'


def crop_roi(frame, roi):
    x0,y0,x1,y1 = map(int, roi)
    h,w = frame.shape[:2]
    if not (0 <= x0 < x1 <= w and 0 <= y0 < y1 <= h):
        raise ValueError('选区超出原始图像范围，请重新框选')
    if min(x1-x0,y1-y0) < 64:
        raise ValueError('选区宽高至少 64 像素；边缘两侧各保留约 30 像素')
    crop = frame[y0:y1,x0:x1].copy()
    gray = cv2.cvtColor(crop,cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
    if float(np.percentile(gray,95))-float(np.percentile(gray,5)) < 12:
        raise ValueError('选区对比度太低，没有可测量的清晰斜边')
    return crop


def parse_outputs(folder):
    """Explicit -v 1: six MTF columns; five SFR columns + 64 samples at i/64 c/p."""
    def rows(name, count):
        path=Path(folder)/name
        if not path.exists():
            raise ValueError('引擎未输出有效边缘，请重新选择单条斜边')
        values=[]
        for line in path.read_text(encoding='utf-8-sig').splitlines():
            if not line.strip() or line.lstrip().startswith('#'): continue
            row=list(map(float,line.split()))
            if len(row)!=count or not all(math.isfinite(v) for v in row):
                raise ValueError('MTF Mapper 输出格式不匹配或包含无效数值')
            values.append(row)
        return values
    mtf=rows('edge_mtf_values.txt',6)
    sfr=rows('edge_sfr_values.txt',69)
    valid=[]
    for row in sfr:
        # single-roi emits three dummy edges at (0,0), with DC=0; never report them.
        if row[1]<=0 or row[2]<=0 or not .9 <= row[5] <= 1.1: continue
        matches=[m for m in mtf if m[0]==row[0] and abs(m[1]-row[1])<.01 and abs(m[2]-row[2])<.01]
        if len(matches)!=1: raise ValueError('MTF 和 SFR 边缘坐标不匹配')
        if not 2 <= abs(row[3]) <= 43:
            raise ValueError('斜边角度不适合测量，请选约 5° 的斜边，避开水平、垂直或 45°')
        value=matches[0][3]
        if value <= 0: raise ValueError('未找到有效 MTF50 交点')
        curve=row[5:]
        crossing=next((i for i in range(1,33) if curve[i]<=.5<curve[i-1]),None)
        warnings=[]
        if crossing is None or value>.5:
            value=None
            warnings.append('0~0.5 cycles/pixel 内无有效 MTF50 交点；不作超奈奎斯特精度结论')
        if max(curve[:33])>1.05: warnings.append('SFR 超过 1，可能存在锐化或振铃，请结合曲线判断')
        valid.append(dict(mtf50_cpp=value,edge_angle_deg=row[3],edge_center_roi=row[1:3],
                          frequencies_cpp=[i/64 for i in range(64)],sfr=curve,warnings=warnings))
    if len(valid)!=1: raise ValueError('需要恰好一条有效斜边；请避开棋盘角点、文字和多条边缘')
    return valid[0]


def run_measurement(executable, frame, roi, encoding, cancel, timeout=60):
    exe=Path(executable).resolve()
    if not exe.is_file(): raise ValueError('未找到 mtf_mapper.exe，请选择 MTF Mapper 的命令行程序')
    if encoding not in ('sRGB','linear'): raise ValueError('未知亮度编码')
    crop=crop_roi(frame,roi)
    start=time.perf_counter()
    with tempfile.TemporaryDirectory(prefix='fpga_sfr_') as folder:
        folder=Path(folder)
        cv2.imencode('.png',crop)[1].tofile(str(folder/'input.png'))
        args=[str(exe),'--single-roi','-q','-v','1']
        if encoding=='linear':args.append('-l')
        args+=['input.png','.']
        with (folder/'engine.log').open('wb') as log:
            if cancel.is_set():raise RuntimeError('测量已取消')
            process=subprocess.Popen(args,cwd=folder,stdout=log,stderr=subprocess.STDOUT,
                                     creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            try:
                while process.poll() is None:
                    if cancel.wait(.05):raise RuntimeError('测量已取消')
                    if time.perf_counter()-start>timeout:raise TimeoutError('MTF Mapper 超过 60 秒，已终止本次任务')
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
        if cancel.is_set():raise RuntimeError('测量已取消')
        if process.returncode:raise RuntimeError(f'MTF Mapper 分析失败（退出码 {process.returncode}），请检查选区和程序版本')
        result=parse_outputs(folder)
        result.update(engine='MTF Mapper',output_format=1,encoding=encoding,roi=list(map(int,roi)),
                      image_width=int(frame.shape[1]),image_height=int(frame.shape[0]),
                      analysis_ms=(time.perf_counter()-start)*1000,command=args,
                      scope='single_edge_snapshot',units='cycles/pixel')
        gray=cv2.cvtColor(crop,cv2.COLOR_BGR2GRAY) if crop.ndim==3 else crop
        if np.mean((gray<=1)|(gray>=254))>.01:
            result['warnings'].append('选区存在接近黑白截断的像素，建议检查曝光和测试卡对比度')
        raw={p.name:p.read_bytes() for p in folder.iterdir() if p.is_file()}
    return result,raw


def export_measurement(path, result, raw, frame):
    """Self-contained ZIP keeps original frame, ROI, engine outputs and numeric curve."""
    import io
    table=io.StringIO(newline='')
    writer=csv.writer(table)
    writer.writerow(['frequency_cycles_per_pixel','relative_sfr'])
    writer.writerows(zip(result['frequencies_cpp'],result['sfr']))
    with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as z:
        z.writestr('measurement.json',json.dumps(result,ensure_ascii=False,indent=2))
        z.writestr('sfr.csv',table.getvalue().encode('utf-8-sig'))
        z.writestr('frame.png',cv2.imencode('.png',frame)[1].tobytes())
        for name,data in raw.items():z.writestr('engine/'+Path(name).name,data)
