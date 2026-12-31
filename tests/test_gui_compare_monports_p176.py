"""
GCV-21 / GCV-22 regression (TESTWACHE-202, 31.12.): the stored 'monitor off' of a port (gui_main_parm gui_cfg_mon_ports_off) in a
remote GUI. guiMain makes mon_port_on_vars from the mirror's port configs while it is built; in a remote GUI that copy
may not be there yet (GCV-21: no port check boxes). Then the stored list is cut to the known ports on load
(normalize_ports_off) and the GUI's own save (_save_GUIvars, as on close) writes the list without the port.

Both sides start with GC_PORTS_OFF=0 in this computer's own GUI config (seed.seed_ports_off); after START_WAIT_S the
action do:mon_ports reports per side: ports at build, stored before, variables, check boxes, stored after the save.
Red: a side whose save lost port 0, or a remote side without the port check box (GCV-21). Fixed by 2d7a89ea9 (10 of
10 runs green on fe2be489e, 31.12.) - kept as the regression; through AGENTS/tools/suite.sh (GUI, two PoPT processes). LINE_S 0.1: the slow line of the comparison (copy late more often).
"""
import os
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from gui_compare.cases import display_ok  # noqa: E402
from gui_compare.run import Pair  # noqa: E402

START_WAIT_S = 8.0


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class _Probe(unittest.TestCase):
    LINE_S = 0.0

    def test_ports_off_kept(self):
        pair = Pair(self.LINE_S, env={'GC_PORTS_OFF': '0'})
        try:
            pair.start()
            time.sleep(START_WAIT_S)
            got = {}
            for side in ('local', 'remote'):
                take = pair.ask(f'do:mon_ports@{side}', budget=60.0)[0 if side == 'local' else 1]
                got[side] = take.get('data', take)
                print(f'GCV22 line {self.LINE_S} {side}: {got[side]}', file=sys.stderr)
        finally:
            pair.stop()
            if 'remote' not in got or not got['remote'].get('stored_before'):
                print('GCV22 remote.log (tail):\n' + pair.log('remote')[-3000:], file=sys.stderr)
            import shutil
            shutil.rmtree(pair.base, ignore_errors=True)
        lost = [side for side, d in got.items() if 0 in d.get('stored_before', []) and
                0 not in d.get('stored_after', [])]
        self.assertEqual([], lost, f'monitor off of port 0 lost by the save: {got}')
        self.assertEqual(['Port 0'], got['remote'].get('boxes'), f'GCV-21: remote port check boxes: {got}')


class TestMonPortsLine0(_Probe):
    LINE_S = 0.0


class TestMonPortsSlowLine(_Probe):
    LINE_S = 0.1


del _Probe

if __name__ == '__main__':
    unittest.main()
