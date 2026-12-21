"""
Prompt template of a station (cli/cli_prompt.py, U1 decision 2): rendering, limits and the real
NodeCLI on a fake connection. Invented calls only.
"""
import unittest
from datetime import datetime, timezone

from cli import cli_prompt as P
from cli_fake import make_cli

NOON = datetime(2026, 12, 22, 12, 5, 9)


class TestRender(unittest.TestCase):
    def test_default_is_the_old_prompt(self):
        old = f"\rMD1NODE ({NOON.strftime('%H:%M:%S')})>"
        self.assertEqual(P.render_prompt('', 'MD1NODE', 'MD2ABC', NOON), old)
        self.assertEqual(P.render_prompt(P.PROMPT_POPT, 'MD1NODE', 'MD2ABC', NOON), old)

    def test_tnn_and_variables(self):
        self.assertEqual(P.render_prompt(P.PROMPT_TNN, 'MD1NODE', 'MD2ABC', NOON), '\rMD2ABC de MD1NODE (12:05)>')
        out = P.render_prompt('$date $time $hhmm $utc $x>', 'A', 'B', datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc))
        self.assertEqual(out, '\r2026-01-02 03:04:05 03:04 03:04 $x>')

    def test_values_are_not_read_again(self):
        self.assertEqual(P.render_prompt('$destCall>', 'MD1NODE', '$ownCall', NOON), '\r$ownCall>')

    def test_limits(self):
        self.assertEqual(P.normalize_prompt('x' * 61), '')
        self.assertEqual(P.normalize_prompt('a\rb'), '')
        self.assertEqual(P.normalize_prompt(None), '')
        self.assertEqual(P.normalize_prompt('  $ownCall>  '), '$ownCall>')
        self.assertTrue(P.valid_prompt(''))
        self.assertFalse(P.valid_prompt('a\x07'))
        self.assertTrue(P.render_prompt('x' * 61, 'MD1NODE', 'B', NOON).startswith('\rMD1NODE ('))


class TestNodeCli(unittest.TestCase):
    def test_station_template_used(self):
        c, sent = make_cli('NODE')
        self.assertRegex(c.get_ts_prompt(), r'^\rMD1NODE \(\d\d:\d\d:\d\d\)>$')
        c._prompt_tpl = P.PROMPT_TNN                    # read from the station config at start
        self.assertRegex(c.get_ts_prompt(), r'^\rMD1USR de MD1NODE \(\d\d:\d\d\)>$')

    def test_read_from_station_config(self):
        c, _ = make_cli('NODE')
        self.assertEqual(c._prompt_tpl, '')             # fake station config without the key
        conn = c._connection
        conn.get_stat_cfg = {'stat_parm_Call': 'MD1NODE', P.PROMPT_KEY: P.PROMPT_TNN}
        self.assertEqual(type(c)(conn)._prompt_tpl, P.PROMPT_TNN)
        conn.get_stat_cfg = {'stat_parm_Call': 'MD1NODE', P.PROMPT_KEY: 'bad\rprompt'}
        self.assertEqual(type(c)(conn)._prompt_tpl, '')

if __name__ == '__main__':
    unittest.main()
