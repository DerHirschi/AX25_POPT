import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""Lücken-Audit R42 A23: the rights block list glb_rights['block_list'] has its field in the rights level editor
again ("Rechte-Sperre"), apart from the AX.25 call block list of Security > Calls; both texts name the other
(KOORDINATION>GUI-2-8, RECHTE>GUI-2-3, SECURITY>GUI-2-9). Valid calls only, never an own call, every change
into the security audit. Calls are invented (MD<n>xxx)."""
import unittest
from types import SimpleNamespace
from tkinter import ttk
from unittest import mock

from rights_rle_facade import RleFacade
from test_gui_ap9b_windows import _Case

from cfg.constant import LANG_IND
from gui import rights_block_list as rbl

OWN = ['MD1OWN', 'MD1OWN-7']
THEMES = ('default', 'clam', 'alt', 'classic')     # built in; awdark/awlight need data/ (not on the test hosts)


class TestModel(unittest.TestCase):

    def test_parse(self):
        calls, invalid, own = rbl.parse('md2abc, MD3DEF-5;md2abc  Ä1X, MD1OWN-3 , ,x-1-2', OWN)
        self.assertEqual(calls, ['MD2ABC', 'MD3DEF-5'])
        self.assertEqual(invalid, ['Ä1X', 'x-1-2'])
        self.assertEqual(own, ['MD1OWN-3'])         # every SSID of an own call

    def test_text_and_diff(self):
        self.assertEqual(rbl.as_text(['md2abc', 'MD3DEF']), 'MD2ABC, MD3DEF')
        self.assertEqual(rbl.diff(['MD2ABC', 'MD3DEF'], ['MD3DEF', 'MD4GHI']), (['MD4GHI'], ['MD2ABC']))

    def test_no_audit_here_any_more(self):
        """ R63: the audit is the core command's (rights.block_list_set); the GUI module reaches no core.security """
        self.assertFalse(hasattr(rbl, 'audit_change'))
        with open(rbl.__file__, encoding='utf-8') as f:
            self.assertNotIn('core.security', f.read())

    def test_counter_check_the_list_blocks(self):
        """ Gegenprobe: what the field saves blocks the station (blocked_reason), the emptied field no more """
        from UserDB.rights_manager import blocked_reason
        db = mock.Mock(get_entry=mock.Mock(return_value=None))
        calls, _bad, _own = rbl.parse('MD2ABC', OWN)
        self.assertEqual(blocked_reason('MD2ABC-9', db, {'block_list': calls}), 'block_list')
        calls, _bad, _own = rbl.parse('', OWN)
        self.assertEqual(blocked_reason('MD2ABC-9', db, {'block_list': calls}), '')

    def test_texts_in_every_language_and_naming_each_other(self):
        from cfg.string_tab import STR_TABLE
        for key in ('rights_block_list', 'rights_block_list_hint', 'rights_block_list_bad', 'rights_block_list_own',
                    'sec_calls_intro_rights'):
            self.assertEqual(len(STR_TABLE[key]), len(LANG_IND), key)
            self.assertTrue(all(STR_TABLE[key]), key)
            self.assertEqual(len(set(STR_TABLE[key][2:])), 9, key)          # translated, not EN nine times
        for lang in range(len(LANG_IND)):
            self.assertIn('AX.25', STR_TABLE['rights_block_list_hint'][lang])    # the editor names Security
            self.assertIn('PRP', STR_TABLE['sec_calls_intro_rights'][lang])      # Security names the editor


class _EditorCase(_Case):
    GLB = {'default_level': 'basic', 'remote_access_allowed': True, 'block_list': ['MD2ABC'], 'other': 1}

    def setUp(self):
        super().setUp()
        self.gui_root.style_name = 'default'
        from cfg.popt_config import POPT_CFG
        from cfg.default_config import getNew_RightLevelTab
        # Fern-S2: the window writes over the facade (tests/rights_rle_facade.py), glb_rights is in its config
        self.facade = RleFacade(getNew_RightLevelTab(), self.GLB, own_calls=OWN).install(self, self.gui_root)
        self.lang = 0
        # R62b: the window sends rights.block_list_set; the core's command saves into the config double here and
        # audits through the security system of the fake core
        import UserDB.rights_ui_port as rup
        self.audit = mock.Mock()
        self.facade.core.get_security = lambda: SimpleNamespace(audit=self.audit)
        self.facade.cfg.set_global_rights = lambda glb: self.facade.cfg.put('glb_rights', glb)   # the restore

        def store(cfg, glb):
            cfg.put('glb_rights', glb)
            return ''
        patches = [
            mock.patch.object(POPT_CFG, 'get_guiCFG_language', side_effect=lambda: self.lang),   # texts
            mock.patch.object(rup, '_popt_cfg', return_value=self.facade.cfg),
            mock.patch.object(rup, '_store_glb', side_effect=store),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        # R63: an error dialog is modal - in a test nobody closes it and the run hangs; here it is recorded
        self.errors = []
        p = mock.patch('gui.guiRightLevelEditor.messagebox.showerror',
                       side_effect=lambda _title, text, **_k: self.errors.append(text))
        p.start()
        self.addCleanup(p.stop)

    @property
    def glb(self):
        """ glb_rights as the core has them now """
        return self.facade.cfg.data['glb_rights']

    def pump(self, win):
        self.facade.pump(win)

    def tearDown(self):
        self.tm.destroy_win()
        super().tearDown()
        self.assertEqual(self.errors, [], 'error dialog shown')

    def open(self):
        self.tm.open_window('right_level_editor')
        return self.tm.right_level_win


class TestEditorField(_EditorCase):

    def test_field_shows_the_list_and_saves_on_leave(self):
        win = self.open()
        self.assertEqual(win.block_list_var.get(), 'MD2ABC')
        win.block_list_var.set('md2abc, md4ghi, nonsense!, MD1OWN-1')
        win._save_block_list()
        self.pump(win)
        self.assertEqual(self.glb['block_list'], ['MD2ABC', 'MD4GHI'])
        self.assertEqual(self.glb['other'], 1)                      # the rest of glb_rights stays
        self.assertEqual(win.block_list_var.get(), 'MD2ABC, MD4GHI')
        hint = win._block_hint.cget('text')
        self.assertIn('NONSENSE!', hint.upper())
        self.assertIn('MD1OWN-1', hint)
        self.audit.assert_called_once_with('rights', 'block_list_set', added=['MD4GHI'], removed=[])

    def test_no_change_no_save_no_audit(self):
        win = self.open()
        versions = dict(self.facade.cfg.versions)
        win.block_list_var.set(' md2abc ')
        win._save_block_list()
        self.pump(win)
        self.assertEqual(self.facade.cfg.versions, versions)
        self.audit.assert_not_called()

    def test_return_and_focus_out_save(self):
        win = self.open()
        for seq in ('<Return>', '<FocusOut>'):
            self.assertTrue(win._block_entry.bind(seq), seq)

    def test_typed_calls_saved_when_closed_by_the_x(self):
        """ RECHTE>GUI-2-4: no FocusOut when the window is closed by its X """
        win = self.open()
        win.block_list_var.set('MD2ABC, MD4GHI')
        writer = win._writer
        win.tk.call(win.protocol('WM_DELETE_WINDOW'))
        self.pump(writer)                   # the write is answered after the window is gone
        self.assertEqual(self.glb['block_list'], ['MD2ABC', 'MD4GHI'])
        self.assertIsNone(self.tm.right_level_win)

    def test_typed_calls_saved_by_the_close_button(self):
        win = self.open()
        win.block_list_var.set('MD5JKL')
        writer = win._writer
        win.close()
        self.pump(writer)
        self.assertEqual(self.glb['block_list'], ['MD5JKL'])

    def test_other_global_rights_keep_the_list(self):
        win = self.open()
        win._save_glb_rights()
        self.pump(win)
        self.assertEqual(self.glb['block_list'], ['MD2ABC'])


class TestEditorBlockListCommand(_EditorCase):
    """ R62b (KOORDINATION, RECHTE-43): the list goes over rights.block_list_set; its answer is the list in force,
    so a following save of the other global rights does not write the list before back """

    def test_the_command_carries_the_list(self):
        win = self.open()
        sent = []
        call = win._writer._client.call
        with mock.patch.object(win._writer._client, 'call',
                               side_effect=lambda name, **a: sent.append((name, a)) or call(name, **a)):
            win.block_list_var.set('MD2ABC, MD4GHI')
            win._save_block_list()
        self.pump(win)
        self.assertEqual(sent, [('rights.block_list_set', {'calls': ['MD2ABC', 'MD4GHI']})])
        self.assertEqual(self.glb['block_list'], ['MD2ABC', 'MD4GHI'])

    def test_a_following_glb_save_keeps_the_new_list_while_the_mirror_is_behind(self):
        win = self.open()
        before = dict(win._cfg.global_rights)               # what the mirror read when the window opened
        win.block_list_var.set('MD2ABC, MD4GHI')
        win._save_block_list()
        self.pump(win)
        # the mirror has not learnt the change yet (another round of the core): it still answers the old list
        class Behind:
            def __init__(self, real):
                self._real = real

            def __getattr__(self, name):
                return before if name == 'global_rights' else getattr(self._real, name)
        with mock.patch.object(win, '_cfg', Behind(win._cfg)):
            self.assertEqual(win._glb_now()['block_list'], ['MD2ABC', 'MD4GHI'])
            win._remote_allowed_var.set(not win._remote_allowed_var.get())
            win._save_glb_rights()
            self.pump(win)
        self.assertEqual(self.glb['block_list'], ['MD2ABC', 'MD4GHI'])

    def test_a_refused_list_keeps_the_old_one(self):
        win = self.open()
        win.block_list_var.set('MD2ABC, MD4GHI')
        with mock.patch('UserDB.rights_ui_port._store_glb', return_value='disk full'), \
                mock.patch.object(win, '_show_error') as shown:
            win._save_block_list()
            self.pump(win)
        self.assertEqual(self.glb['block_list'], ['MD2ABC'])
        self.assertEqual(win._writer._overlay.get('glb_rights') or {}, {})
        shown.assert_called_once()


class TestEditorCloseWithAListAndOtherRights(_EditorCase):
    """ R63 (hang in the gui group, KOORDINATION): closing saves the typed list (rights.block_list_set) and the other
    global rights (cfg.set glb_rights) - the second went with the version from before the command and was stale:
    an error dialog on every close. The put of glb_rights waits for the command's answer now """

    def test_close_saves_both_without_an_error(self):
        import threading
        import time
        import UserDB.rights_ui_port as rup
        gate = threading.Event()

        def store(cfg, glb):            # the command (job thread) saves only after close() sent everything
            gate.wait(5)
            cfg.put('glb_rights', glb)
            return ''
        win = self.open()
        win.block_list_var.set('MD2ABC, MD4GHI')
        win._remote_allowed_var.set(False)
        writer = win._writer
        with mock.patch.object(rup, '_store_glb', side_effect=store):
            win.close()
            gate.set()
            end = time.monotonic() + 5      # the command first, then the window's cfg.set (the order of the hang)
            while self.glb['block_list'] != ['MD2ABC', 'MD4GHI'] and time.monotonic() < end:
                time.sleep(0.01)
            self.pump(writer)
        self.assertEqual(self.errors, [])
        self.assertEqual(self.glb['block_list'], ['MD2ABC', 'MD4GHI'])
        self.assertIs(self.glb['remote_access_allowed'], False)
        self.assertEqual(self.glb['other'], 1)

    def test_the_held_put_carries_the_list_of_the_answer(self):
        win = self.open()
        win.block_list_var.set('MD4GHI')
        win._save_block_list()
        self.assertTrue(win._writer._holds)                     # the command is open
        win._remote_allowed_var.set(False)
        win._save_glb_rights()                                  # built with the list before (MD2ABC)
        self.assertIn('glb_rights', win._writer._pending)
        self.pump(win)
        self.assertEqual(self.glb['block_list'], ['MD4GHI'])
        self.assertIs(self.glb['remote_access_allowed'], False)
        self.assertEqual(win._writer._holds, {})


class TestEditorFitsInEveryTheme(_EditorCase):
    """ the editor with the new field: no cut widget and no scroll bar at 1280x720 / 1536x810 room, 11 languages,
    built-in themes, 10 % wider fonts (the existing fit test measures the default theme only) """

    def test_fits(self):
        from gui.gui_classes import guiCL_fit as fit
        fit.scale_fonts(self.tk_root, 1.1)          # a new Tk root per test (_Case)
        style = ttk.Style(self.tk_root)
        self.facade.cfg.put('glb_rights', dict(self.glb, block_list=['MD2ABC-1', 'MD3DEF', 'MD4GHI-15', 'MD5JKL',
                                                                    'MD6MNO-2', 'MD7PQR']))
        bad = []
        for theme in [t for t in THEMES if t in style.theme_names()]:
            style.theme_use(theme)
            for lang in range(len(LANG_IND)):
                self.lang = lang
                self.facade.cfg.put('gui_main_parm', {'language': lang})       # the window title
                win = self.open()
                win._block_hint.configure(text=win._getTabStr('rights_block_list_own').format('MD1OWN-1') + ' ' +
                                          win._getTabStr('rights_block_list_bad').format('X, Y, Z'))
                win.update()
                bad += [(theme, lang, r) for r in fit.fit_report(win)]
                bad += [(theme, lang, r) for r in fit.scroll_report(win) if r['scrolls']]
                self.tm.destroy_win()
        self.assertEqual(bad, [])


if __name__ == '__main__':
    unittest.main()
