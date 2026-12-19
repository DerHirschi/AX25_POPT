"""
AX25Port.digi_rows() (DEV-CLI request CLI>AX25-1, user decision N20): read-only list of the digipeater
L2 connections of a port for the CLI USER tables. No port is opened, digi objects are fakes.
"""
import datetime
import unittest
from types import SimpleNamespace

import cli  # noqa: import order (circular imports in PoPT)
from ax25.ax25_ports.ax25Port import AX25Port, _TNN_STATE_NAMES


class FakeDigi:
    def __init__(self, rx, tx):
        self._rx, self._tx = rx, tx

    def get_rx_conn(self):
        return self._rx

    def get_tx_conn(self):
        return self._tx


def _port(digis):
    port = object.__new__(AX25Port)
    port.port_id = 2
    port._logTag = ''
    port._digi_connections = digis
    return port


class TestDigiRows(unittest.TestCase):
    def test_rows(self):
        start = datetime.datetime.now() - datetime.timedelta(seconds=90)
        rx = SimpleNamespace(to_call_str='MD1ABC', l3_state_id=5, rx_byte_count=120, tx_byte_count=40,
                             time_start=start)
        tx = SimpleNamespace(to_call_str='MD2XYZ-5')
        digi = FakeDigi(rx, tx)
        rows = _port({'uid-rx': digi, 'uid-tx': digi}).digi_rows()     # one object under two uids
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual({k: row[k] for k in ('src', 'dst', 'port', 'st', 'rx_bytes', 'tx_bytes')},
                         dict(src='MD1ABC', dst='MD2XYZ-5', port=2, st='IXF', rx_bytes=120, tx_bytes=40))
        self.assertIn(row['time'], (89, 90, 91))
        self.assertNotIn('host', row)

    def test_setup_without_tx_side_and_broken_entries(self):
        rx = SimpleNamespace(to_call_str='MD1ABC', l3_state_id=2)
        rows = _port({'a': FakeDigi(rx, None), 'b': FakeDigi(None, None), 'c': object()}).digi_rows()
        self.assertEqual(rows, [dict(src='MD1ABC', dst='', port=2, st='SET', rx_bytes=None, tx_bytes=None,
                                     time=None)])

    def test_state_names_follow_tnn(self):
        self.assertEqual([_TNN_STATE_NAMES[i] for i in range(1, 17)],
                         ['DSC', 'SET', 'FMR', 'DRQ', 'IXF', 'REJ', 'WAK', 'DBS', 'RBS', 'BBS',
                          'WDB', 'WRB', 'WBB', 'RDB', 'RRB', 'RBB'])



class TestDigiSnapshot(unittest.TestCase):
    def test_snapshot(self):
        rx = SimpleNamespace(to_call_str='MD1ABC', l3_state_id=5)
        tx = SimpleNamespace(to_call_str='MD2XYZ-5', own_port=SimpleNamespace(port_id=4))
        digi = FakeDigi(rx, tx)
        port = _port({'a': digi, 'b': digi, 'c': FakeDigi(SimpleNamespace(to_call_str='MD3QQQ'), None),
                      'd': object()})
        port._digi_frames = {'rx': 7, 'tx': 6, 'ui': 2}
        snap = port.digi_snapshot()
        self.assertEqual(snap, {'active': 2,
                                'routes': [(2, 4, 'MD1ABC', 'MD2XYZ-5'), (2, None, 'MD3QQQ', '')],
                                'frames': {'rx': 7, 'tx': 6, 'ui': 2}})
        snap['frames']['rx'] = 0                  # a copy, not the live counter
        self.assertEqual(port._digi_frames['rx'], 7)

    def test_counters(self):
        from classes.CLbuffers import ListBuffer
        port = _port({})
        port._digi_frames = {'rx': 0, 'tx': 0, 'ui': 0}
        port._digi_buf = ListBuffer()
        port._digi_TXD = 0
        port._port_cfg = {'parm_MaxFrame': 5}
        port.tx = lambda frame: None
        for flag in ('UI', 'I', 'UI'):
            port.add_frame_to_digiBuff(SimpleNamespace(ctl_byte=SimpleNamespace(flag=flag)))
        self.assertTrue(port._tx_digi_buf())
        self.assertEqual(port.digi_snapshot()['frames'], {'rx': 3, 'tx': 3, 'ui': 2})


if __name__ == '__main__':
    unittest.main()
