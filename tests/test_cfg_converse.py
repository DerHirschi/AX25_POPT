import cli  # noqa: F401  (import order: avoids circular imports)
"""
DEV-Converse (released KOORDINATION>CONFIG-21): main key 'converse' with flood protection
settings rate_lines (0 = off, 0..200) and rate_window (1..120 s); host link keys (released
KOORDINATION>CONVERSE-8): host_enabled (off), hostname, host_ssid, host_links, host_limits, trace.
Callsigns are invented (MD<n>xxx).
"""
import unittest

from cfg import cfg_transfer
from cfg.converse_cfg import getNew_converse_cfg, normalize_converse_cfg
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin

DEFAULT = {'rate_lines': 20, 'rate_window': 10, 'host_enabled': False, 'hostname': '', 'host_ssid': 0,
           'station_call': '', 'nodes_alias': '', 'host_links': [], 'host_limits': {}, 'trace': False, 'web_hostnet': False,
           'tcp_listen': False, 'tcp_bind': '127.0.0.1', 'tcp_listen_port': 3600,    # S2: server off by default
           'guard': {'rate_host': 150, 'rate_user': 40, 'rate_channel': 100, 'rate_window': 10,
                     'bans': [], 'filters': []},                                         # S3
           'admins': [], 'chanops': []}                                                  # N118


def expect(**kw):
    return dict(DEFAULT, **kw)


class ConverseNormalizeTest(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(getNew_converse_cfg(), DEFAULT)
        self.assertEqual(normalize_converse_cfg(None), DEFAULT)
        self.assertEqual(normalize_converse_cfg({}), DEFAULT)

    def test_station_call(self):
        """ PRIO 55: '' (node call) by default and for an old config without the key; a call is upper case,
        anything else is read as '' """
        old = {'rate_lines': 20, 'host_enabled': True, 'host_ssid': 3}
        self.assertEqual(normalize_converse_cfg(old)['station_call'], '')
        self.assertEqual(normalize_converse_cfg({'station_call': ' md2cnv-5 '})['station_call'], 'MD2CNV-5')
        for bad in ('MD2CNV-16', 'not a call', 7, None, True):
            self.assertEqual(normalize_converse_cfg({'station_call': bad})['station_call'], '', bad)

    def test_limits_and_invalid_values(self):
        self.assertEqual(normalize_converse_cfg({'rate_lines': 0, 'rate_window': 1}),
                         expect(rate_lines=0, rate_window=1))          # 0 lines = off
        self.assertEqual(normalize_converse_cfg({'rate_lines': 999, 'rate_window': 0}),
                         expect(rate_lines=200, rate_window=1))
        self.assertEqual(normalize_converse_cfg({'rate_lines': -5, 'rate_window': 500}),
                         expect(rate_lines=0, rate_window=120))
        self.assertEqual(normalize_converse_cfg({'rate_lines': 'x', 'rate_window': True}), DEFAULT)
        self.assertEqual(normalize_converse_cfg({'rate_lines': '30'})['rate_lines'], 30)

    def test_unknown_keys_kept_and_input_not_changed(self):
        raw = {'rate_lines': 999, 'future_key': 'x'}
        result = normalize_converse_cfg(raw)
        self.assertEqual(result['future_key'], 'x')
        self.assertEqual(raw['rate_lines'], 999)


    def test_host_switches(self):
        self.assertFalse(normalize_converse_cfg({'host_enabled': 1})['host_enabled'])   # only True
        self.assertTrue(normalize_converse_cfg({'host_enabled': True})['host_enabled'])
        self.assertFalse(normalize_converse_cfg({'trace': 'yes'})['trace'])
        self.assertEqual(normalize_converse_cfg({'host_ssid': 99})['host_ssid'], 15)
        self.assertEqual(normalize_converse_cfg({'host_ssid': 'x'})['host_ssid'], 0)

    def test_hostname(self):
        for good in ('md1nod', 'MD1NOD', 'cb.net', 'abcd'):
            self.assertEqual(normalize_converse_cfg({'hostname': good})['hostname'], good.lower())
        for bad in ('abc', 'abcdefghij', '1234', 'md 1', 'md1nöd', None, 5):
            self.assertEqual(normalize_converse_cfg({'hostname': bad})['hostname'], '')

    def test_host_links(self):
        good = {'name': 'md2nod', 'call': 'md2nod-3', 'mode': 'l2', 'port_id': 1, 'via': ['md5dig']}
        links = normalize_converse_cfg({'host_links': [
            good, dict(good, call='MD3NOD'),                                # same name: dropped
            {'call': 'MD4NOD', 'mode': 'accept'},                           # name from the call
            {'call': 'MD5NOD', 'mode': 'l2'},                               # l2 without port
            {'call': 'not a call', 'port_id': 0}, 'x',
            {'call': 'MD6NOD', 'port_id': True},
            {'call': 'MD7NOD', 'port_id': 0, 'via': ['MD1A'] * 8},
        ]})['host_links']
        self.assertEqual(links, [
            {'name': 'md2nod', 'call': 'MD2NOD-3', 'mode': 'l2', 'port_id': 1, 'via': ['MD5DIG'],
             'enabled': True, 'host': ''},
            {'name': 'md4nod', 'call': 'MD4NOD', 'mode': 'accept', 'port_id': -1, 'via': [],
             'enabled': True, 'host': ''},
        ])
        many = [{'call': f'MD{i % 10}N{chr(65 + i)}', 'port_id': 0} for i in range(15)]
        self.assertEqual(len(normalize_converse_cfg({'host_links': many})['host_links']), 10)
        self.assertEqual(normalize_converse_cfg({'host_links': 'MD2NOD'})['host_links'], [])

    def test_host_limits(self):
        self.assertEqual(normalize_converse_cfg({'host_limits': {
            'links_max': 50, 'link_queue': 10, 'host_timeout': '30', 'dests_max': True,
            'unknown': 5, 'link_rate_lines': 'x'}})['host_limits'],
            {'links_max': 10, 'link_queue': 4096, 'host_timeout': 30})
        self.assertEqual(normalize_converse_cfg({'host_limits': [1]})['host_limits'], {})


class ConverseCfgTest(TmpDataDirMixin, unittest.TestCase):
    def test_default_and_save_load(self):
        cfg = Main_CFG()
        self.assertEqual(cfg.get_converse_cfg(), DEFAULT)
        cfg.set_converse_cfg({'rate_lines': 5, 'rate_window': 30, 'host_enabled': True,
                              'host_links': [{'call': 'MD2NOD', 'port_id': 0}]})
        cfg.save_MAIN_CFG_to_file()
        got = Main_CFG().get_converse_cfg()
        self.assertEqual((got['rate_lines'], got['rate_window'], got['host_enabled']), (5, 30, True))
        self.assertEqual([l['name'] for l in got['host_links']], ['md2nod'])

    def test_copy_semantics(self):
        cfg = Main_CFG()
        got = cfg.get_converse_cfg()
        got['rate_lines'] = 1
        self.assertEqual(cfg.get_converse_cfg(), DEFAULT)
        mine = {'rate_lines': 7, 'rate_window': 7}
        cfg.set_converse_cfg(mine)
        mine['rate_lines'] = 99
        self.assertEqual(cfg.get_converse_cfg()['rate_lines'], 7)

    def test_old_config_gets_missing_sub_keys(self):
        cfg = Main_CFG()
        cfg.set_CFG_by_key('converse', {'rate_lines': 3})
        cfg.save_MAIN_CFG_to_file()
        self.assertEqual(Main_CFG().get_converse_cfg(), dict(DEFAULT, rate_lines=3))

    def test_export_and_import(self):
        self.assertIn('converse', cfg_transfer.SECTIONS['general'])
        cfg = Main_CFG()
        doc = cfg_transfer.build_export(cfg, ['general'])
        doc['sections']['general']['converse'] = {'rate_lines': 500, 'rate_window': 30}
        cfg_transfer.apply_import(cfg, doc, sections=['general'], backup=False)
        self.assertEqual(cfg.get_converse_cfg(), dict(DEFAULT, rate_lines=200, rate_window=30))


if __name__ == '__main__':
    unittest.main()


class TestHostAuto(unittest.TestCase):
    def test_auto_means_learned(self):
        from cfg.converse_cfg import normalize_host_link
        got = normalize_host_link({'name': 'md2nod', 'call': 'MD2NOD', 'mode': 'l2', 'port_id': 0, 'host': 'AUTO'})
        self.assertEqual(got['host'], '')
