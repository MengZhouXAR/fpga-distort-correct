import unittest
from gimbal_calibration import s1_angle_to_pwm
from fpga_image_mode import encode_image_mode
from linked_control import motion_duration, make_plan


class MergedFeaturesTests(unittest.TestCase):
    def test_calibration_samples_and_interpolation(self):
        for angle, pwm in [(-90.3,885),(-29.6,1291),(0,1500),(29.1,1704),(89.8,2112),(30,1710),(-30,1288)]:
            self.assertEqual(s1_angle_to_pwm(angle), pwm)
        values = [s1_angle_to_pwm(a) for a in range(-135,136)]
        self.assertTrue(all(a < b for a,b in zip(values,values[1:])))
        for angle in [float('nan'), float('inf'), 136, -136]:
            with self.assertRaises(ValueError): s1_angle_to_pwm(angle)

    def test_image_packets(self):
        for mode in range(5):
            packet = encode_image_mode(mode).packet
            self.assertEqual(packet[:7], bytes([165,90,4,mode,0,0,0]))
            self.assertEqual(len(packet),8)
            self.assertEqual(sum(packet)%256,0)
        for mode in [-1,5,True,'invalid']:
            with self.assertRaises(ValueError): encode_image_mode(mode)

    def test_motion_limits_and_known_origin(self):
        self.assertEqual(motion_duration(-15,15,30),1000)
        with self.assertRaises(ValueError): motion_duration(-135,135,.5)
        with self.assertRaises(ValueError): make_plan('perspective',31,1000)
        with self.assertRaises(ValueError): make_plan('rotation',30,1000,smooth=True)
        self.assertEqual(make_plan('rotation',30,1000,start=0,smooth=True).arm_text,'#001P1710T1000!')
