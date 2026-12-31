"""P149 (R83, user finding): 'In User-DB anzeigen' on a call without User-DB entry opened the User-DB with the entry
chosen last (APRS messages, conversation list). User decision: the line is greyed when the call has no entry - in
EVERY call menu. The check never waits (gui/UserDB/userdb_known.py: a cache of the main window, userdb.stations over
core_query_async); unknown or no answer (a remote operator: userdb.* stays local for him) = greyed. Locally and in a
remote GUI the same code: the answer decides. The User-DB window itself shows an empty form and a hint for a call
without entry (the second guard; fit: test_gui_userdb_unknown_fit_p149_r83).
Counter-check on the head: red (no userdb_known). Calls invented (MD<n>xxx)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import ast
import os
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from gui.UserDB import userdb_known as uk
from gui.gui_classes import call_menu
from gui.gui_classes.row_menu_model import resolve

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KNOWN, UNKNOWN = 'MD2ABC', 'MD9ZZZ'


class Core:
    """ core_query_async of ui_access: answers kept until answer(), as the collector delivers them later """

    def __init__(self, entries=(KNOWN,), refuse=False):
        self.entries, self.refuse = set(entries), refuse
        self.asked, self.waiting = [], []

    def __call__(self, owner, name, done, **args):
        assert name == 'userdb.stations', name
        self.asked.append(list(args['calls']))
        self.waiting.append((done, list(args['calls'])))
        return len(self.asked)

    def answer(self):
        while self.waiting:
            done, calls = self.waiting.pop(0)
            if self.refuse:
                done(False, 'Refused: local only', None)
            else:
                done(True, '', {c: {'name': '', 'typ': '', 'dist': None} for c in calls if c in self.entries})


class Base(unittest.TestCase):
    def setUp(self):
        self.main = NS()
        self.core = Core()
        p = mock.patch('gui.guiMain.ui_access.core_query_async', self.core)
        p.start()
        self.addCleanup(p.stop)
        m = mock.patch('gui.guiMain.ui_access.main_of', lambda owner: self.main)
        m.start()
        self.addCleanup(m.stop)
        self.t = [1000.0]
        self.clock = lambda: self.t[0]
        self.addCleanup(uk._LISTENERS.clear)

    def known(self, call):
        return uk.known(self.main, call, clock=self.clock)


class TestKnown(Base):
    def test_unknown_until_the_answer_then_known(self):
        heard = []
        uk.on_answer(lambda: heard.append(1))
        self.assertFalse(self.known(KNOWN))                 # asked, not answered: greyed, no waiting
        self.assertFalse(self.known(KNOWN))
        self.assertEqual(self.core.asked, [[KNOWN]])        # asked once
        self.core.answer()
        self.assertTrue(self.known(KNOWN))
        self.assertEqual(heard, [1])                        # an open menu draws again

    def test_a_call_without_entry_stays_grey(self):
        self.known(UNKNOWN)
        self.core.answer()
        self.assertFalse(self.known(UNKNOWN))

    def test_ssid_finds_the_base_entry(self):
        self.known(KNOWN + '-7')
        self.assertEqual(self.core.asked, [[KNOWN + '-7', KNOWN]])
        self.core.answer()
        self.assertTrue(self.known(KNOWN + '-7'))

    def test_shown_forms(self):
        self.known('ALIAS:md2abc *')
        self.assertEqual(self.core.asked, [[KNOWN]])
        self.assertFalse(self.known(''))
        self.assertFalse(self.known(None))

    def test_refused_or_no_client_is_grey(self):
        self.core.refuse = True
        self.known(KNOWN)
        self.core.answer()
        self.assertFalse(self.known(KNOWN))
        with mock.patch('gui.guiMain.ui_access.core_query_async', lambda *a, **k: 0):
            self.assertFalse(uk.known(NS(), 'MD2DEF', clock=self.clock))

    def test_old_answer_asked_again_and_forget(self):
        self.known(KNOWN)
        self.core.answer()
        self.t[0] += uk.MAX_AGE_S + 1
        self.assertTrue(self.known(KNOWN))                  # the old answer until the new one came
        self.assertEqual(len(self.core.asked), 2)
        self.core.entries.clear()                           # deleted meanwhile
        self.core.answer()
        self.assertFalse(self.known(KNOWN))
        self.core.entries.add(KNOWN)
        uk.forget(self.main)
        self.known(KNOWN)
        self.core.answer()
        self.assertTrue(self.known(KNOWN))


class TestMenus(Base):
    """ every form of the call menus greys the line until / unless the call is known """

    def line(self, entries, values):
        lines = [ln for ln in resolve(entries, values, lambda k: k) if ln[1] == 'rm_open_userdb']
        self.assertEqual(len(lines), 1, lines)
        return lines[0][2]

    def both(self, entries, column):
        self.assertFalse(self.line(entries, {column: UNKNOWN}))
        self.assertFalse(self.line(entries, {column: KNOWN}))       # not answered yet
        self.core.answer()
        self.assertFalse(self.line(entries, {column: UNKNOWN}))
        self.assertTrue(self.line(entries, {column: KNOWN}))

    def test_row_menu_entry(self):
        from gui.gui_classes.guiCL_row_menu import userdb_entry
        self.both([userdb_entry(self.main, 'call')], 'call')

    def test_aprs_tables(self):
        from gui.aprs.aprs_row_actions import call_entries
        with mock.patch('gui.aprs.aprs_row_actions.has_position', return_value=False):
            self.both(call_entries(self.main, 'call'), 'call')

    def test_call_menu_rows(self):
        self.both(call_menu.call_entries(self.main, 'call'), 'call')

    def test_call_menu_tree_and_object(self):
        entries = call_menu.tree_entries(self.main, lambda iid: iid, 'call', actions=('userdb',))
        self.assertFalse(entries[0][3]({'call': KNOWN}))
        self.core.answer()
        self.assertTrue(entries[0][3]({'call': KNOWN}))
        self.assertFalse(entries[0][3]({'call': UNKNOWN}))
        self.assertIsNotNone(call_menu.call_items(self.main, KNOWN, ('userdb',))[0][2])
        self.assertIsNone(call_menu.call_items(self.main, UNKNOWN, ('userdb',))[0][2])

    def test_security_tables(self):
        from gui.security import row_menus
        win = NS(_gui_root=self.main)
        ent = row_menus.open_userdb(win, tree=None)
        self.assertFalse(ent[3]({'call': KNOWN}))
        self.core.answer()
        self.assertTrue(ent[3]({'call': KNOWN}))
        self.assertFalse(ent[3]({'call': UNKNOWN}))


class TestEveryMenu(unittest.TestCase):
    """ inventory: no 'In User-DB anzeigen' line of a menu without the check (a new table turns this red) """
    ALLOWED = {('gui/gui_classes/guiCL_row_menu.py', 'userdb_entry'), ('gui/aprs/aprs_row_actions.py', 'call_entries'),
               ('gui/gui_classes/call_menu.py', 'call_entries'), ('gui/gui_classes/call_menu.py', 'tree_entries'),
               ('gui/gui_classes/call_menu.py', 'call_items'), ('gui/security/row_menus.py', 'open_userdb')}

    def test_every_line_checks_the_entry(self):
        found = set()
        for folder, _dirs, files in os.walk(os.path.join(ROOT, 'gui')):
            for name in files:
                if not name.endswith('.py'):
                    continue
                path = os.path.join(folder, name)
                rel = os.path.relpath(path, ROOT).replace(os.sep, '/')
                with open(path, encoding='utf-8') as f:
                    src = f.read()
                if 'rm_open_userdb' not in src and "KEYS[action]" not in src:
                    continue
                tree = ast.parse(src)
                for fnc in ast.walk(tree):
                    if not isinstance(fnc, (ast.FunctionDef, ast.Lambda)):
                        continue
                    for node in ast.walk(fnc):
                        if isinstance(node, ast.Constant) and node.value == 'rm_open_userdb' and \
                                isinstance(fnc, ast.FunctionDef):
                            found.add((rel, fnc.name))
        self.assertTrue(found)
        self.assertEqual(set(), {f for f in found if f not in self.ALLOWED}, 'a menu line without the P149 check')


class TestUserDbWindowRule(unittest.TestCase):
    """ the window's own guard without Tk: a call without entry -> empty form and hint (fit test: real window) """

    def test_unknown_call_cleans_the_form(self):
        from gui.UserDB.guiUserDB import UserDB
        calls = []
        win = NS(_user_db=NS(keys=lambda: [KNOWN], get_entry=lambda key: NS(call_str=key)),
                 _clean_ent=lambda: calls.append('clean'), _show_unknown_call=lambda c: calls.append(c),
                 _set_var_to_ent=lambda: calls.append('set'), current_ent=NS(call_str='MD2OLD'))
        UserDB._select_entry_fm_key(win, UNKNOWN)
        self.assertEqual(calls, ['clean', UNKNOWN])
        calls.clear()
        UserDB._select_entry_fm_key(win, KNOWN + '-3')
        self.assertEqual((calls, win.current_ent.call_str), (['set'], KNOWN))


if __name__ == '__main__':
    unittest.main()
