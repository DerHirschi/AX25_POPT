""" P99 (DW_EMPFANGSGUETE 5): popt_core starts the receive quality right after the external programs and stops it
    at the end before the peer_params writer, so its last part records are written. No real core, no thread. """
import os
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from core import popt_core as pc
from test_core_stop_on_errors import _stand_in

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Start(unittest.TestCase):
    def test_right_after_create_ext_process(self):
        with open(os.path.join(ROOT, 'core', 'popt_core.py'), encoding='utf-8') as f:
            src = f.read()
        # PRIO 162: the MH exists before, its put_rxq takes the day values
        marks = ['self._mh            = MH(self)', 'self._ext_process = create_ext_process(',
                 'start_rx_quality(self._ext_process, mh=self._mh)',
                 'self.port_manager.init_port(port_id=port_id)']
        pos = [src.find(m) for m in marks]
        self.assertNotIn(-1, pos, dict(zip(marks, pos)))
        self.assertEqual(pos, sorted(pos))
        self.assertEqual(src.count('start_rx_quality('), 1)


class Stop(unittest.TestCase):
    def test_before_peer_params_writer_and_programs(self):
        calls = []
        core = _stand_in(calls)
        core._peer_params_writer = object()
        patches = [mock.patch.object(pc, 'stop_rx_quality', lambda *a, **kw: calls.append('rxq')),
                   mock.patch.object(pc, 'stop_peer_params_writer', lambda *a, **kw: calls.append('ppw')),
                   mock.patch.object(pc, 'close_peer_params', lambda *a, **kw: calls.append('pps')),
                   mock.patch.object(pc, 'shutdown_ext_process', lambda *a, **kw: calls.append('ext')),
                   mock.patch.object(pc, 'uninstall_security', lambda: None),
                   mock.patch.object(pc.POPT_CFG, 'close_saves', lambda timeout=10: None)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        with self.assertLogs(pc.logger):        # the stand-in's routing step fails on purpose
            core.close_popt()
        self.assertEqual([c for c in calls if c in ('ports', 'rxq', 'ppw', 'pps', 'ext')],
                         ['ports', 'rxq', 'ppw', 'pps', 'ext'])

    def test_a_failing_stop_does_not_stop_the_end(self):
        calls = []
        core = _stand_in(calls)

        def boom(*_a, **_kw):
            raise OSError(5, 'I/O error')
        patches = [mock.patch.object(pc, 'stop_rx_quality', boom),
                   mock.patch.object(pc, 'shutdown_ext_process', lambda *a, **kw: calls.append('ext')),
                   mock.patch.object(pc, 'uninstall_security', lambda: None),
                   mock.patch.object(pc.POPT_CFG, 'close_saves', lambda timeout=10: None)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        with self.assertLogs(pc.logger) as cm:
            core.close_popt()
        self.assertIn("step 'receive quality' failed", '\n'.join(cm.output))
        self.assertIn('ext', calls)


if __name__ == '__main__':
    unittest.main()
