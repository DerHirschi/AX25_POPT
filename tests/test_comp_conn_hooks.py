"""
COMP step 3: the real hooks of AX25Conn (_get_payload_fm_tx_buffer, _process_recv_data, _is_tx_buffer) over the
two-station layer 2 simulation of test_ax25_l2_two_station_sim (real state machine, encoded frames).
Only the application side (CLI, GUI, PRP, FT, pipe) is replaced.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

import test_ax25_l2_two_station_sim as l2sim
from ax25.ax25_comp.conn_comp import ConnComp
from ax25.ax25_comp import huff_comp
from ax25.ax25_l3.ax25Connection import AX25Conn


class CompSimConn(l2sim.SimConn):
    """ SimConn with the real COMP hooks of AX25Conn """

    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self.comp = ConnComp(notice=lambda text: self._event(f'comp:{text}'), busy=self._comp_busy,
                             clock=lambda: l2sim.ax25Connection.time.time())    # the virtual clock of the Sim
        self._prp_remote = SimpleNamespace(prp_tx_buffer=SimpleNamespace(get_payload_fm_tx_buffer=self._read),
                                           is_tx_buffer=lambda: bool(self.tx_raw))
        self.comp.peer_offers(b'[PoPT-1.0-C$]')
        # as AX25Conn.__init__ builds it
        self._is_tx_buffer = lambda: (self.comp.tx_waiting() or bool(self._tx_buf_l3) or
                                      (not self.comp.holding() and bool(self.tx_raw)))
        self.app_bind = None
        self.tx_buf_rawData = SimpleNamespace(is_empty=True)   # the data is in tx_raw (via _prp_remote here)
        self.rx_buf_rawData = bytearray()
        self.rx_buf_last_data = bytearray()

    def _read(self, n, raw_buf=None):
        data = bytearray(self.tx_raw[:n])
        del self.tx_raw[:n]
        return data

    _get_payload_fm_tx_buffer = AX25Conn._get_payload_fm_tx_buffer
    _process_recv_data = AX25Conn._process_recv_data
    _comp_busy = AX25Conn._comp_busy

    # the application side of _process_recv_data
    @property
    def is_incoming_conn(self):
        return self._incoming_conn

    def _bbsFwd_rx(self, data):
        return False

    def _ft_check_incoming_ft(self, data):
        pass

    def _ft_handle_rx(self, data):
        return False

    def _prp_rx(self, data):
        return data

    def _send_gui_QSO_rx(self, data):
        self.rx_data += data

    def _set_dest_call_fm_data_inp(self, data):
        pass


class CompSim(l2sim.Sim):
    """ Sim with CompSimConn on both sides (B is made by the first frame, through l2sim.SimConn) """

    def __init__(self, drop=None, **conn_kw):
        super().__init__(drop=drop, **conn_kw)
        self.a = CompSimConn('MD1AAA', 'MD2BBB', incoming=False, **conn_kw)
        self._patches.append(mock.patch.object(l2sim, 'SimConn', CompSimConn))


def sim(**kw):
    return CompSim(**kw)


TEXT = b'Hallo MD2BBB, hier ist MD1AAA mit einem Test der Kompression im QSO.\r' * 12


class TestHooks(unittest.TestCase):

    def _connect(self, s):
        self.assertTrue(s.run_until(lambda: s.b is not None and s.a.l3_state_id == 5 and s.b.l3_state_id == 5))

    def test_sp_both_ways(self):
        with sim() as s:
            self._connect(s)
            self.assertEqual(s.a.comp.start(), '')
            s.a.tx_raw += TEXT
            self.assertTrue(s.run_until(lambda: bytes(s.b.rx_data).endswith(TEXT)))
            self.assertEqual(bytes(s.b.rx_data), b'//COMP 1\r' + TEXT)
            self.assertEqual((s.a.comp.snapshot()['state'], s.b.comp.snapshot()['state']), ('on', 'on'))
            self.assertLess(s.a.comp.snapshot()['tx_comp'], s.a.comp.snapshot()['tx_raw'])
            self.assertIn('comp:COMP: on (SP)', s.b.events)
            s.b.tx_raw += TEXT
            self.assertTrue(s.run_until(lambda: bytes(s.a.rx_data).endswith(TEXT)))
            s.a.comp.stop()
            s.a.tx_raw += b'plain\r'
            self.assertTrue(s.run_until(lambda: bytes(s.b.rx_data).endswith(b'plain\r')))
            self.assertEqual(s.b.comp.snapshot()['state'], 'off')

    def test_top_with_lost_frames(self):
        lost = {('A', 6), ('A', 9), ('B', 5)}
        with sim(drop=lambda src, conf, n: (src, n) in lost) as s:
            s.a.comp.family_default = 'top'
            self._connect(s)
            s.a.comp.start()
            s.a.tx_raw += TEXT
            self.assertTrue(s.run_until(lambda: bytes(s.b.rx_data).endswith(TEXT)))
            self.assertEqual(s.b.comp.snapshot()['state'], 'on')
            self.assertTrue(s.run_until(lambda: s.a.comp.snapshot()['state'] == 'on'))
            s.b.tx_raw += TEXT
            self.assertTrue(s.run_until(lambda: bytes(s.a.rx_data).endswith(TEXT)))

    def test_frames_on_air_are_packed(self):
        with sim() as s:
            self._connect(s)
            s.a.comp.start()
            sent = []
            orig = s.chan.send
            s.chan.send = lambda tick, src, dst, frame: (sent.append((src, bytes(frame.payload))),
                                                          orig(tick, src, dst, frame))
            s.a.tx_raw += TEXT
            self.assertTrue(s.run_until(lambda: bytes(s.b.rx_data).endswith(TEXT)))
            info = [p for src, p in sent if src == 'A' and p]
            self.assertEqual(info[0], b'//COMP 1\r')
            self.assertEqual(b''.join(huff_comp.sp_unpack(p) for p in info[1:]), TEXT)
            self.assertLess(sum(map(len, info[1:])), len(TEXT))

    def test_repetition_sends_the_same_bytes(self):
        """ SOLL 1: T1/REJ repeat the stored frame, nothing is packed again """
        lost = {('A', 3), ('A', 5)}
        with sim(drop=lambda src, conf, n: (src, n) in lost) as s:
            self._connect(s)
            s.a.comp.start()
            sent = {}
            orig = s.chan.send

            def send(tick, src, dst, frame):
                if src == 'A' and frame.payload and frame.ctl_byte.flag == 'I':
                    sent.setdefault(int(frame.ctl_byte.ns), set()).add(bytes(frame.payload))
                orig(tick, src, dst, frame)
            s.chan.send = send
            s.a.tx_raw += TEXT
            self.assertTrue(s.run_until(lambda: bytes(s.b.rx_data).endswith(TEXT) and not s.a.tx_buf_unACK))
            self.assertEqual(bytes(s.b.rx_data), b'//COMP 1\r' + TEXT)
            self.assertGreaterEqual(len(sent), 4)
            self.assertTrue(all(len(v) == 1 for v in sent.values()), sent)
            self.assertGreater(len(s.chan.mon('A')), len(sent) + 2)    # there were repetitions

    def _quiet_b(self, s, setup, frame):
        """ B gets frame from A while setup(B) runs a pipe / BBS forward / FT: COMP stays off, B sends no line """
        self._connect(s)
        setup(s.b)
        sent = []
        orig = s.chan.send

        def send(tick, src, dst, f):
            if src == 'B' and f.payload:
                sent.append(bytes(f.payload))
            orig(tick, src, dst, f)
        s.chan.send = send
        s.a.tx_raw += frame
        self.assertTrue(s.run_until(lambda: not s.a.tx_raw and not s.a.tx_buf_unACK))
        s.run_until(lambda: False, max_ticks=s.tick + 50)
        self.assertIsNone(s.b.comp.active())
        self.assertFalse(s.b.comp.tx_waiting())
        self.assertEqual(sent, [])
        return s.b.comp.snapshot()

    def test_mail_line_inside_a_frame(self):
        """ a mail read in the CLI that quotes //COMP 1 (COMP-T1, rule a) """
        with sim() as s:
            snap = self._quiet_b(s, lambda b: None, b'R:261222/0512Z @:MD1BBS\rSubject: SP\r//COMP 1\rText\r')
            self.assertEqual(snap['state'], 'off')
            self.assertTrue(bytes(s.b.rx_data).endswith(b'//COMP 1\rText\r'))

    def test_ft_text(self):
        """ a file that comes as text during a transfer, its line alone in a frame (rule b) """
        got = bytearray()
        with sim() as s:
            def ft(b):
                b.ft_obj = SimpleNamespace(ft_rx=lambda d: got.extend(d) or True)
                b._ft_handle_rx = lambda d: b.ft_obj.ft_rx(d)
            snap = self._quiet_b(s, ft, b'#HUF:ON#\r')
            self.assertEqual((snap['state'], snap['error']), ('off', ''))      # no request seen, no 'not allowed'
            self.assertEqual(bytes(got), b'#HUF:ON#\r')

    def test_bbs_forward(self):
        got = bytearray()
        with sim() as s:
            def fwd(b):
                b.bbs_connection = SimpleNamespace(connection_rx=lambda d: got.extend(d) or True)
                b._bbsFwd_rx = lambda d: b.bbs_connection.connection_rx(d)
            self._quiet_b(s, fwd, b'//COMP 1\r')
            self.assertEqual(bytes(got), b'//COMP 1\r')

    def test_pipe(self):
        got = bytearray()
        with sim() as s:
            def pipe(b):
                # R41: the pipe endpoint is the app binding; its data returns before COMP (no request read)
                b.app_bind = SimpleNamespace()
                b._app_bind_rx = lambda d: got.extend(d)
            self._quiet_b(s, pipe, b'//COMP 1\r')
            self.assertEqual(bytes(got), b'//COMP 1\r')

    def test_disconnect_sends_the_off_line_first(self):
        """ SOLL: //COMP 0 (packed) before the DISC """
        with sim() as s:
            self._connect(s)
            s.a.comp.start()
            s.a.tx_raw += b'73\r'
            self.assertTrue(s.run_until(lambda: bytes(s.b.rx_data).endswith(b'73\r')))
            s.a.conn_disco()
            self.assertTrue(s.run_until(lambda: s.a.closed and s.b.closed, max_ticks=5000))
            self.assertTrue(bytes(s.b.rx_data).endswith(b'73\r//COMP 0\r'))
            self.assertEqual(s.chan.mon('A')[-1], 'DISC+')

    def test_disconnect_while_top_waits(self):
        """ an open #HUF:ON# is given up: the held text goes out plain before the DISC """
        with sim() as s:
            s.a.comp.family_default = 'top'
            self._connect(s)
            s.b.comp = ConnComp(peer_allowed=lambda: False)     # B does not answer
            s.a.comp.start()
            s.a.tx_raw += b'Bye\r'
            s.run_until(lambda: False, max_ticks=s.tick + 30)
            s.a.conn_disco()
            self.assertTrue(s.run_until(lambda: s.a.closed and s.b.closed, max_ticks=5000))
            self.assertTrue(bytes(s.b.rx_data).endswith(b'Bye\r'))

    def _held(self, s):
        """ A switched TOP on, B never answers, A has user text held back """
        s.a.comp.family_default = 'top'
        self._connect(s)
        s.b.comp = ConnComp(peer_allowed=lambda: False)
        s.a.comp.start()
        s.a.tx_raw += b'73, bye\r'
        s.run_until(lambda: False, max_ticks=s.tick + 30)
        self.assertTrue(s.a.comp.holding())

    def test_quit_waits_for_held_text(self):
        """ DEV-AX25: a quit path (CLI QUIT, once is_tx_buff_empty) goes through conn_disco: the held text goes
            plain, then the DISC """
        with sim() as s:
            self._held(s)
            self.assertTrue(s.run_until(lambda: s.a.is_tx_buff_empty, max_ticks=s.tick + 200))   # the ask is acked
            self.assertTrue(s.a.comp.holding())                 # nothing to send now ...
            self.assertTrue(s.a.has_tx_data)                    # ... but text is held
            s.a.conn_disco()
            self.assertTrue(s.run_until(lambda: s.a.closed and s.b.closed, max_ticks=s.tick + 5000))
            self.assertTrue(bytes(s.b.rx_data).endswith(b'73, bye\r'))
            self.assertEqual(s.chan.mon('A')[-1], 'DISC+')

    def test_rr_at_once_while_holding(self):
        """ DEV-AX25: an I frame without P while TOP holds the text is answered by an RR at once (no poll) """
        with sim() as s:
            self._held(s)
            start = len(s.chan.log)
            s.b.tx_raw += b'Hallo MD1AAA\r'
            self.assertTrue(s.run_until(lambda: not s.b.tx_buf_unACK and bytes(s.a.rx_data).endswith(b'MD1AAA\r'),
                                        max_ticks=s.tick + 50))
            mon_a = [m for _t, src, m, _d in s.chan.log[start:] if src == 'A']
            mon_b = [m for _t, src, m, _d in s.chan.log[start:] if src == 'B']
            self.assertTrue(any(m.startswith('RR') for m in mon_a), mon_a)
            self.assertFalse(any(m.endswith('+') for m in mon_b), mon_b)     # B never had to poll
            self.assertTrue(s.a.comp.holding())

    def test_link_connection_untouched(self):
        with sim() as s:
            self._connect(s)
            s.b.is_link = True
            s.b.LINK_Connection = SimpleNamespace(own_port=object())   # the other leg, on another port
            s.b.LINK_rx_buff = SimpleNamespace(buffer_write=lambda d: s.b.rx_data.extend(d))
            s.a.tx_raw += b'//COMP 1\r'
            self.assertTrue(s.run_until(lambda: bytes(s.b.rx_data).endswith(b'//COMP 1\r')))
            self.assertIsNone(s.b.comp.active())                # a digi/link passes it on, never switches


if __name__ == '__main__':
    unittest.main()
