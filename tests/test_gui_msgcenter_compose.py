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


class TestEditWithoutFooter(unittest.TestCase):
    """ BBS hunt R65: a draft (a send that was not queued) or a template with a footer block opens without it -
        the window shows the footer grey below the text, never in it; the rest of the text stays """
    def test_draft_and_template_open_without_block(self):
        from bbs import bbs_mail_footer as mf
        from gui.msgcenter import center_win as cw
        from gui.msgcenter import folder_model as fm
        block = mf.build_block(cfg={}, ver='2.127.80', cs=4, feats='7N')
        text = 'Hallo MD2ABC,\rbis Samstag.\r\r-- \r73 de MD1HST\r'
        mail = {'mid': 9, 'typ': 'P', 'to_call': 'MD2ABC', 'subject': 'Treffen', 'msg': (text + '\r' + block).encode()}
        with mock.patch.object(cw, 'signature_cfg', return_value={'sigs': [], 'default': {}}):
            for action, folder in ((fm.A_EDIT, 'drafts'), (fm.A_EDIT, 'templates'), (fm.A_FROM_TEMPLATE, 'templates')):
                body = cw.compose_msg(action, mail, 'MD1HST', folder)['msg']
                self.assertNotIn(mf.HUMAN, body, (action, folder))
                self.assertNotIn(mf.SEP, body)
                self.assertTrue(body.startswith('Hallo MD2ABC,\nbis Samstag.\n\n-- \n73 de MD1HST'), body)
            plain = dict(mail, msg=text.encode())
            self.assertEqual(cw.compose_msg(fm.A_EDIT, plain, 'MD1HST', 'drafts')['msg'], text.replace('\r', '\n'))


class TestComposeWindow(unittest.TestCase):
    def setUp(self):
        self.root = _bs3._tk_root()
        self.addCleanup(self.root.destroy)
        from test_bbs_ui_port_msg import World
        self.world = World(self)                    # Fern-GUI S2 order 6: the window saves through the facade
        self.bbs = self.world.bbs
        # an earlier test may have loaded all area modules (areas.load()): userdb.prmail_all is asked then
        self.world.core.get_userDB = lambda: SimpleNamespace(get_all_PRmail=lambda: [], get_PRmail=lambda _c: '')
        from gui.guiMain.ui_events_tk import TkUiCollector
        self.col = TkUiCollector(SimpleNamespace(), self.world.core.ui_events)     # bbs.msg_save's result (R55)
        self.addCleanup(self.col.close)
        self.parent = SimpleNamespace(main_win=self.root, style=ttk.Style(self.root), style_name='default',
                                      text_size=10, ui_client=self.world.client, ui_collector=self.col,
                                      toplevel_manager=SimpleNamespace(newPMS_MSG_win=None),
                                      on_bbsTab_select=lambda *_a: None)

    def open(self, msg):
        from gui.bbs_gui.guiBBS_newMSG import BBS_newMSG
        win = BBS_newMSG(self.parent, msg)
        self.addCleanup(lambda: win.winfo_exists() and win.destroy())
        win.update()
        TestComposeWindow.pump(self, win, win.compose_ready)    # PRIO 98 (R71): compose_cfg over query_async
        return win

    def pump(self, win, cond):
        end = time.time() + 3
        while time.time() < end and not cond():
            self.world.pump()
            self.col.drain()
            win.update()
            time.sleep(0.01)

    def test_save_as_template_overwrites_the_edited_one(self):
        writer = mock.Mock()
        writer.save_template.return_value = (True, 9)
        win = self.open({'flag': 'E', 'typ': 'P', 'from_call': 'MD1HST', 'to_call': 'MD2ABC', 'to_bbs': 'MD2BBS',
                         'subject': 'Wochenrunde', 'msg': 'Hallo', 'template_mid': 9})
        with mock.patch('bbs.bbs_center_write.BbsCenterWrite', return_value=writer), \
                mock.patch('gui.bbs_gui.guiBBS_newMSG.messagebox.showinfo') as info:
            win._btn_save_template()
            self.pump(win, lambda: info.called)
        info.assert_called_once()
        row = writer.save_template.call_args[0][0]
        self.assertEqual((row['to_call'], row['to_bbs'], row['subject'], row['mid']),
                         ('MD2ABC', 'MD2BBS', 'Wochenrunde', 9))
        self.assertIn('Hallo', row['msg'])
        self.assertEqual(self.bbs.calls, [])                           # not through the draft path
        self.assertEqual(win._template_mid, 9)

    def test_send_with_cc_through_the_facade(self):
        """ Fern-GUI S2 order 6: send = one bbs.msg_save job (save + queue), the CC a second one; then closed """
        win = self.open({'flag': 'E', 'typ': 'P', 'from_call': 'MD1HST', 'to_call': 'MD2ABC',
                         'to_bbs': 'MD2BBS.#BY.DEU.EU', 'subject': 'Wochenrunde', 'msg': 'Hallo'})
        win._from_call_var.set('MD1HST')
        win._to_cc_call_var.set('MD3ABC@MD3BBS.#NI.DEU.EU')
        closed = []
        win._close = lambda: closed.append(1)
        with mock.patch('gui.bbs_gui.guiBBS_newMSG.messagebox') as box:
            win._btn_send_msg()
            self.pump(win, lambda: closed)
        self.assertEqual(closed, [1])
        self.assertFalse(box.showerror.called or box.showwarning.called)
        self.assertEqual([(c[0], c[1]) for c in self.bbs.calls if c[0] == 'queue'], [('queue', 41), ('queue', 42)])
        news = [c[1] for c in self.bbs.calls if c[0] == 'new']
        self.assertEqual([(m['receiver'], m['subject']) for m in news],
                         [('MD2ABC', 'Wochenrunde'), ('MD3ABC', 'CC: Wochenrunde')])
        self.assertEqual(news[0]['sender_bbs'], 'MD1BBS.#HH.DEU.EU')        # from bbs.compose_cfg

    def test_failed_template_shows_why(self):
        writer = mock.Mock()
        writer.save_template.return_value = (False, 'no receiver')
        win = self.open({'flag': 'E', 'typ': 'P', 'from_call': 'MD1HST', 'to_call': '', 'to_bbs': '',
                         'subject': 'x', 'msg': ''})
        with mock.patch('bbs.bbs_center_write.BbsCenterWrite', return_value=writer), \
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
