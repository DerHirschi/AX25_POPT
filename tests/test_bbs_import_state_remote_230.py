"""KOORDINATION>BBS-230 (P176 LOCAL_ONLY per role): bbs.import_state for a remote admin - the last import, never
the absolute folder of the PoPT computer (folder '***', the fixed relative folder in 'shown', remote True); the local
GUI as before. No longer in net_admin.REMOTE_SYSTEM: it opens no file and starts no program. Invented values."""
import os
import threading
import unittest
from types import SimpleNamespace

from test_ui_port_s2_facade import fake_core

from cfg.constant import CFG_bbs_import_path, CFG_bbs_import_file
from core.ui_port import QUERIES, LocalClient, net_admin
from core.ui_port.client import NetSession
from core.ui_port.plain import thaw

import bbs.bbs_ui_port_settings  # noqa: F401  (registers the names)

LAST = {'time': 1798761600, 'stored': 3, 'failed': 1, 'skipped': 0, 'bad': False, 'not_queued': 0}


class TestImportStateRemote(unittest.TestCase):
    def setUp(self):
        self.core = fake_core()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()
        box = SimpleNamespace(import_state=lambda: dict(folder=os.path.abspath(CFG_bbs_import_path),
                                                        file=CFG_bbs_import_file, last=dict(LAST)))
        self.core.get_bbs = lambda: box

    def test_not_remote_system_admin_only(self):
        self.assertNotIn('bbs.import_state', net_admin.REMOTE_SYSTEM)
        q = QUERIES['bbs.import_state']
        self.assertEqual((q.role, q.local_only), ('admin', True))

    def test_local_folder_as_before(self):
        got = thaw(LocalClient(self.core).query('bbs.import_state'))
        self.assertEqual(got['folder'], os.path.abspath(CFG_bbs_import_path))
        self.assertNotIn('remote', got)
        self.assertEqual(got['last'], LAST)

    def test_remote_admin_last_import_no_folder(self):
        got = thaw(NetSession(self.core, 'admin').query('bbs.import_state'))
        self.assertEqual((got['folder'], got['shown'], got['remote']), ('***', CFG_bbs_import_path, True))
        self.assertEqual(got['last'], LAST)
        self.assertEqual(got['file'], CFG_bbs_import_file)
        self.assertNotIn(os.path.abspath(CFG_bbs_import_path), str(got))

    def test_below_admin_refused(self):
        for role in ('viewer', 'operator'):
            with self.assertRaises(Exception, msg=role):
                NetSession(self.core, role).query('bbs.import_state')

    def test_unknown_client_no_folder(self):
        from bbs.bbs_ui_port_settings import _import_state
        self.assertEqual(_import_state(self.core, 'no-such-client')['folder'], '***')
        self.assertEqual(_import_state(self.core)['folder'], '***')


if __name__ == '__main__':
    unittest.main()
