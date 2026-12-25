"""
Self-tests of the pure helpers and fakes of tests/nntp_spec_fakes.py - they run now, without the NNTP server.
"""
import socket
import threading
import unittest

from tests import nntp_spec_fakes as F


class HelpersTest(unittest.TestCase):
    def test_constants(self):
        self.assertEqual(F.SERVICE, 'nntp')
        self.assertEqual(F.AUTH_FAILED_LINE, b'481 authentication failed')
        self.assertTrue(all(10093 < p < 65536 for p in F.PORT_POOL))
        from tests import pop3_spec_fakes as P
        self.assertFalse(set(F.PORT_POOL) & set(P.PORT_POOL), 'NNTP and POP3 test ports overlap')
        self.assertEqual(F.nntp_cfg()['on'], True)
        self.assertEqual(F.nntp_cfg(port=10900)['port'], 10900)

    def test_names(self):
        self.assertEqual(F.group_name('AMSAT'), 'bbs.amsat')
        self.assertEqual(F.message_id('4711_MD2BBS'), '<4711_MD2BBS@MD1BOX.popt.invalid>')
        self.assertTrue(F.RUBRIC_RE.match('AMSAT'))
        self.assertFalse(F.RUBRIC_RE.match('TOOLONGRUB'))
        self.assertFalse(F.RUBRIC_RE.match('AM-SAT'))

    def test_take_block(self):
        first, body, rest = F.take_block([b'224 ok', b'..x', b'y', b'.', b'205'])
        self.assertEqual((first, body, rest), (b'224 ok', [b'.x', b'y'], [b'205']))
        with self.assertRaises(ValueError):
            F.take_block([b'224 ok', b'x'])

    def test_overview_and_active(self):
        self.assertEqual(len(F.over_fields(b'1\ta\tb\tc\td\t\t5\t1\tXref: X g:1')), 9)
        self.assertEqual(F.active_groups([b'bbs.amsat 12 3 n', b'junk']), {'bbs.amsat': (12, 3, b'n')})

    def test_capa_words(self):
        words = F.capa_words([b'VERSION 2', b'READER', b'AUTHINFO USER', b'LIST ACTIVE NEWSGROUPS'])
        self.assertIn('AUTHINFO USER', words)
        self.assertIn('LIST NEWSGROUPS', words)
        self.assertNotIn('STARTTLS', words)

    def test_free_port(self):
        a, b = F.free_port(), F.free_port()
        self.assertNotEqual(a, b)
        self.assertIn(a, F.PORT_POOL)


class BulletinRowsTest(unittest.TestCase):
    def test_add_and_flag(self):
        db = F.make_bbs_db()
        m = F.add_bulletin(db, '1_MD2BBS', rubric='AMSAT')
        row = F.P.pn_row(db, '1_MD2BBS')
        self.assertEqual((row['MSGID'], row['typ'], row['to_call'], row['to_bbs']), (m, 'B', 'AMSAT', 'WW'))
        F.set_flag(db, '1_MD2BBS', 'DL')
        self.assertEqual(F.P.pn_row(db, '1_MD2BBS')['flag'], 'DL')
        self.assertEqual(len(F.all_rows(db)), 1)


class ClientTest(unittest.TestCase):
    """ the own client of item 24 against a scripted fake server on a pool port """

    def test_client_against_script(self):
        port = F.free_port()
        srv = socket.socket()
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(('127.0.0.1', port))
        srv.listen(1)
        self.addCleanup(srv.close)

        def serve():
            conn, _a = srv.accept()
            with conn:
                f = conn.makefile('rb')
                conn.sendall(b'201 ready\r\n')
                answers = {b'AUTHINFO USER': b'381 pw\r\n', b'AUTHINFO PASS': b'281 ok\r\n',
                           b'OVER': b'224 ov\r\n1\ta\r\n..dot\r\n.\r\n', b'GROUP': b'211 1 1 1 bbs.amsat\r\n',
                           b'QUIT': b'205 bye\r\n'}
                for line in f:
                    for key, ans in answers.items():
                        if line.startswith(key):
                            conn.sendall(ans)
                            break
                    if line.startswith(b'QUIT'):
                        return
        t = threading.Thread(target=serve, daemon=True)
        t.start()
        c = F.Client(port)
        self.addCleanup(c.close)
        self.assertEqual(c.greeting, b'201 ready')
        self.assertEqual(c.login(), b'281 ok')
        self.assertEqual(c.cmd('GROUP bbs.amsat'), b'211 1 1 1 bbs.amsat')
        first, body = c.block('OVER 1-')
        self.assertEqual((first, body), (b'224 ov', [b'1\ta', b'.dot']))
        self.assertEqual(c.cmd('QUIT'), b'205 bye')
        t.join(5)


if __name__ == '__main__':
    unittest.main()
