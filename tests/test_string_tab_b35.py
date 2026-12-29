"""B35 (gap audit group B, user 29.12.: before the release): the texts of statistics, APRS, monitor/schema and
routing in all 11 languages. cfg/string_tab_tr_b35.TR_B35 holds FR..ES of the texts whose files had only DE/EN(/NL);
fill_fallbacks puts them in only where all eight languages still showed English. Guards: every key exists, the
placeholders, line breaks and edge spaces are those of the English text, a translation of an area file is never
overwritten, and no text of these areas shows English in the eight languages any more (a new one needs its
translation here or in its file)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import importlib
import re
import unittest

from cfg.string_tab import STR_TABLE
from cfg.string_tab_tr_b35 import TR_B35, fill_fallbacks

PH = re.compile(r'\{[^{}]*\}|%[-+ 0#]*\d*(?:\.\d+)?[sdifr%]')
AREAS = ('string_tab_stat', 'string_tab_aprs', 'string_tab_mon', 'string_tab_routing')
# English is right in every language: symbols, numbers, short capital tokens (units, protocol names)
SAME_EVERYWHERE = re.compile(r'[\W\d_]*|[A-Z0-9 /._-]{1,6}')


def area_keys():
    keys = set()
    for name in AREAS:
        mod = importlib.import_module(f'cfg.{name}')
        for value in vars(mod).values():
            if isinstance(value, dict) and value and all(isinstance(k, str) for k in value):
                keys |= set(value)
    return keys


class TestTable(unittest.TestCase):
    def test_every_key_known_and_eight_texts(self):
        self.assertEqual(sorted(k for k in TR_B35 if k not in STR_TABLE), [])
        self.assertEqual(sorted(k for k, v in TR_B35.items() if len(v) != 8 or not all(v)), [])

    def test_placeholders_breaks_and_spaces_as_english(self):
        bad = []
        for key, tr in TR_B35.items():
            en = STR_TABLE[key][1]
            for i, text in enumerate(tr):
                if sorted(PH.findall(text)) != sorted(PH.findall(en)):
                    bad.append(f'{key}[{i + 3}] placeholders')
                if text.count('\n') != en.count('\n'):
                    bad.append(f'{key}[{i + 3}] line breaks')
                if en[:1] == ' ' and text[:1] != ' ' or en[-1:] == ' ' and text[-1:] != ' ':
                    bad.append(f'{key}[{i + 3}] edge space')
        self.assertEqual(bad, [])

    def test_in_the_table(self):
        for key, tr in TR_B35.items():
            ent = STR_TABLE[key]
            if tuple(ent[3:11]) != tuple(tr):
                # a translation of the area file won: then it is no English fallback
                self.assertFalse(all(x == ent[1] for x in ent[3:11]), key)

    def test_no_english_fallback_left_in_the_areas(self):
        left = []
        for key in sorted(area_keys()):
            ent = STR_TABLE.get(key)
            if not ent or len(ent) < 11 or not isinstance(ent[1], str) or not ent[1]:
                continue
            # a key whose TR_B35 texts are English on purpose was checked (PacLen, IGate, '1 h' ...)
            checked = all(x == ent[1] for x in TR_B35.get(key, ('',)))
            if all(x == ent[1] for x in ent[3:11]) and not SAME_EVERYWHERE.fullmatch(ent[1]) and not checked:
                left.append(key)
        self.assertEqual(left, [], 'texts that still show English in FR..ES')


class TestFill(unittest.TestCase):
    def test_only_fallbacks_filled(self):
        key = next(iter(TR_B35))
        own = ('de', 'en', 'nl', 'fr', 'cs', 'pl', 'pt', 'it', 'ru', 'uk', 'es')
        table = {key: own}
        self.assertEqual(fill_fallbacks(table), 0)
        self.assertEqual(table[key], own)
        table = {key: ('de', 'en', 'nl') + ('en',) * 8}
        self.assertEqual(fill_fallbacks(table), 1)
        self.assertEqual(table[key][3:], TR_B35[key])
        self.assertEqual(table[key][:3], ('de', 'en', 'nl'))


if __name__ == '__main__':
    unittest.main()
