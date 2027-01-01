"""
Live (v.100, KOORDINATION, user bug): 'C <ALIAS>' at the node over NET/ROM L4 (AXIP) - the user got
'Interlink setup', then the whole greeting of the other station, and only then '*** Connected to ALIAS:CALL'.

The routing worker handed the peer's bytes to the user's buffer at once (l4_deliver -> rx_to_link), while the
'connected' event that writes the line waited in the core queue: the user's link cron could send the greeting
first. Now a session started by 'C <node>' holds what comes before on_netrom_connected and hands it on behind
the line. The peer sends its text right after CONNECT ACK (same tick): the line comes first.
"""
import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
import threading
import unittest
from types import SimpleNamespace

from ax25.ax25_netrom.l4_session import NetRomL4Session
from classes.CLbuffers import ByteArrayBuffer
from tests import test_routing_sim as S

GREETING = b'MD5BBB Testknoten\rInfo: nur Test\r=>'


class User:
    """ the user's AX25Conn as far as it matters: its tx buffer (what goes to the user) and the link cron """

    def __init__(self):
        self.tx_buf_rawData = ByteArrayBuffer()
        self.LINK_Connection = None
        self.out = bytearray()
        self.states = []

    def request_cli_state(self, state, text='', prompt=False, unlink=False):
        self.states.append(state)

    def link_crone(self):
        """ as AX25Conn._link_crone: the partner's LINK_rx_buff into this tx buffer, then 'sent' """
        self.tx_buf_rawData.buffer_write(self.LINK_Connection.LINK_rx_buff.buffer_flush())
        self.out += self.tx_buf_rawData.buffer_flush()


def session(engine, user, uplink=True):
    s = NetRomL4Session.__new__(NetRomL4Session)
    s._popt_handler = SimpleNamespace(connection_manager=SimpleNamespace(del_link=lambda uid: None),
                                      get_routing_engine=lambda: engine)
    s.uid, s.is_link, s.LINK_Connection = 'NR-1', True, user
    s._disconnected, s.end_pending, s.circuit = False, False, None
    s.bbs_connection, s.ft_obj = None, None
    s.cli_uplink, s.dest_alias, s.to_call_str, s.net_label = uplink, 'BBB', 'MD5BBB', 'NET/ROM'
    s.LINK_rx_buff = ByteArrayBuffer()
    s.connected_said = False
    s._pre_connect_rx = bytearray()
    s._pre_connect_lock = threading.Lock()
    s.gui = []
    s.send_sys_Msg_to_gui = lambda text: s.gui.append(text)
    s.receive_netrom_data = lambda data, link_done=False: None     # counters, GUI: not the point here
    user.LINK_Connection = s
    return s


class TestConnectedFirst(unittest.TestCase):
    def setUp(self):
        S.WIRE.clear()
        S.ENGINES.clear()
        self.eng = S.make_engine('AAA', 'NODEA', [])
        self.user = User()

    def connect_ack_and_text_in_one_tick(self, s):
        cir = SimpleNamespace(session=s, attach_pending=False)
        self.eng._post_session(s, 'connected')          # worker: CONNECT ACK
        self.eng.l4_deliver(cir, GREETING)                # worker: the first INFO, same tick
        self.user.link_crone()                            # the user's port loop runs before the core round
        self.eng.dispatch_sessions()                      # core thread: '*** Connected to'
        self.user.link_crone()

    def test_line_before_the_first_byte(self):
        s = session(self.eng, self.user)
        self.connect_ack_and_text_in_one_tick(s)
        out = bytes(self.user.out)
        self.assertTrue(out.startswith(b'\r*** Connected to BBB:MD5BBB\r'), out)
        self.assertEqual(out, b'\r*** Connected to BBB:MD5BBB\r' + GREETING)     # nothing lost, nothing twice
        self.assertEqual(self.user.states, [5])

    def test_after_the_line_straight_through(self):
        s = session(self.eng, self.user)
        self.connect_ack_and_text_in_one_tick(s)
        self.assertTrue(s.rx_to_link(b'more'))
        self.assertEqual(bytes(s.LINK_rx_buff.buffer_flush()), b'more')
        self.assertEqual(s._pre_connect_rx, bytearray())

    def test_other_links_unchanged(self):
        """ a bridge / downlink (no 'C <node>' uplink) says no line: its bytes go on at once as before """
        s = session(self.eng, self.user, uplink=False)
        self.assertTrue(s.rx_to_link(b'abc'))
        self.assertEqual(bytes(s.LINK_rx_buff.buffer_flush()), b'abc')

    def test_session_without_init_fields_as_before(self):
        s = session(self.eng, self.user)
        del s.connected_said, s._pre_connect_rx, s._pre_connect_lock
        self.assertTrue(s.rx_to_link(b'abc'))
        self.assertEqual(bytes(s.LINK_rx_buff.buffer_flush()), b'abc')
        NetRomL4Session.on_netrom_connected(s)
        self.assertTrue(s.connected_said)

    def test_real_init_has_the_fields(self):
        import inspect
        src = inspect.getsource(NetRomL4Session.__init__)
        for name in ('connected_said = False', '_pre_connect_rx = bytearray()', '_pre_connect_lock'):
            self.assertIn(name, src)


if __name__ == '__main__':
    unittest.main()
