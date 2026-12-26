"""R68 B1 (TestBBS, routing net, four nodes started at once): 'MD9RA:MD9RD on Port 0 had the same channel 11 as
another one, now 12'. The capture: D got SABMs from A and C, then built its own routing link to C, 1 ms before the
ERROR, and answered the SABMs only 0.4 s later (tasker overloaded).

Cause: an incoming AX25Conn takes its channel inside its own constructor (S1 handle_rx -> _rx_SABM ->
insert_new_connection); the port stores it in port.connections only after the constructor (C-text, CLI, UA in
between). A channel assignment in that window (the routing link, core tasker) did not see it and gave the same
channel. Now a given channel counts as taken until a scan sees the connection (at most CH_PENDING_S).
Calls made up (MD<n>xxx)."""
import cli  # noqa: F401  (import order)
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.constant import SERVICE_CH_START
from core import connection_manager as cm_mod
from core.connection_manager import ConnectionManager


class Conn:
    def __init__(self, uid):
        self.uid, self.ch_index = uid, 0


def manager():
    cm = ConnectionManager.__new__(ConnectionManager)
    cm.port = SimpleNamespace(connections={})
    cm._popt_handler = SimpleNamespace(port_manager=SimpleNamespace(ax25_ports={0: cm.port}))
    cm.l4_sessions = {}
    cm._gui_conn_btn_update = lambda: None
    return cm


class TestPending(unittest.TestCase):
    def test_link_inside_its_constructor_keeps_its_channel(self):
        """ the B1 order: A gets 11 in its constructor (not in the port yet), then D's routing link to C """
        cm = manager()
        a = Conn('MD9RA:MD9RD')
        cm.insert_new_connection_PH(a, is_service=True)              # inside AX25Conn.__init__
        link = Conn('MD9RD:MD9RC')
        cm.port.connections[link.uid] = link                         # build_new_connection stores it first
        cm.insert_new_connection_PH(link, is_service=True)
        cm.port.connections[a.uid] = a                               # the port stores A after its constructor
        self.assertEqual((a.ch_index, link.ch_index), (SERVICE_CH_START, SERVICE_CH_START + 1))
        with mock.patch.object(cm_mod.logger, 'error') as err:
            self.assertEqual(cm.repair_channel_twins(), 0)
        err.assert_not_called()

    def test_seen_in_the_port_is_forgotten(self):
        cm = manager()
        a = Conn('MD2AAA:MD1NOD')
        cm.insert_new_connection_PH(a)
        self.assertEqual(len(cm._ch_pending), 1)
        self.assertEqual(cm.get_all_connections(), {1: a})          # taken already (a pure read)
        cm.port.connections[a.uid] = a
        cm.get_all_connections()
        self.assertEqual(cm._ch_pending, {})

    def test_never_stored_frees_the_channel_after_the_deadline(self):
        """ a constructor that failed (ConnectionError): the channel is free again after CH_PENDING_S """
        cm = manager()
        clock = [100.0]
        with mock.patch.object(cm_mod.time, 'monotonic', lambda: clock[0]):
            lost = Conn('MD3BBB:MD1NOD')
            cm.insert_new_connection_PH(lost)
            nxt = Conn('MD4CCC:MD1NOD')
            cm.insert_new_connection_PH(nxt)
            self.assertEqual(nxt.ch_index, 2)
            cm.port.connections[nxt.uid] = nxt
            clock[0] += cm_mod.CH_PENDING_S + 0.1
            third = Conn('MD5DDD:MD1NOD')
            cm.insert_new_connection_PH(third)
        self.assertEqual(third.ch_index, 1)
        self.assertNotIn(id(lost), cm._ch_pending)

    def test_channel_given_back_is_forgotten(self):
        cm = manager()
        a = Conn('MD6EEE:MD1NOD')
        cm.insert_new_connection_PH(a)
        a.ch_index = 0
        b = Conn('MD7FFF:MD1NOD')
        cm.insert_new_connection_PH(b)
        self.assertEqual(b.ch_index, 1)

    def test_ended_before_any_scan_saw_it(self):
        """ a short link that ends before any scan saw it in its port (e2e sims): not listed afterwards -
            end_connection forgets it, a cleaned up connection (_cleaned_up) as well """
        cm = manager()
        a, b = Conn('MD2AAA:MD1NOD'), Conn('MD3BBB:MD1NOD')
        cm.insert_new_connection_PH(a)
        cm.insert_new_connection_PH(b)
        cm.forget_pending(a)
        b._cleaned_up = True
        self.assertEqual(cm.get_all_connections(), {})
        self.assertEqual(cm._ch_pending, {})
        with mock.patch.object(cm_mod, 'LOG_BOOK'), mock.patch.object(ConnectionManager, '_ui', create=True):
            c = Conn('MD4CCC:MD1NOD')
            cm.insert_new_connection_PH(c)
            c.to_call_str, c.my_call_str, c.port_id = 'MD4CCC', 'MD1NOD', 0
            try:
                cm.end_connection(c)
            except Exception:       # noqa: BLE001 - the stand-in lacks later fields; the pending entry goes first
                pass
        self.assertNotIn(id(c), cm._ch_pending)

    def test_threads_never_share_a_channel(self):
        """ incoming links in their constructors (port threads) and links stored first (core) at once """
        cm = manager()
        conns = [Conn(f'MD{i % 9 + 1}X{i:02d}:MD1NOD') for i in range(40)]
        start = threading.Barrier(4)

        def work(part, stored_first):
            start.wait()
            for conn in part:
                if stored_first:
                    cm.port.connections[conn.uid] = conn
                cm.insert_new_connection_PH(conn, is_service=True)
                if not stored_first:
                    cm.port.connections[conn.uid] = conn

        threads = [threading.Thread(target=work, args=(conns[i::4], i % 2 == 0)) for i in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(10)
        self.assertEqual(len({c.ch_index for c in conns}), 40)

    def test_a_twin_left_is_a_warning(self):
        """ B1: a twin still found is repaired and logged as WARNING, not ERROR """
        cm = manager()
        a, b = Conn('MD2AAA:MD1NOD'), Conn('MD3BBB:MD1NOD')
        a.ch_index = b.ch_index = 5
        cm.port.connections.update({a.uid: a, b.uid: b})
        with self.assertLogs(cm_mod.logger, 'WARNING') as logs:
            self.assertEqual(cm.repair_channel_twins(), 1)
        self.assertEqual([r.levelname for r in logs.records], ['WARNING'])

    def test_manager_built_with_new_has_no_state(self):
        self.assertIsNone(ConnectionManager._ch_pending)
        cm = manager()
        self.assertEqual(cm._pending_seen([]), [])


if __name__ == '__main__':
    unittest.main()
