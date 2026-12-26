"""
    PRIO 74 stage 1: built-in APRS server (ax25aprs/aprs_server.py, aprs_srv_filter.py, aprs_srv_sec.py).
    Sockets only on 127.0.0.1 with ports 10093+n; never the real APRS-IS, never RF. Calls MD<n>xxx,
    addresses RFC 5737 / RFC 1918 examples.
"""
import selectors
import socket
import time
import unittest
from unittest import mock

from ax25aprs import aprs_server
from ax25aprs.aprs_passcode import passcode_matches
from ax25aprs.aprs_server import APRSServer, check_config, getNew_APRS_srv_cfg
from ax25aprs.aprs_srv_filter import APRSServerFilter, parse_filter
from ax25aprs.aprs_srv_sec import APRSServerSecurity, address_class, brake_key, norm_ip

POS = {'from': 'MD1ABC', 'to': 'APRS', 'format': 'uncompressed', 'latitude': 50.0, 'longitude': 8.0,
       'symbol_table': '/', 'symbol': '>', 'path': ['MD9DIG*', 'WIDE2-1']}


def _passcode(call: str) -> str:
    for code in range(32768):
        if passcode_matches(call, str(code)):
            return str(code)
    raise AssertionError('no passcode')


class SecStub:
    """ stands in for core.security: records calls, answers per test """
    active = True

    def __init__(self, accept=True, wait=0.0, raise_on=()):
        self.calls = []
        self._accept = accept
        self._wait = wait
        self._raise = set(raise_on)

    def _do(self, name, *args, **kw):
        self.calls.append((name, args, kw))
        if name in self._raise:
            raise RuntimeError(f'stub {name}')

    def register_service(self, *a, **kw):
        self._do('register_service', *a, **kw)

    def unregister_service(self, *a, **kw):
        self._do('unregister_service', *a, **kw)

    def accept(self, service, ip, port_id=-1):
        self._do('accept', service, ip)
        return self._accept

    def check_data(self, service, ip, data, expect='any', port_id=-1):
        self._do('check_data', service, ip)
        return not data.startswith(b'GET ')

    def allow_tx(self, service, ip):
        self._do('allow_tx', service, ip)
        return True

    def login_wait(self, service, call):
        self._do('login_wait', service, call)
        return self._wait

    def login_wait_ip(self, service, ip):
        self._do('login_wait_ip', service, ip)
        return self._wait

    def report(self, service, ip, kind, **kw):
        self._do('report', service, ip, kind, **kw)

    def notice(self, *a, **kw):
        self._do('notice', *a, **kw)
        return 7

    def names(self, name):
        return [c for c in self.calls if c[0] == name]


class TestFilter(unittest.TestCase):
    def test_parse_and_ignore(self):
        parts, ignored = parse_filter('r/50/8/100 t/pw -b/MD2* x/1 r/95/8/10 m/abc ' + 'p/MD ' * 40)
        self.assertEqual([k for _n, k, _a in parts][:3], ['r', 't', 'b'])
        self.assertTrue(parts[2][0])                                    # negative
        self.assertIn('x/1', ignored)
        self.assertIn('r/95/8/10', ignored)                             # latitude out of range
        self.assertLessEqual(len(parts) + len(ignored), 32)

    def test_match(self):
        f = APRSServerFilter('r/50.1/8.1/50')
        self.assertTrue(f.match(POS))
        self.assertFalse(f.match(dict(POS, latitude=40.0)))
        self.assertTrue(APRSServerFilter('').match(POS))                # no filter: everything
        self.assertFalse(APRSServerFilter('-p/MD1').match(POS))         # only an exclusion
        self.assertTrue(APRSServerFilter('b/MD1*').match(POS))
        self.assertFalse(APRSServerFilter('b/MD1').match(POS))
        self.assertTrue(APRSServerFilter('d/MD9DIG').match(POS))
        self.assertTrue(APRSServerFilter('t/p').match(POS))
        self.assertFalse(APRSServerFilter('t/m').match(POS))
        self.assertTrue(APRSServerFilter('s/>').match(POS))
        self.assertTrue(APRSServerFilter('m/30').match(POS, own_pos=(50.1, 8.1)))
        self.assertFalse(APRSServerFilter('m/30').match(POS))           # no own position
        msg = {'from': 'MD2BBB', 'format': 'message', 'addresse': 'MD1ABC   '}
        self.assertTrue(APRSServerFilter('g/MD1ABC').match(msg))
        self.assertTrue(APRSServerFilter('t/m').match(msg))
        self.assertFalse(APRSServerFilter('t/m -b/MD2BBB').match(msg))


class TestAddressClass(unittest.TestCase):
    def test_classes(self):
        self.assertEqual(address_class('127.0.0.1'), 'loopback')
        self.assertEqual(address_class('::1'), 'loopback')
        self.assertEqual(address_class('10.0.0.5'), 'private')
        self.assertEqual(address_class('::ffff:10.0.0.5'), 'private')     # mapped IPv6 (SOLL-2)
        self.assertEqual(address_class('::ffff:203.0.113.5'), 'public')
        self.assertEqual(address_class('fd00::1'), 'private')
        self.assertEqual(address_class('fe80::1'), 'private')
        self.assertEqual(address_class('100.64.1.1'), 'public')              # CGNAT counts as public
        self.assertEqual(address_class('203.0.113.5'), 'public')
        self.assertEqual(address_class('nonsense'), 'public')
        self.assertEqual(norm_ip('::ffff:198.51.100.7'), '198.51.100.7')


class TestConfig(unittest.TestCase):
    def test_defaults_off_loopback(self):
        cfg = getNew_APRS_srv_cfg()
        self.assertFalse(cfg['on'])
        self.assertEqual((cfg['bind'], cfg['port']), ('127.0.0.1', 14580))
        self.assertFalse(cfg['feed_is'])
        self.assertEqual(check_config(cfg), '')

    def test_outside_loopback(self):
        cfg = dict(getNew_APRS_srv_cfg(), bind='10.0.0.2')
        self.assertEqual(check_config(cfg), 'no_secret')
        cfg['secret'] = 'pbkdf2_sha256$x'
        self.assertEqual(check_config(cfg), 'not_confirmed')             # empty allow = everyone
        self.assertEqual(check_config(dict(cfg, allow=['10.0.0.0/24'])), '')
        self.assertEqual(check_config(dict(cfg, allow=['203.0.113.0/24'])), 'not_confirmed')
        self.assertEqual(check_config(dict(cfg, public=True)), '')
        self.assertEqual(check_config(dict(cfg, port=80)), 'bad_port')
        self.assertEqual(check_config(dict(cfg, bind='host.example')), 'bad_bind')


def _fake_client(srv, ip):
    """ a client on a socketpair with the given (pretended) address, for the login rules """
    if srv._sel is None:
        srv._sel = selectors.DefaultSelector()
    a, b = socket.socketpair()
    a.setblocking(False)
    client = aprs_server._Client(a, ip, time.time())
    srv._clients[a.fileno()] = client
    srv._sel.register(a, selectors.EVENT_READ, client)
    return client, b


def _read_all(sock, wait=0.2):
    sock.settimeout(wait)
    out = b''
    try:
        while True:
            data = sock.recv(4096)
            if not data:
                break
            out += data
    except (socket.timeout, OSError):
        pass
    return out.decode()


class TestLoginRules(unittest.TestCase):
    """ SECURITY>APRS-2/-3: outside loopback only with server password; public clients only read """

    def setUp(self):
        self.stub = SecStub()
        self.sec = APRSServerSecurity(get_security=lambda: self.stub)
        self.secret = aprs_server.hash_secret('a-long-server-pw')
        self.srv = APRSServer(dict(getNew_APRS_srv_cfg(), secret=self.secret), 'MD9SRV-10', security=self.sec)
        self.code = _passcode('MD1ABC')

    def test_passcode_alone_is_login_fail_outside_loopback(self):
        for ip, pw, reason in (('203.0.113.5', self.code, 'no_secret'), ('10.0.0.5', '-1', 'no_secret'),
                               ('203.0.113.6', 'wrong-password', 'bad_secret')):
            client, peer = _fake_client(self.srv, ip)
            self.srv._line(client, f'user MD1ABC pass {pw} vers test 1'.encode(), time.time())
            self.assertEqual(client.sock.fileno(), -1)
            self.assertIn('unverified', _read_all(peer))
            fails = [c for c in self.stub.names('report') if c[1][2] == 'login_fail']
            self.assertEqual(fails[-1][2], {'call': 'MD1ABC', 'reason': reason})
            peer.close()

    def test_no_secret_in_logs(self):
        from cfg.logger_config import logger
        with self.assertLogs(logger, level='DEBUG') as cm:
            logger.debug('marker')
            for ip, pw in (('203.0.113.5', 'a-long-server-pw'), ('203.0.113.6', 'wrong-secret-xyz'),
                           ('127.0.0.1', self.code)):
                client, peer = _fake_client(self.srv, ip)
                self.srv._line(client, f'user MD1ABC pass {pw}'.encode(), time.time())
                peer.close()
            self.stub._raise = {'report', 'login_wait'}
            client, peer = _fake_client(self.srv, '203.0.113.7')
            self.srv._line(client, b'user MD1ABC pass wrong-secret-xyz', time.time())
            peer.close()
        text = '\n'.join(cm.output)
        for secret in ('a-long-server-pw', 'wrong-secret-xyz', self.code, self.secret, '203.0.113.'):
            self.assertNotIn(secret, text)
        self.assertNotIn('a-long-server-pw', repr(self.stub.calls))

    def test_wait_closes_without_check(self):
        self.stub._wait = 30.0
        client, peer = _fake_client(self.srv, '203.0.113.5')
        self.srv._line(client, b'user MD1ABC pass a-long-server-pw', time.time())
        self.assertEqual(client.sock.fileno(), -1)
        self.assertEqual([c for c in self.stub.names('report')], [])
        peer.close()

    def test_raising_wait_check_falls_back_to_own_lock(self):
        self.stub._raise = {'login_wait_ip'}
        for _ in range(5):
            client, peer = _fake_client(self.srv, '203.0.113.9')
            self.srv._line(client, b'user MD1ABC pass wrong', time.time())
            peer.close()
        self.assertTrue(self.sec.faillock.is_locked('203.0.113.9'))
        self.assertFalse(self.sec.admit('203.0.113.9'))

    def test_public_reads_only(self):
        got = []
        self.srv._on_client_packet = lambda pack, store: got.append(pack)
        client, peer = _fake_client(self.srv, '203.0.113.5')
        other, other_peer = _fake_client(self.srv, '10.0.0.7')
        self.srv._line(client, b'user MD1ABC pass a-long-server-pw', time.time())
        other.logged_in = True
        other.verified = True
        self.assertTrue(client.logged_in and client.secret_ok)
        self.srv._line(client, b'MD1ABC>APRS,TCPIP*:!5000.00N/00800.00E>public', time.time())
        self.assertEqual(got, [])
        self.assertNotIn('public', _read_all(other_peer))
        self.assertEqual(self.srv.counts['drop'], 1)
        peer.close()
        other_peer.close()

    def test_lan_exchange_with_qac_and_no_store_without_secret_on_loopback(self):
        got = []
        self.srv._on_client_packet = lambda pack, store: got.append((pack['from'], store))
        lan, lan_peer = _fake_client(self.srv, '127.0.0.1')
        other, other_peer = _fake_client(self.srv, '127.0.0.1')
        self.srv._line(lan, f'user MD1ABC pass {self.code}'.encode(), time.time())
        self.srv._line(other, b'user MD2BBB pass -1', time.time())
        self.assertTrue(lan.verified and not lan.secret_ok)
        self.assertFalse(other.verified)
        self.srv._line(lan, b'MD1ABC>APRS:!5000.00N/00800.00E>hello', time.time())
        self.srv._line(lan, b'MD3CCC>APRS:!5000.00N/00800.00E>foreign', time.time())     # other sender
        self.srv._line(lan, b'MD1ABC>APRS,qAR,MD5XYZ:!5000.00N/00800.00E>loop', time.time())
        self.srv._line(other, b'MD2BBB>APRS:!5000.00N/00800.00E>unverified', time.time())
        text = _read_all(other_peer)
        self.assertIn('MD1ABC>APRS,qAC,MD9SRV-10:!5000.00N/00800.00E>hello', text)
        self.assertNotIn('foreign', text)
        self.assertNotIn('loop', text)
        self.assertNotIn('unverified', _read_all(lan_peer).split('logresp')[-1])
        self.assertEqual(got, [('MD1ABC', False)])
        self.assertEqual(self.srv.counts['drop'], 3)
        lan_peer.close()
        other_peer.close()


class TestServerSockets(unittest.TestCase):
    """ a real listener on 127.0.0.1:10093+n """

    def setUp(self):
        self.stub = SecStub()
        self.srv = None
        for n in range(300, 340):
            srv = APRSServer(dict(getNew_APRS_srv_cfg(), port=10093 + n, max_clients=4), 'MD9SRV-10',
                             own_pos=lambda: (50.0, 8.0), version='9.9',
                             security=APRSServerSecurity(get_security=lambda: self.stub))
            ok, reason = srv.start()
            if ok:
                self.srv, self.port = srv, 10093 + n
                break
            self.assertEqual(reason, 'bind_failed')
        self.assertIsNotNone(self.srv)
        self.addCleanup(self.srv.stop)
        self.socks = []

    def connect(self):
        sock = socket.create_connection(('127.0.0.1', self.port), timeout=2)
        self.socks.append(sock)
        self.addCleanup(sock.close)
        return sock

    def read_until(self, sock, needle, timeout=3.0):
        sock.settimeout(0.1)
        end, buf = time.monotonic() + timeout, ''
        while time.monotonic() < end:
            try:
                data = sock.recv(4096)
                if not data:
                    return buf
                buf += data.decode()
                if needle in buf:
                    return buf
            except socket.timeout:
                continue
        return buf

    def test_login_feed_filter(self):
        sock = self.connect()
        self.assertIn('# PoPT aprs-srv 9.9', self.read_until(sock, 'aprs-srv'))     # version only locally
        sock.sendall(f'user MD1ABC pass {_passcode("MD1ABC")} vers test 1 filter t/p\r\n'.encode())
        self.assertIn('# logresp MD1ABC verified, server MD9SRV-10', self.read_until(sock, 'logresp'))
        self.srv.feed('MD2BBB>APRS:>status', {'from': 'MD2BBB', 'format': 'status'}, 'rf')
        self.srv.feed('MD1ABC>APRS,MD9DIG*,qAR,MD9SRV-10:!5000.00N/00800.00E>rf', POS, 'rf')
        self.srv.feed('MD3CCC>APRS,TCPIP*,qAC,T2TEST:!5000.00N/00800.00E>is', dict(POS, from_='x'), 'is')
        text = self.read_until(sock, '>rf')
        self.assertIn('>rf', text)
        self.assertNotIn('>status', text)                     # filter t/p
        self.assertNotIn('>is', self.read_until(sock, '>is', 0.5))     # feed_is off (S7)
        sock.sendall(b'#filter b/MD2*\r\n')
        self.assertIn('# filter b/MD2* active', self.read_until(sock, 'active'))
        self.srv.feed('MD2BBB>APRS:>status2', {'from': 'MD2BBB', 'format': 'status'}, 'rf')
        self.assertIn('>status2', self.read_until(sock, 'status2'))

    def test_scanner_and_per_ip_limit(self):
        scanner = self.connect()
        scanner.sendall(b'GET / HTTP/1.1\r\n\r\n')
        self.read_until(scanner, 'never', 0.5)
        self.assertEqual(len(self.stub.names('check_data')), 1)
        socks = [self.connect() for _ in range(aprs_server.LOOPBACK_MAX + 1)]
        time.sleep(0.3)
        # this machine has its own slots (R40 SOLL-3); per address for outside: TestHardeningR40
        self.assertEqual(self.srv.status()['clients'], aprs_server.LOOPBACK_MAX)
        self.assertGreaterEqual(self.srv.counts['refused'], 1)
        self.assertEqual(len(socks), aprs_server.LOOPBACK_MAX + 1)

    def test_refused_by_security_gets_no_byte(self):
        self.stub._accept = False
        sock = self.connect()
        self.assertEqual(self.read_until(sock, 'aprs-srv', 0.5), '')

    def test_raising_accept_refuses(self):
        self.stub._raise = {'accept'}
        sock = self.connect()
        self.assertEqual(self.read_until(sock, 'aprs-srv', 0.5), '')

    def test_stop_closes_clients(self):
        sock = self.connect()
        self.read_until(sock, 'aprs-srv')
        self.srv.stop()
        self.assertFalse(self.srv.running)
        self.assertEqual(self.read_until(sock, 'x', 0.5), '')
        self.assertEqual(len(self.stub.names('unregister_service')), 1)


class TestFormAndConfig(unittest.TestCase):
    def test_form(self):
        from ax25aprs.aprs_server import cfg_from_form
        old = getNew_APRS_srv_cfg()
        cfg, err, _a, conf = cfg_from_form(old, True, '127.0.0.1', '10094', '', '3', False)
        self.assertEqual((err, conf, cfg['port'], cfg['max_clients']), ('', False, 10094, 3))
        self.assertEqual(cfg_from_form(old, True, '10.0.0.2', '10094', '', '4', False)[1], 'no_secret')
        self.assertEqual(cfg_from_form(old, True, '127.0.0.1', 'x', '', '4', False)[1], 'bad_port')
        self.assertEqual(cfg_from_form(old, True, '127.0.0.1', '10094', '10.0.0.0/33', '4', False)[1:3],
                         ('bad_allow', '10.0.0.0/33'))
        self.assertEqual(cfg_from_form(old, True, '127.0.0.1', '10094', '', '4', False, 'short', 'short')[1],
                         'pw_short')
        self.assertEqual(cfg_from_form(old, True, '127.0.0.1', '10094', '', '4', False, 'a' * 12, 'b' * 12)[1],
                         'pw_differ')
        cfg, err, _a, conf = cfg_from_form(old, True, '10.0.0.2', '10094', '10.0.0.0/24', '99', True,
                                           'x' * 12, 'x' * 12)
        self.assertEqual((err, conf, cfg['max_clients'], cfg['feed_is']), ('', False, 16, True))
        self.assertNotIn('x' * 12, repr(cfg))
        self.assertTrue(aprs_server.verify_secret('x' * 12, cfg['secret']))
        cfg2, err, _a, conf = cfg_from_form(cfg, True, '10.0.0.2', '10094', '', '4', True)
        self.assertEqual((err, conf), ('', True))                 # all addresses: needs the confirmation
        cfg2['public'] = True
        self.assertEqual(cfg_from_form(cfg2, True, '10.0.0.2', '10094', '', '4', True)[3], False)
        self.assertFalse(cfg_from_form(cfg2, True, '10.0.0.3', '10094', '', '4', True)[0]['public'])
        self.assertEqual(cfg_from_form(cfg, True, '10.0.0.2', '10094', '10.0.0.0/24', '4', True,
                                       clear_pw=True)[1], 'no_secret')

    def test_normalize(self):
        # CONFIG>APRS-7 SOLL-1: a hand edited config never makes the server raise
        from cfg.aprs_srv_cfg import normalize_aprs_srv_cfg
        cfg = normalize_aprs_srv_cfg({'on': 'yes', 'port': '14580', 'allow': 'x', 'max_clients': 99,
                                      'bind': '', 'secret': 5, 'feed_is': True, 'junk': 1})
        self.assertEqual(cfg, dict(getNew_APRS_srv_cfg(), max_clients=16, feed_is=True))
        cfg = normalize_aprs_srv_cfg({'port': 80, 'allow': ['10.0.0.0/24', 3, ''], 'bind': ' 10.0.0.2 '})
        self.assertEqual((cfg['port'], cfg['allow'], cfg['bind']), (1024, ['10.0.0.0/24'], '10.0.0.2'))
        self.assertEqual(normalize_aprs_srv_cfg(None), getNew_APRS_srv_cfg())
        self.assertEqual(check_config(normalize_aprs_srv_cfg({'port': 'x'})), '')

    def test_export_leaves_out_bind_and_allow(self):
        # CONFIG>APRS-7 KANN-2: a shared export never shows the own LAN
        from cfg import cfg_transfer
        self.assertEqual(set(cfg_transfer.NOT_EXPORTED_SUBKEYS['aprs_srv']), {'bind', 'allow'})

    def test_config_section(self):
        from cfg.popt_config import POPT_CFG
        from cfg.schema import LOCAL_ONLY_SECTIONS
        from cfg.schema import aprs_srv as schema
        self.assertIn('aprs_srv', LOCAL_ONLY_SECTIONS)
        from cfg.schema import LOCAL_FIELDS, is_local_field
        # an import never opens or moves it; port too since R66 (SECURITY>KOORDINATION-373, as web CONFIG-20)
        for key in ('on', 'bind', 'port', 'allow', 'public', 'secret'):
            self.assertTrue(is_local_field(key, LOCAL_FIELDS['aprs_srv']), key)
        self.assertFalse(is_local_field('feed_is', LOCAL_FIELDS['aprs_srv']))     # counter-check
        self.assertEqual(POPT_CFG.get_default_CFG_by_key('aprs_srv'), getNew_APRS_srv_cfg())
        self.assertEqual(set(e['path'].split('.', 1)[1] for e in schema.ENTRIES), set(getNew_APRS_srv_cfg()))
        self.assertTrue(all(not e['remote'] for e in schema.ENTRIES))
        self.assertTrue([e for e in schema.ENTRIES if e['path'] == 'aprs_srv.secret'][0]['secret'])


class TestStationWiring(unittest.TestCase):
    """ APRSmain: off by default; feed of RF with qAR; a program's message goes to the store without any
    transmission (MUSS-2) """

    def test_wiring(self):
        from unittest import mock
        from cfg.popt_config import POPT_CFG
        from tests.aprs_fakes import aprs_cfg_patch, make_aprs_main, FakeIS, ax25_conf
        with aprs_cfg_patch():
            aprs, handler = make_aprs_main()
            self.assertEqual(aprs.srv_status(), {'running': False, 'problem': 'off'})
            fed = []
            fake = mock.Mock(name='srv')
            fake.name = 'MD9DIG'
            fake.feed = lambda line, pack, source: fed.append((line, source))
            aprs._srv = fake
            aprs.aprs_ax25frame_rx(0, ax25_conf('MD1ABC', 'APRS', ['MD9XYZ*'], '>hello'))
            self.assertEqual(fed[0], ('MD1ABC>APRS,MD9XYZ*,qAR,MD9DIG:>hello', 'rf'))
            ais = FakeIS()
            aprs._ais = ais
            sms = aprs.aprs_sms
            notified = []
            sms.register_callback(notified.append)
            pack = {'from': 'MD1ABC', 'to': 'APRS', 'format': 'message', 'addresse': 'MD9DIG',
                    'message_text': 'hi{12', 'raw': 'MD1ABC>APRS,qAC,MD9DIG::MD9DIG   :hi{12'}
            aprs._srv_client_packet(dict(pack), True)
            aprs._srv_client_packet(dict(pack), True)          # duplicate
            aprs._srv_client_packet(dict(pack, message_text='x{13'), False)     # no server password
            msgs = sms.aprs_msg_pool['message']
            self.assertEqual([m['msgNo'] for m in msgs], ['12'])
            self.assertEqual(notified, [])
            self.assertEqual(ais.lines, [])
            self.assertEqual([p.sent for p in handler.ports.values()], [[]])
            aprs.srv_stop()
            with mock.patch.object(POPT_CFG, 'get_CFG_aprs_srv',
                                   lambda: {'on': True, 'bind': '10.0.0.2', 'secret': ''}):
                self.assertEqual(aprs.srv_apply(), (False, 'no_secret'))


class TestSecurityFailsClosed(unittest.TestCase):
    """ SECURITY>APRS-6 MUSS-1 (B-0318): a raising get_security() never lets anything through """

    def test_get_security_raises(self):
        def boom():
            raise RuntimeError('broken')
        sec = APRSServerSecurity(get_security=boom)
        self.assertFalse(sec.admit('203.0.113.5'))
        self.assertFalse(sec.check_first('203.0.113.5', b'user MD1ABC'))
        self.assertFalse(sec.allow_tx('203.0.113.5'))
        self.assertFalse(sec.external)
        for _ in range(5):
            sec.login_fail('203.0.113.5', 'MD1ABC', 'bad_secret')
        self.assertGreater(sec.login_wait('203.0.113.5', 'MD1ABC'), 0)     # own brake locks

    def test_active_system_without_method(self):
        sec = APRSServerSecurity(get_security=lambda: type('S', (), {'active': True})())
        self.assertFalse(sec.admit('203.0.113.5'))
        self.assertFalse(sec.allow_tx('203.0.113.5'))

    def test_documented_off_state_passes(self):
        sec = APRSServerSecurity(get_security=lambda: type('S', (), {'active': False})())
        self.assertTrue(sec.admit('10.0.0.5'))
        self.assertTrue(sec.check_first('10.0.0.5', b'user MD1ABC'))
        self.assertEqual(sec.login_wait('10.0.0.5', 'MD1ABC'), 0.0)

    def test_not_allowed_is_reported(self):
        stub = SecStub()
        srv = APRSServer(dict(getNew_APRS_srv_cfg(), bind='10.0.0.2', secret='x', allow=['10.0.0.0/24']),
                         'MD9SRV-10', security=APRSServerSecurity(get_security=lambda: stub))
        self.assertFalse(srv._allowed_addr('203.0.113.5'))
        srv.sec.not_allowed('::ffff:203.0.113.5')
        self.assertEqual(stub.names('report')[-1][1], ('aprs_srv', '203.0.113.5', 'not_whitelisted'))

class TestPublicNotice(unittest.TestCase):
    def test_notice_once_and_done(self):
        stub = SecStub()
        states = []
        stub.admin = type('A', (), {'notice_state': lambda self, ids, st, who='': states.append((ids, st))})()
        sec = APRSServerSecurity(get_security=lambda: stub)
        sec.public_notice(True)
        self.assertEqual(stub.names('notice')[0][2]['key'], 'aprs|srv_public')
        sec.public_notice(False)
        self.assertEqual(states, [([7], 'done')])


if __name__ == '__main__':
    unittest.main()


class _Active:
    """ security system with master switch (is_active), counting like SecStub """

    def __init__(self, on=True, boom=False):
        self.active = True
        self.on, self.boom, self.calls = on, boom, []

    def is_active(self):
        if self.boom:
            raise RuntimeError('state broken')
        return self.on

    def __getattr__(self, name):
        def fnc(*a, **kw):
            self.calls.append((name, a))
            return 0.0 if name.startswith('login_wait') else True
        return fnc


class TestHardeningR40(unittest.TestCase):
    """ SECURITY>APRS-9 (R40) """

    def _five_fails(self, sec, ip='203.0.113.5'):
        for _ in range(5):
            sec.login_fail(ip, 'MD1ABC', 'bad_secret')

    def test_system_switched_off_own_brake(self):
        """ SOLL-1: active True but is_active() False -> the own FailLock brakes """
        stub = _Active(on=False)
        sec = APRSServerSecurity(get_security=lambda: stub)
        self.assertFalse(sec.external)
        self._five_fails(sec)
        self.assertGreater(sec.login_wait('203.0.113.5', 'MD1ABC'), 0)
        self.assertFalse(sec.admit('203.0.113.5'))
        self.assertEqual(stub.calls, [])

    def test_active_system_own_brake_too(self):
        """ MUSS-1: also with the system on, the own FailLock counts and brakes """
        stub = _Active(on=True)
        sec = APRSServerSecurity(get_security=lambda: stub)
        self.assertTrue(sec.external)
        self._five_fails(sec, '192.168.1.5')                 # private address, too
        self.assertGreater(sec.login_wait('192.168.1.5', 'MD1ABC'), 0)
        self.assertFalse(sec.admit('192.168.1.5'))

    def test_state_raises_fails_closed(self):
        sec = APRSServerSecurity(get_security=lambda: _Active(boom=True))
        self.assertFalse(sec.admit('203.0.113.5'))
        self.assertFalse(sec.external)

    def test_ipv6_per_64(self):
        sec = APRSServerSecurity(get_security=lambda: None)
        for n in range(1, 6):
            sec.login_fail(f'2001:db8::{n}', 'MD1ABC', 'bad_secret')
        self.assertFalse(sec.admit('2001:db8::abcd'))
        self.assertTrue(sec.admit('2001:db8:1::1'))
        self.assertEqual(brake_key('::ffff:198.51.100.7'), '198.51.100.7')
        self.assertEqual(brake_key('::1'), '::1')

    def test_wait_per_address_only(self):
        """ SOLL-2: no wait per call - a stranger cannot lock out the real user by his call """
        stub = _Active(on=True)
        sec = APRSServerSecurity(get_security=lambda: stub)
        sec.login_wait('203.0.113.5', 'MD1ABC')
        self.assertEqual([c[0] for c in stub.calls], ['login_wait_ip'])

    def _srv(self, **cfg):
        stub = SecStub()
        sec = APRSServerSecurity(get_security=lambda: stub)
        base = dict(getNew_APRS_srv_cfg(), secret=aprs_server.hash_secret('a-long-server-pw'))
        return APRSServer(dict(base, **cfg), 'MD9SRV-10', security=sec), stub

    def test_short_password_without_pbkdf2(self):
        srv, stub = self._srv()
        with mock.patch.object(aprs_server, 'verify_secret', return_value=False) as ver:
            client, peer = _fake_client(srv, '203.0.113.5')
            srv._line(client, b'user MD1ABC pass short', time.time())
            peer.close()
        ver.assert_not_called()
        self.assertEqual(srv.counts['login_fail'], 1)
        self.assertEqual(len(stub.names('report')), 1)

    def test_pbkdf2_budget(self):
        srv, _stub = self._srv()
        with mock.patch.object(aprs_server, 'verify_secret', return_value=False) as ver:
            for n in range(aprs_server.PBKDF2_BUDGET + 4):
                client, peer = _fake_client(srv, f'203.0.113.{n + 10}')
                srv._line(client, b'user MD1ABC pass a-wrong-long-password', time.time())
                self.assertEqual(client.sock.fileno(), -1)
                peer.close()
        self.assertEqual(ver.call_count, aprs_server.PBKDF2_BUDGET)
        self.assertEqual(srv.counts['busy'], 4)
        self.assertEqual(srv.counts['login_fail'], aprs_server.PBKDF2_BUDGET)   # busy is no failed login
        # loopback still logs in while the budget is used up (without the password check)
        client, peer = _fake_client(srv, '127.0.0.1')
        srv._line(client, b'user MD1ABC pass a-long-server-pw', time.time())
        self.assertTrue(client.logged_in)
        self.assertFalse(client.secret_ok)
        peer.close()

    def test_loopback_own_slots(self):
        """ SOLL-3: outside clients fill the pre-login slots, 127.0.0.1 still gets in """
        srv, _stub = self._srv(bind='192.168.1.2', allow=['203.0.113.0/24'], public=True, max_clients=4)
        srv._sel = selectors.DefaultSelector()
        peers = []

        class LSock:
            def __init__(self, ip):
                self.ip = ip

            def accept(self):
                a, b = socket.socketpair()
                peers.append(b)
                return a, (self.ip, 40000)
        try:
            for n in range(4):
                srv._lsock = LSock(f'203.0.113.{n + 1}')
                srv._accept()
            outside = len(srv._clients)
            self.assertEqual(outside, 2)                     # pre-login limit max_clients // 2
            for c in list(srv._clients.values()):
                c.logged_in = True
            for _ in range(3):
                srv._lsock = LSock('203.0.113.1')
                srv._accept()
            self.assertEqual(sum(1 for c in srv._clients.values() if c.ip == '203.0.113.1'),
                             aprs_server.MAX_PER_IP)           # at most 2 per outside address
            outside = len(srv._clients)
            for _ in range(aprs_server.LOOPBACK_MAX + 1):
                srv._lsock = LSock('127.0.0.1')
                srv._accept()
            self.assertEqual(len(srv._clients) - outside, aprs_server.LOOPBACK_MAX)
        finally:
            for c in list(srv._clients.values()):
                c.sock.close()
            for p in peers:
                p.close()

    def test_bad_allow_does_not_start(self):
        """ SOLL-4: only unreadable allow entries must not mean 'no list' (= wider reach) """
        base = dict(getNew_APRS_srv_cfg(), bind='192.168.1.2', secret='x', public=True)
        self.assertEqual(aprs_server.check_config(dict(base, allow=['kaputt'])), 'bad_allow')
        self.assertEqual(aprs_server.check_config(dict(base, allow=['192.168.1.0/24', 'x'])), 'bad_allow')
        self.assertEqual(aprs_server.check_config(dict(base, allow=['192.168.1.0/24', ' '])), '')

    def test_bind_error_closes_socket(self):
        srv, _stub = self._srv(port=10093 + 341)
        fake = mock.MagicMock()
        fake.bind.side_effect = OSError(98, 'in use')
        with mock.patch.object(aprs_server.socket, 'socket', return_value=fake):
            self.assertEqual(srv.start(), (False, 'bind_failed'))
        fake.close.assert_called_once()
