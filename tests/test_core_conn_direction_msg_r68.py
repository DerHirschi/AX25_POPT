"""R68 (DEV-Core find, then its own regression): the direction text of connection_manager.accept_new_connection.

- First: it took the METHOD is_incoming_connection without () - always true, every connect said 'Connected fm'.
- b0f38c3f6 called the method: but AX25Conn.is_incoming_connection() is l3_state_id == 1 (a link being set up),
  False on every established link - an incoming connection then said 'Connected to' (test_ax25_node_e2e_sim
  test_logbook_caller_on_its_service_channel). The direction is the PROPERTY is_incoming_conn (AX25Conn,
  NetRomL4Session). The same trap was in core/ui_port/queries (field 'incoming' of channels / channel).
Outgoing -> 'Connected to', incoming -> 'Connected fm'. Calls made up (MD<n>xxx)."""
import cli  # noqa: F401  (import order)
import unittest
from types import SimpleNamespace

from ax25.ax25_l3.ax25Connection import AX25Conn
from core.connection_manager import ConnectionManager, conn_incoming
from core.ui_port import queries


def ax25_conn(incoming: bool, l3_state_id: int = 5):
    """ a real AX25Conn object (no __init__), established: the method and the property disagree """
    conn = AX25Conn.__new__(AX25Conn)
    conn._incoming_conn = incoming
    conn._l3_state_exec = SimpleNamespace(stat_index=l3_state_id)
    conn.ch_index, conn.to_call_str, conn.my_call_str = 4, 'MD2ABC', 'MD1NOD'
    conn.via_calls, conn.port_id, conn.uid = [], 1, 'u1'
    conn.sent = []
    conn.send_sys_Msg_to_gui = conn.sent.append
    return conn


def _manager():
    cm = ConnectionManager.__new__(ConnectionManager)
    cm._popt_handler = SimpleNamespace(ui_events=None)
    cm._gui = lambda: None
    cm.update_conn_history = lambda conn, disco=False: None
    return cm


class TestDirection(unittest.TestCase):
    def test_the_trap(self):
        """ why the property: on an established link the method says 'not incoming' for an incoming one """
        conn = ax25_conn(True)
        self.assertIs(conn.is_incoming_connection(), False)
        self.assertIs(conn.is_incoming_conn, True)

    def test_outgoing_connected_to(self):
        conn = ax25_conn(False)
        _manager().accept_new_connection(conn)
        self.assertEqual(conn.sent, ['*** Connected to MD2ABC'])

    def test_incoming_connected_fm(self):
        for state in (5, 1):
            with self.subTest(l3_state_id=state):
                conn = ax25_conn(True, state)
                _manager().accept_new_connection(conn)
                self.assertEqual(conn.sent, ['*** Connected fm MD2ABC'])

    def test_l4_session_property(self):
        from ax25.ax25_netrom.l4_session import NetRomL4Session
        self.assertIsInstance(NetRomL4Session.__dict__['is_incoming_conn'], property)
        self.assertIsInstance(AX25Conn.__dict__['is_incoming_conn'], property)
        for value in (True, False):
            session = NetRomL4Session.__new__(NetRomL4Session)
            session._incoming_conn = value
            self.assertIs(conn_incoming(session), value)

    def test_stand_ins(self):
        """ test stand-ins without the property: a method or a plain bool; nothing known -> 'Connected to' """
        for value, text in ((True, 'fm'), (False, 'to'), (lambda: True, 'fm'), (lambda: False, 'to')):
            conn = SimpleNamespace(ch_index=4, to_call_str='MD2ABC', via_calls=[], port_id=1, sent=[],
                                   is_incoming_connection=value)
            conn.send_sys_Msg_to_gui = conn.sent.append
            _manager().accept_new_connection(conn)
            self.assertEqual(conn.sent, [f'*** Connected {text} MD2ABC'])
        self.assertIsNone(conn_incoming(SimpleNamespace()))
        self.assertIsNone(conn_incoming(SimpleNamespace(is_incoming_conn='yes')))


class TestQueries(unittest.TestCase):
    def test_incoming_field(self):
        self.assertIs(queries._incoming(ax25_conn(True)), True)
        self.assertIs(queries._incoming(ax25_conn(False)), False)
        self.assertIsNone(queries._incoming(SimpleNamespace()))
        self.assertIs(queries._incoming(SimpleNamespace(is_incoming_connection=lambda: True)), True)

    def test_channel_query(self):
        conn = ax25_conn(True)
        conn.parm_PacLen, conn.parm_MaxFrame = 128, 3
        core = SimpleNamespace(get_all_connections=lambda: {4: conn})
        self.assertIs(queries._channel(core, 4)['incoming'], True)
        self.assertIs(queries._channels(core)[4]['incoming'], True)


if __name__ == '__main__':
    unittest.main()
