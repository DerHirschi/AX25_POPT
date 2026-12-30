import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
ANSI flag A and the send filter (R82, user decision 2026-12-30; spec doc/protokolle/cli_station_ident_login.md 2.1
and 2.5, CORE>TESTWACHE-19). Tests from the spec, written before the code (red until DEV-Core's
feat/core-r82-ansi-flag is in):
- read: A counts only in {...} and only from PoPT, PoPTNode, PoPT-Conv (COMP_OFFER_SW_IDS); never from PoPTMCast,
  never in a BBS SID (FBB's own feature flag 'A' in [FBB-7.0.10-AB1FHMRX$] is not ANSI); the other flags of a line
  with A are read as before; captured forms of TNN, BPQ, FBB, WinSTOP and PoPT before R82 still parse unchanged;
- filter (strip_ansi of fnc/ansi_strip.py, Tk-free): CSI, OSC (BEL or ESC \\), two-byte ESC <char> and a single
  ESC are removed; BEL, CR, LF, TAB and all other text stay.
Calls made up (MD<n>xxx).
"""
import importlib
import unittest

from cli import cliStationIdent as SI
from cfg.constant import COMP_OFFER_SW_IDS

READ_ATTR = 'shows_ansi'        # DefaultID: True if the peer's {...} has A from a PoPT name (name: DEV-Core)


def shows_ansi(sid):
    """ the A of a read identification; a reader without the attribute (before the code) is red, not green """
    if not hasattr(sid, READ_ATTR):
        raise AssertionError(f'{type(sid).__name__} has no {READ_ATTR} (flag A not read yet)')
    return getattr(sid, READ_ATTR)


def strip_mod():
    try:
        return importlib.import_module('fnc.ansi_strip')
    except ImportError as ex:
        raise AssertionError(f'fnc/ansi_strip.py missing (spec 2.5): {ex}')


ESC = '\x1b'


class TestReadFlagA(unittest.TestCase):
    def test_a_from_the_popt_names(self):
        self.assertEqual(set(COMP_OFFER_SW_IDS) >= {'PoPT', 'PoPTNode', 'PoPT-Conv'}, True)
        for line in ('{PoPT-2.127.83-4DCLA}', '{PoPTNode-2.127.83-4A}', '{PoPT-Conv-2.127.83-4A?}'):
            sid = SI.get_station_id_obj(line)
            self.assertIsNotNone(sid, line)
            self.assertIs(shows_ansi(sid), True, line)

    def test_spec_example_other_flags_unchanged(self):
        """ 9. Examples: {PoPT-2.127.83-4DCLA} - UTF-8, DIDADIT, COMP offer, link request, shows ANSI """
        sid = SI.get_station_id_obj('{PoPT-2.127.83-4DCLA}')
        self.assertEqual((sid.software, sid.version, sid.txt_encoding), ('PoPT', '2.127.83', 'UTF-8'))
        self.assertTrue(sid.didadit)
        self.assertTrue(sid.comp_offer)
        self.assertTrue(sid.knows_me)
        self.assertFalse(sid.e)

    def test_a_before_the_question_mark(self):
        sid = SI.get_station_id_obj('{PoPT-2.127.83-0DA?}')
        self.assertEqual(sid.txt_encoding, SI.STATION_ID_ENCODING[0])
        self.assertTrue(sid.didadit)
        self.assertFalse(sid.knows_me)
        self.assertIs(shows_ansi(sid), True)

    def test_without_a_no_ansi(self):
        for line in ('{PoPT-2.127.92-4DCL?}', '{PoPT-2.123.64-4}', '{PoPTNode-2.127-4C}', '{PoPT-Conv-2.127-4C}'):
            self.assertIs(shows_ansi(SI.get_station_id_obj(line)), False, line)

    def test_a_never_from_mcast_or_foreign_names(self):
        for line in ('{PoPTMCast-2.127.83-4A}', '{WinSTOP-2.0-4A}', '{WinSTOPNode-1.05-0A?}', '{TNN-1.79-4A}'):
            sid = SI.get_station_id_obj(line)
            if sid is None:
                continue                                    # not an identification at all: no ANSI either
            self.assertIs(shows_ansi(sid), False, line)

    def test_fbb_a_flag_in_a_bbs_sid_is_not_ansi(self):
        """ the BBS SID never carries A (8.); FBB's 'A' (ACK) there must not count """
        for line in ('[FBB-7.0.10-AB1FHMRX$]', '[WB-3.02-AB1D1FHMR$]', '[OpenBCM-1.08-AB1D1FHMRW$]',
                     '[XB-1.0-ABD1FHM$]', '[PoPTBOX-2.127.58-BFMH$]'):
            sid = SI.get_station_id_obj(line)
            self.assertIsNotNone(sid, line)
            self.assertFalse(getattr(sid, READ_ATTR, False), line)


class TestCapturedFormsUnchanged(unittest.TestCase):
    """ 2.1: flags are a set - a reader that knows A reads every older or foreign line exactly as before """
    FORMS = {
        '{PoPT-2.123.64-4}': ('PoPT', 'UTF-8', False, False, True),
        '{PoPT-2.127.92-4DCL?}': ('PoPT', 'UTF-8', True, True, False),
        '{PoPT-2.127-4DC?}': ('PoPT', 'UTF-8', True, True, False),
        '{PoPTNode-2.127-4C}': ('PoPTNode', 'UTF-8', False, True, True),
        '{WinSTOP-1.05-0?}': ('WinSTOP', SI.STATION_ID_ENCODING[0], False, False, False),
        '{WinSTOP-2.0-4C}': ('WinSTOP', 'UTF-8', False, False, True),
    }

    def test_identifications(self):
        for line, (sw, enc, dida, comp, knows) in self.FORMS.items():
            sid = SI.get_station_id_obj(line)
            self.assertIsNotNone(sid, line)
            self.assertEqual((sid.software, sid.txt_encoding, bool(sid.didadit), sid.comp_offer, sid.knows_me),
                             (sw, enc, dida, comp, knows), line)
            self.assertFalse(sid.e, line)

    def test_bbs_sids_still_parse(self):
        for line in ('[FBB-7.0.10-AB1FHMRX$]', '[FBB-7.0.15-AB1FHM$]', '[OpenBCM-1.08-AB1D1FHMRW$]',
                     '[PoPTBOX-2.127.58-BFMH$]', '[XR-505c-HM$]', '[TOP-2.1-H$]', '[WinSTOPBox-1.05-]'):
            sid = SI.get_station_id_obj(line)
            self.assertIsNotNone(sid, line)
            self.assertFalse(sid.e, line)

    def test_tnn_and_bpq_prompts_are_no_identification(self):
        """ TNN and BPQ send no {...}: their prompts and texts never give an identification object """
        for line in ('MD2:MD2XYZ> 12 4 33 7 20', 'MD2:MD2XYZ} 12 4 33 7 20', 'MD2XYZ> [4711081512]',
                     'TNN:MD2XYZ> ', '(TNN) 1.79mh', 'BPQ32 6.0.23', ''):
            self.assertIsNone(SI.get_station_id_obj(line), line)


class TestStrip(unittest.TestCase):
    """ 2.5 removed / kept, on whole texts (the split case is the filter object's, see TestSendFilter) """
    def strip(self, text):
        return strip_mod().strip_ansi(text)

    def test_csi_colours_and_cursor(self):
        self.assertEqual(self.strip(f'{ESC}[1;31mrot{ESC}[0m normal'), 'rot normal')
        self.assertEqual(self.strip(f'a{ESC}[2Jb{ESC}[10;5Hc{ESC}[?25l'), 'abc')
        self.assertEqual(self.strip(f'{ESC}[38;5;196mx{ESC}[48;2;1;2;3my'), 'xy')

    def test_osc_with_bel_or_st(self):
        self.assertEqual(self.strip(f'v{ESC}]0;Titel\x07n'), 'vn')
        self.assertEqual(self.strip(f'v{ESC}]8;;http://x{ESC}\\link{ESC}]8;;{ESC}\\n'), 'vlinkn')

    def test_two_byte_escapes_and_single_esc(self):
        self.assertEqual(self.strip(f'a{ESC}7b{ESC}8c{ESC}Md'), 'abcd')
        self.assertEqual(self.strip(f'Ende{ESC}'), 'Ende')
        self.assertEqual(self.strip(f'{ESC}'), '')

    def test_controls_and_text_kept(self):
        text = 'Zeile 1\rZeile 2\nTab\there\x07 Glocke äöü ▲ #'
        self.assertEqual(self.strip(text), text)
        self.assertEqual(self.strip(f'\x07{ESC}[0m\r\n\t'), '\x07\r\n\t')

    def test_no_sequence_no_change(self):
        for text in ('', 'plain', '[0m without ESC', '{PoPT-2.127.83-4DCLA}'):
            self.assertEqual(self.strip(text), text)

    def test_tk_free(self):
        """ the module is used in the core send path: no tkinter import """
        import sys
        mod = strip_mod()
        src = open(mod.__file__, encoding='utf-8').read()
        self.assertNotIn('tkinter', src)
        self.assertIn('fnc.ansi_strip', sys.modules)


if __name__ == '__main__':
    unittest.main()
