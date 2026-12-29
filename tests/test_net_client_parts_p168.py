"""
PRIO 168 (SKIZZE_P168_TEILGROESSE.md, KOORDINATION>WEB-60, CORE>WEB-17, SECURITY>WEB-91): the client side of the
part size per login.
  * LinkMeter: from the requests the control connection carries, the part size that holds the line <= 0.2 s;
    8 KiB before anything is measured, 4 KiB when the round trip alone is near the budget; only clamped values.
  * Login and resume ask with parts.want; POST parts follows the measured line (at most every 10 s, only on a clear
    difference, from the sender thread); an older core that does not know it: never asked again, its size stays.
  * A transfer is put together with ITS part size (meta.part_bytes), else the login's (older core).
  * A part refused by the brake (429): waited 0.5 / 1 / 2 s and asked again, never a tight loop; the GUI thread
    never sleeps for it (SOLL 1).
  * A transfer gone before it was whole (410): a reading query is asked once again, then the error (WEB-151).
  * progress(ticket): (n, of) while a large result of a query_async is fetched, from 4 parts on; local only.
The core is a stand-in with exactly the agreed behaviour (the core part is DEV-Core's step 1); its parts come from
the real TransferStore. A counter check against the real listener: POST parts of an older core. Example address
RFC 5737, calls MD<n>xxx.
"""
import threading
import time
import unittest
from unittest import mock

from core.ui_port import wire
from core.ui_port.net import client as nc
from core.ui_port.net import link_meter as lm
from core.ui_port.net.transfers import TransferStore
from core.ui_port.jobs import JobFailed

KIB = 1024


class TestLinkMeter(unittest.TestCase):
    def fed(self, rtt, bytes_per_s):
        m = lm.LinkMeter()
        for _ in range(4):
            m.note(500, rtt)
        for size in (64 * KIB, 96 * KIB, 128 * KIB):
            m.note(size, rtt + size / bytes_per_s)
        return m

    def test_unknown_line_starts_small(self):
        self.assertEqual(lm.LinkMeter().want(), 8 * KIB)
        self.assertEqual(lm.START_WANT, 8 * KIB)

    def test_sizes_by_line(self):
        self.assertEqual(self.fed(0.02, 250000).want(), 32 * KIB)              # 2 Mbit/s
        self.assertEqual(self.fed(0.02, 62500).want(), 8 * KIB)                # 500 kbit/s
        self.assertEqual(self.fed(0.002, 12500000).want(), 160 * KIB)          # 100 Mbit/s: the client's top
        self.assertEqual(self.fed(0.18, 12500000).want(), 160 * KIB)           # long round trip, fast line
        self.assertEqual(self.fed(0.2, 62500).want(), 4 * KIB)                 # long round trip, slow line

    def test_long_round_trip_never_cuts_the_parts(self):
        """ CORE>WEB-24: a round trip of 200 ms gave 4 KiB parts even on a fast line - every 5 KB answer two or
        three round trips. The round trip holds the line whatever the size: the bytes keep RTT_FLOOR_S """
        m = lm.LinkMeter()
        for _ in range(4):
            m.note(500, 0.2)
        self.assertEqual(m.want(), lm.START_WANT)                              # no rate yet: the start size
        for _ in range(3):
            m.note(11000, 0.2 + 11000 / 12500000)                              # parts of the start size give it
        self.assertGreater(m.want(), 64 * KIB)
        for rtt in (0.0, 0.1, 0.2, 0.5, 2.0):
            self.assertGreaterEqual(self.fed(rtt, 250000).want(), self.fed(0.5, 250000).want(), rtt)

    def test_one_part_within_the_budget(self):
        for rate in (40000, 62500, 125000, 250000, 1250000):
            want = self.fed(0.03, rate).want()
            if want > 4 * KIB:
                self.assertLessEqual(0.03 + want * lm.BASE64 / rate, lm.LINE_BUDGET_S + 0.001, rate)

    def test_bad_samples_ignored_and_clamp(self):
        m = lm.LinkMeter()
        for bad in ((True, 0.1), (-5, 0.1), (100, 0), (100, -1), ('x', 0.1), (100, True), (100, 1e9)):
            m.note(*bad)
        self.assertIsNone(m.rtt)
        self.assertIsNone(m.rate)
        self.assertEqual(lm.clamp(1), 4 * KIB)
        self.assertEqual(lm.clamp(10 ** 9), 160 * KIB)
        self.assertEqual(lm.clamp(33 * KIB + 7), 32 * KIB)
        for bad in (None, True, '8192', 8192.0):
            self.assertEqual(lm.clamp(bad), lm.START_WANT)


class Core:
    """ stand-in of the agreed core side: offer with the login's part size, meta.part_bytes, POST parts """

    def __init__(self, part_kib=16, rows=3000, meta_size=True, knows_parts=True):
        self.part = part_kib * KIB
        self.meta_size, self.knows_parts = meta_size, knows_parts
        self.store = TransferStore(part_bytes=self.part)
        self.stores = [self.store]
        self.big = wire.dumps({'rows': ['y' * 100] * rows}).encode('utf-8')
        self.asked = []
        self.busy_parts = 0             # so many part requests answered 429 first
        self.gone_once = 0              # so many transfers answered 410 on part 1
        self.part_delay = 0.0
        self.retry_s = None             # CORE>WEB-18: the wait a 429 names
        self.busy_queries = 0           # so many queries answered 429 'busy' with retry_s (SOLL 3)
        self.last = (0, 0.0)

    def request(self, method, way, body=None, token='', timeout=0.0):
        self.asked.append(way)
        if way == 'parts':
            if not self.knows_parts:
                return 403, {'error': 'Refused', 'msg': 'unknown way'}
            self.part = lm.clamp(body.get('want'))
            # new transfers only; the running ones keep theirs (the core's step 1: the size per transfer)
            self.store = TransferStore(part_bytes=self.part)
            self.stores.append(self.store)
            return 200, {'part_bytes': self.part}
        if way == 'query' and body.get('name') == 'big' and self.busy_queries:
            self.busy_queries -= 1
            return 429, {'error': 'Refused', 'msg': 'busy, too many large results open', 'retry_s': 0.2}
        if way == 'query' and body.get('name') == 'big':
            meta, part0 = self.store.offer('L1', 'big', self.big)
            if self.meta_size and 'part_bytes' not in meta:     # a core with P168 sets it itself (PARTS_MAX)
                meta['part_bytes'] = self.part
            return 200, {'transfer': meta, 'part': {'n': 0, 'data': part0}}
        if way == 'part':
            store = next((st for st in self.stores if body['transfer'] in st._items), self.store)
            if body.get('cancel'):
                store.cancel('L1', body['transfer'])
                return 200, {}
            if self.busy_parts:
                self.busy_parts -= 1
                out = {'error': 'Refused', 'msg': 'too many requests'}
                if self.retry_s is not None:
                    out['retry_s'] = self.retry_s
                return 429, out
            if self.gone_once and body['n'] == 1:
                self.gone_once -= 1
                store.cancel('L1', body['transfer'])
                return 410, {'error': 'Gone', 'msg': 'transfer gone'}
            time.sleep(self.part_delay)
            data, of, secret = store.part('L1', body['transfer'], body['n'])
            return 200, {'transfer': body['transfer'], 'n': body['n'], 'of': of, 'data': data, 'secret': secret}
        return 200, {'value': {'ok': 1}}

    def close(self):
        pass


def client(core, login_part_kib=128):
    c = nc.NetClient('192.0.2.10', 10094, tls=False)
    c._ctl, c._token, c._gen = core, 'T', 1
    c._part_bytes = login_part_kib * KIB
    return c


def in_thread(fnc):
    out = {}

    def run():
        try:
            out['value'] = fnc()
        except Exception as ex:     # noqa: BLE001 - the test looks at it
            out['error'] = ex
    th = threading.Thread(target=run, daemon=True)
    th.start()
    th.join(20)
    return out


class TestTransfers(unittest.TestCase):
    def test_the_transfers_own_part_size(self):
        core = Core(part_kib=16)
        c = client(core, login_part_kib=128)            # the login says 128 KiB, this transfer has 16 KiB
        self.assertEqual(len(c.query('big')['rows']), 3000)
        self.assertGreater(core.asked.count('part'), 10)

    def test_older_core_without_meta_size(self):
        core = Core(part_kib=16, meta_size=False)
        c = client(core, login_part_kib=16)
        self.assertEqual(len(c.query('big')['rows']), 3000)

    def test_part_refused_by_the_brake_is_waited_for(self):
        core = Core()
        core.busy_parts = 2
        c = client(core)
        t0 = time.monotonic()
        got = in_thread(lambda: c.query('big'))
        self.assertNotIn('error', got)
        self.assertEqual(len(got['value']['rows']), 3000)
        self.assertGreaterEqual(time.monotonic() - t0, 1.4)          # 0.5 + 1.0, no tight loop

    def test_the_cores_retry_s_is_taken(self):
        core = Core()
        core.busy_parts, core.retry_s = 2, 0.1
        c = client(core)
        t0 = time.monotonic()
        got = in_thread(lambda: c.query('big'))
        self.assertNotIn('error', got)
        took = time.monotonic() - t0
        self.assertGreaterEqual(took, 0.2)
        self.assertLess(took, 1.2)                                  # not the own 0.5 + 1.0

    def test_retry_s_clamped(self):
        self.assertEqual(nc._retry_s({'retry_s': 0.001}, 1.0), 0.1)
        self.assertEqual(nc._retry_s({'retry_s': 3600}, 1.0), 5.0)
        for bad in ({}, {'retry_s': True}, {'retry_s': 'soon'}, {'retry_s': float('nan')}, None):
            self.assertEqual(nc._retry_s(bad, 0.7), 0.7)

    def test_larger_transfer_size_than_wanted(self):
        """ CORE>WEB-18: offer() raises the size so a transfer has at most PARTS_MAX parts - meta decides """
        core = Core(part_kib=64)
        c = client(core, login_part_kib=8)
        self.assertEqual(len(c.query('big')['rows']), 3000)

    def test_brake_without_end_gives_up(self):
        core = Core()
        core.busy_parts = 10
        c = client(core)
        got = in_thread(lambda: c.query('big'))
        self.assertIsInstance(got.get('error'), JobFailed)
        self.assertIn('too many requests', str(got['error']))
        self.assertEqual(core.asked.count('part') - 1, 4)           # 1 + 3 waits, then the cancel

    def test_gui_thread_never_sleeps_for_the_brake(self):
        core = Core()
        core.busy_parts = 1
        c = client(core)
        t0 = time.monotonic()
        with self.assertRaises(JobFailed):
            c.query('big')                              # the main thread: broken at once
        self.assertLess(time.monotonic() - t0, 0.4)

    def test_gone_asked_once_again(self):
        """ WEB-151 (N1 narrowed): a reading query whose transfer is gone is asked once again """
        core = Core()
        core.gone_once = 1
        c = client(core)
        self.assertEqual(len(c.query('big')['rows']), 3000)
        self.assertEqual(core.asked.count('query'), 2)

    def test_gone_twice_is_the_error(self):
        core = Core()
        core.gone_once = 2
        c = client(core)
        with self.assertRaises(JobFailed) as cm:
            c.query('big')
        self.assertIn('transfer gone', str(cm.exception))
        self.assertEqual(core.asked.count('query'), 2)                 # once again, never a loop

    def test_gone_again_only_for_reading_queries(self):
        gone = nc.assemble.Broken(nc.TRANSFER_GONE)
        self.assertTrue(nc._gone_again('qso.read', gone))
        self.assertFalse(nc._gone_again('cfg.read', gone))             # cfg.* never (local only anyway, S6)
        self.assertFalse(nc._gone_again('qso.read', nc.assemble.Broken('broken: too many requests')))
        self.assertFalse(nc._gone_again(None, gone))

    def test_gone_async_asked_once_again(self):
        core = Core(part_kib=16)
        core.gone_once = 1
        TestProgress.ask_async(self, core)
        self.assertEqual(core.asked.count('query'), 2)

    def test_gone_reveal_never_asked_again(self):
        """ SECURITY>WEB-94: query_async with reveal - a 410 is the error, one query only (no second step-up) """
        core = Core(part_kib=16)
        core.gone_once = 1
        c = client(core)
        c.query_names = frozenset({'big'})
        got = []
        c.query_async('big', {}, lambda ok, error, value: got.append((ok, error)), reveal=True)
        end = time.monotonic() + 20
        while not got and time.monotonic() < end:
            c.poll()
            time.sleep(0.005)
        self.assertEqual(len(got), 1)
        self.assertFalse(got[0][0])
        self.assertIn('transfer gone', got[0][1])
        self.assertEqual(core.asked.count('query'), 1)

    def test_once_more(self):
        self.assertEqual(nc._once_more({'name': 'q'}, False), {'name': 'q'})
        self.assertIsNone(nc._once_more({'name': 'q'}, True))
        self.assertIsNone(nc._once_more({'name': 'q', 'reveal': True}, False))
        self.assertIsNone(nc._once_more(None, False))

    def test_gone_async_twice_is_the_error(self):
        core = Core(part_kib=16)
        core.gone_once = 2
        c = client(core)
        c.query_names = frozenset({'big'})
        got = []
        c.query_async('big', {}, lambda ok, error, value: got.append((ok, error)))
        end = time.monotonic() + 20
        while not got and time.monotonic() < end:
            c.poll()
            time.sleep(0.005)
        self.assertEqual(len(got), 1)
        self.assertFalse(got[0][0])
        self.assertIn('transfer gone', got[0][1])
        self.assertEqual(core.asked.count('query'), 2)

    def test_eight_at_once(self):
        c = client(Core())
        self.assertEqual(c._assembling._initial_value, nc.ASSEMBLE_AT_ONCE)
        self.assertEqual(nc.ASSEMBLE_AT_ONCE, 8)


class TestProgress(unittest.TestCase):
    def ask_async(self, core):
        c = client(core)
        c.query_names = frozenset({'big'})          # the login's list names it (an area query of the core)
        got = []
        seen = []
        ticket = c.query_async('big', {}, lambda ok, error, value: got.append((ok, error, value)))
        self.assertGreater(ticket, 0)
        end = time.monotonic() + 20
        while not got and time.monotonic() < end:
            state = c.progress(ticket)
            if state is not None:
                seen.append(state)
            c.poll()
            time.sleep(0.005)
        self.assertTrue(got and got[0][0], got)
        self.assertIsNone(c.progress(ticket))           # whole: no display any more
        return seen

    def test_load_display_while_fetching(self):
        core = Core(part_kib=16)
        core.part_delay = 0.02
        seen = self.ask_async(core)
        self.assertTrue(seen)
        of = seen[-1][1]
        self.assertGreaterEqual(of, nc.PROGRESS_MIN_PARTS)
        self.assertEqual([s for s in seen if s[1] != of], [])
        self.assertEqual([n for n, _ in seen], sorted(n for n, _ in seen))

    def test_busy_core_asked_again_after_retry_s(self):
        """ CORE>WEB-18 SOLL 3: 'busy' (429 with retry_s) on a query_async - sent again from a timer """
        core = Core(part_kib=16)
        core.busy_queries = 2
        self.ask_async(core)
        self.assertEqual(core.asked.count('query'), 3)

    def test_no_display_for_a_few_parts(self):
        core = Core(part_kib=128, rows=1500)            # ~2 parts
        core.part_delay = 0.05
        self.assertEqual(self.ask_async(core), [])


class TestTune(unittest.TestCase):
    def slow_line(self, c):
        for _ in range(4):
            c._meter.note(500, 0.02)
        for size in (64 * KIB, 96 * KIB, 128 * KIB):
            c._meter.note(size, 0.02 + size / 62500)        # 500 kbit/s: 8 KiB wanted

    def wait_sent(self, core, n=1):
        end = time.monotonic() + 5
        while core.asked.count('parts') < n and time.monotonic() < end:
            time.sleep(0.01)
        time.sleep(0.05)

    def test_follows_the_line(self):
        core = Core()
        c = client(core, login_part_kib=128)
        self.slow_line(c)
        c.query('small')                                # any request: the sender thread asks POST parts
        self.wait_sent(core)
        self.assertEqual(core.asked.count('parts'), 1)
        self.assertEqual(c._part_bytes, 8 * KIB)
        c.query('small')
        time.sleep(0.1)
        self.assertEqual(core.asked.count('parts'), 1)     # not again within TUNE_EVERY_S

    def test_no_ask_for_a_small_difference(self):
        core = Core()
        c = client(core, login_part_kib=8)
        self.slow_line(c)
        c.query('small')
        time.sleep(0.2)
        self.assertEqual(core.asked.count('parts'), 0)

    def test_older_core_never_asked_again(self):
        core = Core(knows_parts=False)
        c = client(core, login_part_kib=128)
        self.slow_line(c)
        c.query('small')
        self.wait_sent(core)
        self.assertFalse(c._parts_way)
        self.assertEqual(c._part_bytes, 128 * KIB)         # its own size stays
        c._tuned_at = 0.0
        c.query('small')
        time.sleep(0.2)
        self.assertEqual(core.asked.count('parts'), 1)

    def test_login_and_resume_ask(self):
        import inspect
        src = inspect.getsource(nc.NetClient)
        self.assertIn("'parts': {'want': link_meter.START_WANT}", src)
        self.assertIn("'parts': {'want': self._meter.want()}", src)


class TestRealListener(unittest.TestCase):
    """ counter check against the real listener of this tree (an older core side: api knows no 'parts') """

    def test_older_core_answers_parts_with_a_refusal(self):
        from test_gui_net_client_r71 import Base

        class T(Base):
            def runTest(self):
                c, _events, _ = self.logged_in()
                self.assertIsNotNone(c._part_bytes)
                size = c._part_bytes
                c._send_parts(c._gen, 16 * KIB)
                self.assertFalse(c._parts_way)
                self.assertEqual(c._part_bytes, size)
                self.assertEqual(c.state, 'connected')
        from core.ui_port.net import api
        result = unittest.TestResult()
        # an older core: the api of this tree without the way 'parts' (with DEV-Core's P168 part it knows it)
        with mock.patch.object(api, 'WAYS', tuple(w for w in api.WAYS if w != 'parts')):
            T().run(result)
        self.assertEqual(result.errors + result.failures, [], result.errors + result.failures)
        self.assertEqual(result.skipped, [])


if __name__ == '__main__':
    unittest.main()
