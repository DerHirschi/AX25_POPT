"""KOORDINATION>CORE-53 (R48): channel 0 is no channel, get_all_connections never moves it.

Live 2.127.63: "Connection-Manager: L4 LL-... had the same channel 0 as another one, now 1", then the
QSO frame found no tag for the data of channel 1. The uplink of a local link stays on channel 0 (it is
linked to the user's connection, it has no own channel), so two of them, or one and any other
connection not yet assigned, met on channel 0. A caller with with_null=True (GUI side frame, PRP
admin, disco_all_Conn) then moved one of them onto a user channel.
"""
import unittest
from types import SimpleNamespace

from cfg.constant import SERVICE_CH_START
from core.connection_manager import ConnectionManager
from tests.log_assert import assert_no_logs


class _Conn:
    def __init__(self, ch=0):
        self.ch_index = ch
        self.discos = 0

    def conn_disco(self):
        self.discos += 1


class _Gui:
    def __init__(self):
        self.updates = 0

    def conn_btn_update(self):
        self.updates += 1


def _manager(ports=None, l4=None, gui=None):
    cm = ConnectionManager.__new__(ConnectionManager)
    port_objs = {pid: (SimpleNamespace(connections=dict(conns)) if conns is not None else None)
                 for pid, conns in (ports or {}).items()}      # None: a port slot without a port
    cm._popt_handler = SimpleNamespace(port_manager=SimpleNamespace(ax25_ports=port_objs))
    cm.l4_sessions = dict(l4 or {})
    cm._gui = lambda: gui
    return cm, port_objs


class TestChannelZero(unittest.TestCase):
    def test_many_on_channel_0_stay_there(self):
        gui = _Gui()
        a = _Conn(1)
        p0 = _Conn(0)                                   # AX.25 connection not yet assigned
        ll1, ll2 = _Conn(0), _Conn(0)                   # uplinks of two local links
        cm, _ports = _manager({0: {'a': a, 'p0': p0}}, l4={'LL-1': ll1, 'LL-2': ll2}, gui=gui)
        with assert_no_logs(self, 'PoPT'):
            ret = cm.get_all_connections(with_null=True)
        self.assertEqual([c.ch_index for c in (a, p0, ll1, ll2)], [1, 0, 0, 0])
        self.assertEqual(sorted(ret), [0, 1])
        self.assertIs(ret[1], a)
        self.assertEqual(gui.updates, 0)

    def test_without_null_unchanged(self):
        ll1, ll2 = _Conn(0), _Conn(0)
        cm, _ports = _manager({0: {}}, l4={'LL-1': ll1, 'LL-2': ll2})
        self.assertEqual(cm.get_all_connections(), {})
        self.assertEqual((ll1.ch_index, ll2.ch_index), (0, 0))

    def test_real_twin_still_repaired(self):
        a, b = _Conn(2), _Conn(2)
        ll1, ll2 = _Conn(0), _Conn(0)
        cm, _ports = _manager({0: {'a': a, 'b': b}}, l4={'LL-1': ll1, 'LL-2': ll2})
        cm.get_all_connections(with_null=True)                  # S2 1d: the getter only reads
        self.assertEqual((a.ch_index, b.ch_index), (2, 2))
        with self.assertLogs('PoPT', 'WARNING') as logs:        # WARNING since R68 B1
            self.assertEqual(cm.repair_channel_twins(), 1)
        self.assertEqual((a.ch_index, b.ch_index), (2, 1))
        self.assertEqual((ll1.ch_index, ll2.ch_index), (0, 0))
        self.assertEqual(len(logs.output), 1)

    def test_insert_after_channel_0_sessions(self):
        ll1, ll2 = _Conn(0), _Conn(0)
        new = _Conn(0)
        cm, ports = _manager({0: {'n': new}}, l4={'LL-1': ll1, 'LL-2': ll2})
        cm.insert_new_connection_PH(new)
        self.assertEqual(new.ch_index, 1)
        cm.get_all_connections(with_null=True)
        self.assertEqual((new.ch_index, ll1.ch_index, ll2.ch_index), (1, 0, 0))

    def test_service_range_untouched(self):
        s = _Conn(SERVICE_CH_START)
        ll1, ll2 = _Conn(0), _Conn(0)
        cm, _ports = _manager({0: {'s': s}}, l4={'LL-1': ll1, 'LL-2': ll2})
        with assert_no_logs(self, 'PoPT'):
            cm.get_all_connections(with_null=True)
        self.assertEqual((s.ch_index, ll1.ch_index, ll2.ch_index), (SERVICE_CH_START, 0, 0))


class TestAllConnections(unittest.TestCase):
    def test_lists_every_connection_without_change(self):
        a, p0 = _Conn(1), _Conn(0)
        ll1, ll2 = _Conn(0), _Conn(0)
        cm, _ports = _manager({0: {'a': a, 'p0': p0, 'none': None}, 1: None}, l4={'LL-1': ll1, 'LL-2': ll2})
        ret = cm.all_connections()
        self.assertEqual(len(ret), 4)
        for conn in (a, p0, ll1, ll2):
            self.assertIn(conn, ret)
        self.assertEqual([c.ch_index for c in (a, p0, ll1, ll2)], [1, 0, 0, 0])

    def test_disco_all_reaches_every_channel_0_connection(self):
        a, p0 = _Conn(1), _Conn(0)
        ll1, ll2 = _Conn(0), _Conn(0)
        cm, _ports = _manager({0: {'a': a, 'p0': p0}}, l4={'LL-1': ll1, 'LL-2': ll2})
        cm.disco_all_Conn()
        self.assertEqual([c.discos for c in (a, p0, ll1, ll2)], [2, 2, 2, 2])
        self.assertEqual([c.ch_index for c in (a, p0, ll1, ll2)], [1, 0, 0, 0])


if __name__ == '__main__':
    unittest.main()
