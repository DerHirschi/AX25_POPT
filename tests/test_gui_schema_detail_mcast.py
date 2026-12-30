import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 49 D2: detail schema 'MCast server' (MULTICAST>GUI-4): server, channels, members with calls only. Never a
host, an address or a port - not in the picture, not in the detail text. Tested against the real server on the
stub of DEV-Multicast (tests/mcast_fake.py, McastEnv), calls MD<n>xxx, addresses RFC 5737."""
import os
import time
import unittest
from types import SimpleNamespace as NS

from fnc.str_fnc import get_strTab
from gui.schema import detail_mcast as dm
from gui.schema.detail_view import ACTIVE, OFF
from tests.mcast_fake import McastEnv, make_frame, mcast_cfg
from tests.display_ok import display_ok

IP_1, IP_2, IP_3 = '192.0.2.11', '192.0.2.12', '198.51.100.13'
MEMBERS = {'MD1AAA': (IP_1, 10093), 'MD2BBB': (IP_2, 10094), 'MD3CCC': (IP_3, 10095)}


def all_text(view) -> str:
    parts = [view.title, view.summary, view.empty]
    for node in view.nodes.values():
        parts += node.lines
    parts += list(view.details.values()) + [e.label for e in view.edges]
    return '\n'.join(str(p) for p in parts)


class TestRealServer(McastEnv):
    def setUp(self):
        cfg = mcast_cfg(MEMBERS, channels={0: ['MD1AAA', 'MD2BBB'], 2: ['MD3CCC']})
        self.make_server(cfg)
        self.rx(make_frame('MD1AAA', IP_1, 10093))

    def test_picture_from_the_real_server(self):
        data = dm.read(self.srv)
        view = dm.build(data)
        self.assertEqual(view.empty, '')
        self.assertIn('ch:0', view.nodes)
        self.assertIn('ch:2', view.nodes)
        self.assertIn('m:0:MD1AAA', view.nodes)
        self.assertIn('m:2:MD3CCC', view.nodes)
        self.assertEqual(view.nodes['m:0:MD1AAA'].state, ACTIVE)      # just heard
        for row in data['members']:                                   # state as the server says
            node = view.nodes[f"m:{row['ch_id']}:{row['call']}"]
            self.assertEqual(node.state, ACTIVE if row['active'] else OFF, row['call'])
        parents = {e.b: e.a for e in view.edges}
        self.assertEqual(parents['m:0:MD1AAA'], 'ch:0')                # one line down the column
        self.assertTrue(parents['m:0:MD2BBB'].startswith(('ch:0', 'm:0:')))
        self.assertEqual(parents['ch:2'], 'server')

    def test_never_host_address_or_port(self):
        data = dm.read(self.srv)
        self.assertTrue(all('host' not in row for row in data['members']))   # dropped right when read
        text = all_text(dm.build(data)) + repr(data)
        for secret in (IP_1, IP_2, IP_3, '10093', '10094', '10095', '192.0.2', '198.51', 'host-'):
            self.assertNotIn(secret, text)


class TestModel(unittest.TestCase):
    def test_off_no_data_and_last_state(self):
        self.assertEqual(dm.read(None), {'off': True})
        self.assertEqual(dm.build({'off': True}).empty, 'sy_d_mc_off')
        self.assertEqual(dm.build({'snap': {'active': False}}).empty, 'sy_d_mc_off')
        self.assertEqual(dm.build(None).empty, 'sy_no_data')

    def test_old_view_strings_unknown_channel_and_many(self):
        members = [{'call': f'MD{i % 9 + 1}X{i:02d}', 'ch_id': 0, 'idle_s': 5, 'active': 'ja', 'fixed': 'nein',
                    'host': 'host-1a2b3c'} for i in range(15)]
        members.append({'call': 'MD9ZZZ', 'ch_id': 7, 'active': 'nein', 'fixed': 'ja'})
        data = {'snap': {'active': True, 'members': 16}, 'channels': [{'ch_id': 0, 'name': 'Allgemein',
                                                                        'private': 'ja', 'members': 15}],
                'members': dm.member_rows(members)}
        view = dm.build(data)
        self.assertEqual(sum(1 for k in view.nodes if k.startswith('m:0:')), dm.MAX_MEMBERS)
        self.assertIn('+3', view.nodes['ch:0'].lines)
        self.assertIn('🔒', view.nodes['ch:0'].lines[0])
        self.assertIn('ch:7', view.nodes)                                  # member of a channel not listed
        self.assertTrue(view.nodes['m:7:MD9ZZZ'].lines[0].endswith('■'))
        self.assertNotIn('host-', all_text(view))

    def test_channel_order_and_stale_mark(self):
        data = {'snap': {'active': True}, 'channels': [{'ch_id': c} for c in (10, 2, 'x', 0)], 'members': []}
        view = dm.build(data)
        xs = {nid: node.x for nid, node in view.nodes.items() if nid.startswith('ch:')}
        self.assertEqual(sorted(xs, key=xs.get), ['ch:0', 'ch:2', 'ch:10', 'ch:x'])
        self.assertNotIn('sy_d_stale', view.summary)
        self.assertIn('sy_d_stale', dm.build(dict(data, stale='19:41:07')).summary)

    def test_texts(self):
        for key in ('sy_d_stale', 'sy_d_mc_title', 'sy_d_mc_off', 'sy_d_mc_summary', 'sy_d_mc_channel', 'sy_d_mc_private',
                    'sy_d_mc_fixed', 'sy_d_mc_idle', 'sy_yes', 'sy_no'):
            texts = [get_strTab(key, lang) for lang in (0, 1, 2)]
            self.assertTrue(all(t and t != key for t in texts), key)
        self.assertEqual(get_strTab('sy_d_mc_summary', 2).count('{}'), 4)

    def test_menu_has_mcast(self):
        from gui.schema.frame import SystemSchemaFrame
        frame = NS(_gui_root=NS(toplevel_manager=NS(open_schema_detail=lambda b: None)), _compact=False,
                   _on_open=lambda b: None)
        self.assertEqual([k for k, _c in SystemSchemaFrame.menu_items(frame, 'mcast')], ['sy_d_open'])


def facade(core, asked):
    """ core_query_then over the real schema.* handler with a fake core (GUI-2-68): answers at once """
    import importlib
    from core.ui_port.queries import QUERIES
    importlib.import_module('core.ui_port.schema_port')     # registers schema.* (no 'import core...': core is the arg)

    def then(owner, name, done, **args):
        asked.append(name)
        try:
            result = QUERIES[name].fnc(core, **args)
        except Exception as ex:     # noqa: BLE001 - the job's ok=False
            done(False, str(ex), None)
        else:
            done(True, '', result)
        return -1
    return then


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestWindow(unittest.TestCase):
    def test_failed_read_keeps_the_last_picture(self):
        import tkinter as tk
        from unittest import mock
        from gui.schema.detail_win import McastDetailWin
        root = tk.Tk()
        root.withdraw()
        server = mock.Mock()
        server.mcast_snapshot.return_value = {'active': True, 'members': 1}
        server.mcast_channel_rows.return_value = [{'ch_id': 0, 'name': 'CH0', 'members': 1}]
        server.mcast_member_rows.return_value = [{'call': 'MD1AAA', 'ch_id': 0, 'active': True,
                                                  'host': 'host-1a2b3c'}]
        manager = NS(schema_detail_mcast=None)
        root_win = NS(main_win=root, toplevel_manager=manager, style=None)
        core = NS(get_mcast_server=lambda: server)
        asked = []
        try:
            with mock.patch('gui.schema.detail_win.core_query_then', facade(core, asked)):
                win = McastDetailWin(root_win)
                for _ in range(2):
                    win._next = 0.0
                    win.tasker()
                # under load the window is not mapped after one update(): redraw() skips a canvas < 50 px
                # (flaky in the full suite, CORE>GUI-10). Wait for the real size, then draw.
                for _ in range(250):
                    win.update()
                    if win.frame.canvas.winfo_width() >= 50 and win.frame.canvas.winfo_height() >= 50:
                        break
                    time.sleep(0.02)
                win.frame.redraw()
                self.assertTrue(win.frame.canvas.find_withtag('n:m:0:MD1AAA'))
                server.mcast_member_rows.side_effect = RuntimeError('lock')
                win._next = 0.0
                win.tasker()
                win.update()
                self.assertTrue(win.frame.canvas.find_withtag('n:m:0:MD1AAA'))      # last picture stays
                self.assertIn('(', win.frame._summary.cget('text'))                  # ... marked with its time
            self.assertEqual(set(asked), {'schema.mcast'})
            win.destroy_win()
            self.assertIsNone(manager.schema_detail_mcast)
        finally:
            root.destroy()


if __name__ == '__main__':
    unittest.main()
