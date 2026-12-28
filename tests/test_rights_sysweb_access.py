import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""DEV-Rechte: System-Web sysop role and password in the user DB window (KOORDINATION>RECHTE-18, L20).

Before, UserDB.rights_manager.set_gui_access was called nowhere - nobody could set the System-Web password.
Now: section 'System-Web (sysop access)' in the rights tab (gui/UserDB/guiUserDB_sysweb.py).
Calls invented (MD<n>xxx); the user DB is a fake, nothing is written to data/.
"""
import os
import re
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_ports.telnet.telnet_auth import verify_password
from UserDB import rights_manager
from UserDB.rights_manager import set_gui_access, get_gui_access, clear_gui_password

GOOD_PW = 'sysweb-test-2026'


class _FakeDB:
    def __init__(self, entries=None):
        self.db = dict(entries or {})
        self.saved = 0

    def get_entry(self, call_str, add_new=True, with_ssid=False):
        call_str = str(call_str).upper()
        entry = self.db.get(call_str) or self.db.get(call_str.split('-')[0])
        if entry is None and add_new:
            entry = self.db[call_str] = _client(call_str)
        return entry

    def save_data(self):
        self.saved += 1


def _client(call):
    from UserDB.UserDBmain import Client
    entry = Client()
    entry.call_str = call
    return entry


class _AuditSpy:
    def __init__(self):
        self.calls = []

    def audit(self, service, action, call='', ip='', **detail):
        self.calls.append((service, action, call, detail))


class ModelTest(unittest.TestCase):
    def setUp(self):
        self.db = _FakeDB({'MD1ABC': _client('MD1ABC')})
        self.audit = _AuditSpy()
        p = mock.patch('core.security.get_security', return_value=self.audit)
        p.start()
        self.addCleanup(p.stop)

    def test_set_role_and_password_on_the_base_call(self):
        self.assertEqual(set_gui_access('MD1ABC-7', 'admin', GOOD_PW, user_db=self.db), '')
        entry = self.db.db['MD1ABC']
        self.assertEqual(entry.gui_role, 'admin')
        self.assertTrue(verify_password(GOOD_PW, entry.gui_pw_hash))
        self.assertNotIn(GOOD_PW, entry.gui_pw_hash)
        state = get_gui_access('MD1ABC-7', self.db)
        self.assertEqual((state['call'], state['role'], state['pw_set']), ('MD1ABC', 'admin', True))
        self.assertNotIn('hash', ' '.join(state))           # the hash never leaves the model

    def test_system_web_accepts_it(self):
        from web.sys_auth import SysAccounts
        accounts = SysAccounts(user_db=self.db, global_rights={'default_level': 'basic'})
        self.assertFalse(getattr(accounts.lookup('MD1ABC'), 'pw_hash', ''))      # no sysop yet
        set_gui_access('MD1ABC', 'operator', GOOD_PW, user_db=self.db)
        account = accounts.lookup('MD1ABC')
        self.assertEqual(account.role, 'operator')
        self.assertTrue(verify_password(GOOD_PW, account.pw_hash))

    def test_role_without_password_keeps_the_old_one(self):
        set_gui_access('MD1ABC', 'admin', GOOD_PW, user_db=self.db)
        old = self.db.db['MD1ABC'].gui_pw_hash
        self.assertEqual(set_gui_access('MD1ABC', 'viewer', None, user_db=self.db), '')
        self.assertEqual(self.db.db['MD1ABC'].gui_pw_hash, old)
        self.assertEqual(self.db.db['MD1ABC'].gui_role, 'viewer')

    def test_password_rules(self):
        for bad, key in (('short7x', 'gui_pw_short'), ('abc', 'gui_pw_short'), ('', 'tn_pw_empty'),
                         (' ' + GOOD_PW, 'tn_pw_space'), ('md1abc\x01web2026', 'tn_pw_ctrl'), ('x' * 129, 'tn_pw_long')):
            self.assertEqual(set_gui_access('MD1ABC', 'admin', bad, user_db=self.db), key, repr(bad))
            self.assertFalse(self.db.db['MD1ABC'].gui_pw_hash)
        self.assertEqual(set_gui_access('MD1ABC', 'root', GOOD_PW, user_db=self.db), 'gui_err_role')
        self.assertEqual(set_gui_access('MD1ABC-7', 'admin', 'web-md1abc-2026', user_db=self.db), 'gui_pw_call')

    def test_clear_password_keeps_the_role(self):
        set_gui_access('MD1ABC', 'admin', GOOD_PW, user_db=self.db)
        self.assertEqual(clear_gui_password('MD1ABC', user_db=self.db), '')
        state = get_gui_access('MD1ABC', self.db)
        self.assertEqual((state['role'], state['pw_set'], state['pw_date']), ('admin', False, ''))
        self.assertEqual(clear_gui_password('MD9NEW', user_db=self.db), 'gui_err_call')

    def test_remove_role_removes_password(self):
        set_gui_access('MD1ABC', 'admin', GOOD_PW, user_db=self.db)
        self.assertEqual(set_gui_access('MD1ABC', '', None, user_db=self.db), '')
        entry = self.db.db['MD1ABC']
        self.assertEqual((entry.gui_role, entry.gui_pw_hash), ('', None))

    def test_audit_without_the_password(self):
        set_gui_access('MD1ABC', 'admin', GOOD_PW, user_db=self.db)
        clear_gui_password('MD1ABC', user_db=self.db)
        set_gui_access('MD1ABC', '', None, user_db=self.db)
        self.assertEqual([c[1] for c in self.audit.calls],
                         ['gui_role_set', 'gui_pw_set', 'gui_pw_removed', 'gui_role_set'])
        self.assertEqual({c[0] for c in self.audit.calls}, {'web_sys'})
        self.assertEqual(self.audit.calls[-1][3]['role'], '-')
        self.assertNotIn(GOOD_PW, repr(self.audit.calls))
        self.assertTrue(all(c[2] == 'MD1ABC' for c in self.audit.calls))

    def test_audit_error_does_not_stop_it(self):
        with mock.patch('core.security.get_security', side_effect=RuntimeError('x')):
            self.assertEqual(set_gui_access('MD1ABC', 'admin', GOOD_PW, user_db=self.db), '')


class OnlyLocalTest(unittest.TestCase):
    def test_no_remote_path_sets_it(self):
        """ only the user DB window (gui/UserDB) writes role and password - never CLI, web, PRP or ports """
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        pattern = re.compile(r'\b(set_gui_access|clear_gui_password)\(')
        found, own_change = [], set()
        for top in ('cli', 'web', 'prp', 'ax25', 'core', 'UserDB', 'gui', 'fnc', 'cfg'):
            for folder, _dirs, files in os.walk(os.path.join(root, top)):
                for name in files:
                    if not name.endswith('.py'):
                        continue
                    path = os.path.join(folder, name)
                    rel = os.path.relpath(path, root)
                    func = ''
                    with open(path, encoding='utf-8') as file:
                        for line in file:
                            if line.startswith('def '):
                                func = line.split('(')[0][4:]
                            if pattern.search(line) and not line.lstrip().startswith('def '):
                                if rel == os.path.join('UserDB', 'rights_manager.py'):
                                    own_change.add(func)
                                else:
                                    found.append(rel)
        self.assertTrue(found)
        # A5 (KOORDINATION>CORE-28): the headless console tool 'PoPT.py --set-password CALL --for sysweb' is local
        # too - it runs on the machine itself and only while PoPT is stopped (instance lock), never over a link
        # Fern-S2 order 7: the User-DB window writes through the facade commands userdb.sysweb_access_set /
        # sysweb_password_clear (UserDB/userdb_ui_port) - local_only: never from a network client
        self.assertEqual(sorted(set(found)), ['UserDB/userdb_ui_port.py', 'core/console_access.py'])
        # R68 D (RECHTE>CORE-9): the own account changes its own password with the old one - the one way in the
        # rights manager itself, never for another call (DEV-Core: call from the login, never from the arguments)
        self.assertEqual(own_change, {'change_own_gui_password'})
        import UserDB.userdb_ui_port  # noqa: F401  registers the commands
        from core.ui_port.commands import COMMANDS
        for name in ('userdb.sysweb_access_set', 'userdb.sysweb_password_clear'):
            self.assertTrue(COMMANDS[name].local_only, name)
            self.assertEqual(COMMANDS[name].role, 'admin', name)


class FrameTest(unittest.TestCase):
    def setUp(self):
        from test_gui_ap9b_windows import _tk_root
        from gui.UserDB import guiUserDB_sysweb as mod
        self.mod = mod
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        self.db = _FakeDB({'MD1ABC': _client('MD1ABC'), 'MD1ABC-7': _client('MD1ABC-7')})
        for p in (mock.patch('core.security.get_security', return_value=_AuditSpy()),
                  mock.patch.object(mod, 'remote_locked', return_value=False)):
            p.start()
            self.addCleanup(p.stop)
        self.monitor = []
        root_win = SimpleNamespace(sysMsg_to_monitor=self.monitor.append)
        from userdb_facade_bench import facade_for          # Fern-S2 order 7: the frame works through the facade
        self.frame = mod.SysWebAccessFrame(self.root, SimpleNamespace(user_db=facade_for(self.db), _root_win=root_win))
        self.label = dict((role, text) for role, text in mod.role_labels(self.frame._get))

    def entry(self, call='MD1ABC'):
        return self.db.db[call]

    def test_nothing_selected_is_disabled(self):
        self.frame.load(None)
        self.assertEqual(str(self.frame._role_box.cget('state')), 'disabled')
        self.assertEqual(str(self.frame._set_btn.cget('state')), 'disabled')

    def test_without_user_db_disabled(self):
        from gui.UserDB.userdb_access import UserDbAccess   # no core client: nothing answered
        frame = self.mod.SysWebAccessFrame(self.root, SimpleNamespace(user_db=UserDbAccess(SimpleNamespace())))
        frame.load(self.entry())
        self.assertEqual(str(frame._role_box.cget('state')), 'disabled')

    def test_role_on_save_then_password_dialog(self):
        self.frame.load(self.entry('MD1ABC-7'))
        self.assertIn('MD1ABC', self.frame.cget('text'))                # applies to the base call
        self.assertEqual(str(self.frame._set_btn.cget('state')), 'disabled')    # role 'none'
        self.frame._role_var.set(self.label['admin'])
        self.frame._show_state()
        self.assertEqual(str(self.frame._set_btn.cget('state')), 'normal')
        self.frame.save()
        self.assertEqual(self.entry().gui_role, 'admin')
        self.assertFalse(self.entry().gui_pw_hash)
        self.frame._open_dialog()
        dialog = self.frame._dialog
        dialog._pw1.set(GOOD_PW)
        dialog._pw2.set(GOOD_PW + 'x')
        dialog._save()                                                   # mismatch: stays open
        self.assertIs(self.frame._dialog, dialog)
        self.assertFalse(self.entry().gui_pw_hash)
        dialog._pw1.set('short')
        dialog._pw2.set('short')
        dialog._save()
        self.assertIn('10', dialog._error.cget('text'))
        dialog._pw1.set(GOOD_PW)
        dialog._pw2.set(GOOD_PW)
        dialog._save()
        self.assertIsNone(self.frame._dialog)
        self.assertTrue(verify_password(GOOD_PW, self.entry().gui_pw_hash))
        self.assertEqual(len(self.monitor), 1)
        self.assertNotIn(GOOD_PW, self.monitor[0] + self.frame._state_label.cget('text'))
        self.assertEqual(str(self.frame._clear_btn.cget('state')), 'normal')

    def test_password_dialog_sets_the_chosen_role(self):
        self.frame.load(self.entry())
        self.frame._role_var.set(self.label['viewer'])
        self.frame._show_state()
        replies = []                                    # Fern-S2 order 7: the dialog's answer after the core
        self.frame._password_entered(GOOD_PW, replies.append)
        self.assertEqual(replies, [''])
        self.assertEqual(self.entry().gui_role, 'viewer')

    def test_clear_and_remove_ask_first(self):
        set_gui_access('MD1ABC', 'admin', GOOD_PW, user_db=self.db)
        self.frame.load(self.entry())
        with mock.patch.object(self.mod.messagebox, 'askyesno', return_value=False):
            self.frame._clear_password()
        self.assertTrue(self.entry().gui_pw_hash)
        with mock.patch.object(self.mod.messagebox, 'askyesno', return_value=True):
            self.frame._clear_password()
        self.assertFalse(self.entry().gui_pw_hash)
        self.assertEqual(self.entry().gui_role, 'admin')
        self.frame._role_var.set(self.label[''])
        with mock.patch.object(self.mod.messagebox, 'askyesno', return_value=False):
            self.frame.save()
        self.assertEqual(self.entry().gui_role, 'admin')                  # 'no': nothing removed
        self.assertEqual(self.frame._role_var.get(), self.label['admin'])
        self.frame._role_var.set(self.label[''])
        with mock.patch.object(self.mod.messagebox, 'askyesno', return_value=True):
            self.frame.save()
        self.assertEqual(self.entry().gui_role, '')

    def test_state_lines(self):
        get = self.frame._get
        state = {'call': 'MD1ABC', 'role': 'admin', 'pw_set': True, 'pw_date': '22.12.26'}
        self.assertEqual(self.mod.state_sentence(get, state, 'admin', False)[0], 'up')
        self.assertEqual(self.mod.state_sentence(get, state, 'admin', True)[0], 'down')     # remote lock
        self.assertEqual(self.mod.state_sentence(get, dict(state, pw_set=False), 'admin', False)[0], 'wait')
        self.assertEqual(self.mod.state_sentence(get, state, '', False)[0], 'wait')
        self.assertEqual(self.mod.state_sentence(get, dict(state, role=''), '', False)[0], 'off')



class RemoteLockHintTest(unittest.TestCase):
    def test_hint_from_lock_state(self):
        """ R58 USERDB-72: the core tells the lock with the System-Web state (userdb.access); fail closed """
        from UserDB.userdb_ui_port import _sysweb_state
        from gui.UserDB.guiUserDB_sysweb import remote_locked, state_sentence
        state = {'call': 'MD1ABC', 'role': 'admin', 'pw_set': True, 'pw_date': ''}
        with mock.patch('core.security.remote_lock.lock_state', return_value={'locked': True}):
            self.assertTrue(remote_locked(_sysweb_state(state)))
        with mock.patch('core.security.remote_lock.lock_state', return_value={'locked': False}):
            self.assertFalse(remote_locked(_sysweb_state(state)))
        with mock.patch('core.security.remote_lock.lock_state', side_effect=RuntimeError('x')):
            self.assertTrue(remote_locked(_sysweb_state(state)))    # only the hint; the lock itself: web/api_sys
        self.assertIsNone(_sysweb_state(None))
        self.assertTrue(remote_locked(state))                       # not told by the core: locked
        self.assertTrue(remote_locked(None))                        # no state: locked as well (SECURITY-294)
        self.assertTrue(remote_locked({}))
        self.assertEqual(state_sentence(str, None, None, remote_locked(None)), ('off', ''))   # no entry: no hint


class RightsTabTest(unittest.TestCase):
    """ the rights tab builds the section below the PRP password on the access page and saves it """

    def test_built_and_saved(self):
        from test_gui_ap9b_windows import _tk_root
        import gui.UserDB.guiUserDB_rights as tab_mod
        root = _tk_root()
        self.addCleanup(root.destroy)
        from userdb_facade_bench import facade_for          # Fern-S2 order 7: the tab reads through the facade
        db = _FakeDB({'MD1ABC': _client('MD1ABC')})
        gui = SimpleNamespace(style_name='default', current_ent=None, user_db=facade_for(db))
        tab = tab_mod.GUI_PRP_Rights(root, gui)
        self.assertIsInstance(tab._sysweb_frame, tab_mod.SysWebAccessFrame)
        # below the PRP password (USERDB-37); since R78 (USERDB-100) in a row with the FTP code frame beside it
        self.assertEqual(tab._sysweb_frame.master.pack_info()['side'], 'top')
        self.assertEqual(tab._ftp_code.frame.master, tab._sysweb_frame.master)
        tab._sysweb_frame = mock.Mock()
        tab._telnet_frame = mock.Mock()
        gui.current_ent = db.db['MD1ABC']
        with mock.patch.object(type(rights_manager.POPT_CFG), 'global_rights', new_callable=mock.PropertyMock,
                               return_value={'default_level': 'basic'}):
            tab._load_current()
            # the state comes with the tab's one userdb.access read
            tab._sysweb_frame.load.assert_called_with(gui.current_ent, {'call': 'MD1ABC', 'role': '', 'pw_set': False,
                                                                        'pw_date': '', 'remote_locked': mock.ANY})
            tab.save()
        tab._sysweb_frame.save.assert_called_once_with()

    def test_fits_the_user_db_window_in_every_language(self):
        """ fit rule: the 1060x615 user DB window gives the rights tab 871 x 456 px (measured in xvfb);
        the access page stacks PRP, System-Web and Telnet (USERDB-37: side by side too wide with the vps fonts) """
        from test_gui_ap9b_windows import _tk_root
        import gui.UserDB.guiUserDB_rights as tab_mod
        root = _tk_root()
        self.addCleanup(root.destroy)
        too_big = {}
        for lang in range(11):
            with mock.patch.object(tab_mod.POPT_CFG, 'get_guiCFG_language', return_value=lang), \
                    mock.patch('gui.UserDB.guiUserDB_sysweb.POPT_CFG.get_guiCFG_language', return_value=lang):
                tab = tab_mod.GUI_PRP_Rights(root, SimpleNamespace(style_name='default', current_ent=None,
                                                                   get_userDB=lambda: None))
                root.update_idletasks()
                size = (tab.winfo_reqwidth(), tab.winfo_reqheight())
                tab.destroy()
            if size[0] > 860 or size[1] > 460:
                too_big[lang] = size
        self.assertEqual(too_big, {})


class RightsGridTest(unittest.TestCase):
    """ KOORDINATION>RECHTE-20: the rights without / with login as a grid on pages - no scroll bar, no canvas """

    def test_plan_pages(self):
        from gui.UserDB.guiUserDB_rights import plan_pages
        items = ['C%02d' % n for n in range(20)]
        widths = dict.fromkeys(items, 86)
        pages = plan_pages(items, widths, rows=6, page_width=300)
        self.assertEqual([len(page) for page in pages], [3, 1])                  # 3 columns of 100 px a page
        self.assertEqual([item for page in pages for col in page for item in col], items)     # order kept
        self.assertTrue(all(len(col) <= 6 for page in pages for col in page))
        wide = plan_pages(['W1', 'W2'], {'W1': 900, 'W2': 10}, rows=1, page_width=300)
        self.assertEqual(wide, [[['W1']], [['W2']]])                              # too wide: alone on a page
        self.assertEqual(plan_pages([], {}, 6, 300), [])

    def test_every_right_once_on_a_page_without_scroll(self):
        from tkinter import ttk
        from test_gui_ap9b_windows import _tk_root
        import gui.UserDB.guiUserDB_rights as tab_mod
        root = _tk_root()
        self.addCleanup(root.destroy)
        tab = tab_mod.GUI_PRP_Rights(root, SimpleNamespace(style_name='default', current_ent=None,
                                                           get_userDB=lambda: None))
        root.update_idletasks()
        for name in ('_vars_wo', '_vars_w'):
            boxes = getattr(tab, name)
            self.assertEqual(sorted(boxes), sorted(tab._functions), name)
            self.assertEqual(len({str(cb) for _var, cb in boxes.values()}), len(tab._functions))
        found, todo = [], [tab]
        while todo:
            widget = todo.pop()
            found.append(widget.winfo_class())
            todo.extend(widget.winfo_children())
        self.assertNotIn('Canvas', found)
        self.assertNotIn('TScrollbar', found)
        pages = tab._vars_wo['QUIT'][1].master.master                  # sub tabs of 'without login'
        titles = [pages.tab(t, 'text') for t in pages.tabs()]
        functions = [t for t in titles if not t.startswith(tab._getTabStr('rights_page_cmds'))]
        self.assertTrue(functions and len(functions) < len(titles), titles)
        page_of = {str(page): pages.tab(page, 'text') for page in pages.tabs()}
        self.assertIn(page_of[str(tab._vars_wo['routing_sysop'][1].master)], functions)
        self.assertNotIn(page_of[str(tab._vars_wo['QUIT'][1].master)], functions)
        notebook = tab._sysweb_frame.master.master.master             # row (R78 FTP code) > access tab > notebook
        self.assertIsInstance(notebook, ttk.Notebook)
        self.assertEqual(len(notebook.tabs()), 3)                     # without login, with login, access
        self.assertIs(tab._telnet_frame.master, tab._sysweb_frame.master.master)   # PRP, System-Web, Telnet stacked

    def test_function_rights_in_the_gui_language(self):
        """ like the level editor: the translated 'func_right_' text, not the German one of cli_const """
        from test_gui_ap9b_windows import _tk_root
        import gui.UserDB.guiUserDB_rights as tab_mod
        from cfg.string_tab_rights import STR_TABLE_RIGHTS
        root = _tk_root()
        self.addCleanup(root.destroy)
        with mock.patch.object(tab_mod.POPT_CFG, 'get_guiCFG_language', return_value=1):
            tab = tab_mod.GUI_PRP_Rights(root, SimpleNamespace(style_name='default', current_ent=None,
                                                               get_userDB=lambda: None))
        self.assertEqual(tab._vars_wo['routing_sysop'][1].cget('text'), STR_TABLE_RIGHTS['func_right_routing_sysop'][1])
        self.assertEqual(tab._vars_w['QUIT'][1].cget('text'), 'QUIT')


if __name__ == '__main__':
    unittest.main()
