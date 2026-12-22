"""PRIO 56 S1/S2: converse host link over TCP (cli/converse_tcp.py), config of 'tcp' partners, the radio
boundary of the engine (internet lines stay off the air) and the fallback way of LocalConverse.
TCP only on 127.0.0.1, test ports 10093+n, a small fake conversd in a thread. Made-up values only:
callsigns MD<n>xxx, RFC 5737 addresses in configs (never dialed)."""
import random
import socket
import threading
import time
import unittest
from collections import deque
from types import SimpleNamespace
from unittest.mock import patch

from cfg import log_helpers
from cfg.converse_cfg import normalize_host_link, parse_tcp_target, tcp_target_text
from cli.LocalConverse import TCP_LOGIN
from cli.converse_tcp import TcpHostLink, TcpNet, TcpServer, plain_ip
from converse import hostproto as hp
from converse.engine import ConverseEngine
from test_converse_links import Clock, Wire, station, link_cfg, cfg

PORT_BASE = 10093 + 60


def wait_for(cond, timeout=5.0, step=0.02, tick=None):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if tick is not None:
            tick()
        if cond():
            return True
        time.sleep(step)
    return cond()


class FakeConversd:
    """ Accepts one connection at a time on 127.0.0.1; answers /..HOST with its own HOST line """

    def __init__(self, name='mdtcp', answer=True):
        self.name = name
        self.answer = answer
        self.got = []
        self.conns = []
        self.srv = None
        for n in range(20):
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(('127.0.0.1', PORT_BASE + n))
            except OSError:
                s.close()
                continue
            self.srv, self.port = s, PORT_BASE + n
            break
        if self.srv is None:
            raise unittest.SkipTest('no free test port 10093+60..79')
        self.srv.listen(4)
        self.srv.settimeout(0.2)
        self._stop = False
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        while not self._stop:
            try:
                conn, _addr = self.srv.accept()
            except (socket.timeout, OSError):
                continue
            self.conns.append(conn)
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn):
        buf = b''
        conn.settimeout(0.2)
        while not self._stop:
            try:
                data = conn.recv(4096)
            except socket.timeout:
                continue
            except OSError:
                return
            if not data:
                return
            buf += data
            while b'\r' in buf:
                line, buf = buf.split(b'\r', 1)
                self.got.append(line)
                if self.answer and line.startswith(b'/\xff\x80HOST '):
                    conn.sendall(hp.fmt('host', self.name, hp.REV, hp.FEATURES).encode('latin-1'))

    def send(self, data: bytes):
        for c in list(self.conns):
            c.sendall(data)

    def close_clients(self):
        for c in self.conns:
            try:
                c.shutdown(socket.SHUT_RDWR)
                c.close()
            except OSError:
                pass
        self.conns = []

    def stop(self):
        self._stop = True
        self.close_clients()
        self.srv.close()
        self._thread.join(timeout=2)


def free_port() -> int:
    """ A test port nobody listens on (refused at once). Probed with SO_REUSEADDR like the server binds:
    ports of the tests before in TIME_WAIT are free for it (without: 'no free test port' after a few
    runs); a port another process listens on stays busy. Random order: two suites at once on one host
    rarely pick the same port (R40, flaky test_login_deadline). """
    for n in random.sample(range(20, 40), 20):
        s = socket.socket()
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(('127.0.0.1', PORT_BASE + n))
        except OSError:
            continue
        finally:
            s.close()
        return PORT_BASE + n
    raise unittest.SkipTest('no free test port')


class TestConfig(unittest.TestCase):

    def test_tcp_entry(self):
        e = normalize_host_link({'name': 'bb1', 'mode': 'tcp', 'addr': '192.0.2.10', 'tcp_port': 10093})
        self.assertEqual((e['call'], e['addr'], e['tcp_port'], e['fallback'], e['to_radio']),
                         ('', '192.0.2.10', 10093, '', False))
        e = normalize_host_link({'name': 'bb1', 'call': 'md2nod', 'mode': 'tcp', 'addr': 'Conv.Example.NET',
                                 'fallback': 'l4', 'to_radio': True})
        self.assertEqual((e['addr'], e['tcp_port'], e['fallback'], e['to_radio']),
                         ('conv.example.net', 3600, 'l4', True))
        for bad in ({'addr': ''}, {'addr': 'bad..name'}, {'addr': '192.0.2.1', 'tcp_port': 0},
                    {'addr': '192.0.2.1', 'tcp_port': True}, {'addr': '192.0.2.1', 'fallback': 'l4'},  # no call
                    {'addr': '192.0.2.1', 'fallback': 'x', 'call': 'MD2NOD'},
                    {'addr': '192.0.2.1', 'fallback': 'l2', 'call': 'MD2NOD'}):     # l2 needs a port
            self.assertIsNone(normalize_host_link(dict({'name': 'bb1', 'mode': 'tcp'}, **bad)), bad)
        self.assertIsNone(normalize_host_link({'name': 'x', 'call': '', 'mode': 'l2', 'port_id': 0}))
        old = normalize_host_link({'name': 'md2nod', 'call': 'MD2NOD', 'mode': 'l2', 'port_id': 0})
        self.assertNotIn('addr', old)                       # other partners unchanged
        self.assertTrue(old['call'])

    def test_target_text(self):
        self.assertEqual(parse_tcp_target('192.0.2.1'), ('192.0.2.1', 3600))
        self.assertEqual(parse_tcp_target('host.example.net:10093'), ('host.example.net', 10093))
        self.assertEqual(parse_tcp_target('[2001:db8::1]:10094'), ('2001:db8::1', 10094))
        self.assertEqual(parse_tcp_target('2001:db8::1'), ('2001:db8::1', 3600))
        for bad in ('', 'a b', 'host:x', 'host:0', '[2001:db8::1', '1.2.3', 'x' * 300):
            self.assertIsNone(parse_tcp_target(bad), bad)
        self.assertEqual(tcp_target_text('2001:db8::1', 3600), '[2001:db8::1]:3600')


# ---------------------------------------------------------------------------------- radio boundary
class LinkNet:
    """ Links between engines in memory, with the radio boundary flags of link_open """

    def __init__(self):
        self.q = deque()

    def link(self, a, b, a_kw=None, b_kw=None):
        id_a, id_b = f"to-{b.hostname}", f"from-{a.hostname}"
        b.link_open(id_b, lambda d: self.q.append((a, id_a, d)), None, peer=a.hostname, **(b_kw or {}))
        a.link_open(id_a, lambda d: self.q.append((b, id_b, d)), None, peer=b.hostname, outgoing=True,
                    **(a_kw or {}))
        self.pump()

    def pump(self):
        n = 0
        while self.q and n < 10000:
            eng, link_id, data = self.q.popleft()
            n += 1
            for line in data.split(b'\r'):
                if line:
                    eng.link_input(link_id, line)


class User:
    def __init__(self, engine, call, **kw):
        self.engine = engine
        self.sent = []
        engine.login(self, call, self.sent.append, **kw)

    def say(self, text):
        self.engine.on_line(self, text.encode())

    def out(self):
        data = b''.join(self.sent).decode('UTF-8', 'replace')
        self.sent.clear()
        return data


class TestRadioBoundary(unittest.TestCase):
    """ P (PoPT) has an internet partner N (TCP) and a radio partner R (AX.25) """

    def setUp(self):
        clock = Clock()
        self.net = LinkNet()
        self.N = ConverseEngine(hostname='mdnet', version='9.9', clock=clock)
        self.P = ConverseEngine(hostname='mdpop', version='9.9', clock=clock)
        self.R = ConverseEngine(hostname='mdrad', version='9.9', clock=clock)

    def _build(self, to_radio=False):
        self.net.link(self.P, self.N, a_kw=dict(on_air=False, net=not to_radio))
        self.net.link(self.P, self.R)
        self.n = User(self.N, 'MD1NNN')
        self.r = User(self.R, 'MD1RRR')
        self.air = User(self.P, 'MD1AIR', on_air=True)
        self.tel = User(self.P, 'MD1TEL')
        self.net.pump()
        for u in (self.n, self.r, self.air, self.tel):
            u.out()

    def test_internet_lines_stay_off_the_air(self):
        self._build()
        self.n.say('from the internet')
        self.net.pump()
        self.assertIn('from the internet', self.tel.out())
        self.assertEqual(self.air.out(), '')
        self.assertEqual(self.r.out(), '')
        self.assertGreater(self.P.stats['net_held'], 0)
        # radio to internet is fine, and both local users see it
        self.r.say('from the radio')
        self.net.pump()
        self.assertIn('from the radio', self.n.out())
        self.assertIn('from the radio', self.air.out())
        self.assertIn('from the radio', self.tel.out())

    def test_internet_users_are_not_announced_on_the_air(self):
        self._build()
        User(self.N, 'MD1NEW')
        self.net.pump()
        self.assertIn('md1new', self.tel.out())
        self.assertEqual(self.air.out(), '')
        self.assertEqual(self.r.out(), '')

    def test_to_radio_lets_them_through(self):
        self._build(to_radio=True)
        self.n.say('trusted backbone')
        self.net.pump()
        for u in (self.air, self.tel, self.r):
            self.assertIn('trusted backbone', u.out())

    def test_internet_link_loss_not_told_on_the_air(self):
        self._build()
        self.P.link_close('to-mdnet', 'gone')
        self.net.pump()
        self.assertIn('md1nnn', self.tel.out())
        self.assertEqual(self.air.out(), '')
        self.assertEqual(self.r.out(), '')


# ---------------------------------------------------------------------------------- transport
class FakeFacade:
    def __init__(self):
        self.lines = []
        self.lost = threading.Event()
        self.reasons = []

    def link_line(self, conn, line):
        self.lines.append(bytes(line))
        return True

    def note_close_reason(self, conn, reason):
        self.reasons.append(reason)

    def link_lost(self, conn):
        self.lost.set()


class TestTransport(unittest.TestCase):

    def setUp(self):
        self.net = TcpNet()
        self.addCleanup(self.net.stop)

    def test_connect_send_receive_close(self):
        srv = FakeConversd()
        self.addCleanup(srv.stop)
        fac = FakeFacade()
        link = TcpHostLink(fac, 'bb1', '127.0.0.1', srv.port, net=self.net)
        link.dial()
        self.assertTrue(wait_for(lambda: link.l3_state_id == 5))
        self.assertTrue(link.send_data(b'/\xff\x80HOST mdpop 9.9 n\r'))
        self.assertTrue(wait_for(lambda: srv.got))
        self.assertTrue(wait_for(lambda: fac.lines))
        self.assertTrue(fac.lines[0].startswith(b'/\xff\x80HOST mdtcp'))
        self.assertEqual(link.get_tx_buff_len, 0)
        srv.close_clients()
        self.assertTrue(fac.lost.wait(5))
        self.assertIn('closed by partner', fac.reasons)
        self.assertEqual(link.l3_state_id, 0)
        self.assertFalse(link.send_data(b'x\r'))

    def test_refused_and_blocked(self):
        fac = FakeFacade()
        TcpHostLink(fac, 'bb1', '127.0.0.1', free_port(), net=self.net).dial()
        self.assertTrue(fac.lost.wait(5))
        self.assertTrue(fac.reasons[0].startswith('tcp_refused'), fac.reasons)
        fac = FakeFacade()
        sec = SimpleNamespace(allow_tx=lambda service, ip: False, register_service=lambda *a, **k: None)
        with patch('cli.converse_tcp._security', return_value=sec):
            TcpHostLink(fac, 'bb1', '127.0.0.1', free_port(), net=self.net).dial()
            self.assertTrue(fac.lost.wait(5))
        self.assertTrue(fac.reasons[0].startswith('tcp_blocked'), fac.reasons)

    def test_security_errors_mean_no_connect(self):
        """ fail closed (DEV-Security MUSS-1/-2): no socket.connect when the check throws or the
        security system is missing """
        # every error is seen: the global log throttle would hide it from the second run on (R40, 20 runs)
        p = patch.object(log_helpers, '_THROTTLE', log_helpers.Throttle())
        p.start()
        self.addCleanup(p.stop)

        def boom(*a, **k):
            raise RuntimeError('security down')
        cases = (('allow_tx throws', SimpleNamespace(allow_tx=boom, register_service=lambda *a, **k: None,
                                                     count=lambda *a, **k: None), None),
                 ('no security', None, None),
                 ('get_security throws', None, boom))
        for label, sec, side in cases:
            fac = FakeFacade()
            target = patch('cli.converse_tcp._security', side_effect=side) if side else \
                patch('cli.converse_tcp._security', return_value=sec)
            with target, patch('socket.socket.connect') as connect, self.assertLogs('PoPT', 'ERROR') as cm:
                link = TcpHostLink(fac, 'bb1', '127.0.0.1', free_port(), net=self.net)
                link._connect()                     # in this thread: the log is caught here
            self.assertFalse(connect.called, label)
            self.assertTrue(fac.lost.is_set(), label)
            self.assertTrue(fac.reasons[0].startswith('tcp_blocked'), (label, fac.reasons))
            self.assertTrue(cm.output, label)

    def test_disconnect_by_us(self):
        srv = FakeConversd()
        self.addCleanup(srv.stop)
        fac = FakeFacade()
        link = TcpHostLink(fac, 'bb1', '127.0.0.1', srv.port, net=self.net)
        link.dial()
        self.assertTrue(wait_for(lambda: link.l3_state_id == 5))
        link.conn_disco()
        self.assertTrue(fac.lost.is_set())
        self.assertTrue(wait_for(lambda: self.net.count() == 0))

    def test_full_send_queue_closes(self):
        srv = FakeConversd()
        self.addCleanup(srv.stop)
        fac = FakeFacade()
        link = TcpHostLink(fac, 'bb1', '127.0.0.1', srv.port, net=self.net)
        link.dial()
        self.assertTrue(wait_for(lambda: link.l3_state_id == 5))
        with patch('cli.converse_tcp.TX_MAX', 10):
            self.assertFalse(link.send_data(b'x' * 11))
        self.assertTrue(fac.lost.wait(5))
        self.assertIn('send queue full', fac.reasons)


# ---------------------------------------------------------------------------------- LocalConverse
class TestLocalConverse(unittest.TestCase):

    def setUp(self):
        patcher = patch('cli.cli_main.cliMain.DefaultCLI.__init__', lambda self, conn: None)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.clock = Clock()
        self.wire = Wire()
        self.peers = {}

    def tick(self, *stations):
        self.clock.t += 1
        for s in stations:
            s.lc.tick()
        self.wire.pump()

    def test_dial_over_tcp_and_handshake(self):
        srv = FakeConversd()
        self.addCleanup(srv.stop)
        tcp = dict(name='mdtcp', call='', mode='tcp', addr='127.0.0.1', tcp_port=srv.port)
        A = station('md1nod', self.wire, self.clock, cfg(host_links=[tcp]), self.peers)
        self.addCleanup(A.lc.shutdown_links)
        self.assertTrue(wait_for(lambda: A.lc.link_rows()[0]['state'] == 'up', tick=lambda: self.tick(A)))
        self.assertFalse(any(line == b'convers' for line in srv.got))       # no node prompt over TCP
        self.assertTrue(srv.got[0].startswith(b'/\xff\x80HOST md1nod'))
        items = A.lc.engine.link_items()
        self.assertEqual((items[0]['net'], items[0]['on_air']), (True, False))
        row = A.lc.link_rows()[0]
        self.assertEqual((row['addr'], row['tcp_port'], row['way']), ('127.0.0.1', srv.port, 'main'))

    def test_to_radio_partner_is_no_internet_link(self):
        srv = FakeConversd()
        self.addCleanup(srv.stop)
        tcp = dict(name='mdtcp', call='', mode='tcp', addr='127.0.0.1', tcp_port=srv.port, to_radio=True)
        A = station('md1nod', self.wire, self.clock, cfg(host_links=[tcp]), self.peers)
        self.addCleanup(A.lc.shutdown_links)
        self.assertTrue(wait_for(lambda: A.lc.link_rows()[0]['state'] == 'up', tick=lambda: self.tick(A)))
        self.assertFalse(A.lc.engine.link_items()[0]['net'])

    def test_fallback_to_ax25_when_tcp_fails(self):
        tcp = dict(name='md2nod', call='MD2NOD', mode='tcp', addr='127.0.0.1', tcp_port=free_port(),
                   fallback='l2', port_id=1)
        A = station('md1nod', self.wire, self.clock, cfg(host_links=[tcp]), self.peers)
        B = station('md2nod', self.wire, self.clock,
                    cfg(host_links=[link_cfg('md1nod', 'MD1NOD', mode='accept', port_id=1)]), self.peers)
        self.addCleanup(A.lc.shutdown_links)
        self.assertTrue(wait_for(lambda: A.lc.link_rows()[0]['way'] == 'fallback', tick=lambda: self.tick(A, B)))
        self.assertTrue(A.lc.link_history('md2nod')[-1]['event'] in ('fallback', 'connecting', 'up'))
        for _ in range(6):
            self.tick(A, B)
        self.assertEqual(A.dialed[0][:2], ('MD2NOD', 'MD1NOD'))
        self.assertEqual(A.lc.link_rows()[0]['state'], 'up')
        self.assertEqual(A.lc.engine.link_items()[0]['net'], False)       # AX.25 is no internet link
        # the fallback ends: TCP is tried again (the backbone), on the retry clock
        A.lc._permlinks.get('md2nod').handle.conn_disco()
        self.wire.pump()
        self.assertEqual(A.lc.link_rows()[0]['way'], 'main')

    def test_user_on_radio_port(self):
        A = station('md1nod', self.wire, self.clock, cfg(), self.peers)
        A.lc._port_handler.get_port_by_index.return_value = SimpleNamespace(is_virtual_port=True)
        self.assertFalse(A.lc._on_air(SimpleNamespace(port_id=1)))
        A.lc._port_handler.get_port_by_index.return_value = SimpleNamespace(is_virtual_port=False)
        with patch('cfg.popt_config.POPT_CFG.get_port_CFG_fm_id', return_value={'parm_PortTyp': 'KISSSER'}):
            self.assertTrue(A.lc._on_air(SimpleNamespace(port_id=1)))
        with patch('cfg.popt_config.POPT_CFG.get_port_CFG_fm_id', return_value={'parm_PortTyp': 'TELNET'}):
            self.assertFalse(A.lc._on_air(SimpleNamespace(port_id=1)))
        self.assertTrue(A.lc._on_air(SimpleNamespace(port_id=None, net_label='NET/ROM')))



# ---------------------------------------------------------------------------------- S2: server
class FakeSec:
    """ Security stub: records accept/report/check_data/audit; answers as set """

    def __init__(self, accept=True, check=True):
        self.ok_accept, self.ok_check = accept, check
        self.calls = []

    def __getattr__(self, name):
        def call(*a, **k):
            self.calls.append((name,) + a)
            if name == 'accept':
                return self.ok_accept(*a) if callable(self.ok_accept) else self.ok_accept
            if name == 'check_data':
                return self.ok_check
            if name == 'allow_tx':
                return True
            return None
        return call

    def kinds(self, name):
        return [c for c in self.calls if c[0] == name]


def raw_client(port, data=b'', wait=0.0):
    """ A plain TCP client on 127.0.0.1 (the 'partner'); returns the socket """
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)     # no name lookup in the client
    s.settimeout(3)
    s.connect(('127.0.0.1', port))
    if data:
        s.sendall(data)
    if wait:
        time.sleep(wait)
    return s


def closed_by_server(sock, timeout=5.0) -> bool:
    sock.settimeout(timeout)
    try:
        while True:
            data = sock.recv(4096)
            if not data:
                return True
    except (socket.timeout, OSError) as ex:
        return not isinstance(ex, socket.timeout)


class TestServer(unittest.TestCase):
    """ TcpServer + TcpNet without LocalConverse: who gets in (DEV-Security (a)/(b)) """

    def setUp(self):
        from cfg import log_helpers
        p = patch.object(log_helpers, '_THROTTLE', log_helpers.Throttle())     # every warning is seen
        p.start()
        self.addCleanup(p.stop)
        self.net = TcpNet()
        self.addCleanup(self.net.stop)
        self.links = []
        self.port = free_port()
        self.srv = TcpServer(self._on_link, net=self.net)
        self.addCleanup(self.srv.stop)
        self.sec = FakeSec()
        p = patch('cli.converse_tcp._security', side_effect=lambda: self.sec)
        p.start()
        self.addCleanup(p.stop)

    def _on_link(self, name, sock, ip, port):
        fac = FakeFacade()
        link = TcpHostLink.accepted(fac, name, sock, ip, port, net=self.net)
        self.links.append((link, fac))
        link.start()
        return True

    def test_off_by_default_and_only_partners(self):
        self.srv.configure(False, '127.0.0.1', self.port, [('bb1', '127.0.0.1')])
        self.assertFalse(self.srv.listening)
        with self.assertRaises(OSError):
            raw_client(self.port)
        # a partner with another address: 127.0.0.1 is unknown -> not_whitelisted, closed, no link
        self.srv.configure(True, '127.0.0.1', self.port, [('bb1', '192.0.2.5')])
        self.assertTrue(wait_for(lambda: self.srv.listening))
        with self.assertLogs('PoPT', 'WARNING') as cm:
            c = raw_client(self.port)
            self.assertTrue(closed_by_server(c))
        c.close()
        self.assertEqual(self.links, [])
        self.assertEqual(self.sec.kinds('accept')[0][1:3], ('converse_tcp', '127.0.0.1'))
        self.assertEqual([k[3] for k in self.sec.kinds('report')], ['not_whitelisted'])
        self.assertIn('no host link partner', '\n'.join(cm.output))

    def test_security_says_no_or_fails(self):
        self.srv.configure(True, '127.0.0.1', self.port, [('bb1', '127.0.0.1')])
        for label, accept in (('banned', False), ('throws', lambda *a: 1 / 0)):
            self.sec.ok_accept = accept
            c = raw_client(self.port)
            self.assertTrue(closed_by_server(c), label)
            c.close()
            self.assertEqual(self.links, [], label)
            self.assertFalse(self.sec.kinds('report'), label)     # the security system reports itself

    def test_partner_gets_in_and_must_say_host(self):
        self.srv.configure(True, '127.0.0.1', self.port, [('bb1', '127.0.0.1')])
        c = raw_client(self.port, b'convers\r/\xff\x80HOST md2pop 9.9 n\r')
        self.addCleanup(c.close)
        self.assertTrue(wait_for(lambda: self.links and self.links[0][1].lines))
        link, fac = self.links[0]
        self.assertTrue(link.incoming)
        self.assertEqual(fac.lines, [b'/\xff\x80HOST md2pop 9.9 n'])      # 'convers' never reaches the engine
        self.assertEqual(self.sec.kinds('check_data')[0][1:3], ('converse_tcp', '127.0.0.1'))
        self.assertTrue(link.send_data(b'/\xff\x80HOST md1pop 9.9 n\r'))
        c.settimeout(3)
        self.assertTrue(c.recv(100).startswith(b'/\xff\x80HOST md1pop'))

    def test_a_broken_link_does_not_end_the_thread(self):
        """ R40 SOLL-4: an exception in the work of one link drops that link, not the thread and server """
        from cli import converse_tcp
        self.srv.configure(True, '127.0.0.1', self.port, [('bb1', '127.0.0.1')])
        real = converse_tcp.TcpHostLink.received
        broken = []

        def received(link, data):
            if not broken:
                broken.append(link)
                raise RuntimeError('test')
            return real(link, data)

        with patch.object(converse_tcp.TcpHostLink, 'received', received), \
                self.assertLogs('PoPT', 'ERROR') as logs:
            c1 = raw_client(self.port, b'/\xff\x80HOST md2pop 9.9 n\r')
            self.assertTrue(closed_by_server(c1))
            c1.close()
            c2 = raw_client(self.port, b'/\xff\x80HOST md2pop 9.9 n\r')
            self.addCleanup(c2.close)
            self.assertTrue(wait_for(lambda: any(l is not broken[0] and f.lines for l, f in self.links)))
        self.assertIn('failed', '\n'.join(logs.output))

    def test_foreign_protocol_and_no_host_line(self):
        self.srv.configure(True, '127.0.0.1', self.port, [('bb1', '127.0.0.1')])
        self.sec.ok_check = False                       # e.g. HTTP: the security system says so
        c = raw_client(self.port, b'GET / HTTP/1.0\r\n\r\n')
        self.assertTrue(closed_by_server(c))
        c.close()
        self.assertTrue(self.links[0][1].lost.wait(3))
        self.assertIn('tcp_blocked: foreign protocol', self.links[0][1].reasons)
        self.assertEqual(self.links[0][1].lines, [])
        self.assertFalse([k for k in self.sec.kinds('report') if k[3] == 'protocol_probe'])  # never ourselves
        self.sec.ok_check = True
        with self.assertLogs('PoPT', 'WARNING'):
            c = raw_client(self.port, b'hello there\r')
            self.assertTrue(closed_by_server(c))
        c.close()
        self.assertEqual([k[3] for k in self.sec.kinds('report')], ['decode_error'])
        self.assertEqual(self.links[1][1].lines, [])

    def test_names_resolved_outside_the_accept_path(self):
        with patch('socket.getaddrinfo', return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, '',
                                                        ('127.0.0.1', 0))]) as gai:
            self.srv.configure(True, '127.0.0.1', self.port, [('bb1', 'conv.example.net')])
            self.assertTrue(wait_for(lambda: self.srv.peer_of('127.0.0.1') == 'bb1'))
        self.assertEqual(gai.call_args[0][0], 'conv.example.net')
        self.assertEqual(self.srv.peer_of('::ffff:127.0.0.1'), 'bb1')
        with patch('socket.getaddrinfo', side_effect=AssertionError('lookup in the accept path')):
            c = raw_client(self.port, b'/\xff\x80HOST md2pop 9.9 n\r')
            self.addCleanup(c.close)
            self.assertTrue(wait_for(lambda: self.links and self.links[0][1].lines))

    def test_setup_check(self):
        self.srv.configure(True, '127.0.0.1', self.port, [('bb1', '127.0.0.1'), ('bb2', '198.51.100.7')])
        self.assertEqual(self.sec.kinds('register_check')[0][1], 'converse_tcp')
        self.assertEqual(self.srv.setup_hints(), [])            # loopback only
        self.srv.bind = '0.0.0.0'
        with patch('cli.converse_tcp.is_public', side_effect=lambda ip: ip == '198.51.100.7'):
            hints = self.srv.setup_hints()
        self.assertEqual(len(hints), 1)
        self.assertEqual(hints[0]['severity'], 'warn')
        self.assertIn('bb2', hints[0]['text'])

    def test_bind_error_is_told(self):
        busy = socket.socket()
        self.addCleanup(busy.close)
        busy.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)     # the port may be in TIME_WAIT
        busy.bind(('127.0.0.1', self.port))
        busy.listen(1)
        with self.assertLogs('PoPT', 'ERROR'):
            self.srv.configure(True, '127.0.0.1', self.port, [])
        self.assertFalse(self.srv.listening)
        self.assertIn(str(self.port), self.srv.error)

    def test_no_address_in_logs(self):
        """ DEV-Logs R39 C1/C2 (log rule 7): refused, blocked, foreign and failing paths never write the
        address on INFO and above, and the close reason has none either """
        with self.assertLogs('PoPT', 'INFO') as cm:
            self.srv.configure(True, '127.0.0.1', self.port, [('bb1', '192.0.2.5')])
            self.assertTrue(wait_for(lambda: self.srv.listening))
            c = raw_client(self.port)                       # unknown address
            self.assertTrue(closed_by_server(c))
            c.close()
            self.srv.configure(True, '127.0.0.1', self.port, [('bb1', '127.0.0.1')])
            c = raw_client(self.port, b'hello\r')          # no HOST line
            self.assertTrue(closed_by_server(c))
            c.close()
            self.sec.ok_accept = lambda *a: 1 / 0          # check throws
            c = raw_client(self.port)
            self.assertTrue(closed_by_server(c))
            c.close()
            fac = FakeFacade()
            sec = SimpleNamespace(allow_tx=lambda service, ip: False, register_service=lambda *a, **k: None)
            with patch('cli.converse_tcp._security', return_value=sec):
                TcpHostLink(fac, 'bb1', '127.0.0.1', free_port(), net=self.net)._connect()
        self.assertEqual(fac.reasons, ['tcp_blocked: banned'])
        text = '\n'.join(cm.output)
        self.assertNotIn('127.0.0.1', text)
        self.assertIn('host-', text)                        # masked instead

    def test_work_queued_while_the_thread_ends_is_not_lost(self):
        """ R40 (flaky test_login_deadline): a listen (or add) queued after the idle check, while the
        network thread was ending, found the thread alive, so no new one started - and the old one left
        it lying: the socket listened in the kernel, nobody ever accepted """
        net = TcpNet()
        self.addCleanup(net.stop)
        lsock = socket.socket()
        lsock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        lsock.bind(('127.0.0.1', free_port()))
        lsock.listen(4)
        lsock.setblocking(False)
        port = lsock.getsockname()[1]
        accepted = threading.Event()

        def on_accept(sock, ip):
            accepted.set()
            sock.close()
        with net._lock:
            net._todo.append(('unlisten',))         # a thread that has nothing to do: it ends at once
            net._start()
            close = net._sel.close

            def close_late():
                net._call('listen', lsock, on_accept)     # comes while the thread ends
                close()
            net._sel.close = close_late
        c = raw_client(port)
        self.addCleanup(c.close)
        self.assertTrue(accepted.wait(10))

    def test_plain_ip(self):
        self.assertEqual(plain_ip('::ffff:192.0.2.1'), '192.0.2.1')
        self.assertEqual(plain_ip('2001:db8::1'), '2001:db8::1')
        self.assertEqual(plain_ip('conv.example.net'), '')


class TestLocalServer(unittest.TestCase):
    """ PoPT <-> PoPT over TCP: A dials, B's server accepts its partner (127.0.0.1) """

    def setUp(self):
        patcher = patch('cli.cli_main.cliMain.DefaultCLI.__init__', lambda self, conn: None)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.clock = Clock()
        self.wire = Wire()
        self.peers = {}
        self.port = free_port()
        self.sec = FakeSec()
        p = patch('cli.converse_tcp._security', side_effect=lambda: self.sec)
        p.start()
        self.addCleanup(p.stop)
        self.audits = []
        sec = SimpleNamespace(audit=lambda service, action, **kw: self.audits.append((action, kw.get('way'))))
        p = patch('core.security.get_security', return_value=sec)
        p.start()
        self.addCleanup(p.stop)

    def tick(self, *stations):
        self.clock.t += 1
        for s in stations:
            s.lc.tick()
        self.wire.pump()

    def server(self, links, **kw):
        B = station('md2nod', self.wire, self.clock,
                    cfg(host_links=links, tcp_listen=True, tcp_bind='127.0.0.1', tcp_listen_port=self.port, **kw),
                    self.peers)
        self.addCleanup(B.lc.shutdown)
        self.assertTrue(wait_for(lambda: B.lc.tcp_server_state()['on']))
        return B

    def test_off_by_default(self):
        B = station('md2nod', self.wire, self.clock, cfg(host_links=[]), self.peers)
        self.assertEqual(B.lc.tcp_server_state(), {'on': False, 'bind': '', 'port': 0, 'error': ''})
        B = station('md3nod', self.wire, self.clock,
                    cfg(host_enabled=False, tcp_listen=True, tcp_listen_port=self.port), self.peers)
        self.assertFalse(B.lc.tcp_server_state()['on'])          # never without the master switch

    def test_popt_to_popt(self):
        B = self.server([dict(name='md1nod', call='', mode='accept', addr='127.0.0.1')])
        A = station('md1nod', self.wire, self.clock,
                    cfg(host_links=[dict(name='md2nod', call='', mode='tcp', addr='127.0.0.1', tcp_port=self.port)]),
                    self.peers)
        self.addCleanup(A.lc.shutdown)
        up = lambda: A.lc.link_rows()[0]['state'] == 'up' and B.lc.link_rows()[0]['state'] == 'up'
        self.assertTrue(wait_for(up, tick=lambda: self.tick(A, B)))
        item = B.lc.engine.link_items()[0]
        self.assertEqual((item['net'], item['on_air']), (True, False))     # radio boundary on both sides
        self.assertIn(('link_up', 'in'), self.audits)
        self.assertIn(('link_up', 'out'), self.audits)
        # one link per partner: a second connection of the same partner replaces the first
        first = B.lc._permlinks.get('md1nod').handle
        c = raw_client(self.port, b'/\xff\x80HOST md1nod 9.9 n\r')
        self.addCleanup(c.close)
        self.assertTrue(wait_for(lambda: first.ended, tick=lambda: self.tick(A, B)))
        self.assertIsNot(B.lc._permlinks.get('md1nod').handle, first)
        self.assertIn(('link_down', 'in'), self.audits)

    def test_second_connection_without_host_keeps_the_link(self):
        """ DEV-Security S2 SOLL-1: an empty connection from the partner's address (NAT, 127.0.0.1)
        never drops the running link; it is closed at the login time """
        B = self.server([dict(name='md1nod', call='', mode='accept', addr='127.0.0.1')])
        A = station('md1nod', self.wire, self.clock,
                    cfg(host_links=[dict(name='md2nod', call='', mode='tcp', addr='127.0.0.1', tcp_port=self.port)]),
                    self.peers)
        self.addCleanup(A.lc.shutdown)
        up = lambda: A.lc.link_rows()[0]['state'] == 'up' and B.lc.link_rows()[0]['state'] == 'up'
        self.assertTrue(wait_for(up, tick=lambda: self.tick(A, B)))
        first = B.lc._permlinks.get('md1nod').handle
        c = raw_client(self.port)                     # says nothing
        self.addCleanup(c.close)
        self.assertTrue(wait_for(lambda: B.lc._tcp_pending, timeout=10))
        # NIT-2: more empty connections - only the newest one waits
        more = [raw_client(self.port) for _ in range(2)]
        for m in more:
            self.addCleanup(m.close)
        self.assertTrue(closed_by_server(c))
        self.assertTrue(closed_by_server(more[0]))
        self.assertTrue(wait_for(lambda: len(B.lc._tcp_pending) == 1, timeout=10))
        c = more[1]
        for _ in range(17):
            self.tick(A, B)
        self.assertTrue(closed_by_server(c))
        self.assertFalse(first.ended)
        self.assertIs(B.lc._permlinks.get('md1nod').handle, first)
        self.assertEqual(B.lc.link_rows()[0]['state'], 'up')
        self.assertEqual(B.lc._tcp_pending, {})

    def test_login_deadline(self):
        """ Driven by the fake clock and by events, no fixed waits (flaky once in a full run, R40):
        the link is registered (its login time taken) before the clock moves; then one tick at a time
        until the deadline closed it; the socket end is the event of the transport """
        B = self.server([dict(name='md1nod', call='', mode='accept', addr='127.0.0.1')])
        c = raw_client(self.port)                     # says nothing
        self.addCleanup(c.close)
        self.assertTrue(wait_for(lambda: bool(B.lc._tcp_login), timeout=30), B.lc.link_rows())
        came = next(iter(B.lc._tcp_login.values()))
        self.assertEqual(came, self.clock.t)          # login time on the fake clock
        for _ in range(int(TCP_LOGIN)):
            self.tick(B)
        self.assertEqual(B.lc.link_rows()[0]['state'], 'connecting')     # not before the deadline
        self.tick(B)                                    # past it: closed by the deadline
        self.assertTrue(closed_by_server(c, timeout=30))
        self.assertTrue(wait_for(lambda: B.lc.link_rows()[0]['state'] != 'connecting', timeout=30))
        self.assertEqual(B.lc.link_rows()[0]['reason'], 'login timeout')

    def test_held_or_off_partner_is_refused(self):
        B = self.server([dict(name='md1nod', call='', mode='accept', addr='127.0.0.1', enabled=False)])
        c = raw_client(self.port, b'/\xff\x80HOST md1nod 9.9 n\r')
        self.assertTrue(closed_by_server(c))
        c.close()
        self.assertEqual(B.lc.engine.link_items(), [])


    def test_partner_locked_after_loop_is_refused(self):
        """ R40 SOLL-5: a partner locked after 'loop detect' may not come back over TCP at once """
        B = self.server([dict(name='md1nod', call='', mode='accept', addr='127.0.0.1', enabled=True)])
        p = B.lc._permlinks.get('md1nod')
        p.locked, p.retrytime = True, self.clock.t + 3600
        with self.assertLogs('PoPT', 'INFO') as logs:
            c = raw_client(self.port, b'/\xff\x80HOST md1nod 9.9 n\r')
            self.assertTrue(closed_by_server(c))
        c.close()
        self.assertTrue(any('refused: locked' in x for x in logs.output), logs.output)
        self.assertEqual(B.lc.engine.link_items(), [])

# ---------------------------------------------------------------------------------- CONV C (sysop CLI)
class TestConvC(unittest.TestCase):
    """ CONV C <name> <addr> [<tcp port>] (TNN form) and the way column of the partner list """

    def _cli(self, rows=()):
        from test_cli_conv_hostlinks import TestConvHostCommands, MockConverse
        conv = MockConverse()
        conv.rows = [dict(r) for r in rows]
        helper = TestConvHostCommands()
        cli_obj = helper._cli(conv=conv)
        return helper, cli_obj, conv

    def test_set_tcp_partner(self):
        helper, c, conv = self._cli()
        self.assertIn('Partner bb1 set', helper.run_cmd(c, 'C', 'bb1', '192.0.2.10', '10093'))
        entry = conv.calls[-1][1]
        self.assertEqual((entry['mode'], entry['addr'], entry['tcp_port'], entry['call'], entry['to_radio']),
                         ('tcp', '192.0.2.10', 10093, '', False))
        helper.run_cmd(c, 'C', 'bb2', 'conv.example.net')
        self.assertEqual((conv.calls[-1][1]['addr'], conv.calls[-1][1]['tcp_port']), ('conv.example.net', 3600))
        helper.run_cmd(c, 'C', 'bb3', '[2001:db8::1]:10094')
        self.assertEqual(conv.calls[-1][1]['addr'], '2001:db8::1')
        self.assertIn('Error: address', helper.run_cmd(c, 'C', 'bb4', '192.0.2.1', '70000'))

    def test_changed_address_keeps_fallback_and_radio_switch(self):
        old = dict(name='bb1', call='MD2NOD', mode='tcp', port_id=1, via=['MD5DIG'], addr='192.0.2.10',
                   tcp_port=3600, fallback='l2', to_radio=True, state='idle', locked=False, tries=0,
                   next_try=None, reason='', enabled=True)
        helper, c, conv = self._cli([old])
        helper.run_cmd(c, 'C', 'bb1', '192.0.2.11')
        entry = conv.calls[-1][1]
        self.assertEqual((entry['addr'], entry['call'], entry['fallback'], entry['to_radio'], entry['via']),
                         ('192.0.2.11', 'MD2NOD', 'l2', True, ['MD5DIG']))

    def test_way_column(self):
        from cli.cli_commands.cli_cmd_conv import link_table
        row = dict(name='bb1', call='', mode='tcp', addr='192.0.2.10', tcp_port=3600, fallback='l4',
                   way='main', enabled=True, state='up', locked=False, tries=0, next_try=None, reason='')
        self.assertIn('192.0.2.10:3600', link_table([row])[1])
        self.assertIn('>L4 192.0.2.10', link_table([dict(row, way='fallback')])[1])
        self.assertTrue(all(len(line) <= 79 for line in link_table([row, dict(row, addr='2001:db8::1')])))


if __name__ == '__main__':
    unittest.main()
