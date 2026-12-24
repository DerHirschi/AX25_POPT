"""System schema over the S2 facade (Fern-S2 order 8 o, gui/schema/sources.FacadeSource): the window reads query
schema.state; the plain answer (tuples as lists, port ids int) gives the same picture as the core's collect();
the security lines only from a snapshot the security window holds; refused: None, logged once. Tk-free."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from core.ui_port import schema_port
from fake_ui_client import FakeUiClient
from gui.schema import model as m
from gui.schema import sources as src
from test_gui_schema_sources import ROWS, SYNC, Core


def _collect(sec_snap=None):
    with mock.patch('cli.cli_user_collect.collect', return_value=ROWS):
        return src.SchemaSources(Core(), clock=lambda: 900.0, start=SYNC).collect(sec_snap)


def _core_state():
    """ what schema.state hands out: the core's collect() (no security lines) as plain data """
    with mock.patch('cli.cli_user_collect.collect', return_value=ROWS):
        return schema_port._plain(src._CoreSources(Core(), clock=lambda: 900.0, start=SYNC).collect())


def _picture(inputs) -> tuple:
    view = m.build_view(inputs)
    return (sorted((k, n.state) for k, n in view.nodes.items()), len(view.conns), view.header)


class TestFacadeSource(unittest.TestCase):

    def setUp(self):
        self.state = _core_state()
        self.ui = FakeUiClient(queries={'schema.state': lambda: dict(self.state)})
        self.source = src.FacadeSource(self.ui, cfg=None)

    def test_same_picture_as_the_core_collect(self):
        inp = self.source()
        self.assertIsNone(inp['security'])                                  # DEV-Security's area comes later
        direct = _collect()
        direct['security'] = direct['security_state'] = None
        self.assertEqual(_picture(inp), _picture(direct))
        self.assertEqual(self.ui.asked, [('schema.state', {})])

    def test_security_lines_from_the_window_snapshot(self):
        inp = self.source(sec_snap={})
        self.assertTrue(inp['security'])
        self.assertTrue(all(set(x) == set(src.SEC_FIELDS) and x['level'] == 'empty' for x in inp['security']))
        self.assertEqual(inp['security'], _collect(sec_snap={})['security'])

    def test_refused_none_logged_once(self):
        del self.ui.queries['schema.state']
        with mock.patch.object(src, '_log_warning') as warn:
            self.assertIsNone(self.source())
            self.assertIsNone(self.source())
        self.assertEqual(warn.call_count, 1)

    def test_window_source(self):
        self.assertIsInstance(src.facade_source(NS(get_ui_client=lambda: self.ui)), src.FacadeSource)
        self.assertIsNone(src.facade_source(NS(get_ui_client=lambda: None)))
        self.assertIsNone(src.facade_source(NS(get_PH_mainGUI=lambda: Core())))       # no core path any more

    def test_windows_read_no_core(self):
        import gui.schema.frame as frame
        import gui.schema.window as window
        for mod in (frame, window):
            with open(mod.__file__, encoding='utf-8') as file:
                source = file.read()
            self.assertNotIn('SchemaSources(', source, mod.__name__)
            self.assertNotIn('get_PH_mainGUI()', source, mod.__name__)


if __name__ == '__main__':
    unittest.main()
