import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
GCV-2 (Testwache), KOORDINATION>GUI-322 - core part: leaks.ADDR_KEY took the routing keys 'axip_share' and 'ip' for
addresses and masked the whole dicts. The remote GUI showed the factory values of the eight AXIP share settings and
of the whole IP setup. Now a place rule (as gpio_cfg) inside the routing area: the two sections go down, only their
address fields are masked (axip_share.allow; ip: my_ip, kernel.ip, arp[].ip, routes[].dest / gateway,
allowed_nets), empty address fields stay empty. Outside the area, and a text where a section is expected: as before.
The rule is frozen here (a change needs DEV-Security). Live-like forms x1 / x10: no address leaves. Calls MD<n>xxx,
addresses RFC 5737 / 10.x.
"""
import json
import unittest

from core.routing.config import normalize_routing_cfg
from core.ui_port import leaks

ADDRS = ('203.0.113.', '198.51.100.', '10.0.', '10.1.', '10.2.')


def routing_cfg(scale: int = 1) -> dict:
    """ a routing area as the user's (bridges, IP routes and ARP), scale times as many entries """
    cfg = normalize_routing_cfg({})
    cfg['axip_share'] = dict(cfg['axip_share'], anomalies=5, window=45, recheck_1=20, recheck_2=40, recheck_3=240,
                             enabled=False, lock=False, lock_fixed=True,
                             allow=[f'203.0.113.{n % 250 + 1}:{10093 + n}' for n in range(4 * scale)])
    cfg['ip'] = dict(
        cfg['ip'], my_ip='10.0.0.1', my_bits=24,
        routes=[dict(dest=f'10.1.{n % 250}.0', bits=24, iface='NETROM', gateway=f'10.0.{n % 250}.2', metric=n,
                     dynamic=False) for n in range(5 * scale)],
        arp=[dict(ip=f'10.2.0.{n % 250 + 1}', iface='NETROM', call=f'MD2A{n:02d}', digis=['MD3DIG'], mode=0,
                  publish=True) for n in range(5 * scale)],
        kernel=dict(enabled=True, dev='popt0', ip='10.0.0.9', bits=24),
        ports={1: dict(ip=True, arp=False), 2: dict(ip=False, arp=True)}, no_ip_links=['MD3ABC', 'MD4ABC'],
        servers={'telnet.1': dict(on=True, port=10093), 'ftp': dict(on=False, port=10094)},
        allowed_nets=['198.51.100.0/24', '10.0.0.0/8'])
    return cfg


def leaked(value) -> list:
    text = json.dumps(value, default=str)
    return [a for a in ADDRS if a in text]


class TestFrozen(unittest.TestCase):

    def test_rule(self):
        self.assertEqual(leaks.ROUTING_AREA, 'routing')
        self.assertEqual(leaks.ROUTING_SECTIONS, frozenset(('axip_share', 'ip')))
        self.assertEqual(leaks.SHARE_ADDR_FIELDS, frozenset(('allow',)))
        self.assertEqual(leaks.RIP_ADDR_FIELDS, frozenset(('dest', 'gateway', 'allowed_nets')))
        self.assertEqual(leaks.RIP_NOT_ADDR, frozenset(('no_ip_links',)))
        self.assertEqual(leaks.RIP_PORT_FLAGS, frozenset(('ip', 'arp')))


class TestRedact(unittest.TestCase):
    FNS = (leaks.redact, leaks.redact_result)

    def test_settings_plain_addresses_masked(self):
        cfg = routing_cfg()
        for fn in self.FNS:
            for wrap in (lambda v: {'routing': v}, lambda v: {'area': 'routing', 'version': 3, 'value': v}):
                with self.subTest(fn=fn.__name__):
                    whole = fn(wrap(cfg))
                    out = whole.get('routing', whole.get('value'))
                    share, ip = out['axip_share'], out['ip']
                    want = {k: v for k, v in cfg['axip_share'].items() if k != 'allow'}
                    self.assertEqual({k: v for k, v in share.items() if k != 'allow'}, want)
                    self.assertEqual(share['allow'], leaks.REDACTED)
                    self.assertEqual((ip['my_ip'], ip['kernel']['ip'], ip['allowed_nets']), (leaks.REDACTED,) * 3)
                    self.assertTrue(all(r['dest'] == r['gateway'] == leaks.REDACTED for r in ip['routes']))
                    self.assertEqual([r['metric'] for r in ip['routes']], [r['metric'] for r in cfg['ip']['routes']])
                    self.assertTrue(all(a['ip'] == leaks.REDACTED for a in ip['arp']))
                    self.assertEqual([a['call'] for a in ip['arp']], [a['call'] for a in cfg['ip']['arp']])
                    self.assertEqual(ip['servers'], cfg['ip']['servers'])
                    self.assertEqual(ip['ports'], cfg['ip']['ports'])
                    self.assertEqual(ip['no_ip_links'], cfg['ip']['no_ip_links'])
                    self.assertEqual((ip['my_bits'], ip['limits']), (24, cfg['ip']['limits']))
                    self.assertEqual(leaked(whole), [])

    def test_live_forms_leak_nothing(self):
        for scale in (1, 10):
            cfg = routing_cfg(scale)
            for fn in self.FNS:
                with self.subTest(scale=scale, fn=fn.__name__):
                    out = fn({'area': 'routing', 'value': cfg})
                    self.assertEqual(leaked(out), [])
                    self.assertEqual(len(out['value']['ip']['routes']), 5 * scale)

    def test_empty_address_fields_stay_empty(self):
        cfg = normalize_routing_cfg({})
        for fn in self.FNS:
            out = fn({'routing': cfg})['routing']
            self.assertEqual(out['axip_share'], cfg['axip_share'])
            self.assertEqual((out['ip']['my_ip'], out['ip']['kernel']['ip'], out['ip']['allowed_nets']), ('', '', []))

    def test_counter_checks(self):
        """ a text where a section is expected, a server or port entry that is no dict, an address in no_ip_links,
        a secret inside a section: masked as before; outside the routing area nothing changed """
        odd = {'axip_share': '203.0.113.7:10093', 'ip': '10.0.0.1'}
        rip = dict(routing_cfg()['ip'], servers={'telnet.1': '10.0.0.5'}, ports={1: dict(ip='10.0.0.6')},
                   no_ip_links=['10.0.0.7'])
        secret = dict(routing_cfg()['axip_share'], password='geheim', token='x1')
        for fn in self.FNS:
            with self.subTest(fn=fn.__name__):
                self.assertEqual(fn({'routing': odd})['routing'], {k: leaks.REDACTED for k in odd})
                out = fn({'routing': dict(routing_cfg(), ip=rip)})['routing']['ip']
                self.assertEqual(out['servers']['telnet.1'], leaks.REDACTED)
                self.assertEqual(out['ports'][1]['ip'], leaks.REDACTED)
                self.assertEqual(out['no_ip_links'], leaks.REDACTED)
                share = fn({'routing': dict(routing_cfg(), axip_share=secret)})['routing']['axip_share']
                self.assertEqual((share['password'], share['token']), (leaks.REDACTED, leaks.REDACTED))
                self.assertEqual(fn({'ip': routing_cfg()['ip'], 'axip_share': routing_cfg()['axip_share']}),
                                 {'ip': leaks.REDACTED, 'axip_share': leaks.REDACTED})     # no routing place
                self.assertEqual(fn({'peers': {'routing': {'ip': '10.0.0.1'}}})['peers']['routing']['ip'],
                                 leaks.REDACTED)

    def test_odd_forms_leak_nothing(self):
        """ Gegenlesung 1: a form the config writers never store (not normalized) - an address in a text or a key
        under any name of an opened section is masked; the known server names stay """
        rip = dict(routing_cfg()['ip'], note='10.0.7.7', extra=['10.0.8.8'],
                   routes=[dict(dest='10.1.0.0', bits=16, iface='KERNEL', gateway='10.0.0.2', metric=1,
                                dynamic=False, via='10.0.9.9')],
                   arp=[dict(ip='10.0.0.3', iface='1', call='MD2XXX', digis=['10.0.0.8'], mode=0, publish=False)],
                   kernel=dict(enabled=True, dev='host.example.org', ip='10.0.0.4', bits=32),
                   ports={'1': {'ip': True, 'arp': '10.0.0.5'}, '10.0.0.6': {'ip': True}},
                   servers={'telnet.1': {'on': True, 'port': 10093}, 'web.bbs': {'on': True, 'port': 10094},
                            'mail.example.org': {'on': True}})
        share = dict(routing_cfg()['axip_share'], comment='host.example.net')
        for fn in self.FNS:
            with self.subTest(fn=fn.__name__):
                out = fn({'area': 'routing', 'value': dict(routing_cfg(), ip=rip, axip_share=share)})
                text = json.dumps(out, default=str)
                for word in ('10.0.', '10.1.', 'example.'):
                    self.assertNotIn(word, text)
                plain = fn({'routing': dict(routing_cfg(), ip=dict(routing_cfg()['ip'], servers={
                    'telnet.1': {'on': True, 'port': 10093}, 'web.bbs': {'on': True, 'port': 10094}}))})
                self.assertEqual(sorted(plain['routing']['ip']['servers']), ['telnet.1', 'web.bbs'])

    def test_find_secrets_and_reveal_name_the_address_fields(self):
        cfg = routing_cfg()
        paths = {p for p, why in leaks.find_secrets({'routing': cfg}) if why == 'address key'}
        self.assertIn('routing.axip_share.allow', paths)
        self.assertIn('routing.ip.routes[0].gateway', paths)
        self.assertNotIn('routing.axip_share', paths)
        self.assertNotIn('routing.ip', paths)
        self.assertNotIn('routing.ip.servers.telnet.1', paths)
        out, revealed = leaks.reveal({'routing': cfg})
        self.assertEqual(out, {'routing': cfg})                     # plain for a reveal (admin, P137)
        self.assertIn('routing.axip_share.allow', revealed)
        self.assertIn('routing.ip.my_ip', revealed)
        self.assertNotIn('routing.ip', revealed)

    def test_admin_on_a_safe_transport_sees_all(self):
        from core.ui_port.secret_gate import STANDING
        cfg = routing_cfg()
        self.assertEqual(STANDING.out({'area': 'routing', 'value': cfg})['value'], cfg)

    @unittest.skipIf(leaks.NEVER_READ.search('axip_share'),
                     "NEVER_READ 'sha' still takes axip_share (DEV-GUI-2, GCV-6)")
    def test_admin_masked_gate_sees_all(self):
        """ Masked (redact_secrets): plain once NEVER_READ no longer takes 'share' (DEV-GUI-2 changes it) """
        from core.ui_port.secret_gate import MASKED, STANDING
        cfg = routing_cfg()
        for gate in (STANDING, MASKED):
            self.assertEqual(gate.out({'area': 'routing', 'value': cfg})['value'], cfg)
        hashed = dict(cfg, axip_share=dict(cfg['axip_share'], pw_hash='ab12', sha256='cd34'))
        for gate in (STANDING, MASKED):                     # counter-check: a hash inside stays never readable
            share = gate.out({'routing': hashed})['routing']['axip_share']
            self.assertEqual((share['pw_hash'], share['sha256']), (leaks.REDACTED, leaks.REDACTED))
            self.assertEqual(share['recheck_3'], 240)


if __name__ == '__main__':
    unittest.main()
