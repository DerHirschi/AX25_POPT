"""
R83 hunt, Telnet port (KOORDINATION>TESTWACHE-234, follow-up CORE-325), part 6: hunt at the CORE-325 diff, written
after the blind parts 4/5 and the comparison with doc/protokolle/telnet_login.md 2.3a.

2.3a: the Telnet client is taken for UTF-8; a station the user connects onward to that sends CP437 or Latin-1 gets
converted to UTF-8 and the input back; a binary head (#BIN#, YAPP ENQ SOH, go_7+., //COMP 1 ...) in either
direction ends the conversion for the link, also cut by a chunk border; input that is no UTF-8 goes as it is.
Same setting as part 5 (tests/test_hunt_telnet_binary_r83.py): A + a raw AX.25 station over AXIP.

Start:  suite.sh -v tests.test_hunt_telnet_bridge_r83
"""
import time
import unittest

from tests import test_hunt_telnet_binary_r83 as bn

CALLS = ['MD3BR%s' % chr(ord('A') + i) for i in range(14)]
STATE = {}


def setUpModule():
    bn.start_node_and_station(STATE, CALLS, 5)


def tearDownModule():
    bn.stop_node_and_station(STATE)


class Base(bn.BinaryBase):
    STATE = STATE


CP437_TEXT = b'Gr\x81\xe1e aus M\x81nchen: \x84\x94\x81 \x8e\x99\x9a \xc4\xc4\r'
LATIN1_TEXT = 'Gr\u00fc\u00dfe aus M\u00fcnchen: \u00e4\u00f6\u00fc \u00c4\u00d6\u00dc\r'.encode('latin-1')


class TestBridgeHunt(Base):
    """ hunt at the CORE-325 diff (read after the blind part): a UTF-8 user, the station sends CP437 or Latin-1
    (doc 2.3a: converted to UTF-8 and back); a binary head ends the conversion, also cut by a frame border and in
    the other direction; input that is no UTF-8 goes as it is, also cut by a frame border """
    charset_line = 'NAME J\u00fcrgen'.encode('utf-8')

    def found(self, text, codec):
        got = self.from_station(text)
        want = text.decode(codec).encode('utf-8')
        self.assertEqual(got, want, 'station text in %s not converted to UTF-8' % codec)

    def test_cp437_station_to_utf8(self):
        self.found(CP437_TEXT, 'cp437')
        got = self.to_station('NAME J\u00fcrgen \u20ac\r'.encode('utf-8'), b'NAME J\x81rgen ?\r')
        self.assertEqual(got, b'NAME J\x81rgen ?\r', 'UTF-8 input not to CP437 (not in CP437: ?)')

    def test_latin1_station_to_utf8(self):
        self.found(LATIN1_TEXT, 'latin-1')

    def test_head_cut_by_frame_border(self):
        self.found(CP437_TEXT, 'cp437')
        p0 = len(self.client.data)
        self.peer.send(b'#BI')
        time.sleep(1.0)
        data = b'N#258#|4711#test.bin\r' + bn.HIGH + b'\r'
        self.from_station(data)
        self.assertEqual(bn._nvt(bytes(self.client.data[p0:])), b'#BI' + data, 'head cut by the frame border')

    def test_head_from_user_after_finding(self):
        self.found(CP437_TEXT, 'cp437')
        data = bn.HEADS['bin'] + bn.HIGH + b'\r'
        got = self.to_station(data.replace(b'\xff', b'\xff\xff'), data)
        self.assertEqual(got, data, '#BIN# from the user after the CP437 finding converted')
        back = bn.HIGH + b'\r'
        self.assertEqual(self.from_station(back), back, "station bytes after the user's #BIN# converted")

    def test_no_utf8_input_at_frame_border(self):
        """ doc 2.3a: input that is no UTF-8 goes as it is - also a lead byte (0xE4) that ends a frame (PacLen
        256 of the virtual station) and is followed by no continuation byte """
        self.found(CP437_TEXT, 'cp437')
        sent = b''
        for pos in range(250, 260):
            line = b'A' * pos + b'\xe4' + b'xyz\r'
            sent += line
            self.client.sock.sendall(line)
            time.sleep(0.3)
        got = self.peer.wait_rx(len(sent), self.rx0)
        self.assertEqual(got, sent, 'no-UTF-8 input changed or lost at a frame border')


class TestBridgeHeads(Base):
    """ one head alone on a new link, after the CP437 finding: the bytes after it go unchanged """
    charset_line = TestBridgeHunt.charset_line
    found = TestBridgeHunt.found
    head = ''


def _add_head_tests():
    for name in bn.HEADS:
        def test(self, name=name):
            self.found(CP437_TEXT, 'cp437')
            data = bn.HEADS[name] + bn.HIGH + b'\r'
            self.assertEqual(self.from_station(data), data, '%s after the CP437 finding converted' % name)
            self.disconnect_and_check_a()
        test.__name__ = 'test_%s_after_finding' % name
        setattr(TestBridgeHeads, test.__name__, test)


_add_head_tests()


class TestZZLog(unittest.TestCase):
    """ last: the instance stops cleanly, no error in its log """

    def test_log_clean(self):
        if 'a' not in STATE:
            self.skipTest('no instance')
        rc, text = STATE['a'].stop()
        self.assertEqual(rc, 0, text[-3000:])
        self.assertEqual(STATE['a'].log_problems(text), [])


if __name__ == '__main__':
    unittest.main()
