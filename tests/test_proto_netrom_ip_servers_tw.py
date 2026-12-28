"""
Testwache PRIO 105 (KOORDINATION): blind spec tests for doc/protokolle/SERVER_NETROM_IP.md (feature/core-r71-netrom-
ip-servers 0ba5fc7f9), without a TUN: a false kernel interface (ip_servers.set_provider) and a mocked kernel writer.
Points: the router rule (from NET/ROM / AX.25 into the kernel only kernel.ip, only ICMP and TCP to ports of switched-on
servers, else ICMP 3/13, never into the TUN), allowed_nets (empty = my_ip/my_bits, fail-closed, never loopback, no
private / LAN exception), web.gui / web.sys dropped, the import rule (a foreign file never opens a server), the
ip_forward warning. Addresses: 10.0.0.x own net, 172.16.0.0/16 the host's LAN, ports from 10093.
"""
import cli  # noqa: F401
import copy
import unittest
from unittest import mock

from core.routing.ip import ip_servers
from core.routing.ip.ip_config import normalize_ip_cfg, server_name_ok, norm_net
from core.wizard import setup_check

KERNEL_IP = '10.0.0.2'
MY_IP = '10.0.0.1'


def ip_cfg(**over):
    cfg = dict(my_ip=MY_IP, my_bits=24, kernel=dict(enabled=True, dev='popt0', ip=KERNEL_IP, bits=32),
               servers={'pop3': {'on': True, 'port': 10094}}, allowed_nets=[])
    cfg.update(over)
    return cfg


# ------------------------------------------------------------------------------------------- 2. configuration
class Config(unittest.TestCase):
    def test_default_no_server(self):
        self.assertEqual(normalize_ip_cfg({}).get('servers'), {})
        self.assertEqual(normalize_ip_cfg({}).get('allowed_nets'), [])

    def test_names(self):
        for ok in ('web.bbs', 'pop3', 'nntp', 'smtp', 'ftp', 'telnet.0', 'telnet.255'):     # ftp: PRIO 145
            self.assertTrue(server_name_ok(ok), ok)
        for bad in ('web.gui', 'web.sys', 'WEB.BBS', 'web.bbs ', ' pop3', 'Pop3', 'web', 'gui', 'telnet', 'telnet.',
                    'telnet.256', 'telnet.-1', 'telnet.x', 'telnet.1000', 'FTP', 'ftp.lan', '', None, 3,
                    'web.bbs\n'):
            self.assertFalse(server_name_ok(bad), repr(bad))

    def test_web_gui_and_sys_dropped_when_read(self):
        cfg = normalize_ip_cfg(dict(servers={'web.gui': {'on': True, 'port': 10093}, 'web.sys': {'on': True,
                                             'port': 10095}, 'pop3': {'on': True, 'port': 10094}}))
        self.assertEqual(sorted(cfg['servers']), ['pop3'])

    def test_on_only_exactly_true(self):
        for v in (1, 'True', 'true', 'on', [True], None):
            cfg = normalize_ip_cfg(dict(servers={'pop3': {'on': v, 'port': 10094}}))
            self.assertIs(cfg['servers']['pop3']['on'], False, repr(v))

    def test_allowed_nets_normalized(self):
        cfg = normalize_ip_cfg(dict(allowed_nets=['10.0.0.77/24', '10.0.0.0/24', 'x', '', None, '10.0.0.0/33',
                                                  '172.16.9.9/16']))
        self.assertEqual(cfg['allowed_nets'], ['10.0.0.0/24', '172.16.0.0/16'])
        self.assertEqual(norm_net('2001:db8::/32'), '', 'IPv4 nets only')

    def test_allowed_nets_at_most_32(self):
        nets = [f'10.{i}.0.0/16' for i in range(40)]
        self.assertEqual(len(normalize_ip_cfg(dict(allowed_nets=nets))['allowed_nets']), 32)


# ----------------------------------------------------------------------------------------------- 3. senders
class Senders(unittest.TestCase):
    def use(self, **over):
        cfg = ip_cfg(**over)
        ip_servers.set_provider(lambda: (cfg, dict(exists=True, operstate='unknown')))
        self.addCleanup(ip_servers.set_provider, None)
        self.addCleanup(ip_servers._reset_for_tests)

    def test_empty_means_own_net(self):
        self.use()
        for ip in ('10.0.0.5', '10.0.0.254', '::ffff:10.0.0.5', ' 10.0.0.5 '):
            self.assertTrue(ip_servers.peer_allowed(ip), ip)
        for ip in ('10.0.1.5', '10.1.0.5', '172.16.0.5', '198.51.100.7', '203.0.113.9'):
            self.assertFalse(ip_servers.peer_allowed(ip), f'{ip}: no private / LAN exception')

    def test_allowed_nets_replace_the_own_net(self):
        self.use(allowed_nets=['198.51.100.0/24'])
        self.assertTrue(ip_servers.peer_allowed('198.51.100.7'))
        self.assertFalse(ip_servers.peer_allowed('10.0.0.5'), 'with a list the own net is not added')

    def test_never_loopback_or_unspecified(self):
        for nets in ([], ['0.0.0.0/0'], ['127.0.0.0/8']):
            with self.subTest(nets=nets):
                self.use(allowed_nets=nets, my_ip='127.0.0.1', my_bits=8)
                for ip in ('127.0.0.1', '127.1.2.3', '::1', '::ffff:127.0.0.1', '0.0.0.0', '::', 'localhost'):
                    self.assertFalse(ip_servers.peer_allowed(ip), ip)

    def test_garbage_senders(self):
        self.use(allowed_nets=['0.0.0.0/0'])
        for ip in ('', None, 'x', '10.0.0', '10.0.0.5.6', '2001:db8::1', b'10.0.0.5', 10, '10.0.0.5:10094'):
            self.assertFalse(ip_servers.peer_allowed(ip), repr(ip))

    def test_no_my_ip_nobody(self):
        self.use(my_ip='', my_bits=0)
        self.assertFalse(ip_servers.peer_allowed('10.0.0.5'))

    def test_fail_closed(self):
        def broken():
            raise OSError('config')
        ip_servers.set_provider(broken)
        self.addCleanup(ip_servers.set_provider, None)
        with mock.patch.object(ip_servers, 'log_throttled') as log:     # leave the throttle to other tests
            self.assertFalse(ip_servers.peer_allowed('10.0.0.5'))
            self.assertEqual(ip_servers.target('pop3')[0], None)
        self.assertTrue(log.called, 'the refusal is logged')

    def test_target_only_on_kernel_ip(self):
        self.use()
        self.assertEqual(ip_servers.target('pop3'), ((KERNEL_IP, 10094), ''))
        self.assertEqual(ip_servers.target('web.gui'), (None, 'unknown_server'))
        self.assertEqual(ip_servers.target('nntp')[1], 'switch_off')


# ------------------------------------------------------------------------------------------- 4. router rule
class Router(unittest.TestCase):
    def setUp(self):
        from core.routing.ip import ip_codec as c
        from core.routing.ip.ip_service import IpService
        from core.routing.ip.ip_tables import KERNEL
        from core.routing.routing_db import RoutingDB
        self.c = c
        engine = mock.MagicMock()
        engine.params = {'autoipr': 1}
        engine.db = RoutingDB()
        engine.enabled = False
        svc = IpService(engine)
        svc.load_config({'ip': ip_cfg(servers={'pop3': {'on': True, 'port': 10094},
                                               'telnet.3': {'on': True, 'port': 10097},
                                               'nntp': {'on': False, 'port': 10095},
                                               'smtp': {'on': True, 'port': 0}})})
        svc.my_ip, svc.my_bits = c.ip2int(MY_IP), 24
        svc.cfg['kernel']['enabled'] = True
        svc.routes.add(c.ip2int('172.16.0.0'), 16, 0, KERNEL)
        svc.routes.add(c.ip2int(KERNEL_IP), 32, 0, KERNEL)
        svc.kernel = mock.Mock()
        svc.kernel.write.return_value = True
        svc.kernel.snapshot.return_value = dict(mtu=236)
        self.svc = svc
        # SECURITY-454 MUSS 1: only a port whose second listener listens now passes (spec 4)
        from core.routing.ip import ip_servers
        self.listening = {10094, 10097}
        patcher = mock.patch.object(ip_servers, 'listening_ports', lambda: frozenset(self.listening))
        patcher.start()
        self.addCleanup(patcher.stop)

    def send(self, dst, iface=None, protocol=6, port=10094, offset=0, mf=False, df=False, payload=None):
        from core.routing.ip.ip_tables import NETROM
        c = self.c
        header = c.IpHeader(src=c.ip2int('10.0.0.5'), dst=c.ip2int(dst), ttl=10, protocol=protocol, offset=offset,
                            mf=mf, df=df)
        if payload is None:
            payload = bytes([0x30, 0x39, port >> 8, port & 0xFF]) + b'\x00' * 16
        self.svc.kernel.write.reset_mock()
        before = self.svc.counters.get('ipOutDiscards', 0) if hasattr(self.svc, 'counters') else None
        with mock.patch.object(self.svc.router, 'icmp_output') as icmp:
            self.svc.router.input(c.build_ip(header, payload), NETROM if iface is None else iface, 'MD1XXX')
        return icmp, before

    def assertRefused(self, reason, **kw):
        icmp, _ = self.send(kw.pop('dst', KERNEL_IP), **kw)
        self.svc.kernel.write.assert_not_called()
        self.assertEqual(icmp.call_count, 1)
        self.assertEqual(icmp.call_args[0][2:4], (self.c.ICMP_DEST_UNREACH, self.c.ICMP_ADMIN_PROHIB))
        self.assertEqual(self.svc.drops[-1][1], reason)

    def assertPasses(self, **kw):
        icmp, _ = self.send(kw.pop('dst', KERNEL_IP), **kw)
        self.assertEqual(self.svc.kernel.write.call_count, 1)
        icmp.assert_not_called()

    def test_server_ports_pass(self):
        self.assertPasses(port=10094)
        self.assertPasses(port=10097)
        self.assertPasses(port=10094, df=True)
        self.assertPasses(port=10094, mf=True)          # the first fragment carries the TCP header

    def test_switched_on_but_not_listening_refused(self):
        """ spec 4: a switched-on port whose listener does not listen (popt0 missing, bind error) is shut """
        self.listening = {10097}
        self.assertRefused('kernel_port_shut', port=10094)
        self.assertRefused('kernel_port_shut', port=10094, iface=1)
        self.assertPasses(port=10097)
        self.listening = {10094, 10095}
        self.assertRefused('kernel_port_shut', port=10095)      # nntp off: a listener there opens nothing

    def test_lan_and_other_hosts_refused(self):
        for dst in ('172.16.0.1', '172.16.3.4', '172.16.255.255'):
            with self.subTest(dst=dst):
                self.assertRefused('kernel_not_host', dst=dst, port=10094)

    def test_other_ports_refused(self):
        for port in (22, 10095, 0, 10093, 65535):
            with self.subTest(port=port):
                self.assertRefused('kernel_port_shut', port=port)

    def test_icmp_passes(self):
        self.assertPasses(protocol=1, payload=bytes([8, 0, 0, 0, 0, 1, 0, 1]))

    def test_other_protocols_refused(self):
        for proto in (17, 41, 47, 4, 0, 255):
            with self.subTest(proto=proto):
                self.assertRefused('kernel_not_tcp', protocol=proto)

    def test_fragments_and_short_header_refused(self):
        self.assertRefused('kernel_fragment', offset=8)
        self.assertRefused('kernel_fragment', offset=8, mf=True)
        self.assertRefused('kernel_fragment', payload=b'\x30\x39\x27')

    def test_from_ax25_too(self):
        """ an AX.25 port is its port id (PID 0xCC) """
        self.assertRefused('kernel_not_host', dst='172.16.3.4', iface=1)
        self.assertRefused('kernel_port_shut', port=22, iface=1)
        self.assertPasses(port=10094, iface=1)

    def test_own_datagrams_untouched(self):
        from core.routing.ip.ip_router import LOCAL
        self.send('172.16.3.4', LOCAL, protocol=17)
        self.assertEqual(self.svc.kernel.write.call_count, 1)

    def test_no_server_on_tnn_behaviour(self):
        for name in self.svc.cfg['servers']:
            self.svc.cfg['servers'][name]['on'] = False
        self.assertPasses(dst='172.16.3.4', protocol=17)

    def test_counted_as_discard(self):
        snap = getattr(self.svc, 'count')
        with mock.patch.object(self.svc, 'count', wraps=snap) as count:
            self.send('172.16.3.4')
        self.assertIn(mock.call('ipOutDiscards'), count.call_args_list)


# --------------------------------------------------------------------------------------------- import rule
class ImportRule(unittest.TestCase):
    def run_rules(self, local_ip, file_ip):
        from cfg import cfg_transfer as T
        new = {'ip': copy.deepcopy(file_ip)}
        T._routing_import_rules({'ip': copy.deepcopy(local_ip)}, new)
        return new['ip']

    def test_switch_file_and_local(self):
        got = self.run_rules({'servers': {'pop3': {'on': True, 'port': 10094}, 'nntp': {'on': False, 'port': 10095}}},
                             {'servers': {'pop3': {'on': True, 'port': 10094}, 'nntp': {'on': True, 'port': 10095},
                                          'smtp': {'on': True, 'port': 10096}, 'telnet.1': {'on': True, 'port': 10097}}})
        self.assertEqual({k: v['on'] for k, v in got['servers'].items()},
                         {'pop3': True, 'nntp': False, 'smtp': False, 'telnet.1': False})

    def test_allowed_nets_stay_local(self):
        self.assertEqual(self.run_rules({'allowed_nets': ['10.0.0.0/24']}, {'allowed_nets': ['0.0.0.0/0']})
                         ['allowed_nets'], ['10.0.0.0/24'])
        self.assertEqual(self.run_rules({}, {'allowed_nets': ['0.0.0.0/0']})['allowed_nets'], [])

    def test_file_cannot_move_a_running_server_to_another_port(self):
        """ a foreign file never opens a server (2.): the switch stays on locally, but the port is the file's -
        the router then lets TCP to that port of kernel.ip through (e.g. 22, the host's ssh) """
        got = self.run_rules({'servers': {'pop3': {'on': True, 'port': 10094}}},
                             {'servers': {'pop3': {'on': True, 'port': 22}}})
        entry = normalize_ip_cfg(dict(servers=got['servers']))['servers']['pop3']
        self.assertFalse(entry['on'] and entry['port'] == 22, 'file opened port 22 on the NET/ROM IP')

    def test_file_cannot_move_kernel_ip_while_a_server_is_on(self):
        """ kernel.ip is the one host the router lets in; from a file it would point into the LAN """
        local = dict(kernel=dict(enabled=True, dev='popt0', ip=KERNEL_IP, bits=32),
                     servers={'pop3': {'on': True, 'port': 10094}})
        file_ = dict(kernel=dict(enabled=True, dev='popt0', ip='172.16.0.5', bits=32),
                     servers={'pop3': {'on': True, 'port': 10094}})
        got = self.run_rules(local, file_)
        cfg = normalize_ip_cfg(got)
        self.assertFalse(cfg['kernel']['enabled'] and cfg['kernel']['ip'] == '172.16.0.5'
                         and any(e['on'] for e in cfg['servers'].values()),
                         'file moved kernel.ip into the LAN with a server on')


# ------------------------------------------------------------------------------------------- 5. setup check
class SetupCheck(unittest.TestCase):
    def keys(self, cfg, fwd=None):
        return sorted(f.text_key for f in setup_check._check_netrom_ip(cfg, fwd))

    def test_forward_warning(self):
        self.assertIn('wz_ck_nrip_forward', self.keys(ip_cfg(), True))
        self.assertNotIn('wz_ck_nrip_forward', self.keys(ip_cfg(), False))
        self.assertNotIn('wz_ck_nrip_forward', self.keys(ip_cfg(), None))

    def test_forward_with_the_kernel_on_also_without_server(self):
        """ SECURITY>CORE-79 KANN 3: the forwarding warning comes as soon as the kernel interface is on """
        for servers in ({}, {'pop3': {'on': False, 'port': 10094}}, {'web.gui': {'on': True, 'port': 10094}}):
            with self.subTest(servers=servers):
                self.assertIn('wz_ck_nrip_forward', self.keys(ip_cfg(servers=servers), True))
        k = ip_cfg(servers={})
        k['kernel'] = dict(enabled=False, dev='popt0', ip='', bits=32)
        self.assertNotIn('wz_ck_nrip_forward', self.keys(k, True), 'kernel off, no server: no forwarding warning')

    def test_other_warnings(self):
        k = ip_cfg()
        k['kernel'] = dict(enabled=False, dev='popt0', ip='', bits=32)
        self.assertIn('wz_ck_nrip_kernel_off', self.keys(k))
        k = ip_cfg()
        k['kernel'] = dict(enabled=True, dev='popt0', ip=KERNEL_IP, bits=24)
        self.assertIn('wz_ck_nrip_bits', self.keys(k))
        self.assertIn('wz_ck_nrip_no_nets', self.keys(ip_cfg(my_ip='', my_bits=0)))
        self.assertIn('wz_ck_nrip_no_port', self.keys(ip_cfg(servers={'pop3': {'on': True, 'port': 0}})))
        self.assertEqual(self.keys(ip_cfg(), False), [])

    def test_no_addresses_in_texts(self):
        k = ip_cfg(my_ip='', my_bits=0, servers={'pop3': {'on': True, 'port': 0}})
        k['kernel'] = dict(enabled=True, dev='popt0', ip=KERNEL_IP, bits=24)
        for f in setup_check._check_netrom_ip(k, True):
            text = repr(f)
            self.assertNotIn(KERNEL_IP, text)
            self.assertNotIn(MY_IP, text)

    def test_host_ip_forward_reading(self):
        for content, want in (('1\n', True), ('0\n', False)):
            with mock.patch('builtins.open', mock.mock_open(read_data=content)):
                self.assertIs(setup_check.host_ip_forward(), want)
        with mock.patch('builtins.open', side_effect=OSError('no proc')):
            self.assertIsNone(setup_check.host_ip_forward())


if __name__ == '__main__':
    unittest.main()
