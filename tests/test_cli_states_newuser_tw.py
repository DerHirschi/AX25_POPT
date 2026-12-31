"""
TESTWACHE-207 (standard test, every full run): CLI state 9 of the box, the first contact of a new user (language,
first name, QTH, locator, home BBS - cliBOX._s9), seen by the user at the other end of a real link, in the three
forms of tests/cli_states_harness.py. The help has no page for it; the texts are those of cfg/string_tab
(bbs_new_user_reg0 .. reg4). What the user typed is read back from the user DB of S (hook udb).
"""
import unittest

from cli_states_harness import PairCase, form_classes, BOX_CALL, PROMPT

MENU_END = r'ESP [ *]> 10\r>\r'


def udb(core, call: str) -> dict:
    """ hook in S: the user DB fields of the registration """
    from UserDB.UserDBmain import USER_DB
    ent = USER_DB.get_entry(call, add_new=False)
    if not ent:
        return {}
    return {k: getattr(ent, k, None) for k in ('Name', 'QTH', 'LOC', 'PRmail', 'bbs_newUser', 'Language')}


class _NewUser(PairCase):
    USERS = {'MD1TNA': {'new': True}, 'MD1TNB': {'new': True}, 'MD1TNC': {'new': True}, 'MD1TND': {'new': True}}

    def _menu(self, call):
        s = self.pair.connect(call, BOX_CALL, ctext_end=MENU_END)
        self.assertIn('Please choose a language', s.ctext)
        self.assertNotRegex(s.ctext, PROMPT[BOX_CALL])
        self.assertEqual(self.pair.srv_state(call, BOX_CALL), 9)
        return s

    def test_full_registration(self):
        s = self._menu('MD1TNA')
        s.send('1')
        s.expect(r'First Name:')
        s.send('Hans')
        s.expect(r'QTH +:')
        s.send('Teststadt')
        s.expect(r'Locator +:')
        s.send('jo40aa')
        s.expect(r'home BBS\? Y/N> ')
        s.send('Y')
        end = s.expect(r'You did well![^>]*' + PROMPT[BOX_CALL])
        self.assertIn('First name: Hans', end)
        self.assertIn('QTH       : Teststadt', end)
        self.assertIn('Locator   : JO40AA', end)
        self.assertIn('MD1TNA@' + BOX_CALL, end)
        self.assertEqual(self.pair.srv_state('MD1TNA', BOX_CALL), 1)
        self.assertRegex(s.cmd('OP'), 'OP :')
        got = self.pair.hook('test_cli_states_newuser_tw:udb', call='MD1TNA')
        self.assertEqual((got['Name'], got['QTH'], got['LOC']), ('Hans', 'Teststadt', 'JO40AA'), got)
        self.assertTrue(str(got['PRmail']).startswith('MD1TNA@' + BOX_CALL), got)
        s.disc()
        # the next connect: no registration again, the normal start
        s2 = self.pair.connect('MD1TNA', BOX_CALL)
        self.assertNotIn('Please choose a language', s2.ctext)
        self.assertEqual(self.pair.srv_state('MD1TNA', BOX_CALL), 1)
        s2.disc()

    def test_empty_line_keeps_language(self):
        s = self._menu('MD1TNB')
        s.send('')
        s.expect(r'First Name:')
        self.assertEqual(self.pair.srv_state('MD1TNB', BOX_CALL), 9)
        s.disc()

    def test_wrong_language_asks_again(self):
        s = self._menu('MD1TNC')
        ans = s.cmd('xx', until=MENU_END)
        self.assertIn('Please choose a language', ans)
        self.assertEqual(self.pair.srv_state('MD1TNC', BOX_CALL), 9)
        s.send('99')
        s.expect(MENU_END)
        s.send('1')
        s.expect(r'First Name:')
        s.disc()

    def test_disc_in_registration_then_clean(self):
        s = self._menu('MD1TND')
        s.send('1')
        s.expect(r'First Name:')
        s.send('Erna')
        s.expect(r'QTH +:')
        s.disc()
        self.assertTrue(self.pair.srv_gone('MD1TND'), self.pair.srv_clis())
        self.assertEqual(self.pair.hook('test_cli_states_newuser_tw:udb', call='MD1TND').get('Name'), 'Erna')
        s2 = self.pair.connect('MD1TND', BOX_CALL)
        self.assertEqual(self.pair.srv_state('MD1TND', BOX_CALL), 1)
        self.assertRegex(s2.cmd('OP'), 'OP :')
        s2.disc()


globals().update(form_classes(_NewUser))

if __name__ == '__main__':
    unittest.main()
