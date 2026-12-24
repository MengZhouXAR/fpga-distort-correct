import tkinter as tk
import unittest
from app import App
from metrics import geometry
import numpy as np


class DashboardTests(unittest.TestCase):
    def test_values_scope_invalidation_and_snapshot(self):
        root=tk.Tk();root.attributes('-alpha',0)
        app=App(root, auto_connect=False);app.display.window.attributes('-alpha',0)
        try:
            grid=np.stack(np.meshgrid(np.arange(11),np.arange(8)),axis=-1)*40.
            r=geometry(grid,(11,8))
            r['laplacian_variance']=1234.5
            r.update(detected=True,measurement_scope='partial',detected_cols=11,detected_rows=8)
            app.current=(r,None);app.metrics.set('局部网格（非整板）')
            self.assertEqual(app.dashboard.values['straight'].get(),'0.000 px')
            self.assertEqual(app.dashboard.values['perspective'].get(),'0.00 px')
            self.assertEqual(set(app.dashboard.values),{'straight','rotation','perspective'})
            self.assertIn('局部',app.dashboard.scope.get())
            app.metrics.set('采集已停止')
            self.assertEqual(app.dashboard.values['rotation'].get(),'—')
            app.sfr.show();root.update()
            self.assertIn('MTF50',app.sfr.value.get())
            self.assertIs(app.sfr.canvas.winfo_toplevel(),app.sfr.top)
            app.sfr.invalidate()
            self.assertEqual(app.dashboard.values['rotation'].get(),'—')
            root.state('normal');root.geometry('1120x800');app.workspace.select(app.live_page);root.update()
            self.assertEqual(len(app.dashboard.metric_rows),3)
            self.assertTrue(all(row.winfo_ismapped() for row in app.dashboard.metric_rows))
            self.assertGreater(app.dashboard.metric_rows[0].winfo_width(),app.sidebar.winfo_width())
            self.assertFalse(app.dashboard.text.winfo_ismapped())
            app.workspace.select(app.details_page);root.update()
            self.assertTrue(app.dashboard.text.winfo_ismapped())
            self.assertEqual(app.dashboard.text.get('1.0','end').strip(),'采集已停止')
        finally:app.close()
