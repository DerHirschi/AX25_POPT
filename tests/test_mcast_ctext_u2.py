"""U2 (DEV-Koordination 21.12., found by the CLI connection matrix of DEV-Plan-Headless): a MCast station uses the
same C-text rule as NODE and BOX. MCastCLI.init reloaded the C-text after cliMain had dropped it, so a converse
host link got it. The rule itself is cliMain._ctext_suppressed (DEV-CLI); here only that MCast keeps to it."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from types import SimpleNamespace

from cli.cli_frontends.cliMCAST import MCastCLI


def _init(suppressed: bool, text='CTEXT-MCAST\n'):
    obj = MCastCLI.__new__(MCastCLI)
    asked = []
    obj.load_station_text = lambda kind: text if kind == 'ctx' else ''
    obj._ctext_suppressed = lambda: asked.append(True) or suppressed
    obj._register = lambda *_a: None
    obj._StateManager = SimpleNamespace(set_state_tab=lambda _tab: None)
    obj.init()
    return obj, asked


class TestMCastCtextRule(unittest.TestCase):
    def test_suppressed_link_gets_no_ctext(self):
        obj, asked = _init(True)
        self.assertEqual(obj._c_text, '')
        self.assertTrue(asked)

    def test_human_gets_ctext(self):
        obj, _asked = _init(False)
        self.assertEqual(obj._c_text, 'CTEXT-MCAST\r')

    def test_no_text_no_check(self):
        obj, asked = _init(True, text='')
        self.assertEqual(obj._c_text, '')
        self.assertFalse(asked)


if __name__ == '__main__':
    unittest.main()
