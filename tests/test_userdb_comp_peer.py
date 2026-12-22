"""
UserDB field comp_peer for COMP (DEV-FileTransfer, FILETRANSFER>USERDB-1): '' = global (default, also for old
entries), 'on' / 'off'; local only, never synced or public; the PRP tab of the editor offers global/on/off.
"""
import unittest

import UserDB.UserDBmain as udbm
from cfg.string_tab import STR_TABLE


class CompPeerFieldTest(unittest.TestCase):

    def test_default_is_global_also_for_old_entries(self):
        self.assertEqual(udbm.Client.comp_peer, '')
        old = udbm.Client.__new__(udbm.Client)          # an entry stored before the field: class default
        old.__dict__.clear()
        self.assertEqual(getattr(old, 'comp_peer', None), '')

    def test_local_only_and_not_public(self):
        self.assertIn('comp_peer', udbm.LOCAL_ONLY_FIELDS)

    def test_text_in_all_languages(self):
        row = STR_TABLE['userdb_comp_peer']
        self.assertEqual(len(row), 11)
        self.assertTrue(all(isinstance(t, str) and t for t in row))


class CompPeerTabTest(unittest.TestCase):
    """ The PRP tab of the editor: global/on/off <-> '' / 'on' / 'off' """

    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('no display')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def _tab(self, ent):
        from gui.UserDB.guiUserDB_prp import GUI_PRP_Options

        class Owner:
            current_ent = ent
        return GUI_PRP_Options(self.root, Owner())

    def test_round_trip(self):
        ent = udbm.Client()
        ent.call_str = 'MD1ABC'
        tab = self._tab(ent)
        self.assertEqual(tab._comp_peer_var.get(), tab._prp_global_lbl)
        for label, want in ((tab._prp_on_lbl, 'on'), (tab._prp_off_lbl, 'off'), (tab._prp_global_lbl, '')):
            tab._comp_peer_var.set(label)
            tab.save()
            self.assertEqual(ent.comp_peer, want)
        ent.comp_peer = 'off'
        self.assertEqual(self._tab(ent)._comp_peer_var.get(), tab._prp_off_lbl)
        ent.comp_peer = 'nonsense'
        self.assertEqual(self._tab(ent)._comp_peer_var.get(), tab._prp_global_lbl)


if __name__ == '__main__':
    unittest.main()
