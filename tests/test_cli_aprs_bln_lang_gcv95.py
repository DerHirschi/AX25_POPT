import cli  # noqa: F401
"""
GCV-95 (Blackbox R83 E10.38, KOORDINATION>CORE-300): ABLN / ABTX answered in English at a DE station ('no
bulletins', 'sending bulletins is switched off here', 'text refused', 'limit reached' ...), the rest of the CLI in
German; handbook: the texts come in the language of the station. Now every answer is in the string table
(cfg/string_tab_aprs.py, 11 languages). GCV-97 (E10.31) as a note: ABLN MY needs a proven call - a Telnet guest
login (unproven) gets the hint; an account of the right level guest with its own password is proven.
"""
import re
import unittest

from cfg.string_tab import STR_TABLE
from cli.cli_commands import cli_cmd_aprsBln as mod
from cli_fake import make_cli
from test_cli_aprs_bln import FakeService, board_line, run
from ax25aprs.aprs_bln_tx import BlnError
from types import SimpleNamespace

DE, EN, RU = 0, 1, 8
KEYS = sorted(set(mod._REASONS.values()) | {
    'abln_r_refused', 'abln_r_text', 'abln_no_bulletins', 'abln_no_own', 'abln_not_running', 'abln_not_available',
    'abtx_stopped', 'abtx_deleted', 'abtx_started', 'abtx_changed', 'abtx_first_frame', 'abtx_left',
    'abtx_line_stopped'})
ENGLISH = re.compile(r'\b(no|bulletins?|refused|reached|switched|first frame|every|until|started|stopped|left|'
                     r'deleted|your call|not proven)\b')


def make(lang, unproven=False, board=(), service=None):
    c, _ = make_cli('NODE', call='MD2ABC-7', lang=lang)
    aprs = SimpleNamespace(aprs_sms=SimpleNamespace(aprs_msg_pool={'bulletin': list(board)}),
                           bln=service or FakeService())
    c._port_handler.get_aprs_ais.return_value = aprs
    c._aprs_bln_cmds._popt_handler = c._port_handler
    c.call_unproven = lambda: unproven
    return c, aprs


class _Refuse(FakeService):
    def __init__(self, reason):
        super().__init__()
        self.reason = reason

    def user_start(self, *args):
        raise BlnError(self.reason)


class Table(unittest.TestCase):
    def test_every_key_in_eleven_languages_same_fields(self):
        for key in KEYS:
            with self.subTest(key=key):
                row = STR_TABLE[key]
                self.assertEqual(len(row), 11)
                self.assertTrue(all(row), row)
                fields = [sorted(re.findall(r'\{[^}]*\}', t)) for t in row]
                self.assertTrue(all(f == fields[EN] for f in fields), row)
                self.assertTrue(all(len(t) <= 72 for t in row), row)


class GermanStation(unittest.TestCase):
    def test_reasons_in_german(self):
        for reason, want in (('off', 'ausgeschaltet'), ('limit day', 'Grenze erreicht: 4 neue Zeilen am Tag'),
                             ('text: too long', 'Text abgelehnt: too long'), ('unproven', 'nicht geprüft'),
                             ('something new', 'abgelehnt')):
            with self.subTest(reason=reason):
                c, _a = make(DE, service=_Refuse(reason))
                out = run(c, 'cmd_abtx', '1', 'Test')
                self.assertIn(want, out)
                self.assertIsNone(ENGLISH.search(out.replace('too long', '')), out)

    def test_board_answers_in_german(self):
        c, _a = make(DE)
        self.assertIn('keine Bulletins', run(c, 'cmd_abln'))
        self.assertIn('keine eigenen Bulletins', run(c, 'cmd_abln', 'MY'))
        c, _a = make(DE, unproven=True)
        self.assertIn('nicht geprüft', run(c, 'cmd_abln', 'MY'))

    def test_start_and_stop_in_german(self):
        c, _a = make(DE)
        out = run(c, 'cmd_abtx', '1', 'Test')
        self.assertIn('BLN1 gestartet, von MD2ABC auf Port 1,', out)
        self.assertIn('erster Frame um', out)
        self.assertIn('alle 30 min bis', out)
        self.assertIn('BLN1 gestoppt', run(c, 'cmd_abtx', 'STOP', '1'))
        self.assertTrue(all(len(r) <= 79 for r in out.split('\r')))

    def test_russian_station(self):
        c, _a = make(RU)
        self.assertIn('нет бюллетеней', run(c, 'cmd_abln'))

    def test_english_station_unchanged(self):
        """ counter-check: EN as before (the texts of test_cli_aprs_bln) """
        c, _a = make(EN)
        self.assertIn('no bulletins', run(c, 'cmd_abln'))
        self.assertIn('BLN1 started, from MD2ABC on port 1,', run(c, 'cmd_abtx', '1', 'Test'))
        self.assertEqual(mod._reason('off'), 'sending bulletins is switched off here')


class AblnMyGcv97(unittest.TestCase):
    """ GCV-97: the code follows the handbook ('ABLN MY braucht ein geprüftes Rufzeichen') """
    BOARD = [board_line('MD2ABC-1', 'BLN3', 'Yagi wanted', 60)]

    def test_unproven_guest_login_gets_the_hint(self):
        c, _a = make(DE, unproven=True, board=self.BOARD)
        out = run(c, 'cmd_abln', 'MY')
        self.assertIn('nicht geprüft (erst anmelden)', out)
        self.assertNotIn('keine eigenen', out)

    def test_proven_account_gets_its_lines_or_none(self):
        c, _a = make(DE, unproven=False, board=self.BOARD)
        self.assertIn('keine eigenen Bulletins', run(c, 'cmd_abln', 'MY'))


if __name__ == '__main__':
    unittest.main()
