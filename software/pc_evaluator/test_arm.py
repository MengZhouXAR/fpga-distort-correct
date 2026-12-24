import time
import threading
import tkinter as tk
import unittest
from unittest.mock import Mock
from arm_control import command, send_commands, move_in_sequence
from arm_panel import ArmPanel
from tkinter import ttk


class ArmTests(unittest.TestCase):
    def test_sequential_wait_and_cancel(self):
        writes=[]
        first=threading.Event()
        cancel=threading.Event()
        port=Mock()
        def write(data):
            writes.append((data,time.monotonic()))
            first.set()
            return len(data)
        port.write.side_effect=write
        commands=[command(0,10,duration=100),command(1,20,duration=100)]
        worker=threading.Thread(target=move_in_sequence,args=(port,(0,1),commands,100,cancel,lambda _:None))
        worker.start()
        self.assertTrue(first.wait(1))
        self.assertEqual(len(writes),1)
        worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertEqual([w[0] for w in writes],[s.encode() for s in commands])
        self.assertGreaterEqual(writes[1][1]-writes[0][1],.29)
        writes.clear()
        first.clear()
        worker=threading.Thread(target=move_in_sequence,args=(port,(0,1),commands,100,cancel,lambda _:None))
        worker.start()
        self.assertTrue(first.wait(1))
        cancel.set()
        worker.join(1)
        self.assertEqual(len(writes),1)

    def test_mapping(self):
        self.assertEqual(command(0, -135), '#000P0500T1000!')
        self.assertEqual(command(1, 135), '#001P2424T1000!')
        self.assertEqual(command(1, 0, -1), '#001P1500T1000!')
        self.assertEqual(command(0, 45, -1, 2000), '#000P1167T2000!')

    def test_rejects_invalid_motion(self):
        for args in [(2,0),(0,136),(1,float('nan')),(0,float('inf')),
                     (1,0,0),(0,0,1,0),(0,0,1,10000),(0,31,1,1000,30)]:
            with self.assertRaises(ValueError):
                command(*args)

    def test_loopback_exact_commands(self):
        import serial
        with serial.serial_for_url('loop://',timeout=.2) as port:
            commands=[command(0,10),command(1,-10)]
            send_commands(port,commands)
            expected=''.join(commands).encode('ascii')
            self.assertEqual(port.read(len(expected)),expected)

    def test_partial_write_does_not_retry(self):
        port=Mock()
        port.write.return_value=3
        with self.assertRaises(IOError):
            send_commands(port,[command(0,0),command(1,0)])
        self.assertEqual(port.write.call_count,1)

    def test_absolute_targets_and_shutdown(self):
        import serial
        root=tk.Tk()
        root.attributes('-alpha',0)
        tabs=ttk.Notebook(root)
        tabs.pack(fill='both',expand=True)
        panel=ArmPanel(tabs)
        def finish():
            deadline=time.monotonic()+2
            while panel.busy and time.monotonic()<deadline:
                root.update()
                time.sleep(.01)
            self.assertFalse(panel.busy)
        try:
            self.assertEqual(panel.limit.get(), '0')
            self.assertFalse(hasattr(panel,'dry'))
            self.assertFalse(hasattr(panel,'directions'))
            panel.duration.set('100')
            panel.move((0,))
            self.assertIn('尚未连接',panel.status.get())
            self.assertFalse(panel.busy)
            panel.port=serial.serial_for_url('loop://',timeout=.2)
            self.assertEqual(panel.port.in_waiting,0)
            for angle, pulse in [('30','1722'),('30','1722'),('-30','1278'),('0','1500')]:
                panel.angles[0].set(angle)
                panel.move((0,))
                finish()
                expected=f'#000P{pulse}T0100!'.encode('ascii')
                self.assertEqual(panel.port.read(len(expected)),expected)
                self.assertIn('目标已发送',panel.status.get())
            panel.angles[1].set('45')
            panel.move((0,1))
            finish()
            expected=b'#000P1500T0100!#001P1806T0100!'
            self.assertEqual(panel.port.read(len(expected)),expected)
            panel.angles[1].set('136')
            panel.move((0,1))
            self.assertEqual(panel.port.in_waiting,0)
            root.geometry('286x660')
            root.update()
            self.assertLessEqual(panel.frame.winfo_reqheight(),660)
        finally:
            panel.close()
            panel.worker.join(1)
            self.assertFalse(panel.worker.is_alive())
            root.destroy()


if __name__=='__main__':
    unittest.main()
