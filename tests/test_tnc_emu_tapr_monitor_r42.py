"""Fehlerjagd R42 F2 (DEV-TNC): in TAPR mode the monitor showed the TF header ('fm X to Y via D* ctl UI^ pid F0')
with the info on its own line. APRS programs that drive a TNC-2 (Xastir with the startup files it installs,
YAAC, UI-View) recognise packets only as 'SRC>DST,PATH:info' and decoded nothing. Now TNC-2 format, HEADERLN
(HEA) like a TNC-2, default OFF. Counter checks: frames without info, unknown header form, MSTAMP, DISPLAY.
"""
import unittest

from ax25.ax25_ports.tnc_emu.monitor import tf_header, frame_info, frame_calls, frame_kind
from ax25.ax25_ports.tnc_emu.session import TncSession
from ax25.ax25_ports.tnc_emu.tapr import tnc2_monitor
from tests.tnc_emu_fake import FakeAdapter, FIXED_TS

UI = dict(from_call_str='MD5MON', to_call_str='APX999', via_calls_str_c_bit=[('WIDE1-1', True), ('WIDE2-1', False)],
          ctl_flag='UI', pid_hex='0xf0', payload=b'!5230.00N/01330.00E-test\r')
SABM = dict(from_call_str='MD5MON', to_call_str='MD6DST', via_calls_str_c_bit=[], ctl_flag='SABM', payload=b'')


class TestFormat(unittest.TestCase):
    def test_ui_one_line(self):
        self.assertEqual(tnc2_monitor(tf_header(UI), frame_info(UI)),
                         b'MD5MON>APX999,WIDE1-1*,WIDE2-1:!5230.00N/01330.00E-test\r\n')

    def test_headerln_and_stamp(self):
        self.assertEqual(tnc2_monitor(tf_header(UI), frame_info(UI), ' - 22.12.26 23:10:00', headerln=True),
                         b'MD5MON>APX999,WIDE1-1*,WIDE2-1 - 22.12.26 23:10:00:\r\n!5230.00N/01330.00E-test\r\n')

    def test_frame_without_info(self):
        out = tnc2_monitor(tf_header(SABM), frame_info(SABM))
        self.assertTrue(out.startswith(b'MD5MON>MD6DST <SABM'), out)
        self.assertTrue(out.endswith(b'>\r\n'), out)

    def test_other_header_as_is(self):
        self.assertEqual(tnc2_monitor('something else', b'x'), b'something else\r\nx\r\n')


class TestSession(unittest.TestCase):
    def setUp(self):
        self.s = TncSession(FakeAdapter(), {'channels': 4, 'start_mode': 'tapr', 'mycalls': ['MD1ABC']},
                            clock=lambda: FIXED_TS)
        self.s.client_connected(True)
        self.s.take_output()

    def line(self, text):
        self.s.feed(text.encode() + b'\r')
        return self.s.take_output()

    def monitor(self, conf):
        self.s.on_monitor(frame_kind(conf), frame_calls(conf), tf_header(conf), frame_info(conf))
        return self.s.take_output()

    def test_xastir_like_start(self):
        """ the lines Xastir's TNC-2 startup file sends that touch the monitor, then one APRS packet """
        for text in ('ECHO off', 'MON 1', 'MSTamp off', 'HEA off'):
            self.assertNotIn(b'?EH', self.line(text), text)
        out = self.monitor(UI)
        self.assertIn(b'\r\nMD5MON>APX999,WIDE1-1*,WIDE2-1:!5230.00N/01330.00E-test\r\n', b'\r\n' + out)
        self.assertNotIn(b'fm MD5MON', out)

    def test_headerln_command(self):
        self.assertIn(b'HEADERLN OFF', self.line('DISPLAY'))
        self.assertIn(b'was OFF', self.line('HEADERLN ON'))
        self.assertIn(b'MD5MON>APX999,WIDE1-1*,WIDE2-1:\r\n!5230', self.monitor(UI))
        self.assertIn(b'HEADERLN ON', self.line('DISPLAY'))


if __name__ == '__main__':
    unittest.main()
