import json
import math
from pathlib import Path
import tempfile
import threading
import time
import tkinter as tk
import unittest
import zipfile
from types import SimpleNamespace
import numpy as np
from sfr_engine import default_executable,crop_roi,parse_outputs,run_measurement,export_measurement


def synthetic_edge(sigma=1.5):
    y,x=np.mgrid[:256,:256]
    d=(x-128+.0875*(y-128))/math.sqrt(1+.0875**2)
    gray=np.round(128+75*np.vectorize(math.erf)(d/(math.sqrt(2)*sigma))).astype('uint8')
    return np.repeat(gray[:,:,None],3,axis=2)


class SfrTests(unittest.TestCase):
    def test_invalid_roi_and_flat_input(self):
        for roi in [(-1,0,128,128),(0,0,999,999),(10,10,20,20)]:
            with self.assertRaises(ValueError):crop_roi(synthetic_edge(),roi)
        with self.assertRaises(ValueError):crop_roi(np.zeros((128,128,3),np.uint8),(0,0,128,128))

    def test_missing_or_malformed_outputs(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):parse_outputs(d)
            Path(d,'edge_mtf_values.txt').write_text('0 10 nan 0.2 0 0')
            with self.assertRaises(ValueError):parse_outputs(d)

    @unittest.skipUnless(default_executable().exists(),'MTF Mapper unavailable')
    def test_real_engine_gaussian_and_export(self):
        values=[]
        for sigma in (1.5,2.5):
            frame=synthetic_edge(sigma)
            result,raw=run_measurement(default_executable(),frame,(0,0,256,256),'linear',threading.Event())
            expected=math.sqrt(2*math.log(2))/(2*math.pi*sigma)
            self.assertAlmostEqual(result['mtf50_cpp'],expected,delta=expected*.05)
            self.assertEqual(len(result['sfr']),64)
            self.assertEqual(result['frequencies_cpp'][32],.5)
            values.append(result['mtf50_cpp'])
        self.assertGreater(values[0],values[1])
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)/'结果.zip'
            export_measurement(out,result,raw,frame)
            with zipfile.ZipFile(out) as z:
                self.assertIsNone(z.testzip())
                self.assertEqual(json.loads(z.read('measurement.json'))['encoding'],'linear')
                self.assertIn('engine/input.png',z.namelist())
        cancel=threading.Event();cancel.set()
        with self.assertRaises(RuntimeError):run_measurement(default_executable(),frame,(0,0,256,256),'linear',cancel)

    @unittest.skipUnless(default_executable().exists(),'MTF Mapper unavailable')
    def test_ui_snapshot_and_background_measurement(self):
        from sfr_panel import SfrPanel
        root=tk.Tk();root.withdraw()
        app=SimpleNamespace(root=root,raw_frame=synthetic_edge(),live_unavailable=lambda:False,
                            session=SimpleNamespace(source='synthetic'))
        p=SfrPanel(app)
        try:
            p.show();p.window.winfo_toplevel().attributes('-alpha',0);root.update()
            p.snapshot();p.roi=(0,0,256,256);p.encoding.set('linear')
            original=p.frame.copy();app.raw_frame[:]=0
            self.assertTrue(np.array_equal(p.frame,original))
            p.measure()
            deadline=time.monotonic()+15
            while p.busy and time.monotonic()<deadline:root.update();time.sleep(.02)
            self.assertFalse(p.busy)
            self.assertIsNotNone(p.result,p.status.get())
            self.assertAlmostEqual(p.result['mtf50_cpp'],.125,delta=.01)
            p.encoding.set('sRGB')
            self.assertIsNone(p.result)
        finally:p.close();root.destroy()


if __name__=='__main__':unittest.main()
