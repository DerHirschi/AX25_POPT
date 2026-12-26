"""L6 (gap audit R42 part 2): a beacon file outside data/beacon is never sent. The chooser refuses it with a
hint, the planner shows SKIPPED 'bad_file' instead of OK, beacon_api.check names it. R58: the page's list and
preview come from the core (beacon.files / beacon.file_preview). Calls are inventions."""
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
    """ R58 (CONFIG-87 C2): the page chooses from beacon.files and previews with beacon.file_preview (the core's
    data/beacon); before, a file dialog of the GUI's computer and an unchecked preview of a typed path """

    def _win(self, name=''):
        import schedule.beacon_ui_port  # noqa: F401  (registers beacon.*)
        from gui.settings import guiBeaconSettings as gbs
        var = SimpleNamespace(value=name, set=lambda v: setattr(var, 'value', v), get=lambda: var.value)
        win = SimpleNamespace(be_txt_filename_var=var, beacon={'text_filename': '', 'text': ''},
                              _root_win=None, _getTabStr=lambda k: k, b_text_ent=mock.Mock(),
                              _be_txt_filename=mock.Mock(), _b_text_bg_color='white',
                              _update_byte_c_var_fm_text=lambda: None)
        win._fill_file_list = lambda: gbs.BeaconTab._fill_file_list(win)
        win._on_file_chosen = lambda _e=None: gbs.BeaconTab._on_file_chosen(win)
        return gbs, win

    def _core_query(self):
        """ core_link.query answered by the core's own handlers """
        from core.ui_port import QUERIES
        return mock.patch('gui.settings.core_link.query',
                          side_effect=lambda _win, query, **args: QUERIES[query].fnc(None, **args))

    def test_l6_04_chooser_refuses_outside(self):
        for name in (self.outside, '../elsewhere.txt', '/etc/passwd'):
            with self.subTest(name=name):
                gbs, win = self._win(name)
                with self._core_query(), mock.patch.object(gbs.messagebox, 'showwarning') as warn:
                    gbs.BeaconTab._on_file_chosen(win)
                warn.assert_called_once()
                self.assertEqual(warn.call_args[0][1], 'pl_be_file_outside')
                self.assertEqual((win.beacon['text_filename'], win.beacon['text']), ('', ''))
                win.b_text_ent.insert.assert_not_called()          # nothing of the file shown

    def test_l6_05_chooser_stores_relative_name(self):
        gbs, win = self._win('bake.txt')
        with self._core_query(), mock.patch.object(gbs.messagebox, 'showwarning') as warn:
            gbs.BeaconTab._on_file_chosen(win)
        warn.assert_not_called()
        self.assertEqual((win.beacon['text_filename'], win.beacon['text']), ('bake.txt', 'MD1XXX Bake'))

    def test_list_only_files_of_data_beacon(self):
        from schedule import beacon_ui_port as bup
        os.makedirs(os.path.join(self.bdir, 'sub'))
        with open(os.path.join(self.bdir, 'zwei.txt'), 'w', encoding='utf-8') as f:
            f.write('x')
        if hasattr(os, 'symlink'):
            try:
                os.symlink(self.outside, os.path.join(self.bdir, 'link.txt'))      # leads out: not listed
            except OSError:
                pass
        self.assertEqual(bup.beacon_files(), ['bake.txt', 'zwei.txt'])
        gbs, win = self._win()
        with self._core_query():
            gbs.BeaconTab._reload_files(win)
        win._be_txt_filename.configure.assert_called_with(values=['', 'bake.txt', 'zwei.txt'])
        with mock.patch.object(BT, 'BEACON_DIR', os.path.join(self.tmp, 'none')):
            self.assertEqual(bup.beacon_files(), [])                                # no folder: none, none made
        self.assertFalse(os.path.exists(os.path.join(self.tmp, 'none')))

    def test_preview_capped_and_without_core(self):
        from schedule import beacon_ui_port as bup
        with open(os.path.join(self.bdir, 'lang.txt'), 'w', encoding='utf-8') as f:
            f.write('A' * 10000)
        answer = bup.file_preview('lang.txt')
        self.assertEqual((len(answer['text']), answer['inside']), (bup.PREVIEW_CHARS, True))
        self.assertEqual(bup.file_preview('fehlt.txt')['text'], '')              # inside, not there: no text
        os.makedirs(os.path.join(self.bdir, 'ordner'))
        self.assertEqual(bup.file_preview('ordner')['problem'], 'not a file')
        if hasattr(os, 'mkfifo'):                       # SECURITY>CONFIG-37: a FIFO would block open()
            os.mkfifo(os.path.join(self.bdir, 'fifo.txt'))
            self.assertEqual(bup.file_preview('fifo.txt'), {'text': '', 'inside': True, 'problem': 'not a file'})
        gbs, win = self._win('bake.txt')
        with mock.patch('gui.settings.core_link.query', return_value=None), \
                mock.patch.object(gbs.messagebox, 'showwarning') as warn:        # counter-check: no core
            gbs.BeaconTab._on_file_chosen(win)
        warn.assert_not_called()
        self.assertEqual(win.beacon['text_filename'], '')

    def test_admin_local_only(self):
        import schedule.beacon_ui_port  # noqa: F401  (registers the queries; alone, nothing else did)
        from core.ui_port import LocalClient, NetSession, QUERIES, QueryRefused
        from test_ui_port_s2_facade import fake_core
        core = fake_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        for name, args in (('beacon.files', {}), ('beacon.file_preview', {'name': 'bake.txt'})):
            with self.subTest(name):
                self.assertEqual((QUERIES[name].role, QUERIES[name].local_only), ('admin', True))
                with self.assertRaises(QueryRefused):
                    LocalClient(core, role='operator').query(name, **args)           # role too low
                with self.assertRaises(QueryRefused):
                    NetSession(core, 'operator').query(name, **args)                 # local only (admin: S4)


if __name__ == '__main__':
    unittest.main()
