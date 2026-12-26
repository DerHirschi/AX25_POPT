"""R68 (DEV-Core find): connection_manager.accept_new_connection took the METHOD is_incoming_connection without ()
- always true, so an outgoing connection said '*** Connected fm <call>' in the logbook and the QSO window.
Outgoing -> 'Connected to', incoming -> 'Connected fm'; the AX.25 connection and the NET/ROM L4 session both
have the method. Calls made up (MD<n>xxx)."""
import cli  # noqa: F401  (import order)
import unittest
from types import SimpleNamespace

from core.connection_manager import ConnectionManager


class _Conn:
    """ as AX25Conn / NetRomL4Session: is_incoming_connection is a method """
    def __init__(self, incoming: bool):
        self._incoming = incoming
        self.ch_index, self.to_call_str, self.my_call_str = 4, 'MD2ABC', 'MD1NOD'
        self.via_calls, self.port_id, self.uid = [], 1, 'u1'
        self.sent = []

    def is_incoming_connection(self):
        return self._incoming

    def send_sys_Msg_to_gui(self, msg):
        self.sent.append(msg)


def _manager():
    cm = ConnectionManager.__new__(ConnectionManager)
    cm._popt_handler = SimpleNamespace(ui_events=None)
    cm._gui = lambda: None
    cm.update_conn_history = lambda conn, disco=False: None
    return cm


class TestDirectionText(unittest.TestCase):
    def test_outgoing_connected_to(self):
        conn = _Conn(False)
        _manager().accept_new_connection(conn)
        self.assertEqual(conn.sent, ['*** Connected to MD2ABC'])

    def test_incoming_connected_fm(self):
        conn = _Conn(True)
        _manager().accept_new_connection(conn)
        self.assertEqual(conn.sent, ['*** Connected fm MD2ABC'])

    def test_l4_session_has_the_method(self):
        from ax25.ax25_l3.ax25Connection import AX25Conn
        from ax25.ax25_netrom.l4_session import NetRomL4Session
        for cls in (AX25Conn, NetRomL4Session):
            with self.subTest(cls.__name__):
                self.assertTrue(callable(getattr(cls, 'is_incoming_connection')))
                self.assertNotIsInstance(cls.__dict__['is_incoming_connection'], property)

    def test_plain_flag_and_missing(self):
        for value, text in ((True, 'fm'), (False, 'to')):
            conn = _Conn(False)
            conn.is_incoming_connection = value            # stand-ins with a plain attribute
            _manager().accept_new_connection(conn)
            self.assertEqual(conn.sent, [f'*** Connected {text} MD2ABC'])
        conn = SimpleNamespace(ch_index=4, to_call_str='MD2ABC', via_calls=[], port_id=1, sent=[])
        conn.send_sys_Msg_to_gui = conn.sent.append
        _manager().accept_new_connection(conn)
        self.assertEqual(conn.sent, ['*** Connected to MD2ABC'])


if __name__ == '__main__':
    unittest.main()
