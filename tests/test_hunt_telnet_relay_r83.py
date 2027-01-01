"""
R83 hunt, Telnet port (KOORDINATION>TESTWACHE-234), part 3 of 3: input passed on over the node.
Written BLIND against the fix of DEV-Core (only RFC 854, doc/protokolle/telnet_login.md, doc/protokolle/zeilenende.md).

Two headless instances on loopback: A (MD1NOD, NODE, AXIP port 0 + Telnet port) and B (MD2NOD, NODE, AXIP),
linked over AXIP. A Telnet user logs in on A and connects on with 'C MD2NOD 0'; then the same cases as part 2
(tests/hunt_telnet_r83_lib.CASES) are typed, line-wise and byte-wise. B's command log shows what arrived at B:
the control bytes of the Telnet line (DEL, BS, ESC, ^C, ^D, NUL, CR NUL, IAC ...) must not be passed on raw.

    hard: B got the expected command(s), one prompt of B per line end (+1 for an empty line), nothing comes back
    as echo, the session answers; neither log has an error (last test).

Start:  suite.sh -v tests.test_hunt_telnet_relay_r83
"""
import unittest

from tests import hunt_telnet_r83_lib as lib
from tests.log_assert import assert_no_logs

NODE_A, NODE_B = 'MD1NOD', 'MD2NOD'
POOLS = {'line': ['MD3TRA', 'MD3TRB', 'MD3TRC'], 'byte': ['MD3TRD', 'MD3TRE', 'MD3TRF']}
STATE = {}
CONNECT_WAIT_S = 30


def _password(call) -> str:
    return 'Hunt-Tn83-Rl-%s' % call[-2:]


def setUpModule():
    axip_a, axip_b, tcp = lib.free_ports(3, block=2)
    a, b = lib.Instance(NODE_A), lib.Instance(NODE_B)
    try:
        a.setup_node(axip_a, alias='TNA')
        a.link(NODE_B, axip_b)
        a.add_telnet(tcp, echo_off=True, guest_login=False)
        for mode in ('line', 'byte'):
            for call in POOLS[mode]:
                a.set_password(call, _password(call))
        b.setup_node(axip_b, alias='TNB')
        b.link(NODE_A, axip_a)
        a.start()
        b.start()
        lib.wait_port(tcp, [a, b])
    except Exception:
        a.cleanup()
        b.cleanup()
        raise
    STATE.update(a=a, b=b, tcp=tcp, results={})


def tearDownModule():
    for key in ('a', 'b'):
        if key in STATE:
            STATE[key].cleanup()


def connect_b(client):
    """ C from the Telnet session on A to B; waits for B's prompt """
    p0 = len(client.data)
    client.line(b'C %s 0' % NODE_B.encode())
    client.read_until(b'Connected to ' + NODE_B.encode(), p0, wait_s=CONNECT_WAIT_S)
    client.read_until(lib.PROMPT % NODE_B.encode(), p0, wait_s=CONNECT_WAIT_S)
    client.pump(0.5)


class RelayBase(lib.CaseChecks, unittest.TestCase):
    profile = None

    def setUp(self):
        if 'a' not in STATE:
            self.skipTest('no instances')

    def case_result(self, name):
        results = STATE['results']
        if self.mode not in results:
            with assert_no_logs(self, 'PoPT', level='WARNING'):
                results[self.mode] = lib.run_cases(STATE['b'], STATE['tcp'], self.profile, POOLS[self.mode],
                                                   _password, NODE_A, NODE_B, enter_fn=connect_b)
        return results[self.mode][name]


class TestRelayLineClient(RelayBase):
    mode, profile = 'relay-line', lib.LineClient


class TestRelayByteClient(RelayBase):
    mode, profile = 'relay-byte', lib.ByteClient


POOLS['relay-line'], POOLS['relay-byte'] = POOLS['line'], POOLS['byte']
lib.add_case_tests(TestRelayLineClient, TestRelayByteClient)


class TestZZLog(unittest.TestCase):
    """ last: both instances stop cleanly, no error in their logs """

    def test_log_clean(self):
        if 'a' not in STATE:
            self.skipTest('no instances')
        for key in ('a', 'b'):
            inst = STATE[key]
            rc, text = inst.stop()
            self.assertEqual(rc, 0, '%s: %s' % (inst.call, text[-3000:]))
            self.assertEqual(inst.log_problems(text), [], inst.call)


if __name__ == '__main__':
    unittest.main()
