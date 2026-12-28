"""
    DEV-Testwache R78 (audit C3, KOORDINATION>TESTWACHE-106): fern_gui.md 13 points 34/35, blind from 5.3 only.
      34 (S2): the transfer is a frozen copy of the result at its time; a change of the data (and a snapshot_changed)
               during the fetch does not change it; asked anew after the end, the client gets the new data;
      35 (S3): part requests of one transfer at the same time are all answered (nothing refused, the same bytes);
               an answer on its way keeps the transfer from its idle end (no idle time while sending); part_max_s
               (600 s after it was built) bounds the whole - requests at any rate cannot stretch it.
    Over the real GuiListener (harness of test_tw_parts_r77 / test_gui_listener_loopback_r66, 127.0.0.1, port 0).
    The clock of the transfer store is a test clock (600 s are not waited); the threads of point 35 ask the store
    of the listener as two connections would (the event connection takes only GET events, 4.3).
"""
import hashlib
import threading
import time

from core.ui_port import queries
from core.ui_port.queries import QUERIES
from test_tw_parts_r77 import PART_BYTES, _Parts, big, text_of


class Clock:
    def __init__(self):
        self.t = time.monotonic()

    def __call__(self):
        return self.t


class _C3(_Parts):
    def setUp(self):
        super().setUp()
        self.state = {'seed': 0, 'value': None}

        @queries.query('zztw.live', role='operator', local_only=False, args={'size': (int, 0), 'seed': (int, 0)})
        def _live(core, size=0, seed=0):
            self.state['value'] = big(size, self.state['seed'])     # the test keeps the object and changes it
            return self.state['value']

        self.addCleanup(QUERIES.pop, 'zztw.live', None)
        self.clk = Clock()
        self.store = self.listener.api.transfers
        self.store._clock = self.clk

    def fetch_rest(self, c, a, b, order=None):
        t = b['transfer']
        got = {0: self.decoded(b['part']['data'])}
        for n in order or range(1, t['parts']):
            status, p, _ = self.part(c, a, t['id'], n)
            self.assertEqual(status, 200, f'part {n}: {p}')
            got[n] = self.decoded(p['data'])
        return b''.join(got[n] for n in range(t['parts']))


class Frozen(_C3):
    """ 34 (S2) """

    def test_change_during_fetch_does_not_change_the_transfer(self):
        c = self.conn()
        a = self.login_parts(c)
        before = text_of(big(900_000, 0))
        b = self.first(c, a, 900_000, name='zztw.live')
        self.check_meta(b['transfer'], before)
        # the data changes while the client fetches: in place and as a whole new value
        self.state['value'][:] = ['changed'] * len(self.state['value'])
        self.state['seed'] = 5
        whole = self.fetch_rest(c, a, b, order=range(b['transfer']['parts'] - 1, 0, -1))
        self.assertEqual(whole, before, 'the transfer is the copy at its time')
        self.assertEqual(hashlib.sha256(whole).hexdigest(), b['transfer']['sha256'])
        # asked anew after the end: the new data, a new transfer
        b2 = self.first(c, a, 900_000, name='zztw.live')
        self.assertNotEqual(b2['transfer']['id'], b['transfer']['id'])
        self.assertEqual(self.fetch_rest(c, a, b2), text_of(big(900_000, 5)))

    def test_snapshot_changed_event_during_fetch(self):
        c = self.conn()
        a = self.login_parts(c)
        ev = self.attach(a)
        before = text_of(big(700_000, 0))
        b = self.first(c, a, 700_000, name='zztw.live')
        self.state['seed'] = 9
        self.state['value'].reverse()
        self.core.ui_events.publish('snapshot_changed', name='channels', version=99)
        status, got, _ = self.send(ev, 'GET', '/gui/v1/events?seq=0&wait=0', token=a['token'])
        self.assertEqual(status, 200, got)
        self.assertEqual(self.fetch_rest(c, a, b), before)


class AtOnce(_C3):
    """ 35 (S3) """

    def offer(self, size=1_200_000, seed=2):
        c = self.conn()
        a = self.login_parts(c)
        b = self.first(c, a, size, seed)
        t = b['transfer']
        owner = self.store._items[t['id']].owner
        return c, a, b, t, owner, text_of(big(size, seed))

    def test_two_requests_at_once_all_answered_same_bytes(self):
        c, a, b, t, owner, expect = self.offer()
        self.store.delivered([t['id']])                         # part 0 written
        errors, got = [], {}
        start = threading.Barrier(2)

        def pull(order):
            try:
                start.wait(5)
                for n in order:
                    data, of, _secret = self.store.part(owner, t['id'], n)
                    self.assertEqual(of, t['parts'])
                    got.setdefault(n, []).append(self.decoded(data))
                    self.store.delivered([t['id']])
            except Exception as ex:     # noqa: BLE001 - collected
                errors.append(repr(ex))

        parts = list(range(t['parts']))
        threads = [threading.Thread(target=pull, args=(parts * 20,)),
                   threading.Thread(target=pull, args=(list(reversed(parts)) * 20,))]
        for th in threads:
            th.start()
        for th in threads:
            th.join(30)
        self.assertEqual(errors, [], 'nothing refused')
        for n, datas in got.items():
            self.assertEqual(len(datas), 40)
            self.assertTrue(all(d == expect[n * PART_BYTES:(n + 1) * PART_BYTES] for d in datas), f'part {n}')
        self.assertEqual(self.part(c, a, t['id'], 1)[0], 200, 'the transfer lives on after the rush')
        self.assertEqual(self.store._items[t['id']].sending, 0, 'every answer written: nothing on its way')

    def test_answer_on_its_way_has_no_idle_time(self):
        c, a, b, t, owner, expect = self.offer()
        self.store.delivered([t['id']])
        self.store.part(owner, t['id'], 1)                      # an answer on its way, not yet written
        self.clk.t += 45                                        # over part_idle_s (30 s)
        self.assertEqual(self.part(c, a, t['id'], 2)[0], 200, 'an answer on its way: no idle end')
        self.store.delivered([t['id']])                         # the slow answer is written now
        self.clk.t += 31
        self.assertEqual(self.part(c, a, t['id'], 3)[0], 410, 'all written, 31 s idle: gone')

    def test_part_max_s_bounds_steady_requests(self):
        c, a, b, t, owner, expect = self.offer()
        t0 = self.clk.t
        n = 1
        while self.clk.t - t0 < 590:
            self.clk.t += 20
            status, p, _ = self.part(c, a, t['id'], n)
            self.assertEqual(status, 200, f'part every 20 s, at {self.clk.t - t0:.0f} s: {p}')
            n = n % (t['parts'] - 1) + 1
        self.clk.t = t0 + 601
        self.assertEqual(self.part(c, a, t['id'], 1)[0], 410, 'part_max_s 600 s after it was built: gone')

    def test_part_max_s_also_while_requests_are_on_their_way(self):
        c, a, b, t, owner, expect = self.offer()
        t0 = self.clk.t
        for _ in range(3):
            self.store.part(owner, t['id'], 1)                  # two connections ask and never finish writing
        self.clk.t = t0 + 599
        self.assertEqual(self.part(c, a, t['id'], 2)[0], 200)
        self.clk.t = t0 + 601
        self.assertEqual(self.part(c, a, t['id'], 2)[0], 410, 'answers on their way do not stretch part_max_s')

    def test_parallel_cannot_stretch_part_max_s(self):
        c, a, b, t, owner, expect = self.offer()
        t0 = self.clk.t
        stop = threading.Event()
        seen = []

        def pull():
            while not stop.is_set():
                try:
                    self.store.part(owner, t['id'], 1)
                    self.store.delivered([t['id']])
                    seen.append(True)
                except Exception:       # noqa: BLE001 - Gone at the end
                    seen.append(False)
                    return

        threads = [threading.Thread(target=pull) for _ in range(2)]
        for th in threads:
            th.start()
        try:
            for step in range(1, 62):
                self.clk.t = t0 + step * 10
                time.sleep(0.005)
        finally:
            stop.set()
            for th in threads:
                th.join(10)
        self.assertTrue(any(seen))
        self.assertEqual(self.part(c, a, t['id'], 1)[0], 410, '610 s with requests all the time: gone')


del _Parts      # imported base: no tests of its own here
