""" PRIO 185 SWAP S3 / SECURITY>BBS-144 b): one audit line per save that changes swap_tab - counts before / after and
the numbers of the added, changed and removed rules, never a call, a pattern or a target; on every save way
(BBS.apply_cfg: GUI, bbs.cfg_apply); a refused save writes none; an audit fault never breaks the save. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import unittest
from unittest import mock

from bbs import bbs_swap as sw
from test_bbs_share_audit_r82 import base_cfg

R1 = dict(sw.getNew_BBS_SWAP_cfg(), to_call='MD5XYZ', new_to='MD6AAA')
R2 = dict(sw.getNew_BBS_SWAP_cfg(), via='MD4BBS', new_via='MD4BBS.#SAA.DEU.EU')
R3 = dict(sw.getNew_BBS_SWAP_cfg(), to_call='ALLE', via='DL', new_via='DEU')


def lines(sec):
    return [c.kwargs for c in sec.audit.call_args_list if c.args == ('bbs', 'swap_tab_set')]


class TestChanges(unittest.TestCase):
    def test_numbers(self):
        self.assertIsNone(sw.changes({'swap_tab': [R1]}, {'swap_tab': [R1]}))
        self.assertIsNone(sw.changes({}, {'swap_tab': []}))
        self.assertEqual(sw.changes({}, {'swap_tab': [R1, R2]}), (0, 2, [1, 2], [], []))
        self.assertEqual(sw.changes({'swap_tab': [R1, R2]}, {'swap_tab': [R1]}), (2, 1, [], [], [2]))
        # one replaced: the count stays, the line still shows it
        self.assertEqual(sw.changes({'swap_tab': [R1, R2]}, {'swap_tab': [R1, R3]}), (2, 2, [], [2], []))
        self.assertEqual(sw.changes({'swap_tab': 'x'}, {'swap_tab': [R1]}), (0, 1, [1], [], []))


class TestAuditLine(unittest.TestCase):
    def setUp(self):
        self.sec = mock.Mock()
        p = mock.patch('core.security.get_security', return_value=self.sec)
        p.start()
        self.addCleanup(p.stop)

    def test_no_values_in_the_line(self):
        self.assertTrue(sw.audit({'swap_tab': [R1]}, {'swap_tab': [R3, R2]}, 'bbs.cfg_apply'))
        line = lines(self.sec)[0]
        self.assertEqual(line, dict(by='system', before=1, after=2, added=[2], changed=[1], removed=[],
                                    way='bbs.cfg_apply'))
        text = repr(self.sec.audit.call_args_list)
        for value in ('MD5XYZ', 'MD6AAA', 'MD4BBS', 'ALLE', 'DEU', 'DL'):
            self.assertNotIn(value, text)

    def test_unchanged_no_line(self):
        self.assertFalse(sw.audit({'swap_tab': [R1]}, {'swap_tab': [R1]}, 'w'))
        self.assertEqual(lines(self.sec), [])

    def test_many_numbers_are_cut(self):
        sw.audit({}, {'swap_tab': [R1] * 30}, 'w')
        added = lines(self.sec)[0]['added']
        self.assertEqual(len(added), sw.AUDIT_NUMBERS_MAX + 1)
        self.assertEqual(added[-1], '+10')

    def test_a_fault_never_raises(self):
        self.sec.audit.side_effect = RuntimeError('x')
        with self.assertLogs('BBS', level='WARNING'):
            self.assertFalse(sw.audit({}, {'swap_tab': [R1]}, 'w'))


class TestApplyCfg(unittest.TestCase):
    def setUp(self):
        self.sec = mock.Mock()
        p = mock.patch('core.security.get_security', return_value=self.sec)
        p.start()
        self.addCleanup(p.stop)
        from test_bbs_apply_cfg import FakeCfg, bare_bbs
        self.fake = FakeCfg(base_cfg())
        p = mock.patch('bbs.bbs_main.POPT_CFG', self.fake)
        p.start()
        self.addCleanup(p.stop)
        self.box = bare_bbs()
        self.box.set_pms_cfg = lambda: None

    def test_save_writes_the_line(self):
        new = self.fake.get_BBS_cfg()
        new['swap_tab'] = [R1, R2]
        self.assertTrue(self.box.apply_cfg(new, way='bbs.cfg_apply')[0])
        self.assertEqual(lines(self.sec), [dict(by='system', before=0, after=2, added=[1, 2], changed=[],
                                                removed=[], way='bbs.cfg_apply')])

    def test_refused_save_no_line(self):
        new = self.fake.get_BBS_cfg()
        new['swap_tab'] = [dict(R1, to_call='*')]                   # invalid rule: nothing is saved
        ok, errors, _pending = self.box.apply_cfg(new)
        self.assertFalse(ok)
        self.assertIn('swap_tab.0', [e[0] for e in errors])
        self.assertEqual(lines(self.sec), [])


if __name__ == '__main__':
    unittest.main()
