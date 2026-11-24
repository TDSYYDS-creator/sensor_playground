import socket
import unittest
from launch import check_web_port

class HealthTests(unittest.TestCase):
    def test_occupied_web_port_is_rejected(self):
        with socket.socket() as owner:
            owner.bind(('127.0.0.1',0))
            owner.listen()
            with self.assertRaisesRegex(RuntimeError,'Dashboard port'):
                check_web_port('127.0.0.1',owner.getsockname()[1])

    def test_port_zero_probe_is_released(self):
        check_web_port('127.0.0.1',0)

if __name__=='__main__':unittest.main()
