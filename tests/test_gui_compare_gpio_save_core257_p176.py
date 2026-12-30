"""
KOORDINATION>CORE-257 / SECURITY>CORE-187: the remote GPIO page reads and saves gpio_cfg. leaks took pin_<n> and
its 'pin' as PIN codes - every pin entry came as '***', the page showed no pin. Now bound to the place (only in the
area gpio_cfg: pin_<n>, inside it 'pin' and 'pin_dir_in'). Through the real remote GUI (gui_compare/actions.py
gpio_max) as admin, the listener as clear_net (N199): pin 17 shows, remote_max_s lowered (closing: open from the
net without the switch) and saved; the core has the new value and pin 17. Counter-check: red on the R82 head.
Needs a display (suite.sh), ~1 min.
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from gui_compare.actions import GPIO_MAX_NEW  # noqa: E402
from gui_compare.run import Pair  # noqa: E402
from tests.display_ok import display_ok


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestRemoteAdminSavesGpio(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ['GC_CLEAR_NET'] = '1'
        os.environ['GC_SEED_GPIO'] = '1'
        try:
            cls.pair = Pair(0.0)
        finally:
            os.environ.pop('GC_CLEAR_NET', None)
            os.environ.pop('GC_SEED_GPIO', None)
        cls.pair.start()

    @classmethod
    def tearDownClass(cls):
        rc = cls.pair.stop()
        print(f'\nCORE-257 gpio save: rc {rc}', file=sys.stderr)
        import shutil
        shutil.rmtree(cls.pair.base, ignore_errors=True)

    def do(self, name, side):
        local, remote, sec = self.pair.ask(f'do:{name}@{side}', budget=60)
        data = (local if side == 'local' else remote).get('data') or {}
        print(f'GC257G {name}@{side} {sec}s: {data}', file=sys.stderr)
        self.assertNotIn('error', data, f'{name}: {data}\n' + self.pair.log('remote' if side == 'remote'
                                                                              else 'station')[-2500:])
        return data

    def test_remote_admin_lowers_remote_max_s(self):
        before = self.do('gpio_state', 'local')['entry']
        self.assertEqual((17, 60), (before['pin'], before['remote_max_s']), 'seed')
        saved = self.do('gpio_max', 'remote')
        self.assertEqual([['pin_17', 17]], saved['pins'], 'the remote GPIO page must see pin 17, not ***')
        self.assertEqual(([], ''), (saved['errors'], saved['error_tab']), saved)
        entry = {}
        for _ in range(10):
            entry = self.do('gpio_state', 'local')['entry']
            if entry.get('remote_max_s') == GPIO_MAX_NEW:
                break
        self.assertEqual(dict(before, remote_max_s=GPIO_MAX_NEW), entry,
                         f'{saved}\n' + self.pair.log('remote')[-2000:] + '\n' + self.pair.log('station')[-2000:])


if __name__ == '__main__':
    unittest.main()
