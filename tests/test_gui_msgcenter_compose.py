"""PRIO 86: templates from the compose window (BBS_newMSG 'as template' -> DEV-BBS' save_template in a helper
thread), the row it sends, and how the center opens a template to edit. Calls MD<n>xxx only. Needs a display."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import time
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

import test_bbs_settings_bs3 as _bs3
from gui.msgcenter import compose_model as cm


class TestRow(unittest.TestCase):
    def test_template_row(self):
        row = cm.template_row('md1hst', 'md2abc @ MD2BBS.#HH.DEU.EU', 'b', 'Rundspruch', 'Text\n', mid=7)
        self.assertEqual(row, {'from_call': 'MD1HST', 'to_call': 'MD2ABC', 'to_bbs': 'MD2BBS.#HH.DEU.EU',
                               'typ': 'B', 'subject': 'Rundspruch', 'msg': 'Text\n', 'mid': 7})
        self.assertNotIn('mid', cm.template_row('MD1HST', 'ALLE', 'P', 's', 't', mid=True))
        self.assertNotIn('mid', cm.template_row('MD1HST', 'ALLE', 'P', 's', 't', mid=None))

    def test_center_opens_a_template_without_draft_mid(self):
        from gui.msgcenter import center_win as cw
        from gui.msgcenter import folder_model as fm
        tpl = {'mid': 9, 'typ': 'P', 'to_call': 'MD2ABC', 'subject': 'Wochenrunde', 'msg': b'Hallo'}
        with mock.patch.object(cw, 'signature_cfg', return_value={'sigs': [], 'default': {}}):
            edit = cw.compose_msg(fm.A_EDIT, tpl, 'MD1HST', 'templates')
            draft = cw.compose_msg(fm.A_EDIT, tpl, 'MD1HST', 'drafts')
            use = cw.compose_msg(fm.A_FROM_TEMPLATE, tpl, 'MD1HST', 'templates')
        self.assertEqual((edit.get('mid'), edit.get('template_mid')), (None, 9))   # draft save never hits it
        self.assertEqual(draft.get('mid'), 9)
        self.assertNotIn('mid', use)
        self.assertNotIn('template_mid', use)


class TestComposeWindow(unittest.TestCase):
    def setUp(self):
        self.root = _bs3._tk_root()
        self.addCleanup(self.root.destroy)
        self.bbs = mock.Mock()
        self.bbs.get_pms_cfg.return_value = {'user': 'MD1HST', 'regio': '#HH.DEU.EU', 'home_bbs': []}
        handler = SimpleNamespace(get_bbs=lambda: self.bbs)
        self.parent = SimpleNamespace(main_win=self.root, style=ttk.Style(self.root), style_name='default',
                                      text_size=10, get_popt_handler=lambda: handler,
                                      toplevel_manager=SimpleNamespace(newPMS_MSG_win=None),
                                      on_bbsTab_select=lambda *_a: None)

    def open(self, msg):
        from gui.bbs_gui.guiBBS_newMSG import BBS_newMSG
        win = BBS_newMSG(self.parent, msg)
        self.addCleanup(lambda: win.winfo_exists() and win.destroy())
        win.update()
        return win

    def pump(self, win, cond):
        end = time.time() + 3
        while time.time() < end and not cond():
            win.update()
            time.sleep(0.01)

    def test_save_as_template_overwrites_the_edited_one(self):
        writer = mock.Mock()
        writer.save_template.return_value = (True, 9)
        win = self.open({'flag': 'E', 'typ': 'P', 'from_call': 'MD1HST', 'to_call': 'MD2ABC', 'to_bbs': 'MD2BBS',
                         'subject': 'Wochenrunde', 'msg': 'Hallo', 'template_mid': 9})
        with mock.patch('bbs.bbs_center_facade.BbsCenterWrite', return_value=writer), \
                mock.patch('gui.bbs_gui.guiBBS_newMSG.messagebox.showinfo') as info:
            win._btn_save_template()
            self.pump(win, lambda: info.called)
        info.assert_called_once()
        row = writer.save_template.call_args[0][0]
        self.assertEqual((row['to_call'], row['to_bbs'], row['subject'], row['mid']),
                         ('MD2ABC', 'MD2BBS', 'Wochenrunde', 9))
        self.assertIn('Hallo', row['msg'])
        self.bbs.update_msg.assert_not_called()                        # not through the draft path
        self.bbs.new_msg.assert_not_called()

    def test_failed_template_shows_why(self):
        writer = mock.Mock()
        writer.save_template.return_value = (False, 'no receiver')
        win = self.open({'flag': 'E', 'typ': 'P', 'from_call': 'MD1HST', 'to_call': '', 'to_bbs': '',
                         'subject': 'x', 'msg': ''})
        with mock.patch('bbs.bbs_center_facade.BbsCenterWrite', return_value=writer), \
                mock.patch('gui.bbs_gui.guiBBS_newMSG.messagebox.showerror') as err:
            win._btn_save_template()
            self.pump(win, lambda: err.called)
        self.assertIn('no receiver', err.call_args[1]['message'])


    def test_fits_with_the_template_button(self):
        """ the compose window with its new button: 1280x720 / 1536x810, 11 languages, built-in themes, +10 % """
        from cfg.constant import LANG_IND
        from cfg.popt_config import POPT_CFG
        from gui.gui_classes import guiCL_fit
        style = ttk.Style(self.root)
        theme0 = style.theme_use()
        bad = []
        try:
            with _bs3.wider_fonts(self.root):
                for theme in [t for t in ('default', 'clam', 'alt', 'classic') if t in style.theme_names()]:
                    style.theme_use(theme)
                    for lang in sorted(LANG_IND.values()):
                        with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                            win = self.open({})
                            bad += [dict(r, theme=theme, lang=lang) for r in guiCL_fit.fit_report(win)]
                            win.destroy()
        finally:
            style.theme_use(theme0)
        self.assertEqual(bad, [], bad[:5])


if __name__ == '__main__':
    unittest.main()
