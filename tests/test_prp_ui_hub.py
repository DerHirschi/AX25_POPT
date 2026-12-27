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
                             rng=lambda: 0.0, req_id_start=lambda: 0)      # fixed: frames built by hand below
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

    def test_never_left_the_planner_given_up(self):
        """ R72 bug hunt C1: the channel is never quiet (a NEVER_QUIET port, a port gone): the request cannot leave;
        after QUEUE_WAIT_S it ends with "no answer", the peer is free and the planner empty """
        hub = PRPDatagramHub(self.a._store, lambda *f: self.air.append(('a',) + f), lambda port: 0.0,
                             enabled=lambda: True, cfg=lambda: {'mode': 'aggressive'}, clock=self.clock,
                             rng=lambda: 0.0, req_id_start=lambda: 0)
        self.assertTrue(hub.request(A, B, 0, 1, b'17=1', lambda ok, ans: self.done.append((ok, ans))))
        with self.assertLogs(level='INFO') as logs:
            for _ in range(int(hub_mod.QUEUE_WAIT_S // 10) + 2):
                hub.process()
                self.clock.now += 10.0
        self.assertEqual(self.done, [(False, None)])
        self.assertFalse(hub.busy(B))
        self.assertEqual(hub._planner(0).waiting, 0)
        self.assertEqual(self.air, [])
        self.assertTrue(any('not sent' in line for line in logs.output))
        self.assertTrue(hub.request(A, B, 0, 1, b'17=0', lambda ok, ans: None))    # the peer is free again

    def test_no_repeat_after_the_answer_cache_window(self):
        """ C2: a repeat would reach the other end after its answer cache forgot the request (a SET or PULSE run
        twice): none leaves later than REPEAT_UNTIL_S after the first send; the caller gets "no answer" """
        sent = []
        with mock.patch.object(hub_mod, 'RETRY_BASE_S', 60.0):
            self._request()
        for _ in range(60):
            self.a.process()
            sent.extend(self.clock.now for f in self.air if f[0] == 'a')
            self.air.clear()                            # everything lost
            self.clock.now += 5.0
        self.assertTrue(sent)
        self.assertLessEqual(max(sent) - sent[0], hub_mod.REPEAT_UNTIL_S)
        self.assertLess(len(sent), 1 + hub_mod.RETRY_MAX)   # the late repeats were not sent
        self.assertEqual(self.done, [(False, None)])

    def test_answer_takes_back_a_queued_repeat(self):
        """ the answer comes while a repeat waits in the planner: that repeat does not go out afterwards """
        self._request()
        self.a.process()                                # the first send is out
        self.air.clear()
        p = self.a._pending[B]
        planner = self.a._planner(0)
        planner.put(p.out)                              # a repeat waiting
        self.a._finish(p, True, b'x')
        self.assertEqual(planner.waiting, 0)

    def test_repeat_waits_for_the_answer_side_quiet_time(self):
        """ C3 (R72 bug hunt, KOORDINATION): the first repeat is due no earlier than quiet_s of the mode + 2 x air
        time + 4 s per digi (normal mode: 10 s quiet) - before, 6 s + ..., due before the answer could leave """
        hub = PRPDatagramHub(self.a._store, lambda *f: self.air.append(('n',) + f), lambda port: 100.0,
                             enabled=lambda: True, cfg=lambda: {'mode': 'normal'}, clock=self.clock,
                             rng=lambda: 0.0, req_id_start=lambda: 0)
        quiet = hub._planner(0).limits['quiet_s']
        self.assertGreater(quiet, hub_mod.RETRY_BASE_S)
        for vias in ((), ('MD7A', 'MD7B')):
            with self.subTest(vias=vias):
                self.assertTrue(hub.request(A, B, 0, 1, b'17=1', lambda ok, ans: None, vias=vias))
                p = hub._pending[B]
                self.assertGreaterEqual(p.wait, quiet + hub_mod.RETRY_DIGI_S * len(vias))
                hub._finish(p, False)
        aggressive = self.a._planner(0).limits['quiet_s']          # a short quiet time: the 6 s floor stays
        self._request()
        self.assertGreaterEqual(self.a._pending[B].wait, max(hub_mod.RETRY_BASE_S, aggressive))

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
        """ C.3.1: signed on release; a disk error there ends the request with on_done(False), nothing sent """
        self.a._store.sign = mock.Mock(side_effect=OSError('disk'))
        self.assertTrue(self._request())
        self.a.process()
        self.assertEqual(self.air, [])
        self.assertEqual(self.done, [(False, None)])
        self.assertFalse(self.a.busy(B))

    def test_no_key_request_refused(self):
        self.assertFalse(self.a.request(A, 'MD9QQQ', 0, 1, b'x', lambda ok, ans: None))

    # ---------------------------------------------------------------- appendix C.3.1 / B.4 point 7 / B.5
    def _out_of(self, name):
        return [dgram.decode(f[5]) for f in self.air if f[0] == name]

    def test_request_repeat_takes_new_counter(self):
        """ T17a: every send of a request has its own counter and tag, same request id and data """
        self.b.unregister_service(1)
        self._request()
        sent = []
        for _ in range(30):                             # 10 s steps: all repeats inside REPEAT_UNTIL_S (C2)
            self.a.process()
            sent += [f for f in self.air if f[0] == 'a']
            self.air.clear()
            self.clock.now += 10.0
        dgs = [dgram.decode(f[5]) for f in sent]
        self.assertEqual(len(dgs), 1 + hub_mod.RETRY_MAX)
        self.assertEqual(len({d.counter for d in dgs}), len(dgs))
        self.assertEqual({(d.req_id, d.data) for d in dgs}, {(0, b'17=1')})

    def test_lost_answer_repeat_new_counter_not_executed(self):
        """ T17b: answer lost, repeat with a new counter -> stored answer again, service runs once """
        self._request()
        self.a.process()
        first = self.air.pop(0)
        self.b.rx(0, self._conf(A, B, first[5]))
        self.b.process()
        ans1 = self._out_of('b')
        self.air.clear()
        self.a.process()                                 # repeat timer set
        self.clock.now += 60.0
        self.a.process()                                 # repeat with a new counter
        rep = self.air.pop(0)
        self.assertNotEqual(dgram.decode(rep[5]).counter, dgram.decode(first[5]).counter)
        self.clock.now += 10.0
        self.b.rx(0, self._conf(A, B, rep[5]))
        self.b.process()
        ans2 = self._out_of('b')
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(ans2[0].req_counter, dgram.decode(rep[5]).counter)
        self.assertGreater(ans2[0].counter, ans1[0].counter)          # T17g: new answer counter
        self.a.rx(0, self._conf(B, A, [f for f in self.air if f[0] == 'b'][0][5]))
        self.a.process()
        self.assertEqual(self.done, [(True, b'state:17=1')])

    def test_answer_to_first_send_still_counts(self):
        """ an answer carrying the counter of an earlier send of the open request is taken """
        self._request()
        self.a.process()
        first = self.air.pop(0)
        self.b.rx(0, self._conf(A, B, first[5]))
        self.b.process()
        late = [f for f in self.air if f[0] == 'b'][0]
        self.air.clear()
        self.a.process()
        self.clock.now += 60.0
        self.a.process()                                 # repeat already out
        self.assertEqual(len(self.air), 1)
        self.air.clear()
        self.a.rx(0, self._conf(B, A, late[5]))
        self.a.process()
        self.assertEqual(self.done, [(True, b'state:17=1')])

    def test_req_id_starts_random_per_peer(self):
        """ SECURITY>KOORDINATION-540 K5: the first REQ_ID per peer is random (secrets), then it counts on and wraps
        at 255 - after a restart a request does not meet the peer's answer cache with an old REQ_ID """
        from unittest import mock
        store = UISigStore(os.path.join(self.dir, 'r.json'), clock=self.clock, security=lambda: self.sec)
        store.set_key(A, B, KEY)
        out = []
        with mock.patch.object(hub_mod.secrets, 'randbelow', return_value=254) as rand:
            hub = PRPDatagramHub(store, lambda *f: out.append(f), lambda port: 100.0, enabled=lambda: True,
                                 cfg=lambda: {'mode': 'aggressive'}, clock=self.clock, rng=lambda: 0.0)
            self.assertTrue(hub.request(A, B, 0, 1, b'1', lambda *_a: None))
            self.assertEqual(hub._pending[B].req_id, 254)
            hub._pending.clear()                                # answered: the next request may go
            self.assertTrue(hub.request(A, B, 0, 1, b'2', lambda *_a: None))
            self.assertEqual(hub._pending[B].req_id, 255)
            hub._pending.clear()
            self.assertTrue(hub.request(A, B, 0, 1, b'3', lambda *_a: None))
            self.assertEqual(hub._pending[B].req_id, 0)        # wraps at 255
        rand.assert_called_once_with(256)                       # once per peer, then it counts on

    def test_same_req_id_other_data_is_new(self):
        """ B.4.7: same REQ_ID with other DATA is a new request """
        store = self.a._store
        for data in (b'17=1', b'17=0'):
            ctr, tag = store.sign(A, B, 1, 5, data)
            self.b.rx(0, self._conf(A, B, dgram.encode(dgram.Datagram(1, 5, ctr, data, tag))))
            self.b.process()
            self.clock.now += 10.0
        self.assertEqual(self.calls, [(A, b'17=1'), (A, b'17=0')])

    def test_limits_shared_by_both_matches(self):
        """ T17e: alternating new-counter repeats and old-style replays: at most RETRY_MAX answers again """
        info = self._recorded_request()
        self.b.rx(0, self._conf(A, B, info))
        self.b.process()                                 # executed, answer 1
        store = self.a._store
        for i in range(10):
            self.clock.now += hub_mod.RETRY_BASE_S
            if i % 2:
                self.b.rx(0, self._conf(A, B, info))     # old-style
            else:
                ctr, tag = store.sign(A, B, 1, 0, b'17=1')
                self.b.rx(0, self._conf(A, B, dgram.encode(dgram.Datagram(1, 0, ctr, b'17=1', tag))))
            self.b.process()
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(len(self._out_of('b')), 1 + hub_mod.RETRY_MAX)

    def test_replay_after_ttl_not_answered(self):
        """ T17f: a recorded request played back after DUP_TTL_S: no answer, service not run """
        info = self._recorded_request()
        self.b.rx(0, self._conf(A, B, info))
        self.b.process()
        self.air.clear()
        self.clock.now += hub_mod.DUP_TTL_S + 1
        self.b.rx(0, self._conf(A, B, info))
        self.b.process()
        self.assertEqual(self.air, [])
        self.assertEqual(len(self.calls), 1)

    def test_new_request_after_ttl_runs_again(self):
        """ after DUP_TTL_S a repeat with a new counter is a new request (valid tag, new counter) """
        info = self._recorded_request()
        self.b.rx(0, self._conf(A, B, info))
        self.b.process()
        self.clock.now += hub_mod.DUP_TTL_S + 1
        ctr, tag = self.a._store.sign(A, B, 1, 0, b'17=1')
        self.b.rx(0, self._conf(A, B, dgram.encode(dgram.Datagram(1, 0, ctr, b'17=1', tag))))
        self.b.process()
        self.assertEqual(len(self.calls), 2)

    def _quiet_hub(self, quiet, can_answer=None):
        """ station B on a channel with the given quiet time (0: a port that never sees its channel) """
        store = UISigStore(os.path.join(self.dir, 'q.json'), clock=self.clock, security=lambda: self.sec)
        store.set_key(B, A, KEY)
        hub = PRPDatagramHub(store, lambda *f: self.air.append(('b',) + f), lambda port: quiet,
                             enabled=lambda: self.on, cfg=lambda: {'mode': 'aggressive'}, clock=self.clock,
                             rng=lambda: 0.0, req_id_start=lambda: 0,
                             **({} if can_answer is None else {'can_answer': can_answer}))
        hub.register_service(1, 'GPIO', self._service)
        return hub

    def test_request_on_a_port_without_answer_not_run(self):
        """ L2 (R72 load bug hunt): a request heard on a port that can never answer (TNC2-EMU, mesh): the service
        does not run, nothing is sent; the same request on a port that can answer runs """
        b = self._quiet_hub(100.0, can_answer=lambda port: port != 7)
        info = self._recorded_request()
        b.rx(7, self._conf(A, B, info))
        b.process()
        self.assertEqual((self.calls, self.air), ([], []))
        b.rx(0, self._conf(A, B, info))                 # counter not written on port 7: still valid here
        b.process()
        self.assertEqual(len(self.calls), 1)
        b = self._quiet_hub(100.0, can_answer=mock.Mock(side_effect=LookupError('port')))
        with self.assertLogs(level='WARNING'):          # not known: fail closed, not run
            b.rx(0, self._conf(A, B, info))
            b.process()
        self.assertEqual(len(self.calls), 1)

    def test_answer_that_cannot_leave_is_taken_back(self):
        """ L2: an answer on a channel that is never free leaves the port queue after QUEUE_WAIT_S """
        b = self._quiet_hub(0.0)
        info = self._recorded_request()
        b.rx(0, self._conf(A, B, info))
        b.process()
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(b._planner(0).waiting, 1)
        self.clock.now += hub_mod.QUEUE_WAIT_S - 1
        b.process()
        self.assertEqual(b._planner(0).waiting, 1)
        self.clock.now += 1
        b.process()
        self.assertEqual(b._planner(0).waiting, 0)
        self.assertEqual(b._answers_out, [])

    def test_switched_off_ends_open_requests_and_queued_frames(self):
        """ L3 (R72 load bug hunt): PRP-UI off - the open request ends 'no answer' at once, the peer is free, and
        neither the request nor a queued answer goes out when it is switched on again """
        a = self._quiet_hub(0.0)                        # station B's side as the client: its request stays queued
        a._store.set_key(B, A, KEY)
        self.assertTrue(a.request(B, A, 0, 1, b'17=1', lambda ok, ans: self.done.append((ok, ans))))
        a.rx(0, self._conf(A, B, self._recorded_request()))     # and an answer it cannot send
        a.process()
        self.assertEqual(a._planner(0).waiting, 2)
        self.on = False
        with self.assertLogs(level='INFO'):
            a.process()
        self.assertEqual(self.done, [(False, None)])
        self.assertFalse(a.busy(A))
        self.assertEqual(a._planner(0).waiting, 0)
        self.on = True
        a.process()
        self.assertEqual(self.air, [])

    def test_verified_repeat_keeps_the_cache_entry(self):
        """ SECURITY>PRP-79 KANN 1: a repeat with a valid new counter keeps the entry DUP_TTL_S from then on, so a
        repeat later than DUP_TTL_S after the first answer still finds it: stored answer, service not run again """
        info = self._recorded_request()
        self.b.rx(0, self._conf(A, B, info))
        self.b.process()
        self.clock.now += hub_mod.DUP_TTL_S - 20
        for _ in range(2):
            ctr, tag = self.a._store.sign(A, B, 1, 0, b'17=1')
            self.b.rx(0, self._conf(A, B, dgram.encode(dgram.Datagram(1, 0, ctr, b'17=1', tag))))
            self.b.process()
            self.clock.now += 40                        # the second one is 200 s after the first answer
        self.assertEqual(len(self.calls), 1)
        self.clock.now += hub_mod.DUP_TTL_S             # after that the entry is gone
        ctr, tag = self.a._store.sign(A, B, 1, 0, b'17=1')
        self.b.rx(0, self._conf(A, B, dgram.encode(dgram.Datagram(1, 0, ctr, b'17=1', tag))))
        self.b.process()
        self.assertEqual(len(self.calls), 2)

    def test_answers_again_never_same_bytes(self):
        """ T17g: every answer sent again is signed anew: no two answer frames alike """
        info = self._recorded_request()
        for _ in range(6):
            self.b.rx(0, self._conf(A, B, info))
            self.b.process()
            self.clock.now += hub_mod.RETRY_BASE_S
        frames = [f[5] for f in self.air if f[0] == 'b']
        self.assertEqual(len(frames), 1 + hub_mod.RETRY_MAX)
        self.assertEqual(len(set(frames)), len(frames))
        ctrs = [dgram.decode(f).counter for f in frames]
        self.assertEqual(ctrs, sorted(set(ctrs)))

    def test_counter_order_on_air(self):
        """ C.3.1: signed on release, so frames of one direction leave in counter order (prio answers first) """
        self.a.register_service(1, 'GPIO', self._service)
        self.b.request(B, A, 0, 1, b'q', lambda ok, ans: None)
        self._request()                                  # a: request queued (not prio)
        self.b.process()
        self.a.rx(0, self._conf(B, A, self.air.pop(0)[5]))
        self.a.process()                                 # a: answer (prio) and request in one burst
        ctrs = [d.counter for d in self._out_of('a')]
        self.assertEqual(len(ctrs), 2)
        self.assertEqual(ctrs, sorted(ctrs))

    def test_answer_sign_error_logged_not_sent(self):
        info = self._recorded_request()
        self.b._store.sign = mock.Mock(side_effect=OSError('disk'))
        with mock.patch('prp.prp_ui.burst.log_throttled') as log:
            self.b.rx(0, self._conf(A, B, info))
            self.b.process()
        self.assertEqual(self._out_of('b'), [])
        self.assertTrue(log.called)

    def test_other_pid_or_text_ignored(self):
        self.assertFalse(self.b.rx(0, dict(self._conf(A, B, b'hallo'))))
        conf = self._conf(A, B, dgram.encode(dgram.Datagram(1, 0, 1, b'', b'\0' * 6)))
        conf['pid_hex'] = '0xcf'
        self.assertFalse(self.b.rx(0, conf))



class ServiceOptionsTest(unittest.TestCase):
    """ PRP_GPIO.md section 2: max_digis, handler(peer, data, info), None = no answer, enabled() """
    setUp = HubTest.setUp
    _hub, _service, _conf, _run = HubTest._hub, HubTest._service, HubTest._conf, HubTest._run
    _request, _recorded_request, _out_of = HubTest._request, HubTest._recorded_request, HubTest._out_of

    def _counters(self):
        with open(os.path.join(self.dir, 'b.json'), 'rb') as f:
            return f.read()

    def _new_style(self, answer=b'ok', **kw):
        got = []

        def handler(peer, data, info):
            got.append((peer, data, info))
            return answer
        self.b.register_service(1, 'GPIO', handler, **kw)
        return got

    def test_info_has_digis_and_port(self):
        got = self._new_style(max_digis=2)
        self._request()
        self._run()
        self.assertEqual(got, [(A, b'17=1', {'digis': 0, 'port_id': 0})])
        self.assertEqual(self.done, [(True, b'ok')])

    def test_two_digis_taken(self):
        got = self._new_style(max_digis=2)
        info = self._recorded_request()
        self.b.rx(0, self._conf(A, B, info, [('MD7DIG', True), ('MD8DIG', True)]))
        self.b.process()
        self.assertEqual([g[2]['digis'] for g in got], [2])

    def test_three_digis_dropped_before_tag_check(self):
        got = self._new_style(max_digis=2)
        info = self._recorded_request()
        before = self._counters()
        vias = [('MD7DIG', True), ('MD8DIG', True), ('MD9DIG', True)]
        self.b.rx(0, self._conf(A, B, info, vias))
        self.b.process()
        self.assertEqual((got, self._out_of('b')), ([], []))
        self.assertEqual(self._counters(), before)              # no counter written
        self.assertFalse(self.sec.notice.called)
        # counter-check: the same frame over 2 digis runs
        self.b.rx(0, self._conf(A, B, info, vias[:2]))
        self.b.process()
        self.assertEqual(len(got), 1)

    def test_forged_tag_over_three_digis_not_even_checked(self):
        self._new_style(max_digis=2)
        info = dgram.encode(dgram.Datagram(1, 0, 1, b'17=1', b'\0' * 6))
        self.b.rx(0, self._conf(A, B, info, [('MD7DIG', True), ('MD8DIG', True), ('MD9DIG', True)]))
        self.b.process()
        self.assertFalse(self.sec.notice.called)

    def test_none_answer_sends_nothing_and_is_not_cached(self):
        got = self._new_style(answer=None, max_digis=2)
        info = self._recorded_request()
        self.b.rx(0, self._conf(A, B, info))
        self.b.process()
        self.assertEqual(self._out_of('b'), [])
        self.assertEqual(self.b._answered.get(A, {}), {})
        self.assertEqual(len(got), 1)

    def test_old_style_handler_none_is_empty_answer(self):
        self.b.register_service(1, 'GPIO', lambda peer, data: None)
        self._request()
        self._run()
        self.assertEqual(self.done, [(True, b'')])

    def test_enabled_off_is_not_registered(self):
        on = [False]
        got = self._new_style(max_digis=2, enabled=lambda: on[0])
        info = self._recorded_request()
        before = self._counters()
        self.b.rx(0, self._conf(A, B, info))
        self.b.process()
        self.assertEqual((got, self._out_of('b'), self._counters()), ([], [], before))
        on[0] = True
        self.b.rx(0, self._conf(A, B, info))
        self.b.process()
        self.assertEqual(len(got), 1)

    def test_enabled_error_or_not_true_is_off(self):
        info = self._recorded_request()
        for enabled in (mock.Mock(side_effect=OSError('cfg')), lambda: 1, lambda: 'yes'):
            with self.subTest(enabled=enabled):
                got = self._new_style(max_digis=2, enabled=enabled)
                self.b.rx(0, self._conf(A, B, info))
                self.b.process()
                self.assertEqual(got, [])

    def test_bad_max_digis(self):
        for bad in (-1, 8):
            with self.assertRaises(ValueError):
                self.b.register_service(1, 'GPIO', self._service, max_digis=bad)


if __name__ == '__main__':
    unittest.main()
