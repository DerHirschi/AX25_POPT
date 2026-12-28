"""
TW-P147-1 (KOORDINATION, R75, MUSS): no answer over the wire limit, never a lost connection for one.
(a) the GUI listener answers an oversized answer with JobFailed 'result too large' (name and size, one log line), the
    connection stays; the event stream cuts its answers by bytes (an oversized event alone: a stand-in); a client
    that gets an oversized answer anyway (an older core) takes it as JobFailed and keeps the connection.
(b) mh.list, mh.by_port and mh.paths cut their pages by bytes (mh_ui_port.PAGE_BYTES) and say where the next one
    starts; the MH facade of the remote GUI reads on from there.
Real GuiListener + NetClient over loopback (harness of test_gui_listener_loopback_r66), port 0. Calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order)
import threading
import time
import unittest
from collections import deque
from types import SimpleNamespace
from unittest import mock

import ax25.ax25_util.mh_ui_port as mp
from core.ui_port import queries, wire
from core.ui_port.jobs import JobFailed
from core.ui_port.net import size_guard
from core.ui_port.net.stream import EventStream
from core.ui_port.queries import QUERIES
from gui.guiMH import mh_facade as fm
from tests.log_assert import assert_no_logs
from web import gui_listener

ROUTE = ['MD3DIG-1', 'MD3DIG-2', 'MD3DIG-3', 'MD3DIG-4', 'MD3DIG-5', 'MD3DIG-6', 'MD3DIG-7', 'MD3DIG-8']


def _ent(i, port_id=1):
    return SimpleNamespace(own_call=f'MD{i % 9 + 1}S{i:05d}', port_id=port_id, port=f'P{port_id}', pac_n=i, rej_n=0,
                           route=list(ROUTE), first_seen=None, last_seen=None, last_dest='MD9DST',
                           to_calls={})


class _MH:
    """ the MH object as mh_ui_port reads it; counts its sorts """
    def __init__(self, n, port_id=1):
        self.ents = {(e.own_call, e.port_id): e for e in (_ent(i, port_id) for i in range(n))}
        self.sorts = 0

    def get_sort_mh_entry(self, flag_str='last', reverse=False):
        self.sorts += 1
        return dict(sorted(self.ents.items(), reverse=not reverse))

    def get_mh_db_by_port(self, port_id):
        return {k[0]: e for k, e in self.ents.items() if e.port_id == port_id}


def _core(n):
    mh = _MH(n)
    return SimpleNamespace(get_mh=lambda: mh), mh


def _ask(core, name, **kw):
    q = QUERIES[name]
    args = {k: spec[1] for k, spec in q.args.items() if isinstance(spec, tuple)}
    args.update(kw)
    return q.fnc(core, **args)


class TestPagesByBytes(unittest.TestCase):
    def setUp(self):
        mp._ORDER.update(mh=None, key=None, ents=[])

    def read_all(self, core, name, **kw):
        rows, offset, pages = [], 0, 0
        while offset is not None:
            page = _ask(core, name, offset=offset, limit=mp.LIST_MAX, **kw)
            self.assertLessEqual(size_guard.wire_size(page['rows']), mp.PAGE_BYTES + 2)
            self.assertLessEqual(size_guard.wire_size({'ok': True, 'value': page}), wire.MAX_TEXT_BYTES)
            self.assertEqual(page['offset'], offset)
            if page['next'] is not None:
                self.assertEqual(page['next'], offset + len(page['rows']))
            rows += page['rows']
            offset, pages = page['next'], pages + 1
        return rows, pages

    def test_mh_list_1000_rows_are_cut_and_read_on(self):
        core, mh = _core(3000)
        first = _ask(core, 'mh.list', limit=mp.LIST_MAX)
        self.assertLess(len(first['rows']), mp.LIST_MAX)        # ~1000 rows of these are over PAGE_BYTES
        self.assertEqual(first['next'], len(first['rows']))
        rows, pages = self.read_all(core, 'mh.list')
        self.assertEqual(len({r['call'] for r in rows}), 3000)
        self.assertEqual(len(rows), 3000)
        self.assertGreater(pages, 3)

    def test_sorted_once_per_read(self):
        core, mh = _core(3000)
        rows, pages = self.read_all(core, 'mh.list')
        self.assertEqual(mh.sorts, 1)                           # the following pages take page 0's order
        self.read_all(core, 'mh.list')
        self.assertEqual(mh.sorts, 2)                           # a new read (offset 0) sorts anew
        with mock.patch.object(mp, 'ORDER_KEEP_S', -1.0):
            self.read_all(core, 'mh.list')
        self.assertEqual(mh.sorts, 2 + pages)                   # an old order is not taken

    def test_by_port_counts_its_routes(self):
        core, mh = _core(2000)
        for e in mh.ents.values():
            e.to_calls = {f'MD8T{j:02d}': {} for j in range(10)}
        with mock.patch.object(mp, 'dest_routes', lambda ent: {to: {'MD3DIG-1 MD3DIG-2': 1.0} for to in ent.to_calls}):
            rows, pages = self.read_all(core, 'mh.by_port', port_id=1)
        self.assertEqual(len(rows), 2000)
        self.assertTrue(all(len(r['to_calls']) == 10 for r in rows))

    def test_paths_and_small_pages(self):
        core, mh = _core(50)
        page = _ask(core, 'mh.paths', limit=20)
        self.assertEqual((len(page['rows']), page['next'], page['total']), (20, 20, 50))
        page = _ask(core, 'mh.paths', offset=40, limit=20)
        self.assertEqual((len(page['rows']), page['next']), (10, None))
        page = _ask(core, 'mh.list', limit=mp.LIST_MAX)
        self.assertEqual((len(page['rows']), page['next']), (50, None))

    def test_one_row_over_the_page_still_moves_on(self):
        core, mh = _core(5)
        with mock.patch.object(mp, 'PAGE_BYTES', 10):
            page = _ask(core, 'mh.list', limit=mp.LIST_MAX)
        self.assertEqual((len(page['rows']), page['next']), (1, 1))


class _Ui:
    def __init__(self, pages):
        self.pages, self.asked = pages, []

    def query(self, name, **args):
        self.asked.append(args['offset'])
        return self.pages[args['offset']]


class TestFacadeReadsOn(unittest.TestCase):
    def rows(self, ui):
        facade = fm.FacadeMH.__new__(fm.FacadeMH)
        facade._ui = ui
        with mock.patch.object(facade, '_ask', lambda name, dflt, **a: ui.query(name, **a), create=True):
            return facade._pages('mh.list')

    def test_next_of_the_core(self):
        ui = _Ui({0: {'total': 5, 'offset': 0, 'rows': [1, 2], 'next': 2},
                  2: {'total': 5, 'offset': 2, 'rows': [3, 4, 5], 'next': None}})
        self.assertEqual(self.rows(ui), [1, 2, 3, 4, 5])
        self.assertEqual(ui.asked, [0, 2])

    def test_older_core_without_next(self):
        ui = _Ui({0: {'total': 3, 'offset': 0, 'rows': [1, 2]}, 2: {'total': 3, 'offset': 2, 'rows': [3]}})
        self.assertEqual(self.rows(ui), [1, 2, 3])

    def test_a_next_that_does_not_move_ends(self):
        ui = _Ui({0: {'total': 9, 'offset': 0, 'rows': [1], 'next': 0}})
        self.assertEqual(self.rows(ui), [1])

    def test_redacted_axip_port(self):
        ent = fm.MHEnt({'call': 'MD2ABC', 'port_id': 1}, (('*', '*'), '*'))
        self.assertEqual((ent.axip_add, ent.axip_fail), (('*', 0), 0))


class TestEventsByBytes(unittest.TestCase):
    def stream(self, events):
        st = EventStream.__new__(EventStream)
        st.core, st.clock, st.tail_s, st.bundle_s, st.closed = SimpleNamespace(), time.monotonic, 60.0, 0.0, False
        st._cond, st._delivered, st._delivered_at = threading.Condition(), 0, deque()
        st._ring = deque([[i + 1, time.monotonic(), kind, f] for i, (kind, f) in enumerate(events)])
        st.seq = len(events)
        return st

    def test_answers_cut_rest_comes_next(self):
        big = 'x' * (60 * 1024)
        st = self.stream([('notice', {'text': big})] * 6)
        seq, got = 0, []
        while seq < 6:
            answer = st.wait(seq, 1)
            self.assertLessEqual(size_guard.wire_size(answer), wire.MAX_TEXT_BYTES)
            self.assertTrue(answer['events'])
            got += [e['seq'] for e in answer['events']]
            seq = answer['seq']
        self.assertEqual(got, [1, 2, 3, 4, 5, 6])

    def test_one_oversized_event_gets_a_stand_in(self):
        huge = 'y' * wire.MAX_TEXT_BYTES
        st = self.stream([('notice', {'text': 'a'}), ('job_done', {'name': 'net1:?zz.q:1', 'id': 7, 'tag': 'net1',
                                                                    'ok': True, 'result': huge}),
                          ('notice', {'text': huge}), ('notice', {'text': 'b'})])
        with self.assertLogs('PoPT', 'WARNING') as logs:
            first = st.wait(0, 1)
            second = st.wait(first['seq'], 1)
            third = st.wait(second['seq'], 1)
        self.assertEqual([e['seq'] for e in first['events']], [1])         # the big one waits for its own answer
        job = second['events'][0]
        self.assertEqual((job['kind'], job['f']['ok'], job['f']['id'], job['f']['result']),
                         ('job_done', False, 7, None))
        self.assertIn('result too large', job['f']['error'])
        kinds = [e['kind'] for e in third['events']]
        self.assertEqual(kinds, ['resync', 'notice'])
        self.assertTrue(any('result too large' in line and 'zz.q' in line for line in logs.output))
        # (a command's job_done keeps ok - test_gui_parts_p147 TestEvents)
        for answer in (first, second, third):
            self.assertLessEqual(size_guard.wire_size(answer), wire.MAX_TEXT_BYTES)


class TestWireResponse(unittest.TestCase):
    def test_too_large_is_a_clean_refusal(self):
        resp = gui_listener.wire_response(200, {'ok': True, 'value': 'z' * wire.MAX_TEXT_BYTES})
        answer = wire.loads(resp.body)
        self.assertNotEqual(resp.status, 200)
        self.assertEqual(answer['error'], 'JobFailed')
        self.assertIn('result too large', answer['msg'])
        self.assertTrue(resp.keep)
        self.assertGreater(resp.too_large, wire.MAX_TEXT_BYTES)
        with self.assertLogs('PoPT', 'WARNING') as logs:
            gui_listener._sized_note(resp, 'query', {'name': 'zz.big'})
        self.assertTrue(any("'zz.big' result too large" in line for line in logs.output))

    def test_fitting_answer_unchanged(self):
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            resp = gui_listener._sized_note(gui_listener.wire_response(200, {'ok': True, 'value': 'z' * 1000}),
                                            'query', {'name': 'zz.big'})
        self.assertEqual((resp.status, wire.loads(resp.body)['value'], resp.too_large), (200, 'z' * 1000, 0))

    def test_old_signature_for_wrappers(self):
        """ tests of other areas wrap wire_response(status, data, keep) (P131 routing_scale_case) """
        resp = gui_listener.wire_response(200, {'ok': True}, False)
        self.assertFalse(resp.keep)


class TestOverTheLine(unittest.TestCase):
    """ real GuiListener + NetClient (loopback), an operator """
    def setUp(self):
        from cfg.log_helpers import _THROTTLE
        _THROTTLE.reset()                   # the 'too large' lines are throttled per name across tests
        from test_gui_listener_loopback_r66 import Env
        self.env = Env('run')
        self.env.setUp()
        self.addCleanup(self.env.doCleanups)
        queries.query('zzgui.big', role='operator', local_only=False, args={'n': (int, 0)})(
            lambda core, n: 'b' * n)
        self.addCleanup(QUERIES.pop, 'zzgui.big', None)

    def client(self):
        """ an older client without caps 'parts' (fern_gui.md §5.3: the newer one fetches large results in parts,
        test_gui_parts_p147) """
        from core.ui_port.net import assemble
        p = mock.patch.object(assemble, 'CAP', 'none')
        p.start()
        self.addCleanup(p.stop)
        from core.ui_port.net.client import NetClient
        from test_gui_listener_loopback_r66 import LOCAL
        from test_gui_net_api_r66 import PW
        self.env.acc.users['MD4OPR'] = ['operator', PW, 'h-op', False]
        c = NetClient(LOCAL, self.env.port, tls=False)
        self.addCleanup(c.close)
        got = []
        c.login_async('MD4OPR', PW, lambda ok, error, info: got.append((ok, error)))
        end = time.monotonic() + 5
        while time.monotonic() < end and not (got and c.state == 'connected'):
            c.poll()
            time.sleep(0.01)
        self.assertTrue(got and got[0][0], got)
        return c

    def test_too_large_answer_refused_connection_stays(self):
        c = self.client()
        with self.assertLogs('PoPT', 'WARNING') as logs:
            with self.assertRaises(JobFailed) as cm:
                c.query('zzgui.big', n=300 * 1024)
        self.assertIn('result too large', str(cm.exception))
        self.assertEqual(c.state, 'connected')
        self.assertEqual(c.query('zzgui.big', n=10), 'b' * 10)             # the same connection answers on
        self.assertTrue(any("'zzgui.big' result too large" in line for line in logs.output))

    def test_client_keeps_the_connection_on_an_older_core(self):
        """ an older core sends the oversized answer as it is: JobFailed, the connection stays """
        c = self.client()
        with mock.patch.object(size_guard, 'ANSWER_BYTES', 16 * 1024 * 1024), \
                self.assertLogs('PoPT', 'WARNING') as logs:
            with self.assertRaises(JobFailed) as cm:
                c.query('zzgui.big', n=300 * 1024)
        self.assertIn('result too large', str(cm.exception))
        self.assertEqual(c.state, 'connected')
        self.assertEqual(c.query('zzgui.big', n=10), 'b' * 10)
        self.assertTrue(any('NetClient' in line and 'too large' in line for line in logs.output))


if __name__ == '__main__':
    unittest.main()
