"""Actual Tk layout checks; run on an isolated Windows desktop."""
import os
import time
import unittest
import tkinter as tk
import numpy as np
from app import App, fit_16_9


class LayoutTests(unittest.TestCase):
    def test_aspect_fits(self):
        for w,h in [(1280,720),(500,500),(1000,300)]:
            x,y=fit_16_9(w,h)
            self.assertLessEqual(x,w)
            self.assertLessEqual(y,h)
            self.assertLess(abs(x-y*16/9),2)

    def test_messages_do_not_move_video(self):
        root=tk.Tk();root.attributes('-alpha',0)
        app=App(root, auto_connect=False)
        try:
            root.update()
            self.assertEqual(app.device.get(), '1')
            self.assertEqual(app.arm.limit.get(), '0')
            if os.name=='nt':self.assertEqual(root.state(),'zoomed')
            source=app.control_tabs.nametowidget(app.control_tabs.select())
            self.assertGreater(source.winfo_height(),250)
            self.assertGreaterEqual(source.winfo_height(),source.winfo_reqheight())
            self.assertTrue(all(child.winfo_ismapped() for child in source.winfo_children()))
            root.state('normal')
            for size in ['1280x850','1100x760','960x640']:
                root.geometry(size);root.update()
                positions=[]
                for text in ['未识别','分数 99\n误差 0.2\n耗时 30\nCPU 正常','']:
                    app.metrics.set(text)
                    app.status.set('设备断开，请检查连接。'*20 if not text else '连接成功')
                    root.update()
                    positions.append((app.preview.winfo_rootx(),app.preview.winfo_rooty(),app.preview.winfo_width(),app.preview.winfo_height()))
                self.assertEqual(len(set(positions)),1)
                self.assertGreater(app.preview.winfo_width(),450)
                self.assertGreater(app.preview.winfo_height(),240)
                self.assertIs(app.preview.winfo_toplevel(),app.display.window)
                self.assertIsNot(app.display.window,root)
                rows=app.dashboard.metric_rows
                self.assertEqual(len({row.winfo_rootx() for row in rows}),1)
                self.assertEqual([row.winfo_rooty() for row in rows],sorted(row.winfo_rooty() for row in rows))
                for row in rows:
                    self.assertLessEqual(row.winfo_rooty()+row.winfo_height(),root.winfo_rooty()+root.winfo_height())
                    for child in row.winfo_children():
                        self.assertLessEqual(child.winfo_x()+child.winfo_width(),row.winfo_width()+1)
                self.assertGreater(rows[0].winfo_width(),app.sidebar.winfo_width())
                self.assertGreater(rows[0].winfo_height(),50)
        finally:app.close()

    def test_embedded_sfr_and_static_resize(self):
        root=tk.Tk();root.attributes('-alpha',0)
        app=App(root, auto_connect=False)
        try:
            root.update()
            app.raw_frame=np.zeros((720,1280,3),np.uint8)
            self.assertEqual(app.capture_fps.get(),'60')
            self.assertTrue(app.display.shutter.winfo_ismapped())
            self.assertIs(app.display.shutter.winfo_toplevel(),root)
            app.render_preview(app.raw_frame)
            count=len(app.preview_times)
            app.display.set_fullscreen(True);root.update()
            self.assertTrue(app.display.fullscreen)
            if os.name=='nt':self.assertTrue(app.display.window.overrideredirect())
            self.assertFalse(root.attributes('-fullscreen'))
            app.display.set_fullscreen(False);root.state('normal')
            root.geometry('1100x760');root.update();time.sleep(.1);root.update()
            self.assertEqual(len(app.preview_times),count)
            self.assertLessEqual(app.photo.width(),app.preview.winfo_width())
            self.assertLessEqual(app.photo.width(),1280)
            app.sfr.show();root.update()
            self.assertIs(app.sfr.canvas.winfo_toplevel(),app.sfr.top)
            self.assertEqual(app.workspace.select(),str(app.live_page))
            app.sfr.value.set('多位置结果\n'*30);root.update()
            app.sfr.result={'persistent':True}
            before=(app.sfr.canvas.winfo_width(),app.sfr.canvas.winfo_height())
            app.sfr.value.set('短结果');root.update()
            self.assertEqual(before,(app.sfr.canvas.winfo_width(),app.sfr.canvas.winfo_height()))
            app.sfr.hide();root.update()
            self.assertEqual(app.sfr.top.state(),'withdrawn')
            app.sfr.show();root.update()
            self.assertNotEqual(app.sfr.top.state(),'withdrawn')
            self.assertEqual(app.sfr.result,{'persistent':True})
            self.assertEqual(sum(isinstance(w,tk.Toplevel) for w in root.winfo_children()),2)
            app.display.hide();root.update()
            self.assertEqual(app.display.window.state(),'withdrawn')
            self.assertEqual(app.sfr.result,{'persistent':True})
            app.display.show();root.update()
            self.assertNotEqual(app.display.window.state(),'withdrawn')
        finally:app.close()

    def test_fullscreen_fills_output_without_changing_source(self):
        root=tk.Tk();root.attributes('-alpha',0)
        app=App(root,auto_connect=False)
        try:
            root.update()
            frame=np.full((180,320,3),127,np.uint8)
            original=frame.copy()
            app.raw_frame=frame
            app.render_preview(frame)
            root.update()
            self.assertTrue(app.display.fullscreen)
            self.assertEqual((app.photo.width(),app.photo.height()),
                             (app.preview.winfo_width(),app.preview.winfo_height()))
            np.testing.assert_array_equal(app.raw_frame,original)
            count=len(app.preview_times)
            app.display.set_fullscreen(False);root.update()
            time.sleep(.1);root.update()
            self.assertEqual((app.photo.width(),app.photo.height()),(320,180))
            self.assertEqual(len(app.preview_times),count)
        finally:app.close()


if __name__=='__main__':unittest.main()
