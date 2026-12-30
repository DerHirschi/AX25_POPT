"""PRIO 184 (rest d, idea.txt line 39, sketch DEV-GUI/SKIZZE_P184_REST.md): the date format of the GUI - German (the
factory, as before), ISO or US - Settings > General > Location & units (unit_cfg['date_fmt']). Only what the GUI
shows: the core, the CLI and the logs keep the German form (fnc.str_fnc.conv_time_DE_str is unchanged). Every
style is at most as wide as the German one (no table column gets too narrow); tables sorting by the shown date read
it back in the chosen style and in the German one. A scan of gui/ finds date patterns that bypass fnc/date_fmt.
Tk-free."""
import ast
import datetime
import os
import re
import time
import unittest

from cfg.units import DATE_FMTS, getNew_unit_cfg, normalize_unit_cfg
from fnc import date_fmt
from fnc.str_fnc import conv_time_DE_str

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DT = datetime.datetime(2026, 12, 31, 23, 59, 58)
PATTERNS = ('%d.%m.%y %H:%M:%S', '%d.%m.%Y %H:%M', '%d.%m. %H:%M', '%d.%m.\n%H:00', '%a %d.%m.%Y', '%d.%m.')
# German date patterns in gui/ that stay German on purpose: file -> why
KEEP = {
    'gui/guiMain/guiMain_QsoExportWin.py': 'the header of an exported file, not the window',
    'gui/msgcenter/data_model.py': 'reads the dates of stored data (input formats), shows none',
    'gui/aprs/guiAPRS_Monitor/tree_sort.py': 'the German pattern goes through date_fmt.strptime',
}


class Styles(unittest.TestCase):
    def setUp(self):
        self.addCleanup(date_fmt.set_style, date_fmt.style())

    def test_examples(self):
        want = {'de': ('31.12.26', '31.12.2026', '31.12.'), 'iso': ('26-12-31', '2026-12-31', '12-31'),
                'us': ('12/31/26', '12/31/2026', '12/31')}
        for name, (short, long_, day) in want.items():
            date_fmt.set_style(name)
            with self.subTest(name=name):
                self.assertEqual(date_fmt.strftime('%d.%m.%y', DT), short)
                self.assertEqual(date_fmt.strftime('%d.%m.%Y', DT), long_)
                self.assertEqual(date_fmt.strftime('%d.%m.', DT), day)

    def test_factory_is_german_as_before(self):
        date_fmt.set_style(None)
        self.assertEqual(date_fmt.style(), 'de')
        self.assertEqual(date_fmt.de_str(DT), conv_time_DE_str(DT))
        for pat in PATTERNS:
            self.assertEqual(date_fmt.pattern(pat), pat)

    def test_never_wider_than_german(self):
        for name in DATE_FMTS:
            for pat in PATTERNS:
                with self.subTest(name=name, pat=pat):
                    self.assertLessEqual(len(date_fmt.strftime_in(name, pat, DT)),
                                         len(date_fmt.strftime_in('de', pat, DT)))

    def test_every_kind_of_time(self):
        date_fmt.set_style('iso')
        epoch = time.mktime(DT.timetuple())
        for t in (DT, DT.date(), time.localtime(epoch), epoch, int(epoch)):
            with self.subTest(t=type(t).__name__):
                self.assertTrue(date_fmt.strftime('%d.%m.%y', t).startswith('26-12-31'))
        self.assertRegex(date_fmt.strftime('%d.%m.%Y'), r'^\d{4}-\d\d-\d\d$')     # now

    def test_sort_back_in_each_style_and_the_german_text(self):
        german = date_fmt.strftime_in('de', '%d.%m.%y %H:%M:%S', DT)
        for name in DATE_FMTS:
            date_fmt.set_style(name)
            with self.subTest(name=name):
                self.assertEqual(date_fmt.strptime(date_fmt.de_str(DT), '%d.%m.%y %H:%M:%S'), DT)
                self.assertEqual(date_fmt.strptime(german, '%d.%m.%y %H:%M:%S'), DT)    # shown before the switch
                with self.assertRaises(ValueError):
                    date_fmt.strptime('not a date', '%d.%m.%y %H:%M:%S')

    def test_de_str_odd_values(self):
        self.assertEqual(date_fmt.de_str('already text'), 'already text')
        self.assertEqual(date_fmt.de_str(object()), '---')

    def test_unknown_style_is_german(self):
        date_fmt.set_style('klingon')
        self.assertEqual(date_fmt.style(), 'de')


class Config(unittest.TestCase):
    def test_unit_cfg(self):
        self.assertEqual(getNew_unit_cfg()['date_fmt'], 'de')
        self.assertEqual(normalize_unit_cfg({})['date_fmt'], 'de')
        self.assertEqual(normalize_unit_cfg({'date_fmt': 'ISO'})['date_fmt'], 'iso')
        self.assertEqual(normalize_unit_cfg({'date_fmt': 'x'})['date_fmt'], 'de')

    def test_settings_form(self):
        from gui.settings import general_model as model
        form = model.form_from_cfg({}, {'date_fmt': 'us'}, {})
        self.assertEqual(form['date_fmt'], 'us')
        result, _errors = model.collect(dict(form, date_fmt='iso'), {}, {'date_fmt': 'us'}, {})
        self.assertEqual(result['unit']['date_fmt'], 'iso')
        self.assertIn('unit', model.changed_parts(result, {}, {'date_fmt': 'us'}, {}))

    def test_core_side_unchanged(self):
        # the CLI and the core keep the German form: conv_time_DE_str never reads the style
        date_fmt.set_style('us')
        self.addCleanup(date_fmt.set_style, 'de')
        self.assertEqual(conv_time_DE_str(DT), '31.12.26 23:59:58')


class GuiScan(unittest.TestCase):
    """ every German date pattern of gui/ goes through fnc/date_fmt """

    DIRECT = re.compile(r"""(?:time\.strftime|\.strftime|strptime)\([^)]*?['"][^'"]*%d\.%m\.""")

    def files(self):
        for base, _dirs, names in os.walk(os.path.join(ROOT, 'gui')):
            for name in names:
                if name.endswith('.py'):
                    path = os.path.join(base, name)
                    yield os.path.relpath(path, ROOT).replace(os.sep, '/'), path

    def test_no_date_pattern_bypasses_the_helper(self):
        bad = []
        for rel, path in self.files():
            with open(path, encoding='utf-8') as f:
                src = f.read()
            if '%d.%m.' not in src or rel in KEEP:
                continue
            for node in ast.walk(ast.parse(src)):
                if not isinstance(node, ast.Call):
                    continue
                func = node.func
                name = func.attr if isinstance(func, ast.Attribute) else getattr(func, 'id', '')
                if name not in ('strftime', 'strptime'):
                    continue
                owner = func.value if isinstance(func, ast.Attribute) else None
                if isinstance(owner, ast.Name) and owner.id == 'date_fmt':
                    continue
                if any(isinstance(a, ast.Constant) and isinstance(a.value, str) and '%d.%m.' in a.value
                       for a in node.args):
                    bad.append(f'{rel}:{node.lineno}')
            for line_no, line in enumerate(src.splitlines(), 1):
                if 'conv_time_DE_str(' in line and 'last_edit' not in line and not line.lstrip().startswith('#'):
                    bad.append(f'{rel}:{line_no} conv_time_DE_str')
        self.assertEqual(bad, [])

    def test_constants_used_through_the_helper(self):
        # TIME_FMT / RANGE_FMT / DATE_FMT of the windows: no plain strftime with them
        bad = []
        for rel, path in self.files():
            with open(path, encoding='utf-8') as f:
                src = f.read()
            if rel in KEEP:
                continue
            for line_no, line in enumerate(src.splitlines(), 1):
                if re.search(r'(?<!date_fmt)\.strf?p?time\((TIME_FMT|RANGE_FMT|DATE_FMT)\b', line) or \
                        re.search(r'(?<![\w.])(time|datetime)\.strf?p?time\([^)]*(TIME_FMT|RANGE_FMT|DATE_FMT)\b',
                                  line):
                    bad.append(f'{rel}:{line_no}')
        self.assertEqual(bad, [])


if __name__ == '__main__':
    unittest.main()
