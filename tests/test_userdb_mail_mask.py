import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
""" KOORDINATION>USERDB-70: user DB window, rights tab, access page - section "Mail access (POP3)"
(doc/protokolle/bbs_pop3.md 6.9, 9): switch on/off (with "Save"), password twice without echo, remove; the
state only "set / not set" with the date. Only through the facade (admin). Fits in every language.
Calls invented (MD<n>xxx), temp data dir, the security audit mocked. """
import unittest
from types import SimpleNamespace
from unittest import mock

import UserDB.UserDBmain  # noqa: F401
import UserDB.userdb_ui_port  # noqa: F401  registers the userdb.* area
from cfg_tmpdir import TmpDataDirMixin

PW = 'Mail-Maske-42'


class _Base(TmpDataDirMixin, unittest.TestCase):
    ROLE = 'admin'

    def setUp(self):
        super().setUp()
        from test_gui_ap9b_windows import _tk_root
        from gui.UserDB import guiUserDB_mail as mod
        self.mod = mod
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        from UserDB.UserDBmain import UserDB
        self.db = UserDB()
        self.db.get_entry('MD1ABC', add_new=True)
        self.db.get_entry('MD1ABC-7', add_new=True, with_ssid=True)
        for p in (mock.patch('core.security.get_security'), mock.patch.object(self.db, 'save_data'),
                  mock.patch('UserDB.rights_manager.save_soon')):
            p.start()
            self.addCleanup(p.stop)
        self.monitor = []
        root_win = SimpleNamespace(sysMsg_to_monitor=self.monitor.append)
        from userdb_facade_bench import facade_for
        access = facade_for(self.db)
        access._owner.ui_client.role = self.ROLE
        self.owner = access._owner
        self.frame = mod.MailAccessFrame(self.root, SimpleNamespace(user_db=access, _root_win=root_win))

    def settle(self, until=lambda: False):
        """ the answer of a slow command (userdb.mail_pw_set) comes from the worker: the collector hands it over """
        import time
        end = time.monotonic() + 5
        while time.monotonic() < end:
            self.owner.ui_collector.drain()
            self.root.update()
            if until():
                return
            time.sleep(0.01)

    def entry(self, call='MD1ABC'):
        return self.db.get_entry(call, add_new=False)


class TestMailFrame(_Base):
    def test_nothing_selected_is_disabled(self):
        self.frame.load(None)
        for widget in (self.frame._access_box, self.frame._set_btn, self.frame._clear_btn):
            self.assertEqual(str(widget.cget('state')), 'disabled')
        self.assertEqual(self.frame._state_label.cget('text'), '')

    def test_switch_on_save_and_off_again(self):
        self.frame.load(self.entry('MD1ABC-7'))
        self.assertIn('MD1ABC', self.frame.cget('text'))                # applies to the base call
        self.assertFalse(self.frame._access_var.get())
        self.assertIn(self.frame._get('mail_state_unset'), self.frame._state_label.cget('text'))
        self.frame._access_var.set(True)
        self.frame._show_state()
        self.assertIn(self.frame._get('mail_state_no_pw'), self.frame._state_label.cget('text'))
        self.assertFalse(self.entry().mail_access)                       # only with "Save"
        self.frame.save()
        self.assertTrue(self.entry().mail_access)
        self.frame._access_var.set(False)
        self.frame.save()
        self.assertFalse(self.entry().mail_access)
        self.db.save_data.assert_called_once_with()                      # off: saved at once (revocation)

    def test_password_twice_without_echo(self):
        from ax25.ax25_ports.telnet.telnet_auth import verify_password
        self.frame.load(self.entry())
        self.frame._open_dialog()
        dialog = self.frame._dialog
        entries = [w for w in dialog.winfo_children()[0].winfo_children() if w.winfo_class() == 'TEntry']
        self.assertEqual([str(e.cget('show')) for e in entries], ['•', '•'])
        dialog._pw1.set(PW)
        dialog._pw2.set(PW + 'x')
        dialog._save()                                                   # mismatch: stays open
        self.assertIs(self.frame._dialog, dialog)
        self.assertIn(self.frame._get('mail_pw_mismatch'), dialog._error.cget('text'))
        dialog._pw1.set('kurz123')
        dialog._pw2.set('kurz123')
        dialog._save()
        self.settle(lambda: dialog._error.cget('text') and 'kurz' not in dialog._error.cget('text')
                    and self.frame._get('mail_pw_mismatch') not in dialog._error.cget('text'))
        self.assertIs(self.frame._dialog, dialog)                       # refused by the core: stays open
        self.assertIn(self.frame._get('mail_pw_short'), dialog._error.cget('text'))
        self.assertFalse(self.entry().mail_pw)
        dialog._pw1.set(PW)
        dialog._pw2.set(PW)
        dialog._save()
        self.settle(lambda: self.frame._dialog is None)
        self.assertIsNone(self.frame._dialog)
        self.assertTrue(verify_password(PW, self.entry().mail_pw))
        shown = self.frame._state_label.cget('text')
        self.assertIn(self.frame._get('mail_state_set').format(self.entry().mail_pw_set), shown)
        self.assertNotIn(PW, shown + ''.join(self.monitor))
        self.assertNotIn('pbkdf2', shown)
        self.assertEqual(str(self.frame._clear_btn.cget('state')), 'normal')

    def test_unsaved_switch_survives_a_password_change(self):
        self.frame.load(self.entry())
        self.frame._access_var.set(True)
        replies = []
        self.frame._password_entered(PW, replies.append)
        self.settle(lambda: replies)
        self.assertEqual(replies, [''])
        self.assertTrue(self.frame._access_var.get())
        self.assertFalse(self.entry().mail_access)

    def test_remove_asks_first(self):
        from UserDB.mail_access import set_mail_pw
        set_mail_pw(self.db, 'MD1ABC', PW, date_str='25.12.26')
        self.frame.load(self.entry())
        self.assertIn('25.12.26', self.frame._state_label.cget('text'))
        with mock.patch.object(self.mod.messagebox, 'askyesno', return_value=False):
            self.frame._clear_password()
        self.assertTrue(self.entry().mail_pw)
        with mock.patch.object(self.mod.messagebox, 'askyesno', return_value=True):
            self.frame._clear_password()
        self.assertEqual(self.entry().mail_pw, '')
        self.assertIn(self.frame._get('mail_state_unset'), self.frame._state_label.cget('text'))
        self.assertEqual(str(self.frame._clear_btn.cget('state')), 'disabled')

    def test_no_userdb_answer_disabled(self):
        from gui.UserDB.userdb_access import UserDbAccess   # no core client: nothing answered
        frame = self.mod.MailAccessFrame(self.root, SimpleNamespace(user_db=UserDbAccess(SimpleNamespace())))
        frame.load(self.entry())
        self.assertEqual(str(frame._access_box.cget('state')), 'disabled')
        self.assertEqual(str(frame._set_btn.cget('state')), 'disabled')
        self.assertIn(frame._get('mail_state_na'), frame._state_label.cget('text'))


class TestOperatorGetsNothing(_Base):
    ROLE = 'operator'

    def test_operator_cannot_read_or_set(self):
        self.frame.load(self.entry())                                    # userdb.access is admin only
        self.assertEqual(str(self.frame._set_btn.cget('state')), 'disabled')
        self.frame._access_var.set(True)
        self.frame.save()
        self.assertFalse(self.entry().mail_access)


def _settled_size(root, widget, rounds: int = 50) -> tuple:
    """ the requested size once the geometry managers are done: idle passes until two give the same size (a
        nested pack/grid needs more than one pass; no time assumption, so a loaded host gives the same) """
    last = None
    for _ in range(rounds):
        root.update_idletasks()
        size = (widget.winfo_reqwidth(), widget.winfo_reqheight())
        if size == last:
            return size
        last = size
    raise AssertionError(f'geometry of {widget} not settled after {rounds} idle passes: {last}')


class TestFit(unittest.TestCase):
    def test_rights_tab_with_mail_fits_in_every_language(self):
        """ the access page (PRP, System-Web, Telnet, Mail) stays within the rights tab of the user DB window
            (871 x 456 px, test_rights_sysweb_access) - no scroll bar """
        from test_gui_ap9b_windows import _tk_root
        import gui.UserDB.guiUserDB_rights as tab_mod
        root = _tk_root()
        self.addCleanup(root.destroy)
        too_big = {}
        for lang in range(11):
            with mock.patch.object(tab_mod.POPT_CFG, 'get_guiCFG_language', return_value=lang), \
                    mock.patch('gui.UserDB.guiUserDB_sysweb.POPT_CFG.get_guiCFG_language', return_value=lang), \
                    mock.patch('gui.UserDB.guiUserDB_mail.POPT_CFG.get_guiCFG_language', return_value=lang):
                tab = tab_mod.GUI_PRP_Rights(root, SimpleNamespace(style_name='default', current_ent=None,
                                                                   get_userDB=lambda: None))
                self.assertTrue(tab._mail_frame.winfo_manager() == 'pack')
                size = _settled_size(root, tab)
                tab.destroy()
            if size[0] > 860 or size[1] > 460:
                too_big[lang] = size
        self.assertEqual(too_big, {})

    def test_base_call_titles_fit_in_every_language(self):
        """ an SSID entry: System-Web, Telnet and Mail name the base call in their titles - still within the tab
            (KOORDINATION>USERDB-75: French with the vps fonts) """
        from test_gui_ap9b_windows import _tk_root
        import gui.UserDB.guiUserDB_rights as tab_mod
        root = _tk_root()
        self.addCleanup(root.destroy)
        too_big = {}
        for lang in range(11):
            with mock.patch.object(tab_mod.POPT_CFG, 'get_guiCFG_language', return_value=lang), \
                    mock.patch('gui.UserDB.guiUserDB_sysweb.POPT_CFG.get_guiCFG_language', return_value=lang), \
                    mock.patch('gui.UserDB.guiUserDB_mail.POPT_CFG.get_guiCFG_language', return_value=lang):
                tab = tab_mod.GUI_PRP_Rights(root, SimpleNamespace(style_name='default', current_ent=None,
                                                                   get_userDB=lambda: None))
                for frame, key in ((tab._sysweb_frame, 'sysweb_title_base'), (tab._telnet_frame, 'tn_access_title_base'),
                                   (tab._mail_frame, 'mail_title_base')):
                    frame.configure(text=frame._get(key).format('MD1ABC'))
                size = _settled_size(root, tab)
                tab.destroy()
            if size[0] > 860 or size[1] > 460:
                too_big[lang] = size
        self.assertEqual(too_big, {})


if __name__ == '__main__':
    unittest.main()
