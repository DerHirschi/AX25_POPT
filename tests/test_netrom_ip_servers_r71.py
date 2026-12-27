"""
PRIO 105 (doc/protokolle/SERVER_NETROM_IP.md): the core of the servers on the NET/ROM IP, without a TUN - a false
kernel interface (ip_servers.set_provider) and a false server (open_fn / close_fn).
"""
import errno
import unittest
from unittest import mock

from core.routing.ip import ip_servers
from core.routing.ip.ip_config import normalize_ip_cfg, server_name_ok
from core.wizard import setup_check
from log_assert import assert_no_logs

KERNEL_IP = '10.0.0.2'
MY_IP = '10.0.0.1'


def ip_cfg(**over):
    cfg = dict(my_ip=MY_IP, my_bits=24, kernel=dict(enabled=True, dev='popt0', ip=KERNEL_IP, bits=32),
               servers={'pop3': {'on': True, 'port': 10094}}, allowed_nets=[])
    cfg.update(over)
    return cfg


class FakeKernel:
    """ the config and /sys of the device, changeable in a test """

    def __init__(self, **over):
        self.cfg = ip_cfg(**over)
        self.dev = dict(exists=True, operstate='unknown')

    def __call__(self):
        return self.cfg, self.dev


class FakeServer:
    def __init__(self, fail=None):
        self.fail = fail
        self.opened = []
        self.closed = []

    def open(self, addr, port):
        if self.fail is not None:
            raise self.fail
        handle = ('sock', addr, port, len(self.opened))
        self.opened.append(handle)
        return handle

    def close(self, handle):
        self.closed.append(handle)


class Base(unittest.TestCase):
    def setUp(self):
        self.kernel = FakeKernel()
        ip_servers.set_provider(self.kernel)
        self.addCleanup(ip_servers.set_provider, None)
        self.addCleanup(ip_servers._reset_for_tests)


class ConfigTest(unittest.TestCase):
    def test_servers_default_off_and_unknown_names_dropped(self):
        cfg = normalize_ip_cfg({'servers': {'pop3': {'on': 1, 'port': '10094'}, 'web.gui': {'on': True, 'port': 1},
                                            'web.sys': {'on': True}, 'telnet.7': {'on': True, 'port': 10095},
                                            'telnet.999': {'on': True}, 'nntp': 'x'}})
        # on only with True (not 1), web.gui / web.sys never get a switch (F1), telnet only with a port id
        self.assertEqual(cfg['servers'], {'pop3': {'on': False, 'port': 10094},
                                          'telnet.7': {'on': True, 'port': 10095}})
        self.assertEqual(normalize_ip_cfg({})['servers'], {})
        self.assertFalse(server_name_ok('web.gui'))
        self.assertFalse(server_name_ok('web.sys'))
        self.assertTrue(server_name_ok('web.bbs'))

    def test_allowed_nets_normalized(self):
        cfg = normalize_ip_cfg({'allowed_nets': ['10.0.0.9/24', '10.0.0.0/24', 'nonsense', '172.16.5.1']})
        self.assertEqual(cfg['allowed_nets'], ['10.0.0.0/24', '172.16.5.1/32'])


class PeerTest(Base):
    def test_own_net_when_no_allowed_nets(self):
        self.assertTrue(ip_servers.peer_allowed('10.0.0.77'))
        self.assertFalse(ip_servers.peer_allowed('172.16.0.1'))

    def test_allowed_nets_replace_own_net(self):
        self.kernel.cfg['allowed_nets'] = ['172.16.4.0/24']
        self.assertTrue(ip_servers.peer_allowed('172.16.4.9'))
        self.assertFalse(ip_servers.peer_allowed('10.0.0.77'))

    def test_never_loopback_never_garbage(self):
        self.kernel.cfg['allowed_nets'] = ['127.0.0.0/8', '0.0.0.0/0']
        for ip in ('127.0.0.1', '::1', '0.0.0.0', '', None, 'x', '::'):
            self.assertFalse(ip_servers.peer_allowed(ip), ip)
        self.assertTrue(ip_servers.peer_allowed('::ffff:10.0.0.5'))

    def test_radio_peer_also_without_server(self):
        """ KERNELIF alone lets radio reach the host: a sender of the NET/ROM net is never 'private' """
        self.kernel.cfg['servers'] = {}
        self.assertTrue(ip_servers.is_netrom_ip_peer('10.0.0.77'))

    def test_no_own_ip_no_nets_refuses_all(self):
        self.kernel.cfg.update(my_ip='', allowed_nets=[])
        self.assertFalse(ip_servers.peer_allowed('10.0.0.5'))

    def test_broken_provider_refuses(self):
        ip_servers.set_provider(mock.Mock(side_effect=RuntimeError('boom')))
        with self.assertLogs('', level='WARNING'):
            self.assertFalse(ip_servers.peer_allowed('10.0.0.5'))

    def test_refuse_reports_not_whitelisted(self):
        sec = mock.Mock()
        with mock.patch('core.security.get_security', return_value=sec):
            ip_servers.refuse('pop3', '172.16.0.9', 'pop3')
        sec.report.assert_called_once_with('pop3', '172.16.0.9', 'not_whitelisted', via='netrom_ip',
                                           detail='netrom_ip', server='pop3')

    def test_every_report_carries_via(self):
        sec = mock.Mock()
        with mock.patch('core.security.get_security', return_value=sec):
            ip_servers.report('pop3', '10.0.0.9', 'login_fail', call='MD2ABC')
        self.assertEqual(sec.report.call_args[1]['via'], 'netrom_ip')

    def test_no_private_or_lan_exception(self):
        """ SECURITY-454 MUSS 2: a private sender (10.x, 172.16.x) is let in only by allowed_nets / own net """
        self.kernel.cfg.update(my_ip='172.16.105.2', my_bits=32, allowed_nets=[])
        for ip in ('10.0.0.5', '172.16.105.3', '172.16.0.1', '169.254.1.1'):
            self.assertFalse(ip_servers.peer_allowed(ip), ip)
        self.assertTrue(ip_servers.peer_allowed('172.16.105.2'))


class LimitsTest(unittest.TestCase):
    def test_conn_gate(self):
        gate = ip_servers.ConnGate()
        self.assertTrue(gate.enter('10.0.0.5', now=0))
        self.assertFalse(gate.enter('10.0.0.5', now=1))       # one per sender
        self.assertTrue(gate.enter('10.0.0.6', now=1))
        self.assertFalse(gate.enter('10.0.0.7', now=2))       # two at once
        gate.leave('10.0.0.5')
        gate.leave('10.0.0.6')
        for i in range(5):          # 6 starts per minute and sender (1 already; a refused one does not count)
            self.assertTrue(gate.enter('10.0.0.5', now=3 + i))
            gate.leave('10.0.0.5')
        self.assertFalse(gate.enter('10.0.0.5', now=10))
        self.assertTrue(gate.enter('10.0.0.5', now=70))

    def test_no_admin_over_radio(self):
        for role in ('admin', 'Sysop', ' ADMIN '):
            self.assertFalse(ip_servers.role_allowed(role), role)
        for role in ('user', 'guest', 'operator', ''):
            self.assertTrue(ip_servers.role_allowed(role), role)


class ListenerTest(Base):
    def test_binds_only_on_kernel_ip(self):
        srv = FakeServer()
        li = ip_servers.SecondListener('pop3', srv.open, srv.close)
        with assert_no_logs(self, 'WARNING'):
            self.assertEqual(li.start(), ip_servers.LISTENING)
        self.assertEqual(srv.opened, [('sock', KERNEL_IP, 10094, 0)])
        self.assertEqual(li.snapshot()['port'], 10094)

    def test_switch_off_closes(self):
        srv = FakeServer()
        li = ip_servers.SecondListener('pop3', srv.open, srv.close)
        li.start()
        self.kernel.cfg['servers']['pop3']['on'] = False
        self.assertEqual(li.tick(), ip_servers.OFF)
        self.assertEqual(len(srv.closed), 1)
        self.assertEqual(li.reason, 'switch_off')

    def test_waits_for_popt0_then_listens(self):
        self.kernel.dev['exists'] = False
        srv = FakeServer()
        li = ip_servers.SecondListener('pop3', srv.open, srv.close)
        self.assertEqual(li.start(), ip_servers.WAITING)
        self.assertEqual(li.reason, 'no_device')
        self.assertEqual(srv.opened, [])
        self.kernel.dev['exists'] = True
        ip_servers.tick_all()
        self.assertEqual(li.state, ip_servers.LISTENING)

    def test_bind_error_retries_after_wait(self):
        srv = FakeServer(fail=OSError(errno.EADDRNOTAVAIL, 'Cannot assign requested address'))
        li = ip_servers.SecondListener('pop3', srv.open, srv.close)
        from cfg import log_helpers
        log_helpers._THROTTLE.reset()       # the warning is throttled: an earlier test must not swallow it
        with self.assertLogs('', level='WARNING'):
            self.assertEqual(li.tick(now=0.0), ip_servers.WAITING)
        self.assertEqual(li.reason, 'bind')
        srv.fail = None
        self.assertEqual(li.tick(now=li._next_try - 1), ip_servers.WAITING)     # not yet
        self.assertEqual(li.tick(now=li._next_try + 1), ip_servers.LISTENING)

    def test_server_fault_is_error_not_crash(self):
        srv = FakeServer(fail=ValueError('bad'))
        li = ip_servers.SecondListener('pop3', srv.open, srv.close)
        with self.assertLogs('', level='ERROR'):
            self.assertEqual(li.start(), ip_servers.ERROR)

    def test_changed_target_rebinds(self):
        srv = FakeServer()
        li = ip_servers.SecondListener('pop3', srv.open, srv.close)
        li.start()
        self.kernel.cfg['servers']['pop3']['port'] = 10095
        li.tick()
        self.assertEqual(srv.closed, [srv.opened[0]])
        self.assertEqual(srv.opened[-1][2], 10095)

    def test_config_gaps_are_off(self):
        for over, reason in ((dict(kernel=dict(enabled=False, ip=KERNEL_IP)), 'kernel_off'),
                             (dict(kernel=dict(enabled=True, ip='')), 'no_kernel_ip'),
                             (dict(servers={'pop3': {'on': True, 'port': 0}}), 'no_port'),
                             (dict(servers={}), 'switch_off')):
            self.kernel.cfg = ip_cfg(**over)
            self.assertEqual(ip_servers.target('pop3'), (None, reason))
        self.assertEqual(ip_servers.target('web.gui'), (None, 'unknown_server'))

    def test_state_lists_listeners(self):
        srv = FakeServer()
        ip_servers.SecondListener('pop3', srv.open, srv.close).start()
        st = ip_servers.state()
        self.assertTrue(st['exists'])
        self.assertTrue(st['host_only'])
        self.assertEqual(st['allowed_nets'], ['10.0.0.0/24'])
        self.assertEqual([li['state'] for li in st['listeners']], ['listening'])

    def test_same_name_replaces_old(self):
        srv = FakeServer()
        first = ip_servers.SecondListener('pop3', srv.open, srv.close)
        first.start()
        ip_servers.SecondListener('pop3', srv.open, srv.close)
        self.assertEqual(first.state, ip_servers.OFF)
        self.assertEqual(len(srv.closed), 1)


class SetupCheckTest(unittest.TestCase):
    def keys(self, cfg, forward=None):
        return [f.text_key for f in setup_check._check_netrom_ip(cfg, forward)]

    def test_nothing_when_no_server_on(self):
        self.assertEqual(self.keys(ip_cfg(servers={})), [])
        self.assertEqual(self.keys(None), [])

    def test_findings(self):
        self.assertEqual(self.keys(ip_cfg()), [])
        self.assertEqual(self.keys(ip_cfg(kernel=dict(enabled=False))), ['wz_ck_nrip_kernel_off'])
        self.assertEqual(self.keys(ip_cfg(kernel=dict(enabled=True, ip=KERNEL_IP, bits=24))), ['wz_ck_nrip_bits'])
        self.assertEqual(self.keys(ip_cfg(my_ip='')), ['wz_ck_nrip_no_nets'])
        self.assertEqual(self.keys(ip_cfg(), forward=True), ['wz_ck_nrip_forward'])
        # SECURITY>CORE-79 3: forwarding warned already with the kernel interface on, without a server
        self.assertEqual(self.keys(ip_cfg(servers={}), forward=True), ['wz_ck_nrip_forward'])
        self.assertEqual(self.keys(ip_cfg(servers={}, kernel=dict(enabled=False)), forward=True), [])
        # SECURITY>CORE-79 2: a net wider than /8
        self.assertEqual(self.keys(ip_cfg(allowed_nets=['0.0.0.0/0', '10.0.0.0/8'])), ['wz_ck_nrip_wide_net'])
        self.assertEqual(self.keys(ip_cfg(servers={'nntp': {'on': True, 'port': 0}})), ['wz_ck_nrip_no_port'])
        self.assertEqual(self.keys(ip_cfg(servers={'nntp': {'on': True, 'port': 119}})), ['wz_ck_nrip_low_port'])

    def test_texts_exist_and_take_args(self):
        from cfg.string_tab_wizard import STR_TABLE_WIZARD
        for key in ('wz_ck_nrip_kernel_off', 'wz_ck_nrip_bits', 'wz_ck_nrip_no_nets', 'wz_ck_nrip_forward',
                    'wz_ck_nrip_no_port', 'wz_ck_nrip_wide_net', 'wz_ck_nrip_low_port'):
            self.assertEqual(len(STR_TABLE_WIZARD[key]), 11, key)
            for text in STR_TABLE_WIZARD[key]:
                text.format('pop3', 119)

    def test_in_check_setup(self):
        out = setup_check.check_setup(ip_cfg=ip_cfg(kernel=dict(enabled=False)))
        self.assertIn('wz_ck_nrip_kernel_off', [f.text_key for f in out])


class RouterRuleTest(unittest.TestCase):
    """ from NET/ROM into the kernel only kernel.ip while a server is on (no LAN behind the host) """

    def setUp(self):
        from core.routing.ip import ip_codec as c
        from core.routing.ip.ip_service import IpService
        from core.routing.ip.ip_tables import KERNEL
        from core.routing.routing_db import RoutingDB
        self.c = c
        engine = mock.MagicMock()
        engine.params = {'autoipr': 1}
        engine.db = RoutingDB()
        engine.enabled = False          # no real TUN is started
        svc = IpService(engine)
        svc.load_config({'ip': ip_cfg()})
        svc.my_ip, svc.my_bits = c.ip2int(MY_IP), 24
        svc.cfg['kernel']['enabled'] = True
        svc.routes.add(c.ip2int('172.16.0.0'), 16, 0, KERNEL)       # the host's LAN behind the TUN
        svc.routes.add(c.ip2int(KERNEL_IP), 32, 0, KERNEL)
        svc.kernel = mock.Mock()
        svc.kernel.write.return_value = True
        svc.kernel.snapshot.return_value = dict(mtu=236)
        self.svc = svc
        # a listening second listener on 10094 (the router opens only its port)
        self.fake = FakeKernel()
        ip_servers.set_provider(self.fake)
        self.addCleanup(ip_servers.set_provider, None)
        self.addCleanup(ip_servers._reset_for_tests)
        srv = FakeServer()
        ip_servers.SecondListener('pop3', srv.open, srv.close).start()

    def send(self, dst, iface, protocol=6, port=10094, offset=0):
        from core.routing.ip.ip_tables import NETROM
        c = self.c
        header = c.IpHeader(src=c.ip2int('10.0.0.5'), dst=c.ip2int(dst), ttl=10, protocol=protocol, offset=offset)
        payload = bytes([0x30, 0x39, port >> 8, port & 0xFF]) + b'x' * 16
        self.svc.kernel.write.reset_mock()
        with mock.patch.object(self.svc.router, 'icmp_output') as icmp:
            self.svc.router.input(c.build_ip(header, payload), NETROM if iface is None else iface, 'MD1XXX')
        return icmp

    def test_kernel_ip_passes(self):
        icmp = self.send(KERNEL_IP, None)
        self.assertEqual(self.svc.kernel.write.call_count, 1)
        icmp.assert_not_called()

    def test_lan_behind_host_refused(self):
        icmp = self.send('172.16.3.4', None)
        self.svc.kernel.write.assert_not_called()
        self.assertEqual(icmp.call_args[0][2:4], (self.c.ICMP_DEST_UNREACH, self.c.ICMP_ADMIN_PROHIB))
        self.assertEqual(self.svc.drops[-1][1], 'kernel_not_host')

    def test_only_server_ports_and_icmp_on_kernel_ip(self):
        for kwargs, reason in ((dict(port=22), 'kernel_port_shut'), (dict(protocol=17), 'kernel_not_tcp'),
                               (dict(offset=8), 'kernel_fragment')):
            self.send(KERNEL_IP, None, **kwargs)
            self.svc.kernel.write.assert_not_called()
            self.assertEqual(self.svc.drops[-1][1], reason, kwargs)
        self.send(KERNEL_IP, None, protocol=1)
        self.assertEqual(self.svc.kernel.write.call_count, 1)

    def test_switched_on_port_without_listener_shut(self):
        """ SECURITY-454 MUSS 1: only the port of a listening PoPT listener """
        ip_servers._reset_for_tests()
        self.send(KERNEL_IP, None)
        self.svc.kernel.write.assert_not_called()
        self.assertEqual(self.svc.drops[-1][1], 'kernel_port_shut')

    def test_own_datagrams_untouched(self):
        from core.routing.ip.ip_router import LOCAL
        self.send('172.16.3.4', LOCAL)
        self.assertEqual(self.svc.kernel.write.call_count, 1)

    def test_unsent_bytes(self):
        import socket
        a, b = socket.socketpair()
        try:
            self.assertIn(ip_servers.unsent_bytes(a), (0, -1))
        finally:
            a.close()
            b.close()
        self.assertEqual(ip_servers.unsent_bytes(object()), -1)

    def test_without_server_unchanged(self):
        self.svc.cfg['servers'] = {}
        self.send('172.16.3.4', None)
        self.assertEqual(self.svc.kernel.write.call_count, 1)

class _Db:
    """ a user DB with one GUI role per base call """
    def __init__(self, **roles):
        from types import SimpleNamespace
        self.entries = {c: SimpleNamespace(gui_role=r, gui_pw_hash='x', blocked=False) for c, r in roles.items()}

    def get_entry(self, call, add_new=False):
        return self.entries.get(call)


class TestRadioLoginRefused(unittest.TestCase):
    """ KOORDINATION R71: one rule for every server on the NET/ROM IP - refused on CLI sysop rights, GUI role
    admin, an own call (SSID, case, spaces normalized); an error refuses """

    def setUp(self):
        from cfg import log_helpers
        log_helpers._THROTTLE.reset()       # the warnings of the check are throttled (BBS>CORE-22)
        self.addCleanup(log_helpers._THROTTLE.reset)

    def refused(self, call, cli=None, db=None, calls=('MD1NOD', 'MD1BOX')):
        with mock.patch('UserDB.rights_manager._cfg', return_value=mock.Mock(global_rights={})):
            return ip_servers.radio_login_refused(call, cli_sysop=cli, user_db=db or _Db(), calls=calls)

    def test_plain_user_passes(self):
        self.assertFalse(self.refused('MD2USR', cli=lambda c: False, db=_Db(MD2USR='operator')))
        self.assertFalse(self.refused('MD2USR-7', cli=lambda c: False))

    def test_cli_sysop_rights(self):
        seen = []
        self.assertTrue(self.refused('md2sys-3', cli=lambda c: seen.append(c) or c == 'MD2SYS'))
        self.assertEqual(seen, ['MD2SYS'])

    def test_gui_role_admin(self):
        no = lambda c: False     # noqa: E731
        self.assertTrue(self.refused(' md2adm-1 ', cli=no, db=_Db(MD2ADM='admin')))
        self.assertFalse(self.refused('MD2VIE', cli=no, db=_Db(MD2VIE='viewer')))

    def test_own_station_and_box_call(self):
        for call in ('MD1NOD', 'md1nod-15', 'MD1BOX-1', ' MD1BOX '):
            self.assertTrue(self.refused(call, cli=lambda c: False), call)

    def test_rights_check_required(self):
        """ KOORDINATION MUSS: leaving the rights check out never lets a sysop in - not given: TypeError,
        None: refused (also a plain user, as no rights are known) """
        with self.assertRaises(TypeError):
            ip_servers.radio_login_refused('MD2SYS', user_db=_Db(), calls=())     # pylint: disable=missing-kwoa
        from cfg import log_helpers
        log_helpers._THROTTLE.reset()       # the warning is throttled
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertTrue(self.refused('MD2SYS', cli=None))
        self.assertTrue(self.refused('MD2USR', cli=None))

    def test_own_calls_from_config(self):
        from cfg.popt_config import POPT_CFG
        with mock.patch.object(POPT_CFG, 'get_stat_CFG_keys', return_value=['MD1NOD-2', 'MD3XYZ']), \
                mock.patch.object(POPT_CFG, 'get_BBS_cfg', return_value=dict(user='MD1BOX', sysop='md4ops-1')):
            self.assertEqual(ip_servers.own_calls(), {'MD1NOD', 'MD3XYZ', 'MD1BOX', 'MD4OPS'})
            with mock.patch('UserDB.rights_manager._cfg', return_value=mock.Mock(global_rights={})):
                no = lambda c: False     # noqa: E731
                self.assertTrue(ip_servers.radio_login_refused('MD4OPS-5', cli_sysop=no, user_db=_Db()))
                self.assertFalse(ip_servers.radio_login_refused('MD2USR', cli_sysop=no, user_db=_Db()))
        with mock.patch.object(POPT_CFG, 'get_stat_CFG_keys', return_value=[]), \
                mock.patch.object(POPT_CFG, 'get_BBS_cfg', return_value=dict(user='NOCALL', sysop='')):
            self.assertEqual(ip_servers.own_calls(), set())

    def test_fail_closed(self):
        def broken(_call):
            raise RuntimeError('rights gone')
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertTrue(self.refused('MD2USR', cli=broken))

        class BadDb:
            def get_entry(self, *_a, **_k):
                raise OSError('db gone')
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertTrue(self.refused('MD2USR', db=BadDb()))
        self.assertTrue(self.refused('', cli=lambda c: False))


if __name__ == '__main__':
    unittest.main()
