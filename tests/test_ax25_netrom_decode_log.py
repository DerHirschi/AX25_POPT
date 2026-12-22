""" AX25Frame._decode_netrom: an unexpected error in the NET/ROM decoder was built into a
NetRomDecodingERROR and dropped (neither raised nor logged). It must now be logged (WARNING,
throttled); the frame itself stays decodable (shown as binary). """
import types
import unittest
from unittest import mock

from ax25.ax25_l2 import ax25dec_enc
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_netrom.ax25NetRom import NetRomDecodingERROR
from cfg.log_helpers import Throttle
from log_assert import assert_no_logs


def _frame(flag):
    frame = AX25Frame.__new__(AX25Frame)
    frame.pid_byte = types.SimpleNamespace(hex=0xCF)
    frame.ctl_byte = types.SimpleNamespace(flag=flag)
    frame.from_call = types.SimpleNamespace(call_str='MD1ABC')
    frame.payload = b'\x01\x02\x03'
    return frame


class TestNetRomDecodeLog(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch('cfg.log_helpers._THROTTLE', Throttle())
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_unexpected_error_in_i_frame_is_logged(self):
        frame = _frame('I')
        with mock.patch.object(ax25dec_enc, 'NetRom_decode_I', side_effect=TypeError('boom')):
            with self.assertLogs('PoPT', level='WARNING') as cm:
                frame._decode_netrom()
        self.assertEqual(frame._netrom_cfg, {})
        self.assertTrue(any('NET/ROM decode (I) failed' in line and 'MD1ABC' in line for line in cm.output),
                        cm.output)

    def test_unexpected_error_in_ui_frame_is_logged(self):
        frame = _frame('UI')
        with mock.patch.object(ax25dec_enc, 'NetRom_decode_UI', side_effect=IndexError('short')):
            with self.assertLogs('PoPT', level='WARNING') as cm:
                frame._decode_netrom()
        self.assertEqual(frame._netrom_cfg, {})
        self.assertTrue(any('NET/ROM decode (UI) failed' in line for line in cm.output), cm.output)

    def test_decoding_error_stays_quiet(self):
        """ A frame that just is not valid NET/ROM is a normal case: DEBUG only. """
        for flag, name in (('I', 'NetRom_decode_I'), ('UI', 'NetRom_decode_UI')):
            frame = _frame(flag)
            with mock.patch.object(ax25dec_enc, name, side_effect=NetRomDecodingERROR(e_text='no netrom')):
                with assert_no_logs(self, 'PoPT', level='WARNING'):
                    frame._decode_netrom()
            self.assertEqual(frame._netrom_cfg, {})

    def test_other_pid_not_decoded(self):
        frame = _frame('I')
        frame.pid_byte.hex = 0xF0
        with mock.patch.object(ax25dec_enc, 'NetRom_decode_I', side_effect=AssertionError('must not run')):
            frame._decode_netrom()
        self.assertEqual(frame._netrom_cfg, {})


if __name__ == '__main__':
    unittest.main()
