"""
KOORDINATION>GUI-2-136 (R81): in the Dutch GUI the TNC2 emulator tab "TNC" showed the radio port "INTERN: new, no
radio" and its hint in English - the 61 T8 base texts of cfg/string_tab_tnc2emu.py had no translation, all nine
languages after DE/EN fell back to English. Now every t2e_ text differs from the English in every language where
the German differs, except the few that are the same word there (technical terms, an allow list that only shrinks).
Counter-check: the check finds a text that falls back (red on the table before).
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest

from cfg import string_tab_tnc2emu as t2e

LANG_NAMES = ('DE', 'EN', 'NL', 'FR', 'CZ', 'PL', 'PT', 'IT', 'RU', 'UA', 'ES')

# the same word as the English in these languages (technical terms) - only shrinks
SAME_AS_EN = {
    't2e_tcp_port': {'CZ'},
    't2e_agw_port': None,           # None: may be the same in every language
    't2e_agw_flow': None,
    't2e_grp_dama_slave': {'CZ', 'PL', 'IT'},
    't2e_grp_dama_master': {'CZ', 'PL', 'IT'},
    't2e_dama_slave_mode': {'CZ', 'PL', 'IT'},
    't2e_full_duplex': {'IT'},
    't2e_cmd_at_D': {'IT'},         # DIREWOLF-80: as t2e_full_duplex, the usual Italian term
}


def english_fallbacks(table) -> list:
    """ [(key, language)] a text that is the English one although the German differs (not translated) """
    out = []
    for key, row in table.items():
        if row[0] == row[1]:
            continue                    # the same in DE and EN: a term, nothing to translate
        for i in range(2, len(LANG_NAMES)):
            if row[i] == row[1]:
                allowed = SAME_AS_EN.get(key, set())
                if allowed is None or LANG_NAMES[i] in allowed:
                    continue
                out.append((key, LANG_NAMES[i]))
    return out


class TestTnc2EmuTranslated(unittest.TestCase):
    def test_every_language_translated(self):
        self.assertEqual(english_fallbacks(t2e.STR_TABLE_TNC2EMU), [])

    def test_the_reported_texts_in_dutch(self):
        from fnc.str_fnc import get_strTab
        nl = LANG_NAMES.index('NL')
        for key in ('t2e_radio_intern', 't2e_hint_intern'):
            self.assertNotEqual(get_strTab(key, nl), get_strTab(key, 1), key)
        self.assertEqual(get_strTab('t2e_radio_intern', nl), 'nieuw, zonder radio')

    def test_placeholders_kept(self):
        for key, row in t2e.STR_TABLE_TNC2EMU.items():
            for i, text in enumerate(row):
                self.assertEqual(text.count('{}'), row[1].count('{}'), (key, LANG_NAMES[i]))

    def test_counter_check_finds_a_fallback(self):
        table = dict(t2e.STR_TABLE_TNC2EMU)
        de, en = table['t2e_radio_intern'][:2]
        table['t2e_radio_intern'] = (de, en) + (en,) * 9
        self.assertIn(('t2e_radio_intern', 'NL'), english_fallbacks(table))

    def test_allow_list_only_what_is_needed(self):
        """ the allow list shrinks: an entry whose languages are translated now goes out """
        table = t2e.STR_TABLE_TNC2EMU
        for key, langs in SAME_AS_EN.items():
            row = table[key]
            same = {LANG_NAMES[i] for i in range(2, len(LANG_NAMES)) if row[i] == row[1]}
            self.assertTrue(same, key)
            if langs is not None:
                self.assertEqual(same, langs, key)


if __name__ == '__main__':
    unittest.main()
