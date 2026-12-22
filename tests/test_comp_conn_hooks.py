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
        self.comp = ConnComp(notice=lambda text: self._event(f'comp:{text}'))
        self._prp_remote = SimpleNamespace(prp_tx_buffer=SimpleNamespace(get_payload_fm_tx_buffer=self._read))
        self.comp.peer_offers(b'[PoPT-1.0-C$]')
        # as AX25Conn.__init__ builds it
        self._is_tx_buffer = lambda: (self.comp.tx_waiting() or bool(self._tx_buf_l3) or
                                      (not self.comp.holding() and bool(self.tx_raw)))
        self.app_bind = None
        self.tx_buf_rawData = None          # the PRP buffer of the real connection reads it; here _read
        self.rx_buf_rawData = bytearray()
        self.rx_buf_last_data = bytearray()

    def _read(self, n, raw_buf=None):
        data = bytearray(self.tx_raw[:n])
        del self.tx_raw[:n]
        return data

    _get_payload_fm_tx_buffer = AX25Conn._get_payload_fm_tx_buffer
    _process_recv_data = AX25Conn._process_recv_data

    # the application side of _process_recv_data
    @property
    def is_incoming_conn(self):
        return self._incoming_conn

    def _pipe_rx(self, data):
        return False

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
