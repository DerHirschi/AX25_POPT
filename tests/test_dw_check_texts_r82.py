import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""Dire Wolf page: the check texts of the core in the language of the GUI, one hint per cause, a short list
(KOORDINATION>DIREWOLF-65, user 29.12.: on a new port the list was cut, 'exe: path of the direwolf program missing'
and 'gen.mycall: ...' stood in English in the German window, the callsign hint came twice).
Every text the checks write is triggered here; each must have a rule of direwolf_msgs, a text in all 11 languages
and no internal field name in the window. Tk-free."""
import os
import re
import stat
import tempfile
import unittest

from cfg.string_tab_direwolf import STR_TABLE_DIREWOLF
from core.ext_process import direwolf as dw
from core.ext_process import direwolf_gen as dwg
from core.ext_process import ext_ui_port
from core.ext_process.direwolf_setup import InstanceRefused
from gui.settings.port_settings import direwolf_model as dm
from gui.settings.port_settings import direwolf_msgs as dmsg

LANGS = range(11)
# texts whose rule is on purpose only 'invalid value' at the field (a stored config of a wrong type or name)
PLAIN = re.compile(r"^(profile|conf_mode): '|^extra_args: list of strings|^gen\.ptt_type: one of ")
# what the window never shows: a field name of the config before a colon
INTERNAL = re.compile(r'(^|\s)(gen\.\w+|gen|exe|conf|kiss_port|extra_args|ready_timeout|restart_\w+|stop_timeout|'
                      r'conf_mode|profile|name|check)\s*:')
STATIC = {'dw_chk_more', 'dw_chk_more_err', 'dw_chk_all', 'dw_chk_title', 'dw_why_check_failed'}


def get_in(lang: int):
    return lambda key: STR_TABLE_DIREWOLF[key][lang] if key in STR_TABLE_DIREWOLF else key


def _gen_texts() -> set:
    texts = set()
    bad = [dict(adevice='$$', adevice_out='plughw:2,0'), dict(adevice='plughw:1,0', adevice_out='x y@'), dict(arate=1), dict(mycall=''),
           dict(modem=1), dict(ptt_type='x'), dict(ptt_type='serial', ptt_device='x', ptt_line='x'),
           dict(ptt_type='gpio', ptt_gpio=-5), dict(ptt_type='cm108', ptt_device='x'), dict(dcd_gpio=-5),
           dict(ptt_type='gpio', ptt_gpio=4, dcd_gpio=4), dict(txdelay=999), dict(fx25tx=5), dict(il2ptx=7),
           dict(fx25tx=16, il2ptx=0)]
    for kw in bad:
        texts |= set(dwg.check_gen(dwg.new_gen(**dict(dict(mycall='MD1ABC'), **kw)), 10093))
    for kw in (dict(ptt_type='gpio', ptt_gpio=4), dict(dcd_gpio=3)):
        texts |= set(dwg.check_gen(dwg.new_gen(mycall='MD1ABC', **kw), 10093, platform='darwin'))
    texts |= set(dwg.check_gen(dwg.new_gen(mycall='MD1ABC'), 0))
    texts |= set(dwg.check_gen(None, 10093))
    return texts


def _cfg_texts() -> set:
    texts = set()
    base = dwg.new_instance_cfg(name='dw1', exe='/opt/dw/direwolf', conf='/opt/dw/dw.conf')
    bad = [dict(name='a b'), dict(profile='x'), dict(exe=''), dict(exe='direwolf'), dict(exe='/bin/sh'),
           dict(conf_mode='x'), dict(conf=''), dict(conf='dw.conf'), dict(extra_args='x'), dict(extra_args=['a\n']),
           dict(extra_args=['-c', 'x']), dict(kiss_port=-1), dict(ready_timeout='x'), dict(ready_timeout=1e9),
           dict(restart_backoff=[]), dict(restart_backoff=['x']), dict(restart_backoff=[1e9]), dict(restart_max=0),
           dict(restart_window='x'), dict(restart_window=0), dict(stop_timeout=0)]
    for kw in bad:
        errors, warnings, _info = dwg.check_instance_cfg(dict(base, **kw))
        texts |= set(errors + warnings)

    class Files:        # the file checks as the core answers them
        info = None

        @staticmethod
        def real_name(exe):
            return os.path.basename(exe)

        @staticmethod
        def exe(_exe):
            return [], []

        @classmethod
        def conf(cls, _path):
            return cls.info, ''

    for ports, disabled, keywords in (([(80, None)], False, []), ([(10094, None)], False, [('PBEACON', 3)]),
                                      ([], True, [])):
        info = dwg.DirewolfConfInfo()
        info.kiss_ports, info.kiss_disabled, info.tx_keywords = ports, disabled, keywords
        Files.info = info
        errors, warnings, _info = dwg.check_instance_cfg(dict(base, kiss_port=10093), files=Files)
        texts |= set(errors + warnings)
    return texts


def _file_texts(folder: str) -> set:
    texts = set()
    missing = os.path.join(folder, 'none')
    plain = os.path.join(folder, 'plain')
    with open(plain, 'w') as f:
        f.write('x' * 10)
    texts |= set(sum(dw._exe_files(missing), []) + sum(dw._exe_files(plain), []))
    # the POSIX mode checks (Windows has none: exe_write_risk checks nothing there), their texts on every computer
    os.chmod(plain, 0o777)
    texts |= set(sum(dw.exe_write_risk(plain, name='posix'), []))
    os.chmod(plain, 0o755)
    os.chmod(folder, 0o777)             # a folder anyone may write to, without the sticky bit
    try:
        texts |= set(sum(dw.exe_write_risk(plain, name='posix'), []))
    finally:
        os.chmod(folder, stat.S_IRWXU)
    texts |= {'exe: [Errno 13] Permission denied'}             # exe_write_risk on an OSError
    texts.add(dw.read_conf(missing)[1])
    texts.add(dw.read_conf(plain, max_bytes=2)[1])
    return {ext_ui_port._reason_only(t) for t in texts if t}


def all_texts(folder: str) -> set:
    """ every text the checks of instance, generated conf, files, ext.dw_conf and the page write """
    texts = _gen_texts() | _cfg_texts() | _file_texts(folder)
    texts |= {f'direwolf.conf {why}' for why in ('not found', 'not readable', 'a link, not a file', 'not a plain file',
                                                 'too large')}           # ext.dw_conf (_read_conf_plain)
    texts |= {InstanceRefused.TEXT, 'check: timeout'}
    form = dm.dw_form(dwg.new_instance_cfg(name='dw1', conf_mode='popt'))
    form['g_arate'] = 'x'
    texts |= set(dm.gen_preview(form, None)[1])
    return texts


class TestCheckTexts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.texts = sorted(all_texts(cls.tmp.name))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_enough_texts_triggered(self):
        """ the trigger list reaches the checks (counter-check of the loop below: not an empty set) """
        self.assertGreater(len(self.texts), 50)
        for part in ('exe: path of the direwolf program missing', 'gen.mycall: callsign', 'kiss_port: TCP port',
                     'world writable', 'folder of the program', 'direwolf.conf line 3: PBEACON', 'KISSPORT 0'):
            self.assertTrue(any(part in t for t in self.texts), part)

    def test_every_text_has_a_rule(self):
        no_rule = [t for t in self.texts if dmsg.check_msg(t)[1] == dmsg.FALLBACK and not PLAIN.search(t)]
        self.assertEqual(no_rule, [])

    def test_lines_in_every_language(self):
        """ label and reason in all 11 languages, the args fit the placeholders, no internal field name, never the
            raw English text """
        for text in self.texts:
            label, key, args = dmsg.check_msg(text)
            for k in (label, key):
                self.assertIn(k, STR_TABLE_DIREWOLF, (text, k))
            for lang in LANGS:
                line = dmsg.check_line(get_in(lang), text)
                self.assertNotRegex(line, INTERNAL, (text, lang))
                self.assertNotEqual(line, text, (text, lang))
                self.assertNotIn('{}', line, (text, lang))

    def test_translated(self):
        """ the new texts differ from English in the languages that do not share the words (counter-check: a key
            missing in _TR_DIREWOLF falls back to English) """
        keys = {k for k in STR_TABLE_DIREWOLF if k.startswith(('dw_why_', 'dw_chk_'))} | {
            'dw_kiss_port', 'dw_hint_conf_wait', 'dw_hint_conf_unchecked', 'dw_hint_files_unchecked'}
        self.assertGreater(len(keys), 40)
        for key in keys:
            texts = STR_TABLE_DIREWOLF[key]
            self.assertEqual(len(texts), 11, key)
            self.assertTrue(all(t.strip() for t in texts), key)
            holes = {t.count('{}') for t in texts}
            self.assertEqual(len(holes), 1, key)
            for lang in (0, 3, 8, 9):           # DE, FR, RU, UA
                self.assertNotEqual(texts[lang], texts[1], (key, lang))

    def test_unknown_text(self):
        """ a text no rule knows: 'invalid value' at its field, never the text itself """
        self.assertEqual(dmsg.check_msg('exe: something new'), ('dw_exe', dmsg.FALLBACK, ()))
        self.assertEqual(dmsg.check_msg('no field at all')[1], dmsg.FALLBACK)
        self.assertEqual(dmsg.check_line(get_in(0), 'exe: something new'), 'Programm: Wert ungültig')

    def test_german_examples(self):
        """ the texts of the user's screenshot """
        de = get_in(0)
        self.assertEqual(dmsg.check_line(de, 'exe: path of the direwolf program missing'), 'Programm: fehlt')
        self.assertEqual(dmsg.check_line(de, 'gen.mycall: callsign of the port missing or invalid'),
                         'Rufzeichen (vom Port): Rufzeichen des Ports fehlt oder ist ungültig')
        self.assertEqual(dmsg.check_line(de, 'restart_max: 1-20'), 'Höchstens Neustarts: erlaubt: 1–20')
        self.assertEqual(dmsg.check_line(de, 'direwolf.conf line 3: PBEACON - Dire Wolf sends beacons itself; x'),
                         'direwolf.conf: Zeile 3: PBEACON – Dire Wolf sendet dann selbst, Rahmen kommen evtl. doppelt')


class TestTrailingNewline(unittest.TestCase):
    """ KOORDINATION>DIREWOLF-69: the field pattern matches whole (fullmatch), no '$' - which let a trailing '\\n'
        through. check_msg strips the text first: its result stays the same, with and without the '\\n' """
    OLD = r'^(direwolf\.conf|[a-z_]+(?:\.[a-z_0-9]+)?)(?:\s*:\s*|\s+)(.*)$'      # the pattern of d9eba8a5f

    def test_old_and_new_pattern(self):
        line = 'exe: not found\n'
        old = re.compile(self.OLD).match(line)
        self.assertIsNotNone(old)                           # '$' matched before the '\n' (without re.S)
        self.assertEqual(old.group(2), 'not found')         # the '\n' passed unseen
        new = dmsg._FIELD_RE.fullmatch(line)
        self.assertEqual(new.groups(), ('exe', 'not found\n'))     # whole: the '\n' is in the reason, seen
        self.assertIsNone(re.compile(r'[a-z]+: [a-z ]+').fullmatch(line))   # fullmatch without re.S: refused
        for text in ('exe: not found', 'gen.ptt_gpio: GPIO number 0-999', 'gen.ptt_line: RTS or DTR',
                     'restart_max: 1-20', 'gen.modem: one of 300, 1200, 9600'):
            with self.subTest(text=text):
                self.assertNotEqual(dmsg.check_msg(text)[1], dmsg.FALLBACK)
                self.assertEqual(dmsg.check_msg(text + '\n'), dmsg.check_msg(text))


class TestSaveErrors(unittest.TestCase):
    def test_check_instance_keys(self):
        """ the errors at 'Save' (tab.error_lines: '<label>: <reason>') carry string keys, no raw text """
        inst = dwg.new_instance_cfg(name='dw1', exe='', conf='')
        errors, _w = dm.check_instance(inst)
        self.assertEqual(sorted(errors), [('dw_conf', 'dw_why_missing', ()), ('dw_exe', 'dw_why_missing', ())])
        for field, key, _args in errors:
            self.assertIn(field, dm.FIELD_LABELS)
            self.assertNotEqual(key, dmsg.RAW_KEY)


class TestHintList(unittest.TestCase):
    NEW_PORT = [('up', 'dw_hint_gen', ()), ('down', 'dw_hint_gen_nocall', ()), ('wait', 'dw_hint_ptt_vox', ()),
                ('down', 'dw_err_text', ('exe: path of the direwolf program missing',)),
                ('down', 'dw_err_text', ('gen.mycall: callsign of the port missing or invalid',)),
                ('down', 'dw_err_text', ('kiss_port: TCP port of the PoPT port (1024-49151, Dire Wolf takes no other) '
                                         'required',))]

    def test_new_port(self):
        """ errors first, the callsign once, at most HINT_ROWS lines with the count of the rest """
        hints = dm.sorted_hints(self.NEW_PORT)
        self.assertEqual([h[1] if h[1] != 'dw_err_text' else h[2][0][:4] for h in hints],
                         ['dw_hint_gen_nocall', 'exe:', 'kiss', 'dw_hint_ptt_vox', 'dw_hint_gen'])
        shown, rest = dm.fold_hints(self.NEW_PORT)
        self.assertEqual(len(shown), dm.HINT_ROWS - 1)
        self.assertEqual(shown + rest, hints)
        self.assertEqual(dm.more_text(rest), ('dw_chk_more_err', (3, 1)))
        self.assertEqual(dm.more_text(rest[1:]), ('dw_chk_more', (2,)))

    def test_one_hint_per_cause(self):
        """ counter-check: without the page's own callsign hint the core's stays; the same text only once """
        hints = [h for h in self.NEW_PORT if h[1] != 'dw_hint_gen_nocall']
        self.assertIn(self.NEW_PORT[4], dm.sorted_hints(hints))
        twice = [self.NEW_PORT[3], self.NEW_PORT[3], ('down', 'dw_err_text', ('exe: path of the direwolf program '
                                                                              'missing',))]
        self.assertEqual(dm.sorted_hints(twice), [self.NEW_PORT[3]])

    def test_few_hints_all_shown(self):
        hints = self.NEW_PORT[:2]
        self.assertEqual(dm.fold_hints(hints), (dm.sorted_hints(hints), []))
        self.assertEqual(len(dm.fold_hints(self.NEW_PORT[:dm.HINT_ROWS])[0]), dm.HINT_ROWS)

    def test_hint_text(self):
        de = get_in(0)
        self.assertEqual(dmsg.hint_text(de, 'dw_err_text', ('exe: not executable',)),
                         'Programm: Datei ist nicht ausführbar')
        self.assertEqual(dmsg.hint_text(de, 'dw_hint_kissport', (8001,)), 'KISS-Port laut direwolf.conf: 8001')


if __name__ == '__main__':
    unittest.main()
