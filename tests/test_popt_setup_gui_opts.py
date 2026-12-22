"""
PLAN-HEADLESS>CORE-7 (R42): 'PoPT.py --setup --call MD1ABC ...' with a display and without --nogui opened the GUI
setup wizard and passed over --call/--name/--locator/--qth/--lang without a word. Now the start stops with a
clear message before anything is set up; with --nogui or a console tool everything works as before.
"""
import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

import cli  # noqa: F401  (import order)
import PoPT


class TestSetupOptsLost(unittest.TestCase):
    def _args(self, *argv):
        return PoPT.parse_args(list(argv), nogui_default=False)

    def test_gui_start_with_setup_values(self):
        args = self._args('--setup', '--call', 'MD1ABC', '--lang', 'DE')
        self.assertEqual(PoPT.setup_opts_lost(args, gui=True, tool=False), ['--setup', '--call', '--lang'])

    def test_nogui_uses_them(self):
        args = self._args('--nogui', '--setup', '--call', 'MD1ABC')
        self.assertEqual(PoPT.setup_opts_lost(args, gui=False, tool=False), [])

    def test_console_tool_uses_them(self):
        args = self._args('--setup', '--call', 'MD1ABC', '--add-port', 'AXIP,10093')
        self.assertTrue(PoPT.has_console_tool(args))
        self.assertEqual(PoPT.setup_opts_lost(args, gui=True, tool=True), [])

    def test_plain_gui_start(self):
        self.assertEqual(PoPT.setup_opts_lost(self._args(), gui=True, tool=False), [])

    def test_help_names_the_condition(self):
        out = io.StringIO()
        with redirect_stdout(out), self.assertRaises(SystemExit):
            PoPT.parse_args(['--help'])
        self.assertIn('first setup without GUI (with --nogui or a console tool)', out.getvalue())


class TestMainStops(unittest.TestCase):
    def test_stops_before_anything_is_set_up(self):
        out = io.StringIO()
        with mock.patch.object(PoPT, 'GUI', True), \
                mock.patch.object(PoPT, 'init_dir_struct', side_effect=AssertionError('set up')), \
                mock.patch.object(PoPT, '_log_start'), \
                redirect_stderr(out), self.assertLogs(PoPT.logger, 'ERROR') as cm:
            rc = PoPT.main(['--setup', '--call', 'MD1ABC', '--name', 'Max'], nogui=False)
        self.assertEqual(rc, 2)
        self.assertIn('--setup --call --name only work for the setup without GUI: add --nogui', out.getvalue())
        self.assertIn('Nothing started', cm.output[0])

    def test_without_display_runs_console_setup(self):
        """ no Tk/display: gui is False, the values go to the console setup as before """
        with mock.patch.object(PoPT, 'GUI', False), \
                mock.patch.object(PoPT, 'init_dir_struct', side_effect=RuntimeError('reached setup')), \
                mock.patch.object(PoPT, '_log_start'):
            with self.assertRaisesRegex(RuntimeError, 'reached setup'):
                PoPT.main(['--setup', '--call', 'MD1ABC'], nogui=False)


if __name__ == '__main__':
    unittest.main()
