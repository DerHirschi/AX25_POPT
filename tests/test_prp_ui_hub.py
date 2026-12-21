"""
PRIO 76 U3: PRP datagrams over UI (prp/prp_ui/frame.py, prp/prp_ui/hub.py). Two hubs with their own key files
on a simulated channel: request/answer, lost frames and repeats (executed once), admission (off, no key, no
service), forged tags, digi path, fail closed.
"""
import os
import shutil
import tempfile
import unittest
from unittest import mock

from prp.prp_const import PRP_FLAG
from prp.prp_ui import frame as dgram
from prp.prp_ui import hub as hub_mod
from prp.prp_ui.hub import PRPDatagramHub
from prp.prp_ui.ui_sig import UISigStore

KEY = bytes(range(16))
A, B = 'MD1ABC', 'MD2XYZ'


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class FrameTest(unittest.TestCase):
    def test_round_trip_with_flag_bytes(self):
        dg = dgram.Datagram(1, 255, 0x8D8F8D8F, b'\x8d\x8f\x8d\x81', b'\x8d' * 6)
        info = dgram.encode(dg)
        self.assertEqual(info[:2], PRP_FLAG)
        self.assertNotIn(b'\x8d', info[2:])
        back = dgram.decode(info)
        self.assertEqual((back.service, back.req_id, back.counter, back.data, back.tag, back.answer),
                         (1, 255, 0x8D8F8D8F, b'\x8d\x8f\x8d\x81', b'\x8d' * 6, False))
        ans = dgram.decode(dgram.encode(dgram.Datagram(2, 3, 4, b'ok', b'123456', answer=True, req_counter=9)))
        self.assertEqual((ans.answer, ans.req_counter), (True, 9))

    def test_bad_frames(self):
        info = dgram.encode(dgram.Datagram(1, 2, 3, b'abc', b'123456'))
        for bad in (b'', b'hallo', info[:-1], info[:-2] + b'\0\0', info + b'x',
                    info[:5] + b'\x8d' + info[6:]):
            with self.assertRaises(ValueError):
                dgram.decode(bad)
        with self.assertRaises(ValueError):
            dgram.encode(dgram.Datagram(1, 2, 3, b'x' * (dgram.DATA_MAX + 1), b'123456'))
        with self.assertRaises(ValueError):
            dgram.encode(dgram.Datagram(1, 2, 3, b'x', b'123456', answer=True))
        self.assertFalse(dgram.is_ui_dgram(PRP_FLAG + b'\x1b'))     # another OPT


class HubTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.clock = Clock()
        self.sec = mock.MagicMock()
        self.air = []               # frames on the channel: (from hub, port, own, peer, vias, info)
        self.lose = 0               # drop the next n frames
        self.on = True
        self.calls = []
        self.done = []
        self.a = self._hub('a', A, B)
        self.b = self._hub('b', B, A)
        self.b.register_service(1, 'GPIO', self._service)

    def _hub(self, name, own, peer):
        store = UISigStore(os.path.join(self.dir, name + '.json'), clock=self.clock, security=lambda: self.sec)
        store.set_key(own, peer, KEY)
        hub = PRPDatagramHub(store, lambda *f, _n=name: self.air.append((_n,) + f), lambda port: 100.0,
                             enabled=lambda: self.on, cfg=lambda: {'mode': 'aggressive'}, clock=self.clock,
                             rng=lambda: 0.0)
        return hub

    def _service(self, peer, data):
        self.calls.append((peer, data))
        return b'state:' + data

    def _conf(self, frm, to, info, vias=()):
        return {'pid_hex': '0xf0', 'payload': info, 'from_call_str': frm, 'to_call_str': to,
                'via_calls_str_c_bit': list(vias), 'axip_add': ('', 0)}

    def _run(self, rounds=6, step=5.0):
        """ both hubs work, the channel carries every frame to the other one """
        for _ in range(rounds):
            for hub in (self.a, self.b):
                hub.process()
            while self.air:
                src, _port, own, peer, vias, info = self.air.pop(0)
                if self.lose:
                    self.lose -= 1
                    continue
                dst = self.b if src == 'a' else self.a
                dst.rx(0, self._conf(own, peer, info, [(c, True) for c in vias]))
            self.clock.now += step

    def _request(self, data=b'17=1'):
        return self.a.request(A, B, 0, 1, data, lambda ok, ans: self.done.append((ok, ans)))

    def test_request_answer(self):
        self.assertTrue(self._request())
        self._run()
        self.assertEqual(self.calls, [(A, b'17=1')])
        self.assertEqual(self.done, [(True, b'state:17=1')])
        self.assertFalse(self.a.busy(B))

    def test_lost_request_repeated(self):
        self.lose = 1
        self._request()
        self._run(rounds=8)
        self.assertEqual(self.calls, [(A, b'17=1')])
        self.assertEqual(self.done, [(True, b'state:17=1')])

    def test_lost_answer_executed_once(self):
        self._request()
        self.a.process()                                 # request out
        src, _p, own, peer, vias, info = self.air.pop(0)
        self.b.rx(0, self._conf(own, peer, info))
        self.b.process()                                 # executed, answer out
        self.air.clear()                                 # answer lost
        self._run(rounds=8)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.done, [(True, b'state:17=1')])

    def test_gives_up(self):
        self.b.unregister_service(1)
        self._request()
        self._run(rounds=40, step=10.0)
        self.assertEqual(self.done, [(False, None)])
        sent = [f for f in self.air]
        self.assertEqual(sent, [])

    def test_one_open_request_per_peer(self):
        self.assertTrue(self._request())
        self.assertFalse(self._request())

    def test_off_and_unknown_pair_and_service(self):
        self.on = False
        self.assertFalse(self._request())
        self.on = True
        self._request()
        self.a.process()
        info = self.air.pop(0)[5]
        self.on = False
        self.assertFalse(self.b.rx(0, self._conf(A, B, info)))
        self.on = True
        self.assertTrue(self.b.rx(0, self._conf('MD5ZZZ', B, info)))     # taken, then dropped: no key
        self.b.process()
        self.assertEqual((self.calls, self.air), ([], []))
        self.b.unregister_service(1)
        self.b.rx(0, self._conf(A, B, info))
        self.b.process()
        self.assertEqual((self.calls, self.air), ([], []))

    def test_forged_tag_not_executed(self):
        info = dgram.encode(dgram.Datagram(1, 0, 1, b'17=1', b'\0' * 6))
        self.b.rx(0, self._conf(A, B, info))
        self.b.process()
        self.assertEqual((self.calls, self.air), ([], []))
        self.assertTrue(self.sec.notice.called)

    def test_answer_to_another_request_ignored(self):
        self._request()
        self._run(rounds=1)
        store = self.b._store
        ctr, tag = store.sign(B, A, 1, 0, b'falsch', req_counter=99)
        self.a.rx(0, self._conf(B, A, dgram.encode(dgram.Datagram(1, 0, ctr, b'falsch', tag, answer=True,
                                                                  req_counter=99))))
        self.a.process()
        self.assertEqual(self.done, [])

    def test_digi_path(self):
        self._request()
        self.a.process()
        info = self.air.pop(0)[5]
        self.assertFalse(self.b.rx(0, self._conf(A, B, info, [('MD7DIG', True), ('MD8DIG', False)])))
        self.assertTrue(self.b.rx(0, self._conf(A, B, info, [('MD7DIG', True), ('MD8DIG', True)])))
        self.b.process()
        self.assertEqual(self.air[0][4], ('MD8DIG', 'MD7DIG'))           # answer back the reverse way

    def test_service_error_no_answer(self):
        self.b.register_service(1, 'GPIO', mock.Mock(side_effect=RuntimeError('pin')))
        self._request()
        self._run(rounds=2)
        self.assertEqual([f for f in self.air if f[0] == 'b'], [])

    def test_answer_too_long_not_sent(self):
        self.b.register_service(1, 'GPIO', lambda peer, data: b'x' * (dgram.DATA_MAX + 1))
        self._request()
        self._run(rounds=2)
        self.assertEqual(self.done, [])

    def _recorded_request(self):
        self._request()
        self.a.process()
        return self.air.pop(0)[5]

    def test_replayed_request_limited(self):
        """ SECURITY>PRP-24 SOLL-A: 20 replays of a recorded request -> at most RETRY_MAX + 1 answers in all """
        info = self._recorded_request()
        for _ in range(20):
            self.b.rx(0, self._conf(A, B, info))
            self.b.process()
            self.clock.now += hub_mod.RETRY_BASE_S
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(len([f for f in self.air if f[0] == 'b']), hub_mod.RETRY_MAX + 1)

    def test_replay_too_soon_not_answered(self):
        info = self._recorded_request()
        for _ in range(5):                               # all within RETRY_BASE_S: one answer only
            self.b.rx(0, self._conf(A, B, info))
            self.b.process()
            self.clock.now += 1.0
        self.assertEqual(len([f for f in self.air if f[0] == 'b']), 1)

    def test_echo_of_own_frame_dropped(self):
        """ NIT-1: own request heard back over a digi - dropped before the key and counter are looked at """
        self.a._own_calls = lambda: {A.lower()}
        info = self._recorded_request()
        self.a._store = mock.Mock(wraps=self.a._store)
        self.a.rx(0, self._conf(A, B, info, [('MD7DIG', True)]))
        self.a.process()
        self.a._store.has_key.assert_not_called()
        self.a._store.verify.assert_not_called()

    def test_own_calls_error_drops(self):
        self.b._own_calls = mock.Mock(side_effect=RuntimeError('cfg'))
        info = self._recorded_request()
        with mock.patch.object(hub_mod, 'log_throttled') as log:
            self.b.rx(0, self._conf(A, B, info))
            self.b.process()
        self.assertEqual(self.calls, [])
        self.assertTrue(log.called)

    def test_rx_queue_bounded(self):
        info = dgram.encode(dgram.Datagram(1, 0, 1, b'', b'\0' * 6))
        for _ in range(hub_mod.RX_QUEUE_MAX + 5):
            self.b.rx(0, self._conf(A, B, info))
        self.assertEqual(len(self.b._rx), hub_mod.RX_QUEUE_MAX)

    def test_enabled_error_is_off(self):
        hub = PRPDatagramHub(mock.Mock(), mock.Mock(), lambda p: 100.0, enabled=mock.Mock(side_effect=KeyError))
        info = dgram.encode(dgram.Datagram(1, 0, 1, b'', b'\0' * 6))
        self.assertFalse(hub.rx(0, self._conf(A, B, info)))

    def test_sign_error_request_refused(self):
        self.a._store.sign = mock.Mock(side_effect=OSError('disk'))
        self.assertFalse(self._request())
        self.assertFalse(self.a.busy(B))

    def test_other_pid_or_text_ignored(self):
        self.assertFalse(self.b.rx(0, dict(self._conf(A, B, b'hallo'))))
        conf = self._conf(A, B, dgram.encode(dgram.Datagram(1, 0, 1, b'', b'\0' * 6)))
        conf['pid_hex'] = '0xcf'
        self.assertFalse(self.b.rx(0, conf))


if __name__ == '__main__':
    unittest.main()
