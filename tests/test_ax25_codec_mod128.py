"""
Codec modulo 128 (EAX.25), PLAN_PROTOKOLL P2: control field, FRMR information field, bit 0x40 of the
source SSID, XID information field. Codec only: no connection uses modulo 128 yet (P3).

Expected bytes are built by hand from the documents, independent of the codec:
- AX.25 2.2 (Spec-J, doc-other/specs/AX25.2.2-Jul 98-2.pdf) fig. 4.2b/4.3b: I [N(S) 0] [N(R) P],
  S [0000 SS 01] [N(R) P/F], first octet sent first; U frames keep one octet. Fig. 4.6: XID example.
- PE1CHL EXTENDED.txt p. 2-3: same control fields, FRMR info 5 octets, bit 0x40 cleared = modulo 128.
"""
import logging
import unittest

import cli  # noqa: F401  (import order: circular imports in PoPT)
from ax25.ax25Error import AX25DecodingERROR
from ax25.ax25_l2.ax25dec_enc import (AX25Frame, CByte, encode_frmr_info, decode_frmr_info)
from ax25.ax25_l2.ax25_xid import (encode_xid_info, decode_xid_info, bits_to_pv, pv_to_bits)
from ax25.ax25_util.ax25monitor import monitor_frame_inp

S_TYPES = ('RR', 'RNR', 'REJ', 'SREJ')
MON = dict(port_name='P1', distance=False, aprs_dec=False, nr_dec=True, hex_out=False, decoding='Auto')


def addr(call: str, ssid=0, c=False, last=False, rr=0b11) -> bytes:
    """ One address field (AX.25 2.2, 3.12): six shifted ASCII chars, then the SSID octet CRRSSIDx """
    return bytes(ord(ch) << 1 for ch in call.ljust(6)) + \
        bytes([(0x80 if c else 0) | (rr << 5) | (ssid << 1) | (1 if last else 0)])


def head(cmd=True, rr=0b01) -> bytes:
    """ MD2XYZ-5 -> MD1ABC, command: C bit in the destination. rr 0b01: bit 0x40 cleared (EAX) """
    return addr('MD1ABC', 0, c=cmd) + addr('MD2XYZ', 5, c=not cmd, last=True, rr=rr)


def i_ctl(ns: int, nr: int, p: bool) -> bytes:
    return bytes([ns << 1, (nr << 1) | (1 if p else 0)])


def s_ctl(ss: int, nr: int, pf: bool) -> bytes:
    return bytes([(ss << 2) | 0x01, (nr << 1) | (1 if pf else 0)])


def new_frame(flag: str, nr=0, ns=0, pf=False, cmd=True, modulo=128, payload=b'') -> AX25Frame:
    frame = AX25Frame(dict(from_call_str='MD2XYZ-5', to_call_str='MD1ABC', via_calls=[], axip_add=('', 0)))
    frame.modulo = modulo
    ctl = frame.ctl_byte
    getattr(ctl, f'{flag}cByte')()
    ctl.nr, ctl.ns, ctl.pf, ctl.cmd = nr, ns, pf, cmd
    if flag == 'I':
        frame.pid_byte.text()
        frame.payload = payload
    return frame


def setUpModule():
    logging.disable(logging.WARNING)


def tearDownModule():
    logging.disable(logging.NOTSET)


class TestControlField(unittest.TestCase):
    def test_i_frames_encode_decode(self):
        for ns in (0, 1, 63, 127):
            for nr in (0, 1, 63, 127):
                for pf in (False, True):
                    with self.subTest(ns=ns, nr=nr, pf=pf):
                        frame = new_frame('I', nr, ns, pf, payload=b'Hallo')
                        frame.encode_ax25frame()
                        raw = head() + i_ctl(ns, nr, pf) + b'\xf0Hallo'
                        self.assertEqual(frame.data_bytes, raw)
                        rx = AX25Frame()
                        rx.decode_ax25frame(raw, modulo=128)
                        c = rx.ctl_byte
                        self.assertEqual((c.type, c.flag, c.ns, c.nr, c.pf), ('I', 'I', ns, nr, pf))
                        self.assertEqual((rx.pid_byte.hex, bytes(rx.payload)), (0xF0, b'Hallo'))
                        self.assertEqual(c.mon_str, f"I{nr},{ns}{'+' if pf else '-'}")

    def test_s_frames_encode_decode(self):
        for ss, flag in enumerate(S_TYPES):
            for nr in (0, 1, 63, 127):
                for pf in (False, True):
                    for cmd in (False, True):
                        with self.subTest(flag=flag, nr=nr, pf=pf, cmd=cmd):
                            frame = new_frame(flag, nr=nr, pf=pf, cmd=cmd)
                            frame.encode_ax25frame()
                            raw = head(cmd=cmd) + s_ctl(ss, nr, pf)
                            self.assertEqual(frame.data_bytes, raw)
                            rx = AX25Frame()
                            rx.decode_ax25frame(raw, modulo=128)
                            c = rx.ctl_byte
                            self.assertEqual((c.type, c.flag, c.nr, c.pf, c.cmd), ('S', flag, nr, pf, cmd))
                            self.assertEqual(rx.data_len, 0)

    def test_numbers_are_clamped_to_127(self):
        frame = new_frame('I', nr=200, ns=-3, payload=b'x')
        frame.encode_ax25frame()
        self.assertEqual(frame.data_bytes[14:16], i_ctl(0, 127, False))

    def test_u_frames_keep_one_octet(self):
        for flag, octet in (('SABME', 0x7F), ('UA', 0x73), ('DISC', 0x53), ('DM', 0x1F)):
            with self.subTest(flag=flag):
                frame = new_frame(flag, pf=True, cmd=flag in ('SABME', 'DISC'))
                frame.encode_ax25frame()
                self.assertEqual(frame.data_bytes[14:], bytes([octet]))
                rx = AX25Frame()
                rx.decode_ax25frame(frame.data_bytes, modulo=128)
                self.assertEqual(rx.ctl_byte.flag, flag)
        rx = AX25Frame()
        rx.decode_ax25frame(head() + b'\x03\xf0beacon', modulo=128)     # UI, one octet, then PID
        self.assertEqual((rx.ctl_byte.flag, rx.pid_byte.hex, bytes(rx.payload)), ('UI', 0xF0, b'beacon'))

    def test_sabme_encodes_at_modulo_8_too(self):
        """ before P2, flag 'SABME' could not be encoded at all (0x00/0x10) """
        frame = new_frame('SABME', pf=False, modulo=8)
        frame.encode_ax25frame()
        self.assertEqual(frame.data_bytes[-1], 0x6F)

    def test_modulo_8_reading_unchanged(self):
        """ the same bytes with the default modulus: the old reading (second octet = PID) """
        raw = head() + i_ctl(100, 37, True) + b'\xf0Hallo'
        rx = AX25Frame()
        rx.decode_ax25frame(raw)
        self.assertEqual(rx.modulo, 8)
        self.assertEqual((rx.ctl_byte.ns, rx.ctl_byte.nr, rx.pid_byte.hex), (4, 6, 0x4B))
        self.assertNotIn('modulo', rx.get_frame_conf())

    def test_modulo_8_encode_unchanged(self):
        frame = new_frame('I', nr=3, ns=5, pf=True, modulo=8, payload=b'x')
        frame.encode_ax25frame()
        self.assertEqual(frame.data_bytes[7 + 6] & 0x60, 0x60)        # reserved bits untouched
        self.assertEqual(frame.data_bytes[14], (3 << 5) | 0x10 | (5 << 1))

    def test_truncated_control_field(self):
        with self.assertRaises(AX25DecodingERROR):
            AX25Frame().decode_ax25frame(head() + b'\x02', modulo=128)

    def test_invalid_modulo(self):
        with self.assertRaises(AX25DecodingERROR):
            AX25Frame().decode_ax25frame(head() + b'\x03\xf0x', modulo=16)

    def test_cbyte_rejects_u_octet_as_modulo_128(self):
        with self.assertRaises(AX25DecodingERROR):
            CByte().dec_cbyte128(0x73, 0x00)

    def test_conf_carries_modulo(self):
        rx = AX25Frame()
        rx.decode_ax25frame(head(cmd=False) + s_ctl(0, 99, True), modulo=128)
        conf = rx.get_frame_conf()
        self.assertEqual((conf['modulo'], conf['ctl_nr'], conf['ctl_hex']), (128, 99, '0x01c7'))


class TestSourceBit(unittest.TestCase):
    def test_bit_0x40_cleared_in_every_frame_at_modulo_128(self):
        """ PE1CHL: bit 6 (0x40) of the source SSID cleared, bit 5 (0x20) stays set (no DAMA master) """
        for flag in ('I', 'RR', 'SABME', 'UA'):
            with self.subTest(flag=flag):
                frame = new_frame(flag, payload=b'x')
                frame.encode_ax25frame()
                self.assertEqual(frame.data_bytes[13] & 0x60, 0x20)
                self.assertEqual(frame.data_bytes[6] & 0x60, 0x60)     # destination untouched

    def test_own_frame_shows_as_eax_in_monitor(self):
        frame = new_frame('I', nr=37, ns=100, pf=True, payload=b'Hallo')
        frame.encode_ax25frame()
        out = monitor_frame_inp(frame.get_frame_conf(), MON)
        self.assertIn('I37,100+ [EAX]', out)
        self.assertIn('Hallo', out)

    def test_digipeated_foreign_frame_keeps_its_bits(self):
        raw = addr('MD1ABC', 0, c=True) + addr('MD2XYZ', 5, rr=0b01) + addr('MD3DIG', 0, last=True) \
            + i_ctl(10, 20, False) + b'\xf0x'
        frame = AX25Frame()
        frame.decode_ax25frame(raw)
        self.assertTrue(frame.digi_check_and_encode('MD3DIG', h_bit_enc=True))
        self.assertEqual(frame.data_bytes[13] & 0x60, 0x20)
        self.assertEqual(frame.data_bytes[21:], raw[21:])


class TestFrmrInfo(unittest.TestCase):
    def test_modulo_8(self):
        """ [rejected ctl] [V(R) C/R V(S) 0] [0000 ZYXW] """
        info = encode_frmr_info(b'\x3f', vs=5, vr=3, cr=True, w=True, z=True)
        self.assertEqual(info, bytes([0x3F, (3 << 5) | 0x10 | (5 << 1), 0x09]))
        self.assertEqual(decode_frmr_info(info),
                         dict(rejected_ctl=b'\x3f', vs=5, vr=3, cr=True, w=True, x=False, y=False, z=True))

    def test_modulo_128(self):
        """ [ctl 1] [ctl 2] [V(S) 0] [V(R) C/R] [0000 ZYXW]; a U frame gets ctl 2 = 0 """
        info = encode_frmr_info(i_ctl(100, 37, True), vs=127, vr=64, cr=False, x=True, y=True, modulo=128)
        self.assertEqual(info, bytes([0xC8, 0x4B, 0xFE, 0x80, 0x06]))
        self.assertEqual(decode_frmr_info(info, 128)['vs'], 127)
        self.assertEqual(decode_frmr_info(info, 128)['vr'], 64)
        self.assertEqual(encode_frmr_info(b'\x7f', 0, 0, True, w=True, modulo=128),
                         bytes([0x7F, 0x00, 0x00, 0x01, 0x01]))

    def test_wrong_length_is_none(self):
        self.assertIsNone(decode_frmr_info(b'\x00\x00\x00', 128))
        self.assertIsNone(decode_frmr_info(b'\x00' * 5, 8))
        self.assertIsNone(decode_frmr_info(None))

    def test_frmr_frame_at_modulo_128(self):
        info = encode_frmr_info(s_ctl(3, 9, True), vs=1, vr=2, cr=True, w=True, modulo=128)
        rx = AX25Frame()
        rx.decode_ax25frame(head(cmd=False) + b'\x97' + info, modulo=128)
        self.assertEqual(rx.ctl_byte.flag, 'FRMR')
        self.assertEqual(rx.frmr_info['rejected_ctl'], s_ctl(3, 9, True))
        self.assertIn(b'rejected SREJ', bytes(rx.payload))          # monitor text (21.12.), before: raw octets

    def test_frmr_frame_at_modulo_8_monitor_text(self):
        info = encode_frmr_info(b'\x3f', 1, 2, False)
        rx = AX25Frame()
        rx.decode_ax25frame(head(cmd=False, rr=0b11) + b'\x97' + info)
        self.assertIn(b'rejected SABM, ctl 3F, V(S) 1, V(R) 2', bytes(rx.payload))
        self.assertEqual(rx.frmr_info['vr'], 2)


# AX.25 2.2 fig. 4.6 information field (after control 0xAF), with the PI 2 erratum corrected (see below)
SPEC_XID = bytes([0x82, 0x80, 0x00, 0x17,
                  0x02, 0x02, 0x00, 0x20,
                  0x03, 0x03, 0x86, 0xA8, 0x02,
                  0x06, 0x02, 0x04, 0x00,
                  0x08, 0x01, 0x02,
                  0x09, 0x02, 0x10, 0x00,
                  0x0A, 0x01, 0x03])


class TestXidInfo(unittest.TestCase):
    def test_spec_example(self):
        """ Spec fig. 4.6: SREJ/REJ, modulo 128, N1 128 octets, k 2, T1 4096 ms, N2 3. PI 2 differs:
        the spec shows '00 20' (erratum, no ABM bit); Dire Wolf and PoPT send '21 00'. """
        info = encode_xid_info(half_duplex=True, rej=True, srej=True, modulo=128,
                               n1_rx=128, k_rx=2, t1_ms=4096, n2=3)
        self.assertEqual(info[8:13], bytes([0x03, 0x03, 0x86, 0xA8, 0x02]))
        self.assertEqual(info[4:8], bytes([0x02, 0x02, 0x21, 0x00]))
        self.assertEqual(info[:4] + info[8:], SPEC_XID[:4] + SPEC_XID[8:])

    def test_decode_spec_example(self):
        out = decode_xid_info(SPEC_XID)
        self.assertEqual((out['rej'], out['srej'], out['multi_srej'], out['modulo']), (True, True, False, 128))
        self.assertEqual((out['n1_rx'], out['k_rx'], out['t1_ms'], out['n2']), (128, 2, 4096, 3))

    def test_roundtrip(self):
        for kw in (dict(), dict(modulo=128, srej=True, rej=False, k_rx=63, t1_ms=70000),
                   dict(half_duplex=False, n1_rx=256, n2=10)):
            with self.subTest(**kw):
                out = decode_xid_info(encode_xid_info(**kw))
                self.assertEqual(out['modulo'], kw.get('modulo', 8))
                self.assertEqual(out['half_duplex'], kw.get('half_duplex', True))
                self.assertEqual(out['full_duplex'], not kw.get('half_duplex', True))
                for key in ('k_rx', 't1_ms', 'n1_rx', 'n2'):
                    self.assertEqual(out.get(key), kw.get(key))

    def test_modulo_8_default_bits(self):
        info = encode_xid_info()
        self.assertEqual(info[8:13], bytes([0x03, 0x03, 0x82, 0xA4, 0x02]))    # REJ, ext addr, mod 8, TEST, FCS16, sync
        self.assertEqual(len(info), 4 + 9)

    def test_rej_and_srej_off_not_allowed(self):
        with self.assertRaises(ValueError):
            encode_xid_info(rej=False, srej=False)

    def test_bit_helpers(self):
        self.assertEqual(bits_to_pv({1, 2, 7, 11, 13, 15, 17}, 3), bytes([0x86, 0xA8, 0x02]))
        self.assertEqual(pv_to_bits(b'\x21\x00'), {0, 5})

    def test_empty_unknown_and_malformed(self):
        self.assertEqual(decode_xid_info(b''), {})
        self.assertEqual(decode_xid_info(bytes([0x82, 0x80, 0x00, 0x00])), {})
        out = decode_xid_info(bytes([0x82, 0x80, 0x00, 0x05, 0x08, 0x00, 0x20, 0x01, 0x07]))
        self.assertEqual(out, {'unknown': {0x20: b'\x07'}})                       # PL 0 skipped, PI 0x20 kept
        for bad in (b'\x83\x80\x00\x00', b'\x82\x80\x00\x05\x08', b'\x82\x80\x00\x03\x08\x05\x01', b'\x82'):
            with self.subTest(bad=bad):
                self.assertIsNone(decode_xid_info(bad))


if __name__ == '__main__':
    unittest.main()
