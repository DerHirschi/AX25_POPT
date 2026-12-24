"""User-DB window: OK saves like 'Save' (rights tab, PRP tab, fields, file) - CLEANUP>USERDB-5 MUSS,
SECURITY>USERDB-18; a typo in the AXIP port keeps the stored port (SOLL). Logic only, no Tk window; calls
invented (MD<n>xxx)."""
import unittest
from types import SimpleNamespace
from unittest import mock


class _Var:
    def __init__(self, value=''):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class _Tab:
    """ stand-in of the rights tab: save() takes the 'blocked' tick into the entry, like GUI_PRP_Rights """

    def __init__(self, win, att=None):
        self.win, self.att, self.saved = win, att, 0

    def save(self):
        self.saved += 1
        if self.att:
            setattr(self.win.current_ent, self.att, True)


def _window():
    from gui.UserDB import guiUserDB
    win = guiUserDB.UserDB.__new__(guiUserDB.UserDB)
    win.current_ent = SimpleNamespace(call_str='MD2XYZ', blocked=False, AXIP=('192.0.2.7', 10093))
    win._rights_tab = _Tab(win, 'blocked')
    win._prp_tab = _Tab(win)
    win._user_db = mock.MagicMock()
    # Fern-S2 order 7: commands answer through a callback (job_done); here at once, ok
    win._user_db.call.side_effect = lambda name, done=None, **_k: done(True, '') if done else None
    win._user_db.save_blocked.return_value = False
    win._root_win = mock.MagicMock()
    win._save_vars = mock.MagicMock(side_effect=lambda done=None: done(True, '') if done else None)
    win.destroy_win = mock.MagicMock()
    win._quit = False
    return win


class OkSavesTest(unittest.TestCase):
    def test_ok_saves_rights_prp_fields_and_file(self):
        win = _window()
        win._ok_btn_cmd()
        self.assertTrue(win.current_ent.blocked)
        self.assertEqual((1, 1), (win._rights_tab.saved, win._prp_tab.saved))
        win._save_vars.assert_called_once()
        self.assertEqual([(c.args[0], c.kwargs) for c in win._user_db.call.call_args_list],
                         [('save', {'distances': False})])                 # the file after the fields
        win.destroy_win.assert_called_once_with()
        win._root_win.sysMsg_to_monitor.assert_called_once()

    def test_save_button_same_path(self):
        win = _window()
        for name in ('_update_map', '_draw_connection', '_reload_entry', '_getTabStr'):
            setattr(win, name, mock.MagicMock(return_value='{}'))
        win._save_btn_cmd()
        self.assertTrue(win.current_ent.blocked)
        self.assertEqual((1, 1), (win._rights_tab.saved, win._prp_tab.saved))
        self.assertEqual([(c.args[0], c.kwargs) for c in win._user_db.call.call_args_list],
                         [('save', {'distances': True})])                  # Save computes every distance
        win._reload_entry.assert_called_once_with('MD2XYZ')                 # shown again as the core has it


class AxipPortTest(unittest.TestCase):
    def _port(self, text):
        win = _window()
        win._axip_port_var = _Var(text)
        return win, win._axip_port_from_var()

    def test_valid_and_empty(self):
        self.assertEqual(8093, self._port('8093')[1])
        self.assertEqual(8093, self._port(' 8093 ')[1])
        self.assertEqual(0, self._port('')[1])

    def test_typo_keeps_stored_port(self):
        from cfg.logger_config import logger
        for text in ('8093x', '70000', '-1'):
            with self.assertLogs(logger, level='WARNING'):
                win, port = self._port(text)
            self.assertEqual(10093, port, text)
            self.assertEqual('10093', win._axip_port_var.get())


if __name__ == '__main__':
    unittest.main()
