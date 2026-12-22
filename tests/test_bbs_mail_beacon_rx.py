"""PRIO 9 B2c: MAIL beacons of other boxes. Note for our own calls only from listed stations (F6,
BBS-16/17), forward start only for a partner with fwd_on_beacon (F7, off by default), with random delay
and at least 15 min per partner. Invented calls only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import unittest
from unittest.mock import MagicMock, patch

from bbs import bbs_mail_beacon as mb
from bbs.bbs_main import BBS
from cfg.default_config import getNew_BBS_cfg, getNew_BBS_FWD_cfg

FBB = b'21-Dec 12:00 <<< Mailbox MD2BBS Town >>> 12 active messages.\rMessages for\r MD3USR MD1BBS\r'


def frame(text=FBB, to='MAIL', frm='MD2BBS-1', pid='0xf0'):
    return {'to_call': to, 'from_call_str': frm, 'pid_hex': pid, 'payload': text}


class Rx(unittest.TestCase):
    def setUp(self):
        logging.getLogger('PoPT').disabled = True
        self.addCleanup(setattr, logging.getLogger('PoPT'), 'disabled', False)
        for p in (patch('bbs.bbs_main.POPT_CFG.get_stat_CFG_keys', return_value=['MD3USR', 'MD4ABC']),
                  patch('core.notify.publish', side_effect=lambda *a, **k: self.pub.append(a) or True)):
            p.start()
            self.addCleanup(p.stop)
        self.pub = []
        self.bbs = BBS.__new__(BBS)
        self.bbs._logTag = 'BBS-Test: '
        self.bbs._pms_cfg = dict(getNew_BBS_cfg(), user='MD1BBS')
        self.bbs._fwd_cfg = {'MD2BBS': dict(getNew_BBS_FWD_cfg(), dest_call='MD2BBS', port_id=0)}
        self.bbs._fwd_connections = []
        self.bbs._fwd_ports = {0: {}}
        self.bbs._fwd_port_cfg = {}
        self.bbs._fwd_BBS_q = {'MD2BBS': {}}
        self.bbs._fwd_stop = {}
        self.bbs.start_autoFwd = MagicMock()

    def rx(self, *frames, now=100.0):
        with patch('bbs.bbs_main.time.time', return_value=now):
            for f in frames:
                self.bbs.on_ui_frame(1, f)
        self.bbs._mail_beacon_rx_task(now=now + BBS.MB_RX_GROUP_S)

    def test_note_once_for_own_call(self):
        self.rx(frame())
        self.assertEqual([n[1:] for n in self.bbs.get_beacon_notes()], [('MD1BBS', 'MD2BBS'), ('MD3USR', 'MD2BBS')])
        self.assertEqual(len(self.pub), 2)
        self.assertEqual(self.pub[0][0], 'pms_mail')
        self.rx(frame(), now=900.0)
        self.assertEqual(len(self.bbs.get_beacon_notes()), 2)              # same beacon again: once

    def test_split_over_two_frames(self):
        self.rx(frame(FBB[:60]), frame(FBB[60:]))
        self.assertEqual(len(self.bbs.get_beacon_notes()), 2)

    def test_unknown_sender_ignored(self):
        self.rx(frame(frm='MD9EVL'))
        self.assertEqual(self.bbs.get_beacon_notes(), [])
        self.bbs._pms_cfg['mail_beacon_rx_calls'] = ['MD9EVL']               # own list
        self.rx(frame(frm='MD9EVL'), now=200.0)
        self.assertEqual(len(self.bbs.get_beacon_notes()), 2)

    def test_switch_known_only_off(self):
        self.bbs._pms_cfg['mail_beacon_rx_known_only'] = False
        self.rx(frame(frm='MD9EVL'))
        self.assertEqual(len(self.bbs.get_beacon_notes()), 2)

    def test_not_a_beacon(self):
        self.assertFalse(self.bbs.on_ui_frame(1, frame(to='CQ')))
        self.assertFalse(self.bbs.on_ui_frame(1, frame(pid='0xcf')))
        self.rx(frame(b'Mailbox MD2BBS is up'))                              # no list head
        self.assertEqual(self.bbs.get_beacon_notes(), [])

    def test_rx_switch_off(self):
        self.bbs._pms_cfg['mail_beacon_rx'] = False
        self.rx(frame())
        self.assertEqual(self.bbs.get_beacon_notes(), [])

    def test_queue_limit(self):
        for _ in range(BBS.MB_RX_MAX_Q + 10):
            self.bbs.on_ui_frame(1, frame())
        self.assertEqual(len(self.bbs._mb_rx_q), BBS.MB_RX_MAX_Q)

    def test_no_forward_by_default(self):
        self.rx(frame())
        self.bbs._mail_beacon_rx_task(now=10 ** 6)
        self.bbs.start_autoFwd.assert_not_called()

    def test_forward_with_delay_and_gap(self):
        self.bbs._fwd_cfg['MD2BBS']['fwd_on_beacon'] = True
        self.bbs._pms_cfg['mail_beacon_fwd_delay'] = [60, 60]
        self.rx(frame(), now=100.0)                                        # complete at 130 (M1), due at 190
        self.bbs._mail_beacon_rx_task(now=180.0)
        self.bbs.start_autoFwd.assert_not_called()                         # delay not over
        self.bbs._mail_beacon_rx_task(now=200.0)
        self.bbs.start_autoFwd.assert_called_once_with('MD2BBS')
        self.rx(frame(), now=300.0)                                        # within 15 min
        self.bbs._mail_beacon_rx_task(now=500.0)
        self.assertEqual(self.bbs.start_autoFwd.call_count, 1)
        self.rx(frame(), now=200.0 + mb.MIN_TRIGGER_GAP)
        self.bbs._mail_beacon_rx_task(now=200.0 + mb.MIN_TRIGGER_GAP + 100)
        self.assertEqual(self.bbs.start_autoFwd.call_count, 1)             # M2: t_o_next_conn of the first start
        self.bbs._fwd_BBS_q['MD2BBS']['bbs_fwd_timeout'] = 0
        self.rx(frame(), now=200.0 + 3 * mb.MIN_TRIGGER_GAP)                # the blocked try counts as a start
        self.bbs._mail_beacon_rx_task(now=200.0 + 3 * mb.MIN_TRIGGER_GAP + 100)
        self.assertEqual(self.bbs.start_autoFwd.call_count, 2)

    def test_forward_only_if_we_are_listed_and_not_running(self):
        self.bbs._fwd_cfg['MD2BBS']['fwd_on_beacon'] = True
        self.bbs._pms_cfg['mail_beacon_fwd_delay'] = [0, 0]
        self.rx(frame(FBB.replace(b' MD3USR MD1BBS', b' MD7XYZ')))
        self.bbs._mail_beacon_rx_task(now=10 ** 4)
        self.bbs.start_autoFwd.assert_not_called()
        conn = MagicMock()
        conn.get_dest_bbs_call.return_value = 'MD2BBS'
        self.bbs._fwd_connections = [conn]
        self.rx(frame(), now=10 ** 4)
        self.bbs._mail_beacon_rx_task(now=10 ** 4 + 10)
        self.bbs.start_autoFwd.assert_not_called()                         # forward already running

    def test_listed_station_is_no_forward_partner(self):
        self.bbs._pms_cfg['mail_beacon_rx_calls'] = ['MD9OTH']
        self.bbs._pms_cfg['mail_beacon_fwd_delay'] = [0, 0]
        self.rx(frame(frm='MD9OTH'))
        self.bbs._mail_beacon_rx_task(now=10 ** 4)
        self.bbs.start_autoFwd.assert_not_called()


class RxM1M2(Rx):
    test_note_once_for_own_call = test_split_over_two_frames = test_unknown_sender_ignored = None
    test_switch_known_only_off = test_not_a_beacon = test_rx_switch_off = test_queue_limit = None
    test_no_forward_by_default = test_forward_with_delay_and_gap = None
    test_forward_only_if_we_are_listed_and_not_running = test_listed_station_is_no_forward_partner = None

    """ CONVERSE>BBS-5: M1 a beacon over several slow frames stays one beacon; M2 the beacon forward takes the
        checks of the normal forward start at start time """

    def test_m1_slow_frames_stay_one_beacon(self):
        # head in the first frame, the calls in the second (no head): with 3 s the calls were lost
        with patch('bbs.bbs_main.time.time', return_value=100.0):
            self.bbs.on_ui_frame(1, frame(FBB[:FBB.index(b' MD3USR')]))
        self.bbs._mail_beacon_rx_task(now=110.0)                            # 10 s later: still open
        with patch('bbs.bbs_main.time.time', return_value=112.0):
            self.bbs.on_ui_frame(1, frame(FBB[FBB.index(b' MD3USR'):]))
        self.bbs._mail_beacon_rx_task(now=112.0 + BBS.MB_RX_GROUP_S)
        self.assertEqual(len(self.bbs.get_beacon_notes()), 2)

    def test_m1_group_closes_at_the_latest(self):
        key, open_until = (1, 'MD2BBS-1'), []
        for t in range(0, BBS.MB_RX_GROUP_MAX_S + 20, 20):      # a frame every 20 s, never a 30 s pause
            with patch('bbs.bbs_main.time.time', return_value=100.0 + t):
                self.bbs.on_ui_frame(1, frame(b'x'))
            self.bbs._mail_beacon_rx_task(now=100.0 + t + 1)
            if key in self.bbs._mb_rx_groups:
                open_until.append(t)
        self.assertEqual(open_until[0], 0)
        self.assertLess(max(open_until), BBS.MB_RX_GROUP_MAX_S)

    def planned(self):
        self.bbs._fwd_cfg['MD2BBS']['fwd_on_beacon'] = True
        self.bbs._pms_cfg['mail_beacon_fwd_delay'] = [600, 600]
        self.rx(frame(), now=100.0)
        self.bbs.start_autoFwd.assert_not_called()      # planned, not due yet

    def test_m2_blockers_at_start(self):
        cases = [
            ('pause', lambda b: b._pms_cfg.update({b.FWD_PAUSED_KEY: True})),
            ('pms', lambda b: b._pms_cfg.update(enable_fwd=False)),
            ('beacon off', lambda b: b._fwd_cfg['MD2BBS'].update(fwd_on_beacon=False)),
            ('noConnect', lambda b: b._fwd_cfg['MD2BBS'].update(noConnect=True)),
            ('dx', lambda b: b._fwd_stop.update({0: 10 ** 12})),
            ('sysop', lambda b: b._st().block('MD2BBS')),
            ('timeout', lambda b: b._fwd_BBS_q['MD2BBS'].update(bbs_fwd_timeout=10 ** 12)),
            ('port limit', lambda b: setattr(b, '_fwd_connections', [MagicMock(
                get_port_id=MagicMock(return_value=0), get_dest_bbs_call=MagicMock(return_value='MD5BBS'))])),
            ('send limit', lambda b: b._fwd_ports[0].update(block_byte_c=10 ** 9)),
        ]
        for name, block in cases:
            with self.subTest(name):
                self.setUp()
                self.planned()                          # planned while everything was fine
                block(self.bbs)
                self.bbs._mail_beacon_rx_task(now=10 ** 4)
                self.bbs.start_autoFwd.assert_not_called()

    def test_m2_start_sets_timeout_and_counts_error(self):
        self.planned()
        self.bbs.start_autoFwd.return_value = None
        self.bbs.note_fwd_error = MagicMock()
        self.bbs._mail_beacon_rx_task(now=10 ** 4)
        self.bbs.start_autoFwd.assert_called_once_with('MD2BBS')
        self.assertGreater(self.bbs._fwd_BBS_q['MD2BBS']['bbs_fwd_timeout'], 0)
        self.bbs.note_fwd_error.assert_called_once_with('MD2BBS', 'connect failed')


if __name__ == '__main__':
    unittest.main()
