"""R62b BBS-146: bbs.passive_stats, the counters of the passive forward over the facade (bbs/bbs_ui_port_settings.py),
and the passive tab reading them through ui_access instead of importing bbs.bbs_passive_fwd.

Checks: admin, memory (not slow), local only; only int values of rx_/drop_ keys, at most STATS_MAX_KEYS; the tab
gets {} without an answer. No DB, no Tk window. MD<n>xxx only.
"""
import types
import unittest
from unittest import mock

from bbs import bbs_ui_port_settings as port
from bbs_settings_link import DirectLink
from core.ui_port import QUERIES

STATS = {'rx_pn': 3, 'rx_bl': 2, 'drop_gap': 1, 'other': 9, 'rx_flag': True, 'drop_text': 'x'}


class TestPassiveStatsQuery(unittest.TestCase):
    def setUp(self):
        self.link = DirectLink(mock.MagicMock())

    def ask(self):
        with mock.patch('bbs.bbs_passive_fwd.PassiveForward.stats', return_value=dict(STATS)):
            return self.link.query_then('bbs.passive_stats').poll()

    def test_registered(self):
        q = QUERIES['bbs.passive_stats']
        self.assertEqual((q.role, q.slow, q.local_only), ('admin', False, True))

    def test_only_counters(self):
        self.assertEqual(self.ask(), ('ok', {'drop_gap': 1, 'rx_bl': 2, 'rx_pn': 3}))

    def test_at_most_max_keys(self):
        many = {f'rx_{i:03d}': i for i in range(port.STATS_MAX_KEYS + 10)}
        with mock.patch('bbs.bbs_passive_fwd.PassiveForward.stats', return_value=many):
            kind, out = self.link.query_then('bbs.passive_stats').poll()
        self.assertEqual((kind, len(out)), ('ok', port.STATS_MAX_KEYS))

    def test_real_counters(self):
        from bbs import bbs_passive_fwd as pf
        before = self.link.query_then('bbs.passive_stats').poll()[1].get('drop_r62test', 0)
        pf._STATS.add('drop_r62test')
        self.assertEqual(self.link.query_then('bbs.passive_stats').poll()[1]['drop_r62test'], before + 1)


class TestPassiveTab(unittest.TestCase):
    def test_tab_reads_over_the_facade(self):
        from gui.bbs_gui.bbs_settings import guiBBS_Passive_Settings as tab
        fake = types.SimpleNamespace(_root_win=object())
        with mock.patch.object(tab.ui_access, 'core_query', return_value={'rx_pn': 1}) as q:
            self.assertEqual(tab.BBSPassiveFwdSettings.passive_stats(fake), {'rx_pn': 1})
        q.assert_called_once_with(fake._root_win, 'bbs.passive_stats')
        with mock.patch.object(tab.ui_access, 'core_query', return_value=None):
            self.assertEqual(tab.BBSPassiveFwdSettings.passive_stats(fake), {})

    def test_no_runtime_import(self):
        import ast
        with open(tab_path(), encoding='utf-8') as f:
            tree = ast.parse(f.read())
        mods = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        mods |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        self.assertNotIn('bbs.bbs_passive_fwd', mods)


def tab_path():
    import os
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        'gui', 'bbs_gui', 'bbs_settings', 'guiBBS_Passive_Settings.py')


if __name__ == '__main__':
    unittest.main()
