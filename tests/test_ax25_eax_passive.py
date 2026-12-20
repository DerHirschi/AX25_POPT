"""
Passive EAX.25/DAMA reading (PLAN_PROTOKOLL P0, finding PR1).

Frames of a modulo-128 connection between OTHER stations carry two control octets in I and S
frames (AX.25 2.2 fig. 4.1b/4.2b/4.3b). PE1CHL ("Extended sequence number option", the
originator of modulo 128 in AX.25) marks them for monitoring stations by clearing bit 0x40 of the
source SSID octet; a DAMA master clears bit 0x20. Before, PoPT read the second control octet as
PID and showed wrong N(R)/N(S)/P and payload in the monitor and the MH byte count.

The frames below are built byte by byte from those two documents, independent of the codec.
The L2 path must stay unchanged: the codec keeps its modulo-8 reading (an own connection is
always modulo 8, SABME is answered with DM); only the monitor and the MH use the extra reading.
"""
import logging
import tempfile
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: circular imports in PoPT)
from ax25.ax25_l2.ax25dec_enc import AX25Frame, decode_eax_view
from ax25.ax25_util import ax25MHList, ax25Statistics
from ax25.ax25_util.ax25monitor import monitor_frame_inp, cli_monitor_frame_inp, eax_mon_view

MON = dict(port_name='P1', distance=False, aprs_dec=False, nr_dec=True, hex_out=False, decoding='Auto')
CLI_MON = dict(port_name='P1', distance=False, decoding='Auto')

RR_BOTH = 0b11      # reserved bits as sent by everybody (modulo 8, no DAMA)
RR_EAX = 0b01       # bit 0x40 cleared: modulo-128 frame
RR_DAMA = 0b10      # bit 0x20 cleared: DAMA master
RR_ZERO = 0b00      # both cleared: old TNC firmware/trackers/KISS software send 0x60 as 0 - no hint


def addr(call: str, ssid=0, c=False, last=False, rr=RR_BOTH) -> bytes:
    """ One address field (AX.25 2.2, 3.12): six shifted ASCII chars, then the SSID octet CRRSSIDx """
    return bytes(ord(ch) << 1 for ch in call.ljust(6)) + \
        bytes([(0x80 if c else 0) | (rr << 5) | (ssid << 1) | (1 if last else 0)])


def head(rr=RR_EAX, vias=(), cmd=True) -> bytes:
    """ MD2XYZ-5 -> MD1ABC (command: C bit in the destination), optional digis """
    out = addr('MD1ABC', 0, c=cmd) + addr('MD2XYZ', 5, c=not cmd, last=not vias, rr=rr)
    for i, call in enumerate(vias):
        out += addr(call, 0, c=True, last=i == len(vias) - 1)
    return out


def i_ctl(ns: int, nr: int, p: bool) -> bytes:
    """ modulo-128 I frame: octet 1 = N(S) 0, octet 2 = N(R) P (first octet sent first) """
    return bytes([ns << 1, (nr << 1) | (1 if p else 0)])


def s_ctl(ss: int, nr: int, pf: bool) -> bytes:
    """ modulo-128 S frame: octet 1 = 0000 SS 01, octet 2 = N(R) P/F """
    return bytes([(ss << 2) | 0x01, (nr << 1) | (1 if pf else 0)])


def decode(raw: bytes) -> dict:
    frame = AX25Frame()
    frame.decode_ax25frame(raw)
    return frame.get_frame_conf()


def setUpModule():
    logging.disable(logging.WARNING)


def tearDownModule():
    logging.disable(logging.NOTSET)


class TestEaxView(unittest.TestCase):
    def test_i_frame(self):
        raw = head() + i_ctl(100, 37, True) + b'\xf0' + b'Hallo'
        conf = decode(raw)
        view = conf['eax']
        self.assertEqual((view['flag'], view['ns'], view['nr'], view['pf']), ('I', 100, 37, True))
        self.assertEqual((view['pid_hex'], view['payload'], view['payload_len']), ('0xf0', b'Hallo', 5))
        self.assertEqual(view['mon_str'], 'I37,100+')
        self.assertEqual(view['ctl_hex'], '0xc84b')
        self.assertNotIn('dama', conf)

    def test_l2_reading_is_unchanged(self):
        """ the frame object and the old keys keep the modulo-8 reading (L2 never sees modulo 128) """
        raw = head() + i_ctl(100, 37, True) + b'\xf0' + b'Hallo'
        frame = AX25Frame()
        frame.decode_ax25frame(raw)
        conf = frame.get_frame_conf()
        self.assertEqual(conf['ctl_flag'], 'I')
        self.assertEqual(conf['payload'], b'\xf0Hallo')       # second control octet was read as PID
        self.assertEqual((frame.ctl_byte.ns, frame.ctl_byte.nr), (4, 6))     # 0xC8 read as modulo 8
        self.assertTrue(frame.eax_hint)
        self.assertFalse(frame.dama_hint)

    def test_s_frames_all_types(self):
        for ss, flag in enumerate(('RR', 'RNR', 'REJ', 'SREJ')):
            for nr in (0, 1, 63, 127):
                for pf in (False, True):
                    with self.subTest(flag=flag, nr=nr, pf=pf):
                        view = decode(head(cmd=False) + s_ctl(ss, nr, pf))['eax']
                        self.assertEqual((view['type'], view['flag'], view['nr'], view['pf']),
                                         ('S', flag, nr, pf))
                        self.assertEqual(view['mon_str'], f"{flag}{nr}{'+' if pf else '-'}")
                        self.assertEqual(view['payload_len'], 0)

    def test_i_frame_numbers_0_63_127(self):
        for ns, nr in ((0, 0), (63, 1), (127, 127), (1, 63)):
            view = decode(head() + i_ctl(ns, nr, False) + b'\xf0x')['eax']
            self.assertEqual((view['ns'], view['nr'], view['pf']), (ns, nr, False))

    def test_via_digis(self):
        raw = head(vias=('MD3DIG', 'MD4DIG')) + i_ctl(5, 9, False) + b'\xf0' + b'via'
        view = decode(raw)['eax']
        self.assertEqual((view['ns'], view['nr'], view['payload']), (5, 9, b'via'))

    def test_netrom_payload(self):
        """ EAX is used most on NET/ROM interlinks: PID 0xCF must be found in the right octet """
        raw = head() + i_ctl(3, 4, False) + b'\xcf' + b'\x00' * 20
        view = decode(raw)['eax']
        self.assertEqual(view['pid_hex'], '0xcf')
        self.assertEqual(view['payload_len'], 20)

    def test_u_frame_with_bit_cleared_has_no_view(self):
        """ U frames keep one control octet in modulo 128 too: no second reading needed """
        conf = decode(head(cmd=False) + b'\x73')                # UA
        self.assertIn('eax', conf)
        self.assertIsNone(conf['eax'])
        self.assertEqual(conf['ctl_flag'], 'UA')

    def test_s_frame_with_reserved_bits_set_is_not_eax(self):
        self.assertIsNone(decode(head(cmd=False) + bytes([0x11, 0x02]))['eax'])

    def test_s_frame_with_trailing_bytes_is_not_eax(self):
        self.assertIsNone(decode(head(cmd=False) + s_ctl(0, 5, False) + b'x')['eax'])

    def test_i_frame_without_pid_is_not_eax(self):
        self.assertIsNone(decode_eax_view(head() + i_ctl(1, 1, False), 14))

    def test_i_frame_with_implausible_pid_is_not_eax(self):
        """ R17 S-1: bit 0x40 cleared, but the bytes are a plain modulo-8 I frame (PID 0xF0 + text):
        the modulo-128 PID would be 'H' (unknown), the modulo-8 PID 0xF0 is known -> no reading """
        conf = decode(head() + b'\x00' + b'\xf0' + b'Hallo')
        self.assertIn('eax', conf)
        self.assertIsNone(conf['eax'])
        self.assertEqual(conf['payload'], b'Hallo')

    def test_i_frame_with_both_pids_unknown_is_eax(self):
        """ the modulo-8 PID is unknown too (0x4B): modulo 128 is the better reading """
        view = decode(head() + i_ctl(100, 37, True) + b'\x48' + b'allo')['eax']
        self.assertEqual((view['ns'], view['nr'], view['payload_len']), (100, 37, 4))

    def test_normal_frame_has_no_new_keys(self):
        """ both reserved bits set (everybody, also PoPT itself): the dict is the same as before """
        conf = decode(head(rr=RR_BOTH) + b'\x00' + b'\xf0' + b'x')
        self.assertNotIn('eax', conf)
        self.assertNotIn('dama', conf)

    def test_dama_master_bit(self):
        conf = decode(head(rr=RR_DAMA) + b'\x13' + b'\xf0' + b'beacon')   # UI with P
        self.assertTrue(conf['dama'])
        self.assertNotIn('eax', conf)

    def test_reserved_bits_00_are_unknown(self):
        """ R17 S-1: a station that sends both reserved bits as 0 is neither EAX nor DAMA; its
        modulo-8 I frame with PID 0xF0 keeps the modulo-8 reading and the old dict """
        raw = head(rr=RR_ZERO) + b'\x00' + b'\xf0' + b'Hallo'
        frame = AX25Frame()
        frame.decode_ax25frame(raw)
        conf = frame.get_frame_conf()
        self.assertFalse(frame.eax_hint)
        self.assertFalse(frame.dama_hint)
        self.assertNotIn('eax', conf)
        self.assertNotIn('dama', conf)
        self.assertEqual((conf['pid_hex'], conf['payload']), ('0xf0', b'Hallo'))
        conf = decode(head(rr=RR_ZERO) + b'\x13' + b'\xf0' + b'beacon')   # UI beacon
        self.assertNotIn('eax', conf)
        self.assertNotIn('dama', conf)

    def test_view_never_raises(self):
        for raw in (b'', b'\x00', head()):
            self.assertIsNone(decode_eax_view(raw, 14))

    def test_own_encoded_frames_are_plain(self):
        frame = AX25Frame(dict(from_call_str='MD1TES', to_call_str='MD2XYZ', via_calls=[], axip_add=('', 0)))
        frame.ctl_byte.IcByte()
        frame.pid_byte.text()
        frame.payload = b'abc'
        frame.encode_ax25frame()
        conf = frame.get_frame_conf()
        self.assertNotIn('eax', conf)
        self.assertNotIn('dama', conf)


class TestMonitor(unittest.TestCase):
    def test_monitor_shows_modulo_128_reading(self):
        conf = decode(head() + i_ctl(100, 37, True) + b'\xf0' + b'Hallo')
        out = monitor_frame_inp(conf, MON)
        self.assertIn('I37,100+ [EAX]', out)
        self.assertIn('pid=0xf0', out)
        self.assertIn('len=5', out)
        self.assertIn('Hallo', out)
        self.assertNotIn('Unknown PID', out)

    def test_cli_monitor_shows_modulo_128_reading(self):
        conf = decode(head(cmd=False) + s_ctl(2, 77, True))
        out = cli_monitor_frame_inp(conf, CLI_MON)
        self.assertIn('REJ77+ [EAX]', out)

    def test_monitor_markers(self):
        """ R17 S-2: U frames of an EAX connection are read right: '[EAX]', never '[EAX?]' """
        out = monitor_frame_inp(decode(head(cmd=False) + b'\x73'), MON)
        self.assertIn('UA+ [EAX]', out)
        self.assertNotIn('[EAX?]', out)
        out = monitor_frame_inp(decode(head(rr=RR_DAMA, cmd=False) + b'\x73'), MON)
        self.assertIn('UA+ [DAMA]', out)
        self.assertNotIn('[EAX', out)

    def test_monitor_marks_i_frame_that_does_not_fit(self):
        """ '?' only for I/S frames with the bit cleared whose bytes do not fit modulo 128 """
        out = monitor_frame_inp(decode(head() + b'\x00' + b'\xf0' + b'Hallo'), MON)
        self.assertIn('[EAX?]', out)
        self.assertIn('Hallo', out)

    def test_monitor_reserved_bits_00_no_marker(self):
        out = monitor_frame_inp(decode(head(rr=RR_ZERO) + b'\x00' + b'\xf0' + b'Hallo'), MON)
        self.assertNotIn('[EAX', out)
        self.assertNotIn('[DAMA]', out)
        self.assertIn('Hallo', out)

    def test_plain_frame_unchanged(self):
        conf = decode(head(rr=RR_BOTH) + b'\x00' + b'\xf0' + b'x')
        self.assertIs(eax_mon_view(conf)[0], conf)
        self.assertEqual(eax_mon_view(conf)[1], '')


class _FakeUserDB:
    def get_entry(self, call, add_new=True):
        return SimpleNamespace(LOC='', Distance=0.0)

    def set_typ(self, **kwargs):
        pass

    def get_AXIP(self, call):
        return '', 0


class TestMHBytes(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        for target, name, value in ((ax25MHList, 'CFG_mh_data_file', self._tmp.name + '/mh.popt'),
                                    (ax25MHList, 'USER_DB', _FakeUserDB())):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.mh = ax25Statistics.MH(SimpleNamespace(api=SimpleNamespace(set_dxAlarm=lambda: None)))

    def tearDown(self):
        self._tmp.cleanup()

    def test_eax_i_frame_counts_real_payload(self):
        raw = head() + i_ctl(10, 20, False) + b'\xf0' + b'12345'
        conf = decode(raw)
        conf['rx_time'] = datetime.now()
        self.mh.mh_input(conf, 0, tx=False)
        self.assertTrue(self.mh.mh_task())
        ent = self.mh.mh_get_data_fm_call('MD2XYZ-5')
        self.assertEqual(ent.byte_n, 5)
        self.assertEqual(ent.h_byte_n, len(raw) - 5)

    def test_reserved_bits_00_count_full_payload(self):
        """ R17 S-1: before, the MH counted one byte too few for such stations """
        raw = head(rr=RR_ZERO) + b'\x00' + b'\xf0' + b'12345'
        conf = decode(raw)
        conf['rx_time'] = datetime.now()
        self.mh.mh_input(conf, 0, tx=False)
        self.assertTrue(self.mh.mh_task())
        self.assertEqual(self.mh.mh_get_data_fm_call('MD2XYZ-5').byte_n, 5)


if __name__ == '__main__':
    unittest.main()



if __name__ == '__main__':
    unittest.main()
