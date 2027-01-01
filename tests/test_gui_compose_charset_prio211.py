""" PRIO 211 (KOORDINATION>BBS-312) in the compose window BBS_newMSG: the charset choice shows 'Auto (..)' first, the
mail is written in what Auto decides (reply: the mail answered, then the addressee's user DB entry over
bbs.addressee_charset), a hand choice stays for this mail when the addressee changes. Calls MD<n>xxx only. Needs a display. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from types import SimpleNamespace

import test_gui_bbs_newmsg_gui210_r70 as _g210
from tests.display_ok import display_ok

ENTRIES = {'MD2ABC': SimpleNamespace(call_str='MD2ABC', Encoding='CP437', encoding_src='auto'),
           'MD3XYZ': SimpleNamespace(call_str='MD3XYZ', Encoding='LATIN_1', encoding_src='manual')}


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestComposeCharset(_g210._Win):
    def setUp(self):
        super().setUp()
        self.world.core.get_userDB = lambda: SimpleNamespace(
            get_all_PRmail=lambda: [], get_PRmail=lambda _c: '',
            get_entry=lambda call, add_new=False: ENTRIES.get(str(call).upper()))

    def labels(self, win):
        menu = win._enc_menu
        return [menu.entrycget(i, 'label') for i in range(menu.index('end') + 1)]

    def test_reply_shows_auto_with_the_found_charset(self):
        win = self.open({'flag': 'E', 'typ': 'P', 'to_call': 'MD4QRP', 'to_bbs': '', 'subject': 's', 'msg': 'x',
                         'enc': 'Auto', 'answered_charset': 'CP437'})
        self.pump(win, lambda: win._enc_asked == 'MD4QRP')
        self.assertEqual((win._var_encoding.get(), win._var_enc_show.get()), ('CP437', 'Auto (CP437)'))
        self.assertEqual(self.labels(win)[0], 'Auto (CP437)')
        self.assertIn('KOI8-R', self.labels(win))

    def test_new_mail_follows_the_addressee(self):
        win = self.open({})
        self.assertEqual(win._var_encoding.get(), 'UTF-8')
        win._to_call_var.set('MD2ABC@MD1BBS')
        self.pump(win, lambda: win._var_encoding.get() == 'CP437')
        self.assertEqual(win._var_enc_show.get(), 'Auto (CP437)')
        win._to_call_var.set('MD3XYZ')                          # rule 3: a changed addressee sets it again
        self.pump(win, lambda: win._var_encoding.get() == 'LATIN_1')

    def test_hand_choice_stays(self):
        win = self.open({})
        win._enc_pick('KOI8-R')
        win._to_call_var.set('MD3XYZ')
        self.pump(win, lambda: win._enc.station is not None)       # the entry came, the hand choice stays
        self.assertEqual((win._var_encoding.get(), win._var_enc_show.get()), ('KOI8-R', 'KOI8-R'))
        win._enc_pick(self.labels(win)[0])                      # 'Auto (..)': automatic again
        self.assertEqual(win._var_encoding.get(), 'LATIN_1')

    def test_bulletin_stays_utf8(self):
        win = self.open({'flag': 'E', 'typ': 'B', 'to_call': 'ALL', 'to_bbs': 'WW', 'subject': 's', 'msg': 'x',
                         'enc': 'Auto', 'answered_charset': 'CP437'})
        self.assertEqual(win._var_encoding.get(), 'UTF-8')

    def test_saved_with_the_charset_shown(self):
        win = self.open({})
        win._to_call_var.set('MD2ABC@MD1BBS')
        self.pump(win, lambda: win._var_encoding.get() == 'CP437')
        win._subject_var.set('Test')
        win._text.insert('1.0', 'Gruesse')
        win._save_msg()
        self.assertEqual(win._msg_data.get('encoding'), 'CP437')

if __name__ == '__main__':
    unittest.main()
