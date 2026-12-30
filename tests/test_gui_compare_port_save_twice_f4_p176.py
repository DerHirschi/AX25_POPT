"""
KOORDINATION>GUI-2-173 (TESTBBS F4, R82): after Save the remote port page showed the old values, and the next Save
sent them again - the change before was undone (cfg.patch audits: {0.parm_T3: 190}, then {0.parm_T3: 180, ...}).
The window builds its pages again once the core answered (SettingsMain._after_saved), and the remote GUI's copy
read the written area again only later (cfg_changed, loader thread): the pages came from the old copy. Now
CfgJobWatch waits for the written areas to come back (RemoteCopy.read_back) before on_done.
Through the real remote GUI (gui_compare/actions.py port_f4_*), the listener clear_net as test_gui_compare_port_save_
core257_p176: Save T3 190 - the redrawn page shows 190; Save only N2 - the core keeps T3 190 and has the new N2.
Counter-check: red on the R82 head 102e53148. Needs a display (suite.sh), ~1 min.
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from gui_compare.actions import F4_N2, F4_T3  # noqa: E402
from gui_compare.run import Pair  # noqa: E402
from tests.display_ok import display_ok


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestRemoteSaveTwice(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ['GC_CLEAR_NET'] = '1'
        try:
            cls.pair = Pair(0.0)
        finally:
            os.environ.pop('GC_CLEAR_NET', None)
        cls.pair.start()

    @classmethod
    def tearDownClass(cls):
        rc = cls.pair.stop()
        print(f'\nF4 save twice: rc {rc}', file=sys.stderr)
        import shutil
        shutil.rmtree(cls.pair.base, ignore_errors=True)

    def do(self, name, side):
        local, remote, sec = self.pair.ask(f'do:{name}@{side}', budget=60)
        data = (local if side == 'local' else remote).get('data') or {}
        print(f'F4 {name}@{side} {sec}s: {data}', file=sys.stderr)
        self.assertNotIn('error', data, f'{name}: {data}\n' + self.pair.log('remote' if side == 'remote'
                                                                              else 'station')[-2500:])
        return data

    def test_second_save_keeps_the_first(self):
        seed = self.do('port_f4_state', 'local')
        self.assertNotIn(F4_T3, (seed['t3'],), 'seed')
        self.assertNotEqual(F4_N2, seed['n2'], 'seed')
        first = self.do('port_f4_t3', 'remote')
        self.assertEqual(first['shown'], str(F4_T3), 'the page drawn again after Save shows the old T3')
        self.assertEqual(self.do('port_f4_state', 'local')['t3'], F4_T3)
        second = self.do('port_f4_n2', 'remote')
        self.assertEqual(second['before']['t3'], str(F4_T3), 'the page before the second Save shows the old T3')
        state = self.do('port_f4_state', 'local')
        self.assertEqual((state['t3'], state['n2']), (F4_T3, F4_N2), 'the second Save undid the first')


if __name__ == '__main__':
    unittest.main()
