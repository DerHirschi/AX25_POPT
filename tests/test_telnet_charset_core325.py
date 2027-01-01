"""
KOORDINATION>CORE-325 (user 01.01., live): the charset of an onward link of a Telnet user
(ax25/ax25_ports/telnet/telnet_charset.py, AX25Conn._link_crone).

  - unit: CP437 / Latin-1 found from the station's umlauts, to UTF-8 for the client; the finding stays when ASCII
    comes later; the way back (UTF-8 -> the station's charset); nothing found / UTF-8 / a mixture: unchanged;
    a file transfer or compression head in either direction ends the conversion; a cut UTF-8 input waits;
  - the link pair: which side is the Telnet one, TRANSMIT-BINARY, a transfer or a forward on the link: unchanged;
  - wire: a real TCP client -> TelnetServer -> TelnetPort -> AX25Conn of the node, the link to a station that sends
    CP437 or Latin-1 (greeting and prompt with umlauts), the input back, binary mode unchanged; no warnings.
Calls MD<n>xxx, 127.0.0.1 only.
"""
import cli  # noqa: F401
import time
import unittest
from types import SimpleNamespace

from ax25.ax25_ports.telnet.telnet_charset import LinkCharset, client_charset, link_charset
from classes.CLbuffers import ByteArrayBuffer
from log_assert import assert_no_logs
from test_telnet_port import Client, TestTelnetEndToEnd

CP437_TEXT = 'Willkommen! Die nächste Seite, Kanäle ändern für Österreich, Grüße\r'
ASCII_TEXT = 'Just text without umlauts\r'
BACK = 'Grüße an Müller\r'


class TestLinkCharset(unittest.TestCase):
    def test_cp437_to_utf8_and_back(self):
        lc = LinkCharset()
        self.assertEqual(lc.down(CP437_TEXT.encode('cp437')), CP437_TEXT.encode('utf-8'))
        self.assertEqual(lc.station, 'CP437')
        self.assertEqual(lc.up(BACK.encode('utf-8')), BACK.encode('cp437'))

    def test_latin1_to_utf8_and_back(self):
        lc = LinkCharset()
        self.assertEqual(lc.down(CP437_TEXT.encode('latin-1')), CP437_TEXT.encode('utf-8'))
        self.assertEqual(lc.station, 'LATIN_1')
        self.assertEqual(lc.up(BACK.encode('utf-8')), BACK.encode('latin-1'))

    def test_finding_stays_after_ascii(self):
        lc = LinkCharset()
        lc.down(CP437_TEXT.encode('cp437'))
        for _ in range(50):
            self.assertEqual(lc.down(ASCII_TEXT.encode()), ASCII_TEXT.encode())
        self.assertEqual(lc.down('schön\r'.encode('cp437')), 'schön\r'.encode('utf-8'))

    def test_before_a_finding_and_utf8_unchanged(self):
        lc = LinkCharset()
        self.assertEqual(lc.up(BACK.encode('utf-8')), BACK.encode('utf-8'), 'nothing found: as it is')
        self.assertEqual(lc.down(ASCII_TEXT.encode()), ASCII_TEXT.encode())
        self.assertEqual(lc.down(CP437_TEXT.encode('utf-8')), CP437_TEXT.encode('utf-8'))
        self.assertEqual(lc.station, 'UTF-8')
        self.assertEqual(lc.up(BACK.encode('utf-8')), BACK.encode('utf-8'))

    def test_mixture_unchanged(self):
        lc = LinkCharset()
        raw = b'n\x84chste f\xfcr alle\r'          # CP437 and Latin-1 umlauts: not clear
        self.assertEqual(lc.down(raw), raw)
        self.assertIsNone(lc.station)
        self.assertEqual(lc.down(b'sch\x94n\r'), b'sch\x94n\r')

    def test_binary_heads_end_it(self):
        for head in (b'#BIN#1234#|5678#$1A2B#t.zip\r', b'\r#DIDADIT#\r', b'\x05\x01', b' go_7+. 001 of 002 X',
                     b'//COMP 1\r', b'#HUF:ON#\r'):
            for way in ('down', 'up'):
                lc = LinkCharset()
                lc.down(CP437_TEXT.encode('cp437'))
                getattr(lc, way)(head)
                self.assertFalse(lc.active, (head, way))
                self.assertEqual(lc.down(b'\x84\xe1\x94'), b'\x84\xe1\x94')
                self.assertEqual(lc.up(BACK.encode('utf-8')), BACK.encode('utf-8'))

    def test_head_cut_by_the_chunk_border(self):
        lc = LinkCharset()
        lc.down(CP437_TEXT.encode('cp437'))
        lc.down(b'text #BI')
        lc.down(b'N#99#|1#$0#a\r')
        self.assertFalse(lc.active)

    def test_cut_utf8_input_waits(self):
        lc = LinkCharset()
        lc.down(CP437_TEXT.encode('cp437'))
        data = BACK.encode('utf-8')
        cut = data.index(b'\xc3') + 1
        self.assertEqual(lc.up(data[:cut]) + lc.up(data[cut:]), BACK.encode('cp437'))

    def test_client_without_utf8_as_it_is(self):
        lc = LinkCharset()
        lc.down(CP437_TEXT.encode('cp437'))
        self.assertEqual(lc.up(b'Gr\xfc\xdfe\r'), b'Gr\xfc\xdfe\r')
        self.assertEqual(lc.up(BACK.encode('utf-8')), BACK.encode('cp437'), 'the next line is UTF-8 again')


class TestClientCharset(unittest.TestCase):
    """ TN83-6 (KOORDINATION>CORE-335, regression by CORE-325): the client is in the charset set for the user (UM /
        user DB, the value of PoPT's own CLI), UTF-8 only without one; the same charset both ends: no conversion """

    def test_the_users_setting(self):
        cli = SimpleNamespace(cli_encoding=('LATIN_1', 'ignore'))
        ent = SimpleNamespace(Encoding='CP437')
        self.assertEqual(client_charset(SimpleNamespace(cli=cli, user_db_ent=ent)), 'LATIN_1', 'the CLI value first')
        self.assertEqual(client_charset(SimpleNamespace(cli=None, user_db_ent=ent)), 'CP437', 'else the entry')
        self.assertEqual(client_charset(SimpleNamespace()), 'UTF-8', 'none: UTF-8')

    def test_same_charset_unchanged(self):
        for enc, codec in (('CP437', 'cp437'), ('LATIN_1', 'latin-1')):
            lc = LinkCharset(client=enc)
            self.assertEqual(lc.down(CP437_TEXT.encode(codec)), CP437_TEXT.encode(codec), enc)
            self.assertEqual(lc.up(BACK.encode(codec)), BACK.encode(codec), enc)

    def test_other_charsets_converted(self):
        lc = LinkCharset(client='CP437')
        self.assertEqual(lc.down(CP437_TEXT.encode('latin-1')), CP437_TEXT.encode('cp437'))
        self.assertEqual(lc.up(BACK.encode('cp437')), BACK.encode('latin-1'))
        lc = LinkCharset(client='LATIN_1')
        self.assertEqual(lc.down(CP437_TEXT.encode('utf-8')), CP437_TEXT.encode('latin-1'), 'UTF-8 station')
        self.assertEqual(lc.up(BACK.encode('latin-1')), BACK.encode('utf-8'))

    def test_cp437_user_over_the_link(self):
        tn, st = pair(cli=SimpleNamespace(cli_encoding=('CP437', 'ignore')))
        st.LINK_rx_buff.buffer_write(CP437_TEXT.encode('cp437'))
        tn.LINK_rx_buff.buffer_write(BACK.encode('cp437'))
        crone(tn)
        self.assertEqual(bytes(tn.tx_buf_rawData.buffer_flush()), CP437_TEXT.encode('cp437'))
        self.assertEqual(bytes(st.tx_buf_rawData.buffer_flush()), BACK.encode('cp437'))


class TestNothingLost(unittest.TestCase):
    """ TN83-8: a lead byte of no UTF-8 character at the frame border goes on, as all input not in the charset """

    def found(self):
        lc = LinkCharset()
        lc.down(CP437_TEXT.encode('cp437'))
        return lc

    def test_lead_byte_at_the_border(self):
        for pos in range(1, 6):
            lc = self.found()
            line = b'A' * pos + b'\xe4' + b'xyz\r'
            got = lc.up(line[:pos + 1]) + lc.up(line[pos + 1:])
            self.assertEqual(got, b'A' * pos + b'\xe4xyz\r', pos)

    def test_lone_lead_byte_at_the_end_comes_with_the_next_line(self):
        lc = self.found()
        self.assertEqual(lc.up(b'Gr\xc3'), b'Gr')
        self.assertEqual(lc.up(b'\r'), b'\xc3\r', 'the next data do not fit: both as they are')

    def test_waiting_byte_before_a_binary_head(self):
        lc = self.found()
        self.assertEqual(lc.up(b'ab\xc3'), b'ab')
        self.assertEqual(lc.up(b'#BIN#12#|3#x\r'), b'\xc3#BIN#12#|3#x\r')
        self.assertFalse(lc.active)


def _conn(kind, call='MD5BOX', **kw):
    fields = dict(own_port=SimpleNamespace(port_kind=kind), to_call_str=call, LINK_rx_buff=ByteArrayBuffer(),
                  tx_buf_rawData=ByteArrayBuffer(), ft_obj=None, pipe=None, bbs_connection=None, is_link=True)
    fields.update(kw)
    return SimpleNamespace(**fields)


def crone(conn):
    from ax25.ax25_l3.ax25Connection import AX25Conn
    return AX25Conn._link_crone(conn)


def pair(**kw):
    tn = _conn('TELNET', 'MD1TNU', **kw)
    st = _conn('AXIP')
    tn.LINK_Connection, st.LINK_Connection = st, tn
    return tn, st


class TestLinkPair(unittest.TestCase):
    def test_both_crones_the_same_ways(self):
        for driver in ('telnet', 'station'):
            tn, st = pair()
            st.LINK_rx_buff.buffer_write(CP437_TEXT.encode('cp437'))
            tn.LINK_rx_buff.buffer_write(BACK.encode('utf-8'))
            self.assertTrue(crone(tn if driver == 'telnet' else st))
            self.assertEqual(bytes(tn.tx_buf_rawData.buffer_flush()), CP437_TEXT.encode('utf-8'), driver)
            self.assertEqual(bytes(st.tx_buf_rawData.buffer_flush()), BACK.encode('cp437'), driver)

    def test_new_link_new_finding(self):
        tn, st = pair()
        st.LINK_rx_buff.buffer_write(CP437_TEXT.encode('cp437'))
        crone(tn)
        other = _conn('AXIP', 'MD6BOX')
        tn.LINK_Connection, other.LINK_Connection = other, tn
        other.LINK_rx_buff.buffer_write(CP437_TEXT.encode('latin-1'))
        crone(tn)
        self.assertEqual(bytes(tn.tx_buf_rawData.buffer_flush()), CP437_TEXT.encode('utf-8') * 2)

    def test_no_telnet_side_or_both(self):
        for kinds in (('AXIP', 'KISS'), ('TELNET', 'TELNET')):
            a, b = _conn(kinds[0], 'MD1AAA'), _conn(kinds[1], 'MD1BBB')
            a.LINK_Connection, b.LINK_Connection = b, a
            b.LINK_rx_buff.buffer_write(CP437_TEXT.encode('cp437'))
            crone(a)
            self.assertEqual(bytes(a.tx_buf_rawData.buffer_flush()), CP437_TEXT.encode('cp437'), kinds)
            self.assertEqual(link_charset(a, b), (None, False))

    def test_binary_transfer_forward_unchanged(self):
        cases = {'TRANSMIT-BINARY': dict(own_port=SimpleNamespace(port_kind='TELNET', prp_transparent=lambda c: True)),
                 'transfer': dict(ft_obj=object()), 'forward': dict(bbs_connection=object())}
        for why, kw in cases.items():
            tn, st = pair(**kw)
            st.LINK_rx_buff.buffer_write(CP437_TEXT.encode('cp437'))
            tn.LINK_rx_buff.buffer_write(BACK.encode('utf-8'))
            crone(st)
            self.assertEqual(bytes(tn.tx_buf_rawData.buffer_flush()), CP437_TEXT.encode('cp437'), why)
            self.assertEqual(bytes(st.tx_buf_rawData.buffer_flush()), BACK.encode('utf-8'), why)


# ---------------------------------------------------------------------- wire
CALL = 'MD1CAL'         # the call only user of TestTelnetEndToEnd


class TestWire(unittest.TestCase):
    """ the TCP client, the real Telnet port and the node's connection of the user; the station at the other end of
        the link is a stand-in (its frames are the link's LINK_rx_buff, as AX25Conn rx writes them) """
    PORT_ID = 6
    setUp = TestTelnetEndToEnd.setUp
    tearDown = TestTelnetEndToEnd.tearDown
    _loop = TestTelnetEndToEnd._loop

    def wait(self, cond, t=5.0):
        end = time.time() + t
        while not cond() and time.time() < end:
            time.sleep(0.01)
        return cond()

    def linked(self, binary=False, um='UTF-8'):
        client = Client(self.port.server.local_addr)
        self.addCleanup(client.close)
        client.read_until(b'Call: ')
        client.send(CALL.encode() + b'\r\n')
        self.assertIsNotNone(client.read_until(b')>'))
        if binary:
            client.send(bytes((255, 251, 0, 255, 253, 0)))            # WILL BINARY, DO BINARY
            self.assertIsNotNone(client.read_until(bytes((255, 251, 0))))
            self.assertTrue(self.wait(lambda: self.port.prp_transparent(CALL)))
        conn = self.port.connections['%s:MD1NOD' % CALL]
        if um:                              # TN83-6: the user's charset (as UM sets it in the CLI)
            conn.cli.set_cli_encoding((um, 'ignore'))
        station = _conn('AXIP')
        station.LINK_Connection = conn
        conn.cli_remote = False             # the user types at the other end of the link (no node CLI now)
        conn.LINK_Connection = station
        conn.is_link = True
        return client, station

    def from_station(self, station, text: bytes):
        station.LINK_rx_buff.buffer_write(text)

    def test_cp437_station(self):
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            client, st = self.linked()
            self.from_station(st, CP437_TEXT.encode('cp437') + 'MD5BOX Kanäle>'.encode('cp437'))
            got = client.read_until('Kanäle>'.encode('utf-8'))
            self.assertIsNotNone(got, 'greeting and prompt in UTF-8')
            self.assertIn('nächste'.encode('utf-8'), got)
            self.from_station(st, ASCII_TEXT.encode() + 'schön>'.encode('cp437'))
            self.assertIsNotNone(client.read_until('schön>'.encode('utf-8')), 'after ASCII still CP437')
            client.send(BACK.encode('utf-8') + b'\n')
            want = BACK.encode('cp437')
            self.assertTrue(self.wait(lambda: want in bytes(st.tx_buf_rawData._buffer)), st.tx_buf_rawData._buffer)

    def test_latin1_station(self):
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            client, st = self.linked()
            self.from_station(st, CP437_TEXT.encode('latin-1') + 'Box für alle>'.encode('latin-1'))
            got = client.read_until('für alle>'.encode('utf-8'))
            self.assertIsNotNone(got)
            self.assertIn('\u00e4ndern f\u00fcr'.encode('utf-8'), got)
            client.send(BACK.encode('utf-8') + b'\n')
            want = BACK.encode('latin-1')
            self.assertTrue(self.wait(lambda: want in bytes(st.tx_buf_rawData._buffer)), st.tx_buf_rawData._buffer)

    def test_cp437_user_cp437_station_unchanged(self):
        """ TN83-6: a CP437 user (UM) behind the node gets the CP437 station as it is, and his input too """
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            client, st = self.linked(um='CP437')
            self.from_station(st, CP437_TEXT.encode('cp437') + 'MD5BOX Kanäle>'.encode('cp437'))
            got = client.read_until('Kanäle>'.encode('cp437'))
            self.assertIsNotNone(got, 'CP437 as the station sent it')
            self.assertIn('nächste'.encode('cp437'), got)
            client.send(BACK.encode('cp437') + b'\n')
            want = BACK.encode('cp437')
            self.assertTrue(self.wait(lambda: want in bytes(st.tx_buf_rawData._buffer)), st.tx_buf_rawData._buffer)

    def test_binary_mode_unchanged(self):
        client, st = self.linked(binary=True)
        raw = CP437_TEXT.encode('cp437') + b'end>'
        self.from_station(st, raw)
        got = client.read_until(b'end>')
        self.assertIsNotNone(got)
        self.assertIn('n\u00e4chste'.encode('cp437'), got, 'binary: the bytes as the station sent them')
        client.send(b'Gr\xc3\xbc\xc3\x9fe\r')
        self.assertTrue(self.wait(lambda: b'Gr\xc3\xbc\xc3\x9fe\r' in bytes(st.tx_buf_rawData._buffer)),
                        st.tx_buf_rawData._buffer)


if __name__ == '__main__':
    unittest.main()
