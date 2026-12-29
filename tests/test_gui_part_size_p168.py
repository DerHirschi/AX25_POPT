"""
PRIO 168 (SKIZZE_P168_TEILGROESSE, CORE>WEB-17/18, SECURITY>CORE-147): the part size per login, the core's side.
  - parts.want at the login (and a resume, POST /gui/v1/parts) gives the login's part size, clamped to the client's
    PART_BYTES_RANGE up to PART_BYTES, never taken as it is; it is also the threshold: an answer over it is a
    transfer (also under 128 KiB) - a query answer and a job_done alike;
  - the size is fixed per transfer at its offer (meta part_bytes), a later change does not touch open transfers;
  - offer raises it so that a transfer has at most PARTS_MAX parts (each part costs the client's rate: SOLL 1);
  - a part over the client's rate: 429 Busy with retry_s; a client that loops is braked; one that waits gets all;
  - POST parts at most once per PARTS_WANT_S: 429 with retry_s; without caps 'parts': refused;
  - a secret answer split: the mark on every part (SOLL 2); logout drops the login's transfers and its size;
  - TRANSFERS_PER_LOGIN 8, TRANSFERS_MAX of all logins (SOLL 3): busy, nothing of another login dropped.
Calls MD<n>GUI, addresses 127.0.0.1, ports 0.
"""
import base64
import math
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401
from core.ui_port.jobs import JobFailed
from core.ui_port.net import transfers
from core.ui_port.net.errors import Busy, Gone
from test_tw_parts_r77 import OTHER, _Parts, big, text_of

KIB = 1024


class Clamp(unittest.TestCase):
    def test_clamp(self):
        lo, hi = transfers.part_bytes_range()
        self.assertEqual((lo, hi), (4 * KIB, transfers.PART_BYTES))
        for want, got in ((8 * KIB, 8 * KIB), (1, lo), (10 ** 9, hi), (None, transfers.PART_BYTES),
                          (True, transfers.PART_BYTES), (8192.0, transfers.PART_BYTES), (-5, transfers.PART_BYTES),
                          (0, transfers.PART_BYTES), ('8192', transfers.PART_BYTES)):
            with self.subTest(want=want):
                self.assertEqual(transfers.clamp_part_bytes(want), got)


class Store(unittest.TestCase):
    def setUp(self):
        self.st = transfers.TransferStore(clock=lambda: 100.0)

    def test_size_fixed_per_transfer_and_parts_cut_by_it(self):
        data = bytes(range(256)) * 100                          # 25600 bytes
        meta, part0 = self.st.offer('A', 'zz.q', data, part_bytes=4 * KIB)
        self.assertEqual((meta['part_bytes'], meta['parts']), (4 * KIB, 7))
        self.assertEqual(base64.b64decode(part0), data[:4 * KIB])
        got = b''.join(base64.b64decode(self.st.part('A', meta['id'], n)[0]) for n in range(meta['parts']))
        self.assertEqual(got, data)

    def test_at_most_parts_max(self):
        size = 2 * 1024 * KIB
        meta, _ = self.st.offer('A', 'zz.q', b'x' * size, part_bytes=4 * KIB)
        self.assertLessEqual(meta['parts'], transfers.PARTS_MAX)
        self.assertEqual(meta['part_bytes'], math.ceil(size / transfers.PARTS_MAX))
        meta, _ = self.st.offer('A', 'zz.q', b'x' * (16 * 1024 * KIB), part_bytes=4 * KIB)
        self.assertEqual(meta['part_bytes'], transfers.PART_BYTES)    # never over PART_BYTES: more parts then

    def test_bad_n_is_gone_with_a_reason(self):
        meta, _ = self.st.offer('A', 'zz.q', b'x' * 9000, part_bytes=4 * KIB)
        for n in (3, -1, True, 'x'):
            with self.subTest(n=n), self.assertRaises(Gone) as cm:
                self.st.part('A', meta['id'], n)
            self.assertIn('no part n=', str(cm.exception))

    def test_per_login_and_all_logins(self):
        own = [self.st.offer('A', 'zz.q', b'x' * 9000)[0]['id'] for _ in range(transfers.TRANSFERS_PER_LOGIN + 1)]
        self.assertEqual(self.st.count('A'), transfers.TRANSFERS_PER_LOGIN)
        with self.assertRaises(Gone):
            self.st.part('A', own[0], 0)                        # the own oldest made room
        n = 0
        while self.st.count() < transfers.TRANSFERS_MAX:
            self.st.offer(f'L{n // transfers.TRANSFERS_PER_LOGIN}', 'zz.q', b'x' * 9000)
            n += 1
        before = self.st.count()
        with self.assertRaises(JobFailed) as cm:
            self.st.offer('NEW', 'zz.q', b'x' * 9000)
        self.assertIn('busy', str(cm.exception))
        self.assertEqual(self.st.count(), before)               # nothing of another login dropped
        from core.ui_port.net.api import _status_of
        self.assertEqual(_status_of(cm.exception), 429)


class OverTheListener(_Parts):
    """ the real GuiListener (harness of test_tw_parts_r77) """

    def setUp(self):
        super().setUp()
        from web import gui_listener
        p = mock.patch.object(gui_listener, 'POST_WAYS', gui_listener.POST_WAYS + ('parts',))   # DEV-Web's part
        p.start()
        self.addCleanup(p.stop)

    def login_want(self, c, want, call=None):
        body = {'call': call or 'MD4GUI', 'password': self.pw(), 'proto': ['gui/1'], 'popt_ver': '',
                'client': 'test', 'caps': ['parts'], 'parts': {'want': want}}
        if call is None:
            body['call'] = self.call
        status, a, _ = self.send(c, 'POST', '/gui/v1/login', body)
        self.assertEqual(status, 200, a)
        return a

    @property
    def call(self):
        from test_gui_listener_loopback_r66 import CALL
        return CALL

    @staticmethod
    def pw():
        from test_gui_net_api_r66 import PW
        return PW

    def fetch(self, c, a, t, wait=True):
        out, tries = [], 0
        for n in range(1, t['parts']):
            while True:
                status, b, _ = self.part(c, a, t['id'], n)
                if status == 429 and wait:
                    self.assertEqual(b['error'], 'Busy')
                    self.assertGreater(b['retry_s'], 0)
                    tries += 1
                    time.sleep(min(b['retry_s'], 0.5))
                    continue
                self.assertEqual(status, 200, b)
                out.append(b)
                break
        return out, tries

    def test_want_is_the_size_and_the_threshold(self):
        c = self.conn()
        a = self.login_want(c, 8 * KIB)
        self.assertEqual(a['parts']['part_bytes'], 8 * KIB)
        status, b, _ = self.query(c, a, 'zztw.big', size=6000)
        self.assertEqual(status, 200)
        self.assertIn('value', b)                               # under the login's size: in one piece
        b = self.first(c, a, 40_000)
        t = b['transfer']
        expect = text_of(big(40_000))
        self.assertEqual((t['part_bytes'], t['parts']), (8 * KIB, math.ceil(len(expect) / (8 * KIB))))
        rest, _ = self.fetch(c, a, t)
        got = base64.b64decode(b['part']['data']) + b''.join(base64.b64decode(p['data']) for p in rest)
        self.assertEqual(got, expect)

    def test_want_clamped_and_old_client_unchanged(self):
        c = self.conn()
        self.assertEqual(self.login_want(c, 10)['parts']['part_bytes'], 4 * KIB)
        c2 = self.conn()
        a2 = self.login_parts(c2, OTHER)
        self.assertEqual(a2['parts']['part_bytes'], transfers.PART_BYTES)     # no want: as before
        status, b, _ = self.query(c2, a2, 'zztw.big', size=40_000)
        self.assertIn('value', b)

    def test_post_parts_brake_and_open_transfer_keeps_its_size(self):
        c = self.conn()
        a = self.login_want(c, 8 * KIB)
        t = self.first(c, a, 40_000)['transfer']
        status, b, _ = self.send(c, 'POST', '/gui/v1/parts', {'want': 16 * KIB}, a['token'])
        self.assertEqual((status, b['part_bytes']), (200, 16 * KIB), b)        # the first change: free
        status, b, _ = self.send(c, 'POST', '/gui/v1/parts', {'want': 32 * KIB}, a['token'])
        self.assertEqual((status, b['error']), (429, 'Busy'), b)
        self.assertIn('too many', b['msg'])
        self.assertTrue(0 < b['retry_s'] <= 10)
        rest, _ = self.fetch(c, a, t)
        self.assertTrue(all(len(base64.b64decode(p['data'])) <= 8 * KIB for p in rest))
        self.assertEqual(self.first(c, a, 40_000, seed=2)['transfer']['part_bytes'], 16 * KIB)

    def test_post_parts_without_caps_refused(self):
        c = self.conn()
        a = self.login_parts(c, caps=False)
        status, b, _ = self.send(c, 'POST', '/gui/v1/parts', {'want': 16 * KIB}, a['token'])
        self.assertEqual(status, 403, b)

    def test_parts_cost_the_rate(self):
        """ SOLL 1: a client that loops is braked (429 retry_s); one that waits gets every part """
        c = self.conn()
        a = self.login_want(c, 4 * KIB)
        t = self.first(c, a, 300_000)['transfer']
        self.assertLessEqual(t['parts'], transfers.PARTS_MAX)
        statuses = [self.part(c, a, t['id'], 1)[0] for _ in range(60)]        # burst 40 at 20/s
        self.assertIn(429, statuses)
        time.sleep(2.5)                                                       # the rate fills again
        rest, tries = self.fetch(c, a, t)
        self.assertEqual(len(rest), t['parts'] - 1)

    def test_logout_drops_transfers_and_size(self):
        c = self.conn()
        a = self.login_want(c, 8 * KIB)
        self.first(c, a, 40_000)
        api = self.listener.api
        owner = a['client_id']
        self.assertEqual(api._part_size(owner), 8 * KIB)
        self.assertEqual(self.send(c, 'POST', '/gui/v1/logout', {}, a['token'])[0], 200)
        self.assertEqual((api.transfers.count(owner), api._part_size(owner)), (0, transfers.PART_BYTES))
        self.assertNotIn(owner, api._want_at)


class ApiParts(unittest.TestCase):
    """ GuiApi without a listener: the secret mark per part, the job_done threshold of the owner """

    def setUp(self):
        from core.ui_port.net.api import GuiApi
        self.api = GuiApi.__new__(GuiApi)
        self.api.transfers = transfers.TransferStore()
        self.api._parts, self.api._part_of, self.api._want_at = {'A'}, {'A': 4 * KIB}, {}
        self.api._clock = None
        self.login = SimpleNamespace(client_id='A', ended=False, role='admin')

    def test_secret_answer_split_marks_every_part(self):
        answer = {'ok': True, 'value': 'x' * 20000, 'secret': True}
        out = self.api._sized_answer(self.login, 'zz.q', answer)
        self.assertTrue(out['transfer']['secret'])
        self.assertTrue(out['secret'])
        with mock.patch.object(self.api, '_take_part_rate'), mock.patch.object(self.api, '_may_name',
                                                                               return_value=True):
            for n in range(1, out['transfer']['parts']):
                got = self.api._part(self.login, {'transfer': out['transfer']['id'], 'n': n})
                self.assertTrue(got['secret'])

    def test_job_done_threshold_of_the_owner(self):
        fields = {'id': 7, 'name': 'A:?zz.q:1', 'ok': True, 'result': 'y' * 20000}
        kind, out = self.api._shape_event('A', 'job_done', fields)
        self.assertNotIn('result', out)
        self.assertEqual(out['transfer']['part_bytes'], 4 * KIB)
        self.api._part_of['A'] = transfers.PART_BYTES
        kind, out = self.api._shape_event('A', 'job_done', fields)
        self.assertEqual(out['result'], 'y' * 20000)

    def test_threshold_floor(self):
        """ WEB>CORE-40: an answer up to THRESHOLD_MIN goes in one piece, also with 4 KiB parts """
        small = {'ok': True, 'value': 'x' * (transfers.THRESHOLD_MIN - 100), 'secret': False}
        self.assertIn('value', self.api._sized_answer(self.login, 'zz.q', dict(small)))
        kind, out = self.api._shape_event('A', 'job_done', {'id': 8, 'name': 'A:?zz.q:2', 'ok': True,
                                                            'result': 'y' * (transfers.THRESHOLD_MIN - 100)})
        self.assertIn('result', out)
        big = self.api._sized_answer(self.login, 'zz.q', {'ok': True, 'value': 'x' * 30000, 'secret': False})
        self.assertEqual(big['transfer']['part_bytes'], 4 * KIB)          # over it: parts of the login's size

    def test_transfers_full_is_busy_with_retry_s(self):
        with mock.patch.object(self.api.transfers, 'offer', side_effect=JobFailed('zz.q: busy, too many large')):
            with self.assertRaises(Busy) as cm:
                self.api._sized_answer(self.login, 'zz.q', {'ok': True, 'value': 'x' * 20000, 'secret': False})
        from core.ui_port.net.api import error_answer
        status, body = error_answer(cm.exception)
        self.assertEqual((status, body['retry_s'], body['error']), (429, 2.0, 'JobFailed'))   # the name as before
        self.assertIn('busy', body['msg'])

    def test_parts_max_under_the_burst(self):
        from core.ui_port import clients
        self.assertLess(transfers.PARTS_MAX, clients.RATE_BURST)

    def test_part_over_the_rate_is_busy(self):
        rec = SimpleNamespace(take_rate=lambda: 'too many queries')
        with mock.patch('core.ui_port.clients.registry', lambda core: SimpleNamespace(get=lambda cid: rec)):
            self.api.core = object()
            with self.assertRaises(Busy) as cm:
                self.api._part(self.login, {'transfer': 'x', 'n': 1})
        from core.ui_port.net.api import error_answer
        status, body = error_answer(cm.exception)
        self.assertEqual((status, body['error']), (429, 'Busy'))
        self.assertGreater(body['retry_s'], 0)

    def test_want_brake(self):
        now = [1000.0]
        self.api._clock = lambda: now[0]
        self.assertEqual(self.api._set_want('A', {'want': 8 * KIB}), 8 * KIB)
        with self.assertRaises(Busy):
            self.api._set_want('A', {'want': 16 * KIB})
        self.assertEqual(self.api._part_size('A'), 8 * KIB)
        now[0] += 10.5
        self.assertEqual(self.api._set_want('A', {'want': 16 * KIB}), 16 * KIB)


if __name__ == '__main__':
    unittest.main()
