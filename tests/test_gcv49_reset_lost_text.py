"""
GCV-49 (TESTWACHE>KOORDINATION-474): our link reset (SABM after FRMR / N(R) error) of an ESTABLISHED link gets
no answer up to N2: PoPT wrote '*** Failed to connect to ...', the text the handbook names for the connect way
only. Now '*** Link to X lost (link reset not answered) > Port n', like the other lost link (handle_link_lost),
then the DISC as before. Counter-check: a connect that is not answered keeps its text.
"""
import cli  # noqa: F401  (import order)
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l3.ax25Connection import AX25Conn


def _conn(own_reset):
    out = []
    conn = SimpleNamespace(to_call_str='MD4XXX', own_port=SimpleNamespace(port_id=1), uid='MD1AAA:MD4XXX', n2=5,
                           _userDB=SimpleNamespace(get_entry=lambda *a, **k: None),
                           send_to_link=lambda b: out.append(('link', b)),
                           send_sys_Msg_to_gui=lambda t: out.append(('gui', t)), send_DISC_ctlBuf=mock.Mock())
    if own_reset:
        conn._own_link_reset = True
    return conn, out


class TestText(unittest.TestCase):

    def test_reset_not_answered_is_link_lost(self):
        conn, out = _conn(True)
        AX25Conn.handle_N2_fail(conn)
        text = '\n*** Link to MD4XXX lost (link reset not answered) > Port 1\n'
        self.assertEqual(out, [('link', text.encode()), ('gui', text)])
        self.assertNotIn('Failed to connect', repr(out))
        conn.send_DISC_ctlBuf.assert_called_once_with()
        self.assertEqual(conn.l2_end_reason, 'failed')

    def test_connect_not_answered_as_before(self):
        conn, out = _conn(False)
        AX25Conn.handle_N2_fail(conn)
        self.assertEqual(out[0], ('link', b'\n*** Failed to connect to MD4XXX > Port 1\n'))
        conn.send_DISC_ctlBuf.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
