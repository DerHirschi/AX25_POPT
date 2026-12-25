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
        self.assertEqual(self.ui.asked, [('schema.state', {}), ('bbs.mailsrv_state', {}),
                                        ('aprs.srv_status', {})])   # R63: MAIL box, APRS server

    def test_security_lines_from_the_window_snapshot(self):
        inp = self.source(sec_snap={})
        self.assertTrue(inp['security'])
        self.assertTrue(all(set(x) == set(src.SEC_FIELDS) and x['level'] == 'empty' for x in inp['security']))
        self.assertEqual(inp['security'], _collect(sec_snap={})['security'])

    SNAPS = (
        {'status': {'running': True, 'enabled': True, 'calls': 0, 'events_1h': 3, 'bans': 1, 'notices_open': 2,
                    'per_service': {'lines': {('axip', 3): {'events_1h': 3, 'alerts_1h': 0, 'last': 100.0}},
                                    'bans': {'axip': 1}}},
         'services': [{'service': 'axip', 'port_id': 3, 'proto': 'udp', 'local': ('192.0.2.5', 10093)}],
         'bans': [{'key': '198.51.100.7', 'start': 50.0, 'service': 'axip'}],
         'alerts': [{'t': 880.0}, {'t': 10.0}], 'events': []},
        {'status': {'running': True, 'enabled': False, 'incoming_mode': 'deny'}},
        {'status': {'running': True, 'enabled': True, 'incoming_mode': 'deny', 'load_problems': ['bans']}},
        {'status': {'running': False}},
        {},
    )

    def test_security_from_the_facade_rows(self):
        """ GUI-2-67: security_lines/security_system of schema.state give the same lines and state sentence as
            the window's own snapshot (no snapshot needed); they win over sec_snap """
        from core.security import lines as core_lines
        for snap in self.SNAPS:
            with self.subTest(snap=snap):
                self.state = dict(_core_state(), security_lines=core_lines.line_rows(snap, {}, 900.0),
                                  security_system=core_lines.system_facts(snap, 900.0))
                with mock.patch('time.time', return_value=900.0):
                    inp = self.source(sec_snap={'status': {'running': False}})
                    own = src.security_lines(snap, None)
                self.assertTrue(inp['security'])
                self.assertEqual(inp['security'], own[0])
                self.assertEqual(inp['security_state'], own[1])

    def test_facade_rows_missing_falls_back(self):
        self.state = dict(_core_state(), security_lines=None, security_system=None)
        self.assertIsNone(self.source()['security'])
        self.assertEqual(self.source(sec_snap={})['security'], _collect(sec_snap={})['security'])
        lines, state = src.facade_security([{'service': 'axip', 'port_id': 3, 'level': 'full'}, 'junk'], None)
        self.assertEqual(len(lines), 1)
        self.assertIsNone(state)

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
