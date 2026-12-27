"""
Review R17 P-N8: GET_CONFIG must not send secrets over the air (e.g. key '*' with MQTT/DB/APRS-IS
credentials). Secret keys (cfg_transfer.SECRET_KEY + *_pw/*_pwd) are masked when reading; a SET
that carries the mask back keeps the stored secret.
"""
import json
import unittest
from collections import OrderedDict
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from prp.prp_admin.prp_admin_modules import prpAdminMod_config
from prp.prp_admin.prp_admin_modules.prpAdminMod_config import (AdminConfigModule, SECRET_MASK, mask_secrets,
                                                                 unmask_secrets, is_secret_key)


class _Cfg:
    def __init__(self):
        self.tab = {
            'aprs_cfg': {'ais_call': 'MD1ABC', 'ais_pass': '12345', 'ais_host': ('192.0.2.1', 14580)},
            'mqtt_cfg': {'broker': {'user': 'u', 'password': 'geheim', 'api_key': 'k', 'token': ''}},
            'db_cfg': OrderedDict([('db_pw', 'x'), ('name', 'popt')]),
            'svc_cfg': {'login': {'user': 'u', 'password': 'geheim2'}},      # a remote-writable section with a path
            'gui_parm': {'x': 1},
        }
        self._default_cfg_tab = dict(self.tab)
        self.saved = 0

    def get_CFG_by_key(self, key):
        return self.tab.get(key)

    def set_CFG_by_key(self, key, value):
        self.tab[key] = value

    def save_MAIN_CFG_to_file(self):
        self.saved += 1


class TestMaskRules(unittest.TestCase):
    def test_keys(self):
        for k in ('ais_pass', 'password', 'api_key', 'token', 'db_pw', 'sys_pwd', 'mqtt_secret'):
            self.assertTrue(is_secret_key(k), k)
        for k in ('ais_call', 'passive', 'bypass_x', 'pwr', 'keep_alive', 'name'):
            self.assertFalse(is_secret_key(k), k)

    def test_mask_keeps_types_and_empty(self):
        v = mask_secrets({'a': OrderedDict([('pass', 'x'), ('n', 1)]), 'token': '', 'l': [{'password': 'y'}]})
        self.assertEqual(v, {'a': OrderedDict([('pass', SECRET_MASK), ('n', 1)]), 'token': '',
                             'l': [{'password': SECRET_MASK}]})
        self.assertIsInstance(v['a'], OrderedDict)

    def test_unmask_keeps_stored_secret(self):
        current = {'user': 'u', 'password': 'geheim'}
        self.assertEqual(unmask_secrets({'user': 'v', 'password': SECRET_MASK}, current),
                         {'user': 'v', 'password': 'geheim'})
        self.assertEqual(unmask_secrets({'password': 'neu'}, current), {'password': 'neu'})
        self.assertEqual(unmask_secrets(SECRET_MASK, 'geheim', 'ais_pass'), 'geheim')


class TestGetSet(unittest.TestCase):
    def setUp(self):
        self.cfg = _Cfg()
        p = mock.patch.object(prpAdminMod_config, 'POPT_CFG', self.cfg)
        p.start()
        self.addCleanup(p.stop)
        handler = SimpleNamespace(prp_root=SimpleNamespace(prp_rights=None), uid='U', has_admin_access=True,
                                  remote_logged_in=True)
        self.mod = AdminConfigModule(handler)

    def _call(self, **req):
        return json.loads(self.mod.handle(json.dumps(req).encode()))

    def test_get_star_masks(self):
        raw = json.dumps(self._call(op='get', key='*'))
        for secret in ('12345', 'geheim', '"k"'):
            self.assertNotIn(secret, raw)
        val = self._call(op='get', key='*')['value']
        self.assertEqual(val['aprs_cfg']['ais_pass'], SECRET_MASK)
        self.assertEqual(val['aprs_cfg']['ais_call'], 'MD1ABC')
        self.assertEqual(val['mqtt_cfg']['broker']['token'], '')                 # empty stays empty

    def test_get_section_and_path_mask(self):
        self.assertEqual(self._call(op='get', key='aprs_cfg')['value']['ais_pass'], SECRET_MASK)
        self.assertEqual(self._call(op='get', key='aprs_cfg.ais_pass')['value'], SECRET_MASK)
        self.assertEqual(self._call(op='get', key='mqtt_cfg.broker')['value']['password'], SECRET_MASK)
        self.assertNotIn('"x"', json.dumps(self._call(op='get', key='db_cfg')))

    def test_set_back_with_mask_keeps_secret(self):
        sec = self._call(op='get', key='aprs_cfg')['value']
        sec['ais_call'] = 'MD2XYZ'
        self.assertEqual(self._call(op='set', key='aprs_cfg', value=sec)['status'], 'ok')
        self.assertEqual(self.cfg.tab['aprs_cfg']['ais_pass'], '12345')
        self.assertEqual(self.cfg.tab['aprs_cfg']['ais_call'], 'MD2XYZ')
        self._call(op='set', key='svc_cfg.login.password', value=SECRET_MASK)
        self.assertEqual(self.cfg.tab['svc_cfg']['login']['password'], 'geheim2')
        self._call(op='set', key='svc_cfg.login.password', value='neu')          # a real new secret is set
        self.assertEqual(self.cfg.tab['svc_cfg']['login']['password'], 'neu')

    def test_mqtt_cfg_not_writable_remotely(self):
        """ R72: mqtt_cfg is local only (cfg/schema LOCAL_ONLY_SECTIONS, SECURITY>WEB-53): no new password from afar """
        for value in ('neu', SECRET_MASK):
            self.assertEqual(self._call(op='set', key='mqtt_cfg.broker.password', value=value)['status'], 'error')
        self.assertEqual(self.cfg.tab['mqtt_cfg']['broker']['password'], 'geheim')


if __name__ == '__main__':
    unittest.main()
