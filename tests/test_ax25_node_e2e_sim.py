"""
End-to-end tests of the node station D with PoPT's real code (tests/node_e2e_sim.py, PRIO 38 c, R36):
L2 digi, L3 digi, routing digi and node connect, each A -> D -> C over one simulated radio channel.
Real on D: port receive/send path, AX25Conn (station config, CLI, user DB, cleanup), ConnectionManager, POPT_CFG.
Every green case also checks: data both ways byte for byte, clean disconnect from either end, nothing left on D,
no ERROR/CRITICAL log line.
Findings of the report (DEV-AX25/berichte/BEFUND_L3DIGI_NODECONNECT.md) carry their number; all fixed in R36/R37.
"""
import logging
import unittest

from cfg.constant import SERVICE_CH_START
from node_e2e_sim import CALL_A, CALL_C, NodeSim, STATION
from cfg.logger_config import setup_logging

setup_logging('test')       # CONFIG-86: the log book level (nothing when tests/__init__ did it)

DATA_A = bytes((i * 7) % 26 + 65 for i in range(700))
DATA_C = bytes((i * 11) % 26 + 97 for i in range(700))


class _Base(unittest.TestCase):
    def _data_both_ways(self, sim, text_before=b'', c_after_s=0.0):
        sim.a.tx_raw += DATA_A
        if c_after_s:
            sim.run_for(c_after_s)
        sim.c.tx_raw += DATA_C
        self.assertTrue(sim.run_until(lambda: len(sim.c.rx_data) >= len(DATA_A)
                                      and len(sim.a.rx_data) >= len(text_before) + len(DATA_C), max_s=600))
        self.assertEqual(bytes(sim.c.rx_data), DATA_A)
        self.assertEqual(bytes(sim.a.rx_data[len(text_before):]), DATA_C)

    def _clean_end(self, sim, from_c=False):
        (sim.c if from_c else sim.a).conn_disco()
        self.assertTrue(sim.run_until(lambda: sim.a.closed and sim.c.closed and not sim.d_conns()
                                      and not sim.digi_entries(), max_s=300),
                        f'left on D: {[(c.uid, c.l3_state_id) for c in sim.d_conns()]}')
        self.assertEqual(sim.manager.get_all_connections(), {})

    def _no_errors(self, sim):
        self.assertEqual(sim.errors.lines, [])


class TestDigiL2(_Base):
    def test_repeats_only(self):
        with NodeSim(mode='l2') as sim:
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            self.assertEqual(sim.c_seen_path, (CALL_A, [STATION]))
            self.assertEqual((sim.d_conns(), sim.digi_entries()), ([], 0))
            # A and C do not hear each other and start in the same moment: without the random part of T1 they stayed
            # in step (AX-HT1, R42; R41c started C 10 s later here)
            self._data_both_ways(sim)
            self._clean_end(sim)
            self._no_errors(sim)


class TestDigiL3(_Base):
    def _run(self, from_c=False, **kw):
        with NodeSim(mode='l3', **kw) as sim:
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            self.assertEqual(sim.digi_entries(), 1)
            channels = sim.channels()
            self.assertEqual(len(set(channels)), 2)
            self.assertGreaterEqual(min(channels), SERVICE_CH_START)          # service channels (R35)
            sim.run_for(10)
            self.assertEqual(bytes(sim.a.rx_data), b'')                       # no text of D for the caller
            self._data_both_ways(sim)
            self._clean_end(sim, from_c=from_c)
            self._no_errors(sim)
            return sim

    def test_station_call(self):
        sim = self._run()
        self.assertEqual(sim.c_seen_path, (CALL_A, [STATION]))

    def test_disconnect_from_target(self):
        self._run(from_c=True)

    def test_ssid_of_the_digi_call_picks_the_port(self):
        """ digi_cfg under MD2DIG, path via MD2DIG-1: rule 'ssid' sends on port 1. Befund D1 (R37): the link was
            not taken as a digi link (get_digi_is_enabled('MD2DIG-1')), the caller got '*** Connected to' """
        sim = self._run(ports=(1,), digi_ssid=1)
        self.assertEqual(sim.c_seen_path, (CALL_A, [f'{STATION}-1']))

    def test_digi_call_without_station_config(self):
        """ (b) R35: links of the digi use the port's parameters """
        self._run(station=False)

    def test_logbook_caller_on_its_service_channel(self):
        """ TESTBBS>AX25-13: the caller's 'Connected fm' was written with 'CH 1' and the target as own call (S1
            in AX25Conn.__init__, before the digi gave the service channel), its 'Disconnected fm' with the
            service channel. Now both with the same service channel and the digi call; one line each """
        from cfg.logger_config import LOG_BOOK
        lines = []
        handler = logging.Handler()
        handler.emit = lambda record: lines.append(record.getMessage())
        LOG_BOOK.addHandler(handler)
        self.addCleanup(LOG_BOOK.removeHandler, handler)
        self._run()
        conn_fm = [ln for ln in lines if f'*** Connected fm {CALL_A}' in ln]
        disc_fm = [ln for ln in lines if f'*** Disconnected fm {CALL_A}' in ln]
        self.assertEqual((len(conn_fm), len(disc_fm)), (1, 1), lines)
        ch_conn, ch_disc = (int(ln.split('CH ')[1].split(' ')[0]) for ln in (conn_fm[0], disc_fm[0]))
        self.assertGreaterEqual(ch_conn, SERVICE_CH_START)
        self.assertEqual(ch_conn, ch_disc)
        self.assertIn(f'- {STATION}: *** Connected fm', conn_fm[0])


class TestNodeConnect(_Base):
    """ A connects to D's NODE station and types 'C MD3CCC [port]' (cli/cli_main/cliMain.py, real CLI) """

    def _setup(self, sim, cmd):
        self.assertTrue(sim.run_until(sim.a_up, max_s=60))
        sim.run_for(5)
        sim.a.tx_raw += cmd
        self.assertTrue(sim.run_until(sim.c_up, max_s=120))
        self.assertTrue(sim.run_until(lambda: b'*** Connected to MD3CCC\r' in bytes(sim.a.rx_data), max_s=30))
        return bytes(sim.a.rx_data)

    def test_connect_with_port(self):
        with NodeSim(mode='node') as sim:
            text = self._setup(sim, b'C MD3CCC 0\r')
            # the user's own call goes on, D in the path with H bit (TNN: the same, via MYCALL*)
            self.assertEqual(sim.c_seen_path, (CALL_A, [STATION]))
            self.assertGreaterEqual(min(sim.channels()), SERVICE_CH_START)
            self._data_both_ways(sim, text_before=text)
            self._clean_end(sim)
            self._no_errors(sim)

    def test_connect_heard_station_without_port(self):
        with NodeSim(mode='node', heard={CALL_C: 0}) as sim:
            text = self._setup(sim, b'C MD3CCC\r')
            self._data_both_ways(sim, text_before=text)
            self._clean_end(sim)
            self._no_errors(sim)

    def test_onward_port_id_is_the_ssid_of_the_node_call(self):
        """ Befund N2: PoPT puts <station>-<port id> in the path (TNN: the node call as it is) """
        with NodeSim(mode='node', ports=(1,), heard={CALL_C: 1}) as sim:
            self._setup(sim, b'C MD3CCC\r')
            self.assertEqual(sim.c_seen_path, (CALL_A, [f'{STATION}-1']))

    def test_target_ends_user_back_at_the_node(self):
        with NodeSim(mode='node', heard={CALL_C: 0}) as sim:
            text = self._setup(sim, b'C MD3CCC\r')
            self._data_both_ways(sim, text_before=text)
            sim.c.conn_disco()
            self.assertTrue(sim.run_until(lambda: b'*** Reconnected to MD2DIG' in bytes(sim.a.rx_data), max_s=60))
            self.assertTrue(sim.a_up())
            self.assertEqual(len(sim.d_conns()), 1)
            self._clean_end_user_only(sim)
            self._no_errors(sim)

    def _clean_end_user_only(self, sim):
        sim.a.conn_disco()
        self.assertTrue(sim.run_until(lambda: sim.a.closed and not sim.d_conns(), max_s=120))

    def test_unknown_target_without_port(self):
        """ Befund N1: refused with 'Invalid Port' (TNN: 'unknown', the user may give a port) """
        with NodeSim(mode='node') as sim:
            self.assertTrue(sim.run_until(sim.a_up, max_s=60))
            sim.run_for(5)
            sim.a.tx_raw += b'C MD3CCC\r'
            self.assertTrue(sim.run_until(lambda: b'Link Busy' in bytes(sim.a.rx_data), max_s=30))
            self.assertIn(b'Invalid Port', bytes(sim.a.rx_data))
            self.assertIsNone(sim.c)
            self._no_errors(sim)


class TestRoutingDigi(_Base):
    """ the node call of the routing engine (DEV-NetRom) in A's path, target on a route """

    def test_link_comes_up(self):
        with NodeSim(mode='route', node_call=STATION) as sim:
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            self.assertEqual(sim.c_seen_path, (CALL_A, [STATION]))
            self.assertEqual(sim.digi_entries(), 1)

    def _route_data(self, from_c=False):
        """ Befund R1 (R36): both sides of a routing digi without route digis have mirrored uids on one port;
            frames from C went to the caller's link (_rx_routing_digi: reverse_uid(uid) in connections) - the
            link stood still after the first I frame """
        with NodeSim(mode='route', node_call=STATION) as sim:
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            sim.run_for(10)
            self.assertEqual(bytes(sim.a.rx_data), b'')     # R2 (R37): no text of D
            self._data_both_ways(sim)
            self._clean_end(sim, from_c=from_c)
            self._no_errors(sim)

    def test_data_both_ways(self):
        self._route_data()

    def test_data_both_ways_end_from_target(self):
        self._route_data(from_c=True)

    def test_transparent_for_the_caller(self):
        """ Befund R2 (R37): D wrote '*** Connected to MD3CCC' into the caller's stream (TNN: nothing on a via
            connect) """
        with NodeSim(mode='route', node_call=STATION) as sim:
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            sim.run_for(10)
            self.assertEqual(bytes(sim.a.rx_data), b'')

    def test_node_call_without_station_config(self):
        """ Befund R3 (R37, decision B): the node call is always a NODE station (DEV-NetRom); in the up to 30 s
            after that station is gone the caller gets a DM, D logs one WARNING per caller and minute instead of
            an ERROR 'No Station Config' on every SABM, and nothing is left on D """
        with NodeSim(mode='route') as sim:
            warnings = []
            sim.errors.setLevel(logging.WARNING)
            sim.errors.emit = lambda record: (warnings if record.levelno == logging.WARNING
                                              else sim.errors.lines).append(record.getMessage())
            self.assertTrue(sim.run_until(lambda: sim.a.closed, max_s=60))
            self.assertEqual(sim.a.l3_state_id, 0)
            self.assertIsNone(sim.c)
            self.assertEqual((sim.d_conns(), sim.digi_entries()), ([], 0))
            self._no_errors(sim)
            self.assertEqual(sum('no station config' in w for w in warnings), 1)



class TestOnwardToTnnEax(_Base):
    """ live report 21.12. (DEV-AX25/berichte/BEFUND_EAX_XID_FRMR_TNN.md) and KOORDINATION>AX25-50 (22.12.): D
        connects onward with SABME and XID switched on (off by default); C is like TNN 1.79: no answer to an XID
        before a link (live TEST03 22.12.), on a link an XID puts it into its frame reject state (FRMR with 5
        octets, modulo 128, W+X, then FRMR to every frame until SABM(E)). Since AX25-50 D sends its XID before the
        SABME only: three tries unanswered, then SABME, the link never sees an XID - no FRMR, no link reset. Before:
        SABME, UA, XID on the link, FRMR, link reset (the user's first input was lost). """

    def _tnn_c(self, sim):
        from ax25.ax25_l2.ax25dec_enc import encode_frmr_info
        from node_e2e_sim import decode
        state = dict(frrej=False, frmr=0, seen=[])
        orig = sim._c_rx

        def frmr(rejected_ctl):
            frame = sim.c._get_new_ax25frame()
            frame.ctl_byte.cmd, frame.ctl_byte.pf = False, False
            frame.ctl_byte.FRMRcByte()
            frame.payload = encode_frmr_info(rejected_ctl, sim.c.vs, sim.c.vr, cr=False, w=True, x=True,
                                             modulo=128)
            sim.c.tx_buf_ctl.append(frame)
            state['frmr'] += 1

        def c_rx(raw):
            frame = decode(raw)
            mine = frame.to_call.call_str == CALL_C and not (frame.via_calls and not frame.is_digipeated)
            if mine and frame.ctl_byte.flag == 'XID' and (sim.c is None or sim.c.closed):
                state['seen'].append('XID')
                return                                          # TNN 1.79: no answer before a link
            if mine and sim.c is not None and not sim.c.closed:
                flag = frame.ctl_byte.flag
                state['seen'].append(flag)
                if state['frrej']:
                    if flag not in ('SABM', 'SABME', 'DISC'):
                        if flag in ('I', 'RR', 'RNR', 'REJ', 'SREJ', 'XID'):
                            frmr(b'\x00\x00' if flag == 'I' else b'\x01\x00')
                        return
                    state['frrej'] = False
                elif flag == 'XID':
                    frmr(b'\xaf')
                    state['frrej'] = True
                    return
            elif mine and frame.ctl_byte.flag in ('SABM', 'SABME'):
                state['seen'].append(frame.ctl_byte.flag)
            orig(raw)
        sim.medium.sinks['C'] = c_rx
        return state

    def test_xid_before_sabme_on_the_onward_link(self):
        with NodeSim(mode='node', heard={CALL_C: 0}) as sim:
            sim.cfg['port_cfgs'][0].update(parm_eax_mode='try', parm_eax_xid=True)
            tnn = self._tnn_c(sim)
            self.assertTrue(sim.run_until(sim.a_up, max_s=60))
            sim.run_for(5)
            sim.a.tx_raw += b'C MD3CCC\r'
            self.assertTrue(sim.run_until(sim.c_up, max_s=120))
            self.assertTrue(sim.run_until(lambda: b'*** Connected to MD3CCC\r' in bytes(sim.a.rx_data), max_s=30))
            text = bytes(sim.a.rx_data)
            self._data_both_ways(sim, text_before=text)
            self.assertEqual(tnn['seen'][:4], ['XID', 'XID', 'XID', 'SABME'])
            self.assertEqual(tnn['seen'].count('SABME'), 1)                 # no link reset
            self.assertEqual(tnn['frmr'], 0)
            self.assertEqual(sim.c.modulo, 128)
            self.assertNotIn('DISC', tnn['seen'])
            self._clean_end(sim)
            self._no_errors(sim)


if __name__ == '__main__':
    unittest.main()
