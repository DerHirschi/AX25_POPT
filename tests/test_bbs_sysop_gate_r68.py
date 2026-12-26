"""SECURITY>KOORDINATION-405 S7 (R68): a forward partner could flood the sysop - every incoming PN without a way and
every mail that could not be stored gave its own sysop PN. Now per partner and cause one PN at once, the cases of the
next hour only counted, then one summary PN with the count (or the next PN carries it). Calls invented (MD<n>xxx)."""
import cli  # noqa: F401  (import order)
import unittest
from unittest import mock

from bbs import bbs_main, bbs_fnc
from bbs import bbs_sysop_gate as sg
from bbs.bbs_fwd_connection import BBSConnection


class Clock:
    def __init__(self):
        self.now = 1_800_000_000.0

    def __call__(self):
        return self.now


class Gate(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.gate = sg.SysopGate(clock=self.clock)

    def test_first_at_once_then_counted_then_summary(self):
        self.assertEqual(self.gate.offer('MD3BBS', 'no_route'), (True, 0))
        for _ in range(40):
            self.assertEqual(self.gate.offer('md3bbs', 'no_route'), (False, 0))
        self.assertEqual(self.gate.due(), [])                       # hour not over
        self.clock.now += sg.WINDOW_S
        (partner, cause, count, _since), = self.gate.due()
        self.assertEqual((partner, cause, count), ('MD3BBS', 'no_route', 40))
        self.assertEqual(self.gate.due(), [])                       # told once

    def test_partner_and_cause_apart(self):
        self.assertTrue(self.gate.offer('MD3BBS', 'no_route')[0])
        self.assertTrue(self.gate.offer('MD3BBS', 'rx_error')[0])
        self.assertTrue(self.gate.offer('MD4BBS', 'no_route')[0])
        self.assertFalse(self.gate.offer('MD3BBS', 'no_route')[0])

    def test_next_pn_after_the_hour_carries_the_count(self):
        self.gate.offer('MD3BBS', 'no_route')
        self.gate.offer('MD3BBS', 'no_route')
        self.gate.offer('MD3BBS', 'no_route')
        self.clock.now += sg.WINDOW_S
        self.assertEqual(self.gate.offer('MD3BBS', 'no_route'), (True, 2))
        self.assertEqual(self.gate.due(), [])

    def test_keys_bounded(self):
        for n in range(sg.KEYS_MAX + 30):
            self.clock.now += 1
            self.gate.offer(f'MD{n % 9}B{n:03d}', 'no_route')
        self.assertEqual(len(self.gate._state), sg.KEYS_MAX)


def _box(clock):
    box = bbs_main.BBS.__new__(bbs_main.BBS)
    box._logTag = 't: '
    box.send_sysop_msg = mock.Mock()
    box._sysop_gate_obj = sg.SysopGate(clock=clock)
    return box


class BoxPn(unittest.TestCase):
    """ the incoming PN without a way (_fwd_check_one) through the gate, keyed by the delivering partner """

    def setUp(self):
        for p in (mock.patch.object(bbs_main, 'BBS_LOG'), mock.patch.object(bbs_fnc, 'BBS_LOG')):
            p.start()
            self.addCleanup(p.stop)
        self.clock = Clock()
        self.box = _box(self.clock)
        self.box._own_bbs_address = 'MD2BBS.#AB.DEU.EU'
        self.box._check_cc_tab = mock.Mock()
        self.box._is_fwd_local = mock.Mock(return_value=False)
        self.box._get_fwd_bbs_pn = mock.Mock(return_value='')          # no way
        self.box._db = mock.Mock()

    def row(self, n, via='MD3BBS'):
        path = str([f'R:261226/1200z @:{via}.#AB.DEU.EU #:{n} $:{n}_MD5BBS', 'R:261226/1150z @:MD5BBS.#CD.DEU.EU'])
        return [n, f'{n}_MD5BBS', 'MD5USR', 'MD5BBS.#CD.DEU.EU', f'MD6X{n % 10}', 'MD9NIX.#XX.EU', 10, 'S', b'', b'x',
                path, '2026-12-26 12:00:00', '2026-12-26 11:00:00', '', '', 'P']

    def run_rows(self, rows):
        with mock.patch.object(bbs_main, 'build_msg_header', side_effect=lambda msg, *a: msg):
            for r in rows:
                self.box._fwd_check_one(r, 't: ')

    def test_flood_of_one_partner_gives_one_pn(self):
        self.run_rows([self.row(n) for n in range(30)])
        self.assertEqual(self.box.send_sysop_msg.call_count, 1)
        self.run_rows([self.row(99, via='MD4BBS')])                # another partner is told at once
        self.assertEqual(self.box.send_sysop_msg.call_count, 2)

    def test_summary_after_the_hour(self):
        self.run_rows([self.row(n) for n in range(5)])
        self.clock.now += sg.WINDOW_S
        self.box._sysop_gate_flush()
        self.assertEqual(self.box.send_sysop_msg.call_count, 2)
        topic, text = self.box.send_sysop_msg.call_args[0]
        self.assertIn('MD3BBS', topic)
        self.assertIn('4', text)

    def test_partner_from_the_path(self):
        self.assertEqual(bbs_main.BBS._rx_partner(self.row(1, via='MD7BBS')[10], 'MD5BBS'), 'MD7BBS')
        self.assertEqual(bbs_main.BBS._rx_partner('[]', 'MD5BBS.#CD.DEU.EU'), 'MD5BBS')
        self.assertEqual(bbs_main.BBS._rx_partner(None, ''), '?')


class RxError(unittest.TestCase):
    """ a partner sending mails that can't be stored: one PN per hour, the rest counted """

    def test_kept_mails_one_pn(self):
        clock = Clock()
        box = _box(clock)
        box.note_fwd_error = mock.Mock()
        conn = BBSConnection.__new__(BBSConnection)
        conn._bbs = box
        conn._dest_bbs_call = 'MD3BBS'
        conn._logTag = 't: '
        conn._rx_msg_header = {}
        with mock.patch('bbs.bbs_fwd_connection.save_rx_error', return_value='f.txt'), \
                mock.patch('bbs.bbs_fwd_connection.BBS_LOG'), mock.patch.object(bbs_main, 'BBS_LOG'):
            for n in range(12):
                conn._keep_rx_error(b'x', f'{n}_MD3BBS', 'DB insert failed')
        self.assertEqual(box.send_sysop_msg.call_count, 1)
        self.assertEqual(box.note_fwd_error.call_count, 12)        # the partner status still sees every one


if __name__ == '__main__':
    unittest.main()
