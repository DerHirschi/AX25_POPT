"""KOORDINATION>GUI-191/192 (R59): one beat for the slow queries of a GUI process (gui/guiMain/slow_takt.py).

The core keeps at most MAX_OPEN_QUERIES open queries per client (a further one: 'too many open queries') and at most
RESULTS_WAITING_MAX unread results per subscription (a further one: ok=False 'result not delivered'). Here on the
real event bus and the real TkUiCollector with a client stand-in that keeps both bounds as the core does; the
'worker' publishes job_done from another thread, so the answers wait until the Tk thread drains. Tk-free."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from core.ui_port.client import UiClient
from core.ui_port.clients import MAX_OPEN_QUERIES, MAX_OPEN_QUERIES_BY_ORIGIN
from core.ui_port.commands import CommandRefused
from core.ui_port.events import RESULTS_WAITING_MAX, UiEvents
from core.ui_port.streams import pack
from gui.guiMain import slow_takt, ui_access
from gui.guiMain.ui_events_tk import TkUiCollector

SLOW = ('test.slow_a', 'test.slow_b', 'prp.cache', 'prp.admin_result', 'bbs.msg_save')


def _registered():
    from core.ui_port.queries import QUERIES
    return mock.patch.dict(QUERIES, {n: SimpleNamespace(slow=True) for n in SLOW})


class BoundClient(UiClient):
    """ a local client as the core sees it: at most MAX_OPEN_QUERIES open slow queries (refused beyond) """
    origin, role = 'local', 'admin'

    def __init__(self, events, client_id='local1'):
        self.events, self.client_id = events, client_id
        self.jobs, self.open, self.sent, self.refusals = 0, {}, [], 0
        self.busy_always = False

    def query(self, name, /, **args):
        if self.busy_always or len(self.open) >= MAX_OPEN_QUERIES_BY_ORIGIN[self.origin]:
            self.refusals += 1
            raise CommandRefused(f'{name}: too many open queries')
        self.jobs += 1
        self.open[self.jobs] = (name, args)
        self.sent.append((name, args))
        return self.jobs

    def subscribe(self, handler, kinds=None, name=None):
        return self.events.subscribe(handler, name=name or self.client_id, client=self.client_id, kinds=kinds,
                                     role=self.role, origin=self.origin)

    def unsubscribe(self, sub):
        self.events.unsubscribe(sub)

    def call(self, name, /, **args):
        return 0


class Window:
    """ a window of the main window: finds client and collector over its root; a widget that may be closed """
    def __init__(self, gui):
        self._gui_root = gui
        self.open = True

    def winfo_exists(self):
        return self.open


class TaktCase(unittest.TestCase):
    def setUp(self):
        self.events = UiEvents()
        self.client = BoundClient(self.events)
        self.col = TkUiCollector(SimpleNamespace(), self.events)
        self.addCleanup(self.col.close)
        self.now = [100.0]
        self.col.slow_takt._clock = lambda: self.now[0]
        self.gui = SimpleNamespace(ui_client=self.client, ui_collector=self.col)
        reg = _registered()
        reg.start()
        self.addCleanup(reg.stop)
        self.answer = lambda name, args: f"{name}:{args.get('n')}"
        self.lose = set()               # job ids whose result the core 'does not deliver'

    def work(self):
        """ the core's worker ends every open job; its job_done waits for the drain (another thread) """
        jobs, self.client.open = self.client.open, {}

        def publish():
            for job, (name, args) in jobs.items():
                if job in self.lose:
                    self.events.publish('job_done', name=name, ok=False, id=job, tag='local1', result=None,
                                        error='result not delivered: 2 earlier results not read yet')
                else:
                    self.events.publish('job_done', name=name, ok=True, error='', id=job, tag='local1',
                                        result=self.answer(name, args))
        t = threading.Thread(target=publish)
        t.start()
        t.join()

    def rounds(self, n=40, step=0.5):
        for _ in range(n):
            self.work()
            self.now[0] += step
            self.col.drain()

    def ask(self, owner, got, name='test.slow_a', **args):
        return ui_access.core_query_try(owner, name, lambda ok, error, res: got.append((ok, error, res)), **args)


class TestFiveFromTwoWindows(TaktCase):
    def test_five_slow_queries_from_two_windows_all_arrive_in_order(self):
        w1, w2 = Window(self.gui), Window(self.gui)
        got1, got2 = [], []
        tickets = [self.ask(w1, got1, n=1), self.ask(w2, got2, n=2), self.ask(w1, got1, n=3),
                   self.ask(w2, got2, n=4), self.ask(w1, got1, n=5)]
        self.assertTrue(all(job > 0 and why == '' for job, why in tickets), tickets)
        self.assertEqual(self.client.refusals, 0)           # never more than the core takes
        self.rounds()
        self.assertEqual(got1, [(True, '', 'test.slow_a:1'), (True, '', 'test.slow_a:3'), (True, '', 'test.slow_a:5')])
        self.assertEqual(got2, [(True, '', 'test.slow_a:2'), (True, '', 'test.slow_a:4')])
        self.assertEqual([a['n'] for _, a in self.client.sent], [1, 2, 3, 4, 5])
        self.assertEqual((self.col.slow_takt.waiting, self.col.slow_takt.out), (0, 0))
        self.assertEqual(self.col.result_waiters, {})

    def test_width_follows_both_core_bounds(self):
        from gui.guiMain.slow_takt import KEEP_FOR_TK
        w = Window(self.gui)
        for n in range(5):
            self.ask(w, [], n=n)
        self.assertEqual(self.col.slow_takt.width,      # the client is local: its origin's bound (S3.4c)
                         max(1, min(MAX_OPEN_QUERIES_BY_ORIGIN['local'] - KEEP_FOR_TK, RESULTS_WAITING_MAX)))
        self.assertEqual(len(self.client.open), self.col.slow_takt.width)

    def test_a_full_beat_leaves_room_for_the_tk_thread(self):
        """ S3.4b point 7: with slow queries waiting, a job query of the Tk thread still finds an open place """
        w = Window(self.gui)
        for n in range(5):
            self.ask(w, [], n=n)
        self.assertGreaterEqual(MAX_OPEN_QUERIES_BY_ORIGIN['local'] - len(self.client.open), 1)

    def test_width_per_origin(self):
        """ S3.4c bounds (local 4, net 2): a net client's beat sends one, a local one up to the result bound """
        from gui.guiMain.slow_takt import KEEP_FOR_TK, SlowTakt, width
        for origin, open_max in MAX_OPEN_QUERIES_BY_ORIGIN.items():
            self.assertEqual(width(origin), max(1, min(open_max - KEEP_FOR_TK, RESULTS_WAITING_MAX)))
            self.assertLess(width(origin), open_max)                    # one place stays for the Tk thread
        self.assertEqual(width('net'), 1)
        self.assertEqual(width('unknown'), width('net'))                # unknown: the smallest bound
        takt = SlowTakt({})
        self.assertEqual(takt.width, width('net'))                      # before the client is known
        takt.size_for('local')
        self.assertEqual(takt.width, width('local'))

    def test_without_the_beat_the_third_is_refused(self):
        """ the finding of GUI-191: the old way gives the query beyond the core's bound nothing (the third before
            S3.4c, now the fifth of a local client) """
        self.col.slow_takt = None
        got = []
        bound = MAX_OPEN_QUERIES_BY_ORIGIN['local']
        results = [self.ask(Window(self.gui), got, n=n) for n in range(bound + 1)]
        self.assertEqual(results[bound], (0, 'test.slow_a: too many open queries'))


class TestRetries(TaktCase):
    def test_a_lost_result_goes_out_again_and_the_order_stays(self):
        self.col.slow_takt.width = MAX_OPEN_QUERIES      # two on their way (as before S3.4b point 7)
        w = Window(self.gui)
        got = []
        self.ask(w, got, n=1)
        self.ask(w, got, n=2)
        self.lose = {1}                     # the first answer is lost, the second comes
        self.work()
        self.lose = set()
        self.col.drain()
        self.assertEqual(got, [])           # n=2 is there, but waits for n=1 (the order of the window)
        self.rounds()
        self.assertEqual(got, [(True, '', 'test.slow_a:1'), (True, '', 'test.slow_a:2')])
        self.assertEqual([a['n'] for _, a in self.client.sent], [1, 2, 1])

    def test_a_writing_query_is_not_sent_again(self):
        got = []
        self.ask(Window(self.gui), got, name='bbs.msg_save', n=1)
        self.lose = {1}
        self.rounds(3)
        self.assertEqual(len(self.client.sent), 1)
        self.assertEqual(len(got), 1)
        self.assertFalse(got[0][0])
        self.assertTrue(got[0][1].startswith('result not delivered'), got)

    def test_busy_again_and_again_ends_with_the_reason(self):
        self.client.busy_always = True
        got = []
        job, why = self.ask(Window(self.gui), got, n=1)
        self.assertTrue(job > 0 and why == '')       # waits in the beat
        self.rounds(30, step=3.0)
        self.assertEqual(self.client.refusals, slow_takt.TRIES_MAX)
        self.assertEqual(len(got), 1)
        ok, error, _res = got[0]
        self.assertFalse(ok)
        self.assertIn('too many open queries', error)
        self.assertIn(f'given up after {slow_takt.TRIES_MAX} tries', error)
        self.assertEqual(self.col.slow_takt.waiting, 0)

    def test_busy_waits_its_pause(self):
        self.client.busy_always = True
        self.ask(Window(self.gui), [], n=1)
        self.col.drain()
        self.col.drain()
        self.assertEqual(self.client.refusals, 1)        # no busy loop: the next try only after its pause
        self.now[0] += slow_takt.BACKOFF_S
        self.col.drain()
        self.assertEqual(self.client.refusals, 2)

    def test_an_answer_that_never_comes_ends_with_a_reason(self):
        got = []
        self.ask(Window(self.gui), got, n=1)
        self.client.open = {}               # its job_done got lost (resync)
        self.now[0] += slow_takt.ANSWER_MAX_S + 1
        self.col.drain()
        self.assertEqual(got, [(False, slow_takt.GONE.format(slow_takt.ANSWER_MAX_S), None)])
        self.assertEqual(self.col.result_waiters, {})


class TestClosedWindow(TaktCase):
    def test_closed_window_leaves_the_queue_without_callbacks(self):
        self.col.slow_takt.width = MAX_OPEN_QUERIES      # two on their way (as before S3.4b point 7)
        w1, w2 = Window(self.gui), Window(self.gui)
        got1, got2 = [], []
        for n in range(4):
            self.ask(w1, got1, n=n)         # two out, two waiting
        self.ask(w2, got2, n=9)
        w1.open = False                     # the window is destroyed
        self.rounds()
        self.assertEqual(got1, [])          # no done on the dead widget
        self.assertEqual(got2, [(True, '', 'test.slow_a:9')])
        self.assertEqual([a['n'] for _, a in self.client.sent], [0, 1, 9])     # the waiting two never went out
        self.assertEqual((self.col.slow_takt.waiting, self.col.slow_takt.out), (0, 0))

    def test_forget_frees_the_queue_at_once(self):
        owner, got = SimpleNamespace(_gui_root=self.gui), []
        for n in range(4):
            self.ask(owner, got, n=n)
        ui_access.core_queries_forget(owner)
        self.assertEqual(self.col.slow_takt.waiting, 0)
        self.rounds()
        self.assertEqual(got, [])


class TestPrpAdmin(TaktCase):
    """ the real case of GUI-191: client_proxy loads the cache when the station opens and fetches the result of
    every job that became final in one poll - five and more slow queries at once """
    def test_cache_and_three_results_all_arrive(self):
        from gui.prp.admin import client_proxy as cp
        keys = [['SYS_INFO'], ['USERS'], ['CFG']]
        self.answer = lambda name, args: (
            {'value': pack('v' + args['cache_key'][0]), 'ts': 1.0, 'wire_bytes': 3} if name == 'prp.cache'
            else pack({'status': 'ok', 'token': args['token']}))
        loaded = []
        station = SimpleNamespace(ch_id=1, uid='u1', row={'admin_ok': True}, is_handshake=True)
        with mock.patch.object(cp, 'core_query', lambda owner, name, **a: keys if name == 'prp.cache_keys' else None):
            proxy = cp.ClientProxy(self.gui, station, on_cache_loaded=lambda: loaded.append(True))
        jobs = []
        for sub_op in ('SYS_INFO', 'GET_LOGS', 'PING'):
            job = cp.JobView(sub_op, {}, sub_op, None, None, 0)
            proxy._jobs[job.id] = job
            jobs.append(job)
        rows = {'u1': {'client': {}, 'jobs': [{'token': j.token, 'state': cp.JOB_DONE, 'is_final': True,
                                              'has_result': True} for j in jobs]}}
        delivered = []
        with mock.patch.object(cp, 'snapshot', lambda owner, name: rows):
            delivered += proxy.poll()
            for _ in range(20):
                self.work()
                self.now[0] += 0.5
                self.col.drain()
                delivered += proxy.poll()
        self.assertEqual(loaded, [True])
        self.assertEqual(sorted(k[0] for k in proxy._cache), ['CFG', 'SYS_INFO', 'USERS'])
        self.assertEqual(sorted(j.sub_op for j in delivered), ['GET_LOGS', 'PING', 'SYS_INFO'])
        self.assertTrue(all(j.ok and j.result.get('token') == j.token for j in delivered), [j.error for j in delivered])
        self.assertEqual(self.client.refusals, 0)


class TestWriteQueries(unittest.TestCase):
    def test_writing_queries_are_known_by_their_name(self):
        """ a lost result is asked again only for reading queries: the two slow queries that save are not """
        for name in ('bbs.msg_save', 'bbs.template_save'):
            self.assertTrue(slow_takt.writes(name), name)
        for name in ('bbs.mailsrv_users', 'userdb.net_seen', 'userdb.peer_params', 'userdb.sys_profiles', 'bbs.mid',
                     'prp.cache', 'prp.admin_result', 'ft.uploads', 'aprs.mon_text', 'routing.history'):
            self.assertFalse(slow_takt.writes(name), name)

    def test_registered_slow_queries_that_write(self):
        """ every registered slow query with a write word is one of the known writers (new ones: check them) """
        from core.ui_port import areas
        from core.ui_port.queries import QUERIES
        areas.load()
        writing = {n for n, q in QUERIES.items() if getattr(q, 'slow', False) and slow_takt.writes(n)}
        self.assertTrue(writing <= {'bbs.msg_save', 'bbs.template_save'}, writing)


class TestAlive(unittest.TestCase):
    def test_only_a_tk_answer_counts(self):
        self.assertTrue(slow_takt.alive(SimpleNamespace()))
        self.assertTrue(slow_takt.alive(SimpleNamespace(winfo_exists=lambda: None)))   # a stand-in
        self.assertTrue(slow_takt.alive(SimpleNamespace(winfo_exists=lambda: 1)))
        self.assertFalse(slow_takt.alive(SimpleNamespace(winfo_exists=lambda: 0)))

        def gone():
            raise RuntimeError('invalid command name')
        self.assertFalse(slow_takt.alive(SimpleNamespace(winfo_exists=gone)))


if __name__ == '__main__':
    unittest.main()
