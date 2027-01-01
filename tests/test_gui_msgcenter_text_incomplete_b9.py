"""B9 (R83, LUECKEN_AUDIT_GESAMT; core part DEV-Core dac90cc96): a mail the BBS repair B0.17 could not restore in
full carries text_incomplete from BbsCenterRead.read (and bbs.msg_read for the remote GUI). The read view of the
message center shows one red line under the head with a tooltip (11 languages); a mail without the mark, an older
core without the field, no mail: no line. The fit of the line: test_gui_msgcenter_fit_r49. Calls MD<n>xxx only.
Needs a display (xvfb)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

import test_gui_msgcenter_window as _cw
from core.ui_port.plain import freeze
from tests.display_ok import display_ok


class IncompleteFacade(_cw.FakeFacade):
    MARK = {2: True}

    def read(self, folder, key):
        mail = super().read(folder, key)
        if mail is not None and key in self.MARK:
            mail = dict(mail, text_incomplete=self.MARK[key])
        return mail


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestTextIncomplete(_cw._Base):
    def setUp(self):
        super().setUp()
        self.read_cls = IncompleteFacade
        IncompleteFacade.MARK = {2: True}

    def chosen(self):
        win = self.open()
        win._list.selection_set('0')
        self.pump(win, until=lambda: win._mail is not None)
        win.update()
        return win

    def test_marked_mail_shows_the_line(self):
        win = self.chosen()
        self.assertTrue(win._incomplete.winfo_ismapped())
        self.assertEqual(win._incomplete.cget('text'), win._getTabStr('mc_text_incomplete'))
        self.assertIn('Samstag passt.', win._preview.get('1.0', 'end'))     # the mail is still shown
        win._list.selection_remove(win._list.selection())
        win._show_head(None)
        win.update()
        self.assertFalse(win._incomplete.winfo_ismapped())

    def test_not_marked_and_older_core(self):
        for mark in ({2: False}, {}):
            with self.subTest(mark=mark):
                IncompleteFacade.MARK = mark
                win = self.chosen()
                self.assertFalse(win._incomplete.winfo_ismapped())
                win.destroy_win()

    def test_remote_answer_frozen(self):
        """ bbs.msg_read of the remote GUI comes frozen (a Mapping): the same line """
        win = self.chosen()
        win._show_incomplete(freeze({'mid': 2, 'text_incomplete': True}))
        win.update()
        self.assertTrue(win._incomplete.winfo_ismapped())
        win._show_incomplete(freeze({'mid': 2, 'text_incomplete': 'yes'}))      # only a real True
        win.update()
        self.assertFalse(win._incomplete.winfo_ismapped())


class TestTexts(unittest.TestCase):
    def test_eleven_languages(self):
        from fnc.str_fnc import get_strTab
        for key in ('mc_text_incomplete', 'mc_tip_text_incomplete'):
            texts = [get_strTab(key, i) for i in range(11)]
            self.assertTrue(all(t.strip() for t in texts), key)
            self.assertEqual(len(set(texts)), 11, key)
            self.assertTrue(all('B0.17' in t for t in texts), key)


if __name__ == '__main__':
    unittest.main()
