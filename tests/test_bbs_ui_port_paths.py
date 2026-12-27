"""KOORDINATION>BBS-116: bbs.fwd_paths (bbs/bbs_ui_port_paths.py), the forward path plot's read of the learned
paths. Checks: the area contract; rows as plain wire data with lastUpdate as epoch (local time), newest first, cut at
PATHS_MAX / NODES_MAX with more=True; the own call from the PMS config; BBS off / no DB fail without a trace.
Fake core, fake DB, no Tk. Calls invented (MD<n>xxx); TZ fixed so the epoch is checked exactly."""
import os
import time
import unittest
from unittest import mock

from bbs import bbs_ui_port_paths as port
from core.ui_port import QUERIES
from core.ui_port.plain import thaw
from bbs_facade_world import FacadeWorld
from ui_port_area_check import AreaContract

PATH_1 = ('MD2BBS>MD3BBS', 'MD3BBS', 'MD2BBS', 2, '#BY', 'DEU', 'EU', '', '', '', '2026-12-20 10:00:00')
PATH_2 = ('MD4BBS', 'MD4BBS', 'MD4BBS', 1, '#SAA', 'DEU', 'EU', None, None, None, '2026-12-24 17:30:00')
NODE_1 = ('MD3BBS', 'MD3BBS.#BY.DEU.EU', '#BY', 'DEU', 'EU', '', '', '', 'JN58AA', '2026-12-24 17:30:00')


class FakeDb:
    def __init__(self, paths=(PATH_1, PATH_2), nodes=(NODE_1,)):
        self.paths, self.nodes = list(paths), list(nodes)

    def bbs_get_fwdPaths(self):
        return self.paths

    def fwd_node_get(self):
        return self.nodes


def bbs_mock(db=None):
    bbs = mock.MagicMock()
    bbs.get_db.return_value = FakeDb() if db is None else db
    bbs.get_pms_cfg.return_value = {'user': 'MD1BBS'}
    bbs.get_fwd_net.return_value = {'own': 'MD1BBS', 'days': 30, 'more': False, 'nodes': [], 'edges': [],
                                    'origins': [], 'partners': {}}     # R70 bbs.fwd_net, same module
    bbs.route_why_box.return_value = {'at': 'MD3BBS.#BY.DEU.EU', 'box': 'MD3BBS', 'kind': 'pn',  # R71
                                      'partner': '', 'reason': 'no_route', 'refused': '', 'steps': [],
                                      'alternatives': [], 'blocked': []}
    return bbs


class World(FacadeWorld):
    def __init__(self, test, bbs):
        super().__init__(test, bbs, role='operator')
        self.seen = []
        self.sub = self.client.subscribe(lambda kind, fields: self.seen.append(dict(fields)), kinds={'job_done'})

    def ask(self):
        job = self.client.query('bbs.fwd_paths')
        assert isinstance(job, int) and job > 0, job
        self.pump()
        self.sub.drain()
        [got] = [f for f in self.seen if f['id'] == job]
        return got


class TestBbsUiPortPathsContract(AreaContract, unittest.TestCase):
    MODULE = 'bbs.bbs_ui_port_paths'
    AREA = 'bbs'
    SAMPLE_ARGS = {'address': 'MD3BBS'}

    def make_core(self):
        core = FacadeWorld(self, bbs_mock(), role='admin').core
        del core.ui_jobs._ensure_worker         # the real worker: the slow query ends with its job_done
        return core


class TestFwdPaths(unittest.TestCase):
    def setUp(self):
        old = os.environ.get('TZ')
        os.environ['TZ'] = 'Europe/Berlin'
        time.tzset()

        def back():
            if old is None:
                os.environ.pop('TZ', None)
            else:
                os.environ['TZ'] = old
            time.tzset()
        self.addCleanup(back)

    def test_registered_slow_operator_local(self):
        q = QUERIES['bbs.fwd_paths']
        self.assertEqual((q.role, q.slow, q.local_only), ('operator', True, True))

    def test_rows_plain_newest_first_epoch_local(self):
        got = World(self, bbs_mock()).ask()
        self.assertTrue(got['ok'], got)
        res = thaw(got['result'])
        self.assertEqual(res['own'], 'MD1BBS')
        self.assertFalse(res['more'])
        self.assertEqual([p[1] for p in res['paths']], ['MD4BBS', 'MD3BBS'])      # newest first
        newest = res['paths'][0]
        self.assertEqual(newest[:10], ['MD4BBS', 'MD4BBS', 'MD4BBS', 1, '#SAA', 'DEU', 'EU', '', '', ''])
        self.assertEqual(newest[10], 1798129800.0)          # 2026-12-24 17:30 local (CET) = 16:30 UTC
        self.assertEqual(res['nodes'], [['MD3BBS', 'MD3BBS.#BY.DEU.EU', '#BY', 'DEU', 'EU', '', '', '', 'JN58AA',
                                         1798129800.0]])

    def test_bad_time_and_hops_do_not_break_the_answer(self):
        db = FakeDb(paths=[('MD2BBS', 'MD2BBS', 'MD2BBS', 'x', '', '', '', '', '', '', 'gestern')], nodes=[])
        res = thaw(World(self, bbs_mock(db)).ask()['result'])
        self.assertEqual(res['paths'][0][3], 0)
        self.assertIsNone(res['paths'][0][10])

    def test_cut_with_more(self):
        db = FakeDb(paths=[(f'MD{i % 9 + 1}X{i}', f'MD{i % 9 + 1}X{i}', 'MD2BBS', 1, '', '', '', '', '', '',
                            '2026-12-24 17:30:00') for i in range(port.PATHS_MAX + 5)], nodes=[])
        res = thaw(World(self, bbs_mock(db)).ask()['result'])
        self.assertEqual(len(res['paths']), port.PATHS_MAX)
        self.assertTrue(res['more'])

    def test_bbs_off_and_no_db_fail_with_a_reason(self):
        world = World(self, bbs_mock())
        world.bbs = None
        got = world.ask()
        self.assertEqual((got['ok'], got['error']), (False, port.OFF))
        bbs = bbs_mock()
        bbs.get_db.return_value = None
        got = World(self, bbs).ask()
        self.assertEqual((got['ok'], got['error']), (False, port.NO_DB))
        self.assertIsNone(got.get('result'))


if __name__ == '__main__':
    unittest.main()
