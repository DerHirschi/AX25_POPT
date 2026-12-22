"""
ax25aprs/aprs_is_override.py: PoPT's additions on top of aprslib (rebuilt without copied aprslib code,
DEV-Converse/berichte/AUDIT_FREMDCODE_R42.md section 3.2). The behaviour is pinned here.
"""
import unittest
from unittest import mock

import aprslib

from ax25aprs import aprs_is_override as ov


def _body(parsed):
    return {k: v for k, v in parsed.items() if k not in ('from', 'to', 'path', 'via')}


class TestParse(unittest.TestCase):
    def test_known_formats_are_aprslib(self):
        for raw in ('MD1AAA>APDR16,WIDE1-1:!5130.00N/00730.00E-x', 'MD1AAA>APRS::MD2BBB   :hallo{12',
                    'MD1AAA>APRS:>status text', 'MD1AAA>APRS:;OBJECT   *092345z5130.00N/00730.00E>obj',
                    'MD1AAA>T2SP0W,WIDE1-1:`(_fn"Oj/]"4-}=', 'MD1AAA>APRS::BLN1     :bulletin'):
            self.assertEqual(ov.parse(raw), aprslib.parse(raw))
        for raw in ('garbage', 'MD1AAA>APRS:', 'MD1AAA>APRS:<', 'MD1AAA>APRS:T', 'MD1AAA>APRS:!garbage'):
            with self.assertRaises(aprslib.ParseError):
                ov.parse(raw)

    def test_telemetry(self):
        raw = 'MD1AAA>APRS,TCPIP*,qAC,T2TEST:T#005,199,000,255,073,123,01101001'
        self.assertEqual(ov.parse(raw), {'from': 'MD1AAA', 'to': 'APRS', 'path': ['TCPIP*', 'qAC', 'T2TEST'],
                                         'via': 'T2TEST', 'raw': raw, 'format': 'telemetry',
                                         'telemetry_raw': 'T#005,199,000,255,073,123,01101001'})
        self.assertEqual(ov.parse('MD1AAA>MD2XXX:T#')['format'], 'telemetry')

    def test_igate_status_raw_is_body(self):
        for body in ('<IGATE,MSG_CNT=3,LOC_CNT=12', '<IGATE,', '<xIGATE,A=1', '<<IGATE,MSG_CNT=1'):
            for dest in ('APRS', 'MD2XXX'):
                self.assertEqual(_body(ov.parse(f'MD1AAA>{dest},WIDE2-2:{body}')),
                                 {'raw': body, 'format': 'igate', 'status': body[1:]})
        self.assertEqual(ov.parse(b'MD1AAA>APRS:<IGATE,MSG_CNT=1\r\n')['raw'], '<IGATE,MSG_CNT=1')

    def test_capabilities_beacon_or_unknown_format(self):
        for body in ('<capabilities', '<IGATE', '<igate,a', '<x!5130.00N/00730.00E-'):
            self.assertEqual(_body(ov.parse(f'MD1AAA>APRS:{body}')),
                             {'raw': f'MD1AAA>APRS:{body}', 'format': 'beacon', 'text': body})
            with self.assertRaises(aprslib.UnknownFormat) as cm:
                ov.parse(f'MD1AAA>MD2XXX:{body}\r\n'.encode())
            self.assertEqual((str(cm.exception), cm.exception.packet), ('format is not supported',
                                                                          f'MD1AAA>MD2XXX:{body}'))

    def test_no_type_identifier_is_unknown(self):
        for body in ('hello', '0abc', ' x', 'Tabc', 'üx', '~x', 'x<IGATE,A=1', 't#123'):
            for dest in ('APRS', 'BEACON', 'MD2XXX'):
                raw = f'MD1AAA>{dest}:{body}'
                self.assertEqual(_body(ov.parse(raw)), {'raw': raw, 'format': 'unknown', 'body': body[1:]})

    def test_position_after_no_type_identifier(self):
        for body in ('0x!5130.00N/00730.00E-', 'Tx!5130.00N/00730.00E-', 'T!5130.00N/00730.00E-'):
            raw = f'MD1AAA>MD2XXX:{body}'
            parsed = ov.parse(raw)
            self.assertEqual((parsed['format'], parsed['latitude'], parsed['raw']), ('uncompressed', 51.5, raw))
        with self.assertRaises(aprslib.ParseError) as cm:
            ov.parse('MD1AAA>MD2XXX:Txx!garbage')
        self.assertEqual(cm.exception.packet, 'MD1AAA>MD2XXX:Txx!garbage')

    def test_unicode_packet_is_aprslib(self):
        for raw in (b'abc', b'\xfc\xe4', b'\xc3\xbc'):
            self.assertEqual(ov._unicode_packet(raw), aprslib.parsing._unicode_packet(raw))
        self.assertIs(ov.ParseError, aprslib.ParseError)
        self.assertIs(ov.UnknownFormat, aprslib.UnknownFormat)


class TestAPRSIS(unittest.TestCase):
    def test_client(self):
        ais = ov.APRS_IS('MD9OWN', '-1', '192.0.2.1', 10093, True)
        self.assertIsInstance(ais, aprslib.IS)
        self.assertIs(ais._parse, ov.parse)
        self.assertEqual(ais.logger.name, 'aprslib.inet.APRS_IS')
        self.assertEqual(ais.server, ('192.0.2.1', 10093))
        sock = object()
        with mock.patch('socket.create_connection', return_value=sock) as cc:
            ais._open_socket()
        cc.assert_called_once_with(('192.0.2.1', 10093), ov.APRS_IS.CONNECT_TIMEOUT)
        self.assertIs(ais.sock, sock)
        self.assertEqual(ov.APRS_IS.CONNECT_TIMEOUT, 5)


if __name__ == '__main__':
    unittest.main()
