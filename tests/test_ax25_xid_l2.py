"""
PLAN_PROTOKOLL P4a: XID on an established link (AX.25 2.2 4.3.3.7). The decoder keeps the parameter field
(before: dropped, payload empty), XIDcByte() encodes the frame, a command is always answered with a response
carrying our values (P-5), and the peer's values are taken: our TX window <= its RX window, our I field <= its
N1, N2 the greater. Before the link is up an XID is ignored.
P4b: own XID command BEFORE the SABME on links we set up with SABME (AX.25 2.2 order, KOORDINATION>AX25-50; before:
after the UA, TNN 1.79 went into its frame reject state, the user's first input was lost). TM201 = T1, NM201 3 (at
most N2); off by default. DM, FRMR or no answer (TNN 1.79): connect without, no XID to that station again.
P4c: a received SREJ repeats only the frame asked for.
"""
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: circular imports in PoPT)
from ax25.ax25_l2.ax25_xid import decode_xid_info, describe_xid, encode_xid_info
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_l3.eax_config import eax_peers_clear, xid_refused, xid_refused_set
from ax25.ax25_l3.ax25_L3_StateTab import S1Frei
from tests.test_ax25_l2_two_station_sim import Sim, SimConn, _data


def _addr(call, c=False, last=False):
    return bytes(ord(ch) << 1 for ch in call.ljust(6)) + bytes([(0x80 if c else 0) | 0x60 | (1 if last else 0)])


def _xid_cmd(info: bytes, poll=True):
    """ XID command MD1AAA -> MD2BBB """
    frame = AX25Frame()
    frame.decode_ax25frame(_addr('MD2BBB', c=True) + _addr('MD1AAA', last=True) + bytes([0xBF if poll else 0xAF])
                           + info)
    return frame


def _out(conn):
    frames = []
    for f in list(conn.tx_buf_ctl) + list(conn.tx_buf_2send):
        f.encode_ax25frame()
        back = AX25Frame()
        back.decode_ax25frame(bytes(f.data_bytes))
        frames.append(back)
    conn.tx_buf_ctl, conn.tx_buf_2send = [], []
    return frames


class TestXidCodec(unittest.TestCase):

    def test_decoder_keeps_the_field(self):
        info = encode_xid_info(modulo=128, n1_rx=256, k_rx=32, t1_ms=3000, n2=10)
        frame = _xid_cmd(info)
        self.assertEqual((frame.ctl_byte.flag, frame.ctl_byte.pf, frame.ctl_byte.cmd), ('XID', True, True))
        self.assertEqual(bytes(frame.payload), info)

    def test_encode(self):
        frame = AX25Frame(dict(uid='x', from_call_str='MD1AAA', to_call_str='MD2BBB', via_calls=[],
                               axip_add=('', 0), digi_call=''))
        frame.ctl_byte.cmd, frame.ctl_byte.pf = False, True
        frame.ctl_byte.XIDcByte()
        frame.payload = encode_xid_info(k_rx=7)
        frame.encode_ax25frame()
        raw = bytes(frame.data_bytes)
        self.assertEqual(raw[14], 0xBF)
        self.assertEqual(decode_xid_info(raw[15:])['k_rx'], 7)


class TestXidMonitor(unittest.TestCase):
    """ P4 open point: the monitor shows the XID parameters readable """

    def test_describe(self):
        info = encode_xid_info(modulo=128, n1_rx=256, k_rx=32, t1_ms=3000, n2=10)
        self.assertEqual(describe_xid(info), 'XID mod 128, k 32, N1 256, T1 3000 ms, N2 10, REJ, half duplex')
        self.assertEqual(describe_xid(b''), 'XID (no parameters: defaults)')
        self.assertEqual(describe_xid(b'\x82\x80\x00\x09\x02'), 'XID <invalid field> 5 Bytes')

    def test_monitor_line(self):
        from ax25.ax25_util.ax25monitor import monitor_frame_inp, cli_monitor_frame_inp
        frame = _xid_cmd(encode_xid_info(modulo=128, k_rx=7))
        conf = frame.get_frame_conf()
        out = monitor_frame_inp(conf, dict(port_name='P1', distance=False, aprs_dec=False, nr_dec=True,
                                           hex_out=False, decoding='Auto'))
        self.assertIn('XID mod 128, k 7', out)
        self.assertNotIn('<BIN>', out)
        cli = cli_monitor_frame_inp(conf, dict(port_name='P1', distance=False, decoding='Auto'))
        self.assertIn('XID mod 128, k 7', cli)


class TestXidOnLink(unittest.TestCase):

    def setUp(self):
        eax_peers_clear()
        self.addCleanup(eax_peers_clear)

    def _linked(self, modulo=128):
        conn = SimConn('MD2BBB', 'MD1AAA', incoming=True, paclen=200, maxframe=7, n2=10)
        if modulo == 128:
            conn.set_modulo(128)
        conn.change_l3_state(5)
        return conn

    def test_command_answered_and_values_taken(self):
        with Sim(with_b=False):
            conn = self._linked(128)
            conn._port_cfg['parm_N2'] = 25                  # port's N2: the upper limit (R22a)
            conn.handle_rx(_xid_cmd(encode_xid_info(modulo=128, n1_rx=64, k_rx=4, t1_ms=9000, n2=30)))
            out = _out(conn)
            self.assertEqual([(f.ctl_byte.flag, f.ctl_byte.cmd, f.ctl_byte.pf) for f in out], [('XID', False, True)])
            ours = decode_xid_info(bytes(out[0].payload))
            self.assertEqual((ours['modulo'], ours['k_rx'], ours['n1_rx'], ours['n2'], ours['rej'], ours['srej']),
                             (128, 63, 256, 25, True, False))
            self.assertEqual((conn.k_max(), conn.parm_PacLen, conn.parm_N2), (4, 64, 25))

    def test_n2_never_above_port(self):
        """ R22a: the peer's N2 raises ours only up to the port's parm_N2, a lower one keeps ours """
        with Sim(with_b=False):
            conn = self._linked(128)
            conn._port_cfg['parm_N2'] = 10
            conn.handle_rx(_xid_cmd(encode_xid_info(n2=50)))
            self.assertEqual(conn.parm_N2, 10)
            conn.handle_rx(_xid_cmd(encode_xid_info(n2=3)))
            self.assertEqual(conn.parm_N2, 10)

    def test_response_taken_not_answered(self):
        with Sim(with_b=False):
            conn = self._linked()
            frame = _xid_cmd(encode_xid_info(k_rx=2))
            frame.ctl_byte.cmd = False
            conn.handle_rx(frame)
            self.assertEqual(_out(conn), [])
            self.assertEqual(conn.k_max(), 2)

    def test_unreadable_field_ignored(self):
        with Sim(with_b=False):
            conn = self._linked()
            k = conn.k_max()
            conn.handle_rx(_xid_cmd(b'\x82\x80\x00\x09\x02'))
            self.assertEqual(_out(conn), [])
            self.assertEqual((conn.k_max(), conn.parm_PacLen), (k, 200))

    def test_empty_field_answered(self):
        """ an XID without parameters (all defaults) is still answered """
        with Sim(with_b=False):
            conn = self._linked()
            conn.handle_rx(_xid_cmd(b''))
            self.assertEqual([f.ctl_byte.flag for f in _out(conn)], ['XID'])

    def test_modulo8_link_unchanged(self):
        """ R22a: on a modulo-8 link (AX.25 2.0 peer) XID changes nothing and is not answered, as before P4 """
        with Sim(with_b=False):
            conn = self._linked(8)
            conn.handle_rx(_xid_cmd(encode_xid_info(n1_rx=64, k_rx=2, n2=50)))
            self.assertEqual(_out(conn), [])
            self.assertEqual((conn.k_max(), conn.parm_PacLen, conn.parm_N2, getattr(conn, 'xid_peer', None)), (7, 200, 10, None))

    def test_not_before_the_link(self):
        with Sim(with_b=False):
            conn = SimConn('MD1AAA', 'MD2BBB', incoming=False)        # S2, setting up
            conn.handle_rx(_xid_cmd(encode_xid_info()))
            self.assertEqual(_out(conn), [])

    def test_exchange_in_simulation(self):
        """ two PoPT, modulo 128: XID command from A, response from B, data afterwards """
        data = _data(3000, 9)
        with Sim(maxframe=7, baud=9600) as sim:
            sim.a._port_cfg['parm_eax_mode'] = 'try'
            self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5
                                          and sim.b.l3_state_id == 5))
            sim.a.send_XID(cmd=True, pf=True)
            self.assertTrue(sim.run_until(lambda: getattr(sim.a, 'xid_peer', None) is not None))
            self.assertEqual(sim.b.xid_peer['modulo'], 128)
            self.assertEqual(sim.a.xid_peer['k_rx'], 63)
            sim.a.tx_raw += data
            self.assertTrue(sim.run_until(lambda: len(sim.b.rx_data) == len(data) and not sim.a.tx_buf_unACK))
            self.assertEqual(bytes(sim.b.rx_data), data)


class TestOwnXid(unittest.TestCase):
    """ P4b, KOORDINATION>AX25-50: own XID command BEFORE the SABME (AX.25 2.2 order), never after the UA; TM201 = T1,
    NM201 (at most N2); FRMR, DM or silence -> connect without, no XID to that station again """

    def setUp(self):
        eax_peers_clear()
        self.addCleanup(eax_peers_clear)

    def _sim(self, mode='try', drop=None, **cfg):
        sim = Sim(maxframe=7, baud=9600, drop=drop, renew_b=True)     # B's S1 object ends after its XID answer
        sim.a._port_cfg['parm_eax_mode'] = mode
        sim.a._port_cfg['parm_eax_xid'] = True          # off by default (21.12.), switched on here
        sim.a._port_cfg.update(cfg)
        return sim

    def _up(self, sim):
        self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5
                                      and sim.b.l3_state_id == 5))

    def _data_goes(self, sim, n=2000):
        data = _data(n, 4)
        sim.a.tx_raw += data
        self.assertTrue(sim.run_until(lambda: len(sim.b.rx_data) == len(data) and not sim.a.tx_buf_unACK,
                                      max_ticks=sim.tick + 20000))
        self.assertEqual(bytes(sim.b.rx_data), data)

    def test_xid_before_sabme(self):
        with self._sim() as sim:
            self._up(sim)
            self.assertEqual(sim.chan.mon()[:4], ['XID+', 'XID+', 'SABME+', 'UA+'])
            self.assertEqual(sim.a.modulo, 128)
            self.assertEqual(sim.a.xid_peer['modulo'], 128)     # B's values, taken after the UA
            # B answered on its S1 object, the SABME made a new one: it still has our values (B5 kept per call)
            self.assertEqual(sim.b.xid_peer['modulo'], 128)
            self._data_goes(sim)
            self.assertEqual(sim.chan.mon('A').count('XID+'), 1)

    def test_never_after_the_ua(self):
        """ the user report (TNN 1.79mh03): SABME+, UA+, then XID+ on the link put TNN into its frame reject state """
        with self._sim() as sim:
            self._up(sim)
            self._data_goes(sim)
            mon = sim.chan.mon('A')
            self.assertNotIn('XID+', mon[mon.index('SABME+'):])

    def test_no_xid_with_sabm_or_switched_off(self):
        for mode, cfg in (('accept', {}), ('try', dict(parm_eax_xid=False))):
            with self.subTest(mode=mode), self._sim(mode, **cfg) as sim:
                self._up(sim)
                sim.run_until(lambda: False, max_ticks=sim.tick + 500)
                self.assertNotIn('XID+', sim.chan.mon())

    def test_no_answer_nm201(self):
        """ TNN 1.79 (live TEST03 22.12.): no answer to an XID before the link - 3 tries, then SABME; that station
            gets no XID again """
        def drop(src, conf, n):
            return conf['ctl_flag'] == 'XID'
        with self._sim(drop=drop) as sim:
            self._up(sim)
            mon = sim.chan.mon('A')
            self.assertEqual(mon[:4], ['XID+', 'XID+', 'XID+', 'SABME+'])
            self.assertEqual(sim.a.modulo, 128)
            self.assertTrue(xid_refused('MD2BBB', sim.clock.time()))
            self._data_goes(sim)

    def test_tries_at_most_n2(self):
        def drop(src, conf, n):
            return conf['ctl_flag'] == 'XID'
        with self._sim(drop=drop) as sim:
            sim.a.parm_N2 = 2
            self._up(sim)
            self.assertEqual(sim.chan.mon('A')[:3], ['XID+', 'XID+', 'SABME+'])

    def test_silence_and_no_station_not_remembered(self):
        """ nobody answers at all: the XID silence says nothing about XID, nothing is remembered """
        with self._sim(drop=lambda src, conf, n: True) as sim:
            sim.a.parm_N2 = 3
            self.assertTrue(sim.run_until(lambda: sim.a.closed or sim.a.l3_state_id == 0, max_ticks=40000))
            self.assertFalse(xid_refused('MD2BBB', sim.clock.time()))

    def _refused(self, flag):
        def refuse(state):
            frame = state._ax25conn._get_new_ax25frame()
            frame.ctl_byte.cmd, frame.ctl_byte.pf = False, True
            (frame.ctl_byte.DMcByte if flag == 'DM' else frame.ctl_byte.FRMRcByte)()
            if flag == 'FRMR':
                frame.payload = b'\xbf\x00\x00'
            state._ax25conn.tx_buf_ctl.append(frame)
        with self._sim() as sim, mock.patch.object(S1Frei, '_rx_XID', refuse):
            self._up(sim)
            mon = sim.chan.mon('A')
            self.assertEqual(mon[:2], ['XID+', 'SABME+'])        # at once, not after T1
            self.assertEqual(sim.a.modulo, 128)
            self.assertTrue(xid_refused('MD2BBB', sim.clock.time()))
            self.assertNotIn('DISC+', mon)
            self.assertNotEqual(sim.a.l2_end_reason, 'busy')     # a DM to the XID is no 'busy'
            self._data_goes(sim, 500)

    def test_dm_refusal(self):
        self._refused('DM')

    def test_frmr_refusal(self):
        self._refused('FRMR')

    def test_no_xid_to_refusing_station(self):
        with self._sim() as sim:
            xid_refused_set('MD2BBB', sim.clock.time())
            self._up(sim)
            sim.run_until(lambda: False, max_ticks=sim.tick + 500)
            self.assertNotIn('XID+', sim.chan.mon())
            self.assertEqual(sim.chan.mon('A')[0], 'SABME+')

    def test_modulo_8_offered(self):
        """ the answer offers modulo 8 only ('try'): SABM, the link keeps its 2.0 values """
        real = SimConn.handle_XID_setup

        def setup_mod8(conn, pf):
            conn._frame_payload = encode_xid_info(modulo=8)
            return real(conn, pf)
        with self._sim() as sim, mock.patch.object(SimConn, 'handle_XID_setup', setup_mod8):
            self._up(sim)
            self.assertEqual(sim.chan.mon('A')[:2], ['XID+', 'SABM+'])
            self.assertEqual(sim.a.modulo, 8)

    def test_no_xid_on_a_link_reset(self):
        with self._sim() as sim:
            self._up(sim)
            n = len(sim.chan.mon('A'))
            sim.a.link_reset_own(why='test')
            sim.a.change_l3_state(2)                            # as DefaultStat._rx_FRMR does
            self.assertTrue(sim.run_until(lambda: sim.a.l3_state_id == 5 and not sim.a._own_link_reset))
            self.assertNotIn('XID+', sim.chan.mon('A')[n:])


class TestXidSetupKept(unittest.TestCase):
    """ B5, the answering side: values of an XID before the link wait per (port, call) for the SABME's link object """

    def setUp(self):
        eax_peers_clear()
        self.addCleanup(eax_peers_clear)

    def test_taken_once_and_only_while_fresh(self):
        from ax25.ax25_l3.eax_config import XID_SETUP_KEEP_S, xid_setup_keep, xid_setup_take
        xid_setup_keep(0, 'MD1AAA', (128, {'k_rx': 32}), 1000.0)
        self.assertIsNone(xid_setup_take(1, 'MD1AAA', 1001.0))          # another port
        self.assertIsNone(xid_setup_take(0, 'MD1AAB', 1001.0))          # another call
        self.assertEqual(xid_setup_take(0, 'MD1AAA', 1001.0), (128, {'k_rx': 32}))
        self.assertIsNone(xid_setup_take(0, 'MD1AAA', 1001.0))          # once
        xid_setup_keep(0, 'MD1AAA', (128, {'k_rx': 32}), 1000.0)
        self.assertIsNone(xid_setup_take(0, 'MD1AAA', 1000.0 + XID_SETUP_KEEP_S + 1))


class TestXidDefault(unittest.TestCase):
    def test_off_by_default(self):
        """ live report 21.12.: TNN answers XID with FRMR """
        from ax25.ax25_l3.eax_config import EAX_BOOLS
        from cfg.default_config import getNew_port_cfg
        self.assertFalse(EAX_BOOLS['parm_eax_xid'])
        self.assertFalse(getNew_port_cfg()['parm_eax_xid'])
        eax_peers_clear()
        with Sim(maxframe=7, baud=9600) as sim:
            sim.a._port_cfg['parm_eax_mode'] = 'try'
            self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5))
            sim.run_until(lambda: False, max_ticks=sim.tick + 500)
            self.assertEqual(sim.chan.mon('A')[0], 'SABME+')
            self.assertNotIn('XID+', sim.chan.mon())


class TestSrejReceived(unittest.TestCase):
    """ P4c: SREJ N(R) repeats only frame N(R); P/F 1 also acknowledges up to N(R) - 1 (AX.25 2.2 4.3.2.4).
        Modulo-128 links only (R22a). """

    def _conn_with_frames(self, modulo=128):
        conn = SimConn('MD1AAA', 'MD2BBB', incoming=False, maxframe=7, paclen=10)
        if modulo == 128:
            conn.set_modulo(128)
            conn.parm_MaxFrame = 7
        conn.change_l3_state(5)
        conn.tx_raw += _data(40)
        conn.build_I_fm_raw_buf()                       # N(S) 0..3 out
        conn.tx_buf_2send = []
        return conn

    def _srej(self, conn, nr, f):
        frame = AX25Frame()
        if getattr(conn, 'modulo', 8) == 128:
            ctl = bytes([0x0D, (nr << 1) | (1 if f else 0)])          # modulo 128: two control bytes
        else:
            ctl = bytes([(nr << 5) | (0x10 if f else 0) | 0x0D])
        frame.decode_ax25frame(_addr('MD1AAA') + _addr('MD2BBB', c=True, last=True) + ctl)
        self.assertEqual(frame.ctl_byte.flag, 'SREJ')
        conn.handle_rx(frame)
        return [f.ctl_byte.ns for f in conn.tx_buf_2send]

    def test_final_acknowledges(self):
        with Sim(with_b=False):
            conn = self._conn_with_frames()
            self.assertEqual(sorted(conn.tx_buf_unACK), [0, 1, 2, 3])
            self.assertEqual(self._srej(conn, 2, True), [2])
            self.assertEqual(sorted(conn.tx_buf_unACK), [2, 3])

    def test_without_final_nothing_acknowledged(self):
        with Sim(with_b=False):
            conn = self._conn_with_frames()
            self.assertEqual(self._srej(conn, 2, False), [2])
            self.assertEqual(sorted(conn.tx_buf_unACK), [0, 1, 2, 3])
            self.assertEqual(self._srej(conn, 2, False), [2])       # not queued twice

    def test_unknown_frame_and_before_link(self):
        with Sim(with_b=False):
            conn = self._conn_with_frames()
            self.assertEqual(self._srej(conn, 6, False), [])
            setup = SimConn('MD1AAA', 'MD2BBB', incoming=False)    # S2
            self.assertEqual(self._srej(setup, 0, True), [])

    def test_modulo8_link_unchanged(self):
        """ R22a: on a modulo-8 link SREJ is ignored as before P4c: nothing repeated, acknowledged or reset """
        with Sim(with_b=False):
            conn = self._conn_with_frames(modulo=8)
            conn.n2 = 3
            self.assertEqual(self._srej(conn, 2, True), [])
            self.assertEqual((sorted(conn.tx_buf_unACK), conn.n2), ([0, 1, 2, 3], 3))


if __name__ == '__main__':
    unittest.main()
