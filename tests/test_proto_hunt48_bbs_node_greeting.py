"""Bug hunt R48 (DEV-Testwache, H48-BBS-2): forward over the own node. The node CLI greets the box with its station
ident '{PoPTNode-<ver>-<flags>}' (cliMain._s0), C text and prompt. The uplink keeps all of it in rx_buf_rawData: unlike
AX25Conn (the buffer starts again at the taken '*** connected to', COMP B5) LocalLinkSession._onward_rx never resets
it. AutoConnTask._PMS_fwd_init hands rx_buf_rawData to the BBS forward, whose SID search (_find_sw_identifier) takes
the FIRST ident line: the node's {PoPTNode..} -> 'Gegenstation ist keine BBS' -> forward ended, every time.
Invented calls (MD<n>xxx)."""
import cli  # noqa: F401  (import order)
import unittest
from unittest import mock

from bbs.bbs_fwd_connection import BBSConnection
from tests import test_bbs_fwd_via_node as vn

NODE_GREETING = b'{PoPTNode-2.0.1-4}\rWelcome to the node\rPOPTNO:MD1NOD> '
PARTNER_SID = b'[FBB-7.0.10-AB1FHMRX$]\rMD6BOX BBS>\r'


class TestNodeGreetingNotTheSid(vn.Base):
    def setUp(self):
        vn.Base.setUp(self)
        self.uplink, _ = self.connect_out()
        self.run_core()
        self.answer(self.uplink, NODE_GREETING)        # the real node CLI's start text (_s0)

    def onward(self):
        self.uplink.send_data(b'C MD6BOX\r')
        self.run_core()
        self.link_partner(self.uplink)
        self.answer(self.uplink, b'\r*** Connected to MD6BOX\r')     # as AX25Conn sends it
        self.answer(self.uplink, PARTNER_SID)
        self.assertEqual(self.uplink.to_call_str, vn.PARTNER)

    def test_raw_buffer_starts_at_the_onward_connect(self):
        self.onward()
        self.assertNotIn(b'{PoPTNode', bytes(self.uplink.rx_buf_rawData))

    def test_forward_takes_the_partners_sid(self):
        self.onward()
        b = object.__new__(BBSConnection)
        b._rx_buff = bytes(self.uplink.rx_buf_rawData)        # what _PMS_fwd_init hands over
        b._userDB = mock.Mock()
        b._dest_bbs_call = 'MD6BOX'
        b._logTag = 'T: '
        b._sid_rest = ''
        b._state = 20
        b.e = False
        b._fwd_pw_ok = lambda: True
        self.assertTrue(b._find_sw_identifier())
        self.assertEqual(b._dest_stat_id.typ, 'BBS')
        self.assertFalse(b.e)


if __name__ == '__main__':
    unittest.main()
