"""
FILETRANSFER>CORE-5 (PRIO 148, doc/protokolle/ftp_ipoax25.md §2.1, §13.1, §13.2): the core's part of the PoPT FTP
client and of the two radio ways.
1. ip_servers.client_port(owner, remote_ip, remote_port): a port of CLIENT_PORTS for exactly one remote end, until
   release(); never a port of a listener; None when all are taken or the address is bad.
2. Rule 4: TCP to kernel.ip on a client port passes only from its remote end, on either way; a server over IP
   over AX.25 (an AX.25 port as interface) only with its switch 'ax25' (ftp: off by default, the older servers
   keep both ways) - else 'kernel_way_off'; data ports follow their owner's way.
3. The setup check says when the kernel interface is on but the host has no route over it into the radio net.
Addresses 10.0.0.x / 172.16.x / RFC 5737, ports from 10093.
"""
import cli  # noqa: F401
import os
import tempfile
import unittest
from unittest import mock

from core.routing.ip import ip_servers
from core.routing.ip.ip_config import ax25_way, normalize_ip_cfg

KERNEL_IP = '10.0.0.2'
MY_IP = '10.0.0.1'
PEER = '10.0.0.5'
FTP, POP3, DATA = 10093, 10094, 10095


def ip_cfg(**servers):
    return dict(my_ip=MY_IP, my_bits=24, kernel=dict(enabled=True, dev='popt0', ip=KERNEL_IP, bits=32),
                servers=servers or {'ftp': {'on': True, 'port': FTP}, 'pop3': {'on': True, 'port': POP3}},
                allowed_nets=[])


class ClientPort(unittest.TestCase):
    def setUp(self):
        ip_servers._reset_for_tests()
        self.addCleanup(ip_servers._reset_for_tests)

    def test_reserve_and_release(self):
        a = ip_servers.client_port('ftp', PEER, 21)
        b = ip_servers.client_port('ftp', PEER, 10096)
        self.assertNotEqual(a.port, b.port)
        self.assertIn(a.port, ip_servers.CLIENT_PORTS)
        self.assertEqual(ip_servers.client_ports(), sorted([('ftp', a.port), ('ftp', b.port)]))
        a.release()
        a.release()                                         # idempotent
        self.assertEqual(ip_servers.client_ports(), [('ftp', b.port)])
        c = ip_servers.client_port('ftp', PEER, 21)
        self.assertNotIn(c.port, (a.port, b.port))      # round robin: a port just freed rests (TIME_WAIT)

    def test_round_robin_wraps_to_the_free_ones(self):
        ports = []
        for _ in range(len(ip_servers.CLIENT_PORTS) + 3):
            held = ip_servers.client_port('ftp', PEER, 21)
            ports.append(held.port)
            held.release()
        self.assertEqual(ports[:len(ip_servers.CLIENT_PORTS)], list(ip_servers.CLIENT_PORTS))
        self.assertEqual(ports[-3:], list(ip_servers.CLIENT_PORTS)[:3])

    def test_bad_remote_end(self):
        for ip, port in (('', 21), ('x', 21), ('10.0.0.300', 21), (PEER, 0), (PEER, 70000), (PEER, 'x'),
                         ('2001:db8::1', 21), ('0.0.0.0', 21)):
            with self.subTest(ip=ip, port=port):
                self.assertIsNone(ip_servers.client_port('ftp', ip, port))

    def test_full(self):
        held = [ip_servers.client_port('ftp', PEER, 21) for _ in ip_servers.CLIENT_PORTS]
        self.assertTrue(all(held))
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertIsNone(ip_servers.client_port('ftp', PEER, 21))
        held[3].release()
        self.assertEqual(ip_servers.client_port('ftp', PEER, 21).port, held[3].port)

    def test_never_a_listener_port(self):
        first = ip_servers.CLIENT_PORTS[0]
        fake = mock.Mock(bound=(KERNEL_IP, first))
        with mock.patch.dict(ip_servers._listeners, {'pop3': fake}):
            self.assertNotEqual(ip_servers.client_port('ftp', PEER, 21).port, first)

    def test_old_reservation_freed(self):
        old = ip_servers.client_port('ftp', PEER, 21, now=0.0)
        with self.assertLogs('PoPT', 'WARNING'):
            ip_servers.client_port('ftp', PEER, 22, now=ip_servers.CLIENT_PORT_MAX_S + 1)
        self.assertIsNot(ip_servers._clients.get(old.port), old)      # the port may be lent again: not to old

    def test_only_from_its_remote_end(self):
        from core.routing.ip.ip_codec import ip2int
        held = ip_servers.client_port('ftp', PEER, 21)
        self.assertTrue(ip_servers.client_port_ok(held.port, ip2int(PEER), 21))
        self.assertFalse(ip_servers.client_port_ok(held.port, ip2int(PEER), 20))
        self.assertFalse(ip_servers.client_port_ok(held.port, ip2int('10.0.0.6'), 21))
        held.release()
        self.assertFalse(ip_servers.client_port_ok(held.port, ip2int(PEER), 21))

    def test_ok_ends_after_the_max_age(self):
        """ SECURITY>CORE-126 KANN 1: a forgotten reservation stops passing also without a next request """
        from core.routing.ip.ip_codec import ip2int
        held = ip_servers.client_port('ftp', PEER, 21, now=100.0)
        self.assertTrue(ip_servers.client_port_ok(held.port, ip2int(PEER), 21,
                                                  now=100.0 + ip_servers.CLIENT_PORT_MAX_S))
        self.assertFalse(ip_servers.client_port_ok(held.port, ip2int(PEER), 21,
                                                   now=101.0 + ip_servers.CLIENT_PORT_MAX_S))


class Way(unittest.TestCase):
    def test_ax25_switch_defaults(self):
        cfg = normalize_ip_cfg(ip_cfg())
        self.assertIs(cfg['servers']['ftp']['ax25'], False)     # new server: off (F5)
        self.assertNotIn('ax25', cfg['servers']['pop3'])        # older: as stored, both ways as before
        self.assertTrue(ax25_way('pop3', cfg['servers']['pop3']))
        cfg = normalize_ip_cfg(ip_cfg(ftp={'on': True, 'port': FTP, 'ax25': True},
                                      pop3={'on': True, 'port': POP3, 'ax25': False}))
        self.assertIs(cfg['servers']['ftp']['ax25'], True)
        self.assertIs(cfg['servers']['pop3']['ax25'], False)
        self.assertIs(normalize_ip_cfg(ip_cfg(ftp={'on': True, 'port': FTP, 'ax25': 1}))['servers']['ftp']['ax25'],
                      False)                                # only exactly True


class Setters(unittest.TestCase):
    def test_import_never_widens_the_way(self):
        from cfg import cfg_transfer
        fn = cfg_transfer._routing_import_rules
        for local, file, want in ((False, True, False), (True, True, True), (True, False, False),
                                  (None, True, False), (True, None, False)):
            old_e = {'on': True, 'port': FTP}
            new_e = {'on': True, 'port': FTP}
            if local is not None:
                old_e['ax25'] = local
            if file is not None:
                new_e['ax25'] = file
            with self.subTest(local=local, file=file):
                new = {'ip': {'servers': {'ftp': new_e}}}
                fn({'ip': {'servers': {'ftp': old_e}}}, new)
                self.assertIs(new['ip']['servers']['ftp']['ax25'], want)
        # an older server locally off for AX.25, the file without the key: stays off (its default would be on)
        new = {'ip': {'servers': {'pop3': {'on': True, 'port': POP3}}}}
        fn({'ip': {'servers': {'pop3': {'on': True, 'port': POP3, 'ax25': False}}}}, new)
        self.assertIs(new['ip']['servers']['pop3']['ax25'], False)

    def test_gui_model_keeps_the_way(self):
        from gui.routing import ip_servers_model as ism
        servers = {'pop3': {'on': True, 'port': POP3, 'ax25': False}}
        got, bad = ism.collect(servers, {'pop3': (True, str(POP3 + 10))})
        self.assertEqual(bad, [])
        self.assertEqual(got['pop3'], {'on': True, 'port': POP3 + 10, 'ax25': False})

    def test_admin_setter(self):
        from core.routing.admin import RoutingAdmin
        routing = {'ip': {'servers': {}}}
        admin = RoutingAdmin.__new__(RoutingAdmin)
        admin._ip_cfg = lambda r: r['ip']
        admin._change_ip = lambda fnc: fnc(routing)
        admin.ip_set_server('ftp', on=True, port=FTP, ax25=True)
        self.assertEqual(routing['ip']['servers']['ftp'], {'on': True, 'port': FTP, 'ax25': True})
        admin.ip_set_server('ftp', ax25=False)
        self.assertIs(routing['ip']['servers']['ftp']['ax25'], False)


class FromTheNet(unittest.TestCase):
    """ SECURITY>CORE-126 SOLL 1 (N172): a server opened on the NET/ROM IP from the net needs the step-up 'switch' -
    on, its way over AX.25 on, a new port, the kernel interface, a wider allowed net; off and narrower free """
    REC = None

    def need(self, old, new):
        from types import SimpleNamespace
        from core.ui_port import net_admin as na
        from core.ui_port.commands import COMMANDS
        with mock.patch.object(na, '_stored', lambda area: old):
            return na.step_up_need(COMMANDS['cfg.set'], {'area': 'routing', 'value': new},
                                   SimpleNamespace(account='MD5ADM', id=7))

    @staticmethod
    def routing(**ftp):
        entry = dict({'on': True, 'port': FTP, 'ax25': False}, **ftp)
        return {'ip': {'servers': {'ftp': entry}, 'kernel': {'enabled': True, 'dev': 'popt0', 'ip': KERNEL_IP,
                                                             'bits': 32}, 'allowed_nets': ['10.0.0.0/24']}}

    def test_ax25_on_needs_the_step_up(self):
        self.assertEqual(self.need(self.routing(), self.routing(ax25=True)), 'switch')
        self.assertEqual(self.need(self.routing(ax25=True), self.routing()), '')

    def test_what_opens(self):
        off = self.routing(on=False)
        self.assertEqual(self.need(off, self.routing()), 'switch')
        self.assertEqual(self.need(self.routing(), off), '')
        self.assertEqual(self.need(self.routing(), self.routing(port=FTP + 9)), 'switch')
        self.assertEqual(self.need(off, self.routing(on=False, port=FTP + 9)), '')       # off: no listener
        wider = self.routing()
        wider['ip']['allowed_nets'] = ['10.0.0.0/24', '172.16.0.0/12']
        self.assertEqual(self.need(self.routing(), wider), 'switch')
        self.assertEqual(self.need(wider, self.routing()), '')
        moved = self.routing()
        moved['ip']['kernel']['ip'] = '10.0.0.9'
        self.assertEqual(self.need(self.routing(), moved), 'switch')
        self.assertEqual(self.need(self.routing(), self.routing()), '')

    def test_notice_keys(self):
        from core.ui_port import net_admin as na
        self.assertEqual(na.routing_widened(self.routing(on=False), self.routing(ax25=True)),
                         ['ip.servers.ftp.on', 'ip.servers.ftp.ax25'])


class Router(unittest.TestCase):
    def setUp(self):
        from core.routing.ip import ip_codec as c
        from core.routing.ip.ip_service import IpService
        from core.routing.ip.ip_tables import KERNEL
        from core.routing.routing_db import RoutingDB
        ip_servers._reset_for_tests()
        self.addCleanup(ip_servers._reset_for_tests)
        self.c = c
        engine = mock.MagicMock()
        engine.params = {'autoipr': 1}
        engine.db = RoutingDB()
        engine.enabled = False
        self.svc = IpService(engine)
        self.kernel = mock.Mock()
        self.kernel.write.return_value = True
        self.kernel.snapshot.return_value = dict(mtu=236)
        self.load(ip_cfg())
        self.listening = {FTP, POP3}
        self.data = {}                                      # port -> owner
        for name, fnc in (('listening_ports', lambda: frozenset(self.listening)),
                          ('data_ports_listening', lambda owners=None: frozenset(
                              p for p, o in self.data.items() if owners is None or o in owners))):
            patcher = mock.patch.object(ip_servers, name, fnc)
            patcher.start()
            self.addCleanup(patcher.stop)

    def load(self, cfg):
        from core.routing.ip.ip_tables import KERNEL
        c, svc = self.c, self.svc
        svc.load_config({'ip': cfg})
        svc.cfg['kernel']['enabled'] = True
        svc.my_ip, svc.my_bits = c.ip2int(MY_IP), 24
        svc.routes.add(c.ip2int(KERNEL_IP), 32, 0, KERNEL)
        svc.kernel = self.kernel

    def send(self, port, iface=None, src=PEER, sport=12345):
        from core.routing.ip.ip_tables import NETROM
        c = self.c
        header = c.IpHeader(src=c.ip2int(src), dst=c.ip2int(KERNEL_IP), ttl=10, protocol=6)
        payload = bytes([sport >> 8, sport & 0xFF, port >> 8, port & 0xFF]) + b'\x00' * 16
        self.svc.kernel.write.reset_mock()
        with mock.patch.object(self.svc.router, 'icmp_output'):
            self.svc.router.input(c.build_ip(header, payload), NETROM if iface is None else iface, 'MD1XXX')
        if self.svc.kernel.write.call_count:
            return ''
        return self.svc.drops[-1][1]

    def test_ftp_over_ax25_only_with_its_switch(self):
        self.assertEqual(self.send(FTP), '')                    # NET/ROM
        self.assertEqual(self.send(FTP, iface=1), 'kernel_way_off')
        self.assertEqual(self.send(POP3, iface=1), '')          # an older server: both ways
        self.load(ip_cfg(ftp={'on': True, 'port': FTP, 'ax25': True}, pop3={'on': True, 'port': POP3}))
        self.assertEqual(self.send(FTP, iface=1), '')

    def test_data_ports_follow_their_owner(self):
        self.data = {DATA: 'ftp'}
        self.assertEqual(self.send(DATA), '')
        self.assertEqual(self.send(DATA, iface=1), 'kernel_way_off')
        self.load(ip_cfg(ftp={'on': True, 'port': FTP, 'ax25': True}))
        self.assertEqual(self.send(DATA, iface=1), '')

    def test_client_port_from_its_remote_end_only(self):
        held = ip_servers.client_port('ftp', PEER, 21)
        self.assertEqual(self.send(held.port, sport=21), '')
        self.assertEqual(self.send(held.port, iface=1, sport=21), '')      # the client's answers: either way
        self.assertEqual(self.send(held.port, sport=22), 'kernel_port_shut')
        self.assertEqual(self.send(held.port, src='10.0.0.6', sport=21), 'kernel_port_shut')
        held.release()
        self.assertEqual(self.send(held.port, sport=21), 'kernel_port_shut')

    def test_way_from_ax25_way_also_unnormalized(self):
        """ SECURITY>CORE-126 KANN 2: one truth - an ftp entry without the key is off for AX.25 here too """
        self.svc.cfg['servers']['ftp'] = {'on': True, 'port': FTP}
        self.assertEqual(self.send(FTP, iface=1), 'kernel_way_off')
        self.svc.cfg['servers']['pop3'] = {'on': True, 'port': POP3}
        self.assertEqual(self.send(POP3, iface=1), '')

    def test_a_shut_port_stays_shut(self):
        self.assertEqual(self.send(22), 'kernel_port_shut')
        self.assertEqual(self.send(22, iface=1), 'kernel_port_shut')


class SetupCheck(unittest.TestCase):
    def keys(self, cfg, routes):
        from core.wizard.setup_check import _check_netrom_ip
        return [f.text_key for f in _check_netrom_ip(cfg, None, routes)]

    def test_no_route_over_the_kernel_interface(self):
        self.assertIn('wz_ck_nrip_no_route', self.keys(ip_cfg(), lambda dev: 0))
        for routes in (lambda dev: 2, lambda dev: None, None):
            self.assertNotIn('wz_ck_nrip_no_route', self.keys(ip_cfg(), routes))
        off = dict(ip_cfg(), kernel=dict(enabled=False, dev='popt0', ip=KERNEL_IP, bits=32))
        self.assertNotIn('wz_ck_nrip_no_route', self.keys(off, lambda dev: 0))

    def test_the_finding_names_only_the_device(self):
        from core.wizard.setup_check import _check_netrom_ip
        (f,) = [f for f in _check_netrom_ip(ip_cfg(), None, lambda dev: 0) if f.text_key == 'wz_ck_nrip_no_route']
        self.assertEqual(f.args, ('popt0', 'popt0'))                   # no address (spec §5)

    def test_proc_route(self):
        from core.wizard.setup_check import host_dev_routes
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'route')
            with open(path, 'w', encoding='ascii') as f:
                f.write('Iface\tDestination\tGateway\tFlags\n'
                        'eth0\t00000000\t0100000A\t0003\n'
                        'popt0\t000210AC\t00000000\t0001\n'
                        'popt0x\t000210AC\t00000000\t0001\n')
            self.assertEqual(host_dev_routes('popt0', path), 1)
            self.assertEqual(host_dev_routes('tun9', path), 0)
            self.assertIsNone(host_dev_routes('popt0', os.path.join(tmp, 'none')))

    def test_text_key_in_the_string_table(self):
        from cfg.string_tab_wizard import STR_TABLE_WIZARD as TAB
        row = TAB['wz_ck_nrip_no_route']
        self.assertEqual(len(row), len(TAB['wz_ck_nrip_forward']))
        self.assertTrue(all(r.count('{}') == 2 for r in row))


if __name__ == '__main__':
    unittest.main()
