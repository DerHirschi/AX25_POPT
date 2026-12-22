"""
Capture 22.12. (DEV-Koordination, described only): a node (TNN 1.79, a second one does the same) sends frames with
its own call twice in the path, both repeated ('via MD1NOD*,MD1NOD*'). TNN builds the path of its onward link so
(l7conn.c: the uplink's path plus its call); it is the sender of these frames, not a digi that repeated twice.
TNN stays as it is, PoPT has to cope:
1. received: the answer path is the reversed path with both entries ('MD1NOD,MD1NOD', no H). TNN finds its link
   by the address it would send itself (l2rx.c takfhd: reversed, H toggled = 'MD1NOD*,MD1NOD*'), a shortened
   'MD1NOD' would not match.
2. MH and path learning: the route is stored as heard, no crash; collapse_adjacent gives the path to connect over
   ('MD1NOD'); the MH autoroute skips paths with a repeat (connection_manager, R41 3b).
3. PoPT as the digi that is twice in the path: H on both entries at once, the frame goes once. Before only the
   first one got H, nobody repeated the second one: the link never came up (both digi modes), and a copy heard
   back would have been sent again. A frame 'MD2DIG*,MD2DIG' (our first entry repeated, the second not) is our
   own transmission heard back: dropped (repeated_by_us). A digi twice but not in a row ('D,X,D') is unchanged.
4. monitor: both entries with '*'.
Calls MD<n>xxx, invented.
"""
import unittest
from collections import deque
from datetime import datetime
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_l2.ax25_path import collapse_adjacent, repeated_by_us
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_l3.ax25Connection import AX25Conn
from ax25.ax25_util import ax25MHList, ax25monitor
from ax25.ax25_util.ax25Statistics import MH
from digi_sim import DIGI, DigiSim

NODE = 'MD1NOD'


def _frame(vias, h=(), frm='MD3USR', to='MD5POP', flag='SABM'):
    """ encoded and decoded again: vias with H as in h (indexes) """
    f = AX25Frame(dict(from_call_str=frm, to_call_str=to, via_calls=list(vias)))
    getattr(f.ctl_byte, flag + 'cByte')()
    f.ctl_byte.cmd, f.ctl_byte.pf = True, True
    for i, ca in enumerate(f.via_calls):
        ca.c_bit = i in h
    f.encode_ax25frame(digi=True)
    back = AX25Frame()
    back.decode_ax25frame(bytes(f.data_bytes))
    return back


def _path(frame):
    return ','.join(ca.call_str + ('*' if ca.c_bit else '') for ca in frame.via_calls)


class TestReceived(unittest.TestCase):
    def test_frame_decodes_with_both_entries(self):
        f = _frame([NODE, NODE], h=(0, 1))
        self.assertEqual(_path(f), 'MD1NOD*,MD1NOD*')
        self.assertTrue(f.is_digipeated)

    def test_answer_path_keeps_both_entries(self):
        conf = _frame([NODE, NODE], h=(0, 1)).get_frame_conf()
        conn = AX25Conn.__new__(AX25Conn)
        AX25Conn._init_address(conn, conf, rx=True)
        self.assertEqual(conn.via_calls, [NODE, NODE])
        self.assertEqual((conn.my_call_str, conn.to_call_str), ('MD5POP', 'MD3USR'))
        # the answer as it goes out: both entries, no H - what TNN matches against its link
        ua = AX25Frame(dict(from_call_str=conn.my_call_str, to_call_str=conn.to_call_str,
                            via_calls=list(conn.via_calls)))
        ua.ctl_byte.UAcByte()
        ua.encode_ax25frame()
        back = AX25Frame()
        back.decode_ax25frame(bytes(ua.data_bytes))
        self.assertEqual(_path(back), 'MD1NOD,MD1NOD')


class TestMhAndPath(unittest.TestCase):
    def setUp(self):
        user_db = mock.MagicMock()
        user_db.get_entry.return_value = mock.MagicMock(Distance=-1.0, LOC='')
        p = mock.patch.object(ax25MHList, 'USER_DB', user_db)
        p.start()
        self.addCleanup(p.stop)
        mh = MH.__new__(MH)
        mh._MH_db = {}
        mh._short_MH = deque([], maxlen=40)
        mh.parm_new_call_alarm = False
        mh.parm_distance_alarm = 0
        mh.parm_lastseen_alarm = 0
        mh.parm_alarm_ports = [0]
        mh._set_dx_alarm = mock.MagicMock()
        mh._own_bases = (10 ** 12, frozenset({'MD5POP'}))
        self.mh = mh

    def test_route_as_heard_once_per_frame(self):
        for flag in ('SABM', 'RR', 'RR'):
            conf = _frame([NODE, NODE], h=(0, 1), flag=flag).get_frame_conf()
            conf['rx_time'] = datetime(2026, 12, 22, 10, 0)
            self.mh.process_frame({'port_id': 0, 'primary_port_id': -1, 'ax_frame': conf})
        ent = self.mh._MH_db[0]['MD3USR']
        self.assertEqual(ent.route, [NODE, NODE])
        self.assertEqual(ent.all_routes, [[NODE, NODE]])
        self.assertEqual(ent.pac_n, 3)
        # the node, heard directly (last repeated digi): one entry, counted once per frame, not twice
        self.assertEqual(sorted(self.mh._MH_db[0]), [NODE, 'MD3USR'])
        node = self.mh._MH_db[0][NODE]
        self.assertEqual((node.pac_n, node.route), (3, []))

    def test_path_to_connect_over(self):
        self.assertEqual(collapse_adjacent([NODE, NODE]), [NODE])
        self.assertEqual(collapse_adjacent(['MD1NOD', 'md1nod-0', 'MD2XYZ', 'MD1NOD']), ['MD1NOD', 'MD2XYZ', 'MD1NOD'])
        self.assertEqual(collapse_adjacent([NODE, f'{NODE}-1']), [NODE, f'{NODE}-1'])
        self.assertEqual(collapse_adjacent([]), [])


class TestPoptIsTheDigiTwice(unittest.TestCase):
    def _connect(self, managed):
        with DigiSim(digi_cfg=dict(managed_digi=managed), a_via=[f'{DIGI}-1', f'{DIGI}-1']) as sim:
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            sim.a.tx_raw += b'x' * 300
            self.assertTrue(sim.run_until(lambda: len(sim.c.rx_data) >= 300, max_s=120))
            self.assertEqual(bytes(sim.c.rx_data), b'x' * 300)
            heard = sim.c_rx_frames + sim.a_rx_frames
            self.assertTrue(heard)
            self.assertEqual({_path(f) for f in heard}, {'MD2DIG-1*,MD2DIG-1*'})
            # every frame D sent was heard once by A and once by C (one transmission each)
            self.assertEqual(len(sim.a_rx_frames), len(sim.c_rx_frames))

    def test_managed_digi(self):
        self._connect(True)

    def test_simple_digi(self):
        self._connect(False)

    def test_both_entries_get_h_at_once(self):
        f = _frame([DIGI, DIGI, 'MD4NXT'])
        self.assertTrue(f.digi_check_and_encode(call=DIGI, h_bit_enc=True))
        self.assertEqual(_path(f), 'MD2DIG*,MD2DIG*,MD4NXT')

    def test_not_in_a_row_unchanged(self):
        f = _frame([DIGI, 'MD4NXT', DIGI])
        self.assertTrue(f.digi_check_and_encode(call=DIGI, h_bit_enc=True))
        self.assertEqual(_path(f), 'MD2DIG*,MD4NXT,MD2DIG')

    def test_own_transmission_heard_back(self):
        self.assertTrue(repeated_by_us([(DIGI, True), (DIGI, False)], DIGI))
        self.assertTrue(repeated_by_us([('MD1AAA', True), (DIGI, True), (f'{DIGI}-0', False)], DIGI))
        self.assertFalse(repeated_by_us([(DIGI, False), (DIGI, False)], DIGI))
        self.assertFalse(repeated_by_us([(DIGI, True), ('MD4NXT', True), (DIGI, False)], DIGI))
        self.assertFalse(repeated_by_us([(DIGI, True), (DIGI, True)], DIGI))

    def test_half_repeated_frame_is_not_sent_again(self):
        for managed in (True, False):
            with DigiSim(digi_cfg=dict(managed_digi=managed), a_connects=False) as sim:
                port = sim.ports[sim.mh_port]
                sent = []
                port.tx_out = lambda fr, ch=0: sent.append(fr)
                port.rx_handler(_frame([f'{DIGI}-1', f'{DIGI}-1'], h=(0,), frm='MD1AAA', to='MD3CCC'))
                for _ in range(300):
                    sim.step()
                self.assertEqual(sent, [], managed)
                self.assertEqual(sim.c_rx_frames, [], managed)


class TestMonitor(unittest.TestCase):
    def test_both_entries_shown_repeated(self):
        conf = _frame([NODE, NODE], h=(0, 1), flag='UA').get_frame_conf()
        conf['rx_time'] = datetime(2026, 12, 22, 10, 0)
        with mock.patch.object(ax25monitor.POPT_CFG, 'get_guiCFG_locator', return_value=''):
            out = ax25monitor.monitor_frame_inp(conf, dict(port_name='P0', distance=False))
        text = out if isinstance(out, str) else str(out)
        self.assertIn('via MD1NOD* MD1NOD*', text)


if __name__ == '__main__':
    unittest.main()
