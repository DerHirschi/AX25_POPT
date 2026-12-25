"""PRIO 86 E7: address book of the message center on the User-DB (UserDB/addressbook.py): marks on the base call,
local only; name and @-route are the User-DB fields; old files read as 'not in the book'. Calls invented."""
import unittest

from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir
from UserDB import addressbook as ab


class AddressBookTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from UserDB.UserDBmain import UserDB
        self.db = UserDB()

    def test_save_edit_remove(self):
        self.assertTrue(ab.save(self.db, 'md1abc-7', name='Ann', route='md2bbs.#xx.deu.eu', note='Club', fav=True))
        row = ab.rows(self.db)[0]
        self.assertEqual(row, dict(call='MD1ABC', name='Ann', route='MD2BBS.#XX.DEU.EU',
                                   prmail='MD1ABC@MD2BBS.#XX.DEU.EU', note='Club', fav=True, in_book=True))
        self.assertEqual(ab.address_of(self.db, 'MD1ABC'), 'MD1ABC @ MD2BBS.#XX.DEU.EU')
        self.assertEqual(self.db.get_PRmail('MD1ABC'), 'MD1ABC@MD2BBS.#XX.DEU.EU')     # the User-DB field
        self.assertTrue(ab.save(self.db, 'MD1ABC', route=''))                          # route cleared
        self.assertEqual(ab.address_of(self.db, 'MD1ABC'), 'MD1ABC')
        self.assertTrue(ab.remove(self.db, 'MD1ABC'))
        self.assertEqual(ab.rows(self.db), [])
        ent = self.db.get_entry('MD1ABC', add_new=False)
        self.assertIsNotNone(ent)                                                      # stays in the User-DB
        self.assertEqual((ent.Name, ent.ab_fav, ent.ab_note), ('Ann', False, ''))

    def test_bad_calls(self):
        for call in ('', 'MD1ÄB', 'TOOLONG7', '@MD2BBS', None):
            self.assertFalse(ab.save(self.db, call), call)
        self.assertFalse(ab.remove(self.db, 'MD9ZZZ'))                                 # unknown: nothing made
        self.assertIsNone(self.db.get_entry('MD9ZZZ', add_new=False))

    def test_order_and_query(self):
        ab.save(self.db, 'MD3CCC', name='Zoe')
        ab.save(self.db, 'MD2BBB', name='Bob', fav=True)
        ab.save(self.db, 'MD1AAA', name='Cleo')
        self.assertEqual([r['call'] for r in ab.rows(self.db)], ['MD2BBB', 'MD1AAA', 'MD3CCC'])
        self.assertEqual([r['call'] for r in ab.rows(self.db, 'md3')], ['MD3CCC'])
        self.assertEqual([r['call'] for r in ab.rows(self.db, 'leo')], ['MD1AAA'])     # part of the name

    def test_suggest_book_first_then_user_db(self):
        ab.save(self.db, 'MD1BBB', name='Book')
        for call in ('MD1AAA', 'MD1CCC', 'MD1CCC-5', 'MD1DDD', 'MD2XYZ'):
            self.db.get_entry(call, add_new=True, with_ssid=True)
        for call in ('MD1AAA', 'MD1CCC'):
            self.db.set_PRmail_address(f'{call}@MD9BBS.#XX.DEU.EU')
        got = ab.suggest(self.db, 'md1', limit=5)
        self.assertEqual([(r['call'], r['in_book']) for r in got],      # base calls once; MD1DDD: no route
                         [('MD1BBB', True), ('MD1AAA', False), ('MD1CCC', False)])
        self.assertEqual([r['call'] for r in ab.suggest(self.db, '')], ['MD1BBB'])
        self.assertEqual(len(ab.suggest(self.db, 'MD1', limit=1)), 1)
        self.assertEqual([r['call'] for r in ab.suggest(self.db, 'MD1BBB @ MD2')], ['MD1BBB'])

    def test_add_sender_keeps_a_known_route(self):
        self.assertTrue(ab.add_sender(self.db, 'MD4DDD@MD5BBS.#YY.DEU.EU'))
        self.assertEqual(ab.route_of(self.db, 'MD4DDD'), 'MD5BBS.#YY.DEU.EU')
        ab.save(self.db, 'MD6EEE', route='MD7BBS.#ZZ.DEU.EU')
        self.assertTrue(ab.add_sender(self.db, 'MD6EEE@MD8OTH.#QQ.DEU.EU'))
        self.assertEqual(ab.route_of(self.db, 'MD6EEE'), 'MD7BBS.#ZZ.DEU.EU')          # the sysop's route stays
        self.assertEqual(sorted(r['call'] for r in ab.rows(self.db)), ['MD4DDD', 'MD6EEE'])

    def test_names_of_the_gui_proposal(self):
        ab.set_address_book('MD1AAA', fav=True, note='n', udb=self.db)
        ab.set_address_book('MD2BBB', udb=self.db)
        self.assertEqual([r['call'] for r in ab.address_book(udb=self.db)], ['MD1AAA', 'MD2BBB'])
        self.assertEqual([r['call'] for r in ab.address_book(fav_only=True, udb=self.db)], ['MD1AAA'])
        self.assertEqual(len(ab.address_book(limit=1, udb=self.db)), 1)
        self.assertEqual([r['call'] for r in ab.suggest_to('MD2', udb=self.db)], ['MD2BBB'])
        self.assertTrue(ab.set_address_book('MD1AAA', in_book=False, udb=self.db))
        self.assertEqual([r['call'] for r in ab.address_book(udb=self.db)], ['MD2BBB'])

    def test_bbs_entry_route_is_its_address(self):
        self.db.set_PRmail_BBS_address('MD5BBS.#YY.DEU.EU')
        self.assertEqual(ab.route_of(self.db, 'MD5BBS'), 'MD5BBS.#YY.DEU.EU')

    def test_local_only_and_old_entries(self):
        from UserDB.UserDBmain import Client, LOCAL_ONLY_FIELDS
        for field in ('ab_member', 'ab_fav', 'ab_note'):
            self.assertIn(field, LOCAL_ONLY_FIELDS)
            self.assertIn(field, self.db.not_public_vars)
        old = Client()                      # an entry of an older file has no ab_* of its own
        self.assertFalse(old.__dict__.get('ab_member', False))
        self.assertEqual((old.ab_member, old.ab_fav, old.ab_note), (False, False, ''))

    def test_kept_over_save_and_load(self):
        from UserDB.UserDBmain import UserDB
        ab.save(self.db, 'MD1ABC', note='x' * 300, fav=True)
        self.db.save_data()
        again = UserDB()
        row = ab.rows(again)[0]
        self.assertEqual((row['call'], row['fav'], len(row['note'])), ('MD1ABC', True, 200))


if __name__ == '__main__':
    unittest.main()
