"""R68 (KOORDINATION, user wish): the section STATION of the monthly report names the location - locator and QTH of
the general settings (POPT_CFG gui_cfg_locator / gui_cfg_qth), labels from the string table of the report language.
A value not set (empty, None, 'None', not readable) leaves its line out - never 'None'. The QTH goes through the
7-bit filter of the report (umlauts transliterated). The machine block is unchanged (no location in it).
Counter check: on the old status_report.py test_both_lines_de, test_both_lines_en and test_umlaut_ascii fail.
Made up: MD1ABC, locator JO99XX, QTH Musterhausen."""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest
from unittest.mock import patch

from cfg.popt_config import POPT_CFG
from core.notify import status_report as sr

CALL = 'MD1ABC'
PERIOD = (2026, 11)


def data(**station):
    return {'period': PERIOD, 'note': '', 'station': dict({'call': CALL, 'bbs': '', 'version': '2.127.0'}, **station)}


def station_lines(text: str) -> list:
    lines = text.split('\n')
    i = lines.index('STATION')
    out = []
    for line in lines[i + 2:]:
        if not line.strip():
            break
        out.append(line.strip())
    return out


class TestLocation(unittest.TestCase):
    def collect(self, loc, qth):
        with patch.object(POPT_CFG, 'get_guiCFG_locator', return_value=loc), \
                patch.object(POPT_CFG, 'get_guiCFG_qth', return_value=qth), \
                patch('core.notify.station_call', return_value=CALL):
            return sr.collect_station(None)

    def test_both_lines_de(self):
        st = self.collect('JO99XX', 'Musterhausen')
        self.assertEqual((st['locator'], st['qth']), ('JO99XX', 'Musterhausen'))
        _subj, text = sr.render(data(**st), 'DE', block=False)
        lines = station_lines(text)
        self.assertIn('Locator     JO99XX', lines)
        self.assertIn('Standort    Musterhausen', lines)

    def test_both_lines_en(self):
        _subj, text = sr.render(data(**self.collect('JO99XX', 'Musterhausen')), 'EN', block=False)
        lines = station_lines(text)
        self.assertIn('Locator     JO99XX', lines)
        self.assertIn('QTH         Musterhausen', lines)

    def test_missing_left_out(self):
        for loc, qth in (('', ''), (None, None), ('None', ' '), ('JO99XX', '')):
            with self.subTest(loc=loc, qth=qth):
                st = self.collect(loc, qth)
                _subj, text = sr.render(data(**st), 'DE', block=False)
                self.assertNotIn('None', text)
                lines = station_lines(text)
                self.assertFalse(any(line.startswith('Standort') for line in lines))
                self.assertEqual(any(line.startswith('Locator') for line in lines), loc == 'JO99XX')

    def test_unreadable_left_out(self):
        with patch.object(POPT_CFG, 'get_guiCFG_locator', side_effect=KeyError('gui_main_parm')), \
                patch.object(POPT_CFG, 'get_guiCFG_qth', return_value='Musterhausen'), \
                patch('core.notify.station_call', return_value=CALL):
            st = sr.collect_station(None)
        self.assertEqual((st['locator'], st['qth']), ('', 'Musterhausen'))

    def test_umlaut_ascii(self):
        _subj, text = sr.render(data(**self.collect('JO99XX', 'Groß Mühlheim')), 'DE', block=False)
        self.assertIn('Standort    Gross Muehlheim', station_lines(text))
        text.encode('ascii')

    def test_block_unchanged(self):
        from core.notify.status_block import build_block
        st = self.collect('JO99XX', 'Musterhausen')
        block = build_block(data(**st), now=0)
        self.assertNotIn('JO99XX', block)
        self.assertNotIn('Musterhausen', block)

    def test_every_language_has_labels(self):
        for lang, tab in sr._TXT.items():
            with self.subTest(lang=lang):
                self.assertTrue(tab['locator'] and tab['qth'])


if __name__ == '__main__':
    unittest.main()
