"""
R67 (KOORDINATION after the GUI-2 hunt "stale local copy"): gui/guiMain/core_cfg_area.CoreCfgArea - a dialog reads
one config area from the core (cfg.get over query_async) and writes it there (cfg.set with the version read).
Two configs as with a remote GUI: the core's (core/ui_port/cfg_port._cfg) and the file of the GUI's computer
(cfg.popt_config.POPT_CFG); the dialog must show and change the core's only.
Real core side: LocalClient (admin), UiEvents, JobRunner (tests/test_ui_port_s2_facade.fake_core), the real
TkUiCollector. Tk-free.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from types import SimpleNamespace

from core_cfg_world import CoreCfgWorld
from gui.guiMain import core_cfg_area
from gui.guiMain.core_cfg_area import NO_CORE, CoreCfgArea

AREA = 'stat_compaction'


class AreaCase(unittest.TestCase):
    CORE = {'minute_keep_days': 7, 'hour_keep_days': 90}
    GUI_FILE = {'minute_keep_days': 30, 'hour_keep_days': 400}

    def setUp(self):
        self.world = CoreCfgWorld(self, {AREA: dict(self.CORE)}, gui={AREA: dict(self.GUI_FILE)})
        self.core_cfg, self.gui_cfg, self.main = self.world.core_cfg, self.world.gui_cfg, self.world.main
        self.win = SimpleNamespace(_root_win=self.main)       # a window of the main window

    def drain(self, until, budget=5.0):
        return self.world.drain(until, budget)


class TestRead(AreaCase):
    def test_shows_the_cores_value_not_the_gui_file(self):
        area, got = CoreCfgArea(self.win, AREA), []
        self.assertTrue(area.read(got.append))
        self.assertEqual(got, [])                               # never waits
        self.drain(lambda: got)
        self.assertEqual(got, [True])
        self.assertEqual(area.value, self.CORE)
        self.assertEqual(area.version, self.core_cfg.versions.get(AREA))
        self.assertEqual(area.error, '')

    def test_without_client_nothing_is_read_nor_saved(self):
        area, got, saved = CoreCfgArea(SimpleNamespace(), AREA), [], []
        self.assertEqual(area.read(got.append), 0)
        self.assertEqual((got, area.value, area.ready, area.error), ([False], None, False, NO_CORE))
        self.assertEqual(area.save({'minute_keep_days': 1}, lambda *a: saved.append(a)), 0)
        self.assertEqual(saved, [(False, NO_CORE)])
        self.assertEqual(self.gui_cfg.get_CFG_by_key(AREA), self.GUI_FILE)       # the local file untouched


class TestSave(AreaCase):
    def read(self):
        area, got = CoreCfgArea(self.win, AREA), []
        area.read(got.append)
        self.drain(lambda: got)
        return area

    def test_saved_value_reaches_the_core_and_only_the_core(self):
        area, done = self.read(), []
        new = {'minute_keep_days': 3, 'hour_keep_days': 60}
        self.assertTrue(area.save(new, lambda *a: done.append(a)))
        self.drain(lambda: done)
        self.assertEqual(done, [(True, '')])
        self.assertEqual(self.core_cfg.get_CFG_by_key(AREA), new)
        self.assertEqual(area.value, new)                       # read again after the save
        self.assertEqual(area.version, self.core_cfg.versions.get(AREA))
        self.assertEqual(self.gui_cfg.get_CFG_by_key(AREA), self.GUI_FILE)

    def test_changed_meanwhile_is_refused_as_stale(self):
        """ counter-check: another writer changed the area after the read - nothing written, the reason said """
        area, done = self.read(), []
        self.core_cfg.set_CFG_by_key(AREA, {'minute_keep_days': 5, 'hour_keep_days': 50})
        area.save({'minute_keep_days': 3, 'hour_keep_days': 60}, lambda *a: done.append(a))
        self.drain(lambda: done)
        self.assertFalse(done[0][0])
        self.assertIn('StaleVersion', done[0][1])
        self.assertEqual(self.core_cfg.get_CFG_by_key(AREA), {'minute_keep_days': 5, 'hour_keep_days': 50})

    def test_after_stale_read_again_and_next_save_taken(self):
        """ R67 (Testwache): before done(False, 'StaleVersion ...') the area is read again - the core's value and
            version; the next save against it is taken (before: the old version, every save stale) """
        area, done = self.read(), []
        other = {'minute_keep_days': 5, 'hour_keep_days': 50}
        self.core_cfg.set_CFG_by_key(AREA, other)
        area.save({'minute_keep_days': 3, 'hour_keep_days': 60}, lambda *a: done.append(a))
        self.drain(lambda: done)
        self.assertIn('StaleVersion', done[0][1])
        self.assertEqual((area.value, area.version), (other, self.core_cfg.versions.get(AREA)))
        done.clear()
        area.save({'minute_keep_days': 4, 'hour_keep_days': 60}, lambda *a: done.append(a))
        self.drain(lambda: done)
        self.assertEqual(done, [(True, '')])
        self.assertEqual(self.core_cfg.get_CFG_by_key(AREA), {'minute_keep_days': 4, 'hour_keep_days': 60})

    def test_save_before_the_answer_is_refused(self):
        area, done = CoreCfgArea(self.win, AREA), []
        area.read()
        area.save({'minute_keep_days': 1}, lambda *a: done.append(a))
        self.assertEqual(done, [(False, NO_CORE)])
        self.assertEqual(self.core_cfg.get_CFG_by_key(AREA), self.CORE)


class TestOneText(unittest.TestCase):
    def test_no_core_text(self):
        from core.ui_port.async_tickets import NO_CONNECTION
        self.assertEqual(core_cfg_area.NO_CORE, NO_CONNECTION)


if __name__ == '__main__':
    unittest.main()
