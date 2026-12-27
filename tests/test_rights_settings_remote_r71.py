import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""DEV-Rechte R71 #6 (PRIO 98, settings pages from afar): never a silent loss of a save.

* the settings window: a refused area or command is said in a warning with the core's reason, not only as a
  monitor line (guiSettingsMain._after_saved / refused_text / _say_refused);
* the user DB entry: userdb.entry_set refused at once (own account or last admin from afar: core_only) calls
  done(False, ...) - before, done never came and the fields counted as sent; refused later: the fields count
  as changed again;
* the strings of both messages in every language.
Calls invented (MD<n>xxx); no Tk window, nothing is written to data/.
"""
import unittest
from unittest import mock

from cfg import string_tab
from gui.settings.guiSettingsMain import SettingsMain
from gui.UserDB import userdb_access
from gui.UserDB.userdb_access import EntryView, UserDbAccess


class TestRefusedText(unittest.TestCase):

    def test_one_line_per_area_with_reason(self):
        failed = [('web', 'refused: core_only - from the core computer only'),
                  ('printer_cfg', 'refused: remote_system is off'), ('web', 'again'),
                  ('beacon_tasks', 'result unknown: no answer')]
        text = SettingsMain.refused_text(failed, unknown=['beacon_tasks'])
        self.assertEqual(text.split('\n'), ['web: refused: core_only - from the core computer only',
                                            'printer_cfg: refused: remote_system is off'])

    def test_bounded(self):
        failed = [(f'area{i}', 'x ' * 500) for i in range(20)]
        lines = SettingsMain.refused_text(failed).split('\n')
        self.assertEqual(len(lines), SettingsMain.REFUSED_LINES + 1)
        self.assertEqual(lines[-1], '+ 8')
        self.assertLessEqual(max(len(line) for line in lines), SettingsMain.REFUSED_REASON + 10)

    def test_after_saved_warns(self):
        win = mock.Mock(_lang=0, winfo_exists=lambda: True)
        with mock.patch.object(SettingsMain, '_say_refused') as say:
            SettingsMain._after_saved(win, [('web', 'refused: core_only')], False, False)
        say.assert_called_once()
        win._root_win.sysMsg_to_monitor.assert_called_once()        # the monitor line stays
        with mock.patch.object(SettingsMain, '_say_refused') as say:
            SettingsMain._after_saved(win, [], False, False)
        say.assert_not_called()

    def test_say_refused_parent(self):
        win = mock.Mock(_lang=0)
        with mock.patch('gui.settings.guiSettingsMain.messagebox') as box:
            SettingsMain._say_refused(win, [('web', 'refused')], [], alive=False)
        _title, text = box.showwarning.call_args[0]
        self.assertIn('web: refused', text)
        self.assertIs(box.showwarning.call_args[1]['parent'], win._root_win.main_win)


class TestUserDbEntryRefused(unittest.TestCase):

    def entry(self):
        entry = EntryView({'call_str': 'MD2BBB', 'Name': 'old', 'sys_pw_set': False, 'bbs_pw_set': False})
        entry.Name = 'new'
        return entry

    def test_refused_at_once_calls_done(self):
        entry, got = self.entry(), []
        with mock.patch.object(userdb_access, 'core_call_then', return_value=0), \
                mock.patch.object(userdb_access, '_kept', return_value=None):
            job = UserDbAccess(mock.Mock()).flush(entry, lambda ok, error: got.append((ok, error)))
        self.assertEqual(job, 0)
        self.assertEqual(got, [(False, userdb_access.NOT_SENT)])
        self.assertEqual(entry.changed(), {'Name': 'new'}, 'not stored: sent again with the next save')

    def test_refused_later_counts_as_changed(self):
        entry, got, kept = self.entry(), [], {}

        def call_then(_owner, _name, done, **_args):
            kept['done'] = done
            return 7
        with mock.patch.object(userdb_access, 'core_call_then', side_effect=call_then), \
                mock.patch.object(userdb_access, '_kept', return_value=None):
            UserDbAccess(mock.Mock()).flush(entry, lambda ok, error: got.append((ok, error)))
        self.assertEqual(entry.changed(), {}, 'sent: shown as the new state while it runs')
        kept['done'](False, 'refused: core_only')
        self.assertEqual(got, [(False, 'refused: core_only')])
        self.assertEqual(entry.changed(), {'Name': 'new'})

    def test_stored(self):
        entry, kept = self.entry(), {}
        with mock.patch.object(userdb_access, 'core_call_then',
                               side_effect=lambda _o, _n, done, **_a: kept.setdefault('done', done) and 3), \
                mock.patch.object(userdb_access, '_kept', return_value=None):
            UserDbAccess(mock.Mock()).flush(entry, None)
        kept['done'](True, '')
        self.assertEqual(entry.changed(), {})


class TestStrings(unittest.TestCase):

    def test_every_language(self):
        for key, args in (('cfg_settings_refused', 1), ('userdb_entry_not_saved', 2)):
            values = string_tab.STR_TABLE[key]
            self.assertEqual(len(values), 11, key)
            for text in values:
                self.assertEqual(text.count('{}'), args, (key, text))


if __name__ == '__main__':
    unittest.main()
