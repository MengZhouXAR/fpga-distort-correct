"""Exercise cursor control with a fake backend; never move the real cursor."""
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from display_monitors import Monitor
from mouse_control import MouseControl


class FakeMouse:
    def __init__(self):
        self.calls, self.pending = [], []
        self.foreground = True

    def register(self):
        return True

    def events(self):
        pending, self.pending = self.pending, []
        return pending

    def active(self):
        return self.foreground

    def clip(self, bounds):
        self.calls.append(('clip', bounds))

    def move(self, x, y):
        self.calls.append(('move', (x, y)))

    def close(self):
        self.calls.append(('close', None))


class MouseControlTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.attributes('-alpha', 0)
        self.root.update()
        self.app = SimpleNamespace(root=self.root, status=tk.StringVar())
        self.fake = FakeMouse()
        self.control = MouseControl(self.app, self.root, backend=self.fake)
        self.screen = Monitor('Computer', -1920, -200, 1920, 1080, True)
        self.screen_patch = patch.object(self.control, 'screen', return_value=self.screen)
        self.screen_patch.start()

    def tearDown(self):
        self.control.close()
        self.screen_patch.stop()
        self.root.destroy()

    def test_return_locks_parameter_screen_and_release(self):
        self.assertFalse(self.control.locked.get())
        self.assertEqual(self.fake.calls, [])
        self.control.return_mouse()
        self.assertEqual(self.fake.calls, [('move', (-960, 340)), ('clip', (-1920, -200, 0, 880))])
        self.assertTrue(self.control.locked.get())
        self.control.release()
        self.assertEqual(self.fake.calls[-1], ('clip', None))
        self.assertFalse(self.control.locked.get())

    def test_switch_away_and_minimize_release_then_resume(self):
        self.control.return_mouse()
        self.fake.foreground = False
        self.control.update_clip()
        self.assertIsNone(self.control.applied)
        self.assertTrue(self.control.locked.get())
        self.fake.foreground = True
        self.control.update_clip()
        self.assertIsNotNone(self.control.applied)
        with patch.object(self.root, 'state', return_value='iconic'):
            self.control.update_clip()
        self.assertIsNone(self.control.applied)
        self.control.update_clip()
        self.assertIsNotNone(self.control.applied)

    def test_hotkeys_close_and_monitor_change(self):
        self.root.after_cancel(self.control.job)
        self.control.job = None
        self.fake.pending = ['return']
        self.control.tick()
        self.assertTrue(self.control.locked.get())
        self.screen_patch.stop()
        choices = [Monitor('Output', 1920, 0, 2560, 1440), self.screen]
        with patch('mouse_control.monitors', return_value=choices), \
             patch.object(self.root, 'winfo_rootx', return_value=-1800), \
             patch.object(self.root, 'winfo_rooty', return_value=0), \
             patch.object(self.root, 'winfo_width', return_value=960), \
             patch.object(self.root, 'winfo_height', return_value=640):
            self.assertEqual(self.control.screen(), self.screen)
        self.screen_patch.start()
        with patch.object(self.control, 'screen', return_value=Monitor('Moved', 0, 0, 2560, 1440)):
            self.control.update_clip()
        self.assertEqual(self.control.applied, (0, 0, 2560, 1440))
        self.root.after_cancel(self.control.job)
        self.control.job = None
        self.fake.pending = ['release']
        self.control.tick()
        self.assertFalse(self.control.locked.get())
        self.control.return_mouse()
        self.control.close()
        self.assertEqual(self.fake.calls[-2:], [('clip', None), ('close', None)])
        self.assertIsNone(self.control.job)


if __name__ == '__main__':
    unittest.main()
