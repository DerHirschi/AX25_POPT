import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
B22 (audit, P79): the sysop sees the user's own game invitation opt-in in the User-DB window (grey line, only
when on) and may reset it (userdb.game_invite_off, admin, audited); only the user turns it on (GAME OPTIN).
Calls invented (MD<n>xxx), temp data dir.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from tests import test_gui_userdb_look as look


class TestFacade(unittest.TestCase):
    def core(self, level='online'):
        ent = SimpleNamespace(call_str='MD1ABC', game_invite=level)
        state = {'level': level}

        def get(call):
            return state['level'] if call in ('MD1ABC', 'MD1ABC-7') else 'off'

        def set_(call, lv, by_owner=False):
            if call not in ('MD1ABC', 'MD1ABC-7'):
                return False
            state['level'] = lv
            return True
        udb = SimpleNamespace(get_game_invite=get, set_game_invite=set_, get_entry=lambda c, add_new=False: ent)
        return SimpleNamespace(get_userDB=lambda: udb), state

    def test_off_resets_and_audits(self):
        from UserDB import userdb_ui_port as up
        core, state = self.core()
        with mock.patch.object(up, '_audit') as audit, mock.patch('UserDB.UserDBmain.save_soon') as save:
            up._game_invite_off(core, 'md1abc')
        self.assertEqual('off', state['level'])
        audit.assert_called_once_with('game_invite_off', call='MD1ABC', by='gui', old='online')
        save.assert_called_once()

    def test_already_off_no_audit(self):
        from UserDB import userdb_ui_port as up
        core, state = self.core('off')
        with mock.patch.object(up, '_audit') as audit, mock.patch('UserDB.UserDBmain.save_soon'):
            up._game_invite_off(core, 'MD1ABC')
        audit.assert_not_called()

    def test_unknown_refused(self):
        from UserDB import userdb_ui_port as up
        from core.ui_port.jobs import JobFailed
        core, _state = self.core()
        with self.assertRaises(JobFailed):
            up._game_invite_off(core, 'MD9ZZZ')

    def test_registered_admin(self):
        from core.ui_port import commands
        import UserDB.userdb_ui_port  # noqa: F401  (registers)
        self.assertEqual('admin', commands.COMMANDS['userdb.game_invite_off'].role)

    def test_query_shows_the_level(self):
        from UserDB import userdb_ui_port as up
        core, _state = self.core('pn')
        udb = core.get_userDB()
        udb.get_sys_profile = lambda c: ''
        with mock.patch.object(up, 'ENTRY_FIELDS', ('call_str',)):
            out = up._entry(core, 'MD1ABC')
        self.assertEqual('pn', out['game_invite'])


class TestWindow(look._Base):
    def make(self):
        from gui.UserDB.guiUserDB import UserDB
        return self.open(lambda: UserDB(self.rw))

    def show(self, win, call):
        ids = {str(win._tree.item(i, 'values')[0]): i for i in win._tree.get_children()}
        win._tree.selection_set([ids[call]])
        self.root.update()

    def first_call(self, win):
        return str(win._tree.item(win._tree.get_children()[1], 'values')[0])

    def test_line_only_when_on_then_reset(self):
        win = self.make()
        call = self.first_call(win)
        self.udb.db[call].game_invite = 'pn'
        win._user_db.invalidate() if hasattr(win._user_db, 'invalidate') else None
        self.show(win, call)
        win._reload_entry(call)
        self.root.update()
        self.assertTrue(win._game_frame.winfo_manager(), 'the opt-in line is not shown')
        self.assertIn('PN', win._game_label.cget('text').upper())
        from gui.UserDB import guiUserDB as gudb
        with mock.patch.object(gudb, 'AskMsg', return_value=True), mock.patch.object(gudb, 'WarningMsg') as warn:
            win._game_invite_reset()
            self.rw.ui_collector.drain()
            self.root.update()
        warn.assert_not_called()
        self.assertEqual('off', self.udb.db[call].game_invite)
        self.assertFalse(win._game_frame.winfo_manager(), 'the line stayed after the reset')

    def test_no_line_when_off(self):
        win = self.make()
        call = self.first_call(win)
        self.show(win, call)
        self.assertFalse(win._game_frame.winfo_manager())

    def test_asked_no_nothing_sent(self):
        win = self.make()
        call = self.first_call(win)
        self.udb.db[call].game_invite = 'online'
        self.show(win, call)
        from gui.UserDB import guiUserDB as gudb
        with mock.patch.object(gudb, 'AskMsg', return_value=False), \
                mock.patch.object(win._user_db, 'call') as send:
            win._game_invite_reset()
        send.assert_not_called()
        self.assertEqual('online', self.udb.db[call].game_invite)


if __name__ == '__main__':
    unittest.main()
