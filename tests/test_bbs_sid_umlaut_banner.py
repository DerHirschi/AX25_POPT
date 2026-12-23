"""R42 BBS hunt: umlauts in the partner's greeting before its SID.

_find_sw_identifier cut the RX buffer by the length of the lines decoded with ASCII/'ignore': every byte > 127
of the greeting (UTF-8 'ü' = 2 bytes, cp437/latin-1 = 1) was missing from the count, so the cut fell short and
a piece of the SID line stayed in the buffer in front of the prompt. Invented calls only.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from bbs.bbs_fwd_connection import BBSConnection
from tests.test_bbs_fwd_pw_flow import FlowEnv, FakeUserDB, ax25, bbs_obj
from types import SimpleNamespace

SID = b'[FBB-7.0.11-AB1FHMRX$]'


class UmlautBanner(FlowEnv):
    def fwd(self):
        user_db = FakeUserDB({'MD1BBS': SimpleNamespace(bbs_pw='', bbs_pw_type='OFF')})
        cfg = {'dest_call': 'MD1BBS', 'port_id': 0, 'sf_pw_type': 'OFF'}
        return BBSConnection(bbs_obj(cfg, user_db), ax25('MD1BBS'), tx=True)

    def check(self, greeting: bytes):
        fwd = self.fwd()
        fwd._rx_buff = greeting + b'\r' + SID + b'\rMD1BBS>\r'
        self.assertTrue(fwd._find_sw_identifier())
        self.assertEqual(bytes(fwd._rx_buff), b'MD1BBS>\r')

    def test_ascii(self):
        self.check(b'Welcome at MD1BBS')

    def test_utf8(self):
        self.check('Grüße aus Köln, schöne Feiertage'.encode('utf-8'))

    def test_cp437(self):
        self.check('Grüße aus Köln'.encode('cp437'))

    def test_latin1_crlf(self):
        self.check('Grüße\r\naus Köln'.encode('latin-1'))


if __name__ == '__main__':
    unittest.main()
