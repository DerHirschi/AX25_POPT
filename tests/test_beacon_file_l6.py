"""L6 (gap audit R42 part 2): a beacon file outside data/beacon is never sent. The chooser refuses it with a
hint, the planner shows SKIPPED 'bad_file' instead of OK, beacon_api.check names it. Calls are inventions."""
import cli  # noqa: F401  (import order: avoids circular imports)
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from schedule import beacon_api as ba
from schedule import popt_sched_tasker as PT
from schedule.tasks import BeaconTask as BT
from tests.test_beacon_switch_aprs import SwitchCfg
from tests.test_schedule_must_fixes import beacon


class _Dir(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.bdir = os.path.join(self.tmp, 'data', 'beacon')
        os.makedirs(self.bdir)
        self.inside = os.path.join(self.bdir, 'bake.txt')
        self.outside = os.path.join(self.tmp, 'elsewhere.txt')
        for path in (self.inside, self.outside):
            with open(path, 'w', encoding='utf-8') as f:
                f.write('MD1XXX Bake')
        for name, value in (('BEACON_DIR', self.bdir), ('CFG_data_path', os.path.join(self.tmp, 'data'))):
            p = mock.patch.object(BT, name, value)
            p.start()
            self.addCleanup(p.stop)


class NameTest(_Dir):
    def test_l6_01_name_to_store(self):
        self.assertEqual(BT.beacon_file_name(self.inside), ('bake.txt', None))
        name, problem = BT.beacon_file_name(self.outside)
        self.assertIsNone(name)
        self.assertIn('outside', problem)

    def test_l6_02_api_check(self):
        conf = dict(text='', typ='File', dest_call='BEACON', scheduler_cfg={'repeat_min': 10})
        self.assertNotIn('file', ba.check(dict(conf, text_filename='bake.txt')))
        self.assertIn('file', ba.check(dict(conf, text_filename=self.outside)))
        self.assertIn('file', ba.check(dict(conf, text_filename='')))


class PlannerTest(_Dir):
    def test_l6_03_tasker_skips_bad_file(self):
        with mock.patch.object(PT, 'POPT_CFG', SwitchCfg()):
            core = mock.Mock()
            core.get_all_port_ids.return_value = [0]
            core.api.get_dx_mode.return_value = None
            tasker = PT.PoPTSchedule_Tasker(core)
            with mock.patch.object(PT, 'BeaconTask') as bt:
                bad = dict(beacon(1), typ='File', text_filename=self.outside)
                self.assertEqual(tasker._start_BeaconTask(bad), PT.REASON_BAD_FILE)
                bt.assert_not_called()
                self.assertIsNone(tasker._start_BeaconTask(dict(bad, text_filename='bake.txt')))
                bt.assert_called_once()
            self.assertEqual(tasker._manual_result(PT.TASK_TYP_BEACON, PT.REASON_BAD_FILE, 'gate'),
                             (PT.SKIPPED, 'bad_file'))


class ChooserTest(_Dir):
    def _win(self):
        from gui.settings import guiBeaconSettings as gbs
        var = SimpleNamespace(value='', set=lambda v: setattr(var, 'value', v), get=lambda: var.value)
        win = SimpleNamespace(be_txt_filename_var=var, beacon={'text_filename': '', 'text': ''},
                              _root_win=None, _getTabStr=lambda k: k, b_text_ent=mock.Mock(),
                              _b_text_bg_color='white', _update_byte_c_var_fm_text=lambda: None)
        return gbs, win

    def test_l6_04_chooser_refuses_outside(self):
        gbs, win = self._win()
        with mock.patch.object(gbs, 'BEACON_DIR', self.bdir), \
                mock.patch.object(gbs.fd, 'askopenfilenames', return_value=(self.outside,)), \
                mock.patch.object(gbs.messagebox, 'showwarning') as warn:
            gbs.BeaconTab._select_files(win)
        warn.assert_called_once()
        self.assertEqual(warn.call_args[0][1], 'pl_be_file_outside')
        self.assertEqual(win.beacon['text_filename'], '')

    def test_l6_05_chooser_stores_relative_name(self):
        gbs, win = self._win()
        with mock.patch.object(gbs, 'BEACON_DIR', self.bdir), \
                mock.patch.object(gbs.fd, 'askopenfilenames', return_value=(self.inside,)), \
                mock.patch.object(gbs.messagebox, 'showwarning') as warn:
            gbs.BeaconTab._select_files(win)
        warn.assert_not_called()
        self.assertEqual((win.beacon['text_filename'], win.beacon['text']), ('bake.txt', 'MD1XXX Bake'))


if __name__ == '__main__':
    unittest.main()
