import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from cfg.log_helpers import fmt_logbook
from tests.log_capture import LogCapture


class _Handler:
    connection_manager = None

    @staticmethod
    def get_gui():
        return None


class _Conn:
    """ Minimal connection: send_sys_Msg_to_gui is the real AX25Conn method """
    def __init__(self):
        self.to_call_str = 'DB0XYZ'
        self.my_call_str = 'MD1ABC'
        self.ch_index = 3
        self.port_id = 1
        self.uid = 'DB0XYZ:MD1ABC'
        self.via_calls = []
        self.is_incoming_connection = True
        self.LINK_Connection = None
        self.noty_bell = False
        self.gui_msgs = []

    def _send_gui_QSO_sysMsg(self, data):
        self.gui_msgs.append(data)


def _real_sys_msg():
    from ax25.ax25_l3.ax25Connection import AX25Conn
    return AX25Conn.send_sys_Msg_to_gui


class TestFmtLogbook(unittest.TestCase):
    def test_one_line(self):
        self.assertEqual(fmt_logbook(3, 'MD1ABC', '\r*** Link Setup to DB0XYZ > Port 1\r', 'U', 1),
                         'CH 3 - MD1ABC: *** Link Setup to DB0XYZ > Port 1 - U - Port: 1')
        self.assertEqual(fmt_logbook(0, 'MD1ABC', 'x'), 'CH 0 - MD1ABC: x')


class TestLogbookOncePerEvent(unittest.TestCase):
    def setUp(self):
        from core.connection_manager import ConnectionManager

        class _CM(ConnectionManager):
            def update_conn_history(self, conn, disco, inter_connect=False):
                pass
        with LogCapture('PoPT'):
            self.cm = _CM(_Handler())
        _Conn.send_sys_Msg_to_gui = _real_sys_msg()
        self.conn = _Conn()

    def test_connect_one_line(self):
        with LogCapture('Logbook') as cap:
            self.cm.accept_new_connection(self.conn)
        self.assertEqual(cap.messages(), ['CH 3 - MD1ABC: *** Connected fm DB0XYZ - DB0XYZ:MD1ABC - Port: 1'])
        self.assertEqual(self.conn.gui_msgs, ['*** Connected fm DB0XYZ'])

    def test_disconnect_one_line(self):
        with LogCapture('Logbook') as cap:
            self.cm.end_connection(self.conn)
        self.assertEqual(cap.messages(), ['CH 3 - MD1ABC: *** Disconnected fm DB0XYZ - DB0XYZ:MD1ABC - Port: 1'])

    def test_sys_msg_one_line(self):
        with LogCapture('Logbook') as cap:
            self.conn.send_sys_Msg_to_gui('*** Busy from DB0XYZ')
        self.assertEqual(len(cap.messages()), 1)


if __name__ == '__main__':
    unittest.main()
