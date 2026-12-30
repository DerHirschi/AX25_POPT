"""
KOORDINATION>CORE-258 B: a pin entry as the pin setup makes it (no release fields) saved from the real remote GUI
as admin (clear_net): remote_max_s lowered - the page writes the empty name fields too - is taken without the
switch; a remote name typed in still needs the switch 'remote system' and is refused (counter-check). Seed
GC_SEED_GPIO=setup, actions gpio_state / gpio_max / gpio_name. Counter-check: red on the R82 head. Needs a
display (suite.sh), ~1 min.
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from gui_compare.actions import GPIO_MAX_NEW, GPIO_NAME  # noqa: E402
from gui_compare.run import Pair  # noqa: E402
from tests.display_ok import display_ok


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestRemoteAdminSavesSetupEntry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ['GC_CLEAR_NET'] = '1'
        os.environ['GC_SEED_GPIO'] = 'setup'
        try:
            cls.pair = Pair(0.0)
        finally:
            os.environ.pop('GC_CLEAR_NET', None)
            os.environ.pop('GC_SEED_GPIO', None)
        cls.pair.start()

    @classmethod
    def tearDownClass(cls):
        rc = cls.pair.stop()
        print(f'\nCORE-258 gpio setup entry: rc {rc}', file=sys.stderr)
        import shutil
        shutil.rmtree(cls.pair.base, ignore_errors=True)

    def do(self, name, side):
        local, remote, sec = self.pair.ask(f'do:{name}@{side}', budget=60)
        data = (local if side == 'local' else remote).get('data') or {}
        print(f'GC258 {name}@{side} {sec}s: {data}', file=sys.stderr)
        self.assertNotIn('error', data, f'{name}: {data}\n' + self.pair.log('remote' if side == 'remote'
                                                                              else 'station')[-2500:])
        return data

    def entry(self, want=None):
        got = {}
        for _ in range(10):
            got = self.do('gpio_state', 'local')['entry']
            if want is None or want(got):
                break
        return got

    def test_1_lowered_without_the_switch(self):
        before = self.entry()
        self.assertNotIn('remote_max_s', before, 'seed: an entry of the pin setup')
        saved = self.do('gpio_max', 'remote')
        self.assertEqual(([], ''), (saved['errors'], saved['error_tab']), saved)
        after = self.entry(lambda e: e.get('remote_max_s') == GPIO_MAX_NEW)
        self.assertEqual(GPIO_MAX_NEW, after.get('remote_max_s'),
                         f'{after}\n' + self.pair.log('station')[-2000:])
        self.assertEqual((17, '', ''), (after['pin'], after.get('remote_name'), after.get('mqtt_name')))

    def test_2_a_name_still_needs_the_switch(self):
        self.do('gpio_name', 'remote')
        after = self.entry()
        self.assertNotEqual(GPIO_NAME, after.get('remote_name'), 'a remote name from the net needs the switch')
        self.assertIn('remote system', self.pair.log('station')[-6000:], 'refused by the core')


if __name__ == '__main__':
    unittest.main()
