"""
Golden tests of the AX.25 codec: frames built by hand from AX.25 2.2 (section 3/4: address
field, control field, PID), independent of the codec itself.

TestCallsignCharacterization pins today's behaviour of the receive path, including known
deviations from the norm (finding ids R1-R9 of DEV-AX25/berichte/BERICHT_AX25_ANALYSE.md).
A planned fix changes exactly the test of its finding, with a reason, nothing else.
"""
import logging
import unittest

import cli  # noqa: import order (circular imports in PoPT)
from ax25.ax25Error import AX25DecodingERROR, AX25EncodingERROR
from ax25.ax25_l2.ax25dec_enc import AX25Frame, Call, CByte
from fnc.ax25_fnc import call_tuple_fm_call_str


def addr(call: str, ssid=0, c=False, last=False, rr=0b11, raw_chars=None) -> bytes:
    """ One address field (AX.25 2.2, 3.12): six shifted ASCII chars, then the SSID octet CRRSSIDx """
    chars = raw_chars if raw_chars is not None else bytes(ord(ch) << 1 for ch in call.ljust(6))
    return bytes(chars) + bytes([(0x80 if c else 0) | (rr << 5) | (ssid << 1) | (1 if last else 0)])


def decode(raw: bytes) -> dict:
    frame = AX25Frame()
    frame.decode_ax25frame(raw)
    return frame.get_frame_conf()


def decode_err(raw: bytes) -> str:
    try:
        AX25Frame().decode_ax25frame(raw)
    except AX25DecodingERROR as e:
        return e.reason
    return ''


def setUpModule():
    logging.disable(logging.WARNING)      # bad frames log one WARNING each; not part of these tests


def tearDownModule():
    logging.disable(logging.NOTSET)


DEST = addr('MD1ABC', 0, c=True)
SRC_LAST = addr('MD2XYZ', 5, c=False, last=True)


class TestDecodeNorm(unittest.TestCase):
    def test_sabm_command_poll(self):
        conf = decode(DEST + SRC_LAST + b'\x3f')
        self.assertEqual((conf['ctl_flag'], conf['ctl_type'], conf['ctl_pf'], conf['ctl_cmd']),
                         ('SABM', 'U', True, True))
        self.assertEqual(conf['from_call_str'], 'MD2XYZ-5')
        self.assertEqual(conf['to_call_str'], 'MD1ABC')
        self.assertEqual(conf['uid'], 'MD2XYZ-5:MD1ABC')
        self.assertEqual(conf['via_calls_str'], [])
        self.assertTrue(conf['is_digipeated'])
        self.assertEqual(conf['payload'], b'')

    def test_sabm_without_poll(self):
        conf = decode(DEST + SRC_LAST + b'\x2f')
        self.assertEqual((conf['ctl_flag'], conf['ctl_pf'], conf['ctl_mon_str']), ('SABM', False, 'SABM-'))

    def test_i_frame(self):
        ctl = (3 << 5) | (5 << 1)                       # N(R)=3, P=0, N(S)=5
        conf = decode(DEST + SRC_LAST + bytes([ctl, 0xF0]) + b'hallo')
        self.assertEqual((conf['ctl_flag'], conf['ctl_nr'], conf['ctl_ns'], conf['ctl_pf']), ('I', 3, 5, False))
        self.assertEqual(conf['ctl_mon_str'], 'I35-')
        self.assertEqual((conf['pid_hex'], conf['pid_flag']), ('0xf0', 'Text (NO L3)'))
        self.assertEqual((conf['payload'], conf['payload_len']), (b'hallo', 5))

    def test_supervisory_response_final(self):
        resp_dest = addr('MD1ABC', 0, c=False)
        resp_src = addr('MD2XYZ', 5, c=True, last=True)
        for ss, flag, mon in ((0, 'RR', 'RR5+'), (1, 'RNR', 'RNR+'), (2, 'REJ', 'REJ5+'), (3, 'SREJ', 'SREJ5+')):
            ctl = (5 << 5) | 0x10 | (ss << 2) | 0x01
            conf = decode(resp_dest + resp_src + bytes([ctl]))
            self.assertEqual((conf['ctl_flag'], conf['ctl_type'], conf['ctl_nr']), (flag, 'S', 5))
            self.assertEqual((conf['ctl_pf'], conf['ctl_cmd'], conf['ctl_mon_str']), (True, False, mon))

    def test_unnumbered_frames(self):
        cases = {0x53: 'DISC', 0x43: 'DISC', 0x1f: 'DM', 0x0f: 'DM', 0x73: 'UA', 0x63: 'UA',
                 0x6f: 'SABME', 0x7f: 'SABME', 0xaf: 'XID', 0xbf: 'XID', 0xe3: 'TEST', 0xf3: 'TEST'}
        for ctl, flag in cases.items():
            conf = decode(DEST + SRC_LAST + bytes([ctl]))
            self.assertEqual(conf['ctl_flag'], flag, hex(ctl))
            self.assertEqual(conf['ctl_pf'], bool(ctl & 0x10), hex(ctl))

    def test_unknown_u_frame_is_rejected(self):
        self.assertIn('unknown U frame control byte', decode_err(DEST + SRC_LAST + b'\x0b'))

    def test_ui_with_two_digis(self):
        raw = (addr('MD0BCN', 0, c=True) + addr('MD3QQQ', 1)
               + addr('MD4DIG', 2, c=True) + addr('MD5DIG', 0, c=False, last=True) + b'\x03\xf0x')
        conf = decode(raw)
        self.assertEqual(conf['via_calls_str_c_bit'], [('MD4DIG-2', True), ('MD5DIG', False)])
        self.assertFalse(conf['is_digipeated'])
        self.assertEqual(conf['uid'], 'MD3QQQ-1:MD0BCN:MD4DIG-2:MD5DIG')
        self.assertEqual((conf['ctl_flag'], conf['ctl_pf'], conf['payload']), ('UI', False, b'x'))

    def test_frmr_info_field(self):
        conf = decode(addr('MD1ABC') + addr('MD2XYZ', 5, c=True, last=True) + b'\x97' + bytes([0x00, 0x00, 0x01]))
        self.assertEqual(conf['ctl_flag'], 'FRMR')

    def test_version_1_address_bits(self):
        """ Both C bits equal (AX.25 v1 / v2 'previous version'): cmd keeps the control preset """
        both0 = addr('MD1ABC') + addr('MD2XYZ', 5, last=True)
        self.assertTrue(decode(both0 + b'\x3f')['ctl_cmd'])      # SABM preset: command
        self.assertFalse(decode(both0 + b'\x73')['ctl_cmd'])     # UA preset: response
        self.assertFalse(decode(both0 + b'\x01')['ctl_cmd'])     # RR: default False

    def test_length_errors(self):
        self.assertEqual(decode_err(b''), 'no data')
        self.assertEqual(decode_err((DEST + SRC_LAST)[:14]), 'too short')
        self.assertTrue(decode_err(DEST + addr('MD2XYZ', 5) + addr('MD4DIG', 0)[:3]
                                   + b'\x00' * 2).startswith(('via call truncated', 'control field')))
        self.assertEqual(decode_err(DEST + SRC_LAST + b'\x00\xf0'), '')    # I frame, empty info

    def test_pid_missing(self):
        self.assertEqual(decode_err(DEST + SRC_LAST + b'\x03'), 'PID missing')

    def test_more_than_eight_digis_accepted(self):
        """ Characterization: the decoder has no limit on via calls (AX.25 2.2: at most 2/8) """
        vias = b''.join(addr(f'MD{i}DIG', 0) for i in range(9)) + addr('MD9END', 0, last=True)
        conf = decode(DEST + addr('MD2XYZ', 5) + vias + b'\x03\xf0')
        self.assertEqual(len(conf['via_calls_str']), 10)


class TestEncodeNorm(unittest.TestCase):
    def _frame(self, vias=()):
        return AX25Frame(dict(from_call_str='MD2XYZ-5', to_call_str='MD1ABC', via_calls=list(vias)))

    def test_sabm(self):
        frame = self._frame()
        frame.ctl_byte.SABMcByte()
        frame.encode_ax25frame()
        self.assertEqual(bytes(frame.data_bytes), DEST + SRC_LAST + b'\x3f')
        self.assertEqual(frame.addr_uid, 'MD1ABC:MD2XYZ-5')     # TX uid is reversed

    def test_i_frame(self):
        frame = self._frame()
        frame.ctl_byte.nr, frame.ctl_byte.ns = 3, 5
        frame.ctl_byte.IcByte()
        frame.pid_byte.text()
        frame.payload = bytearray(b'hallo')
        frame.encode_ax25frame()
        self.assertEqual(bytes(frame.data_bytes), DEST + SRC_LAST + bytes([0x6a, 0xf0]) + b'hallo')

    def test_response(self):
        frame = self._frame()
        frame.ctl_byte.UAcByte()
        frame.encode_ax25frame()
        self.assertEqual(bytes(frame.data_bytes),
                         addr('MD1ABC') + addr('MD2XYZ', 5, c=True, last=True) + b'\x73')

    def test_vias_h_bits_cleared(self):
        frame = self._frame(['MD4DIG-2*', 'MD5DIG'])
        frame.ctl_byte.UIcByte()
        frame.pid_byte.text()
        frame.payload = bytearray(b'x')
        frame.encode_ax25frame()
        expected = (addr('MD1ABC') + addr('MD2XYZ', 5, c=True) + addr('MD4DIG', 2)
                    + addr('MD5DIG', last=True) + b'\x13\xf0x')
        self.assertEqual(bytes(frame.data_bytes), expected)

    def test_digi_sets_h_bits_up_to_own_call(self):
        raw = (addr('MD1ABC', c=True) + addr('MD2XYZ', 5) + addr('MD4DIG', 2, c=True)
               + addr('MD5DIG') + addr('MD6DIG', last=True) + b'\x03\xf0x')
        frame = AX25Frame()
        frame.decode_ax25frame(raw)
        self.assertTrue(frame.digi_check_and_encode('MD5DIG', h_bit_enc=True))
        self.assertEqual([c.c_bit for c in frame.via_calls], [True, True, False])
        self.assertFalse(AX25Frame().digi_check_and_encode('MD5DIG'))

    def test_roundtrip_all_ssids(self):
        for ssid in range(16):
            frame = AX25Frame(dict(from_call_str=f'MD2XYZ-{ssid}', to_call_str='MD1ABC'))
            frame.ctl_byte.SABMcByte()
            frame.encode_ax25frame()
            self.assertEqual(decode(bytes(frame.data_bytes))['from_call_ssid'], ssid)


class TestCallsignCharacterization(unittest.TestCase):
    """ Today's behaviour, deviations from AX.25 2.2 included. """

    def test_r1_validate_checks_length_and_ssid(self):
        """ R1 fixed in R67 (CORE-114): 1-6 characters when sending (0-6 received), SSID 0-15 """
        call = Call()
        call.call, call.ssid = 'ABCDEFGHIJ', 99
        self.assertFalse(call.validate())
        call.call, call.ssid = 'MD1ABC', 16
        self.assertFalse(call.validate())
        call.call, call.ssid = '', 0
        self.assertTrue(call.validate())                         # received: empty stays (R2)
        self.assertFalse(call.validate(sending=True))

    def test_r2_empty_call_is_accepted(self):
        conf = decode(DEST + addr('', 0, last=True) + b'\x3f')
        self.assertEqual(conf['from_call_str'], '')              # R2: norm says invalid
        self.assertEqual(conf['uid'], ':MD1ABC')

    def test_r3_inner_space_is_removed(self):
        conf = decode(DEST + addr('MD2 B', 0, last=True) + b'\x3f')
        self.assertEqual(conf['from_call_str'], 'MD2B')          # R3

    def test_r4_lower_case_is_upper_cased(self):
        conf = decode(DEST + addr('md2abc', 0, last=True) + b'\x3f')
        self.assertEqual(conf['from_call_str'], 'MD2ABC')        # R4

    def test_r5_special_characters_are_rejected(self):
        """ Protection that DEV-Security relies on: must stay """
        for bad in ("MD2'B", 'MD2;B', 'MD2"B', 'MD2-B', 'MD2\\B', 'MD2\x00B'):
            self.assertEqual(decode_err(DEST + addr(bad, 0, last=True) + b'\x3f'), 'invalid from call', bad)
            self.assertEqual(decode_err(addr(bad, 0, c=True) + SRC_LAST + b'\x3f'), 'invalid to call', bad)
            self.assertEqual(decode_err(DEST + addr('MD2XYZ', 5) + addr(bad, 0, last=True) + b'\x3f'),
                             'invalid via call', bad)

    def test_r5_validate_char_rule(self):
        for text, ok in (('MD2ABC', True), ('', True), ('MD2AB\'', False), ('md2abc', False), ('MD2AB ', False)):
            call = Call()
            call.call = text
            self.assertEqual(call.validate(), ok, text)

    def test_r6_encoder_refuses_a_seven_character_call(self):
        """ R6 fixed in R67 (CORE-114): before, the address was shifted (17 byte frame) """
        frame = AX25Frame(dict(from_call_str='MD2XYZ', to_call_str='MD1ABCD'))
        frame.ctl_byte.SABMcByte()
        with self.assertRaises(AX25EncodingERROR):
            frame.encode_ax25frame()

    def test_r6_encoder_refuses_ssid_above_15(self):
        """ R6 fixed in R67: before, bit 4 of SSID 20 was lost (and 99 set the C/H bit) """
        frame = AX25Frame(dict(from_call_str='MD2XYZ-20', to_call_str='MD1ABC'))
        frame.ctl_byte.SABMcByte()
        with self.assertRaises(AX25EncodingERROR):
            frame.encode_ax25frame()

    def test_r7_hyphen_without_number_stays_in_call(self):
        self.assertEqual(call_tuple_fm_call_str('MD1AA-X'), ('MD1AA-X', 0))     # R7
        self.assertEqual(call_tuple_fm_call_str('md1aa-7'), ('MD1AA', 7))

    def test_r9_extension_bit_in_call_octets_ignored(self):
        chars = bytearray(ord(ch) << 1 for ch in 'MD2ABC')
        chars[2] |= 1
        conf = decode(DEST + addr('', 0, last=True, raw_chars=chars) + b'\x3f')
        self.assertEqual(conf['from_call_str'], 'MD2ABC')        # R9

    def test_ssid_reserved_bits_ignored(self):
        for rr in range(4):
            self.assertEqual(decode(DEST + addr('MD2XYZ', 5, last=True, rr=rr) + b'\x3f')['from_call_ssid'], 5)

    def test_control_validate(self):
        self.assertFalse(CByte().validate_c())                   # never decoded: hex 0xff


if __name__ == '__main__':
    unittest.main()
