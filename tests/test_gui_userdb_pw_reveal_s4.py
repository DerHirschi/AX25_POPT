"""Fern-GUI S4 secret_read, pilot window (KOORDINATION>GUI-213 F3): the SYS password of the User-DB rights tab over
the network. The core answers it as '***'; "show" asks again with reveal and puts the clear value into the field -
masked again after HOLD_S, on another entry, on focus leaving the window; '***' is never sent as the password;
StepUpRequired opens the step-up dialog. Locally "show" only unmasks, as before. Against a fake of DEV-Web's client
(GUI>WEB-10). Calls MD<n>xxx, passwords invented."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import unittest
from types import SimpleNamespace
from unittest import mock

from core.ui_port.client import UiClient
from core.ui_port.leaks import REDACTED
from test_gui_ap9b_windows import _tk_root
from test_gui_userdb_rights_tab import _FakeDB, _FacadeUserDB

PW = 'Sys-test-only-81'


class NetClient(UiClient):
    def __init__(self, origin='net', role='admin'):
        self.origin = origin
        self.role = role                # R71: "show" over the network only for admin (ui_access.may_reveal)
        self.revealed = []

    def query_async(self, name, args=None, done=None, owner=None, **kw):
        if name != 'userdb.access':
            return 1                    # R78: other asks of the tab (userdb.ftp_code_state) are no reveal
        self.revealed.append((name, dict(args or {}), kw.get('reveal', False), done))
        return len(self.revealed)


class Facade(_FacadeUserDB):
    def __init__(self, db, shown):
        super().__init__(db)
        self.shown = shown

    def access(self, call):
        got = super().access(call)
        got['auth_password'] = self.shown
        return got

    def reveal_access(self, call, done):
        from gui.UserDB.userdb_access import UserDbAccess
        return UserDbAccess(self.owner).reveal_access(call, done)


class _Logs(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())


class _Tab(unittest.TestCase):
    ORIGIN = 'net'
    ROLE = 'admin'

    def setUp(self):
        from UserDB.UserDBmain import Client
        from UserDB import rights_manager
        import gui.UserDB.guiUserDB_rights as tab_mod
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        self.a, self.b = Client(), Client()
        self.a.call_str, self.b.call_str = 'MD1ABC', 'MD2ABC'
        db = _FakeDB({'MD1ABC': self.a, 'MD2ABC': self.b})
        p = mock.patch.object(type(rights_manager.POPT_CFG), 'global_rights', new_callable=mock.PropertyMock,
                              return_value={'default_level': 'basic'})
        p.start()
        self.addCleanup(p.stop)
        from gui.gui_classes import step_up_dialog
        self.addCleanup(setattr, step_up_dialog, '_OPEN', None)     # a patched dialog must not stay 'open'
        self.client = NetClient(self.ORIGIN, self.ROLE)
        self.facade = Facade(db, REDACTED if self.ORIGIN == 'net' else PW)
        self.gui = SimpleNamespace(style_name='default', current_ent=None, user_db=self.facade,
                                   ui_client=self.client)
        self.facade.owner = self.gui
        self.tab = tab_mod.GUI_PRP_Rights(self.root, self.gui)
        self.tab._telnet_frame = mock.Mock()
        self.logs = _Logs()
        for name in ('', 'PoPT'):
            logging.getLogger(name).addHandler(self.logs)
            self.addCleanup(logging.getLogger(name).removeHandler, self.logs)

    def load(self, entry):
        self.gui.current_ent = entry
        self.tab._load_current()

    def tick(self, on=True):
        self.tab._show_pw_var.set(on)
        self.tab._toggle_pw()

    def answer(self, ok=True, error='', value=None):
        self.client.revealed[-1][3](ok, error, {'auth_password': PW} if value is None and ok else value)


class TestRemote(_Tab):
    def test_show_asks_with_reveal_and_fills_the_field(self):
        self.load(self.a)
        self.assertEqual(self.tab._pw_var.get(), REDACTED)
        self.tick()
        self.tick(False)
        self.tick()                                                  # one question on its way
        self.assertEqual([r[:3] for r in self.client.revealed], [('userdb.access', {'call': 'MD1ABC'}, True)])
        self.answer()
        self.assertEqual((self.tab._pw_var.get(), self.tab.pw_entry.cget('show')), (PW, ''))
        self.assertFalse([line for line in self.logs.lines if PW in line])

    def test_unchanged_never_sends_the_mark(self):
        self.load(self.a)
        self.tab.save()
        self.assertFalse([c for c in self.facade.calls if c[0] == 'sys_password_set'])
        self.tick()
        self.answer()
        self.tab.save()                                               # revealed, unchanged: nothing either
        self.assertFalse([c for c in self.facade.calls if c[0] == 'sys_password_set'])

    def test_hide_masks_again(self):
        self.load(self.a)
        self.tick()
        self.answer()
        self.tick(False)
        self.assertEqual(self.tab._pw_var.get(), REDACTED)
        self.tab.save()
        self.assertFalse([c for c in self.facade.calls if c[0] == 'sys_password_set'])

    def test_masked_after_hold_s(self):
        from gui.gui_classes import secret_view
        self.load(self.a)
        self.tick()
        hold = self.tab._sys_pw_reveal.hold
        now = [0.0]
        hold._clock = lambda: now[0]
        self.answer()
        self.assertEqual(self.tab._pw_var.get(), PW)
        now[0] += secret_view.HOLD_S + 1
        hold.expire()
        self.assertEqual((self.tab._pw_var.get(), self.tab._show_pw_var.get()), (REDACTED, False))

    def test_mask_resets_the_loaded_value(self):
        self.load(self.a)
        self.tick()
        self.answer()
        self.tick(False)
        self.assertEqual(self.tab._loaded_pw, REDACTED)

    def test_save_guard_on_its_own(self):
        """ even with a clear value as loaded one, a field showing the mark is no new password """
        self.load(self.a)
        self.tab._loaded_pw = PW
        self.tab._pw_var.set(REDACTED)
        self.tab.save()
        self.assertFalse([c for c in self.facade.calls if c[0] == 'sys_password_set'])

    def test_edit_after_reveal_is_sent_and_kept(self):
        self.load(self.a)
        self.tick()
        self.answer()
        self.tab._pw_var.set('Neu-test-only-22')
        self.tab._sys_pw_reveal.hold.mask_all()                       # focus left: the edit stays
        self.assertEqual(self.tab._pw_var.get(), 'Neu-test-only-22')
        self.tab.save()
        self.assertEqual([c[1]['password'] for c in self.facade.calls if c[0] == 'sys_password_set'],
                         ['Neu-test-only-22'])

    def test_other_entry_drops_the_reveal(self):
        self.load(self.a)
        self.tick()
        self.answer()
        self.load(self.b)
        self.assertEqual((self.tab._pw_var.get(), len(self.tab._sys_pw_reveal.hold)), (REDACTED, 0))

    def test_answer_for_another_entry_dropped(self):
        self.load(self.a)
        self.tick()
        self.load(self.b)
        self.answer()
        self.assertEqual(self.tab._pw_var.get(), REDACTED)

    def test_step_up_opens_the_dialog_and_asks_again(self):
        self.load(self.a)
        self.tick()
        with mock.patch('gui.gui_classes.step_up_dialog.StepUpDialog') as dlg:
            self.answer(False, 'StepUpRequired: password again', None)
        self.assertEqual(self.tab._show_pw_var.get(), False)
        retry = dlg.call_args[0][2]
        retry()
        self.assertEqual(len(self.client.revealed), 2)
        self.assertEqual(self.client.revealed[-1][2], True)


class TestBelowAdmin(_Tab):
    """ R71 (KOORDINATION, WEB>GUI-8 a): below admin the core refuses reveal - the tab offers no "show" """
    ROLE = 'operator'

    def test_no_show_box_and_never_asked(self):
        self.load(self.a)
        self.assertIsNone(self.tab._show_pw_box)
        self.assertEqual(self.tab._pw_var.get(), REDACTED)
        self.tick()                                                  # even if something ticks it
        self.assertEqual(self.client.revealed, [])

    def test_viewer_too(self):
        from gui.guiMain import ui_access
        self.client.role = 'viewer'
        self.assertFalse(ui_access.may_reveal(self.gui))
        self.client.role = 'admin'
        self.assertTrue(ui_access.may_reveal(self.gui))


class TestLocal(_Tab):
    ORIGIN = 'local'
    ROLE = 'operator'                   # locally the role does not matter: nothing is masked

    def test_local_keeps_the_box(self):
        self.assertIsNotNone(self.tab._show_pw_box)

    def test_a_local_password_like_the_mark_is_not_revealed(self):
        self.facade.shown = REDACTED                                  # a (weak) local password '***'
        self.load(self.a)
        self.tick()
        self.assertEqual(self.client.revealed, [])

    def test_show_only_unmasks(self):
        self.load(self.a)
        self.assertEqual(self.tab._pw_var.get(), PW)
        self.tick()
        self.assertEqual((self.client.revealed, self.tab.pw_entry.cget('show')), ([], ''))


if __name__ == '__main__':
    unittest.main()
