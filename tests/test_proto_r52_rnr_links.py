"""
DEV-Testwache R52, against doc/protokolle/AX25_RNR_HOEFLICHKEIT.md 3.2 (what counts as foreign traffic) and 5.5
(several courteous links on one port), SOLL Plan-Protokoll AX25-46 (our links mostly share one own call):
- frames of our own other links do not count, with the option rnr_courtesy_own they do (never those of this link),
  also when the other link uses the same own call or another SSID of it;
- one counting frame restarts every courteous link of the port; no cross-talk between links;
- rule 1/4: "station call, node call, alias, digi calls, with any SSID we answer to" - checked on the real port of
  tests/node_e2e_sim.py with a digi that answers to an SSID of its station (R46 S1 'digi_ssids') and to an alias.
Calls: MD1AAA / MD2DIG own, MD1BBB / MD1AAA peers, MD3OTH / MD4OTH / MD6OTH third stations, MD5DIG a foreign digi.
"""
import logging
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_l3.rnr_courtesy import counts_for, courtesy_cfg, frame_is_ours
from ax25.ax25_ports import ax25Port as port_mod
from ax25.ax25_ports.ax25Port import AX25Port
from cfg.default_config import getNew_digi_cfg
from tests.test_ax25_fbb_live_2212 import _frame
from tests.test_ax25_l2_two_station_sim import SimConn
from tests.test_proto_r52_rnr_reasons import active_link, flags


def setUpModule():
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


def heard(src, dst, flag='I', vias=()):
    """ a heard frame as the port sees it; vias [(call, repeated)] """
    return SimpleNamespace(from_call=SimpleNamespace(call_str=src), to_call=SimpleNamespace(call_str=dst),
                           ctl_byte=SimpleNamespace(flag=flag),
                           get_frame_conf=lambda: dict(via_calls_str_c_bit=list(vias)))


def link_of(me, peer):
    return SimpleNamespace(my_call_str_add=me, to_call_str_add=peer)


def counts(frame, conn, own, **cfg):
    """ the port's rule: frame_is_ours first, then counts_for per link """
    return not frame_is_ours(frame, own) and counts_for(frame, conn, own, courtesy_cfg({}, cfg))


class TestSameOwnCall(unittest.TestCase):
    """ AX25-46: link A MD1AAA<->MD1BBB and link B MD1AAA<->MD3OTH share the own call MD1AAA """

    OWN = frozenset({'MD1AAA'})
    A = link_of('MD1AAA', 'MD1BBB')
    B = link_of('MD1AAA', 'MD3OTH')

    def test_other_link_off(self):
        self.assertFalse(counts(heard('MD3OTH', 'MD1AAA'), self.A, self.OWN))

    def test_other_link_on(self):
        self.assertTrue(counts(heard('MD3OTH', 'MD1AAA'), self.A, self.OWN, rnr_courtesy_own=True))

    def test_our_own_transmission_never(self):
        for frame in (heard('MD1AAA', 'MD3OTH'), heard('MD1AAA', 'MD1BBB')):
            self.assertFalse(counts(frame, self.A, self.OWN, rnr_courtesy_own=True))

    def test_this_link_never(self):
        for frame in (heard('MD1BBB', 'MD1AAA'), heard('MD1BBB', 'MD1AAA', vias=[('MD5DIG', True)])):
            self.assertFalse(counts(frame, self.A, self.OWN))
            self.assertFalse(counts(frame, self.A, self.OWN, rnr_courtesy_own=True))

    def test_symmetry(self):
        """ the frame of A counts for B exactly as the frame of B for A """
        for own in (False, True):
            self.assertEqual(counts(heard('MD1BBB', 'MD1AAA'), self.B, self.OWN, rnr_courtesy_own=own),
                             counts(heard('MD3OTH', 'MD1AAA'), self.A, self.OWN, rnr_courtesy_own=own))

    def test_own_call_of_the_link_without_port_list(self):
        """ the own call of the link counts as own also when the port's list is empty """
        self.assertFalse(counts(heard('MD3OTH', 'MD1AAA'), self.A, frozenset()))


class TestOtherSsids(unittest.TestCase):
    """ link A MD1AAA-1<->MD1BBB, link B MD1AAA-2<->MD3OTH, both station calls """

    OWN = frozenset({'MD1AAA-1', 'MD1AAA-2'})
    A = link_of('MD1AAA-1', 'MD1BBB')

    def test_other_ssid_link(self):
        self.assertFalse(counts(heard('MD3OTH', 'MD1AAA-2'), self.A, self.OWN))
        self.assertTrue(counts(heard('MD3OTH', 'MD1AAA-2'), self.A, self.OWN, rnr_courtesy_own=True))
        self.assertFalse(counts(heard('MD1AAA-2', 'MD3OTH'), self.A, self.OWN, rnr_courtesy_own=True))

    def test_peer_with_another_ssid_is_another_station(self):
        self.assertTrue(counts(heard('MD1BBB-7', 'MD4OTH'), self.A, self.OWN))

    def test_peer_of_this_link_to_another_own_ssid(self):
        """ rule 3: a frame of the peer of this link never counts, whatever the other end """
        self.assertFalse(counts(heard('MD1BBB', 'MD1AAA-2'), self.A, self.OWN, rnr_courtesy_own=True))
        self.assertFalse(counts(heard('MD4OTH', 'MD1BBB'), self.A, self.OWN))

    def test_case_of_the_calls(self):
        self.assertFalse(counts(heard('md3oth', 'md1aaa-2'), self.A, self.OWN))


class TestPortNotice(unittest.TestCase):
    """ 3.2 last line, 5.5: one counting frame restarts every courteous link of the port; per link its own rules """

    def _port(self, *conns, own=frozenset({'MD1AAA'})):
        return SimpleNamespace(port_typ='KISSTCP', port_id=0, connections={str(i): c for i, c in enumerate(conns)},
                               _own_calls_for_quiet=lambda: own)

    def _conn(self, me, peer, state=5, active=True, **cfg):
        return SimpleNamespace(l3_state_id=state, my_call_str_add=me, to_call_str_add=peer,
                               courtesy_active=lambda: active, courtesy_cfg=lambda: courtesy_cfg({}, cfg),
                               courtesy_heard=mock.Mock())

    def test_one_frame_all_links(self):
        a, b = self._conn('MD1AAA', 'MD1BBB'), self._conn('MD1AAA', 'MD3OTH')
        AX25Port._courtesy_notice(self._port(a, b), heard('MD4OTH', 'MD6OTH'))
        a.courtesy_heard.assert_called_once()
        b.courtesy_heard.assert_called_once()

    def test_frame_of_b_per_link_option(self):
        a_off = self._conn('MD1AAA', 'MD1BBB')
        a_on = self._conn('MD1AAA', 'MD1BBB', rnr_courtesy_own=True)
        b = self._conn('MD1AAA', 'MD3OTH', rnr_courtesy_own=True)
        AX25Port._courtesy_notice(self._port(a_off, a_on, b), heard('MD3OTH', 'MD1AAA'))
        a_off.courtesy_heard.assert_not_called()
        a_on.courtesy_heard.assert_called_once()
        b.courtesy_heard.assert_not_called()                # its own peer

    def test_links_outside_information_transfer(self):
        conns = [self._conn('MD1AAA', 'MD1BBB', state=s) for s in (1, 2, 3, 4)]
        AX25Port._courtesy_notice(self._port(*conns), heard('MD4OTH', 'MD6OTH'))
        for conn in conns:
            conn.courtesy_heard.assert_not_called()


class TestNoCrossTalk(unittest.TestCase):
    """ two real links of one own call on one port; the courtesy of one never sends on the other """

    def setUp(self):
        self.link = active_link(self)                       # A: MD1AAA <- MD1BBB, peer active
        clock = self.link.clock                             # the port takes its time from the same clock
        patcher = mock.patch.object(port_mod, 'time', SimpleNamespace(time=clock.time, monotonic=clock.time))
        patcher.start()
        self.addCleanup(patcher.stop)
        b = SimConn('MD1AAA', 'MD3OTH', incoming=True)
        b.own_port = self.link.c.own_port
        b._port_cfg['parm_T1_jitter'] = 0
        b.set_T1()
        b.set_T3()
        sabm = _frame('SABM', pf=True, cmd=True)
        b.handle_rx(sabm)
        b.exec_cron()
        b.tx_buf_ctl, b.tx_buf_2send = [], []
        self.assertGreaterEqual(b.l3_state_id, 5)
        b.set_courtesy(True)
        self.b = b
        self.port = SimpleNamespace(port_typ='KISSTCP', port_id=0,
                                    connections={'a': self.link.c, 'b': b},
                                    _own_calls_for_quiet=lambda: frozenset({'MD1AAA'}))

    def _hear(self, src, dst):
        AX25Port._courtesy_notice(self.port, heard(src, dst))

    def test_idle_peer_of_b_not_held(self):
        self._hear('MD4OTH', 'MD6OTH')
        self.assertEqual(self.link.c.busy_reasons(), ('courtesy',))
        self.assertEqual(self.b.busy_reasons(), (), 'B: its peer sent no I frame (3.3 step 5)')
        self.assertFalse(self.b.tx_buf_ctl)

    def test_both_held_and_released_on_their_own(self):
        self.b._peer_i_at = self.link.clock.now
        self._hear('MD4OTH', 'MD6OTH')
        self.assertEqual(self.b.busy_reasons(), ('courtesy',))
        self.b.tx_buf_ctl = []
        n = len(self.link.out)
        self.link.c.set_courtesy(False)
        self.link.run(self.link.now() + 0.3)
        self.assertEqual(flags(self.link, n), ['RR'])
        self.assertEqual(self.b.busy_reasons(), ('courtesy',), 'switching A off must not release B')
        self.assertFalse(self.b.tx_buf_ctl)

    def test_frames_of_b_do_not_hold_a(self):
        for frame in (('MD3OTH', 'MD1AAA'), ('MD1AAA', 'MD3OTH')):
            self._hear(*frame)
        self.assertEqual(self.link.c.busy_reasons(), ())

    def test_frames_of_b_hold_a_with_the_option(self):
        self.link.c.set_courtesy(True, rnr_courtesy_own=True)
        self._hear('MD3OTH', 'MD1AAA')
        self.assertEqual(self.link.c.busy_reasons(), ('courtesy',))
        self.assertEqual(self.b.busy_reasons(), (), 'never by the frames of its own link')


class TestOwnDigiCalls(unittest.TestCase):
    """ 3.2 rules 1 and 4 on the real port (POPT_CFG of tests/node_e2e_sim.py, station MD2DIG): our digi answers to
        MD2DIG-2 (R46 S1 digi_ssids) and to the alias MD2ALI (D5 digi_alias). A frame whose next unrepeated digi is
        one of them is ours to repeat: it must not hold our own link MD1AAA<->MD2DIG """

    def setUp(self):
        from test_ax25_t2_auto_r50 import _sim
        self.sim, self.port, self.conn = _sim(self)
        self.sim.cfg['digi_cfg']['MD2DIG'] = dict(getNew_digi_cfg(), digi_enabled=True, managed_digi=False,
                                                  digi_ssids=[2], digi_alias='MD2ALI')
        self.conn.set_courtesy(True)
        self.conn._peer_i_at = self.sim.clock.now           # the peer is active

    def _frame(self, via):
        frame = AX25Frame(dict(from_call_str='MD3OTH', to_call_str='MD4OTH', via_calls=[via]))
        frame.ctl_byte.IcByte()
        frame.pid_byte.text()
        frame.payload = b'x\r'
        frame.encode_ax25frame()
        back = AX25Frame()
        back.decode_ax25frame(bytes(frame.data_bytes))
        return back

    def _ours_to_repeat(self, frame) -> bool:
        """ the port's own digi decision (AX25Port._rx_managed_digi): station of the via call, SSID ours """
        from cfg.popt_config import POPT_CFG
        digi_conf = dict(POPT_CFG.get_digi_CFG())
        alias_of = AX25Port._digi_alias_map(digi_conf)
        call = frame.via_calls[0]
        station = AX25Port._digi_station_of(digi_conf, alias_of, call, AX25Port._digi_alias_base_map(digi_conf))
        if not station or not digi_conf[station].get('digi_enabled'):
            return False
        by_base = call.call_str not in digi_conf and not alias_of.get(call.call_str) and station == call.call
        return not by_base or AX25Port._digi_ssid_ours(self.port, digi_conf[station], call)

    def test_counter_check_foreign_digi_counts(self):
        frame = self._frame('MD5DIG')
        self.assertFalse(self._ours_to_repeat(frame))
        self.port._courtesy_notice(frame)
        self.assertEqual(self.conn.busy_reasons(), ('courtesy',))

    def test_station_call_itself(self):
        frame = self._frame('MD2DIG')
        self.assertTrue(self._ours_to_repeat(frame))
        self.port._courtesy_notice(frame)
        self.assertEqual(self.conn.busy_reasons(), ())

    def test_digi_ssid(self):
        frame = self._frame('MD2DIG-2')
        self.assertTrue(self._ours_to_repeat(frame), 'precondition: the port repeats via MD2DIG-2')
        self.port._courtesy_notice(frame)
        self.assertEqual(self.conn.busy_reasons(), (), 'a frame we repeat as a digipeater does not count (3.2/4)')

    def test_digi_alias(self):
        frame = self._frame('MD2ALI')
        self.assertTrue(self._ours_to_repeat(frame), 'precondition: the port repeats via the alias')
        self.port._courtesy_notice(frame)
        self.assertEqual(self.conn.busy_reasons(), (), 'a frame we repeat as a digipeater does not count (3.2/4)')


if __name__ == '__main__':
    unittest.main()
