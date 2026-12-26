import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R68 (user, KOORDINATION): "Really quit PoPT?" before the main window closes - the window's X, the menu Quit and
every shortcut call quit_popt, which asks (gui/guiMain/quit_ask.py); No keeps PoPT open, Yes closes. Never asked:
the stop signal (check_stop_request), a closing already under way (_quit), the setting gui_cfg_ask_quit off
(Settings > General, default on). The text names the active connections from the snapshot the window read last
(no query); a GUI over the network closes only itself and says so. Tk-free (stand-ins for the window).
Counter-check: on the base quit_popt closed without asking."""
import unittest
from types import SimpleNamespace
from unittest import mock

from core.ui_port.client import UiClient
from fnc.str_fnc import get_strTab
from gui.guiMain import guiMain as gm, quit_ask, ui_access
from gui.settings import general_model as model
from log_assert import assert_no_logs

Main = gm.PoPT_GUI_Main
KEYS = ('cfg_gen_ask_quit', 'quit_ask_title', 'quit_ask_text', 'quit_ask_conns', 'quit_ask_remote_title',
        'quit_ask_remote_text', 'quit_ask_remote_conns')


class Client(UiClient):
    origin = 'local'

    def __init__(self, channels=None):
        self.queried = []
        if channels is not None:
            self._gui_snapshots = {'channels': (3, channels)}

    def query(self, name, /, **args):
        self.queried.append(name)
        raise AssertionError(f'the question must not ask the core ({name})')


class Base(unittest.TestCase):
    def setUp(self):
        self.cfg = {}
        for name, value in (('load_guiPARM_main', lambda: dict(self.cfg)), ('get_guiCFG_language', lambda: 1)):
            p = mock.patch.object(quit_ask.POPT_CFG, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.asked = []
        self.answer = True

    def ask(self, title, text, parent):
        self.asked.append((title, text, parent))
        return self.answer

    def main(self, client=None):
        win = Main.__new__(Main)
        win._quit, win.main_win, win.ui_client, win._logTag = False, 'MAIN', client or Client(), 'GUI: '
        win._destroy_win = mock.Mock()
        return win


class TestQuitPopt(Base):
    def quit(self, win):
        with mock.patch.object(quit_ask, '_askyesno', self.ask):
            win.quit_popt()

    def test_no_keeps_popt_open(self):
        self.answer = False
        win = self.main()
        self.quit(win)
        win._destroy_win.assert_not_called()
        self.assertEqual(len(self.asked), 1)
        self.assertEqual(self.asked[0][:2], ('Quit PoPT', 'Really quit PoPT?'))
        self.assertEqual(self.asked[0][2], 'MAIN')

    def test_yes_closes(self):
        win = self.main()
        self.quit(win)
        win._destroy_win.assert_called_once_with()

    def test_stop_signal_never_asks(self):
        win = self.main()
        win._stop_request = SimpleNamespace(is_set=lambda: True, reason='SIGTERM')
        with mock.patch.object(quit_ask, '_askyesno', side_effect=AssertionError('asked')):
            self.assertTrue(win.check_stop_request())
        win._destroy_win.assert_called_once_with()

    def test_closing_under_way_not_asked_again(self):
        win = self.main()
        win._quit = True
        self.quit(win)
        self.assertEqual(self.asked, [])
        win._destroy_win.assert_called_once_with()          # returns at once there (already closing)

    def test_setting_off_closes_without_asking(self):
        self.cfg[model.ASK_QUIT_KEY] = False
        win = self.main()
        self.quit(win)
        self.assertEqual(self.asked, [])
        win._destroy_win.assert_called_once_with()

    def test_window_x_asks(self):
        with open(gm.__file__, encoding='utf-8') as f:
            text = f.read()
        self.assertIn('protocol("WM_DELETE_WINDOW", self.quit_popt)', text)
        self.assertNotIn('protocol("WM_DELETE_WINDOW", self._destroy_win)', text)

    def test_menu_and_shortcuts_go_through_quit_popt(self):
        with open('gui/guiMain/guiMain_Utilities.py', encoding='utf-8') as f:
            self.assertIn("'quit':                  self._root_cl.quit_popt", f.read())


class TestQuestion(Base):
    def test_active_connections_from_the_kept_snapshot(self):
        client = Client({1: {'call': 'MD2ABC'}, 4: {'call': 'MD3XYZ'}})
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.assertTrue(quit_ask.confirm_quit(self.main(client), self.ask))
        self.assertIn('Active connections: 2. They will be disconnected.', self.asked[0][1])
        self.assertEqual(client.queried, [])

    def test_no_connection_no_line(self):
        quit_ask.confirm_quit(self.main(Client({})), self.ask)
        self.assertNotIn('Active connections', self.asked[0][1])
        self.assertEqual(quit_ask.active_connections(self.main(Client())), 0)     # never read: 0, no query

    def test_remote_gui_closes_only_itself(self):
        client = Client({2: {}})
        client.origin = 'net'
        quit_ask.confirm_quit(self.main(client), self.ask)
        title, text, _parent = self.asked[0]
        self.assertEqual(title, 'Close remote GUI')
        self.assertIn('PoPT keeps running on the server', text)
        self.assertIn('Active connections: 1. They stay up.', text)
        self.assertNotIn('Quit PoPT', title)

    def test_without_client_local_text(self):
        win = self.main()
        win.ui_client = None
        quit_ask.confirm_quit(win, self.ask)
        self.assertEqual(self.asked[0][0], 'Quit PoPT')

    def test_dialog_error_does_not_keep_popt_open(self):
        def broken(*_a):
            raise RuntimeError('Tk going down')
        self.assertTrue(quit_ask.confirm_quit(self.main(), broken))

    def test_held_snapshot_never_asks(self):
        client = Client({1: {}})
        owner = SimpleNamespace(ui_client=client)
        with mock.patch.object(ui_access, 'client_of', lambda o: o.ui_client):
            self.assertEqual(ui_access.held_snapshot(owner, 'channels'), {1: {}})
            self.assertIsNone(ui_access.held_snapshot(owner, 'ports'))
        self.assertEqual(client.queried, [])

    def test_texts_in_the_gui_table(self):
        from cfg.string_tab_config import STR_TABLE_CONFIG
        from cfg.string_tab_mon import STR_TABLE_MON
        for key in KEYS[1:]:                # quit_ask_*: GUI texts, not the config transfer's cfg_ table
            self.assertIn(key, STR_TABLE_MON)
            self.assertNotIn(key, STR_TABLE_CONFIG)
        self.assertIn('cfg_gen_ask_quit', STR_TABLE_CONFIG)     # the settings field, used by the general tab

    def test_texts_in_all_languages(self):
        for key in KEYS:
            texts = [get_strTab(key, lang) for lang in range(11)]
            self.assertTrue(all(t and t != key for t in texts), key)
            self.assertEqual(len(set(texts[2:])), 9, key)          # nine own translations, not DE/EN copies
        for key in ('quit_ask_conns', 'quit_ask_remote_conns'):
            for lang in range(11):
                self.assertIn('3', get_strTab(key, lang).format(n=3), (key, lang))


class TestSetting(unittest.TestCase):
    def test_default_on(self):
        from cfg.default_config import getNew_maniGUI_parm
        self.assertIs(getNew_maniGUI_parm().get(model.ASK_QUIT_KEY), True)
        self.assertIs(model.form_from_cfg({}, {}, {})['ask_quit'], True)

    def test_form_collect_changed(self):
        from cfg.default_config import getNew_maniGUI_parm
        cfg = getNew_maniGUI_parm()
        cfg.pop(model.ASK_QUIT_KEY)                     # a config of before R68: missing = on
        same = model.collect(model.form_from_cfg(cfg, {}, {}), cfg, {}, {})[0]
        self.assertNotIn('gui', model.changed_parts(same, cfg, {}, {}))      # no change
        form = model.form_from_cfg(cfg, {}, {})
        form['ask_quit'] = False
        result, errors = model.collect(form, cfg, {}, {})
        self.assertEqual(errors, [])
        self.assertIs(result['gui'][model.ASK_QUIT_KEY], False)
        self.assertIn('gui', model.changed_parts(result, cfg, {}, {}))

    def test_remote_form_keeps_the_stored_value(self):
        form = model.form_from_cfg({model.ASK_QUIT_KEY: False}, {}, {})
        form.pop('ask_quit')
        result = model.collect(form, {model.ASK_QUIT_KEY: False}, {}, {})[0]
        self.assertIs(result['gui'][model.ASK_QUIT_KEY], False)

    def test_schema_knows_it(self):
        from cfg.schema import gui as schema_gui
        with open(schema_gui.__file__, encoding='utf-8') as f:
            self.assertIn("_bool('gui_cfg_ask_quit', 'gui'", f.read())


if __name__ == '__main__':
    unittest.main()
