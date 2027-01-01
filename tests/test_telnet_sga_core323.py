"""
KOORDINATION>CORE-323 (live): after a login with 'echo_off' SUPPRESS-GO-AHEAD stayed on. The server took only
ECHO back (IAC WONT ECHO), the client stayed in character mode, echoed itself and showed CR and DEL as ^M/^?.
Now the end of the hidden password takes both back (IAC WONT ECHO, IAC WONT SGA): the client's line mode again.

Wire tests with a fake client over real TCP (TelnetServer of tests/test_telnet_port.py, FakePort):
  - the option order after the password, no answer loop when the client says DONT;
  - a client that keeps SGA (asks DO SGA again, sends character by character with DEL/BS) still works: the
    line editor of the Telnet input takes DEL/BS as the backspace, the command is right;
  - in binary mode (RFC 856) DEL goes into the link unchanged.
Calls MD<n>xxx, 127.0.0.1 only.
"""
import cli  # noqa: F401
import unittest
from types import SimpleNamespace

from ax25.ax25_ports.telnet import telnet_auth
from ax25.ax25_ports.telnet.telnet_proto import IAC, WILL, WONT, DO, DONT, OPT_ECHO, OPT_SGA, OPT_BINARY
import test_telnet_port as T

USER, PW = 'MD4SGA', 'testpw4'
HIDE = bytes((IAC, WILL, OPT_ECHO, IAC, WILL, OPT_SGA))
SHOW = bytes((IAC, WONT, OPT_ECHO, IAC, WONT, OPT_SGA))


class _UserDB(T.FakeUserDB):
    def __init__(self):
        super().__init__()
        self.db[USER] = SimpleNamespace(telnet_access='password', blocked=False,
                                        telnet_pw_hash=telnet_auth.hash_password(PW, iterations=1000))


class TestSgaAfterLogin(unittest.TestCase):
    # the helpers of the server tests, without running those tests again here
    setUp = T.TestTelnetServer.setUp
    tearDown = T.TestTelnetServer.tearDown
    client = T.TestTelnetServer.client
    wait = T.TestTelnetServer.wait

    def start(self, **cfg):
        self.port = T.FakePort(**cfg)
        self.server = T.TelnetServer(self.port, user_db=_UserDB(), access_log=self.log,
                                     security=T.TelnetSecurity(9, self.port.telnet_cfg, get_security=lambda: None,
                                                               probe=T.fallback_probe))
        self.server.start()
        return self.server.local_addr

    def login(self, accept=True):
        self.start(echo_off=True)
        c = self.client()
        c.read_until(b'Call: ')
        c.send(USER.encode() + b'\r\n')
        data = c.read_until(b'Password: ')
        self.assertIn(HIDE, data)
        if accept:
            c.send(bytes((IAC, DO, OPT_ECHO, IAC, DO, OPT_SGA)))
        c.send(PW.encode() + b'\r\n')
        data = c.read_until(b'MD1NOD> ')
        self.assertIsNotNone(data, 'logged in')
        return c, data

    def test_both_back_after_the_password(self):
        c, data = self.login()
        self.assertIn(SHOW, data, 'WONT ECHO and WONT SGA before the node prompt')
        self.assertLess(data.index(SHOW), data.index(b'Welcome'))
        c.send(bytes((IAC, DONT, OPT_ECHO, IAC, DONT, OPT_SGA)) + b'MH\r\n')
        self.assertTrue(self.wait(lambda: self.port.inputs == [b'MH\r']), self.port.inputs)
        c.send(b'BYE\r\n')
        rest = c.read_until(b'73\r\n')
        self.assertIsNotNone(rest)
        self.assertNotIn(bytes((IAC,)), rest, 'the DONT is not answered again (RFC 854 loop rule)')

    def test_client_keeps_sga_and_types_char_by_char(self):
        c, _data = self.login()
        c.send(bytes((IAC, DO, OPT_SGA)))         # a client that does not take SGA back (asks again)
        for byte in b'MX\x7fH\r\x00':              # character mode: DEL as the backspace, CR NUL
            c.send(bytes((byte,)))
        self.assertTrue(self.wait(lambda: self.port.inputs == [b'MH\r']), self.port.inputs)
        for byte in b'ROX\x08UTES\r\x00':          # BS the same
            c.send(bytes((byte,)))
        self.assertTrue(self.wait(lambda: self.port.inputs == [b'MH\r', b'ROUTES\r']), self.port.inputs)
        c.send(b'BYE\r\n')
        rest = c.read_until(b'73\r\n')
        self.assertIsNotNone(rest)
        # TN83-1 (CORE-326): the DO is a request, refused once more with WONT SGA; no loop
        self.assertEqual(rest.count(bytes((IAC,))), 1, rest)
        self.assertIn(bytes((IAC, WONT, OPT_SGA)), rest)

    def test_client_without_telnet_answers(self):
        """ a client that answers no option at all (nc-like after the WILLs) logs in and edits the same """
        c, data = self.login(accept=False)
        self.assertIn(SHOW, data)
        c.send(b'MHX\x7f\r\n')
        self.assertTrue(self.wait(lambda: self.port.inputs == [b'MH\r']), self.port.inputs)

    def test_binary_mode_keeps_del(self):
        c, _data = self.login()
        c.send(bytes((IAC, WILL, OPT_BINARY)))
        self.assertIsNotNone(c.read_until(bytes((IAC, DO, OPT_BINARY))))
        c.send(b'A\x7fB\x08')
        self.assertTrue(self.wait(lambda: b''.join(self.port.inputs) == b'A\x7fB\x08'), self.port.inputs)


if __name__ == '__main__':
    unittest.main()
