"""PRIO 90 mail footer, box CLI (KOORDINATION R64): the prompt hands the user's charset to submit_prepared, so the
footer of a mail typed in CP437 says cs=0 - the stored bytes stay as typed. Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order)
import unittest
from unittest import mock

from bbs import bbs_mail_footer as mf
from bbs.bbs_main import BBS
from test_bbs_b0_cli import _box

DEFAULTS = {'on': True, 'full_version': True, 'machine': True, 'bl': True, 'auto': True, 'extra': ''}


class TestCliCharset(unittest.TestCase):
    def send(self, encoding, text: bytes):
        c, _ = _box()
        c._encoding = (encoding, 'ignore')
        b = BBS.__new__(BBS)
        b._logTag = 'T: '
        b.new_msg = mock.Mock(return_value=42)
        b.add_cli_msg_to_fwd_by_id = mock.Mock(return_value=('42_MD1BBS', []))
        c._bbs.submit_prepared.side_effect = lambda m, **kw: BBS.submit_prepared(b, m, **kw)
        c._out_msg.update(dict(message_type='P', sender='MD2USR', receiver='MD4FAR', subject='S'))
        c._send_msg_state, c._input, c._raw_input = 1, b'', text + b'\r/EX\r'
        with mock.patch('bbs.bbs_footer_out.config', return_value=dict(DEFAULTS)):
            c._s8()
        return b.new_msg.call_args[0][0]['msg']

    def test_cp437_user(self):
        text = 'Grüße'.encode('cp437')
        body = self.send('CP437', text)
        self.assertTrue(body.startswith(text))
        self.assertEqual(mf.parse_footer(body.decode('latin-1'))['cs'], 0)

    def test_counter_utf8_user(self):
        body = self.send('UTF-8', 'Grüße'.encode('utf-8'))
        self.assertEqual(mf.parse_footer(body.decode('latin-1'))['cs'], 4)


if __name__ == '__main__':
    unittest.main()
