"""Testwache R67 hunt: AreaDialog (MH limits, retention, audit export) after StaleVersion never reads the
core's area again: base version stays old, every further Save is stale again - the dialog is stuck, silently."""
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
    filled = None

    def _area_fill(self, value):
        self.filled = value

    def destroy(self):
        self.destroyed = True


class TestStaleRetry(unittest.TestCase):
    def setUp(self):
        self.world = CoreCfgWorld(self, {AREA: {'minute_keep_days': 7, 'hour_keep_days': 90}},
                                  gui={AREA: {'minute_keep_days': 30, 'hour_keep_days': 400}})
        self.win = SimpleNamespace(_root_win=self.world.main)
        p = mock.patch.object(core_cfg_area, '_alive', lambda w: True)
        p.start()
        self.addCleanup(p.stop)

    def test_second_save_after_stale_is_not_stale_forever(self):
        dlg = _Dlg()
        dlg._area_start(self.win, AREA, _Btn())
        self.world.drain(lambda: dlg.filled is not None)
        self.world.core_cfg.set_CFG_by_key(AREA, {'minute_keep_days': 5, 'hour_keep_days': 50})  # other writer
        new = {'minute_keep_days': 3, 'hour_keep_days': 60}
        dlg._area_save(new)
        self.world.drain(lambda: dlg.save_result is not None)
        self.assertFalse(dlg.save_result[0])
        self.assertIn('StaleVersion', dlg.save_result[1])
        self.world.drain(lambda: False, 0.5)
        dlg.save_result = None
        dlg._area_save(new)                     # user presses Save again
        self.world.drain(lambda: dlg.save_result is not None)
        self.assertNotIn('StaleVersion', str(dlg.save_result[1]),
                         'after StaleVersion the dialog keeps the old base version: every Save stale')


if __name__ == '__main__':
    unittest.main()
