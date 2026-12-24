"""实验：当前帧 CUDA Harris 候选定位 + CPU SB 网格确认，失败回退全图。"""
import os
import cv2
import numpy as np
from gpu_metrics import CudaSharpness

_detector = None
_failure = None


class CudaCandidates:
    def __init__(self):
        self.cp = CudaSharpness().cp
        self.response = self.cp.ElementwiseKernel(
            'raw uint8 g, int32 w, int32 h', 'float32 r',
            '''
            int x=i%w, y=i/w;
            if(x<4 || y<4 || x>=w-4 || y>=h-4){r=0;}
            else {
              float a=0,b=0,c=0;
              for(int dy=-2;dy<=2;dy++) for(int dx=-2;dx<=2;dx++) {
                int p=(y+dy)*w+x+dx;
                float gx=(float)g[p+1]-(float)g[p-1];
                float gy=(float)g[p+w]-(float)g[p-w];
                a+=gx*gx; b+=gy*gy; c+=gx*gy;
              }
              r=a*b-c*c-0.04f*(a+b)*(a+b);
            }
            ''', 'frame_harris_candidates')
        self.nms = self.cp.ElementwiseKernel(
            'raw float32 r, raw float32 threshold, int32 w, int32 h', 'uint8 selected',
            '''
            int x=i%w,y=i/w; selected=0;
            if(x>=4 && y>=4 && x<w-4 && y<h-4 && r[i]>threshold[0]){
              bool peak=true;
              for(int dy=-2;dy<=2;dy++) for(int dx=-2;dx<=2;dx++)
                if(r[(y+dy)*w+x+dx]>r[i]) peak=false;
              selected=peak;
            }
            ''', 'frame_harris_nms')

    def region(self, gray, minimum):
        cp = self.cp
        h, w = gray.shape
        g = cp.asarray(np.ascontiguousarray(gray))
        r = self.response(g, np.int32(w), np.int32(h), size=gray.size)
        maxima = self.nms(r, r.max() * cp.float32(.01), np.int32(w), np.int32(h), size=gray.size)
        indices = cp.asnumpy(cp.flatnonzero(maxima))
        if len(indices) < minimum:
            return None, len(indices)
        ys, xs = np.divmod(indices, w)
        margin = max(24, int(min(w,h)*.05))
        roi = (max(0,int(xs.min())-margin), max(0,int(ys.min())-margin),
               min(w,int(xs.max())+margin+1), min(h,int(ys.max())+margin+1))
        return roi, len(indices)


def detect(gray, pattern):
    global _detector, _failure
    flags = cv2.CALIB_CB_NORMALIZE_IMAGE
    backend, error = 'CPU SB', ''
    if os.environ.get('FPGA_GPU_DETECTION') == '1' and _failure is None:
        try:
            if _detector is None:
                _detector = CudaCandidates()
            roi, count = _detector.region(gray, pattern[0]*pattern[1])
            backend = f'CUDA 候选({count}) + CPU SB'
            if roi:
                x0,y0,x1,y1 = roi
                # 区域几乎等于全图时直接用原图，避免裁切改变检测条件。
                if (x1-x0)*(y1-y0) < gray.size*.85:
                    ok, corners = cv2.findChessboardCornersSB(gray[y0:y1,x0:x1], pattern, flags)
                    if ok:
                        corners += np.array([x0,y0], np.float32)
                        return ok, corners, backend, ''
                    backend += ' / 全图回退'
        except Exception as exc:
            _failure = f'{type(exc).__name__}: {exc}'
    if os.environ.get('FPGA_GPU_DETECTION') == '1' and _failure:
        error = _failure
        backend = 'CPU SB（GPU 检测失败）'
    ok, corners = cv2.findChessboardCornersSB(gray, pattern, flags)
    return ok, corners, backend, error
