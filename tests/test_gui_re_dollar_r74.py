"""RE-DOLLAR rest (R74, Testwache guard tests/test_tw_re_match_dollar_guard): a validation whose pattern ends with
'$' lets a trailing '\\n' through re.match. cfg/db_cfg (maintenance time), cfg/printer_cfg (hex sequence, lpr
queue name) and games/lobby (invite call) end with '\\Z' now; the guard's baseline lost these four pairs.
The lpr queue is the one a user could reach with a '\\n' (no strip before the check). Calls MD<n>xxx."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from cfg import db_cfg, printer_cfg
from games import lobby


class TestNoTrailingNewline(unittest.TestCase):
    def test_patterns_refuse_a_trailing_newline(self):
        # (the hex sequence allows white space at its end anyway - '\Z' there only for the guard)
        for pat, good in ((db_cfg._TIME_RE, '03:30'), (printer_cfg.LPR_QUEUE_RE, 'Epson_LX-300.1'),
                          (lobby._CALL, 'MD2ABC-7')):
            with self.subTest(pattern=pat.pattern):
                self.assertTrue(pat.match(good))
                self.assertIsNone(pat.match(good + '\n'))
        self.assertTrue(printer_cfg._HEX_RE.match('1B 40\n'))

    def test_lpr_queue_with_newline_is_the_default_printer(self):
        cfg = printer_cfg.normalize_printer_cfg({'lpr_queue': 'Epson\n'})
        self.assertEqual(cfg['lpr_queue'], '', 'not taken (before: Epson\\n went to lpr -P)')
        self.assertEqual(printer_cfg.normalize_printer_cfg({'lpr_queue': 'Epson'})['lpr_queue'], 'Epson')

    def test_time_and_call_rules_unchanged(self):
        self.assertTrue(db_cfg.valid_maint_time(' 23:59 '))
        self.assertFalse(db_cfg.valid_maint_time('24:00'))
        self.assertEqual(printer_cfg.parse_sequence('1B 40'), b'\x1b@')


if __name__ == '__main__':
    unittest.main()
