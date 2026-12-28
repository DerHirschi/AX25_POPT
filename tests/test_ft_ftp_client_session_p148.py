"""PRIO 148 (doc/protokolle/ftp_ipoax25.md §13.4-13.6): the client's key ring (ftp_peers), the one session of the core
(ftp_client_session) against the PoPT server on 127.0.0.1, and the facade (ftp_client_ui_port). F9: a password only
on the home network way; F11: uploads out of the FT send folder; KANN 3: limits of the FT receive folder."""
import base64
import json
import logging
import os
import shutil
import stat
import time
import unittest
from unittest import mock

from ax25.ax25_ft.ftp import ftp_client_session, ftp_peers
from ax25.ax25_ft.ftp.ftp_client_session import Session, SessionError
from ax25.ax25_ft.ftp.ftp_peers import PeerError
from core.ui_port import commands, net_admin, queries
from core.ui_port.jobs import JobFailed
from test_ft_ftp_server_r75 import HOST, SECRET, Base

try:
    from tests.test_ui_port_s2_facade import fake_core
    from tests.ui_port_area_check import AreaContract
except ImportError:
    from test_ui_port_s2_facade import fake_core
    from ui_port_area_check import AreaContract

import ax25.ax25_ft.ftp.ftp_client_ui_port  # noqa: F401,E402  (registers the names)

B32 = base64.b32encode(SECRET).decode()


def lan(host):
    return ftp_peers.WAY_LAN


def radio(host):
    return ftp_peers.WAY_RADIO


class TestPeers(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = tempfile.mkdtemp(prefix='popt_ftp_peers_')
        self.path = os.path.join(self.tmp, 'peers.json')
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_store_0600_and_no_secret_outside(self):
        ftp_peers.set_peer('Gegenstelle 1', '192.0.2.7', 10093, 'md1abc-3', path=self.path)
        with self.assertLogs('', 'DEBUG') as logs:
            got = ftp_peers.set_key('Gegenstelle 1', B32.lower(), path=self.path)
            logging.getLogger().info('marker')      # assertLogs needs one line
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        self.assertEqual((got['call'], got['secret_set']), ('MD1ABC', True))
        self.assertNotIn('secret', {k for k in got if k != 'secret_set'})
        self.assertNotIn(SECRET.hex(), '\n'.join(logs.output))
        self.assertEqual(ftp_peers.get('Gegenstelle 1', self.path).secret, SECRET)

    def test_new_host_or_call_drops_the_secret(self):
        ftp_peers.set_peer('a', '192.0.2.7', 10093, 'MD1ABC', path=self.path)
        ftp_peers.set_key('a', B32, path=self.path)
        self.assertTrue(ftp_peers.set_peer('a', '192.0.2.7', 10094, 'MD1ABC', True, path=self.path)['secret_set'])
        self.assertFalse(ftp_peers.set_peer('a', '192.0.2.8', 10094, 'MD1ABC', path=self.path)['secret_set'])

    def test_checks(self):
        for args, key in ((('../x', '192.0.2.7', 21), 'name'), (('a', '192.0.2.300', 21), 'host'),
                          (('a', '0.0.0.0', 21), 'host'), (('a', '192.0.2.7', 0), 'port'),
                          (('a', '192.0.2.7', True), 'port'), (('a', '192.0.2.7', 21, 'MD1ABC;rm'), 'call')):
            with self.assertRaises(PeerError) as cm:
                ftp_peers.set_peer(*args, path=self.path)
            self.assertEqual(str(cm.exception), key, args)
        ftp_peers.set_peer('anon', '192.0.2.7', 21, path=self.path)
        with self.assertRaises(PeerError):
            ftp_peers.set_key('anon', B32, path=self.path)          # a secret needs a login call
        for bad in ('', 'not base32!', 'AAAA', 'A' * 200):
            with self.assertRaises(PeerError):
                ftp_peers.secret_from_text(bad)
        self.assertEqual(ftp_peers.secret_from_text(' '.join(B32[i:i + 4] for i in range(0, len(B32), 4))), SECRET)

    def test_broken_file(self):
        with open(self.path, 'w') as fh:
            fh.write('{broken')
        with self.assertLogs('', 'ERROR'):
            self.assertEqual(ftp_peers.load(self.path), {})
        with open(self.path, 'w') as fh:
            json.dump({'peers': [{'name': 'ok', 'host': '192.0.2.7', 'port': 21},
                                 {'name': '../bad', 'host': '192.0.2.7', 'port': 21}]}, fh)
        self.assertEqual(list(ftp_peers.load(self.path)), ['ok'])

    def test_way(self):
        """ F9: the home network only for a private address outside the NET/ROM IP nets; errors: radio """
        from core.routing.ip import ip_servers
        with mock.patch.object(ip_servers, 'is_netrom_ip_peer', return_value=False):
            self.assertEqual(ftp_peers.way('192.168.1.5'), 'lan')
            self.assertEqual(ftp_peers.way('127.0.0.1'), 'lan')
            self.assertEqual(ftp_peers.way('44.1.2.3'), 'radio')
        with mock.patch.object(ip_servers, 'is_netrom_ip_peer', return_value=True):
            self.assertEqual(ftp_peers.way('10.0.0.7'), 'radio', 'a NET/ROM IP in 10.x is radio')
        with mock.patch.object(ip_servers, 'is_netrom_ip_peer', side_effect=RuntimeError('x')):
            self.assertEqual(ftp_peers.way('192.168.1.5'), 'radio')


class SessionBase(Base):
    def setUp(self):
        super().setUp()
        self.peers = os.path.join(self.tmp, 'peers.json')
        self.dl = os.path.join(self.tmp, 'dl')
        self.send = os.path.join(self.tmp, 'send')
        os.makedirs(self.dl)
        self.min_free = 0
        p = mock.patch.object(ftp_client_session, 'SEND_DIR', self.send)
        p.start()
        self.addCleanup(p.stop)
        self.way = mock.patch.object(ftp_peers, 'way', lan)
        self.way.start()
        self.addCleanup(self.way.stop)
        self.sess = Session(peers_path=self.peers, limits=lambda: (self.dl, 0, self.min_free),
                            kernel_ip=lambda: '')
        self.addCleanup(self.sess.close)
        ftp_peers.set_peer('home', HOST, self.port, 'MD1ABC', path=self.peers)
        ftp_peers.set_key('home', B32, path=self.peers)

    def wait(self, timeout=10.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            st = self.sess.state()
            if st['phase'] in ('ready', 'off') and not st['op']:
                return st
            time.sleep(0.05)
        self.fail(f'no end: {self.sess.state()}')


class TestSession(SessionBase):
    def test_connect_list_get_put_delete(self):
        self.sess.connect('home')
        st = self.wait()
        self.assertEqual((st['phase'], st['login'], st['cwd']), ('ready', 'h1', '/'))
        self.assertIn('big.bin', [e['name'] for e in st['entries']])
        self.assertNotIn('secret', json.dumps(st).lower().replace('secret_set', ''))
        self.sess.get('big.bin')
        st = self.wait()
        self.assertTrue(st['result']['ok'], st['result'])
        with open(os.path.join(self.dl, 'big.bin'), 'rb') as fh:
            self.assertEqual(fh.read(), self.data)
        self.sess.cwd('/UPLOAD')
        self.assertTrue(self.wait()['result']['ok'])
        os.makedirs(self.send)
        with open(os.path.join(self.send, 'hallo.txt'), 'wb') as fh:
            fh.write(b'hallo')
        self.sess.put_name('hallo.txt')
        st = self.wait()
        self.assertTrue(st['result']['ok'], st['result'])
        self.assertIn('hallo.txt', [e['name'] for e in st['entries']])
        self.sess.delete('hallo.txt')
        st = self.wait()
        self.assertTrue(st['result']['ok'], st['result'])
        self.assertNotIn('hallo.txt', [e['name'] for e in st['entries']])
        self.sess.close()
        self.assertEqual(self.wait()['phase'], 'off')

    def test_put_only_out_of_the_send_folder(self):
        """ F11 """
        self.sess.connect('home')
        self.wait()
        outside = os.path.join(self.tmp, 'outside.txt')
        with open(outside, 'w') as fh:
            fh.write('x')
        for name in ('../outside.txt', outside, '.hidden', 'missing.txt'):
            with self.assertRaises(SessionError) as cm:
                self.sess.put_name(name)
            self.assertEqual(str(cm.exception), 'not_in_send', name)

    def test_disk_full(self):
        """ KANN 3: the FT minimum free stays free """
        self.min_free = 1 << 62
        self.sess.connect('home')
        self.wait()
        self.sess.get('big.bin')
        st = self.wait()
        self.assertEqual((st['result']['ok'], st['result']['key']), (False, 'ftp_disk_full'))
        self.assertEqual(os.listdir(self.dl), [])

    def test_base_names_only(self):
        """ RECHTE>FILETRANSFER-3 SOLL 2: get and put take a base name, no folder, no '..', no absolute path """
        self.sess.connect('home')
        self.wait()
        for bad in ('../big.bin', '/etc/passwd', '..', '.', 'a\\b', 'docs/x'):
            with self.assertRaises(SessionError, msg=bad):
                self.sess.get(bad)
        os.makedirs(self.send)
        for bad in ('../x', '/etc/passwd', '..', 'a\\b'):
            with self.assertRaises(SessionError, msg=bad):
                self.sess.put_name(bad)

    def test_resume_never_through_a_link(self):
        """ RECHTE>FILETRANSFER-3 SOLL 3: a .part that is a link is dropped - the file stays in the folder """
        victim = os.path.join(self.tmp, 'victim.bin')
        with open(victim, 'wb') as fh:
            fh.write(b'keep')
        os.symlink(victim, os.path.join(self.dl, 'big.bin.part'))
        self.sess.connect('home')
        self.wait()
        self.sess.get('big.bin', True)
        st = self.wait()
        self.assertTrue(st['result']['ok'], st['result'])
        with open(victim, 'rb') as fh:
            self.assertEqual(fh.read(), b'keep')
        with open(os.path.join(self.dl, 'big.bin'), 'rb') as fh:
            self.assertEqual(fh.read(), self.data)
        self.assertFalse(os.path.islink(os.path.join(self.dl, 'big.bin')))

    def test_upload_never_through_a_link(self):
        """ SECURITY>FILETRANSFER-35 KANN 1: a name of the send folder swapped for a link is refused; stor never
            follows one """
        os.makedirs(self.send)
        secret_file = os.path.join(self.tmp, 'core_secret.txt')
        with open(secret_file, 'w') as fh:
            fh.write('do not send')
        os.symlink(secret_file, os.path.join(self.send, 'swap.txt'))
        self.sess.connect('home')
        self.wait()
        with mock.patch.object(ftp_client_session, 'send_files', return_value=[{'name': 'swap.txt', 'size': 1}]):
            with self.assertRaises(SessionError):
                self.sess.put_name('swap.txt')
        client = self.sess._client
        got = client.stor(os.path.join(self.send, 'swap.txt'), 'swap.txt')
        self.assertEqual((got.ok, got.text), (False, 'ftp_not_regular'))

    def test_one_job_at_a_time(self):
        self.sess.connect('home')
        with self.assertRaises(SessionError):
            self.sess.connect('home')
        self.wait()

    def test_unknown_and_not_connected(self):
        for fnc, args, key in ((self.sess.connect, ('nobody',), 'unknown'), (self.sess.get, ('x',), 'not_connected'),
                               (self.sess.delete, ('x',), 'not_connected')):
            with self.assertRaises(SessionError) as cm:
                fnc(*args)
            self.assertEqual(str(cm.exception), key)


class TestF9(SessionBase):
    def test_password_on_radio_refused_before_a_socket(self):
        ftp_peers.set_peer('foreign', HOST, self.port, 'MD1ABC', path=self.peers)
        with mock.patch.object(ftp_peers, 'way', radio), \
                mock.patch.object(ftp_client_session.ftp_client, 'FtpClient', side_effect=AssertionError('no')):
            with self.assertRaises(SessionError) as cm:
                self.sess.connect('foreign', 'geheim-1234')
        self.assertEqual(str(cm.exception), 'plain_radio')

    def test_radio_peer_gets_source_and_reserved_ports(self):
        seen = {}

        class Spy:
            def __init__(self, host, port, **kw):
                seen.update(kw)

            def connect(self):
                raise OSError('stop here')

            def close(self):
                pass
        with mock.patch.object(ftp_peers, 'way', radio):
            sess = Session(client_cls=Spy, peers_path=self.peers, limits=lambda: (self.dl, 0, 0),
                           kernel_ip=lambda: '192.0.2.2')
            sess.connect('home')
            sess._thread.join(5)
        self.assertEqual((seen['source_ip'], seen['client_port'], seen['password_allowed']),
                         ('192.0.2.2', None, False))
        self.assertEqual(sess.state()['phase'], 'off')


class TestFacade(AreaContract, unittest.TestCase):
    MODULE = 'ax25.ax25_ft.ftp.ftp_client_ui_port'
    AREA = 'ft'
    SAMPLE_ARGS = {'name': 'nobody', 'host': '192.0.2.7', 'port': 10093, 'call': 'MD1ABC', 'resume': True,
                   'otp_fallback': False, 'secret': B32, 'password': '', 'path': '/x'}

    def make_core(self):
        return fake_core()


class TestFacadeRules(unittest.TestCase):
    NAMES_Q = ('ft.ftp_peers', 'ft.ftp_state', 'ft.ftp_send_files')
    NAMES_C = ('ft.ftp_peer_set', 'ft.ftp_peer_delete', 'ft.ftp_key_set', 'ft.ftp_key_delete', 'ft.ftp_connect',
               'ft.ftp_close', 'ft.ftp_abort', 'ft.ftp_cwd', 'ft.ftp_get', 'ft.ftp_put', 'ft.ftp_put_path',
               'ft.ftp_delete')

    def test_admin_local_and_core_only(self):
        for name in self.NAMES_Q:
            self.assertEqual((queries.QUERIES[name].role, queries.QUERIES[name].local_only), ('admin', True), name)
        for name in self.NAMES_C:
            self.assertEqual((commands.COMMANDS[name].role, commands.COMMANDS[name].local_only), ('admin', True), name)
        for name in ('ft.ftp_key_set', 'ft.ftp_key_delete', 'ft.ftp_put_path', 'ft.ftp_peer_set'):
            self.assertIn(name, net_admin.CORE_ONLY)

    def test_password_and_secret_redacted(self):
        """ RECHTE>FILETRANSFER-3 SOLL 1: the audit of a command takes leaks.redact - both names are masked """
        from core.ui_port import leaks
        out = commands._audit_args('ft.ftp_connect', {'name': 'home', 'password': 'geheim-1234'})
        self.assertEqual(out, {'name': 'home', 'password': leaks.REDACTED})
        out = commands._audit_args('ft.ftp_key_set', {'name': 'home', 'secret': B32})
        self.assertNotIn(B32, repr(out))

    def test_peers_answer_has_no_secret(self):
        """ RECHTE>FILETRANSFER-3 SOLL 4 """
        import tempfile
        tmp = tempfile.mkdtemp(prefix='popt_ftp_peers_')
        self.addCleanup(shutil.rmtree, tmp, True)
        path = os.path.join(tmp, 'p.json')
        ftp_peers.set_peer('a', '192.0.2.7', 10093, 'MD1ABC', path=path)
        ftp_peers.set_key('a', B32, path=path)
        with mock.patch.object(ftp_peers, 'PEERS_FILE', path):
            got = queries.QUERIES['ft.ftp_peers'].fnc(None)
        self.assertEqual(got[0]['secret_set'], True)
        text = json.dumps(got)
        for leak in (B32, SECRET.hex(), B32.lower()):
            self.assertNotIn(leak, text)

    def test_password_from_the_net_only_over_tls(self):
        """ SECURITY>FILETRANSFER-35 SOLL 1: refused before the session for a net client without TLS """
        from core.ui_port import clients
        run = commands.COMMANDS['ft.ftp_connect'].fnc
        got = []
        sess = mock.Mock(connect=lambda name, pw: got.append((name, pw)))
        def broken():
            raise RuntimeError('listener gone')
        net = lambda plain: mock.Mock(spec=['origin', 'plain'], origin='net', plain=plain)  # noqa: E731
        recs = {'net1': net(None), 'net2': net(lambda: True), 'loc1': mock.Mock(origin='local'),
                'net3': mock.Mock(spec=['origin'], origin='net'), 'net4': net(lambda: False), 'net5': net(broken),
                'net6': net(False), 'net7': net(True), 'net8': net('yes')}
        reg = mock.Mock(get=lambda cid: recs.get(cid))
        with mock.patch.object(ftp_client_session, 'SESSION', sess), mock.patch.object(clients, 'registry',
                                                                                      lambda core: reg):
            for cid in ('net1', 'net3', 'net4', 'net5', 'net6', 'net8', 'gone'):
                with self.assertRaises(JobFailed) as cm:
                    run(None, name='home', password='geheim-1234', client=cid)
                self.assertIn('ft_ftpc_err_plain_net', str(cm.exception), cid)
            self.assertEqual(got, [], 'the session never saw it')
            run(None, name='home', password='', client='net1')            # no password: allowed
            run(None, name='home', password='geheim-1234', client='net2')  # TLS
            run(None, name='home', password='geheim-1234', client='net7')  # plain True (not callable)
            run(None, name='home', password='geheim-1234', client='loc1')  # the local GUI
        self.assertEqual(got, [('home', ''), ('home', 'geheim-1234'), ('home', 'geheim-1234'),
                               ('home', 'geheim-1234')])

    def test_error_keys(self):
        with mock.patch.object(ftp_client_session, 'SESSION', Session(peers_path='/nonexistent/p.json')):
            with self.assertRaises(JobFailed) as cm:
                commands.COMMANDS['ft.ftp_connect'].fnc(None, name='nobody', password='')
        self.assertIn('ft_ftpc_err_unknown', str(cm.exception))


if __name__ == '__main__':
    unittest.main()
