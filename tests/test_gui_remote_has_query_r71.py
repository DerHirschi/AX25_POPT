"""
R71 (KOORDINATION): has_query in the remote GUI. The process of the remote GUI runs no core: the area modules
(core/ui_port/areas.py) that register queries such as net.graph, bbs.msg_list or prp.chan are loaded by the core
only, so the GUI's own query table had the base queries alone and every menu entry enabled by has_query stayed
grey (im Lagebild zeigen, message center port, PRP control ...). Now the login answer carries the queries this
login may ask (core/ui_port/queries.names_for: role, local_only, the net_admin table), the NetClient keeps them
(query_names), and gui/guiMain/ui_access.has_query asks the main client's list; without a list (a local client,
an older core) its own table as before.
Real NetClient against the real gui listener over loopback (tests/test_gui_net_client_r71.Base). Port 0, calls
MD<n>xxx, addresses RFC 5737.
"""
import unittest

import test_gui_net_client_r71 as _net
from core.ui_port import queries
from gui.guiMain import ui_access

OPEN = 'zzgui.remote_area'          # open to the network (local_only=False), as an area module registers it
LOCAL_ONLY = 'zzgui.local_area'     # local only (the default)
ADMIN_ONLY = 'zzgui.admin_area'     # open to the network, role admin


def _register():
    for name, kw in ((OPEN, dict(local_only=False)), (LOCAL_ONLY, {}),
                     (ADMIN_ONLY, dict(role='admin', local_only=False))):
        if name not in queries.QUERIES:
            queries.query(name, **kw)(lambda core: 1)


def _unregister():
    for name in (OPEN, LOCAL_ONLY, ADMIN_ONLY):
        queries.QUERIES.pop(name, None)


class TestNamesFor(unittest.TestCase):

    def setUp(self):
        _register()
        self.addCleanup(_unregister)

    def test_role_and_local_only(self):
        operator = queries.names_for('net', 'operator')
        self.assertIn(OPEN, operator)
        self.assertNotIn(LOCAL_ONLY, operator)
        self.assertNotIn(ADMIN_ONLY, operator)
        self.assertEqual(operator, sorted(operator))
        self.assertIn(OPEN, queries.names_for('net', 'viewer'))                 # role viewer is the default
        self.assertIn(ADMIN_ONLY, queries.names_for('net', 'admin'))
        local = queries.names_for('local', 'operator')
        self.assertIn(LOCAL_ONLY, local)
        self.assertEqual(set(queries.names_for('local', 'admin')) - set(queries.QUERIES), set())


class TestRemoteGui(_net.Base):

    def setUp(self):
        super().setUp()
        _register()
        self.addCleanup(_unregister)
        self.addCleanup(ui_access.note_main_client, None)

    def test_login_brings_the_list(self):
        c, _events, (_ok, _err, info, _n) = self.logged_in()
        self.assertEqual(info['role'], 'operator')
        self.assertEqual(c.query_names, frozenset(queries.names_for('net', 'operator')))
        self.assertIn(OPEN, c.query_names)
        self.assertNotIn(LOCAL_ONLY, c.query_names)
        self.assertNotIn(ADMIN_ONLY, c.query_names)

    def test_has_query_asks_the_main_client(self):
        c, _events, _got = self.logged_in()
        _unregister()                       # the GUI process: no area module, its table lacks the names
        self.assertFalse(ui_access.has_query(OPEN))             # counter-check: own table, as before the fix
        ui_access.note_main_client(c)
        self.assertTrue(ui_access.has_query(OPEN))
        self.assertFalse(ui_access.has_query(LOCAL_ONLY))       # the core would refuse it for this login
        self.assertTrue(ui_access.has_query('channel'))         # a base query open to the network
        ui_access.note_main_client(None)
        self.assertFalse(ui_access.has_query(OPEN))

    def test_admin_login_sees_more(self):
        c, _events, _got = self.logged_in(call=_net.ADMIN)
        self.assertIn(ADMIN_ONLY, c.query_names)

    def test_no_list_from_an_older_core(self):
        """ a login answer without 'queries': None, has_query keeps the own table """
        c, _events, _got = self.logged_in()
        c.query_names = None
        ui_access.note_main_client(c)
        self.assertTrue(ui_access.has_query(OPEN))              # still registered in this process
        _unregister()
        self.assertFalse(ui_access.has_query(OPEN))


class TestMainWindowNotes(unittest.TestCase):

    def test_guimain_notes_its_client_and_forgets_it(self):
        """ the main window hands its client to has_query when it makes it, and takes it back on quit """
        import os
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, 'gui', 'guiMain', 'guiMain.py'), encoding='utf-8') as fh:
            src = fh.read()
        made = src.index('self.ui_client, self.cfg_mirror = self._make_ui_client()')
        self.assertLess(made, src.index('note_main_client(self.ui_client)'))
        close = src.index('def close_ui_client(self):')
        self.assertIn('note_main_client(None)', src[close:close + 400])


class TestLocalClient(unittest.TestCase):

    def test_stub_with_catch_all_attributes(self):
        """ a client whose every attribute is a function (test stubs with __getattr__): the own table """
        class Stub:
            def __getattr__(self, name):
                return lambda *a, **k: None
        self.addCleanup(ui_access.note_main_client, None)
        ui_access.note_main_client(Stub())
        self.assertTrue(ui_access.has_query('channel'))

    def test_local_client_keeps_the_table(self):
        """ a client without query_names (the LocalClient): the table of this process, filled by its core """
        _register()
        self.addCleanup(_unregister)
        self.addCleanup(ui_access.note_main_client, None)
        ui_access.note_main_client(object())
        self.assertTrue(ui_access.has_query(LOCAL_ONLY))
        self.assertFalse(ui_access.has_query('zzgui.never_registered'))


if __name__ == '__main__':
    unittest.main()
