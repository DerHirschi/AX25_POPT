"""
R83 hunt, Telnet port (KOORDINATION>TESTWACHE-234, follow-up CORE-325 Telnet charset), part 5: binary heads are
never converted. Written BLIND against the fix, from the rule of the user (binary data are never converted),
doc/protokolle/telnet_login.md 2.2/2.3 (text mode: CR LF is the NVT form of CR, 0xFF is doubled; BINARY mode: only
0xFF doubled) and the heads of #BIN#, YAPP, 7plus and //COMP.

A Telnet user on A (MD1NOD) whose terminal PoPT has taken for CP437 (or UTF-8) connects with 'C MD5RAW 0' to a raw
AX.25 station over AXIP (tests/hunt_telnet_axip_peer_r83.py), which sees and sends exact bytes.

    - station -> user, text mode: head + bytes 0x80..0xFF and 0xFF 0xFF arrive unchanged (only CR as CR LF);
    - user -> station, text mode: head + bytes 0x80..0xFF (0xFF sent as IAC IAC) arrive unchanged;
    - with TRANSMIT-BINARY both ways: all 256 byte values, both directions, byte for byte;
    - the bytes passed on do not change the detected set of the user on A.

Start:  suite.sh -v tests.test_hunt_telnet_binary_r83
"""
import time
import unittest

from tests import hunt_telnet_r83_lib as lib
from tests.hunt_telnet_axip_peer_r83 import AxipPeer
from tests.log_assert import assert_no_logs

NODE = 'MD1NOD'
RAW = 'MD5RAW'
CALLS = ['MD3BN%s' % chr(ord('A') + i) for i in range(24)]
STATE = {}
CONNECT_WAIT_S = 30
BINARY = 0

HIGH = bytes(range(0x80, 0x100)) + b'\xff\xff'            # 0x80..0xFF, then two more 0xFF
HEADS = {
    'bin': b'#BIN#258#|4711#test.bin\r',
    'yapp': b'\x05\x01',                                 # ENQ SI: YAPP send init (binary from the first byte)
    '7plus': b' go_7+. 001 of 001 TEST.BIN 0000258 0102 (7PLUS v2.2) \xb0\xb1\xb2\r',
    'comp': b'//COMP 1\r',
}


def _password(call) -> str:
    return 'Hunt-Tn83-Bn-%s' % call[-2:]


def _nvt(data: bytes) -> bytes:
    """ text mode output back to PoPT's view: CR LF -> CR (telnet_login.md 2.2 'Output') """
    return data.replace(b'\r\n', b'\r')


def start_node_and_station(state, calls, block):
    """ A with AXIP + Telnet, the raw station on AXIP; fills state (also used by test_hunt_telnet_bridge_r83) """
    axip, peer_port, tcp = lib.free_ports(3, block=block)
    a = lib.Instance(NODE)
    try:
        a.setup_node(axip)
        a.add_telnet(tcp, echo_off=True, guest_login=False)
        for call in calls:
            a.set_password(call, _password(call))
        a.start()
        lib.wait_port(tcp, [a])
        peer = AxipPeer(RAW, peer_port, axip)
    except Exception:
        a.cleanup()
        raise
    state.update(a=a, peer=peer, tcp=tcp, calls=list(calls))


def stop_node_and_station(state):
    if 'peer' in state:
        state['peer'].close()
    if 'a' in state:
        state['a'].cleanup()


def setUpModule():
    start_node_and_station(STATE, CALLS, 4)


def tearDownModule():
    stop_node_and_station(STATE)


class BinaryBase(unittest.TestCase):
    charset_line = b'NAME J\x81rgen'            # CP437: PoPT takes the terminal for CP437
    STATE = STATE

    def setUp(self):
        if 'a' not in self.STATE:
            self.skipTest('no instance')
        self.peer = self.STATE['peer']
        self.client = lib.Client(self.STATE['tcp'], lib.LineClient())
        self.addCleanup(self.client.close)
        call = self.STATE['calls'].pop(0)
        lib.login(self.client, call, _password(call), NODE)
        self.cmd(self.charset_line)
        self.um_before = self.um()
        self.wait_heard()
        p0 = len(self.client.data)
        self.client.type(b'C %s 0\r' % RAW.encode())
        self.client.read_until(b'Connected to ' + RAW.encode(), p0, wait_s=CONNECT_WAIT_S)
        self.client.pump(0.5)
        self.assertEqual(self.peer.peer, call)
        self.rx0 = len(self.peer.rx)

    def wait_heard(self, wait_s=30):
        """ the C goes to the AXIP address A learned from the station's frames (MH). Right after the start A may
            not take the first beacons yet (TESTWACHE-241: "No AXIP Address" in the first test of the module):
            beacon until the MH list of A shows the station """
        end = time.monotonic() + wait_s
        while True:
            self.peer.beacon()
            got = self.cmd(b'MH')
            if RAW.encode() in got:
                return
            if time.monotonic() > end:
                self.fail('%s not in the MH list of %s after %d s of beacons: %r' % (RAW, NODE, wait_s, got[-600:]))
            time.sleep(0.5)

    def cmd(self, line) -> bytes:
        p0 = len(self.client.data)
        self.client.type(line + b'\r')
        self.client.read_until(lib.PROMPT % NODE.encode(), p0)
        self.client.pump(0.3)
        return bytes(self.client.data[p0:])

    def um(self) -> bytes:
        return self.cmd(b'UM').split(b'Current setting', 1)[-1][:12]

    def binary_on(self):
        """ TRANSMIT-BINARY both ways (RFC 856), after the login """
        # the client profile must accept BINARY, or it answers the server's DO/WILL with WONT/DONT itself
        prof = self.client.profile
        prof.accept_his = tuple(prof.accept_his) + (BINARY,)
        prof.accept_mine = tuple(prof.accept_mine) + (BINARY,)
        prof.ack_wont = tuple(prof.ack_wont) + (BINARY,)
        self.client.his[BINARY] = self.client.mine[BINARY] = True
        self.binary = True
        n0 = len(self.client.neg)
        self.client.sock.sendall(lib.iac(lib.WILL, BINARY) + lib.iac(lib.DO, BINARY))
        self.client.pump(1.0)
        words = self.client.neg_from(0)[n0:]
        self.assertIn(('DO', BINARY), words, 'BINARY client -> server refused: %r' % words)
        self.assertIn(('WILL', BINARY), words, 'BINARY server -> client refused: %r' % words)
        self.assertNotIn(('WONT', BINARY), words, words)
        self.assertNotIn(('DONT', BINARY), words, words)

    def binary_off(self):
        self.client.his[BINARY] = self.client.mine[BINARY] = False
        self.client.sock.sendall(lib.iac(lib.WONT, BINARY) + lib.iac(lib.DONT, BINARY))
        self.client.pump(1.0)
        self.binary = False

    def from_station(self, data, nvt=True):
        """ station sends data; -> what the Telnet user got (text mode: CR LF back to CR) """
        p0 = len(self.client.data)
        self.peer.send(data)
        end = time.monotonic() + 15
        while time.monotonic() < end:
            got = bytes(self.client.data[p0:])
            if len(_nvt(got) if nvt else got) >= len(data):
                break
            self.client.pump(0.3)
        self.client.pump(0.5)
        got = bytes(self.client.data[p0:])
        return _nvt(got) if nvt else got

    def to_station(self, wire, want):
        """ user sends wire (Telnet bytes); -> what the station got """
        self.client.sock.sendall(wire)
        return self.peer.wait_rx(len(want), self.rx0)

    def disconnect_and_check_a(self):
        """ back on A (the station ends the link): the set of the user is unchanged """
        p0 = len(self.client.data)
        with self.peer.lock:
            self.peer._send(self.peer.peer, 0x43 | 0x10)
            self.peer.connected = False
        self.client.read_until(lib.PROMPT % NODE.encode(), p0, wait_s=CONNECT_WAIT_S)
        self.client.pump(0.5)
        if getattr(self, 'binary', False):
            self.binary_off()           # the UM check is a text mode dialog
        self.assertEqual(self.um(), self.um_before, 'the bytes passed on changed the set of the user on A')


def _add_text_mode_tests(cls):
    for head_name, head in HEADS.items():
        def from_station(self, head=head, head_name=head_name):
            data = head + HIGH + b'\r' + b'text after ' + head_name.encode() + b'\r'
            with assert_no_logs(self, 'PoPT', level='WARNING'):
                got = self.from_station(data)
            self.assertEqual(got, data, '%s station -> user converted' % head_name)
            self.disconnect_and_check_a()

        def to_station(self, head=head, head_name=head_name):
            if head_name == 'yapp':
                self.skipTest('YAPP heads are control bytes: only with BINARY (see the binary mode tests)')
            data = head + HIGH + b'\r'
            wire = data.replace(b'\xff', b'\xff\xff')
            with assert_no_logs(self, 'PoPT', level='WARNING'):
                got = self.to_station(wire, data)
            self.assertEqual(got, data, '%s user -> station converted' % head_name)
            self.disconnect_and_check_a()
        from_station.__name__ = 'test_%s_station_to_user' % head_name
        to_station.__name__ = 'test_%s_user_to_station' % head_name
        setattr(cls, from_station.__name__, from_station)
        setattr(cls, to_station.__name__, to_station)


class TestTextModeCp437User(BinaryBase):
    """ the user's terminal is CP437 for PoPT; Telnet text mode """


class TestTextModeUtf8User(BinaryBase):
    """ the user's terminal is UTF-8 for PoPT; Telnet text mode """
    charset_line = 'NAME Jürgen'.encode('utf-8')


_add_text_mode_tests(TestTextModeCp437User)
_add_text_mode_tests(TestTextModeUtf8User)


class TestBinaryMode(BinaryBase):
    """ TRANSMIT-BINARY both ways: every byte value, both directions """
    ALL = bytes(range(256)) * 2

    def test_all_bytes_station_to_user(self):
        self.binary_on()
        data = HEADS['yapp'] + self.ALL
        got = self.from_station(data, nvt=False)
        self.assertEqual(got, data, 'BINARY station -> user changed bytes')
        self.disconnect_and_check_a()

    def test_all_bytes_user_to_station(self):
        self.binary_on()
        data = HEADS['yapp'] + self.ALL
        got = self.to_station(data.replace(b'\xff', b'\xff\xff'), data)
        self.assertEqual(got, data, 'BINARY user -> station changed bytes')
        self.disconnect_and_check_a()

    def test_bin_head_both_ways(self):
        self.binary_on()
        data = HEADS['bin'] + self.ALL
        self.assertEqual(self.from_station(data, nvt=False), data, '#BIN# station -> user')
        got = self.to_station(data.replace(b'\xff', b'\xff\xff'), data)
        self.assertEqual(got, data, '#BIN# user -> station')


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
