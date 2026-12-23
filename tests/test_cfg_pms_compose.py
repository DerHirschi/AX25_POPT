import cli  # noqa: F401  (import order: avoids circular imports)
"""
PRIO 86 (KOORDINATION>CONFIG-66): config keys of the message center, pms_signatures and pms_quote
(cfg/pms_compose_cfg.py). Factory values, normalizers, default signature per own call and type, quote rule,
older configs without the keys, export section bbs, schema not remote.
"""
import unittest

from cfg import cfg_schema as S
from cfg import cfg_transfer as T
from cfg import pms_compose_cfg as C
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin


def _sigs(**default):
    return {'sigs': [{'name': 'Standard', 'text': '73 de MD1ABC'}, {'name': 'Kurz', 'text': '73'}],
            'default': default}


class Factory(unittest.TestCase):

    def test_values(self):
        self.assertEqual(C.getNew_pms_signatures_cfg(), {'sigs': [], 'default': {'*': {'PN': '', 'BL': ''}}})
        self.assertEqual(C.getNew_pms_quote_cfg(), {'on': True, 'max_lines': 20, 'cut_old': True})

    def test_fresh_copies(self):
        a = C.getNew_pms_signatures_cfg()
        a['sigs'].append({'name': 'x', 'text': ''})
        self.assertEqual(C.getNew_pms_signatures_cfg()['sigs'], [])


class NormalizeSignatures(unittest.TestCase):

    def test_good_value_unchanged(self):
        good = _sigs(**{'*': {'PN': 'Standard', 'BL': 'Kurz'}, 'MD1ABC-2': {'PN': 'Kurz', 'BL': ''}})
        self.assertEqual(C.normalize_pms_signatures_cfg(good), good)

    def test_broken(self):
        for raw in (None, [], 'x', {'sigs': 'x', 'default': []}):
            with self.subTest(raw=raw):
                self.assertEqual(C.normalize_pms_signatures_cfg(raw), C.getNew_pms_signatures_cfg())

    def test_names_texts_limits(self):
        raw = {'sigs': [{'name': '  Standard ', 'text': 'a\r\nb\rc'}, {'name': 'standard', 'text': 'zweite'},
                        {'name': '', 'text': 'ohne Namen'}, 'x', {'name': 'N' * 50, 'text': 'T' * 2000},
                        {'name': 3, 'text': 'x'}]}
        norm = C.normalize_pms_signatures_cfg(raw)
        self.assertEqual(norm['sigs'][0], {'name': 'Standard', 'text': 'a\nb\nc'})
        self.assertEqual(len(norm['sigs']), 2)                         # duplicate, empty, broken left out
        self.assertEqual(len(norm['sigs'][1]['name']), C.SIG_NAME_MAX)
        self.assertEqual(len(norm['sigs'][1]['text']), C.SIG_TEXT_MAX)
        many = {'sigs': [{'name': 'S{}'.format(i), 'text': ''} for i in range(C.SIG_MAX + 5)]}
        self.assertEqual(len(C.normalize_pms_signatures_cfg(many)['sigs']), C.SIG_MAX)

    def test_defaults(self):
        raw = _sigs(**{'md1abc': {'PN': 'kurz', 'BL': 'Fehlt'}, 'NO CALL': {'PN': 'Kurz'}, '*': 'x'})
        norm = C.normalize_pms_signatures_cfg(raw)
        # call upper case, name matched without case to its stored spelling, unknown name -> none
        self.assertEqual(norm['default']['MD1ABC'], {'PN': 'Kurz', 'BL': ''})
        self.assertNotIn('NO CALL', norm['default'])
        self.assertEqual(norm['default']['*'], {'PN': '', 'BL': ''})
        # counter-check: '*' is always there, also when the file has no defaults
        self.assertIn('*', C.normalize_pms_signatures_cfg({'sigs': []})['default'])


class DefaultSignature(unittest.TestCase):

    def test_order_call_ssid_base_all(self):
        cfg = _sigs(**{'*': {'PN': 'Standard', 'BL': 'Standard'}, 'MD1ABC': {'PN': 'Kurz', 'BL': ''}})
        self.assertEqual(C.default_signature(cfg, 'MD1ABC', 'PN'), '73')
        self.assertEqual(C.default_signature(cfg, 'md1abc-7', 'pn'), '73')        # base call of the SSID
        self.assertEqual(C.default_signature(cfg, 'MD2DEF', 'BL'), '73 de MD1ABC')    # '*'
        # an own entry with '' means none, no fall back to '*' (counter-check to the line above)
        self.assertEqual(C.default_signature(cfg, 'MD1ABC', 'BL'), '')

    def test_unknown(self):
        cfg = _sigs(**{'*': {'PN': 'Standard', 'BL': ''}})
        self.assertEqual(C.default_signature(cfg, 'MD1ABC', 'T'), '')
        self.assertEqual(C.default_signature(None, 'MD1ABC', 'PN'), '')
        self.assertEqual(C.default_signature(cfg, None, 'PN'), '73 de MD1ABC')


class Quote(unittest.TestCase):

    def test_normalize(self):
        self.assertEqual(C.normalize_pms_quote_cfg({'on': False, 'max_lines': 5, 'cut_old': False}),
                         {'on': False, 'max_lines': 5, 'cut_old': False})
        for raw, want in ((0, 1), (500, 200), ('7', 20), (True, 20), (None, 20)):
            with self.subTest(raw=raw):
                self.assertEqual(C.normalize_pms_quote_cfg({'max_lines': raw})['max_lines'], want)
        self.assertEqual(C.normalize_pms_quote_cfg({'on': 0, 'cut_old': 'no'}), C.getNew_pms_quote_cfg())
        self.assertEqual(C.normalize_pms_quote_cfg([]), C.getNew_pms_quote_cfg())

    def test_quote_lines(self):
        text = '\nHallo\r\n> alt\n>> älter\nSamstag passt?\n\n'
        self.assertEqual(C.quote_lines(text, C.getNew_pms_quote_cfg()), ['> Hallo', '> Samstag passt?'])
        # counter-check: cut_old off keeps the older quotes
        self.assertEqual(C.quote_lines(text, {'cut_old': False}),
                         ['> Hallo', '> > alt', '> >> älter', '> Samstag passt?'])
        self.assertEqual(C.quote_lines(text, {'on': False}), [])
        self.assertEqual(len(C.quote_lines('\n'.join(['x'] * 50), {})), 20)
        self.assertEqual(C.quote_lines(None, {}), [])


class InTheConfig(TmpDataDirMixin, unittest.TestCase):

    def test_older_config_gets_the_factory_values(self):
        cfg = Main_CFG()
        self.assertEqual(cfg.get_CFG_by_key('pms_signatures'), C.getNew_pms_signatures_cfg())
        self.assertEqual(cfg.get_CFG_by_key('pms_quote'), C.getNew_pms_quote_cfg())

    def test_export_section_and_import_normalized(self):
        self.assertIn('pms_signatures', dict(T.SECTIONS)['bbs'])
        self.assertIn('pms_quote', dict(T.SECTIONS)['bbs'])
        cfg = Main_CFG()
        T._write_section(cfg, 'bbs', {'bbs_main': cfg.get_CFG_by_key('bbs_main'), 'pms_quote': {'max_lines': 999},
                                      'pms_signatures': {'sigs': [{'name': 'A', 'text': 'x'}, 'kaputt']}})
        self.assertEqual(cfg.get_CFG_by_key('pms_quote')['max_lines'], 200)
        self.assertEqual(cfg.get_CFG_by_key('pms_signatures')['sigs'], [{'name': 'A', 'text': 'x'}])

    def test_schema_not_remote(self):
        for path in ('pms_quote.on', 'pms_quote.max_lines', 'pms_quote.cut_old'):
            with self.subTest(path=path):
                self.assertIsNotNone(S.find(path))
                self.assertFalse(S.remote_writable(path))
        self.assertTrue(S.validate('pms_quote.max_lines', 20)[0])
        self.assertFalse(S.validate('pms_quote.max_lines', 201)[0])


if __name__ == '__main__':
    unittest.main()
