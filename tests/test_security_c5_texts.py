"""
Security Center C5: texts and jump targets for notices of other areas (config: an import weakened rules).
Tk-free.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from gui.security import model


class TestConfigImportWeaker(unittest.TestCase):
    NTC = {'area': 'config', 'kind': 'import_weaker', 'text_key': 'sec_ntc_cfg_import_weaker',
           'args': {'n': 2, 'paths': 'security.rules.flood.mode: ban -> warn'}, 'ref': 'rule:security'}

    def test_text_in_every_language(self):
        from cfg.string_tab_security import STR_TABLE_SECURITY as T
        row = T['sec_ntc_cfg_import_weaker']
        self.assertEqual(len(row), 11)
        for text in row:
            out = text.format(**self.NTC['args'])
            self.assertIn('ban -> warn', out)
            self.assertIn('2', out)

    def test_notice_text_and_target(self):
        text = model.notice_text(self.NTC, s=lambda key: {'sec_ntc_cfg_import_weaker': '{n}: {paths}'}.get(key, key))
        self.assertEqual(text, '2: security.rules.flood.mode: ban -> warn')
        self.assertEqual(model.notice_target(self.NTC['ref']), ('rules', {}))


if __name__ == '__main__':
    unittest.main()
