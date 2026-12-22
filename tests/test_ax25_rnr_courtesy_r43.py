"""
RNR channel courtesy (doc/protokolle/AX25_RNR_HOEFLICHKEIT.md, R43, user request 22.12.), unit tests 1-12 of
section 10: busy reasons, hold timer, upper limit, what counts as foreign traffic, own sending untouched, where it
never acts, link reset, settings. A real PoPT link (state machine, virtual clock: tests/test_ax25_fbb_live_2212);
the port's notice is courtesy_heard, the port side (counts_for, frame_is_ours, AX25Port._courtesy_notice) apart.
Calls MD<n>xxx: MD1AAA own station, MD1BBB the peer, MD3OTH / MD4OTH other stations, MD5DIG a digipeater.
"""
import logging
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l3.rnr_courtesy import COURTESY_BOOL, COURTESY_INT, courtesy_cfg, counts_for, frame_is_ours
from ax25.ax25_ports.ax25Port import AX25Port
from tests.test_ax25_fbb_live_2212 import _Link, _frame, setUpModule, tearDownModule  # noqa: F401

OWN = frozenset({'MD1AAA', 'MD1AAA-1', 'MD1NOD'})


class _Base(unittest.TestCase):
    def link(self, on=True, **port_cfg):
        link = _Link(**port_cfg)
        self.addCleanup(link.stop)
        link.run(0.01, [(0, _frame('SABM', pf=True, cmd=True))])
        if on is not None:
            link.c.set_courtesy(on)
        return link

    @staticmethod
    def peer_i(link, ns, t=None, pf=False):
        """ an I frame of the peer at once (t None) or as an event """
        frame = _frame('I', ns=ns, nr=0, pf=pf, cmd=True, data=b'hello')
        if t is None:
            link.c.handle_rx(frame)
            link._flush()
            return None
        return t, frame

    @staticmethod
    def flags(link, since=0.0):
        return [o[1] for o in link.out if o[0] >= since]

    def heard_at(self, link, times, until):
        """ foreign frames at the given times (the port's notice), the link runs until 'until' """
        for t in times:
            link.run(t)
            link.c.courtesy_heard()
        link.run(until)


class TestReasons(_Base):
    """ spec 10.1 (3.1): RNR while one reason is set, RR when the last goes """

    def test_ft_then_courtesy(self):
        link = self.link()
        c = link.c
        c.set_busy('ft', True)
        link.run(0.2)
        self.assertEqual([o[1] for o in link.out[1:]], ['RNR'])      # after the UA
        n = len(link.out)
        c.set_busy('courtesy', True)
        c.set_busy('courtesy', False)
        link.run(0.4)
        self.assertEqual(len(link.out), n, 'courtesy on and off while ft is set sends nothing')
        self.assertEqual(c.busy_reasons(), ('ft',))
        c.set_busy('ft', False)
        link.run(0.6)
        self.assertEqual(link.out[-1][1], 'RR')
        self.assertEqual(c.busy_reasons(), ())

    def test_courtesy_then_ft(self):
        link = self.link()
        c = link.c
        c.set_busy('courtesy', True)
        c.set_busy('ft', True)
        link.run(0.2)
        self.assertEqual([o[1] for o in link.out[1:]], ['RNR'])
        c.set_busy('courtesy', False)
        link.run(0.4)
        self.assertEqual([o[1] for o in link.out[1:]], ['RNR'], 'ft is still set: no RR')
        c.set_busy('ft', False)
        link.run(0.6)
        self.assertEqual([o[1] for o in link.out[1:]], ['RNR', 'RR'])

    def test_old_set_rnr_is_the_reason_user(self):
        link = self.link()
        link.c.set_RNR()
        self.assertEqual(link.c.busy_reasons(), ('user',))
        self.assertTrue(link.c.is_RNR)
        link.c.unset_RNR()
        self.assertFalse(link.c.is_RNR)

    def test_request_rnr_per_reason(self):
        link = self.link()
        c = link.c
        c.request_rnr(True, 'digi')
        c.request_rnr(True)                             # default reason 'app' (pipe)
        c.request_rnr(False, 'digi')
        self.assertEqual(c.busy_reasons(), ('app',))
        self.assertTrue(c.rnr_wanted('app'))
        self.assertFalse(c.rnr_wanted('digi'))


class TestHold(_Base):
    """ spec 10.2, 10.4 (3.3) """

    def test_foreign_frame_hold_and_rr(self):
        link = self.link()
        link.run(1.0, [self.peer_i(link, 0, t=0.5)])
        start = len(link.out)
        self.heard_at(link, (2.0, 5.0), 14.9)
        sent = [o[1] for o in link.out[start:]]
        self.assertEqual(sent.count('RNR'), 1, sent)     # one RNR at the start, nothing for the second frame
        self.assertNotIn('RR', sent)
        link.run(15.3)
        self.assertEqual(link.out[-1][1], 'RR')          # 10 s after the last foreign frame
        self.assertEqual(link.c.busy_reasons(), ())
        stats = link.c.courtesy_stats()
        self.assertEqual((stats['starts'], stats['max_ends'], stats['holding']), (1, 0, False))
        self.assertAlmostEqual(stats['time_s'], 13.0, delta=0.2)

    def test_rnr_answers_with_nr_v_r(self):
        link = self.link()
        link.run(1.0, [self.peer_i(link, 0, t=0.5)])
        self.heard_at(link, (1.5,), 1.8)
        rnr = [o for o in link.out if o[1] == 'RNR']
        self.assertEqual(rnr[0][3], 1)                   # N(R) = V(R)
        self.assertFalse(rnr[0][5])                      # a response, no command

    def test_idle_peer_no_rnr(self):
        link = self.link()
        link.run(1.0, [self.peer_i(link, 0, t=0.5)])
        link.run(40.0)                                   # the peer's last I frame is older than active_s 30
        self.assertFalse(link.c.courtesy_heard())
        link.run(41.0)
        self.assertNotIn('RNR', self.flags(link))


class TestUpperLimit(_Base):
    """ spec 10.5 (3.3 step 4) """

    def test_steady_traffic(self):
        link = self.link(parm_rnr_courtesy_max_s=20, parm_rnr_courtesy_rr_min_s=5)
        link.run(1.0, [self.peer_i(link, 0, t=0.5)])
        logging.disable(logging.NOTSET)
        self.addCleanup(logging.disable, logging.CRITICAL)
        with self.assertLogs('PoPT', 'INFO') as cm:
            self.heard_at(link, [1.0 + 2 * i for i in range(13)], 27.5)   # every 2 s up to t 25 (rest to 26)
        out = [(o[0], o[1]) for o in link.out if o[1] in ('RNR', 'RR') and o[0] >= 1.0]   # not the ack of t 0.5
        self.assertEqual(out[0][1], 'RNR')
        self.assertEqual(out[1][1], 'RR')
        self.assertAlmostEqual(out[1][0], 21.0, delta=0.2)    # upper limit 20 s after the start at t 1
        self.assertEqual(len(out), 2, 'no courtesy within rr_min_s after the upper limit')
        self.heard_at(link, (28.0,), 28.3)
        self.assertEqual(link.out[-1][1], 'RNR')               # after the rest the next frame starts anew
        stats = link.c.courtesy_stats()
        self.assertEqual((stats['starts'], stats['max_ends']), (2, 1))
        self.assertEqual(len([line for line in cm.output if 'first time' in line]), 1)
        self.assertEqual(len([line for line in cm.output if 'upper limit' in line]), 1)


class TestWhileHolding(_Base):
    """ spec 10.6, 10.7, 10.8 (3.4) """

    def test_i_frame_taken_and_answered_rnr(self):
        link = self.link()
        link.run(1.0, [self.peer_i(link, 0, t=0.5)])
        self.heard_at(link, (1.5,), 2.0)
        link.run(3.0, [self.peer_i(link, 1, t=2.5)])
        self.assertEqual(bytes(link.c.rx_data), b'hellohello')
        last = link.out[-1]
        self.assertEqual((last[1], last[3]), ('RNR', 2))

    def test_poll_answered_rnr_f(self):
        link = self.link()
        link.run(1.0, [self.peer_i(link, 0, t=0.5)])
        self.heard_at(link, (1.5,), 2.0)
        link.run(3.0, [(2.5, _frame('RR', nr=0, pf=True, cmd=True))])
        last = link.out[-1]
        self.assertEqual((last[1], last[4], last[5]), ('RNR', True, False))

    def test_own_frames_go_on_t1_untouched(self):
        link = self.link()
        link.run(1.0, [self.peer_i(link, 0, t=0.5)])
        link.c.tx_raw += b'x' * 200
        link.run(1.5)
        self.assertTrue(link.c.tx_buf_unACK)
        t1, n2 = link.c.t1, link.c.n2
        self.assertTrue(t1)
        link.c.courtesy_heard()
        self.assertEqual((link.c.t1, link.c.n2), (t1, n2), 'adding the reason must not stop or restart T1')
        link.c.tx_raw += b'y' * 100
        link.run(link.c.t1 - link.t0 + 0.2)
        sent_i = [o for o in link.out if o[1] == 'I']
        self.assertGreaterEqual(len(sent_i), 2)
        polls = [o for o in link.out if o[1] == 'RNR' and o[4] and o[5]]
        self.assertTrue(polls, 'T1 ran out while busy: poll with RNR P (timer recovery)')


class TestNeverActs(_Base):
    """ spec 10.9 (5.1) """

    def assert_inactive(self, link):
        link.run(1.0, [self.peer_i(link, 0, t=0.5)])
        self.assertFalse(link.c.courtesy_heard())
        link.run(1.5)
        self.assertNotIn('RNR', self.flags(link))

    def test_off_by_default(self):
        self.assert_inactive(self.link(on=None))

    def test_port_setting(self):
        link = self.link(on=None, parm_rnr_courtesy=True)
        self.assertTrue(link.c.courtesy_active())

    def test_axip(self):
        self.assert_inactive(self.link(port_typ='AXIP'))

    def test_full_duplex(self):
        self.assert_inactive(self.link(parm_kiss_F_Duplex=1))

    def test_dama(self):
        link = self.link()
        link.c.own_port._dama = object()
        self.assert_inactive(link)

    def test_max_zero_is_off(self):
        self.assert_inactive(self.link(parm_rnr_courtesy_max_s=0))

    def test_interlink_only_with_its_own_setting(self):
        link = self.link(on=None, parm_rnr_courtesy=True)
        link.c.l3_link = object()
        self.assertFalse(link.c.courtesy_active())
        link.c.set_courtesy(True)
        self.assertTrue(link.c.courtesy_active())

    def test_switched_off_while_holding_sends_rr(self):
        link = self.link()
        link.run(1.0, [self.peer_i(link, 0, t=0.5)])
        self.heard_at(link, (1.5,), 2.0)
        link.c.set_courtesy(False)
        link.run(2.3)
        self.assertEqual(link.out[-1][1], 'RR')
        self.assertEqual(link.c.busy_reasons(), ())


class TestLinkReset(_Base):
    """ spec 10.10 (3.5) """

    def test_no_rnr_after_the_ua_for_courtesy(self):
        link = self.link()
        link.run(1.0, [self.peer_i(link, 0, t=0.5)])
        self.heard_at(link, (1.5,), 2.0)
        start = len(link.out)
        link.run(3.0, [(2.5, _frame('SABM', pf=True, cmd=True))])
        self.assertEqual([o[1] for o in link.out[start:]], ['UA'])
        self.assertEqual(link.c.busy_reasons(), ())
        self.assertEqual(link.c.l3_state_id, 5)

    def test_rnr_after_the_ua_for_ft(self):
        link = self.link()
        link.run(1.0, [self.peer_i(link, 0, t=0.5)])
        link.c.set_busy('ft', True)
        self.heard_at(link, (1.5,), 2.0)
        start = len(link.out)
        link.run(3.0, [(2.5, _frame('SABM', pf=True, cmd=True))])
        self.assertEqual([o[1] for o in link.out[start:]], ['UA', 'RNR'])
        self.assertEqual(link.c.busy_reasons(), ('ft',))


class TestOwnT3(_Base):
    """ spec 10.13 (3.4a): no own T3 poll within a courtesy period; after it T3 runs with the own value from the
        end; a running T3 is never shortened """

    def start(self, **port_cfg):
        link = self.link(**port_cfg)
        link.c._parm_T3 = 30.0                  # own T3 below max_s + rr_min_s (the sim link keeps 180 s)
        link.run(1.0, [self.peer_i(link, 0, t=0.5)])
        self.assertTrue(link.c.t3, 'idle link: T3 runs')
        return link

    def t3(self, link):
        return link.c.t3 - link.t0

    def test_without_peer_estimate(self):
        link = self.start()
        self.heard_at(link, (1.5,), 1.6)
        self.assertAlmostEqual(self.t3(link), 1.5 + 130, delta=0.2)     # max(30, max_s 120 + rr_min_s 10)
        self.heard_at(link, (5.0,), 14.9)
        self.assertGreater(self.t3(link), 100)                          # a restart within the courtesy keeps it
        link.run(15.2)                                                  # courtesy ends at 15.0 (hold 10 s)
        self.assertEqual(link.c.busy_reasons(), ())
        self.assertAlmostEqual(self.t3(link), 15.0 + 30, delta=0.2)
        self.assertFalse([o for o in link.out if o[4] and o[5]], 'no poll of ours in the courtesy period')

    def test_with_peer_estimate(self):
        link = self.start()
        link.c.courtesy_peer_t3 = 300.0
        self.heard_at(link, (1.5,), 1.6)
        self.assertAlmostEqual(self.t3(link), 1.5 + 300, delta=0.2)

    def test_running_t3_not_shortened(self):
        link = self.start()
        link.c.t3 = link.t0 + 500
        self.heard_at(link, (1.5,), 1.6)
        self.assertAlmostEqual(self.t3(link), 500, delta=0.01)

    def test_other_reasons_keep_t3(self):
        link = self.start()
        link.c.set_busy('ft', True)
        link.run(1.6)
        self.assertLess(self.t3(link), 40)


class TestSettings(unittest.TestCase):
    """ spec 10.11 (5.7) """

    def test_defaults(self):
        cfg = courtesy_cfg({})
        self.assertEqual(cfg, dict(rnr_courtesy_hold_s=10, rnr_courtesy_max_s=120, rnr_courtesy_rr_min_s=10,
                                   rnr_courtesy_active_s=30, rnr_courtesy=False, rnr_courtesy_ui=False,
                                   rnr_courtesy_own=False))

    def test_clip_broken_and_override(self):
        cfg = courtesy_cfg(dict(parm_rnr_courtesy_hold_s=1, parm_rnr_courtesy_max_s=9999,
                                parm_rnr_courtesy_rr_min_s='kaputt', parm_rnr_courtesy_ui='nein',
                                parm_rnr_courtesy=None), dict(rnr_courtesy_active_s=500))
        self.assertEqual((cfg['rnr_courtesy_hold_s'], cfg['rnr_courtesy_max_s'], cfg['rnr_courtesy_rr_min_s'],
                          cfg['rnr_courtesy_active_s'], cfg['rnr_courtesy_ui'], cfg['rnr_courtesy']),
                         (2, 600, 10, 300, False, False))

    def test_limits_schema_and_factory(self):
        from ax25.ax25_ports.port_limits import PORT_LIMITS
        from cfg.default_config import getNew_port_cfg
        from cfg.schema import ax25 as schema
        factory = getNew_port_cfg()
        paths = [entry.get('path') for entry in schema.ENTRIES]
        for name, (default, low, high) in COURTESY_INT.items():
            self.assertEqual(PORT_LIMITS['parm_' + name], (low, high))
            self.assertEqual(factory['parm_' + name], default)
            self.assertIn('port_cfgs.*.parm_' + name, paths)
        for name, default in COURTESY_BOOL.items():
            self.assertEqual(factory['parm_' + name], default)
            self.assertIn('port_cfgs.*.parm_' + name, paths)


def _foreign(src, dst, flag='I', vias=()):
    """ a heard frame: vias [(call, repeated)] """
    return SimpleNamespace(from_call=SimpleNamespace(call_str=src), to_call=SimpleNamespace(call_str=dst),
                           ctl_byte=SimpleNamespace(flag=flag),
                           get_frame_conf=lambda: dict(via_calls_str_c_bit=list(vias)))


_CONN = SimpleNamespace(to_call_str_add='MD1BBB', my_call_str_add='MD1AAA')


class TestWhatCounts(unittest.TestCase):
    """ spec 10.3, 10.12 (3.2) """

    def counts(self, frame, **cfg):
        return not frame_is_ours(frame, OWN) and counts_for(frame, _CONN, OWN, courtesy_cfg({}, cfg))

    def test_foreign_counts(self):
        self.assertTrue(self.counts(_foreign('MD3OTH', 'MD4OTH')))
        self.assertTrue(self.counts(_foreign('MD3OTH', 'MD4OTH', vias=[('MD5DIG', True)])))

    def test_own_calls_and_the_peer_do_not(self):
        for frame in (_foreign('MD1AAA-1', 'MD4OTH'), _foreign('MD3OTH', 'MD1NOD'),
                      _foreign('MD1BBB', 'MD3OTH'), _foreign('MD3OTH', 'MD1BBB', vias=[('MD5DIG', True)]),
                      _foreign('MD1BBB', 'MD1AAA', vias=[('MD5DIG', False)])):
            self.assertFalse(self.counts(frame), (frame.from_call.call_str, frame.to_call.call_str))

    def test_our_digi_repeat_and_its_echo_do_not(self):
        self.assertFalse(self.counts(_foreign('MD3OTH', 'MD4OTH', vias=[('MD1AAA-1', False)])))   # ours to repeat
        self.assertFalse(self.counts(_foreign('MD3OTH', 'MD4OTH', vias=[('MD1AAA-1', True)])))    # our repeat heard
        self.assertFalse(self.counts(_foreign('MD3OTH', 'MD4OTH',
                                              vias=[('MD1NOD', True), ('MD1NOD', False)])))     # node twice
        self.assertTrue(self.counts(_foreign('MD3OTH', 'MD4OTH',
                                             vias=[('MD5DIG', False), ('MD1AAA-1', False)])))   # not ours yet

    def test_ui_option(self):
        """ spec 5.6 (RNR-K1, PLAN-PROTOKOLL>AX25-52): a UI frame does not start the courtesy by default; with
            rnr_courtesy_ui = yes as before """
        beacon = _foreign('MD3OTH', 'BEACON', flag='UI')
        self.assertFalse(self.counts(beacon))
        self.assertTrue(self.counts(beacon, rnr_courtesy_ui=True))
        self.assertFalse(self.counts(beacon, rnr_courtesy_ui=False))

    def test_ui_factory_default_no(self):
        from cfg.default_config import getNew_port_cfg
        self.assertIs(getNew_port_cfg()['parm_rnr_courtesy_ui'], False)
        self.assertIs(courtesy_cfg(getNew_port_cfg())['rnr_courtesy_ui'], False)

    def test_own_other_links_option(self):
        other = _foreign('MD3OTH', 'MD1AAA-1')               # the peer of another link of ours to us
        self.assertFalse(self.counts(other))
        self.assertTrue(self.counts(other, rnr_courtesy_own=True))
        this = _foreign('MD1BBB', 'MD1AAA')                  # this link: never
        self.assertFalse(self.counts(this, rnr_courtesy_own=True))

    def test_other_link_with_the_same_own_call(self):
        """ SOLL Plan-Protokoll AX25-46: our links mostly use one own call; MD3OTH>MD1AAA is another link of ours """
        other = _foreign('MD3OTH', 'MD1AAA')
        self.assertFalse(self.counts(other))
        self.assertTrue(self.counts(other, rnr_courtesy_own=True))
        self.assertFalse(self.counts(_foreign('MD1AAA', 'MD3OTH'), rnr_courtesy_own=True))   # our transmission
        self.assertFalse(counts_for(other, _CONN, frozenset({'MD1NOD'}), courtesy_cfg({})),
                         'the own call of the link counts as own also when the port does not list it')


class TestPortNotice(unittest.TestCase):
    def port(self, port_typ='KISSTCP', active=True):
        conn = SimpleNamespace(l3_state_id=5, to_call_str_add='MD1BBB', my_call_str_add='MD1AAA',
                               courtesy_active=lambda: active, courtesy_cfg=lambda: courtesy_cfg({}),
                               courtesy_heard=mock.Mock())
        port = SimpleNamespace(port_typ=port_typ, port_id=0, connections={'MD1BBB:MD1AAA': conn},
                               _own_calls_for_quiet=lambda: OWN)
        return port, conn

    def test_counting_frame_reaches_the_link(self):
        port, conn = self.port()
        AX25Port._courtesy_notice(port, _foreign('MD3OTH', 'MD4OTH'))
        conn.courtesy_heard.assert_called_once()
        AX25Port._courtesy_notice(port, _foreign('MD1BBB', 'MD1AAA'))
        conn.courtesy_heard.assert_called_once()

    def test_axip_and_inactive_links_nothing(self):
        for port, conn in (self.port('AXIP'), self.port(active=False)):
            AX25Port._courtesy_notice(port, _foreign('MD3OTH', 'MD4OTH'))
            conn.courtesy_heard.assert_not_called()

    def test_error_is_logged_not_raised(self):
        port, conn = self.port()
        conn.courtesy_cfg = mock.Mock(side_effect=RuntimeError('x'))
        with mock.patch('ax25.ax25_ports.ax25Port.log_throttled') as told:
            AX25Port._courtesy_notice(port, _foreign('MD3OTH', 'MD4OTH'))
        told.assert_called_once()


if __name__ == '__main__':
    unittest.main()
