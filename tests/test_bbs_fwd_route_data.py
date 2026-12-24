"""PRIO 87 route audit (STATISTIK>BBS-8): bbs/fwd_route_data.build via BBS.get_fwd_route_data.
A BBS built without __init__ with a fake DB; invented calls (MD<n>xxx)."""
import cli  # noqa: F401  (import order)
import time
import unittest
from unittest.mock import MagicMock

from bbs.bbs_main import BBS
from bbs.bbs_status import BBSStatus
from core.statistics.hourly import HourlyCounters
from tests import test_bbs_fwd_window as fwt     # module import: its Box tests are not collected twice
from tests.log_assert import assert_no_logs

NOW = 1_800_000_000.0


class FakeDB:
    def __init__(self, paths=(), nodes=()):
        self.paths, self.nodes = list(paths), list(nodes)
        self.writes = []

    def bbs_get_fwdPaths(self):
        return list(self.paths)

    def fwd_node_get(self):
        return list(self.nodes)

    def __getattr__(self, name):            # any other DB call is a write or a surprise: recorded, refused
        def call(*args, **kwargs):
            self.writes.append(name)
            raise AssertionError(f'unexpected DB call {name}')
        return call


def path_row(path, dest, regions=('#HH', 'DEU', 'EU'), seen='2026-12-20 10:00:00'):
    regs = list(regions) + [''] * (6 - len(regions))
    return (path, dest, path.split('>')[0], len(path.split('>'))) + tuple(regs) + (seen,)


def make_bbs(db=None, fwd_cfg=None, q_vars=None, own='MD1BBS'):
    bbs = BBS.__new__(BBS)
    bbs._db = db if db is not None else FakeDB()
    bbs._pms_cfg = {'user': own, 'regio': '#HH.DEU.EU'}
    bbs._fwd_cfg = fwd_cfg if fwd_cfg is not None else {'MD2BBS': {'dest_call': 'MD2BBS', 'port_id': 1}}
    bbs._fwd_BBS_q = q_vars or {}
    bbs._fwd_connections = []
    bbs._status = BBSStatus()
    bbs.fwd_hourly = HourlyCounters(clock=lambda: NOW - 3600)
    bbs._start_ts = NOW - 7200
    bbs._fwd_q_seen = {}
    return bbs


class TestPaths(unittest.TestCase):
    def test_paths_neighbour_first_region_loop(self):
        db = FakeDB(paths=[path_row('MD2BBS>MD3BBS>MD5BBS', 'MD5BBS'), path_row('MD2BBS>MD1BBS>MD4BBS', 'MD4BBS'),
                           ('short',)])
        data = make_bbs(db).get_fwd_route_data(NOW)
        self.assertEqual(len(data['paths']), 2)
        first, second = data['paths']
        self.assertEqual(first['path'], ['MD2BBS', 'MD3BBS', 'MD5BBS'])
        self.assertEqual((first['dest'], first['region'], first['hops']), ('MD5BBS', '#HH.DEU.EU', 3))
        self.assertFalse(first['loop'])
        self.assertTrue(second['loop'])                 # own call in the path
        self.assertEqual(first['seen'], time.mktime((2026, 12, 20, 10, 0, 0, 0, 0, -1)))
        self.assertEqual(db.writes, [])

    def test_nodes(self):
        db = FakeDB(nodes=[('MD7NOD', 'MD7NOD.#BY.DEU.EU', 'BY', '', '', '', '', '', 'JN58', '2026-12-21 08:00:00')])
        nodes = make_bbs(db).get_fwd_route_data(NOW)['nodes']
        self.assertEqual([(n['node'], n['address']) for n in nodes], [('MD7NOD', 'MD7NOD.#BY.DEU.EU')])
        self.assertIsNotNone(nodes[0]['seen'])


class TestPartners(unittest.TestCase):
    def test_partner_fields(self):
        bbs = make_bbs(q_vars={'MD2BBS': {'bbs_fwd_q': {}, 'bbs_fwd_error_c': 2, 'bbs_fwd_timeout': 0}})
        st = bbs._status
        st.session_end('MD2BBS', NOW - 600, now=NOW - 500)              # clean
        st.note_error('MD2BBS', 'timeout', now=NOW - 300)
        st.session_end('MD2BBS', NOW - 400, now=NOW - 200)              # failed
        bbs.fwd_hourly.add('mail_pn_rx:MD2BBS', 2)
        bbs.fwd_hourly.add('mail_bl_rx:MD2BBS', 1)
        bbs.fwd_hourly.add('mail_bl_tx:MD2BBS', 1)
        bbs.fwd_hourly.add('mail_rx_no:MD2BBS', 7)          # 'have it' answers: no mails (STATISTIK>BBS-9)
        bbs.fwd_hourly.add('mail_tx_no:MD2BBS', 5)
        bbs.fwd_hourly.add('mail_pn_rx:MD9OTH', 4)          # another partner
        with assert_no_logs(self, 'PoPT', 'ERROR'):
            data = bbs.get_fwd_route_data(NOW)
        part = data['partners']['MD2BBS']
        self.assertTrue(part['configured'])
        self.assertEqual(part['port_id'], 1)
        self.assertEqual((part['runs'], part['aborts']), (2, 1))
        self.assertEqual(part['last_good'], NOW - 500)
        self.assertEqual(part['fail_since'], NOW - 300)
        self.assertEqual(part['last_ok'], False)
        self.assertEqual(part['errors'], 2)
        self.assertFalse(part['blocked'])
        self.assertEqual(part['mails_48h'], {'rx': 3, 'tx': 1})
        self.assertEqual(data['since_start'], NOW - 7200)
        self.assertEqual(data['own_call'], 'MD1BBS')

    def test_no_hourly_counters(self):
        bbs = make_bbs()
        del bbs.fwd_hourly
        self.assertEqual(bbs.get_fwd_route_data(NOW)['partners']['MD2BBS']['mails_48h'], {'rx': None, 'tx': None})

    def test_clean_session_clears_fail_since(self):
        st = BBSStatus()
        st.note_error('MD2BBS', 'x', now=10)
        self.assertEqual(st.fail_since('MD2BBS'), 10)
        st.session_end('MD2BBS', 20, now=30)
        self.assertIsNone(st.fail_since('MD2BBS'))
        self.assertEqual(st.last_good('MD2BBS'), 30)
        self.assertIsNone(st.last_good('MD9OTH'))

    def test_blocked_and_unconfigured(self):
        bbs = make_bbs(q_vars={'MD6BBS': {'bbs_fwd_q': {}}})
        bbs._status.block('MD2BBS')
        parts = bbs.get_fwd_route_data(NOW)['partners']
        self.assertTrue(parts['MD2BBS']['blocked'])
        self.assertFalse(parts['MD6BBS']['configured'])


class TestQueue(unittest.TestCase):
    def test_open_oldest_max_try(self):
        q = {'MD2BBS': {'bbs_fwd_q': {
            'B1': {'fwd_id': 'B1-MD2BBS', 'flag': 'F', 'trys': 2},
            'B2': {'fwd_id': 'B2-MD2BBS', 'flag': 'SW', 'trys': 5},
            'B3': {'fwd_id': 'B3-MD2BBS', 'flag': 'S+', 'trys': 9},         # done
            'B4': {'fwd_id': 'B4-MD2BBS', 'flag': 'H', 'trys': 7},          # partner holds it: not open
        }}}
        bbs = make_bbs(q_vars=q)
        bbs._fwd_q_seen = {'B1-MD2BBS': NOW - 50, 'B2-MD2BBS': NOW - 900, 'B3-MD2BBS': NOW - 5000}
        self.assertEqual(bbs.get_fwd_route_data(NOW)['queue']['MD2BBS'],
                         {'open': 2, 'oldest': NOW - 900, 'max_try': 5})

    def test_unseen_entry_oldest_none(self):
        q = {'MD2BBS': {'bbs_fwd_q': {'B1': {'fwd_id': 'B1-MD2BBS', 'flag': 'F'}}}}
        self.assertEqual(make_bbs(q_vars=q).get_fwd_route_data(NOW)['queue']['MD2BBS'],
                         {'open': 1, 'oldest': None, 'max_try': 0})


class TestFailClosed(unittest.TestCase):
    def test_db_error_empties_one_section(self):
        class Broken(FakeDB):
            def bbs_get_fwdPaths(self):
                raise RuntimeError('locked')
        bbs = make_bbs(Broken(nodes=[('MD7NOD', '', '', '', '', '', '', '', '', '2026-12-21 08:00:00')]))
        with self.assertLogs('PoPT', 'ERROR') as logs:
            data = bbs.get_fwd_route_data(NOW)
        self.assertEqual(data['paths'], [])
        self.assertEqual(len(data['nodes']), 1)
        self.assertIn('MD2BBS', data['partners'])
        self.assertNotIn('locked', ''.join(logs.output))

    def test_no_db(self):
        bbs = make_bbs()
        bbs._db = None
        data = bbs.get_fwd_route_data(NOW)
        self.assertEqual((data['paths'], data['nodes']), ([], []))

    def test_now_optional(self):
        self.assertGreater(make_bbs().get_fwd_route_data()['ts'], NOW - 10 ** 9)


class TestFirstSeen(unittest.TestCase):
    def test_bare_bbs_has_no_start(self):
        bbs = BBS.__new__(BBS)
        self.assertIsNone(bbs.get_start_ts())
        self.assertIsNone(bbs.get_fwd_q_first_seen('X'))


class TestQueueFirstSeen(unittest.TestCase):
    """ _build_new_fwd_Q_task notes the first sight of an entry and forgets it once the DB no longer has it """
    at, run_at = fwt.Box.at, fwt.Box.run_at

    def setUp(self):
        fwt.Box.setUp(self)
        self.q = self.bbs._fwd_BBS_q['MD2BBS']
        self.q['bbs_fwd_q'] = {}
        self.bbs._pms_cfg['bin_mode'] = True
        self.bbs._bin_encode = MagicMock(return_value=b'\x01encoded')
        self.row = ['P3-MD2BBS', 'P3', 'M1', 'MD3USR', 'MD1BBS', 'MD1BBS', 'MD4ABC', 'MD2BBS', 'MD2BBS', 'MD2BBS',
                    '300', 'Subj', 'P', 'F', '0', None]
        self.bbs._db = MagicMock()
        self.bbs._db.pms_get_active_fwd_q.return_value = [self.row]
        self.bbs._db.bbs_get_outMsg_by_BID.return_value = [('P3', 'Subj', b'Subj\r\n', b'x' * 300)]

    def test_first_sight_kept_then_dropped(self):
        self.run_at(NOW, self.bbs._build_new_fwd_Q_task)
        self.assertEqual(self.bbs.get_fwd_q_first_seen('P3-MD2BBS'), NOW)
        self.run_at(NOW + 60, self.bbs._build_new_fwd_Q_task)          # still queued: the first sight stays
        self.assertEqual(self.bbs.get_fwd_q_first_seen('P3-MD2BBS'), NOW)
        self.bbs._db.pms_get_active_fwd_q.return_value = []
        self.run_at(NOW + 120, self.bbs._build_new_fwd_Q_task)
        self.assertIsNone(self.bbs.get_fwd_q_first_seen('P3-MD2BBS'))


if __name__ == '__main__':
    unittest.main()
