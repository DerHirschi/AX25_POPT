"""PRIO 98 (fern_gui.md 5.2a, KOORDINATION order R70 b): a config save over the net whose end got lost (job_done with
unknown, core/ui_port/call_book.RESULT_UNKNOWN) or that got no answer in cfg_write.WAIT_S is no failure: the settings
window says "result unknown, loaded again", the mirror forgets those areas and the pages are built again from the
core's state; a dialog over one area (CoreCfgArea) reads the area again and says so. A refusal stays a refusal.
Calls MD<n>xxx. Tk-free."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from types import SimpleNamespace
from unittest import mock

from core.ui_port.call_book import RESULT_UNKNOWN
from cfg import cfg_mirror as M
from gui.settings import cfg_write as W
from test_cfg_mirror_tx import Base, FakeClient


class TestWatch(Base):
    def watch(self, events=(), wait_s=None):
        client = FakeClient()
        polls = []
        widget = SimpleNamespace(after=lambda ms, fn, *a: polls.append(fn))
        mirror = M.CfgMirror(client=client, cfg=self.cfg)
        mirror.drop = mock.Mock(wraps=mirror.drop)
        with mirror.transaction() as tx:
            tx.set_digi_CFG({'MD1XYZ': self.cfg.get_digi_default_CFG()})
        got = []
        tx.on_done(got.append)
        with mock.patch.object(W, 'WAIT_S', 15.0 if wait_s is None else wait_s):
            W.CfgJobWatch(widget, tx)
            if events:
                client.subs[0].queue.extend(events)
            while polls and not got:
                polls.pop()()
        return got, mirror

    def test_lost_answer_is_unknown_and_forgotten(self):
        # the flag counts, not the text (a client may word it its own way)
        got, mirror = self.watch([('job_done', {'id': 1, 'ok': False, 'error': 'lost', 'unknown': True})])
        self.assertEqual(got, [[('digi_cfg', RESULT_UNKNOWN)]])
        mirror.drop.assert_any_call('digi_cfg')

    def test_no_answer_in_time_is_unknown(self):
        got, mirror = self.watch(wait_s=0.0)
        self.assertEqual(got, [[('digi_cfg', RESULT_UNKNOWN)]])
        mirror.drop.assert_any_call('digi_cfg')

    def test_a_refusal_stays_a_refusal(self):
        got, mirror = self.watch([('job_done', {'id': 1, 'ok': False, 'error': 'StaleVersion: digi_cfg'})])
        self.assertEqual(got, [[('digi_cfg', 'StaleVersion: digi_cfg')]])
        mirror.drop.assert_not_called()

    def test_unknown_of(self):
        failed = [('a', RESULT_UNKNOWN), ('b', 'StaleVersion: b'), ('a', RESULT_UNKNOWN), ('c+d', RESULT_UNKNOWN)]
        self.assertEqual(W.unknown_of(failed), ['a', 'c+d'])
        self.assertEqual(W.unknown_of(None), [])


class TestSettingsWindow(unittest.TestCase):
    def after_saved(self, failed, reinit_tr=False):
        from gui.settings.guiSettingsMain import SettingsMain
        said = []
        side = SimpleNamespace(update_mon_port_id=mock.Mock())
        root = SimpleNamespace(sysMsg_to_monitor=said.append, set_text_tags=mock.Mock(), tabbed_sideFrame=side)
        win = SimpleNamespace(_lang=1, _reinit_tabs=mock.Mock(), winfo_exists=lambda: True, _root_win=root)
        SettingsMain._after_saved(win, failed, reinit_tr, False)
        return win, said

    def test_unknown_says_so_and_builds_the_pages_again(self):
        from fnc.str_fnc import get_strTab
        win, said = self.after_saved([('digi_cfg', RESULT_UNKNOWN)])
        self.assertEqual(said, [get_strTab('cfg_result_unknown', 1).format('digi_cfg')])
        self.assertNotIn('invalid', said[0])
        win._reinit_tabs.assert_called_once_with()

    def test_refused_and_unknown_apart(self):
        from fnc.str_fnc import get_strTab
        win, said = self.after_saved([('stat_cfgs', 'StaleVersion: x'), ('digi_cfg', RESULT_UNKNOWN)])
        self.assertEqual(said, [get_strTab('cfg_settings_not_saved', 1).format('stat_cfgs'),
                                get_strTab('cfg_result_unknown', 1).format('digi_cfg')])

    def test_refused_only_no_rebuild(self):
        win, said = self.after_saved([('stat_cfgs', 'StaleVersion: x')])
        win._reinit_tabs.assert_not_called()
        self.assertEqual(len(said), 1)


class TestRatchet(unittest.TestCase):
    def test_not_saved_text_only_where_unknown_is_sorted_out(self):
        """ 'invalid input, not saved' is said only where unknown results are taken out first """
        import os
        import re
        root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'gui')
        users = []
        for base, _dirs, names in os.walk(root):
            for name in names:
                if name.endswith('.py'):
                    path = os.path.join(base, name)
                    with open(path, encoding='utf-8') as f:
                        text = f.read()
                    if re.search(r"'cfg_settings_not_saved'", text):
                        users.append((os.path.relpath(path, root), 'unknown_of(' in text))
        # the BBS settings say it for their own input errors only (validation before saving, _show_errors)
        users.remove((os.path.join('bbs_gui', 'bbs_settings', 'guiBBS_Settings_Main.py'), False))
        self.assertEqual(users, [(os.path.join('settings', 'guiSettingsMain.py'), True)])


class TestAreaDialog(unittest.TestCase):
    def test_area_reads_again_when_unknown(self):
        from gui.guiMain import core_cfg_area as A
        area = A.CoreCfgArea(SimpleNamespace(), 'stat_compaction')
        area.version, area.value, area.error = 3, {'x': 1}, ''
        reads, done = [], []
        area.read = lambda cb=None: reads.append(cb) or cb(True)
        with mock.patch.object(A.ui_access, 'core_call_then_try', lambda owner, name, answer, **kw: (answer(
                False, RESULT_UNKNOWN) or 7, '')):                   # R71: with the reason
            area.save({'x': 2}, lambda *a: done.append(a))
        self.assertEqual((len(reads), done), (1, [(False, RESULT_UNKNOWN)]))

    def test_dialog_text(self):
        from fnc.str_fnc import get_strTab
        from gui.guiMain.core_cfg_area import unknown_text
        self.assertEqual(unknown_text(lambda k: get_strTab(k, 1), 'stat_compaction', RESULT_UNKNOWN),
                         get_strTab('cfg_result_unknown', 1).format('stat_compaction'))
        self.assertEqual(unknown_text(None, 'a', RESULT_UNKNOWN), RESULT_UNKNOWN)


if __name__ == '__main__':
    unittest.main()
