"""
R83 hunt, Telnet port (KOORDINATION>TESTWACHE-234), part 2 of 3: input after the login, on the node itself.
Written BLIND against the fix of DEV-Core (only RFC 854, doc/protokolle/telnet_login.md 2.2/2.3 and
doc/protokolle/zeilenende.md).

One password session in whole segments (line mode client) and one typing byte by byte (character mode) send the
cases of tests/hunt_telnet_r83_lib.CASES: line ends CR, CR LF, LF, LF CR, CR NUL, CR CR (an empty line is data),
CR|LF and CR|NUL split over two segments, a half line that waits for its rest; DEL 0x7f and BS 0x08 in the
middle and at the start of the line, over a segment border, more than typed; IAC EC / IAC EL, ^U; Tab; ESC
sequences (arrow keys); ^C, ^D; NUL; IAC IAC (0xFF as data); UTF-8 and CP437 bytes.

    Each case types an unknown word; the command log of the instance shows what the node CLI got (it masks every
    non-printable character as '?', so a '?' in a command is a control byte that reached the command).
    hard: the expected command(s), the number of prompts (one per line end, one more for an empty line), no
    control byte or typed text comes back, the session answers; the log has no error (last test).

Start:  suite.sh -v tests.test_hunt_telnet_input_r83
"""
import unittest

from tests import hunt_telnet_r83_lib as lib
from tests.log_assert import assert_no_logs

NODE = 'MD1NOD'
POOLS = {'line': ['MD3TIA', 'MD3TIB', 'MD3TIC'], 'byte': ['MD3TID', 'MD3TIE', 'MD3TIF']}
STATE = {}


def _password(call) -> str:
    return 'Hunt-Tn83-In-%s' % call[-2:]


def setUpModule():
    axip, tcp = lib.free_ports(2, block=1)
    inst = lib.Instance(NODE)
    try:
        inst.setup_node(axip)
        inst.add_telnet(tcp, echo_off=True, guest_login=False)
        for pool in POOLS.values():
            for call in pool:
                inst.set_password(call, _password(call))
        inst.start()
        lib.wait_port(tcp, [inst])
    except Exception:
        inst.cleanup()
        raise
    STATE.update(node=inst, tcp=tcp, results={})


def tearDownModule():
    if 'node' in STATE:
        STATE['node'].cleanup()


class InputBase(lib.CaseChecks, unittest.TestCase):
    profile = None

    def setUp(self):
        if 'node' not in STATE:
            self.skipTest('no instance')

    def case_result(self, name):
        results = STATE['results']
        if self.mode not in results:
            with assert_no_logs(self, 'PoPT', level='WARNING'):
                results[self.mode] = lib.run_cases(STATE['node'], STATE['tcp'], self.profile, POOLS[self.mode],
                                                   _password, NODE, NODE)
        return results[self.mode][name]


class TestInputLineClient(InputBase):
    mode, profile = 'line', lib.LineClient


class TestInputByteClient(InputBase):
    mode, profile = 'byte', lib.ByteClient


lib.add_case_tests(TestInputLineClient, TestInputByteClient)


class TestZZLog(unittest.TestCase):
    """ last: the instance stops cleanly, no error in its log """

    def test_log_clean(self):
        if 'node' not in STATE:
            self.skipTest('no instance')
        rc, text = STATE['node'].stop()
        self.assertEqual(rc, 0, text[-3000:])
        self.assertEqual(STATE['node'].log_problems(text), [])


if __name__ == '__main__':
    unittest.main()
