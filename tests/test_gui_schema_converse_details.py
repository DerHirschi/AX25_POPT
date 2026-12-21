import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 47: CONVERSE box of the system schema - local users, users at the partners, channels, one line per
host partner (DEV-Converse snapshot() / link_rows()), not 'off' while local users talk; double-click opens the
converse window."""
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from fnc.str_fnc import get_strTab
from gui.schema import model as m
from gui.schema import sources as src

TS = 1000.0
SNAP = {'users': [{'call': 'MD1TES'}, {'call': 'MD2XYZ'}],
        'remote_users': [{'name': 'a', 'via': 'md2xyz'}, {'name': 'b', 'via': 'md2xyz'}, {'name': 'c', 'via': 'x'}],
        'channels': [{'number': 0}, {'number': 7}]}
ROWS = [{'name': 'md2xyz', 'call': 'MD2XYZ-3', 'state': 'up', 'locked': False, 'reason': ''},
        {'name': 'test02', 'call': 'TEST02-1', 'state': 'idle', 'locked': True, 'reason': 'Refused. Try later.'},
        {'name': 'test03', 'call': 'TEST03-1', 'state': 'off', 'locked': False, 'reason': ''},
        {'name': 'test04', 'call': 'TEST04-1', 'state': 'held', 'locked': False, 'reason': ''}]


def conv(state, **kw):
    out = {'state': state, 'up': 1, 'active': 2, 'links': 4, 'locked': 0, 'reason': '', 'since': None,
           'enabled': state != 'off', 'hostname': 'test01', 'ssid': 0, 'participants': 2}
    out.update(kw)
    return out


def box(c):
    return m.build_view({'ts': TS, 'converse': c}).nodes['converse']


class TestDetails(unittest.TestCase):
    def test_from_snapshot_and_rows(self):
        got = src.converse_details(SNAP, ROWS)
        self.assertEqual((got['users'], got['remote'], got['channels']), (2, 3, 2))
        self.assertEqual([(p['name'], p['state'], p['remote']) for p in got['partners']],
                         [('md2xyz', 'up', 2), ('test02', 'idle', 0), ('test03', 'off', 0), ('test04', 'held', 0)])

    def test_broken_sources_leave_keys_out(self):
        self.assertEqual(src.converse_details(None, None), {})
        self.assertEqual(src.converse_details(mock.Mock(), mock.Mock()), {})
        self.assertEqual(src.converse_details({'users': 'x'}, [None, 'y']), {'partners': []})

    def test_source_adds_them(self):
        lc = mock.Mock()
        lc.host_status.return_value = conv('up')
        lc.get_participant_count.return_value = 2
        lc.snapshot.return_value = SNAP
        lc.link_rows.return_value = ROWS
        core = mock.Mock()
        core.get_loConverse.return_value = lc
        got = src.SchemaSources(core, start=lambda target: None)._converse()
        self.assertEqual((got['state'], got['users'], len(got['partners'])), ('up', 2, 4))


class TestBox(unittest.TestCase):
    def test_host_off_but_users_talk(self):
        node = box(conv('off', **src.converse_details(SNAP, [])))
        self.assertEqual(node.lines, ['Host sy_off', 'sy_users 2 · sy_conv_remote 3', 'sy_channels 2'])
        self.assertEqual(node.state, m.ACTIVE)          # not 'off' (user picture)
        node = box(conv('off', **src.converse_details({'users': [], 'remote_users': [], 'channels': []}, [])))
        self.assertEqual(node.state, m.OFF)

    def test_partner_lines(self):
        node = box(conv('error', **src.converse_details(SNAP, ROWS)))
        self.assertEqual(node.lines, ['⚠ Links 1/2', 'sy_users 2 · sy_conv_remote 3', 'sy_channels 2',
                                      '● md2xyz 2', '✕ test02', '○ test03', '+1'])
        self.assertEqual(node.state, m.WARN)
        self.assertIn('✕ test02 TEST02-1: sy_conv_st_idle, sy_locked – Refused.', node.notes)
        self.assertIn('■ test04 TEST04-1: sy_conv_st_held', node.notes)
        self.assertIn('sy_conv_hint', node.notes)

    def test_without_details_as_before(self):
        self.assertEqual((box(conv('off')).state, box(conv('off')).lines), (m.OFF, ['sy_off']))
        self.assertEqual(box(conv('up')).lines, ['Links 1/2', 'sy_users 2'])

    def test_texts(self):
        for key in ('sy_conv_remote', 'sy_conv_hint') + tuple(f'sy_conv_st_{s}' for s in m.CONV_MARK):
            texts = [get_strTab(key, lang) for lang in (0, 1, 2)]
            self.assertTrue(all(t and t != key for t in texts), key)


class TestDoubleClick(unittest.TestCase):
    def test_converse_opens_its_window(self):
        from gui.schema.frame import SystemSchemaFrame
        calls = []
        manager = NS(open_converse_win=lambda: calls.append('conv'), open_RoutingTab_win=lambda *a, **k: None)
        SystemSchemaFrame._on_open(NS(_gui_root=NS(toplevel_manager=manager), _compact=False), 'converse')
        SystemSchemaFrame._on_open(NS(_gui_root=NS(toplevel_manager=manager), _compact=True), 'converse')
        self.assertEqual(calls, ['conv'])


if __name__ == '__main__':
    unittest.main()
