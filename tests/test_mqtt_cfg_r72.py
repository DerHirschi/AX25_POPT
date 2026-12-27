"""
PRIO 107 step 1 (DEV-Web/berichte/SKIZZE_MQTT_HA.md §1/§2): the config section mqtt_cfg, its schema, local rules,
the paho check and the setup check. No paho needed (ws, vps and the Pis have none): paho is faked by an importer.
Addresses RFC 5737, calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import logging
import types
import unittest

from cfg import cfg_schema as S
from cfg import cfg_transfer
from cfg.mqtt_cfg import (ENTITY_GROUPS, PORT_PLAIN, PORT_TLS, clean_prefix, default_prefix, effective_prefix,
                          getNew_mqtt_cfg, normalize_mqtt_cfg, public_view)
from cfg.schema import LOCAL_FIELDS, LOCAL_ONLY_SECTIONS
from cfg.schema import mqtt as mqtt_schema
from core.wizard import setup_check
from mqtt_client import paho_check
from cfg_tmpdir import TmpDataDirMixin

SECRET = 'geheim-MD1ABC-42'


class TestSection(unittest.TestCase):
    def test_defaults_off_and_valid(self):
        cfg = getNew_mqtt_cfg()
        self.assertFalse(cfg['enabled'])
        self.assertFalse(cfg['commands'])
        self.assertFalse(cfg['tls'])
        self.assertEqual(cfg['port'], PORT_PLAIN)
        self.assertEqual(normalize_mqtt_cfg(cfg), cfg)
        self.assertEqual(normalize_mqtt_cfg(None), cfg)
        self.assertEqual(cfg['entities'], ENTITY_GROUPS)
        self.assertFalse(cfg['entities']['stations'])           # calls of others: off (Q3)
        self.assertFalse(cfg['entities']['gpio_out'])

    def test_bad_values_fall_back(self):
        got = normalize_mqtt_cfg({'enabled': 'yes', 'host': 'bro ker', 'port': 0, 'tls': 1, 'user': 'x' * 65,
                                  'mqtt_pass': 'a\nb', 'client_id': 'popt id', 'prefix': 'popt/#',
                                  'discovery_prefix': '/ha', 'publish_interval_s': 5, 'commands': 'on',
                                  'entities': {'status': 'no', 'unknown': True, 'stations': True}, 'extra': 1})
        self.assertEqual((got['enabled'], got['host'], got['port'], got['tls'], got['user'], got['mqtt_pass']),
                         (False, '', PORT_PLAIN, False, '', ''))
        self.assertEqual((got['client_id'], got['prefix'], got['discovery_prefix'], got['publish_interval_s']),
                         ('', '', 'homeassistant', 60))
        self.assertFalse(got['commands'])
        self.assertEqual((got['entities']['status'], got['entities']['stations']), (True, True))
        self.assertNotIn('unknown', got['entities'])
        self.assertNotIn('extra', got)

    def test_tls_port_default_and_password_kept_as_is(self):
        got = normalize_mqtt_cfg({'tls': True, 'host': '192.0.2.10', 'mqtt_pass': ' mit Leer '})
        self.assertEqual(got['port'], PORT_TLS)
        self.assertEqual(got['mqtt_pass'], ' mit Leer ')

    def test_prefix(self):
        self.assertEqual(clean_prefix('popt/md1abc'), 'popt/md1abc')
        for bad in ('popt/+', 'popt/#', '/popt', 'popt/', 'popt//x', 'po pt', 'x' * 65, None, 5):
            self.assertEqual(clean_prefix(bad), '', bad)
        self.assertEqual(default_prefix('MD1ABC-7'), 'popt/md1abc')
        self.assertEqual(default_prefix(''), 'popt')
        self.assertEqual(effective_prefix({'prefix': ''}, 'MD1ABC'), 'popt/md1abc')       # two PoPT: own prefix
        self.assertEqual(effective_prefix({'prefix': 'shack/popt'}, 'MD1ABC'), 'shack/popt')

    def test_public_view_never_shows_the_password(self):
        view = public_view({'mqtt_pass': SECRET, 'user': 'md1abc'})
        self.assertIs(view['mqtt_pass'], True)
        self.assertNotIn(SECRET, repr(view))
        self.assertIs(public_view({})['mqtt_pass'], False)


class TestConfigRules(unittest.TestCase):
    def test_local_only_and_local_fields(self):
        self.assertIn('mqtt_cfg', LOCAL_ONLY_SECTIONS)              # the remote admin never writes it
        for key in ('enabled', 'host', 'port', 'tls', 'tls_ca', 'user', 'mqtt_pass', 'client_id', 'prefix',
                    'commands'):
            self.assertIn(key, LOCAL_FIELDS['mqtt_cfg'], key)       # an import keeps the local value
        self.assertEqual(S.check_remote_set('mqtt_cfg', {'enabled': True}, {})[1], ['mqtt_cfg'])

    def test_password_is_a_secret_in_the_schema(self):
        self.assertTrue(cfg_transfer.SECRET_KEY.search('mqtt_pass'))
        self.assertTrue(S.is_secret('mqtt_cfg.mqtt_pass'))

    def test_schema_covers_every_key_and_defaults_validate(self):
        paths = {e['path'] for e in mqtt_schema.ENTRIES}
        cfg = getNew_mqtt_cfg()
        for key in cfg:
            if key in ('version', 'entities'):
                continue
            self.assertIn(f'mqtt_cfg.{key}', paths, key)
        for name in ENTITY_GROUPS:
            self.assertIn(f'mqtt_cfg.entities.{name}', paths)
        self.assertEqual(set(mqtt_schema.ENTITY_TEXTS), set(ENTITY_GROUPS))
        for entry in mqtt_schema.ENTRIES:
            found, value = S.get_path({'mqtt_cfg': cfg}, entry['path'])
            self.assertTrue(found, entry['path'])
            ok, normalized, error = S.validate(entry['path'], value)
            self.assertTrue(ok, (entry['path'], error))
            self.assertEqual(normalized, value)
            self.assertFalse(entry['remote'])
        self.assertIn('mqtt', S.AREAS)



class TestPoptConfig(TmpDataDirMixin, unittest.TestCase):
    def test_section_getter_setter(self):
        from cfg.popt_config import Main_CFG
        cfg = Main_CFG()
        self.addCleanup(cfg.close_saves, 30)
        self.assertEqual(cfg._config['mqtt_cfg'], getNew_mqtt_cfg())
        cfg.set_mqtt_cfg({'enabled': True, 'host': '192.0.2.10', 'port': 'x', 'junk': 1})
        got = cfg.get_mqtt_cfg()
        self.assertEqual((got['enabled'], got['host'], got['port']), (True, '192.0.2.10', PORT_PLAIN))
        self.assertNotIn('junk', cfg._config['mqtt_cfg'])
        got['host'] = '198.51.100.1'
        self.assertEqual(cfg.get_mqtt_cfg()['host'], '192.0.2.10')     # a copy

    def test_export_without_the_password_and_import_keeps_local(self):
        from cfg.popt_config import Main_CFG
        cfg = Main_CFG()
        self.addCleanup(cfg.close_saves, 30)
        cfg.set_mqtt_cfg(dict(getNew_mqtt_cfg(), mqtt_pass=SECRET, user='md1abc', host='192.0.2.10'))
        plain = cfg_transfer.build_export(cfg, sections=['mqtt'])
        self.assertNotIn(SECRET, repr(plain))
        self.assertIn('md1abc', repr(plain))
        self.assertIn(SECRET, repr(cfg_transfer.build_export(cfg, sections=['mqtt'], with_secrets=True)))
        self.assertIn('mqtt', cfg_transfer.SECTIONS)

    def test_import_never_switches_on_or_moves_the_broker(self):
        from cfg.popt_config import Main_CFG
        cfg = Main_CFG()
        self.addCleanup(cfg.close_saves, 30)
        cfg.set_mqtt_cfg(dict(getNew_mqtt_cfg(), enabled=True, commands=True, host='198.51.100.7', user='md2xyz',
                              prefix='fremd/popt', discovery=False, publish_interval_s=300))
        doc = cfg_transfer.loads_export(cfg_transfer.dumps_export(cfg_transfer.build_export(cfg, sections=['mqtt'])))
        cfg.set_mqtt_cfg(dict(getNew_mqtt_cfg(), host='192.0.2.10', user='md1abc'))       # this station
        for mode in cfg_transfer.MODES:
            with self.subTest(mode):
                cfg_transfer.apply_import(cfg, doc, modes={'mqtt': mode}, sections=['mqtt'], backup=False)
                got = cfg.get_mqtt_cfg()
                self.assertEqual((got['enabled'], got['commands'], got['host'], got['user'], got['prefix']),
                                 (False, False, '192.0.2.10', 'md1abc', ''))
                self.assertEqual((got['discovery'], got['publish_interval_s']), (False, 300))   # from the file


class TestRemoteGuiHits(unittest.TestCase):
    """ SECURITY>WEB-53 SOLL 1 (net_admin, DEV-Core): what a cfg.set on mqtt_cfg from the remote GUI counts as """
    def test_endpoint_file_and_unchanged_password(self):
        from core.ui_port import net_admin
        old = dict(getNew_mqtt_cfg(), host='192.0.2.10', mqtt_pass=SECRET)
        self.assertIn('mqtt_cfg', net_admin.NET_AREAS)
        self.assertEqual(net_admin.cfg_hits('mqtt_cfg', old, dict(old, host='198.51.100.7')), ([], ['host']))
        self.assertEqual(net_admin.cfg_hits('mqtt_cfg', old, dict(old, tls=True)), ([], ['tls']))
        self.assertEqual(net_admin.cfg_hits('mqtt_cfg', old, dict(old, tls_ca='/etc/x.pem')), (['tls_ca'], []))
        self.assertEqual(net_admin.cfg_hits('mqtt_cfg', old, dict(old, mqtt_pass='***')), ([], []))
        self.assertEqual(net_admin.cfg_hits('mqtt_cfg', old, dict(old, mqtt_pass='neu-1')), ([], ['mqtt_pass']))
        self.assertEqual(net_admin.cfg_hits('mqtt_cfg', old, dict(old, publish_interval_s=120)), ([], []))

class TestPahoCheck(unittest.TestCase):
    @staticmethod
    def importer(mods):
        def imp(name):
            if name not in mods:
                raise ImportError(name)
            return mods[name]
        return imp

    def test_states(self):
        enums = types.SimpleNamespace(VERSION2=2)
        new = {'paho.mqtt': types.SimpleNamespace(__version__='2.1.0'),
               'paho.mqtt.client': types.SimpleNamespace(CallbackAPIVersion=enums)}
        old = {'paho.mqtt': types.SimpleNamespace(__version__='1.6.1'),
               'paho.mqtt.client': types.SimpleNamespace()}
        too_low = {'paho.mqtt': types.SimpleNamespace(__version__='2.0.0'),
                   'paho.mqtt.client': types.SimpleNamespace(CallbackAPIVersion=enums)}
        self.assertEqual(paho_check.paho_state(self.importer(new)), paho_check.PAHO_OK)
        self.assertEqual(paho_check.paho_state(self.importer(old)), paho_check.PAHO_OLD)
        self.assertEqual(paho_check.paho_state(self.importer(too_low)), paho_check.PAHO_OLD)
        self.assertEqual(paho_check.paho_state(self.importer({})), paho_check.PAHO_MISSING)

        def broken(name):
            raise RuntimeError('half installed')
        self.assertEqual(paho_check.paho_state(broken), paho_check.PAHO_MISSING)

    def test_the_real_import_does_not_raise(self):
        self.assertIn(paho_check.paho_state(), (paho_check.PAHO_OK, paho_check.PAHO_MISSING, paho_check.PAHO_OLD))


class TestSetupCheck(unittest.TestCase):
    def keys(self, cfg, paho='ok'):
        return [f.text_key for f in setup_check._check_mqtt(cfg, paho)]

    def on(self, **over):
        return dict(dict(getNew_mqtt_cfg(), enabled=True, host='192.0.2.10'), **over)

    def test_nothing_while_off(self):
        self.assertEqual(self.keys(getNew_mqtt_cfg(), 'no_paho'), [])
        self.assertEqual(self.keys(None, 'no_paho'), [])

    def test_findings(self):
        self.assertEqual(self.keys(self.on()), [])
        self.assertEqual(self.keys(self.on(), 'no_paho'), ['wz_ck_mqtt_no_paho'])
        self.assertEqual(self.keys(self.on(), 'paho_old'), ['wz_ck_mqtt_paho_old'])
        self.assertEqual(self.keys(self.on(), None), [])
        self.assertEqual(self.keys(self.on(host='')), ['wz_ck_mqtt_no_host'])
        self.assertEqual(self.keys(self.on(mqtt_pass=SECRET)), ['wz_ck_mqtt_plain_pass'])
        self.assertEqual(self.keys(self.on(mqtt_pass=SECRET, tls=True)), [])
        for local in ('127.0.0.1', 'localhost', '[::1]'):
            self.assertEqual(self.keys(self.on(mqtt_pass=SECRET, host=local)), [], local)

    def test_in_check_setup_and_texts(self):
        from cfg.string_tab_wizard import STR_TABLE_WIZARD
        out = setup_check.check_setup(mqtt_cfg=self.on(host=''), mqtt_paho='no_paho')
        self.assertIn('wz_ck_mqtt_no_paho', [f.text_key for f in out])
        for key in ('wz_ck_mqtt_no_paho', 'wz_ck_mqtt_paho_old', 'wz_ck_mqtt_no_host', 'wz_ck_mqtt_plain_pass'):
            self.assertEqual(len(STR_TABLE_WIZARD[key]), 11, key)
            for text in STR_TABLE_WIZARD[key]:
                self.assertNotIn('192.0.2', text)
                text.format()
        self.assertIn('2.1', STR_TABLE_WIZARD['wz_ck_mqtt_no_paho'][0])

    def test_every_finding_opens_the_mqtt_page(self):
        """ R72 step 6 (KOORDINATION, LISTEN_ABGLEICH_R72 #2): the fix button opens Settings > MQTT / Home Assistant """
        from gui.wizard import center_app
        found = setup_check._check_mqtt(self.on(host=''), 'no_paho') + setup_check._check_mqtt(self.on(), 'paho_old') \
            + setup_check._check_mqtt(self.on(mqtt_pass=SECRET), 'ok')
        self.assertEqual(sorted(f.text_key for f in found), ['wz_ck_mqtt_no_host', 'wz_ck_mqtt_no_paho',
                                                            'wz_ck_mqtt_paho_old', 'wz_ck_mqtt_plain_pass'])
        for finding in found:
            self.assertEqual((finding.fix, finding.area), (setup_check.FIX_SETTINGS, 'mqtt'), finding)
            self.assertEqual(center_app.fix_target(finding), 'settings:mqtt_settings')

    def test_check_popt_cfg_asks_paho_only_when_on(self):
        from unittest import mock
        import inspect
        real_check = setup_check.check_setup
        calls = []
        cfg = mock.MagicMock()
        cfg.get_mqtt_cfg.return_value = getNew_mqtt_cfg()
        # by path, not the module object of this file: a test before may have put a fresh mqtt_client.paho_check
        # into sys.modules, and check_popt_cfg imports paho_state from there (paho installed or not)
        with mock.patch('mqtt_client.paho_check.paho_state', lambda: calls.append(1) or 'no_paho'), \
                mock.patch.object(setup_check, 'check_setup', lambda *a: a):
            # by name: check_setup has grown behind mqtt_paho (R72 PRIO 106 prp_cfg, gpio_cfg ...)
            at = list(inspect.signature(real_check).parameters).index('mqtt_paho')
            args = setup_check.check_popt_cfg(cfg, beacon_switch=True)
            self.assertEqual(calls, [])
            self.assertIsNone(args[at])
            cfg.get_mqtt_cfg.return_value = self.on()
            args = setup_check.check_popt_cfg(cfg, beacon_switch=True)
            self.assertEqual((calls, args[at]), ([1], 'no_paho'))


class TestNoSecretInLogs(unittest.TestCase):
    def test_setup_check_and_view_log_nothing_secret(self):
        with self.assertLogs('PoPT', logging.DEBUG) as logs:
            logging.getLogger('PoPT').debug('marker')
            setup_check._check_mqtt(dict(getNew_mqtt_cfg(), enabled=True, host='192.0.2.10', mqtt_pass=SECRET), 'ok')
            public_view({'mqtt_pass': SECRET})
        self.assertNotIn(SECRET, '\n'.join(logs.output))


class TestPrototypeGone(unittest.TestCase):
    def test_no_fixed_broker_in_the_package(self):
        import os
        import mqtt_client
        folder = os.path.dirname(mqtt_client.__file__)
        names = sorted(n for n in os.listdir(folder) if n.endswith('.py'))
        self.assertFalse({'popt_mqtt_client.py', 'mqtt_devices.py', 'mqtt_test.py'} & set(names))
        for name in names:
            with open(os.path.join(folder, name), encoding='utf-8') as f:
                text = f.read()
            self.assertNotRegex(text, r"(?i)(username_pw_set|connect)\(\s*['\"]", name)     # no fixed values


if __name__ == '__main__':
    unittest.main()
