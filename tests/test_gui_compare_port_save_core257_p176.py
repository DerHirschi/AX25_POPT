"""
KOORDINATION>CORE-257 (TESTBBS F1, R82): over the remote GUI no port setting could be saved. leaks.SECRET_KEY took
'..._pin' as a PIN code and ADDR_KEY the AXIP numbers as addresses, so parm_dcd_gpio_pin / parm_ptt_gpio_pin
(and parm_axip_i_dupe_s, parm_axip_block_*) came as '***' and the port page refused the
whole save (no whole number) - on an AXIP port the fields are not even shown. Through the real remote GUI
(gui_compare/actions.py port_t3) as admin, the listener as clear_net (N199: on loopback an admin gets the plain
values by rule, the bug would not show): the pins come as numbers, T3 of port 0 is saved, the core has the new T3
and its pins unchanged. Counter-check: red on the R82 head 11303d5c3. Needs a display (suite.sh), ~1 min.
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from gui_compare.actions import PORT_T3  # noqa: E402
from gui_compare.run import Pair  # noqa: E402
from tests.display_ok import display_ok


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestRemoteAdminSavesPort(unittest.TestCase):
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
        print(f'\nCORE-257 port save: rc {rc}', file=sys.stderr)
        import shutil
        shutil.rmtree(cls.pair.base, ignore_errors=True)

    def do(self, name, side):
        local, remote, sec = self.pair.ask(f'do:{name}@{side}', budget=60)
        data = (local if side == 'local' else remote).get('data') or {}
        print(f'GC257 {name}@{side} {sec}s: {data}', file=sys.stderr)
        self.assertNotIn('error', data, f'{name}: {data}\n' + self.pair.log('remote' if side == 'remote'
                                                                              else 'station')[-2500:])
        return data

    def test_remote_admin_saves_t3(self):
        before = self.do('port_state', 'local')
        self.assertNotEqual(PORT_T3, before['t3'], 'seed')
        saved = self.do('port_t3', 'remote')
        self.assertEqual(before['shown'], saved['shown'],
                         'GPIO pins and AXIP numbers must reach the remote port page as numbers, not ***')
        self.assertNotIn(None, before['shown'].values(), 'seed')
        self.assertEqual(([], ''), (saved['errors'], saved['error_tab']), saved)
        after = {}
        for _ in range(10):
            after = self.do('port_state', 'local')
            if after['t3'] == PORT_T3:
                break
        self.assertEqual({'t3': PORT_T3, 'shown': before['shown']}, after)


if __name__ == '__main__':
    unittest.main()
