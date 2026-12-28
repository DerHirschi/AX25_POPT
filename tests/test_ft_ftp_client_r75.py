"""PRIO 148 (doc/protokolle/ftp_ipoax25.md §13): the PoPT FTP client with real sockets on 127.0.0.1 - against the
PoPT server (the set-up of test_ft_ftp_server_r75) and against a small foreign peer made of the standard library
(no PoPT-H1, PASV with a foreign address, replies over several lines)."""
import os
import socket
import socketserver
import threading
import time
import unittest
from unittest import mock

from ax25.ax25_ft.ftp import ftp_client, ftp_server
from ax25.ax25_ft.ftp.ftp_client import FtpClient, FtpError
from ax25.ax25_ft.ftp.ftp_limits import Budget
from test_ft_ftp_server_r75 import HOST, SECRET, Base, Clock, free_port


class Held:
    def __init__(self, log, port):
        self.log, self.port = log, port

    def release(self):
        self.log.append(('release', self.port))


class PortBook:
    """ stands for ip_servers.client_port of DEV-Core """

    def __init__(self):
        self.log = []

    def __call__(self, owner, ip, port):
        p = free_port()
        self.log.append(('take', owner, ip, port, p))
        return Held(self.log, p)


class WithServer(Base):
    def setUp(self):
        super().setUp()
        self.dl = os.path.join(self.tmp, 'dl')
        os.makedirs(self.dl)
        self.book = PortBook()

    def make(self, **kw):
        kw.setdefault('call', 'MD1ABC')
        kw.setdefault('secret', SECRET)
        kw.setdefault('client_port', self.book)
        kw.setdefault('clock', self.clock)
        cl = FtpClient(HOST, self.port, timeout=10, **kw)
        self.addCleanup(cl.close)
        cl.connect()
        return cl


class TestLogin(WithServer):
    def test_challenge_login(self):
        cl = self.make()
        self.assertEqual(cl.login(), 'h1')
        self.assertIn(('ftp', 'login', ), [(a[0], a[1]) for a in self.sec.audits])
        self.assertEqual(cl.pwd(), '/')

    def test_no_challenge_no_code(self):
        """ SECURITY>FILETRANSFER-33 SOLL 1: without H1 nothing of the secret is sent - unless allowed per peer """
        cl = self.make()
        with mock.patch.object(ftp_client.ftp_auth, 'h1_nonce_of', return_value=''), \
                mock.patch.object(ftp_client.ftp_auth, 'hotp', side_effect=AssertionError('no code')):
            with self.assertRaises(FtpError) as cm:
                cl.login()
        self.assertEqual(cm.exception.text, ftp_client.NO_CHALLENGE)
        self.assertEqual(cl.login_kind, '')

    def test_code_when_allowed_for_this_peer(self):
        cl = self.make(code_without_challenge=True)
        with mock.patch.object(ftp_client.ftp_auth, 'h1_nonce_of', return_value=''):
            self.assertEqual(cl.login(), 'code')

    def test_anonymous_without_secret(self):
        cl = self.make(secret=None)
        self.assertEqual(cl.login(), 'anonymous')

    def test_wrong_secret_is_530(self):
        cl = self.make(secret=b'not-the-secret-12345')
        with self.assertRaises(FtpError) as cm:
            cl.login()
        self.assertEqual(cm.exception.code, 530)

    def test_ports_are_reserved_and_given_back(self):
        cl = self.make()
        cl.login()
        cl.listing()
        takes = [e for e in self.book.log if e[0] == 'take']
        self.assertEqual(takes[0][1:4], ('ftp', HOST, self.port))
        self.assertIn(takes[1][3], self.pasv, 'the data port is reserved for the data connection only')
        self.assertIn(('release', takes[1][4]), self.book.log, 'given back after the listing')
        cl.quit()
        self.assertIn(('release', takes[0][4]), self.book.log)

    def test_without_client_port_a_free_port_and_a_note(self):
        cl = self.make(client_port=False)
        cl.login()
        self.assertEqual(cl.port_note, 'free_port')


class TestTransfers(WithServer):
    def test_listing_and_get(self):
        cl = self.make()
        cl.login()
        names = {e.name: e for e in cl.listing()}
        self.assertTrue(names['docs'].is_dir)
        self.assertEqual(names['big.bin'].size, len(self.data))
        seen = []
        res = cl.retr('big.bin', self.dl, progress=lambda d, t: seen.append((d, t)))
        self.assertTrue(res.ok, res)
        with open(res.path, 'rb') as fh:
            self.assertEqual(fh.read(), self.data)
        self.assertEqual(seen[-1], (len(self.data), len(self.data)))
        self.assertFalse(os.path.exists(os.path.join(self.dl, 'big.bin' + ftp_client.PART)))
        res2 = cl.retr('big.bin', self.dl)
        self.assertTrue(res2.path.endswith('big_1.bin'), 'an existing name is never overwritten')

    def test_budget_426_then_resume(self):
        mono = Clock()
        self.server.budget = Budget(mono)
        self.cfg['ftp_call_kb_per_hour'] = 10
        cl = self.make()
        cl.login()
        res = cl.retr('big.bin', self.dl)
        self.assertFalse(res.ok)
        self.assertEqual(res.code, 426)
        self.assertEqual(os.path.getsize(res.path), 10240, 'the .part stays for REST')
        mono.t += 3601
        res = cl.retr('big.bin', self.dl)
        self.assertTrue(res.ok, res)
        with open(res.path, 'rb') as fh:
            self.assertEqual(fh.read(), self.data)

    def test_put_into_upload(self):
        src = os.path.join(self.tmp, 'mine.txt')
        with open(src, 'wb') as fh:
            fh.write(b'hello radio\n' * 50)
        cl = self.make()
        cl.login()
        res = cl.stor(src, '/UPLOAD/mine.txt')
        self.assertTrue(res.ok, res)
        self.assertIn('UPLOAD', res.text)
        with self.assertRaises(FtpError) as cm:
            cl.stor(src, '/docs/mine.txt')
        self.assertEqual(cm.exception.code, 553)

    def test_abort_keeps_the_control_connection(self):
        slow = ftp_server._aborted

        def aborted(conn):
            time.sleep(0.05)
            return slow(conn)
        p = mock.patch.object(ftp_server, '_aborted', aborted)
        p.start()
        self.addCleanup(p.stop)
        cl = self.make()
        cl.login()
        started = threading.Event()

        def progress(done, total):
            started.set()
        timer = threading.Thread(target=lambda: (started.wait(5), cl.abort()))
        timer.start()
        res = cl.retr('big.bin', self.dl, progress=progress)
        timer.join()
        self.assertFalse(res.ok)
        self.assertIn(res.code, (426, 226))
        self.assertEqual(cl.pwd(), '/', 'the replies are in step after ABOR')

    def test_largest_file_of_the_client(self):
        cl = self.make(max_kb=5)
        cl.login()
        res = cl.retr('big.bin', self.dl)
        self.assertEqual((res.ok, res.code), (False, 552))
        self.assertEqual(os.listdir(self.dl), [])


class TestPortInUse(WithServer):
    """ 13.2: a client port of the core that is still in use (TIME_WAIT towards the same end, here a listener)
        is kept aside, the next one is tried, and the spoiled one is given back """

    def test_next_port_then_the_spoiled_one_back(self):
        busy = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.addCleanup(busy.close)
        busy.bind((HOST, 0))
        busy.listen(1)
        taken = busy.getsockname()[1]
        book = self.book
        first = []

        def client_port(owner, ip, port):
            if not first:
                first.append(taken)
                book.log.append(('take', owner, ip, port, taken))
                return Held(book.log, taken)
            return book(owner, ip, port)
        cl = self.make(client_port=client_port, source_ip=HOST)
        self.assertEqual(cl.login(), 'h1')
        self.assertIn(('release', taken), book.log, 'the spoiled port given back at once')
        takes = [e for e in book.log if e[0] == 'take']
        self.assertEqual(len(takes), 2)

    def test_gives_up_after_the_tries(self):
        busy = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.addCleanup(busy.close)
        busy.bind((HOST, 0))
        busy.listen(1)
        taken = busy.getsockname()[1]
        log = []
        with self.assertRaises(OSError):
            self.make(client_port=lambda o, i, p: (log.append('take'), Held(log, taken))[1], source_ip=HOST)
        self.assertEqual(log.count('take'), ftp_client.PORT_TRIES)
        self.assertEqual(log.count(('release', taken)), ftp_client.PORT_TRIES, 'all given back')


def _core_client_port():
    try:
        from core.routing.ip import ip_servers
    except Exception:       # noqa: BLE001  no Core helper in this tree: the test is skipped
        return None
    return getattr(ip_servers, 'client_port', None)


@unittest.skipIf(_core_client_port() is None, 'needs ip_servers.client_port of DEV-Core (CORE-5)')
class TestRealClientPort(WithServer):
    """ CORE-5: the core's fixed client ports - the connection before on the same port sits in TIME_WAIT, so every
        socket bound to one sets SO_REUSEADDR (set_listen_reuse); two rounds in a row, all ports given back """

    def test_many_transfers_on_the_core_ports(self):
        from core.routing.ip import ip_servers
        src = os.path.join(self.tmp, 'mine.txt')
        with open(src, 'wb') as fh:
            fh.write(b'x' * 3000)
        for round_ in range(2):
            cl = self._make_when_free(client_port=ip_servers.client_port, source_ip=HOST)
            cl.login()
            for i in range(4):
                res = cl.stor(src, f'/UPLOAD/m{round_}{i}.txt')
                self.assertTrue(res.ok, (round_, i, res))
                cl.listing('/')
            self.assertEqual([o for o, _p in ip_servers.client_ports()], ['ftp'], 'only the control port held')
            cl.close()
            self.assertEqual(ip_servers.client_ports(), [])

    def _make_when_free(self, **kw):
        """ the server lets one session per address in: the one before ends a moment after QUIT """
        end = time.monotonic() + 5
        while True:
            try:
                return self.make(**kw)
            except FtpError as ex:
                if ex.code != 421 or time.monotonic() > end:
                    raise
                time.sleep(0.05)


class TestNames(unittest.TestCase):
    def test_local_name(self):
        n = ftp_client.local_name
        self.assertEqual(n('../../etc/passwd'), 'passwd')
        self.assertEqual(n('..\\..\\x.ini'), 'x.ini')
        self.assertEqual(n('.bashrc'), 'bashrc')
        self.assertEqual(n('a b;c|d.txt'), 'a_b_c_d.txt')
        self.assertEqual(n(''), 'file')
        self.assertEqual(n('/'), 'file')


# ---------------------------------------------------------------- the foreign peer
FILE = os.urandom(3000)


class Peer(socketserver.StreamRequestHandler):
    """ a foreign FTP server in a few lines: no PoPT-H1, PASV that names another address """
    def say(self, line):
        self.wfile.write((line + '\r\n').encode())

    def handle(self):
        srv = self.server
        self.say('220-Welcome to a foreign station')
        self.say(' second line without code')
        self.say('220 Ready')
        data = None
        while True:
            raw = self.rfile.readline()
            if not raw:
                return
            line = raw.decode().strip()
            srv.seen.append(line)
            cmd, _sp, arg = line.partition(' ')
            cmd = cmd.upper()
            if cmd == 'USER':
                self.say('331 Password required')
            elif cmd == 'PASS':
                self.say('230-Logged in' if arg else '530 No')
                if arg:
                    self.say('230 Go on')
            elif cmd == 'TYPE':
                self.say('200 Type set')
            elif cmd == 'EPSV':
                self.say('500 EPSV not known')
            elif cmd == 'PASV':
                data = socket.socket()
                data.bind((HOST, 0))
                data.listen(1)
                port = data.getsockname()[1]
                # names a foreign address: the client must use the control connection's
                self.say(f'227 Entering Passive Mode (192,0,2,99,{port // 256},{port % 256})')
            elif cmd == 'SIZE':
                self.say(f'213 {len(FILE)}')
            elif cmd == 'RETR':
                self.say('150 Here it comes')
                conn, _a = data.accept()
                conn.sendall(FILE)
                conn.close()
                data.close()
                self.say('226 Done')
            elif cmd == 'MLSD':
                self.say('150 List')
                conn, _a = data.accept()
                conn.sendall(b'type=cdir; .\r\ntype=file;size=3000;modify=20261228070000; f.bin\r\n'
                             b'type=dir;modify=20261228070000; sub\r\n')
                conn.close()
                data.close()
                self.say('226 Done')
            elif cmd == 'PWD':
                self.say('257 "/pub" is current')
            elif cmd == 'QUIT':
                self.say('221 Bye')
                return
            else:
                self.say('502 Not here')


class ForeignBase(unittest.TestCase):
    def setUp(self):
        socketserver.TCPServer.allow_reuse_address = True
        self.srv = socketserver.ThreadingTCPServer((HOST, 0), Peer)
        self.srv.daemon_threads = True
        self.srv.seen = []
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        import tempfile
        import shutil
        self.dl = tempfile.mkdtemp(prefix='popt_ftp_cl_')
        self.addCleanup(shutil.rmtree, self.dl, True)

    def client(self, **kw):
        cl = FtpClient(HOST, self.srv.server_address[1], client_port=False, timeout=10, **kw)
        self.addCleanup(cl.close)
        self.assertIn('Welcome', cl.connect())
        return cl


class TestForeignPeer(ForeignBase):
    def test_anonymous_get_over_pasv_with_a_foreign_address(self):
        cl = self.client()
        self.assertEqual(cl.login(), 'anonymous')
        self.assertEqual(cl.pwd(), '/pub')
        self.assertEqual([(e.name, e.size, e.is_dir) for e in cl.listing()], [('f.bin', 3000, False),
                                                                             ('sub', 0, True)])
        res = cl.retr('f.bin', self.dl)
        self.assertTrue(res.ok, res)
        with open(res.path, 'rb') as fh:
            self.assertEqual(fh.read(), FILE)
        self.assertIn('PASS popt@', self.srv.seen, 'no address of this station as the anonymous password')
        cl.quit()

    def test_refused_rest_starts_again(self):
        """ the peer knows no REST (502): the old .part is not continued, the file is whole and right """
        with open(os.path.join(self.dl, 'f.bin' + ftp_client.PART), 'wb') as fh:
            fh.write(b'x' * 1000)
        cl = self.client()
        cl.login()
        res = cl.retr('f.bin', self.dl)
        self.assertTrue(res.ok, res)
        with open(res.path, 'rb') as fh:
            self.assertEqual(fh.read(), FILE)
        self.assertIn('REST 1000', self.srv.seen)

    def test_foreign_server_gets_no_pass(self):
        """ a server without H1 (a foreign one, or a false one that strips it) gets no six digits """
        cl = self.client(call='MD1ABC', secret=SECRET)
        with self.assertRaises(FtpError):
            cl.login()
        self.assertEqual([x for x in self.srv.seen if x.startswith('PASS ')], [])

    def test_with_secret_and_allowed_a_code_never_a_password(self):
        cl = self.client(call='MD1ABC', secret=SECRET, code_without_challenge=True)
        self.assertEqual(cl.login(), 'code')
        sent = [x for x in self.srv.seen if x.startswith('PASS ')][0]
        self.assertRegex(sent, r'^PASS [0-9]{6}$')

    def test_not_ftp(self):
        srv = socket.socket()
        srv.bind((HOST, 0))
        srv.listen(1)
        self.addCleanup(srv.close)

        def talk():
            c, _a = srv.accept()
            c.sendall(b'SSH-2.0-OpenSSH\r\n')
            time.sleep(0.2)
            c.close()
        threading.Thread(target=talk, daemon=True).start()
        cl = FtpClient(HOST, srv.getsockname()[1], client_port=False, timeout=5)
        with self.assertRaises(FtpError):
            cl.connect()
        cl.close()

    def test_no_line_breaks_into_commands(self):
        cl = self.client()
        cl.login()
        with self.assertRaises(FtpError):
            cl.cwd('x\r\nDELE y')
        self.assertNotIn('DELE y', self.srv.seen)


if __name__ == '__main__':
    unittest.main()


class TestF9AndKann3(ForeignBase):
    """ F9 (KOORDINATION 2026-12-28): a password only on the home network way; SECURITY>FILETRANSFER-33 KANN 3 """
    def test_password_only_when_allowed(self):
        cl = self.client(call='MD1ABC', password='geheim-1234')
        with self.assertRaises(FtpError) as cm:
            cl.login()
        self.assertEqual(cm.exception.text, ftp_client.PLAIN_RADIO)
        self.assertEqual([x for x in self.srv.seen if x.startswith(('USER', 'PASS'))], [], 'nothing sent')

    def test_password_on_the_home_network(self):
        cl = self.client(call='MD1ABC', password='geheim-1234', password_allowed=True)
        self.assertEqual(cl.login(), 'password')
        self.assertIn('PASS geheim-1234', self.srv.seen)

    def test_disk_full_before_anything_is_written(self):
        cl = self.client()
        cl.login()
        with mock.patch('shutil.disk_usage', return_value=mock.Mock(free=100)):
            res = cl.retr('f.bin', self.dl, min_free=1024)
        self.assertEqual((res.ok, res.text), (False, ftp_client.DISK_FULL))
        self.assertEqual(os.listdir(self.dl), [])
        self.assertNotIn('RETR f.bin', self.srv.seen)

    def test_display_name(self):
        d = ftp_client.display_name
        self.assertEqual(d('evil‮txt.exe'), 'eviltxt.exe')           # bidi override gone
        self.assertEqual(d('a\x1b[31mb\nc'), 'a[31mbc')
        self.assertEqual(d('x' * 200, 10), 'x' * 10 + '…')
