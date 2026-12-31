"""
KOORDINATION>CORE-274 (live 31.12. 02:22: saving a new TNC2-EMU port asked for a reinit of port 5 twice - the second
one gave ERROR "Thread 'reinit_port-5' is already running and still alive !" and "Can't start Reinit Thread"):
while a reinit of a port runs, another request is noted with one INFO line and no ERROR. If the port's config changed
since the running one started, it runs once more at its end (the new config counts); else the request is done.
The real ThreadManager; the reinit itself is a stand-in that waits for the test. No port, no device.
"""
import threading
import types
import unittest
from unittest import mock

import cli  # noqa: F401  import order of PoPT
from core import port_manager as PM
from core.port_manager import PortManager
from core.thread_manager import ThreadManager
from tests.log_assert import assert_no_logs


class Reinit(unittest.TestCase):
    def setUp(self):
        self.cfg = {'parm_PortTyp': 'TNC2EMU', 'parm_PortName': 'P5'}
        p = mock.patch.object(PM.POPT_CFG, 'get_port_CFG_fm_id', side_effect=lambda port_id: dict(self.cfg))
        p.start()
        self.addCleanup(p.stop)
        self.runs, self.go = [], threading.Event()
        self.started = threading.Event()
        api = types.SimpleNamespace(set_diesel=lambda on=True: None)
        handler = types.SimpleNamespace(api=api)
        pm = PortManager.__new__(PortManager)
        pm._popt_handler, pm._reinit_lock = handler, threading.RLock()
        pm._thread_manager = ThreadManager(handler)

        def reinit(port_id):
            self.runs.append((port_id, PM.POPT_CFG.get_port_CFG_fm_id(port_id=port_id)['parm_PortName']))
            self.started.set()
            self.go.wait(5)
        pm._reinit_port = reinit
        self.pm = pm

    def wait_done(self):
        th = self.pm._thread_manager._thread_gc.get('reinit_port-5')
        th.join(5)
        self.assertFalse(th.is_alive())

    def test_second_request_while_running_no_error_one_run(self):
        with assert_no_logs(self, 'PoPT', 'ERROR'), self.assertLogs('PoPT', 'INFO') as logs:
            self.pm.reinit_port(5)
            self.assertTrue(self.started.wait(5))
            self.pm.reinit_port(5)                      # the live case: the same config again
            self.go.set()
            self.wait_done()
        self.assertEqual(self.runs, [(5, 'P5')])
        text = '\n'.join(logs.output)
        self.assertIn('already running', text)
        self.assertIn('no new config', text)

    def test_changed_config_runs_again_with_it(self):
        with assert_no_logs(self, 'PoPT', 'ERROR'):
            self.pm.reinit_port(5)
            self.assertTrue(self.started.wait(5))
            self.cfg['parm_PortName'] = 'P5new'           # saved again while the first one runs
            self.pm.reinit_port(5)
            self.pm.reinit_port(5)                      # a third one: still only one more run
            self.go.set()
            self.wait_done()
        self.assertEqual(self.runs, [(5, 'P5'), (5, 'P5new')])

    def test_after_the_end_a_new_request_runs(self):
        self.go.set()
        with assert_no_logs(self, 'PoPT', 'ERROR'):
            self.pm.reinit_port(5)
            self.wait_done()
            self.pm.reinit_port(5)
            self.wait_done()
        self.assertEqual(self.runs, [(5, 'P5'), (5, 'P5')])

    def test_other_ports_are_not_held(self):
        with assert_no_logs(self, 'PoPT', 'ERROR'):
            self.pm.reinit_port(5)
            self.assertTrue(self.started.wait(5))
            self.pm.reinit_port(6)
            self.go.set()
            self.wait_done()
            self.pm._thread_manager._thread_gc.get('reinit_port-6').join(5)
        self.assertEqual(sorted(self.runs), [(5, 'P5'), (6, 'P5')])

    def test_a_failed_run_frees_the_port(self):
        def broken(port_id):
            raise RuntimeError('device gone')
        self.pm._reinit_port = broken
        with self.assertRaises(RuntimeError):
            PortManager._reinit_port_th(self.pm, 5)
        self.assertEqual(PM._reinit_state(self.pm)[1], set())


if __name__ == '__main__':
    unittest.main()
