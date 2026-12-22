"""
Start faults of a real Dire Wolf under the PoPT process manager (KOORDINATION>DIREWOLF-8/9).
Measured with Dire Wolf 1.6: without its conf it runs with its defaults; with its KISS port taken it runs on
without one. Both left PoPT waiting for ever. Audio: ALSA 'default' is the null device of a private ALSA
config (ALSA_CONFIG_PATH), or a sound card number that does not exist; no PTT, nothing goes on air.
Skipped without direwolf in PATH.
"""
import os
import shutil
import socket
import tempfile
import time
import unittest

from core.ext_process import direwolf as dw
from core.ext_process import manager as m
from core.ext_process.manager import ExtProcessManager
from tests.direwolf_live import DIREWOLF, HOST, free_kiss_port

NULL_ALSA = 'pcm.!default { type null }\nctl.!default { type hw card 0 }\n'


def _wait(cond, timeout=10.0):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        if cond():
            return True
        time.sleep(0.05)
    return False


@unittest.skipIf(DIREWOLF is None, 'direwolf not installed')
class TestDireWolfStartFaults(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt-dw-faults-')
        self.alsa = os.path.join(self.dir, 'asound.conf')
        with open(self.alsa, 'w') as f:
            f.write(NULL_ALSA)
        self.port = free_kiss_port()
        self.conf = os.path.join(self.dir, 'direwolf.conf')
        self.write_conf()
        self.mgr = ExtProcessManager()
        self.mgr.start_supervisor(interval=0.1)

    def tearDown(self):
        self.mgr.shutdown(timeout=3)
        shutil.rmtree(self.dir, ignore_errors=True)

    def write_conf(self, adevice='default default'):
        with open(self.conf, 'w') as f:
            f.write(f'ADEVICE {adevice}\nACHANNELS 1\nCHANNEL 0\nMYCALL MD1DW\nMODEM 1200\n'
                    f'AGWPORT 0\nKISSPORT 0\nKISSPORT {self.port}\n')

    def add(self):
        cfg = dw.new_instance_cfg(name='dwf', exe=DIREWOLF, conf=self.conf, kiss_port=self.port,
                                  restart_backoff=[60], ready_timeout=10)
        errors, _warnings, info = dw.check_instance_cfg(cfg)
        self.assertEqual(errors, [])
        spec = dw.build_spec(cfg, info)
        spec.env = {'ALSA_CONFIG_PATH': self.alsa}
        return self.mgr.add_instance(spec)

    def test_start_stop_quick_restart(self):
        inst = self.add()
        inst.start()
        self.assertTrue(self.mgr.wait_ready('dwf', 10), inst.get_log())
        c = socket.create_connection((HOST, self.port), timeout=2)     # a client: Dire Wolf closes first
        try:
            self.assertEqual(inst.stop(timeout=5), m.STATE_STOPPED)
        finally:
            c.close()
        inst.start()                                                    # port in TIME_WAIT: still binds
        self.assertTrue(self.mgr.wait_ready('dwf', 10), inst.get_log())
        self.assertEqual(inst.state, m.STATE_RUNNING)

    def test_conf_gone_no_start(self):
        inst = self.add()
        os.remove(self.conf)
        self.assertEqual(inst.start(), m.STATE_FAILED)
        self.assertIsNone(inst.get_pid())
        self.assertIn(self.conf, inst.snapshot()['last_error'])

    def test_kiss_port_taken_ends_the_start(self):
        taken = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        taken.bind((HOST, self.port))           # bound, not listening: the probe finds nobody, the bind fails
        try:
            inst = self.add()
            inst.start()
            self.assertTrue(_wait(lambda: inst.state == m.STATE_CRASHED, timeout=10),
                            (inst.state, inst.get_log()))
        finally:
            taken.close()
        snap = inst.snapshot()
        self.assertIn(str(self.port), snap['last_error'])
        self.assertFalse(snap['own'])                       # the program is ended, not left running
        with self.assertRaises(OSError):
            os.kill(inst.get_pid(), 0)

    def test_missing_sound_card_crashes(self):
        self.write_conf(adevice='hw:42,0')     # no such card: Dire Wolf ends after about 5 s, exit code 1
        inst = self.add()
        inst.start()
        self.assertTrue(_wait(lambda: inst.state == m.STATE_CRASHED, timeout=15), (inst.state, inst.get_log()))
        self.assertTrue(any('Could not open audio device' in line for line in inst.get_log()))
        self.assertEqual(inst.snapshot()['next_restart_in'] is not None, True)


if __name__ == '__main__':
    unittest.main()
