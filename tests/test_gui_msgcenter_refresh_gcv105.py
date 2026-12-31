""" GCV-105 (B, live report): a PR mail saved as template or draft from the compose window showed in the open
message center only after it was closed and opened again. Now the center shows the new state at once (tree with
counts, the open list): after the save, not only when the compose window closes - and also when the compose window
was opened from the main window, not from the center. The center's own 'save as template' (row menu) refreshes
too; delete / change / hold went over _write_done -> on_bbsTab_select already. Real compose window over the core
facade (bbs.msg_save / bbs.template_save, test_gui_msgcenter_compose); real center over the client
(test_gui_msgcenter_r75_114). Calls MD<n>xxx only. Needs a display. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from types import SimpleNamespace
from unittest import mock

import test_gui_bbs_newmsg_gui210_r70 as _g210
import test_gui_msgcenter_r75_114 as _r75

MAIL = {'flag': 'E', 'typ': 'P', 'from_call': 'MD3ABC', 'to_call': 'MD2ABC', 'to_bbs': 'MD2BBS.#BY.DEU.EU',
        'subject': 'Wochenrunde', 'msg': 'Hallo\n'}


class _Compose(_g210._Win):
    """ the compose window with own stations (GUI-210 base: no tests of its own) """
    def center(self, opened_from_center: bool):
        """ the open center: the window the compose window came from, or the main window's one """
        center = SimpleNamespace(on_bbsTab_select=mock.Mock(), winfo_exists=lambda: 1)
        if opened_from_center:
            self.parent.on_bbsTab_select = center.on_bbsTab_select
        else:
            del self.parent.on_bbsTab_select
            self.parent.toplevel_manager.MSG_Center_win = center
        return center.on_bbsTab_select

    def save_draft(self, win):
        with mock.patch('gui.bbs_gui.guiBBS_newMSG.messagebox') as box:
            win._btn_save_msg()
            self.pump(win, lambda: box.showinfo.called or box.showerror.called)
        self.assertFalse(box.showerror.called, box.showerror.call_args)
        self.assertTrue(box.showinfo.called)

    def save_template(self, win):
        writer = mock.Mock()
        writer.save_template.return_value = (True, 9)
        with mock.patch('bbs.bbs_center_write.BbsCenterWrite', return_value=writer), \
                mock.patch('gui.bbs_gui.guiBBS_newMSG.messagebox') as box:
            win._btn_save_template()
            self.pump(win, lambda: box.showinfo.called or box.showerror.called)
        self.assertFalse(box.showerror.called, box.showerror.call_args)


class TestComposeTellsTheCenter(_Compose):
    def draft(self, from_center):
        told = self.center(from_center)
        win = self.open(dict(MAIL))
        self.save_draft(win)
        told.assert_called_once_with()
        self.assertTrue(win.winfo_exists())                     # at once, not only after closing

    def template(self, from_center):
        told = self.center(from_center)
        win = self.open(dict(MAIL))
        self.save_template(win)
        told.assert_called_once_with()
        self.assertTrue(win.winfo_exists())

    def test_draft_saved_center_refreshed(self):
        self.draft(True)

    def test_draft_saved_center_of_the_main_window_refreshed(self):
        self.draft(False)

    def test_template_saved_center_refreshed(self):
        self.template(True)

    def test_template_saved_center_of_the_main_window_refreshed(self):
        self.template(False)

    def test_close_from_the_main_window_refreshes_the_center(self):
        """ sent / closed: before only a center that was the parent heard of it """
        told = self.center(False)
        win = self.open(dict(MAIL))
        win._close()
        told.assert_called_once_with()

    def test_failed_save_does_not_refresh(self):
        told = self.center(True)
        win = self.open(dict(MAIL, to_call=''))
        writer = mock.Mock()
        writer.save_template.return_value = (False, 'no receiver')
        with mock.patch('bbs.bbs_center_write.BbsCenterWrite', return_value=writer), \
                mock.patch('gui.bbs_gui.guiBBS_newMSG.messagebox') as box:
            win._btn_save_template()
            self.pump(win, lambda: box.showerror.called)
        told.assert_not_called()

    def test_no_center_open_nothing_asked(self):
        del self.parent.on_bbsTab_select
        self.parent.toplevel_manager.MSG_Center_win = None
        win = self.open(dict(MAIL))
        self.save_draft(win)                                    # no error without a center
        win._close()


class TestCenterTemplateRefresh(_r75._Win):
    def test_row_menu_template_refreshes_tree_and_list(self):
        with mock.patch.object(type(self.win), 'on_bbsTab_select') as told:
            self.assertTrue(self.win.save_as_template('0'))
            self.base.pump(self.win, until=lambda: self.win._status.cget('text') == self.win._getTabStr(
                'mc_template_saved'))
        told.assert_called_once_with()

    def test_saved_note_stays_beside_the_new_counts(self):
        """ the real refresh: the tree read writes the counts, the note 'template saved' stays beside them once """
        saved = self.win._getTabStr('mc_template_saved')
        self.assertTrue(self.win.save_as_template('0'))
        self.base.pump(self.win, until=lambda: any(n == 'bbs.template_save' for n, _a in self.client.queries))
        self.base.pump(self.win, until=lambda: self.win._status.cget('text').endswith(saved))
        text = self.win._status.cget('text')
        self.assertNotEqual(text, saved)                                # the counts of the new read are there too
        self.assertEqual(self.win._write_note, '')                      # shown once
        self.win._refresh_tree()
        self.base.pump(self.win, until=lambda: not self.win._status.cget('text').endswith(saved))

    def test_refused_no_refresh(self):
        self.client.fail = {'bbs.template_save': 'from_call: not an own call'}
        with mock.patch.object(type(self.win), 'on_bbsTab_select') as told:
            self.win.save_as_template('0')
            self.base.pump(self.win, until=lambda: 'not an own call' in self.win._status.cget('text'))
        told.assert_not_called()


if __name__ == '__main__':
    unittest.main()
