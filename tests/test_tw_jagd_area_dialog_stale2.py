"""Testwache R67 (KOORDINATION: GUI-2 0d6b1e713): after StaleVersion the AreaDialog reads the core again, shows
the core's values, says so (cfg_area_stale) and the next Save goes through. Independent rows: two dialogs on the
same area, StaleVersion twice in a row, nothing of the other writer silently overwritten."""
import cli  # noqa: F401
import unittest
from types import SimpleNamespace
from unittest import mock

from core_cfg_world import CoreCfgWorld
from gui.guiMain import core_cfg_area
from gui.guiMain.core_cfg_area import AreaDialog

AREA = 'stat_compaction'


class _Btn:
    def state(self, _s):
        pass


class _Dlg(AreaDialog):
    def __init__(self):
        self.filled, self.fills, self.said = None, 0, []

    def _area_fill(self, value):
        self.filled = dict(value)
        self.fills += 1

    def _area_say(self, text):
        self.said.append(text)

    def destroy(self):
        self.destroyed = True


class TestStaleTwoDialogs(unittest.TestCase):
    def setUp(self):
        self.world = CoreCfgWorld(self, {AREA: {'minute_keep_days': 7, 'hour_keep_days': 90}},
                                  gui={AREA: {'minute_keep_days': 30, 'hour_keep_days': 400}})
        self.win = SimpleNamespace(_root_win=self.world.main)
        p = mock.patch.object(core_cfg_area, '_alive', lambda w: True)
        p.start()
        self.addCleanup(p.stop)

    def open(self):
        d = _Dlg()
        d._area_start(self.win, AREA, _Btn(), tr=lambda k: f'<{k}>')
        self.world.drain(lambda: d.filled is not None)
        return d

    def save(self, d, value):
        d.save_result = None
        d._area_save(value)
        self.world.drain(lambda: d.save_result is not None)
        self.world.drain(lambda: False, 0.3)
        return d.save_result

    def core_value(self):
        return dict(self.world.core_cfg.get_CFG_by_key(AREA))

    def test_two_dialogs_same_area(self):
        a, b = self.open(), self.open()
        va, vb = {'minute_keep_days': 3, 'hour_keep_days': 60}, {'minute_keep_days': 4, 'hour_keep_days': 70}
        self.assertTrue(self.save(a, va)[0])
        r = self.save(b, vb)
        self.assertFalse(r[0])
        self.assertIn('StaleVersion', r[1])
        self.assertEqual(self.core_value(), va, 'b overwrote a silently')
        self.assertEqual(b.filled, va, 'b does not show the values a saved')
        self.assertIn('<cfg_area_stale>', b.said)
        self.assertTrue(self.save(b, vb)[0], 'b stuck after reading again')
        self.assertEqual(self.core_value(), vb)
        r = self.save(a, {'minute_keep_days': 9, 'hour_keep_days': 99})     # a is now the stale one
        self.assertFalse(r[0])
        self.assertEqual(a.filled, vb)
        self.assertEqual(a.said, ['<cfg_area_stale>'])

    def test_stale_twice_in_a_row(self):
        d = self.open()
        mine = {'minute_keep_days': 3, 'hour_keep_days': 60}
        for other in ({'minute_keep_days': 5, 'hour_keep_days': 50}, {'minute_keep_days': 6, 'hour_keep_days': 55}):
            self.world.core_cfg.set_CFG_by_key(AREA, other)
            r = self.save(d, mine)
            self.assertFalse(r[0])
            self.assertIn('StaleVersion', r[1])
            self.assertEqual(d.filled, other)
        self.assertEqual(len(d.said), 2)
        self.assertTrue(self.save(d, mine)[0], 'third Save after two stale ones')
        self.assertEqual(self.core_value(), mine)

    def test_baseline_no_stale_no_note(self):
        d = self.open()
        self.assertTrue(self.save(d, {'minute_keep_days': 3, 'hour_keep_days': 60})[0])
        self.assertEqual(d.said, [])


if __name__ == '__main__':
    unittest.main()
