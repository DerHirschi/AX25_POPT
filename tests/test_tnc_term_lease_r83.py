import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""KOORDINATION>DIREWOLF-74 Fund 1 (R83, live log of the user, port 5 TNC2-EMU): audit 'tnc_term attach', then
'tnc_term detach' from the thread tnc_term_lease ~10 s later, then at once (0.4 s) a new attach - again and again.
Cause: when the port side ended the window's client (the port stopped or was set up again - the user saved port
settings then -, or a TCP client came first), the window got 'closed' and let go without a detach (emulator: 'the
port side ended it'), but the facade kept the session as the holder of the port until the lease watchdog ended it
10 s later (audit reason 'lease'). Every 'Connect' meanwhile was refused 'busy (PoPT)' - no audit for a refused
attach -, the first one after the lease got through. Fix (core/tnc_term_ui_port.py): the read (or tap read) that
sees the target closed frees the port at once and audits the real reason 'closed'.
Also checked: a window open without input keeps its session over many leases (lease 1 s here, open 4 s).
And: the emulator's KISS codec is built new at each client (dis)connect - its 'KISS init' line is DEBUG now
(nothing is sent then: no init, no parameters); a KISS port logs it at INFO as before.
"""
import gc
import logging
import threading
import time
import unittest
from unittest import mock

from core import tnc_term_ui_port as facade
from gui.tnc_term.remote import RemoteTargets
from gui.tnc_term.term_model import TermModel


class TestLease(unittest.TestCase):
    def setUp(self):
        from ax25.ax25_ports.ax25Port_TNC2EMU import TNC2EMUPort
        from tests.test_tnc_emu_port import PORT_ID, setup_port_cfg, make_handler
        import core.tnc_term_ui_port  # noqa: F401 (registers tncterm.*)
        from core.ui_port.client import LocalClient
        from tests.test_ui_port_s2_facade import fake_core
        self.port_id, self.make = PORT_ID, lambda: TNC2EMUPort(PORT_ID, make_handler())
        setup_port_cfg({'start_mode': 'terminal'})
        self.port = self.make()
        self.core = fake_core()
        self.core.ui_tasker_thread = threading.current_thread()
        self.core.get_all_ports = lambda: {self.port_id: self.port}
        facade.expire(now=time.monotonic() + 1e6)       # sessions other tests left: ended before we count
        self.audit = []
        patch = mock.patch.object(facade, '_audit', lambda *a: self.audit.append(a))
        patch.start()
        self.addCleanup(patch.stop)
        self.model = TermModel(RemoteTargets(LocalClient(self.core)))

    def tearDown(self):
        self.model.disconnect()
        self.pump(lambda: False, 0.2)
        self.port.close_device()
        gc.collect()

    def pump(self, cond, limit=2.0):
        end = time.monotonic() + limit
        while time.monotonic() < end and not cond():
            self.core.ui_jobs.run_fast()
            self.port._rx()
            self.model.poll()
            time.sleep(0.02)
        return cond()

    def holders(self):
        return dict(facade._table(self.core).by_port)

    def test_port_restarted_frees_the_port_at_once(self):
        self.assertTrue(self.model.connect(self.port_id))
        self.assertTrue(self.pump(lambda: 'Channel' in '\n'.join(self.model.lines)))
        self.assertIn(self.port_id, self.holders())
        # the port is set up again (settings saved): the old one ends the window's client, a new one runs
        self.port.close_device()
        self.port = self.make()
        self.assertTrue(self.pump(lambda: not self.model.connected))
        self.assertEqual(self.model.message, ('t2e_term_closed', (self.port_id,)))
        self.assertEqual(self.holders(), {}, 'the closed session still holds the port')
        self.assertEqual([a[0] for a in self.audit], ['attach', 'detach'])
        self.assertEqual(self.audit[-1][3], 'closed')                    # the real reason, not 'lease'
        # 'Connect' again at once: the new port, no 'busy (PoPT)'
        seen = len(self.model.lines)
        self.assertTrue(self.model.connect(self.port_id), self.model.message)
        self.assertTrue(self.pump(lambda: any('Channel' in line for line in list(self.model.lines)[seen:])))
        self.assertTrue(self.model.connected)
        self.assertNotIn('busy', str(self.model.message))

    def test_open_window_without_input_keeps_its_session(self):
        with mock.patch.object(facade, 'LEASE_S', 1.0):
            self.assertTrue(self.model.connect(self.port_id))
            self.pump(lambda: False, 4.0)                               # four leases, no input
            self.assertTrue(self.model.connected, self.model.message)
            self.assertEqual([s.state for s in facade._table(self.core).sessions.values()], ['open'])
        self.assertEqual([a[0] for a in self.audit], ['attach'])

    def test_tap_stopped_frees_the_port_at_once(self):
        self.assertTrue(self.model.start_tap(self.port_id))
        self.pump(lambda: self.port_id in self.holders(), 1.0)
        self.assertIn(self.port_id, self.holders())
        self.port.stop_host_tap(self.port.host_tap)                      # the port side stops it (e.g. restart)
        self.assertTrue(self.pump(lambda: not self.model.tapping))
        self.assertEqual(self.holders(), {})
        self.assertEqual(self.audit[-1][3], 'closed')


class TestKissCodecLog(unittest.TestCase):
    def test_codec_of_the_emulator_logs_no_kiss_init_at_info(self):
        from ax25.ax25_ports.tnc_emu.kissmode import KissHandler
        with self.assertLogs('PoPT', level='DEBUG') as logs:
            KissHandler(lambda _f: None, port_id=5).reset()
        info = [r.getMessage() for r in logs.records if r.levelno >= logging.INFO]
        self.assertEqual([m for m in info if 'KISS init' in m], [])
        self.assertTrue(any('KISS init' in r.getMessage() for r in logs.records))      # still there at DEBUG

    def test_a_real_kiss_port_still_logs_it(self):
        from ax25.ax25_l2.ax25Kiss import Kiss
        with self.assertLogs('PoPT', level='INFO') as logs:
            Kiss(dict(parm_kiss_is_on=True, parm_PortNr=3))
        self.assertTrue(any('Port 3: KISS init' in m for m in logs.output))


if __name__ == '__main__':
    unittest.main()
