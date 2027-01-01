import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
E12.58 follow-up (KOORDINATION, R83): the core refuses a block of an own call (userdb.entry_set, job_done error
userdb_own_call_block). The window sent 'blocked' again with every save and lost Name, QTH ... - now the rest goes
again at once without 'blocked' and the window says it in its language; the rights tab greys the box out for an own
call (userdb.access own_call). --block / --rights-block: an unreadable station config refuses (fail closed). Fakes
only, calls invented (MD<n>xxx).
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from UserDB.userdb_fields import OWN_CALL_BLOCK


class FlushTest(unittest.TestCase):
    def make(self, answers):
        from gui.UserDB.userdb_access import EntryView, UserDbAccess
        access = UserDbAccess(owner=None)
        self.sent = []

        def send(name, done, **args):
            self.sent.append(args['fields'])
            ok, error = answers.pop(0)
            done(ok, error)
            return 1
        access._send = send
        entry = EntryView({'call_str': 'MD1OWN', 'Name': 'Alt', 'QTH': 'Ort', 'blocked': False})
        return access, entry

    def test_refused_block_sends_the_rest_again(self):
        access, entry = self.make([(False, OWN_CALL_BLOCK), (True, '')])
        entry.Name, entry.blocked = 'Neu', True
        got = []
        access.flush(entry, lambda ok, error='': got.append((ok, error)))
        self.assertEqual(self.sent, [{'Name': 'Neu', 'blocked': True}, {'Name': 'Neu'}])
        self.assertEqual(got, [(False, OWN_CALL_BLOCK)])        # the window says it once
        self.assertFalse(entry.blocked)
        self.assertEqual(entry.changed(), {})                    # nothing left to send: no loop
        access.flush(entry)
        self.assertEqual(len(self.sent), 2)

    def test_only_blocked_changed(self):
        access, entry = self.make([(False, OWN_CALL_BLOCK)])
        entry.blocked = True
        got = []
        access.flush(entry, lambda ok, error='': got.append((ok, error)))
        self.assertEqual(self.sent, [{'blocked': True}])
        self.assertEqual(got, [(False, OWN_CALL_BLOCK)])
        self.assertEqual(entry.changed(), {})

    def test_other_errors_as_before(self):
        access, entry = self.make([(False, 'no connection')])
        entry.Name = 'Neu'
        got = []
        access.flush(entry, lambda ok, error='': got.append((ok, error)))
        self.assertEqual(got, [(False, 'no connection')])
        self.assertEqual(entry.changed(), {'Name': 'Neu'})       # R71 #6: sent again next time

    def test_text_in_every_language(self):
        from cfg.string_tab_rights import STR_TABLE_RIGHTS
        texts = STR_TABLE_RIGHTS[OWN_CALL_BLOCK]
        self.assertEqual(len(texts), 11)
        self.assertEqual(len(set(texts)), 11)
        for text in texts:
            self.assertEqual(text.count('{}'), 1, text)
            self.assertIn('MD1OWN', text.format('MD1OWN'))


class RightsTabTest(unittest.TestCase):
    def setUp(self):
        from test_gui_userdb_rights_tab import RightsTabTest as Base
        Base.setUp(self)
        self.access = {}
        orig = self.gui.user_db.access
        self.gui.user_db.access = lambda call: dict(orig(call), **self.access)

    def load(self, entry):
        self.gui.current_ent = entry
        self.tab._load_current()

    def state(self):
        return str(self.tab._blocked_check.cget('state'))

    def test_own_call_greyed_out(self):
        self.access = {'own_call': True}
        self.load(self.base)
        self.assertEqual(self.state(), 'disabled')
        self.base.blocked = True                    # an old block: can still be lifted
        self.load(self.base)
        self.assertEqual(self.state(), 'normal')
        self.base.blocked = False
        self.access = {'own_call': False}
        self.load(self.base)
        self.assertEqual(self.state(), 'normal')
        self.access = {}                             # older core: as before
        self.load(self.base)
        self.assertEqual(self.state(), 'normal')


class ConsoleTest(unittest.TestCase):
    def test_unknown_own_calls_refuse_the_block(self):
        from cfg.popt_config import POPT_CFG
        from core import console_rights as C
        with mock.patch.object(POPT_CFG, 'get_stat_CFG_keys', side_effect=RuntimeError('cfg')), \
                self.assertLogs('PoPT', 'WARNING'):
            self.assertIsNone(C._own_calls())
            self.assertIn('own call', C.set_block('MD2XYZ', True, user_db=SimpleNamespace()))
        out = []
        with mock.patch.object(POPT_CFG, 'get_stat_CFG_keys', side_effect=RuntimeError('cfg')), \
                self.assertLogs('PoPT', 'WARNING'):
            rc = C.run_rights_block('MD2XYZ', 'add', out=out.append, cfg=SimpleNamespace())
        self.assertEqual(rc, C.EXIT_ERROR)
        self.assertIn('not known', out[-1])

    def test_known_own_calls(self):
        from cfg.popt_config import POPT_CFG
        from core import console_rights as C
        with mock.patch.object(POPT_CFG, 'get_stat_CFG_keys', return_value=['MD1OWN-2']):
            self.assertEqual(C._own_calls(), {'MD1OWN'})
            self.assertIn('own call', C.set_block('MD1OWN-5', True, user_db=SimpleNamespace()))


class PrivateTest(unittest.TestCase):
    def test_no_checked_parameter(self):
        import inspect
        from ax25.ax25_ft import ft_udb
        self.assertNotIn('checked', inspect.signature(ft_udb.set_private).parameters)
        sec = mock.Mock()
        with mock.patch('core.security.get_security', return_value=sec):
            ft_udb._audit('MD1ABC', False, 'ok')
        self.assertEqual(sec.audit.call_args.kwargs, {'call': 'MD1ABC', 'on': False, 'result': 'ok'})


if __name__ == '__main__':
    unittest.main()
