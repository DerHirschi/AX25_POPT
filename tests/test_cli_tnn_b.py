import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
TNN B points decided by the coordination: CON = CONNECT (C7), 'B' = BYE (C12 revised: TNN capture 22.12.),
'Invalid command. Try HELP.' for an unknown command in the node CLI (C10).
"""
import unittest
from unittest import mock

from cli_fake import make_cli, resolve


class TestTnnB(unittest.TestCase):
    def test_con_is_connect(self):
        c, _ = make_cli('NODE')
        self.assertEqual(resolve(c, 'CON'), 'CONNECT')
        self.assertEqual(resolve(c, 'CONV'), 'CONV')
        self.assertEqual(resolve(c, 'CONVE'), 'CONVERS')

    def test_b_is_bye_in_the_node(self):
        """ TNN logs out on 'B' (TEST03 capture 22.12.); BWSTAT and BELL keep their longer forms """
        c, _ = make_cli('NODE')
        self.assertEqual(resolve(c, 'B'), 'BYE')
        self.assertEqual(resolve(c, 'BY'), 'BYE')
        self.assertEqual(resolve(c, 'BW'), 'BWSTAT')
        self.assertEqual(resolve(c, 'BE'), 'BEACON')
        self.assertEqual(resolve(c, 'BYE'), 'BYE')
        self.assertEqual(resolve(c, 'Q'), 'QUIT')

    def test_b_is_bye_in_the_box(self):
        """ BBS>CLI-24: FBB/BCM habit 'B' = BYE in the BOX (and MCAST) """
        for typ in ('BOX', 'MCAST'):
            c, _ = make_cli(typ)
            self.assertEqual(resolve(c, 'B'), 'BYE', typ)

    def test_parameter_is_parms(self):
        """ H2: PARA/PARAMETER like TNN reach PARMS; PA and PAR stay PARMS, P stays PORT """
        c, _ = make_cli('NODE')
        for word in ('PARA', 'PARAM', 'PARAMETER', 'PA', 'PAR', 'PARMS'):
            self.assertIn(resolve(c, word), ('PARMS', 'PARAMETER'), word)
        meta = make_cli('NODE')[0].cmd_meta
        self.assertEqual(meta['PARAMETER'].handler, meta['PARMS'].handler)
        self.assertTrue(meta['PARAMETER'].hidden)
        self.assertEqual(resolve(c, 'P'), 'PORT')
        c.get_allowed_cmds = lambda: [x for x in c._command_set if x not in ('PARMS', 'PARAMETER')]
        self.assertNotIn(resolve(c, 'PARA'), ('PARMS', 'PARAMETER'))        # counter-check: no PARMS, no PARAMETER

    def test_unknown_text_like_tnn_in_the_node(self):
        with mock.patch('cli.cli_main.cliMain.DefaultCLI.load_fm_file', return_value=''):
            c, _ = make_cli('NODE')
            self.assertEqual(c._unknown_cmd_text(), '\r # Invalid command. Try HELP.\r')
            box, _ = make_cli('BOX')
            self.assertIn('does not know this command', box._unknown_cmd_text())

    def test_station_utx_still_wins(self):
        with mock.patch('cli.cli_main.cliMain.DefaultCLI.load_fm_file', return_value='Kenn ich nicht.'):
            c, _ = make_cli('NODE')
            self.assertIn('Kenn ich nicht.', c._unknown_cmd_text())


if __name__ == '__main__':
    unittest.main()
