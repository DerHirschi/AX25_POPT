import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
KOORDINATION>GUI-322 (GCV key inventory of the Testwache): every key of the factory config the address rule
(leaks.ADDR_KEY) took, against the rule with its place and form exceptions (leaks._addr: the routing place rule,
NOT_ADDR_FORMS). The difference is exactly the list of false hits below; every real address stays masked, and each
freed key is masked again as soon as it holds an address. Calls MD<n>xxx, addresses RFC 5737 / 10.x.
"""
import copy
import unittest

from cfg_tmpdir import TmpDataDirMixin  # noqa: E402
from core.ui_port import leaks

# the false hits of the factory config: a number, a switch, a rule or rights dict, a converse name
FREED = {
    'bbs_mail_servers.nntp.max_conn_ip', 'bbs_mail_servers.pop3.max_conn_ip', 'bbs_mail_servers.smtp.max_conn_ip',
    'web.bbs.max_conn_ip', 'web.sys.max_conn_ip', 'bbs_main.netx_tell_ip_links',
    'converse.guard.rate_host', 'converse.host_enabled', 'converse.host_limits', 'converse.host_links',
    'converse.host_ssid', 'converse.hostname',
    'ft_cfg.didadit_blocksize_ip', 'ft_cfg.didadit_timeout_ip_s',
    'right_level_tab.telnet_guest', 'security.rules.axip_garbage',
    'routing.axip_share', 'routing.ip', 'routing.ip.no_ip_links',
    'routing.ip.kernel.ip', 'routing.ip.my_ip',        # empty at the factory: empty stays empty (with a value: masked)
}
# real addresses: masked as before
KEPT = {'aprs_ais.ais_host', 'db_cfg.host', 'mcast_cfg.mcast_axip_list', 'mqtt_cfg.host', 'web.bbs.allowed_hosts',
        'web.bbs.host', 'web.sys.allowed_hosts', 'web.sys.host'}
ADDRESS = '10.0.0.1'


def walk(value, path, ctx, out):
    """ (path, key, value, place) of every dict key, the place as leaks gives it on the way down """
    if isinstance(value, dict):
        for k, v in value.items():
            sub = f'{path}.{k}' if path else str(k)
            out.append((sub, k, v, ctx))
            walk(v, sub, leaks._child_ctx(value, k, ctx), out)
    elif isinstance(value, (list, tuple)):
        for i, v in enumerate(value):
            walk(v, f'{path}[{i}]', ctx, out)


class TestInventory(TmpDataDirMixin, unittest.TestCase):

    def setUp(self):
        super().setUp()
        from cfg.popt_config import Main_CFG
        self.cfg = Main_CFG()
        self.rows = []
        for area in sorted(self.cfg.cfg_areas()):
            rows = []
            walk({'area': area, 'value': self.cfg.get_area(area)[1]}, '', None, rows)
            self.rows += [(p.replace('value', area, 1), k, v, c) for p, k, v, c in rows if p.startswith('value')]

    def test_difference_is_the_false_hits(self):
        old = {p for p, k, _v, _c in self.rows if isinstance(k, str) and leaks.ADDR_KEY.search(k)}
        new = {p for p, k, v, c in self.rows if leaks._addr(k, c, v)}
        self.assertEqual(old - new, FREED)
        self.assertEqual(new - old, set())                  # nothing masked that was plain
        self.assertLessEqual(KEPT, {p for p in new if '[' not in p})

    def test_a_freed_key_with_an_address_is_masked(self):
        """ counter-check per false hit: its value an address (text, in a list) - masked again """
        rows = {p: (k, c) for p, k, _v, c in self.rows}
        for path in sorted(FREED):
            key, ctx = rows[path]
            for value in (ADDRESS, [ADDRESS], f'{ADDRESS}:10093'):
                with self.subTest(path=path, value=value):
                    self.assertTrue(leaks._addr(key, ctx, value))

    def test_a_key_without_its_value_counts_as_before(self):
        for path in sorted(FREED - {'routing.axip_share', 'routing.ip', 'routing.ip.no_ip_links'}):
            key = path.rsplit('.', 1)[-1]
            self.assertTrue(leaks._addr(key), path)

    def test_whole_config_out_leaks_no_address(self):
        """ the factory config with addresses put in at the real address places and inside the freed dicts """
        areas = {area: copy.deepcopy(self.cfg.get_area(area)[1]) for area in self.cfg.cfg_areas()}
        areas['converse']['host_links'] = [{'name': 'md2nod', 'call': 'MD2NOD-3', 'mode': 'tcp', 'addr': ADDRESS,
                                            'tcp_port': 10093, 'enabled': True}]
        areas['routing']['ip']['my_ip'] = ADDRESS
        areas['routing']['axip_share']['allow'] = [f'{ADDRESS}:10093']
        areas['db_cfg']['host'] = ADDRESS
        for fn in (leaks.redact, leaks.redact_result):
            for name, value in areas.items():
                with self.subTest(fn=fn.__name__, area=name):
                    self.assertNotIn(ADDRESS, str(fn({'area': name, 'value': value})))
        out = leaks.redact_result({'area': 'converse', 'value': areas['converse']})['value']
        self.assertEqual(out['host_links'][0]['call'], 'MD2NOD-3')          # the freed list shows its partners
        self.assertEqual(out['host_ssid'], areas['converse']['host_ssid'])

    def test_frozen_forms(self):
        self.assertEqual(leaks.NOT_ADDR_FORMS, {
            'max_conn_ip': 'int', 'didadit_blocksize_ip': 'int', 'didadit_timeout_ip_s': 'int', 'rate_host': 'int',
            'host_ssid': 'int', 'host_enabled': 'bool', 'netx_tell_ip_links': 'bool', 'hostname': 'name',
            'host_limits': 'map', 'host_links': 'list', 'telnet_guest': 'map', 'axip_garbage': 'map'})

    def test_seeded_keys_of_the_testwache(self):
        """ the forms on their own: a switch, an address text, the connect history address field """
        self.assertFalse(leaks._addr('netx_tell_ip_links', None, True))
        self.assertTrue(leaks._addr('netx_tell_ip_links', None, ADDRESS))
        self.assertTrue(leaks._addr('address_str', None, 'MD2FAV'))     # connect history: an address field


if __name__ == '__main__':
    unittest.main()
