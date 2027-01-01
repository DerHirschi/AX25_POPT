"""
R83 hunt, Telnet port (KOORDINATION>TESTWACHE-234), part 1 of 3: option sequences of real clients and the login.

Live find of the user: after the login the Telnet client shows ^M and ^? as echo, Backspace ends up in the command.
Cause known to the coordinator: with echo_off the server sends WILL ECHO + WILL SGA at the password, afterwards
only WONT ECHO; SGA stays on, so a Linux telnet stays in character mode with local echo. Written BLIND against the
fix of DEV-Core, from RFC 854/857/858 and doc/protokolle/telnet_login.md only.

Each client profile (tests/hunt_telnet_r83_lib.py) logs in once on a real Telnet port of a headless instance
(echo_off and guest_login on), types an unknown word with one Backspace of its own kind and its own Enter, then MH.

    hard:   login works, the password never comes back, ECHO is off after the login, the command arrives edited
            (command log), nothing comes back as echo (no ^M/^?/^H, CR only in CR LF), unknown options refused,
            no option loop, the session answers, no error in the log
    TELNET-SGA (fixed by CORE-323, 0296fa7ce): SGA is taken back after the login - a hard check

Start:  suite.sh -v tests.test_hunt_telnet_client_r83
"""
import time
import unittest

from tests import hunt_telnet_r83_lib as lib
from tests.log_assert import assert_no_logs

NODE = 'MD1NOD'
PASSWORD = 'Hunt-Tn83-Pw-%d'
CALLS = {p.name: 'MD3TN%s' % chr(ord('A') + i) for i, p in enumerate(lib.PROFILES)}
GUEST = 'MD4TNG'
EDIT_CALL, EDIT_PW = 'MD3TNX', 'Hunt-Tn83-Edit-9'


def _pw(name) -> str:
    return PASSWORD % (sorted(CALLS).index(name) + 1)


EXTRA = {'MD3TNY': 'Hunt-Tn83-Pw-Y1', 'MD3TNZ': 'Hunt-Tn83-Pw-Z1', 'MD3TNV': 'Hunt-Tn83-Pw-V1',
         'MD3TNW': 'Hunt-Tn83-Pw-W1'}
NODE_INST = {}


def setUpModule():
    axip, tcp = lib.free_ports(2, block=0)
    inst = lib.Instance(NODE)
    try:
        inst.setup_node(axip)
        inst.add_telnet(tcp, echo_off=True, guest_login=True)
        for name, call in CALLS.items():
            inst.set_password(call, _pw(name))
        inst.set_password(EDIT_CALL, EDIT_PW)
        for call, pw in EXTRA.items():
            inst.set_password(call, pw)
        inst.start()
        lib.wait_port(tcp, [inst])
    except Exception:
        inst.cleanup()
        raise
    NODE_INST.update(node=inst, tcp=tcp, sessions={})


def tearDownModule():
    if 'node' in NODE_INST:
        NODE_INST['node'].cleanup()


class TelnetClientsBase(unittest.TestCase):

    def setUp(self):
        if 'node' not in NODE_INST:
            self.skipTest('no instance')
        self.node, self.tcp, self.sessions = NODE_INST['node'], NODE_INST['tcp'], NODE_INST['sessions']
        if not self.node.alive():
            self.fail('instance not running: %s' % self.node.stop()[1][-2000:])

    # ------------------------------------------------------------------------------------------ one session
    def session(self, profile_cls):
        """ login + one edited unknown word + MH with this client profile; cached per profile """
        name = profile_cls.name
        if name not in self.sessions:
            self.sessions[name] = self._run(profile_cls())
        res = self.sessions[name]
        if 'error' in res:
            self.fail(res['error'])
        return res

    def _run(self, profile):
        call, pw = CALLS[profile.name], _pw(profile.name)
        res = {'call': call, 'pw': pw}
        client = lib.Client(self.tcp, profile)
        try:
            with assert_no_logs(self, 'PoPT', level='WARNING'):
                start = lib.login(client, call, pw, NODE)
                res['pw_at'], res['start'] = client.pw_at, start
                res['neg_login_end'] = client.neg_from(client.pw_at)
                res['echo_after_login'] = client.server_state(lib.ECHO)
                res['sga_after_login'] = client.server_state(lib.SGA)
                # an unknown word with one wrong letter taken back by the client's own Backspace
                before = len(self.node.cmds(call))
                p0 = len(client.data)
                client.line(b'QZCL' + b'K' + profile.backspace)
                client.read_until(lib.PROMPT % NODE.encode(), p0)
                p1 = len(client.data)
                client.line(b'MH')
                client.read_until(lib.PROMPT % NODE.encode(), p1)
                client.pump(lib.QUIET_S)
                res['cmds'] = self.node.cmds(call)[before:]
                res['out'] = client.out_problems(start)
                res['after'] = bytes(client.data[start:])
                res['raw'] = bytes(client.raw)
                res['neg_all'] = client.neg_from(0)
                res['sga_end'] = client.server_state(lib.SGA)
                res['echo_end'] = client.server_state(lib.ECHO)
                res['closed'] = client.closed
        except AssertionError as ex:
            res['error'] = '%s: %s\nraw: %r' % (profile.name, ex, bytes(client.raw)[-800:])
        finally:
            client.close()
        return res

    def session_or_skip(self, profile_cls):
        try:
            return self.session(profile_cls)
        except AssertionError as ex:
            self.skipTest('session failed: %s' % str(ex)[:200])

    # ------------------------------------------------------------------------------------------ checks
    def check_session(self, profile_cls):
        res = self.session(profile_cls)
        name = profile_cls.name
        self.assertNotIn(res['pw'].encode(), res['raw'], '%s: password echoed' % name)
        self.assertFalse(res['echo_after_login'], '%s: ECHO still on after the login: %r' % (name, res['neg_all']))
        self.assertEqual(res['cmds'], ['QZCL', 'MH'], '%s: command arrived unedited/with control bytes' % name)
        self.assertEqual(res['out'], [], '%s: control bytes / echo came back: %r' % (name, res['after'][-400:]))
        self.assertNotIn(b'QZCL', res['after'], '%s: typed text echoed' % name)
        self.assertFalse(res['closed'], '%s: session closed' % name)
        self.check_no_loop(name, res['neg_all'])

    def check_no_loop(self, name, neg):
        """ loop rule (RFC 854): the server says each word about an option at most a few times """
        counts = {}
        for word in neg:
            counts[word] = counts.get(word, 0) + 1
        loops = {'%s %d' % w: n for w, n in counts.items() if n > 2}
        self.assertEqual(loops, {}, '%s: option loop: %r' % (name, neg))

    def check_sga(self, profile_cls):
        """ only the SGA word; a broken session is the hard test's failure, here a skip (not an 'expected failure') """
        res = self.sessions.get(profile_cls.name) or self.session_or_skip(profile_cls)
        if 'error' in res:
            self.skipTest('session failed, see test_%s' % profile_cls.name.replace('-', '_'))
        self.assertFalse(res['sga_end'], '%s: SGA still on after the login (client stays in character mode): '
                                         'words after the password %r' % (profile_cls.name, res['neg_login_end']))


class TestClientProfiles(TelnetClientsBase):
    """ one test per profile for the hard part, one per profile for SGA """

    def test_linux_char(self):
        self.check_session(lib.LinuxChar)

    def test_linux_char_sga_taken_back(self):
        """ TELNET-SGA (CORE-323) """
        self.check_sga(lib.LinuxChar)

    def test_linux_line(self):
        self.check_session(lib.LinuxLine)
        res = self.session(lib.LinuxLine)
        self.assertIn(('DONT', lib.LINEMODE), res['neg_all'], 'LINEMODE not refused')

    def test_linux_line_sga_off(self):
        """ the client refused SGA itself: it stays off, no second WILL SGA """
        self.check_sga(lib.LinuxLine)
        res = self.session(lib.LinuxLine)
        self.assertLessEqual(res['neg_all'].count(('WILL', lib.SGA)), 1, res['neg_all'])

    def test_netcat(self):
        self.check_session(lib.Netcat)

    def test_sga_keep(self):
        self.check_session(lib.SgaKeep)
        res = self.session(lib.SgaKeep)
        self.assertLessEqual(res['neg_all'].count(('WONT', lib.SGA)), 1, 'WONT SGA repeated: %r' % res['neg_all'])

    def test_sga_keep_sga_taken_back(self):
        """ TELNET-SGA (CORE-323): the server says WONT SGA once, even if the client never acknowledges it """
        self.check_sga(lib.SgaKeep)

    def test_cross(self):
        self.check_session(lib.Cross)

    def test_cross_sga_taken_back(self):
        """ TELNET-SGA (CORE-323) """
        self.check_sga(lib.Cross)

    def test_windows(self):
        self.check_session(lib.Windows)
        res = self.session(lib.Windows)
        for opt in (lib.TTYPE, lib.NAWS):
            self.assertIn(('DONT', opt), res['neg_all'], 'option %d not refused' % opt)

    def test_windows_sga_taken_back(self):
        """ TELNET-SGA (CORE-323) """
        self.check_sga(lib.Windows)

    def test_putty(self):
        self.check_session(lib.Putty)
        res = self.session(lib.Putty)
        for opt in (lib.NAWS, lib.TSPEED, lib.TTYPE, lib.NEW_ENVIRON):
            self.assertIn(('DONT', opt), res['neg_all'], 'option %d not refused' % opt)

    def test_putty_sga_taken_back(self):
        """ TELNET-SGA (CORE-323) """
        self.check_sga(lib.Putty)


class TestLoginAndOptionsAfter(TelnetClientsBase):
    """ guest login, editing in the login lines, option words after the login """

    def test_guest_gets_no_echo_offer(self):
        """ guest: no password prompt, so no WILL ECHO/SGA at all; input edited; nothing echoed """
        client = lib.Client(self.tcp, lib.LinuxChar())
        self.addCleanup(client.close)
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            start = lib.login(client, GUEST, None, NODE)
            self.assertNotIn(b'Password', bytes(client.data))
            self.assertNotIn(('WILL', lib.ECHO), client.neg_from(0))
            self.assertNotIn(('WILL', lib.SGA), client.neg_from(0))
            p0 = len(client.data)
            client.line(b'QZGS\x7f\x7fGT')
            client.read_until(lib.PROMPT % NODE.encode(), p0)
            client.pump(0.5)
        self.assertEqual(self.node.cmds(GUEST)[-1:], ['QZGT'])
        self.assertEqual(client.out_problems(start), [])
        self.assertFalse(client.server_state(lib.ECHO))
        self.assertFalse(client.server_state(lib.SGA))

    def test_editing_in_call_and_password_line(self):
        """ BS/DEL in the Call: and Password: lines (doc 2.3: BS and DEL delete the last byte) """
        client = lib.Client(self.tcp, lib.LinuxChar())
        self.addCleanup(client.close)
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            lib.login(client, EDIT_CALL, None, NODE, call_line=EDIT_CALL.encode() + b'Q\x7f',
                      password_line=EDIT_PW[:-1].encode() + b'X\x08' + EDIT_PW[-1:].encode())
        self.assertNotIn(EDIT_PW.encode(), bytes(client.raw))
        self.assertNotIn(EDIT_PW[:-1].encode(), bytes(client.raw))
        self.assertFalse(client.server_state(lib.ECHO))

    def test_do_echo_after_login_is_answered(self):
        """ RFC 854: after the login ECHO is off; a DO ECHO from the client is a request and gets WILL or WONT
        (no answer leaves the client not knowing who echoes). Then DONT ECHO brings it back to off. """
        client = lib.Client(self.tcp, lib.SgaKeep())
        self.addCleanup(client.close)
        start = lib.login(client, 'MD3TNZ', EXTRA['MD3TNZ'], NODE)
        n0 = len(client.neg)
        client.sock.sendall(lib.iac(lib.DO, lib.ECHO))
        client.pump(2.0)
        words = [(lib.NAMES[c], o) for _p, c, o in client.neg[n0:] if o == lib.ECHO]
        self.assertTrue(words in ([('WILL', lib.ECHO)], [('WONT', lib.ECHO)]),
                        'DO ECHO after the login: answer %r' % words)
        client.sock.sendall(lib.iac(lib.DONT, lib.ECHO))
        p0 = len(client.data)
        client.line(b'QZDE')
        client.read_until(lib.PROMPT % NODE.encode(), p0)
        client.pump(0.5)
        self.assertEqual(client.out_problems(start), [])
        self.assertNotIn(b'QZDE', bytes(client.data[start:]))

    def echo_answers(self, client, n0):
        return [(lib.NAMES[c], o) for _p, c, o in client.neg[n0:] if o == lib.ECHO]

    def test_do_dont_do_gets_wont_again(self):
        """ TN83-1, decision of the coordination: a DO after a DONT is a new request and gets a WONT again """
        client = lib.Client(self.tcp, lib.SgaKeep())
        self.addCleanup(client.close)
        lib.login(client, 'MD3TNV', EXTRA['MD3TNV'], NODE)
        n0 = len(client.neg)
        for word in (lib.DO, lib.DONT, lib.DO):
            client.sock.sendall(lib.iac(word, lib.ECHO))
            client.pump(0.8)
        self.assertEqual(self.echo_answers(client, n0), [('WONT', lib.ECHO)] * 2,
                         'DO, DONT, DO ECHO after the login')

    def test_do_dont_ping_pong_bounded_then_answered_again(self):
        """ TN83-1: a fast DO/DONT ping-pong gets at most ~3 answers per option in 10 s (at least 1; 4 words with the DONT), the session
        goes on; after the window a DO is answered again """
        client = lib.Client(self.tcp, lib.SgaKeep())
        self.addCleanup(client.close)
        start = lib.login(client, 'MD3TNW', EXTRA['MD3TNW'], NODE)
        n0 = len(client.neg)
        t0 = time.monotonic()
        for _ in range(20):
            client.sock.sendall(lib.iac(lib.DO, lib.ECHO) + lib.iac(lib.DONT, lib.ECHO))
            client.pump(0.05)
        client.pump(1.0)
        answers = self.echo_answers(client, n0)
        self.assertGreaterEqual(len(answers), 1, 'no answer at all to the ping-pong')
        # bound of Core (CORE-335): 12 bytes = 3 WONT + 1 DONT per option - bounded, no answer per flip
        self.assertLessEqual(len(answers), 4, 'ping-pong not bounded: %d answers %r' % (len(answers), answers))
        p0 = len(client.data)
        client.line(b'QZPP')
        client.read_until(lib.PROMPT % NODE.encode(), p0)
        left = 10.5 - (time.monotonic() - t0)
        if left > 0:
            client.pump(left)
        n1 = len(client.neg)
        client.sock.sendall(lib.iac(lib.DO, lib.ECHO))
        client.pump(2.0)
        self.assertEqual(self.echo_answers(client, n1), [('WONT', lib.ECHO)], 'DO after the 10 s window')
        self.assertEqual(client.out_problems(start), [])

    def test_sga_words_after_login_no_loop(self):
        """ DO SGA / DONT SGA / DO SGA crossing after the login: each change answered once, session alive """
        client = lib.Client(self.tcp, lib.LinuxChar())
        self.addCleanup(client.close)
        start = lib.login(client, 'MD3TNY', EXTRA['MD3TNY'], NODE)
        n0 = len(client.neg)
        for word in (lib.DO, lib.DO, lib.DONT, lib.DONT, lib.DO):
            client.sock.sendall(lib.iac(word, lib.SGA))
            client.pump(0.3)
        client.pump(1.5)
        words = [(lib.NAMES[c], o) for _p, c, o in client.neg[n0:] if o == lib.SGA]
        self.assertLessEqual(len(words), 3, 'SGA answers after 5 client words: %r' % words)
        p0 = len(client.data)
        client.line(b'QZSG')
        client.read_until(lib.PROMPT % NODE.encode(), p0)
        client.pump(0.5)
        self.assertEqual(client.out_problems(start), [])


class TestZZLog(TelnetClientsBase):
    """ last: the instance stops cleanly and its log has no error (and no Telnet warning) """

    def test_log_clean(self):
        rc, text = self.node.stop()
        self.assertEqual(rc, 0, text[-3000:])
        self.assertEqual(self.node.log_problems(text), [])


if __name__ == '__main__':
    unittest.main()
