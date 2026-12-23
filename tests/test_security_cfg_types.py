"""
CONFIG>SECURITY-24 (fuzzing of the import, 22.12.): a section of the security config with a wrong type
(true, a list, a string where a dict belongs) crashed normalize_security_cfg and validate_security_cfg with
AttributeError/TypeError - when a damaged popt_cfg.popt was loaded, in the import preview, PRP and the console.
Now: normalize drops what has the wrong type (defaults stay), validate reports it as an error.
"""
import unittest

from core.security.config import getNew_security_cfg, normalize_security_cfg, validate_security_cfg

BAD = (True, False, [1, 2], 'x', 7, 1.5, None, {'a': 1}, ('t',))
SECTIONS = ('protect', 'whitelist', 'trusted_proxies', 'rules', 'port_allow', 'own_call_guard')


class TestWrongTypes(unittest.TestCase):
    def test_top_level_sections(self):
        new = getNew_security_cfg()
        for key in SECTIONS:
            for value in BAD:
                with self.subTest(key=key, value=value):
                    out = normalize_security_cfg({key: value})
                    self.assertEqual(set(out), set(new))
                    validate_security_cfg({key: value})             # no exception
        self.assertEqual(normalize_security_cfg({'rules': True})['rules'], new['rules'])   # defaults stay
        self.assertEqual(normalize_security_cfg({'protect': 'x'})['protect'], [])           # not letter by letter

    def test_inner_entries(self):
        for value in BAD:
            for cfg in ({'whitelist': {'telnet': value}}, {'whitelist': {'telnet': {'nets': value}}},
                        {'trusted_proxies': {'web': value}}, {'rules': {'login_fail': value}},
                        {'rules': {'login_fail': {'per_service': value}}}):
                with self.subTest(cfg=cfg):
                    normalize_security_cfg(cfg)
                    validate_security_cfg(cfg)

    def test_validate_names_the_wrong_section(self):
        paths = {path for path, _msg in validate_security_cfg({'whitelist': True, 'protect': 'x',
                                                               'trusted_proxies': [1], 'rules': 'x'})}
        self.assertEqual(paths, {'whitelist', 'protect', 'trusted_proxies', 'rules'})
        paths = {path for path, _msg in validate_security_cfg({'whitelist': {'telnet': {'nets': 'x'}},
                                                               'trusted_proxies': {'web': True}})}
        self.assertEqual(paths, {'whitelist.telnet', 'trusted_proxies.web'})

    def test_good_values_unchanged(self):
        cfg = {'protect': [{'net': '192.0.2.0/24', 'note': 'n'}],
               'whitelist': {'telnet': {'enabled': True, 'nets': ['198.51.100.0/24']}},
               'trusted_proxies': {'web': ['203.0.113.5/32']}}
        self.assertEqual(validate_security_cfg(cfg), [])
        out = normalize_security_cfg(cfg)
        self.assertEqual(out['protect'], [{'net': '192.0.2.0/24', 'note': 'n'}])
        self.assertEqual(out['whitelist']['telnet']['nets'], [{'net': '198.51.100.0/24', 'note': ''}])
        self.assertEqual(out['trusted_proxies']['web'], [{'net': '203.0.113.5/32', 'note': ''}])


if __name__ == '__main__':
    unittest.main()
