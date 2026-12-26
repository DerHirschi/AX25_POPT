"""KOORDINATION>BBS-151 (2): the sysop PNs of the box come in the language of the station (gui_lang), from the
string table (cfg/string_tab_bbs_spn.py, one key per text). Every language has every text with the same numbered
fields; a broken translation falls back to English; English is the text the box sent before. Calls MD<n>xxx."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import glob
import os
import re
import string
import unittest
from unittest import mock

from bbs import bbs_sysop_text
from bbs.bbs_main import BBS
from bbs.bbs_sysop_text import spn
from cfg.string_tab import STR_TABLE
from cfg.string_tab_bbs_spn import SPN

LANGS = 11
DE, EN = 0, 1
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def fields(text: str) -> set:
    return {name for _lit, name, _spec, _conv in string.Formatter().parse(text) if name is not None}


def lang(index):
    return mock.patch.object(bbs_sysop_text, 'station_lang', lambda: index)


class TestTable(unittest.TestCase):
    def test_every_language_every_field(self):
        for key, row in SPN.items():
            with self.subTest(key=key):
                self.assertEqual(len(row), LANGS)
                self.assertTrue(all(isinstance(t, str) and t.strip() for t in row))
                want = fields(row[EN])
                self.assertTrue(all(f.isdigit() for f in want), 'numbered fields only')
                for i, text in enumerate(row):
                    self.assertEqual(fields(text), want, f'language {i}')
                    self.assertEqual(STR_TABLE[key], tuple(row))

    def test_subjects_short(self):
        for key, row in SPN.items():
            if key.startswith('bbs_spn_t_'):
                for text in row:
                    self.assertLessEqual(len(text.format(*['MD2BBS'] * 3)), 60, (key, text))

    def test_every_key_in_the_code_exists(self):
        used = set()
        for path in glob.glob(os.path.join(ROOT, 'bbs', '*.py')):
            with open(path, encoding='utf-8') as f:
                used |= set(re.findall(r"'(bbs_spn_[a-z0-9_]+)'", f.read()))
        self.assertTrue(used)
        self.assertEqual(used - set(SPN), set())
        self.assertEqual(set(SPN) - used, set(), 'keys nobody uses')


class TestR67Hunt(unittest.TestCase):
    """ GUI-2>KOORDINATION-186 """

    def test_every_subject_latin1(self):
        # SOLL: the forward sends the subject as Latin-1 (subject_to_bytes): no '???' in any language
        from bbs.bbs_charset import subject_to_bytes
        for key, row in SPN.items():
            if key.startswith('bbs_spn_t_'):
                for i, text in enumerate(row):
                    with self.subTest(key=key, lang=i):
                        text.encode('latin-1')
                        self.assertNotIn(b'?', subject_to_bytes(f'*** {text} ***').replace(b'? ', b'').rstrip(b'?'))

    def test_lines_wrapped_at_79(self):
        long = 'Wort ' * 40
        out = bbs_sysop_text.wrap_lines('kurz\r' + long + '\n' + 'x' * 100 + '\r\nEnde')
        self.assertTrue(all(len(line) <= 79 for line in out.split('\r')), out)
        self.assertEqual(out.split('\r')[0], 'kurz')
        self.assertEqual(out.split('\r')[-1], 'Ende')
        self.assertEqual(''.join(out.split()), ''.join(('kurz' + long + 'x' * 100 + 'Ende').split()))   # nothing lost

    def test_send_sysop_msg_wraps(self):
        b = BBS.__new__(BBS)
        b._logTag = 'T '
        b._pms_cfg = {'user': 'MD4BBS', 'sysop': 'MD5SYS'}
        b._own_bbs_address = 'MD4BBS.#HH.DEU.EU'
        got = []
        b.new_own_msg = lambda m, *a, **k: got.append(dict(m)) or 9
        b.add_local_msg_to_fwd_by_id = mock.Mock()
        b._sysop_copy = mock.Mock()
        b._port_handler = mock.Mock()
        b.send_sysop_msg('T', 'a ' * 60)
        self.assertTrue(all(len(line) <= 79 for line in got[0]['msg'].split(b'\r')))

    def test_language_out_of_range_english(self):
        for bad in (-1, 11, 99):
            with self.subTest(bad=bad):
                with mock.patch('cfg.popt_config.POPT_CFG.get_guiCFG_language', return_value=bad):
                    self.assertEqual(bbs_sysop_text.station_lang(), EN)
                    self.assertEqual(spn('bbs_spn_t_held'), 'HELD MAIL')
        with mock.patch('cfg.popt_config.POPT_CFG.get_guiCFG_language', return_value=10):
            self.assertEqual(bbs_sysop_text.station_lang(), 10)


class TestSpn(unittest.TestCase):
    def test_station_language(self):
        with lang(DE):
            self.assertEqual(spn('bbs_spn_t_held'), 'MAIL ZURÜCKGEHALTEN')
            self.assertIn('Zurückgehalten von MD2BBS', spn('bbs_spn_held', 'B1', 'F1', 'MD2BBS'))
        with lang(EN):
            self.assertEqual(spn('bbs_spn_held', 'B1', 'F1', 'MD2BBS'), 'MSG: B1\rFWD-ID: F1\rHeld by MD2BBS')

    def test_broken_translation_falls_back_to_english(self):
        broken = dict(STR_TABLE)
        row = list(SPN['bbs_spn_held'])
        row[DE] = 'MSG {0} {5}'
        broken['bbs_spn_held'] = tuple(row)
        with lang(DE), mock.patch('fnc.str_fnc.STR_TABLE', broken), self.assertLogs(level='WARNING'):
            self.assertEqual(spn('bbs_spn_held', 'B1', 'F1', 'MD2BBS'), 'MSG: B1\rFWD-ID: F1\rHeld by MD2BBS')

    def test_language_error_is_english(self):
        with mock.patch('cfg.popt_config.POPT_CFG.get_guiCFG_language', side_effect=RuntimeError('x')):
            self.assertEqual(bbs_sysop_text.station_lang(), EN)


class TestPnInTheBox(unittest.TestCase):
    """ the real sending code: subject and text in the station language """

    def box(self):
        b = BBS.__new__(BBS)
        b.send_sysop_msg = mock.Mock()
        b._logTag = 'BBS> '
        return b

    def test_not_queued_german(self):
        b = self.box()
        with lang(DE):
            b._fwd_q_insert_failed(7, 'A1BID', 'P', ['MD2BBS'])
        (topic, text), _kw = b.send_sysop_msg.call_args
        self.assertEqual(topic, 'FORWARD-FEHLER')
        self.assertIn('Mail nicht für den Forward eingereiht', text)
        self.assertIn('An BBS : MD2BBS', text)

    def test_not_queued_english_as_before(self):
        b = self.box()
        with lang(EN):
            b._fwd_q_insert_failed(7, 'A1BID', 'P', ['MD2BBS'])
        (topic, text), _kw = b.send_sysop_msg.call_args
        self.assertEqual(topic, 'FWD ERROR')
        self.assertEqual(text, "*** Mail not queued for forward ***\rMsg    : 7\rTyp    : P\rBID    : A1BID\r"
                               "To BBS : MD2BBS\r")

    def test_refused_partner_every_language(self):
        for i in range(LANGS):
            with self.subTest(lang=i):
                b = self.box()
                with lang(i):
                    self.assertTrue(b.note_refused_fwd('MD2BBS', {}, 'way L4 not allowed'))
                kw = b.send_sysop_msg.call_args.kwargs
                self.assertEqual(kw['topic'], SPN['bbs_spn_t_fwd_refused'][i].format('MD2BBS'))
                self.assertIn(STR_TABLE['bbs_fwd_in_l4'][i], kw['msg'])    # the label as the GUI shows it


if __name__ == '__main__':
    unittest.main()
