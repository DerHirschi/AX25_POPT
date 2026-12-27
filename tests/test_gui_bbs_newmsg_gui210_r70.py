"""KOORDINATION>GUI-210 (live report, new PR mail window):
(a) closing the compose window after its message center was closed raised TclError in on_bbsTab_select and the
    window stayed open - it always goes now, the center is told only while it is there;
(b) 'From' came preset with the box station of this station - an own station with a signature of its own comes
    first, else the last sender, BBS / box calls never by themselves;
(c) the signature is no longer put into the text: it is shown grey before the mail footer, added when sending,
    drafts and templates go without it; the cursor stands at the top of an empty text.
Calls MD<n>xxx only. Needs a display."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

import cfg.pms_compose_cfg as pc
import test_gui_bbs_newmsg_sender as _snd
import test_gui_msgcenter_compose as _cw
from gui.msgcenter import signature_model as sm

SIGS = {'sigs': [{'name': 'Funk', 'text': '73 de MD1HST\nOP Hans'}, {'name': 'Kurz', 'text': '73'}],
        'default': {'*': {'PN': 'Kurz', 'BL': ''}, 'MD3ABC': {'PN': 'Funk', 'BL': ''}}}


def text_of(struc) -> str:
    """ the text of a mail as DEV-BBS' new_msg / update_msg got it """
    msg = struc.get('msg', b'')
    return msg.decode('utf-8') if isinstance(msg, bytes) else str(msg)


class _SigCfg(_snd._Cfg):
    def __init__(self, stations, gui, sigs):
        super().__init__(stations, gui)
        self.sigs = sigs

    def set_CFG_by_key(self, area, value):
        assert area == 'gui_main_parm', area
        from gui.msgcenter.compose_model import SIG_MEMO_KEY
        self.gui.update({k: value[k] for k in (pc.LAST_FROM_KEY, SIG_MEMO_KEY) if k in value})

    def get_CFG_by_key(self, key):
        if key == pc.SIG_KEY:
            return self.sigs
        return self._real.get_CFG_by_key(key)


class TestSignedCalls(unittest.TestCase):
    def test_own_entry_only(self):
        self.assertEqual(sm.signed_calls(SIGS, ['MD1HST', 'MD3ABC-2', 'md3abc']), ['MD3ABC-2', 'MD3ABC'])
        none = dict(SIGS, default={'MD3ABC': {'PN': '', 'BL': ''}, 'MD1HST': {'PN': 'Gibts', 'BL': ''}})
        self.assertEqual(sm.signed_calls(none, ['MD1HST', 'MD3ABC']), [])     # '' and unknown names count not


class _Win(unittest.TestCase):
    STATIONS = (('MD1BBS', 'USER'), ('MD1HST', 'USER'), ('MD3ABC', 'USER'), ('MD1BBS', 'BOX'))
    open = _cw.TestComposeWindow.open
    pump = _cw.TestComposeWindow.pump
    SIGS = SIGS

    def setUp(self):
        _cw.TestComposeWindow.setUp(self)
        from cfg.cfg_mirror import CfgMirror
        self.cfg = _SigCfg(self.STATIONS, {}, self.SIGS)
        self.parent.cfg_mirror = CfgMirror(cfg=self.cfg, cache=False)


class TestSender(_Win):
    def test_own_signature_first(self):
        self.cfg.gui[pc.LAST_FROM_KEY] = 'MD1HST'
        self.assertEqual(self.open({})._from_call_var.get(), 'MD3ABC')

    def test_box_with_signature_not_chosen(self):
        self.cfg.sigs = dict(SIGS, default={'MD1BBS': {'PN': 'Funk', 'BL': ''}})
        self.cfg.gui[pc.LAST_FROM_KEY] = 'MD1HST'
        self.assertEqual(self.open({})._from_call_var.get(), 'MD1HST')     # the last sender, not the box

    def test_center_draft_does_not_set_the_box(self):
        """ the live case: the center gave own_call (the BBS user call) as from_call of every new mail """
        from gui.msgcenter import center_win as cw
        from gui.msgcenter import folder_model as fm
        self.cfg.sigs = {'sigs': [], 'default': {}}
        with mock.patch.object(cw, 'signature_cfg', return_value=self.cfg.sigs):
            msg = cw.compose_msg(fm.A_NEW, {}, 'MD1BBS')
        self.assertEqual(self.open(msg)._from_call_var.get(), 'MD1HST')
        win = self.open({'flag': 'E', 'typ': 'P', 'from_call': 'MD1BBS', 'to_call': 'MD2ABC', 'to_bbs': '',
                         'subject': 's', 'msg': ''})
        self.assertEqual(win._from_call_var.get(), 'MD1HST')
        win = self.open({'flag': 'E', 'typ': 'P', 'from_call': 'MD3ABC', 'to_call': 'MD2ABC', 'to_bbs': '',
                         'subject': 's', 'msg': ''})
        self.assertEqual(win._from_call_var.get(), 'MD3ABC')                # a draft of an own station keeps it


class TestBoxStation(_Win):
    """ the live setup: the box has a station call of its own (MD1BOX, a USER and a BOX station, first in the
        config) beside the BBS call MD1BBS of bbs.compose_cfg """
    STATIONS = (('MD1BOX', 'USER'), ('MD1HST', 'USER'), ('MD1BOX', 'BOX'))

    def test_factory_sender_is_the_own_call(self):
        from gui.msgcenter import center_win as cw
        from gui.msgcenter import folder_model as fm
        self.cfg.sigs = {'sigs': [], 'default': {}}
        with mock.patch.object(cw, 'signature_cfg', return_value=self.cfg.sigs):
            msg = cw.compose_msg(fm.A_NEW, {}, 'MD1BBS')
        win = self.open(msg)
        self.assertEqual(win._from_call_var.get(), 'MD1HST')
        self.assertEqual(win._sender_opts, ['MD1HST', 'MD1BOX'])                  # the box at the back


class TestSignature(_Win):
    def test_new_mail_empty_text_cursor_top_grey_signature(self):
        self.cfg.gui[pc.LAST_FROM_KEY] = 'MD1HST'
        self.cfg.sigs = dict(SIGS, default={'*': {'PN': 'Kurz', 'BL': ''}})
        win = self.open({})
        self.assertEqual(win._from_call_var.get(), 'MD1HST')
        self.assertEqual(win._body(), '')
        self.assertEqual(win._text.index(tk.INSERT), '1.0')
        shown = lambda: win._footer_lbl.cget('text')                 # noqa: E731  (signature, then the footer)
        self.assertTrue(shown().startswith('-- \n73\n'), shown())
        win._msg_typ_var.set('B')                                    # no BL signature: none in the preview
        win.update()
        self.assertNotIn('-- \n', shown())
        win._msg_typ_var.set('P')
        self.cfg.sigs = SIGS                                         # MD3ABC has its own (read again each time)
        win._from_call_var.set('MD3ABC')                             # the default follows the sender
        win.update()
        self.assertTrue(shown().startswith('-- \n73 de MD1HST\nOP Hans\n'), shown())
        win.choose_signature('Kurz')
        self.assertEqual(win._body(), '')                            # the choice never writes into the text
        self.assertTrue(shown().startswith('-- \n73\n'), shown())

    def test_preview_signature_before_the_footer(self):
        win = self.open({})
        win._show_footer('---- PoPT 2.127 ----')
        win.choose_signature('Funk')
        self.assertEqual(win._footer_lbl.cget('text'), '-- \n73 de MD1HST\nOP Hans\n---- PoPT 2.127 ----')
        win._text.insert('1.0', 'x go_7+. 001 of 001')
        win._show_preview()
        self.assertNotIn('73', win._footer_lbl.cget('text'))           # a 7PLUS text goes without

    def test_sent_with_signature_draft_and_template_without(self):
        win = self.open({'flag': 'E', 'typ': 'P', 'from_call': 'MD3ABC', 'to_call': 'MD2ABC',
                         'to_bbs': 'MD2BBS.#BY.DEU.EU', 'subject': 'Wochenrunde', 'msg': 'Hallo\n'})
        self.assertEqual(win._sig_now(), 'Funk')
        with mock.patch('gui.bbs_gui.guiBBS_newMSG.messagebox') as box:
            win._btn_save_msg()
            self.pump(win, lambda: box.showinfo.called)
        draft = [c[1] for c in self.bbs.calls if c[0] == 'new'][-1]
        self.assertEqual(text_of(draft), 'Hallo\r')
        writer = mock.Mock()
        writer.save_template.return_value = (True, 9)
        with mock.patch('bbs.bbs_center_write.BbsCenterWrite', return_value=writer), \
                mock.patch('gui.bbs_gui.guiBBS_newMSG.messagebox') as box:
            win._btn_save_template()
            self.pump(win, lambda: box.showinfo.called)
        self.assertNotIn('73', writer.save_template.call_args[0][0]['msg'])
        closed = []
        win._close = lambda: closed.append(1)
        with mock.patch('gui.bbs_gui.guiBBS_newMSG.messagebox'):
            win._btn_send_msg()
            self.pump(win, lambda: closed)
        sent = [c[1] for c in self.bbs.calls if c[0] in ('new', 'update')][-1]     # the draft saved again
        self.assertTrue(text_of(sent).startswith('Hallo\r\r-- \r73 de MD1HST\rOP Hans\r'), text_of(sent))
        self.assertEqual(win._body(), 'Hallo\n')                    # the text itself stays without

    def test_reply_and_forward_without_signature_in_the_text(self):
        from gui.msgcenter import center_win as cw
        from gui.msgcenter import folder_model as fm
        mail = {'typ': 'P', 'from_call': 'MD2ABC', 'from_bbs': 'MD2BBS', 'to_call': 'MD3ABC', 'to_bbs': '',
                'subject': b'Treffen', 'time': '26.12.26 10:00', 'msg': b'Hallo', 'mid': 5}
        with mock.patch.object(cw, 'signature_cfg', return_value=SIGS):
            for action in (fm.A_REPLY, fm.A_FORWARD):
                win = self.open(cw.compose_msg(action, mail, 'MD1BBS'))
                self.assertNotIn('73 de', win._body(), action)
                self.assertEqual(win._from_call_var.get(), 'MD3ABC', action)
                self.assertTrue(win._footer_lbl.cget('text').startswith('-- \n73 de MD1HST'), action)
                win.destroy()


class TestMemo(_Win):
    def test_draft_keeps_the_chosen_signature_sent_once(self):
        from gui.msgcenter import center_win as cw
        from gui.msgcenter import compose_model as cm
        from gui.msgcenter import folder_model as fm
        win = self.open({'flag': 'E', 'typ': 'P', 'from_call': 'MD1HST', 'to_call': 'MD2ABC',
                         'to_bbs': 'MD2BBS.#BY.DEU.EU', 'subject': 'Runde', 'msg': 'Hallo\n'})
        self.assertEqual(win._sig_now(), 'Kurz')                      # the '*' default
        win.choose_signature('Funk')
        with mock.patch('gui.bbs_gui.guiBBS_newMSG.messagebox') as box:
            win._btn_save_msg()
            self.pump(win, lambda: box.showinfo.called)
        mid = win._draft_mid
        self.assertEqual(self.cfg.gui[cm.SIG_MEMO_KEY], {f'D{mid}': 'Funk'})
        draft = [c[1] for c in self.bbs.calls if c[0] == 'new'][-1]
        self.assertNotIn('73', text_of(draft))
        win.destroy()
        mail = {'mid': mid, 'typ': 'P', 'to_call': 'MD2ABC', 'to_bbs': 'MD2BBS.#BY.DEU.EU', 'subject': b'Runde',
                'msg': b'Hallo\r', 'from_call': 'MD1HST'}
        with mock.patch.object(cw, 'signature_cfg', return_value=SIGS):
            msg = cw.compose_msg(fm.A_EDIT, mail, 'MD1BBS', 'drafts')
        win = self.open(dict(msg, flag='E'))
        self.assertEqual(win._sig_now(), 'Funk')                      # remembered, not the default
        closed = []
        win._close = lambda: closed.append(1)
        with mock.patch('gui.bbs_gui.guiBBS_newMSG.messagebox'):
            win._btn_send_msg()
            self.pump(win, lambda: closed)
        sent = text_of([c[1] for c in self.bbs.calls if c[0] in ('new', 'update')][-1])
        self.assertEqual(sent.count('73 de MD1HST'), 1, sent)          # exactly once
        self.assertEqual(sent.count('-- \r'), 1, sent)
        self.assertNotIn(f'D{mid}', self.cfg.gui[cm.SIG_MEMO_KEY])     # sent: the entry goes

    def test_template_keeps_it_too(self):
        from gui.msgcenter import compose_model as cm
        writer = mock.Mock()
        writer.save_template.return_value = (True, 9)
        win = self.open({'flag': 'E', 'typ': 'P', 'from_call': 'MD1HST', 'to_call': 'MD2ABC', 'to_bbs': '',
                         'subject': 'Vorlage', 'msg': 'Text'})
        win.choose_signature('')
        with mock.patch('bbs.bbs_center_write.BbsCenterWrite', return_value=writer), \
                mock.patch('gui.bbs_gui.guiBBS_newMSG.messagebox') as box:
            win._btn_save_template()
            self.pump(win, lambda: box.showinfo.called)
        self.assertEqual(self.cfg.gui[cm.SIG_MEMO_KEY], {'T9': ''})
        win.destroy()
        win = self.open({'flag': 'E', 'typ': 'P', 'from_call': 'MD1HST', 'to_call': 'MD2ABC', 'to_bbs': '',
                         'subject': 'Vorlage', 'msg': 'Text', 'sig_of': 'T9'})
        self.assertEqual(win._sig_now(), '')                          # 'none' was chosen and is kept

    def test_memo_bounded(self):
        from gui.msgcenter import compose_model as cm
        memo = {}
        for i in range(1, cm.SIG_MEMO_MAX + 6):
            memo = cm.sig_memo_set(memo, cm.sig_memo_key('D', i), 'Funk')
        self.assertEqual(len(memo), cm.SIG_MEMO_MAX)
        self.assertNotIn('D1', memo)
        self.assertEqual((cm.sig_memo_key('D', 0), cm.sig_memo_key('D', True), cm.sig_memo_key('X', 3)), ('', '', ''))


class TestFit(_Win):
    def test_fits_with_signature_and_footer_in_the_preview(self):
        """ a six line signature over the four line mail footer: 1280x720 / 1536x810, 11 languages, +10 % """
        from cfg.constant import LANG_IND
        from cfg.popt_config import POPT_CFG
        from gui.gui_classes import guiCL_fit
        import test_bbs_settings_bs3 as _bs3
        self.cfg.sigs = {'sigs': [{'name': 'Lang', 'text': '\n'.join(f'73 de MD3ABC Zeile {i}' for i in range(6))}],
                         'default': {'MD3ABC': {'PN': 'Lang', 'BL': ''}}}
        bad = []
        with _bs3.wider_fonts(self.root):
            for lang in sorted(LANG_IND.values()):
                with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                    win = self.open({})
                    win._preview_open = True            # R71: the worst case, the preview unfolded
                    win._show_footer('\n'.join(['-' * 60, '** This message is generated with PoPT **', 'x', 'y']))
                    self.assertIn('Zeile 5', win._footer_lbl.cget('text'))
                    bad += [dict(r, lang=lang) for r in guiCL_fit.fit_report(win)]
                    win.destroy()
        self.assertEqual(bad, [], bad[:5])


class TestClose(_Win):
    def test_closes_after_the_center_went(self):
        center = tk.Toplevel(self.root)
        center.on_bbsTab_select = mock.Mock(side_effect=tk.TclError('invalid command name ".!treeview"'))
        center.main_win, center.style_name, center.text_size = self.root, 'default', 10
        center.style = self.parent.style
        center.ui_client, center.ui_collector = self.parent.ui_client, self.parent.ui_collector
        center.toplevel_manager = self.parent.toplevel_manager
        center.cfg_mirror = self.parent.cfg_mirror
        from gui.bbs_gui.guiBBS_newMSG import BBS_newMSG
        win = BBS_newMSG(center, {})
        win.update()
        with self.assertLogs('PoPT', 'WARNING'):
            win._close()                                            # the center raises: the window still goes
        self.assertFalse(win.winfo_exists())
        self.assertIsNone(self.parent.toplevel_manager.newPMS_MSG_win)
        win = BBS_newMSG(center, {})
        win.update()
        center.on_bbsTab_select.reset_mock()
        center.destroy()
        win._close()                                                # the center is gone: not asked at all
        center.on_bbsTab_select.assert_not_called()
        self.assertIsNone(self.parent.toplevel_manager.newPMS_MSG_win)

    def test_address_book_mail_to_after_the_center_went(self):
        from gui.msgcenter.center_win import MessageCenter
        center = SimpleNamespace(_closing=True, winfo_exists=lambda: 0, newPMS_MSG_win=None,
                                 _root_win=self.parent, _own_call=mock.Mock(return_value='MD1BBS'))
        with mock.patch('gui.bbs_gui.guiBBS_newMSG.BBS_newMSG') as compose, \
                mock.patch('gui.msgcenter.center_win.signature_cfg', return_value=SIGS):
            MessageCenter.mail_to(center, 'MD2ABC@MD2BBS')
        parent, msg = compose.call_args[0]
        self.assertIs(parent, self.parent)                              # the main window, not the closed center
        self.assertEqual((msg['to_call'], msg['to_bbs']), ('MD2ABC', 'MD2BBS'))
        center._own_call.assert_not_called()

    def test_center_refresh_skipped_while_closing(self):
        from gui.msgcenter.center_win import MessageCenter
        center = SimpleNamespace(_closing=True, winfo_exists=lambda: 1, _refresh_tree=mock.Mock(),
                                 _load_list=mock.Mock())
        MessageCenter.on_bbsTab_select(center)
        center._refresh_tree.assert_not_called()
        center._closing = False
        MessageCenter.on_bbsTab_select(center)
        center._refresh_tree.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
