import cli  # noqa: F401  (import order: avoids circular imports)
"""
Config section 'web' (B-0155, KOORDINATION>CONFIG-30): defaults off and on loopback, allow_plain
per area off, normalization, POPT_CFG getter/setter, export/import (allow_plain stays local) and
the schema entries (first section of P1, all local only).
"""
import json
import pickle
import unittest

from cfg import cfg_transfer, web_cfg
from cfg.constant import CFG_data_path, CFG_MAIN_data_file
from cfg.popt_config import Main_CFG
from cfg.schema import LOCAL_ONLY_SECTIONS, P, TYPES, remote_write_refused
from cfg.schema.web import ENTRIES, GROUPS
from cfg_tmpdir import TmpDataDirMixin

TEST_PORT = 10093
TEST_IP = '192.0.2.10'


class WebCfgTest(unittest.TestCase):
    def test_defaults_off_and_local(self):
        cfg = web_cfg.getNew_web_cfg()
        self.assertEqual(sorted(cfg), sorted(web_cfg.AREAS))
        for area in web_cfg.AREAS:
            self.assertFalse(cfg[area]['enabled'])
            self.assertFalse(cfg[area]['allow_plain'])
            self.assertFalse(cfg[area]['behind_proxy'])
            self.assertEqual(cfg[area]['host'], '127.0.0.1')
            self.assertEqual((cfg[area]['tls_cert'], cfg[area]['tls_key']), ('', ''))
        self.assertNotEqual(cfg['bbs']['port'], cfg['sys']['port'])

    def test_registration_keys_only_bbs(self):
        # B-0230 (DEV-Web W2): radio registration on, new accounts read only until approved
        cfg = web_cfg.getNew_web_cfg()
        self.assertIs(cfg['bbs']['reg_radio'], True)
        self.assertIs(cfg['bbs']['reg_approve'], True)
        self.assertNotIn('reg_radio', cfg['sys'])
        self.assertNotIn('reg_approve', cfg['sys'])
        bad = web_cfg.normalize_web_area_cfg('bbs', {'reg_radio': 'no', 'reg_approve': 0})
        self.assertEqual((bad['reg_radio'], bad['reg_approve']), (True, True))
        off = web_cfg.normalize_web_area_cfg('bbs', {'reg_radio': False, 'reg_approve': False})
        self.assertEqual((off['reg_radio'], off['reg_approve']), (False, False))

    def test_defaults_are_fresh(self):
        one = web_cfg.getNew_web_cfg()
        one['bbs']['allowed_hosts'].append('x')
        self.assertEqual(web_cfg.getNew_web_cfg()['bbs']['allowed_hosts'], [])

    def test_unknown_area(self):
        with self.assertRaises(ValueError):
            web_cfg.getNew_web_area_cfg('other')

    def test_normalize_keeps_good_values(self):
        good = web_cfg.getNew_web_cfg()
        good['bbs'].update(enabled=True, host=TEST_IP, port=TEST_PORT, allow_plain=True,
                           head_timeout=5, max_body=2048)
        ret = web_cfg.normalize_web_cfg(good)
        self.assertEqual(ret['bbs']['port'], TEST_PORT)
        self.assertEqual(ret['bbs']['host'], TEST_IP)
        self.assertIs(ret['bbs']['allow_plain'], True)
        self.assertEqual(ret['bbs']['head_timeout'], 5.0)
        self.assertIsInstance(ret['bbs']['head_timeout'], float)
        self.assertEqual(ret['bbs']['max_body'], 2048)

    def test_normalize_invalid_to_default(self):
        default = web_cfg.getNew_web_area_cfg('sys')
        ret = web_cfg.normalize_web_area_cfg('sys', {
            'enabled': 'True', 'allow_plain': 1, 'port': 70000, 'max_conn': True, 'max_head': 4096.5,
            'keepalive': '15', 'host': '  ', 'tls_cert': 5, 'idle_minutes': 0, 'future': {'a': 1}})
        for key in ('enabled', 'allow_plain', 'port', 'max_conn', 'max_head', 'keepalive', 'tls_cert',
                    'idle_minutes'):
            self.assertEqual(ret[key], default[key], key)
        self.assertIs(ret['allow_plain'], False)
        self.assertEqual(ret['host'], '127.0.0.1')
        self.assertEqual(ret['future'], {'a': 1})        # unknown keys stay

    def test_allowed_hosts_cleaned(self):
        ret = web_cfg.normalize_web_area_cfg('bbs', {'allowed_hosts': [' BBS.Example ', '', 5, 'b:10093']})
        self.assertEqual(ret['allowed_hosts'], ['bbs.example', 'b:10093'])
        many = web_cfg.normalize_web_area_cfg('bbs', {'allowed_hosts': [f'h{n}' for n in range(100)]})
        self.assertEqual(len(many['allowed_hosts']), web_cfg.MAX_ALLOWED_HOSTS)
        self.assertEqual(web_cfg.normalize_web_area_cfg('bbs', {'allowed_hosts': 'x'})['allowed_hosts'], [])

    def test_normalize_whole_section(self):
        self.assertEqual(web_cfg.normalize_web_cfg(None), web_cfg.getNew_web_cfg())
        ret = web_cfg.normalize_web_cfg({'bbs': 'broken', 'later': [1]})
        self.assertEqual(ret['bbs'], web_cfg.getNew_web_area_cfg('bbs'))
        self.assertEqual(ret['later'], [1])

    def test_old_names_for_dev_web(self):
        self.assertIs(web_cfg.clean_area_cfg, web_cfg.normalize_web_area_cfg)
        self.assertIs(web_cfg.clean_web_cfg, web_cfg.normalize_web_cfg)


class MainCfgWebTest(TmpDataDirMixin, unittest.TestCase):
    def test_old_config_gets_defaults(self):
        with open(CFG_data_path + CFG_MAIN_data_file, 'wb') as file:
            pickle.dump({'mh_cfg': {}}, file, 2)                # file of an older PoPT: no 'web'
        self.assertEqual(Main_CFG().get_web_cfg(), web_cfg.getNew_web_cfg())

    def test_set_get_and_stored(self):
        cfg = Main_CFG()
        web = cfg.get_web_cfg()
        web['bbs'].update(enabled=True, port=TEST_PORT, max_conn=0)
        cfg.set_web_cfg(web)
        self.assertEqual(cfg.get_web_cfg()['bbs']['port'], TEST_PORT)
        self.assertEqual(cfg.get_web_cfg()['bbs']['max_conn'], web_cfg.getNew_web_area_cfg('bbs')['max_conn'])
        cfg.save_MAIN_CFG_to_file()
        again = Main_CFG().get_web_cfg()
        self.assertTrue(again['bbs']['enabled'])
        self.assertEqual(again['bbs']['port'], TEST_PORT)

    def test_local_only_sections_are_config_keys(self):
        cfg = Main_CFG()
        for section in ('web', 'security', 'right_level_tab', 'glb_rights', 'db_cfg', 'routing'):
            with self.subTest(section=section):
                self.assertIn(section, LOCAL_ONLY_SECTIONS)
                self.assertIsNotNone(cfg.get_default_CFG_by_key(section))

    def test_get_is_a_copy(self):
        cfg = Main_CFG()
        cfg.get_web_cfg()['sys']['enabled'] = True
        self.assertFalse(cfg.get_web_cfg()['sys']['enabled'])


class WebTransferTest(TmpDataDirMixin, unittest.TestCase):
    def _cfg(self, allow_plain_bbs=False):
        cfg = Main_CFG()
        web = cfg.get_web_cfg()
        web['bbs'].update(host=TEST_IP, port=TEST_PORT, allow_plain=allow_plain_bbs,
                          allowed_hosts=['bbs.example'])
        cfg.set_web_cfg(web)
        return cfg

    def test_section_and_restart(self):
        self.assertEqual(cfg_transfer.SECTIONS['web'], ('web',))
        self.assertIn('web', cfg_transfer.RESTART_SECTIONS)

    def test_strip_addresses(self):
        cfg = self._cfg()
        text = json.dumps(cfg_transfer.build_export(cfg, sections=['web'], strip_addresses=True))
        self.assertNotIn(TEST_IP, text)
        self.assertNotIn('bbs.example', text)
        self.assertIn(str(TEST_PORT), text)
        self.assertIn('bbs.example', json.dumps(cfg_transfer.build_export(cfg, sections=['web'])))

    def test_import_never_switches_allow_plain_on(self):
        cfg = self._cfg(allow_plain_bbs=False)
        doc = cfg_transfer.build_export(cfg, sections=['web'])
        for area in web_cfg.AREAS:
            doc['sections']['web']['web'][area]['allow_plain'] = True
        doc['sections']['web']['web']['bbs']['max_conn'] = 8
        preview = cfg_transfer.preview_import(cfg, doc)['web']
        self.assertFalse([c for c in preview['changes'] if 'allow_plain' in str(c)])
        self.assertTrue(preview['restart'])
        for mode in cfg_transfer.MODES:
            cfg_transfer.apply_import(cfg, doc, modes={'web': mode}, backup=False)
            web = cfg.get_web_cfg()
            self.assertFalse(web['bbs']['allow_plain'], mode)
            self.assertFalse(web['sys']['allow_plain'], mode)
            self.assertEqual(web['bbs']['max_conn'], 8)

    def test_import_keeps_listener_local(self):
        # SECURITY>CONFIG-19 SOLL W6: a foreign file neither switches a web area on nor moves its address,
        # certificate paths or proxy/host trust; other fields still come, switching off still works
        cfg = self._cfg()
        doc = cfg_transfer.build_export(cfg, sections=['web'])
        for area in web_cfg.AREAS:
            doc['sections']['web']['web'][area].update(
                enabled=True, host=TEST_IP, port=TEST_PORT + 1, tls_cert='/foreign/cert.pem',
                tls_key='/foreign/key.pem',
                behind_proxy=True, allowed_hosts=['foreign.example'], max_conn=8)
        before = cfg.get_web_cfg()
        for mode in cfg_transfer.MODES:
            cfg_transfer.apply_import(cfg, doc, modes={'web': mode}, backup=False)
            web = cfg.get_web_cfg()
            for area in web_cfg.AREAS:
                for key in ('enabled', 'host', 'port', 'tls_cert', 'tls_key', 'behind_proxy', 'allowed_hosts'):
                    self.assertEqual(web[area][key], before[area][key], (mode, area, key))
                self.assertEqual(web[area]['max_conn'], 8, (mode, area))
        local = cfg.get_web_cfg()
        local['bbs'].update(enabled=True, host=TEST_IP)
        cfg.set_web_cfg(local)
        doc = cfg_transfer.build_export(cfg, sections=['web'])
        doc['sections']['web']['web']['bbs'].update(enabled=False, host='127.0.0.1')
        cfg_transfer.apply_import(cfg, doc, modes={'web': cfg_transfer.MODE_REPLACE}, backup=False)
        web = cfg.get_web_cfg()
        self.assertEqual((web['bbs']['enabled'], web['bbs']['host']), (False, TEST_IP))

    def test_import_keeps_local_allow_plain(self):
        cfg = self._cfg(allow_plain_bbs=True)
        doc = cfg_transfer.build_export(cfg, sections=['web'])
        doc['sections']['web']['web']['bbs']['allow_plain'] = False
        cfg_transfer.apply_import(cfg, doc, modes={'web': cfg_transfer.MODE_REPLACE}, backup=False)
        self.assertTrue(cfg.get_web_cfg()['bbs']['allow_plain'])

    def test_import_is_normalized(self):
        cfg = self._cfg()
        doc = cfg_transfer.build_export(cfg, sections=['web'])
        doc['sections']['web']['web']['sys']['port'] = 0
        cfg_transfer.apply_import(cfg, doc, backup=False)
        self.assertEqual(cfg.get_web_cfg()['sys']['port'], web_cfg.getNew_web_area_cfg('sys')['port'])


class WebSchemaTest(unittest.TestCase):
    def test_every_field_described_once(self):
        paths = [e['path'] for e in ENTRIES]
        self.assertEqual(len(paths), len(set(paths)))
        expected = {f'web.{area}.{key}' for area, conf in web_cfg.getNew_web_cfg().items() for key in conf}
        self.assertEqual(set(paths), expected)

    def test_entries_consistent_with_defaults(self):
        defaults = web_cfg.getNew_web_cfg()
        for entry in ENTRIES:
            _, area, key = entry['path'].split('.')
            value = defaults[area][key]
            with self.subTest(entry['path']):
                self.assertIn(entry['type'], TYPES)
                self.assertIn(entry['group'], GROUPS)
                self.assertFalse(entry['remote'])           # local only (WEB>PRP-1, N51)
                self.assertFalse(entry['secret'])
                self.assertIsNone(cfg_transfer.SECRET_KEY.search(key))
                for text in (entry['label'], entry['help']):
                    self.assertEqual(len(text), 2)
                    self.assertTrue(all(isinstance(t, str) and t.strip() for t in text))
                if entry['range']:
                    low, high = entry['range']
                    self.assertTrue(low <= value <= high)
                if entry['type'] == 'bool':
                    self.assertIsInstance(value, bool)
                if entry['type'] == 'list':
                    self.assertIsInstance(value, list)

    def test_web_and_security_local_only(self):
        # KOORDINATION>CONFIG-31: the central list the remote admin (PRP SET_CONFIG) checks
        for path in ('web', 'web.sys.allow_plain', 'web.bbs.host', ' web.bbs.enabled', 'security',
                     'security.enabled', 'security.trusted_proxies', 'ft_cfg', 'ft_cfg.rx_dir',
                     'ft_cfg.rx_enabled', 'notify', 'notify.targets.log.enabled', 'notify.details'):
            with self.subTest(path=path):
                self.assertTrue(remote_write_refused(path))
        for path in ('mh_cfg', 'mcast_cfg.mcast_welcome_cooldown', 'webx', 'security_x.a', 'ft_cfgs', 'notify_x', ''):
            with self.subTest(path=path):
                self.assertEqual(remote_write_refused(path), '')
        for entry in ENTRIES:
            self.assertIn(entry['path'].split('.')[0], LOCAL_ONLY_SECTIONS)

    def test_schema_never_remote_in_local_only_section(self):
        with self.assertRaises(ValueError):
            P('web.sys.allow_plain', 'web.sys', ('a', 'a'), ('b', 'b'), 'bool', remote=True)
        with self.assertRaises(ValueError):
            P('security.enabled', 'security', ('a', 'a'), ('b', 'b'), 'bool', remote=True)
        with self.assertRaises(ValueError):
            P('mh_cfg.x', 'mh', ('a', 'a'), ('b', 'b'), 'str', secret=True, remote=True)
        self.assertTrue(P('mh_cfg.x', 'mh', ('a', 'a'), ('b', 'b'), 'int', remote=True)['remote'])

    def test_allow_plain_warns(self):
        sys_help = [e for e in ENTRIES if e['path'] == 'web.sys.allow_plain'][0]['help']
        self.assertIn('WARNUNG', sys_help[0])
        self.assertIn('WARNING', sys_help[1])


if __name__ == '__main__':
    unittest.main()
