import tempfile
import time
import unittest
from pathlib import Path
import cv2
import numpy as np
from app import Session


class SessionTests(unittest.TestCase):
    def wait(self, session):
        for thread in session.threads:
            thread.join(15)
        self.assertTrue(all(not t.is_alive() for t in session.threads))

    def test_missing_file_reports_error(self):
        session = Session('__does_not_exist__.png', 'image', (11, 8), 1.)
        self.wait(session)
        self.assertFalse(session.messages.empty())
        self.assertTrue(session.results.empty())

    def test_video_eof_and_bounded_queue(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / 'sample.avi')
            writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*'MJPG'), 10, (640, 480))
            self.assertTrue(writer.isOpened())
            for i in range(10):
                writer.write(np.full((480, 640, 3), 100+i, np.uint8))
            writer.release()
            session = Session(path, 'video', (11, 8), 1.)
            self.wait(session)
            self.assertEqual(session.received, 10)
            self.assertLessEqual(session.results.qsize(), 1)
            result, _, _, _ = session.results.get_nowait()
            self.assertIsNone(result['geometry_score'])
            self.assertIsNone(result['hardware_latency_ms'])
            self.assertFalse(session.messages.empty())


if __name__ == '__main__':
    unittest.main()
