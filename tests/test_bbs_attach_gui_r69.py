"""R69 KOORDINATION>BBS-160: what the attachment window of the GUI (GUI-200) asks the core.

- bbs.attach_plan(sizes, zip, typ): parts, too_big, minutes_1200 of bbs_attach.estimate - the parts and the mail
  text as sevenplus.encode gives them for one file, an upper bound for several files (pack()); the bulletin limits;
  bad sizes refused;
- bbs.compose_cfg: attach_on and attach_types (['P', 'B'] when the sysop allows bulletin files);
- bbs.attach_pending: missing (part numbers) and expires (epoch).
Fake core, temp folders, no Tk. Inventions only (MD<n>xxx).
"""
import os
import unittest

from bbs import bbs_7plus_rx as rx
from bbs import bbs_attach as attach
from bbs import bbs_ui_port_msg  # noqa: F401  (bbs.compose_cfg)
from core.ui_port import QUERIES, LocalClient, NetSession, QueryRefused
from core.ui_port.plain import thaw
from fnc import sevenplus
from test_bbs_ui_port import World
from test_ui_port_s2_facade import tasker_round


def data(n):
    return bytes((i * 13 + 5) % 251 for i in range(n))


class Estimate(unittest.TestCase):
    def test_one_file_as_sevenplus_encodes_it(self):
        for n in (1, 62, 63, 8556, 8557, 20000, 100000, attach.MAX_FILE):
            with self.subTest(n):
                parts = sevenplus.encode(data(n), 'logbook.bin')
                got = attach.estimate([n])
                self.assertEqual(got['parts'], len(parts))
                text = sum(len(p) for p in parts)
                self.assertEqual(got['minutes_1200'], -(-text // (attach.BPS_1200 * 60)))
                self.assertFalse(got['too_big'])

    def test_several_files_an_upper_bound_of_pack(self):
        files = [(f'f{i}.bin', os.urandom(n)) for i, n in enumerate((30000, 1, 9000, 0))]
        name, packed = attach.pack(files)
        got = attach.estimate([len(d) for _n, d in files])
        self.assertGreaterEqual(got['bytes'], len(packed))
        self.assertGreaterEqual(got['parts'], len(attach.plan(packed, name)))
        self.assertLess(got['bytes'], len(packed) + 400)

    def test_too_big(self):
        self.assertTrue(attach.estimate([attach.MAX_FILE + 1])['too_big'])
        self.assertTrue(attach.estimate([0])['too_big'])
        self.assertTrue(attach.estimate([attach.MAX_FILE // 2] * 3)['too_big'])
        self.assertFalse(attach.estimate([attach.MAX_FILE])['too_big'])

    def test_bulletin_limits(self):
        self.assertTrue(attach.estimate([65 * 1024], typ='B')['too_big'])            # default 64 kB
        self.assertFalse(attach.estimate([65 * 1024], typ='P')['too_big'])
        self.assertFalse(attach.estimate([65 * 1024], typ='B', pms_cfg={'attach_bl_max_kb': 100,
                                                                         'attach_bl_max_parts': 20})['too_big'])
        self.assertTrue(attach.estimate([60 * 1024], typ='B', pms_cfg={'attach_bl_max_parts': 2})['too_big'])

    def test_bad_sizes(self):
        for sizes in ([], [-1], ['12'], [True], [1.5], [1] * (attach.MAX_FILES + 1), 12):
            with self.subTest(sizes), self.assertRaises(ValueError):
                attach.estimate(sizes)


class Facade(unittest.TestCase):
    def setUp(self):
        self.world = World(self)
        self.world.bbs.get_pms_cfg = lambda: {'attach_bl': True, 'attach_bl_max_kb': 10, 'attach_bl_day_max': 2}
        self.client = LocalClient(self.world.core, role='operator')

    def q(self, name, **kw):
        return thaw(self.client.query(name, **kw))

    def test_plan(self):
        got = self.q('bbs.attach_plan', sizes=[20000])
        self.assertEqual((got['parts'], got['too_big']), (3, False))
        self.assertTrue(self.q('bbs.attach_plan', sizes=[20000], typ='B')['too_big'])     # the sysop's 10 kB
        with self.assertRaises(Exception):
            self.q('bbs.attach_plan', sizes=[20000], typ='X')

    def test_plan_with_the_bbs_off(self):
        self.world.core.get_bbs = lambda: None
        self.assertFalse(self.q('bbs.attach_plan', sizes=[100])['too_big'])

    def test_operator_local_only(self):
        entry = QUERIES['bbs.attach_plan']
        self.assertEqual((entry.role, entry.local_only), ('operator', True))
        with self.assertRaises(QueryRefused):       # local only below admin (a network admin: S4 core_only)
            NetSession(self.world.core, 'operator').query('bbs.attach_plan', sizes=[1])

    def test_compose_cfg_attach_types(self):
        got = self.q('bbs.compose_cfg')
        self.assertEqual((got['attach_on'], got['attach_types']), (True, ['P', 'B']))
        self.world.bbs.get_pms_cfg = lambda: {'attach_bl': True, 'attach_bl_day_max': 0}  # no bulletin files
        self.assertEqual(self.q('bbs.compose_cfg')['attach_types'], ['P'])
        for off in ({}, {'attach_bl': False, 'attach_bl_day_max': 5}, {'attach_bl': 1}):   # R69 BBS-168: off
            self.world.bbs.get_pms_cfg = lambda cfg=off: cfg
            self.assertEqual(self.q('bbs.compose_cfg')['attach_types'], ['P'], off)
        self.world.core.get_bbs = lambda: None
        got = self.q('bbs.compose_cfg')
        self.assertEqual((got['attach_on'], got['attach_types']), (False, []))

    def test_pending_missing_and_expires(self):
        self.world.feed(count=1)                        # part 1 of all
        tasker_round(self.world.core)
        [row] = self.q('bbs.attach_pending')
        self.assertEqual(row['missing'], list(range(2, row['total'] + 1)))
        self.assertGreater(row['total'], 2)
        self.assertEqual(row['expires'], row['first'] + rx.KEEP_DAYS * 86400)


if __name__ == '__main__':
    unittest.main()
