import cli  # noqa: F401  (import order: avoids circular imports)
"""
R40 printer stage 1 (DEV-TNC): cfg/printer_cfg.py - defaults, normalize, getter/setter, old config without the
key, schema entries and the import rule (an export never brings paths along, never switches 'on' or 'monitor' on).
"""
import os
import tempfile
import unittest

from cfg import cfg_schema as S, cfg_transfer as T
from cfg.printer_cfg import (CHOICES, LIMITS, LPR_QUEUE_RE, getNew_printer_cfg, normalize_printer_cfg,
                             parse_sequence, target_ready)
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin

PATH_KEYS = ('device', 'serial_port', 'file', 'lpr_queue', 'custom_init', 'custom_exit')


class NormalizeTest(unittest.TestCase):
    def test_defaults(self):
        cfg = getNew_printer_cfg()
        self.assertEqual((cfg['on'], cfg['monitor'], cfg['target'], cfg['columns'], cfg['page_lines']),
                         (False, False, 'file', 80, 66))
        # N108: plain text with CR LF and FF by default
        self.assertEqual((cfg['control'], cfg['eol'], cfg['form_feed'], cfg['margin_left'], cfg['margin_top']),
                         ('none', 'crlf', 'page', 0, 0))
        self.assertEqual(normalize_printer_cfg(None), cfg)
        self.assertEqual(normalize_printer_cfg({}), cfg)
        self.assertEqual(normalize_printer_cfg('x'), cfg)

    def test_every_choice_and_limit(self):
        cfg = getNew_printer_cfg()
        for key, choices in CHOICES.items():
            self.assertIn(cfg[key], choices, key)
            for value in choices:
                self.assertEqual(normalize_printer_cfg({key: value})[key], value)
        for key, (low, high) in LIMITS.items():
            self.assertEqual(normalize_printer_cfg({key: low - 1})[key], low)
            self.assertEqual(normalize_printer_cfg({key: high + 1})[key], high)

    def test_invalid_values(self):
        got = normalize_printer_cfg({'columns': 136, 'page_lines': '70', 'channels': [3, 1, True, 99, 3],
                                     'lpr_queue': 'a b', 'on': 1, 'target': 'net', 'unknown': 5,
                                     'file': 'x\x07y', 'buffer_lines': True})
        new = getNew_printer_cfg()
        self.assertEqual(got['columns'], 136)
        self.assertEqual(got['page_lines'], 70)             # a number as text is taken (free number, N108)
        self.assertEqual(got['channels'], [1, 3])
        self.assertEqual(got['lpr_queue'], '')
        self.assertFalse(got['on'])
        self.assertEqual(got['target'], new['target'])
        self.assertNotIn('unknown', got)
        self.assertNotIn('\x07', got['file'])
        self.assertEqual(got['buffer_lines'], new['buffer_lines'])

    def test_free_sizes_and_margins(self):
        got = normalize_printer_cfg({'columns': 100, 'page_lines': 51, 'margin_left': 8, 'margin_top': 3,
                                     'margin_bottom': 3})
        self.assertEqual((got['columns'], got['page_lines'], got['margin_left'], got['margin_top'],
                          got['margin_bottom']), (100, 51, 8, 3, 3))
        got = normalize_printer_cfg({'columns': 20, 'margin_left': 40, 'page_lines': 10, 'margin_top': 20,
                                     'margin_bottom': 20, 'header': True})
        self.assertEqual((got['margin_left'], got['margin_top'], got['margin_bottom']), (10, 7, 0))

    def test_sequences(self):
        self.assertEqual(parse_sequence(''), b'')
        self.assertEqual(parse_sequence('1B 40'), b'\x1b@')
        self.assertEqual(parse_sequence('1b40 0F'), b'\x1b@\x0f')
        self.assertEqual(parse_sequence('<ESC>@<esc>R<2>'), b'\x1b@\x1bR\x02')
        self.assertEqual(parse_sequence('<ESC>x<1><SI>'), b'\x1bx\x01\x0f')
        for bad in ('<FOO>', 'ä', 'a<b', '<256>', '\x1b@', '<ESC>' * 65, '1B ' * 65, None, 5):
            self.assertIsNone(parse_sequence(bad), repr(bad))
        got = normalize_printer_cfg({'custom_init': '<ESC>@', 'custom_exit': '<BAD>'})
        self.assertEqual((got['custom_init'], got['custom_exit']), ('<ESC>@', ''))

    def test_queue_regex(self):
        self.assertTrue(LPR_QUEUE_RE.match('Epson_LX-300.1'))
        for bad in ('a b', '-P x', 'a;rm', 'ä'):
            self.assertFalse(LPR_QUEUE_RE.match(bad), bad)

    def test_copy(self):
        raw = {'channels': [2, 1]}
        normalize_printer_cfg(raw)
        self.assertEqual(raw, {'channels': [2, 1]})

    def test_target_ready(self):
        cfg = getNew_printer_cfg()
        self.assertFalse(target_ready(cfg))                  # file without a name
        self.assertTrue(target_ready(dict(cfg, file='out.prn')))
        self.assertTrue(target_ready(dict(cfg, target='lpr')))        # the default queue
        self.assertFalse(target_ready(dict(cfg, target='device')))
        self.assertTrue(target_ready(dict(cfg, target='serial', serial_port='/dev/ttyUSB0')))


class MainCfgTest(TmpDataDirMixin, unittest.TestCase):
    def test_getter_setter(self):
        cfg = Main_CFG()
        self.assertEqual(cfg.get_printer_cfg(), getNew_printer_cfg())
        cfg.set_printer_cfg({'on': True, 'target': 'lpr', 'columns': 136, 'buffer_lines': 10 ** 9})
        got = cfg.get_printer_cfg()
        self.assertEqual((got['on'], got['target'], got['columns'], got['buffer_lines']),
                         (True, 'lpr', 136, LIMITS['buffer_lines'][1]))
        got['on'] = False                                    # a copy
        self.assertTrue(cfg.get_printer_cfg()['on'])
        cfg.save_MAIN_CFG_to_file()
        self.assertEqual(Main_CFG().get_printer_cfg()['columns'], 136)

    def test_old_config_without_key(self):
        cfg = Main_CFG()
        cfg._config.pop('printer_cfg', None)
        cfg.save_MAIN_CFG_to_file()
        self.assertEqual(Main_CFG().get_printer_cfg(), getNew_printer_cfg())


class SchemaTest(unittest.TestCase):
    def test_entries(self):
        paths = {e['path'] for e in S.SCHEMA if e['path'].startswith('printer_cfg.')}
        self.assertEqual(paths, {'printer_cfg.' + key for key in getNew_printer_cfg()})
        for path in paths:
            self.assertFalse(S.find(path)['remote'], path)
        for key, choices in CHOICES.items():
            self.assertEqual(tuple(v for v, _n in S.find('printer_cfg.' + key)['choices']), tuple(choices), key)
        for key, limit in LIMITS.items():
            self.assertEqual(S.find('printer_cfg.' + key)['range'], limit, key)


class ImportTest(TmpDataDirMixin, unittest.TestCase):
    def _doc(self, printer):
        src = Main_CFG()
        src.set_printer_cfg(printer)
        return T.loads_export(T.dumps_export(T.build_export(src, sections=['general'])))

    def _import(self, doc, local):
        with tempfile.TemporaryDirectory() as tmp:
            here = os.getcwd()
            os.chdir(tmp)
            try:
                os.makedirs(os.path.join('data', 'userdata'))
                dst = Main_CFG()
                dst.set_printer_cfg(local)
                T.apply_import(dst, doc, modes={'general': T.MODE_MERGE}, sections=['general'], backup=False)
                return dst.get_printer_cfg()
            finally:
                os.chdir(here)

    def _foreign(self):
        return self._doc({'on': True, 'monitor': True, 'target': 'device', 'device': '/dev/sda',
                          'file': '/etc/passwd', 'serial_port': '/dev/ttyS9', 'lpr_queue': 'other',
                          'columns': 136, 'page_lines': 72})

    def test_export_has_no_paths(self):
        exported = self._foreign()['sections']['general'].get('printer_cfg', {})
        self.assertEqual(exported.get('columns'), 136)
        for key in PATH_KEYS + ('target',):
            self.assertNotIn(key, exported, key)

    def test_import_takes_form_not_paths_nor_switches(self):
        local = dict(getNew_printer_cfg(), file='mine.prn')
        got = self._import(self._foreign(), local)
        self.assertEqual((got['columns'], got['page_lines']), (136, 72))         # the form is taken
        self.assertEqual((got['target'], got['file'], got['device'], got['lpr_queue']), ('file', 'mine.prn', '', ''))
        self.assertFalse(got['on'])
        self.assertFalse(got['monitor'])

    def test_counterprobe_switch_off_is_taken(self):
        got = self._import(self._doc({'on': False, 'monitor': False}),
                           dict(getNew_printer_cfg(), on=True, monitor=True, file='mine.prn'))
        self.assertFalse(got['on'])
        self.assertFalse(got['monitor'])
        kept = self._import(self._foreign(), dict(getNew_printer_cfg(), on=True, monitor=True, file='mine.prn'))
        self.assertTrue(kept['on'] and kept['monitor'])          # a local 'on' stays on


if __name__ == '__main__':
    unittest.main()
