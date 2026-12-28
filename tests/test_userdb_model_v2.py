"""A3 S0: User-DB model v2 - source and time per public field, rank rule, migration and the way back.

DEV-UserDB/berichte/SKIZZE_USERDB_SYNC.md section 4, decisions N1/N2. Calls invented (MD<n>xxx), no user data.
"""
import json
import os
import unittest

from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir
from UserDB import userdb_meta as um

DB_FILE = 'data/UserDB.json'
T0 = 1798000000


def _write(data):
    with open(DB_FILE, 'w') as f:
        json.dump(data, f)


def _new_db():
    from UserDB.UserDBmain import UserDB
    return UserDB()


def _v1_entry(call, **kw):
    base = call.split('-')[0]
    ent = dict(call_str=call, Call=base, SSID=int(call.split('-')[1]) if '-' in call else 0)
    ent.update(kw)
    return ent


class RankRuleTest(unittest.TestCase):
    def item(self, src, ts=T0, origin='MD1AAA'):
        return [ts, src, origin, 0, 'abcdef01']          # crc of a value ('00000000' = '' = tombstone, 5a)

    def test_sysop_value_is_never_replaced(self):
        for src in um.RANKS[1:]:
            self.assertFalse(um.wins(self.item('M'), src, T0 + 99, 'MD2AAA', False), src)
        self.assertTrue(um.wins(self.item('M'), 'M', T0 - 99, '', False))          # the sysop himself

    def test_self_entry_only_by_newer_self_entry(self):
        self.assertTrue(um.wins(self.item('U'), 'U', T0 + 60, 'MD2AAA', False))
        self.assertFalse(um.wins(self.item('U'), 'U', T0 - 60, 'MD2AAA', False))
        self.assertTrue(um.wins(self.item('U'), 'U', T0 + 1, 'MD1AAA', False))      # same origin: seconds
        self.assertFalse(um.wins(self.item('U'), 'W', T0 + 99, 'MD2AAA', False))

    def test_learned_fields_by_rank_then_time_then_origin(self):
        self.assertTrue(um.wins(self.item('A'), 'R', T0 - 99, 'MD2AAA', False))     # higher rank
        self.assertFalse(um.wins(self.item('R'), 'A', T0 + 99, 'MD2AAA', False))    # lower rank
        self.assertTrue(um.wins(self.item('F'), 'F', T0 + 60, 'MD2AAA', False))     # same rank, newer
        self.assertFalse(um.wins(self.item('F'), 'F', T0 - 60, 'MD2AAA', False))
        self.assertTrue(um.wins(self.item('F'), 'F', T0, 'MD0AAA', False))          # tie: smaller origin
        self.assertTrue(um.wins(None, 'I', T0, '', False))
        self.assertFalse(um.wins(None, 'M', T0, '', True))                         # nothing to delete

    def test_delete_only_by_the_same_origin(self):
        self.assertTrue(um.wins(self.item('A', origin='MD1AAA'), 'A', T0, 'MD1AAA', True))
        self.assertFalse(um.wins(self.item('A', origin='MD1AAA'), 'W', T0, 'MD2AAA', True))
        self.assertFalse(um.wins(self.item('M', origin=''), 'U', T0, '', True))
        self.assertTrue(um.wins(self.item('U'), 'M', T0, '', True))

    def test_cap(self):
        self.assertEqual(um.capped('M', 'W'), 'W')
        self.assertEqual(um.capped('A', 'W'), 'A')
        self.assertEqual(um.capped('U', None), 'U')

    def test_clean_meta_drops_broken_items(self):
        raw = {'name': [T0, 'U', 'MD1AAA', 0, 'abcdef01'], 'qth': [T0, 'X', '', 0, 'abcdef01'],
               'rights': [T0, 'M', '', 0, 'abcdef01'], 'loc': 'x', 'zip': [True, 'I', '', 0, 'abcdef01']}
        self.assertEqual(um.clean_meta(raw), {'name': [T0, 'U', 'MD1AAA', 0, 'abcdef01']})
        self.assertEqual(um.clean_meta(None), {})

    def test_fields_match_the_public_lists(self):
        from UserDB.UserDBmain import PUBLIC_PERSONAL_FIELDS, PUBLIC_TECH_FIELDS, LOCAL_ONLY_FIELDS
        public = {k: (a, n) for k, a, n in PUBLIC_PERSONAL_FIELDS + PUBLIC_TECH_FIELDS}
        # PRIO 122 S2: field A (axip_reported) is synced but never public (no user output)
        self.assertEqual(public, {k: v for k, v in um.FIELDS.items() if k not in um.NOT_RELAYED})
        self.assertFalse({a for a, _n in um.FIELDS.values()} & LOCAL_ONLY_FIELDS)    # free list vs. block list


class MigrationTest(TmpDataDirMixin, unittest.TestCase):
    def test_v1_file_gets_meta_backup_once(self):
        _write({'MD1ABC': _v1_entry('MD1ABC', Name='Otto', QTH='Ort', LOC='JO62QM', Info='Sysop kennt ihn',
                                    Software='PoPT'),
                'MD2ABC': _v1_entry('MD2ABC', Name='Erna', PRmail='MD2ABC@MD9BBS.#X.DEU.EU', TYP='NODE')})
        db = _new_db()
        meta1, meta2 = db.get_meta('MD1ABC'), db.get_meta('MD2ABC')
        self.assertEqual({k: v['src'] for k, v in meta1.items()},
                         {'name': 'M', 'qth': 'M', 'loc': 'M', 'software': 'I'})       # N2: Info set
        self.assertEqual({k: v['src'] for k, v in meta2.items()},
                         {'name': 'I', 'home_bbs': 'I', 'typ': 'I'})                   # TYP is no sign
        self.assertEqual(sorted(db.changed_since(0)), ['MD1ABC', 'MD2ABC'])
        self.assertTrue(os.path.isfile(DB_FILE + '.v1.bak'))
        with open(DB_FILE + '.v1.bak') as f:
            first = f.read()
        db.save_data()
        db2 = _new_db()                                                           # now a v2 file
        self.assertEqual(db2.get_meta('MD1ABC')['name']['src'], 'M')
        self.assertEqual(db2.current_rev, db.current_rev)
        with open(DB_FILE + '.v1.bak') as f:
            self.assertEqual(f.read(), first)                                     # never written again

    def test_older_version_roundtrip_keeps_values(self):
        """ An older PoPT (Client without meta/rev) loads and saves a v2 file: values stay, the source is
            recorded again on the next start of a new version. """
        from cfg.cfg_fnc import set_obj_att_fm_dict, cleanup_obj_dict
        from UserDB.UserDBmain import Client
        _write({'MD1ABC': _v1_entry('MD1ABC', Name='Otto', QTH='Ort')})
        db = _new_db()
        db.update('MD1ABC', {'loc': 'JO62QM'}, 'U', ts=T0, origin='MD1ABC')
        db.save_data()

        old_attrs = {k: v for k, v in vars(Client).items() if k not in ('meta', 'rev') and '__' not in k}
        OldClient = type('OldClient', (object,), old_attrs)                       # the class of an older version
        with open(DB_FILE) as f:
            stored = json.load(f)
        self.assertIn('meta', stored['MD1ABC'])
        old_db = {k: set_obj_att_fm_dict(OldClient(), v) for k, v in stored.items()}
        old_saved = cleanup_obj_dict(old_db)
        self.assertNotIn('meta', old_saved['MD1ABC'])
        self.assertEqual((old_saved['MD1ABC']['Name'], old_saved['MD1ABC']['LOC']), ('Otto', 'JO62QM'))
        _write(old_saved)

        db2 = _new_db()
        ent = db2.get_entry('MD1ABC', add_new=False)
        self.assertEqual((ent.Name, ent.QTH, ent.LOC), ('Otto', 'Ort', 'JO62QM'))
        self.assertEqual({k: v['src'] for k, v in db2.get_meta('MD1ABC').items()},
                         {'name': 'I', 'qth': 'I', 'loc': 'I'})

    def test_broken_meta_and_rev_in_file(self):
        _write({'MD1ABC': _v1_entry('MD1ABC', Name='Otto', meta={'name': 'kaputt', 'qth': [1, 2]}, rev='x')})
        db = _new_db()
        self.assertEqual(db.get_meta('MD1ABC')['name']['src'], 'I')
        self.assertIsInstance(db.get_entry('MD1ABC', add_new=False).rev, int)


class UpdateTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.db = _new_db()
        self.db.get_entry('MD1ABC', add_new=True)

    def test_values_checked(self):
        done = self.db.update('MD1ABC', {'name': 'Otto\x1b[31m\r', 'loc': 'XX99', 'typ': 'KAISER',
                                         'http': 'ftp://x', 'zip': 'Z' * 30, 'rights': 'admin'}, 'U', ts=T0)
        ent = self.db.get_entry('MD1ABC', add_new=False)
        self.assertEqual(sorted(done), ['name', 'zip'])
        self.assertEqual((ent.Name, ent.ZIP), ('Otto [31m', 'Z' * 10))
        self.assertNotIn('\x1b', ent.Name)
        self.assertIsNone(ent.rights)
        self.assertEqual(self.db.update('MD1ABC', {'name': 'x'}, 'Q'), [])                # unknown source

    def test_rank_in_the_db(self):
        self.db.update('MD1ABC', {'name': 'Otto'}, 'M')
        self.assertEqual(self.db.update('MD1ABC', {'name': 'Fremd'}, 'W', ts=T0 + 10 ** 6, origin='MD2BBS'), [])
        self.db.update('MD1ABC', {'qth': 'Alt'}, 'A', ts=T0)
        self.assertEqual(self.db.update('MD1ABC', {'qth': 'Neu'}, 'A', ts=T0 + 5), ['qth'])
        self.assertEqual(self.db.update('MD1ABC', {'qth': 'Vorher'}, 'A', ts=T0 + 1), [])
        self.assertEqual(self.db.update('MD1ABC', {'qth': 'Neu'}, 'U', ts=T0 + 6), ['qth'])  # source better
        self.assertEqual(self.db.get_meta('MD1ABC')['qth']['src'], 'U')
        self.assertEqual(self.db.update('MD1ABC', {'qth': 'Neu'}, 'U', ts=T0 + 7), [])       # nothing new
        self.assertEqual(self.db.update('MD1ABC', {'name': 'Fremd'}, 'M', cap='W'), [])      # capped M

    def test_base_call_and_create(self):
        self.db.get_entry('MD1ABC-7', add_new=True, with_ssid=True)
        self.db.update('MD1ABC-7', {'name': 'Otto', 'software': 'TNN'}, 'U', ts=T0)
        self.assertEqual(self.db.get_entry('MD1ABC', add_new=False).Name, 'Otto')          # personal: base
        self.assertEqual(self.db.get_entry('MD1ABC-7', add_new=False).Software, 'TNN')     # technical: exact
        self.assertEqual(self.db.update('MD3NEW', {'name': 'Neu'}, 'W'), [])
        self.assertIsNone(self.db.get_entry('MD3NEW', add_new=False))
        self.assertEqual(self.db.update('MD3NEW', {'name': 'Neu'}, 'W', create=True), ['name'])
        self.assertEqual(self.db.update('NOT A CALL', {'name': 'x'}, 'M', create=True), [])

    def test_drift_and_local_edit(self):
        self.db.update('MD1ABC', {'name': 'Otto', 'qth': 'Ort'}, 'W', ts=T0, origin='MD9BBS')
        rev = self.db.current_rev
        ent = self.db.get_entry('MD1ABC', add_new=False)
        ent.QTH = 'Anders'                                   # an old writer, without update()
        self.assertEqual(self.db.changed_since(rev), ['MD1ABC'])
        self.assertEqual(self.db.get_meta('MD1ABC')['qth']['src'], 'I')
        ent.Name = 'Otto B.'                                  # the GUI editor
        self.assertEqual(self.db.note_local_edit('MD1ABC', 'M'), ['name'])
        meta = self.db.get_meta('MD1ABC')
        self.assertEqual((meta['name']['src'], meta['qth']['src']), ('M', 'I'))
        ent.QTH = ''
        self.db.save_data()
        self.assertNotIn('qth', self.db.get_meta('MD1ABC'))

    def test_learned_setters_respect_the_sysop(self):
        self.db.update('MD1BBS', {'home_bbs': 'MD1BBS.#AA.DEU.EU'}, 'M', create=True)
        self.db.set_PRmail_BBS_address('MD1BBS.#ZZ.DEU.EU')
        self.assertEqual(self.db.get_entry('MD1BBS', add_new=False).PRmail, 'MD1BBS.#AA.DEU.EU')
        self.db.set_PRmail_BBS_address('MD2BBS.#XX.DEU.EU')                               # new: learned (R)
        ent = self.db.get_entry('MD2BBS', add_new=False)
        self.assertEqual((ent.PRmail, ent.TYP), ('MD2BBS.#XX.DEU.EU', 'BBS'))
        self.assertEqual(self.db.get_meta('MD2BBS')['home_bbs']['src'], 'R')
        self.db.update('MD1ABC', {'typ': 'SYSOP'}, 'M')
        self.db.set_typ('MD1ABC', 'APRS-WX', overwrite=True)
        self.assertEqual(self.db.get_entry('MD1ABC', add_new=False).TYP, 'SYSOP')

    def test_learned_home_bbs_of_ssid_call_not_lost(self):
        """ SECURITY>USERDB-1 MUSS-1: the From: address of an SSID call lands on the (new) base call and is found
            for the SSID call too, as the BBS delivery asks for it. """
        self.db.set_PRmail_address('MD2XYZ-5@MD1BBS.#BAY.DEU.EU')
        self.assertIsNotNone(self.db.get_entry('MD2XYZ', add_new=False))
        self.assertEqual(self.db.get_PRmail('MD2XYZ-5'), 'MD2XYZ-5@MD1BBS.#BAY.DEU.EU')
        self.assertEqual(self.db.get_PRmail('MD2XYZ'), 'MD2XYZ-5@MD1BBS.#BAY.DEU.EU')
        self.db.set_PRmail_address('MD2XYZ-5@MD7BBS.#ZZ.DEU.EU')                         # known: not again
        self.assertEqual(self.db.get_PRmail('MD2XYZ-5'), 'MD2XYZ-5@MD1BBS.#BAY.DEU.EU')
        self.db.get_entry('MD2XYZ-5', add_new=False).PRmail = 'MD2XYZ@MD3BBS.#OLD.DEU.EU'   # old SSID value
        self.assertEqual(self.db.get_PRmail('MD2XYZ-5'), 'MD2XYZ@MD3BBS.#OLD.DEU.EU')     # exact entry first
        self.db.update('MD2XYZ', {'qth': 'Ort', 'loc': 'JO62QM'}, 'U')
        self.assertEqual((self.db.get_qth('MD2XYZ-5'), self.db.get_locator('MD2XYZ-5')), ('Ort', 'JO62QM'))

    def test_long_address_refused_not_cut(self):
        """ SECURITY>USERDB-1 MUSS-2: a cut routing address would send mail to the wrong place. """
        ok = 'MD1ABC@MD1BBS.#AAA.#BBB.#CCC.BAY.DEU.EU'
        self.assertEqual(self.db.update('MD1ABC', {'home_bbs': ok}, 'F'), ['home_bbs'])
        long_addr = 'MD1ABC@MD1BBS.#' + 'A' * 50 + '.DEU.EU'
        self.assertGreater(len(long_addr), 64)
        self.assertEqual(self.db.update('MD1ABC', {'home_bbs': long_addr, 'http': 'https://' + 'x' * 90}, 'U'), [])
        self.assertEqual(self.db.get_PRmail('MD1ABC'), ok)
        self.assertEqual(self.db.update('MD1ABC', {'qth': 'Q' * 50}, 'U'), ['qth'])        # plain text: cut
        self.assertEqual(self.db.get_qth('MD1ABC'), 'Q' * 40)

    def test_last_edit_only_for_own_edits(self):
        ent = self.db.get_entry('MD1ABC', add_new=False)
        ent.last_edit = 'vorher'
        self.db.update('MD1ABC', {'qth': 'Ort'}, 'R', origin='MD1BBS')
        self.assertEqual(ent.last_edit, 'vorher')
        self.db.update('MD1ABC', {'qth': 'Neu'}, 'U')
        self.assertNotEqual(ent.last_edit, 'vorher')

    def test_meta_is_local_and_not_copied(self):
        from UserDB.UserDBmain import LOCAL_ONLY_FIELDS
        self.assertTrue({'meta', 'rev'} <= LOCAL_ONLY_FIELDS)
        self.assertTrue({'meta', 'rev'} <= set(self.db.not_public_vars))
        self.db.update('MD1ABC', {'name': 'Otto'}, 'M')
        self.db.get_entry('MD2ABC', add_new=True)
        self.db.update_var_fm_dbentry('MD1ABC', 'MD2ABC')
        self.assertIsNot(self.db.get_entry('MD2ABC', add_new=False).meta,
                         self.db.get_entry('MD1ABC', add_new=False).meta)
        self.assertNotIn('meta', self.db.public_info('MD1ABC'))


if __name__ == '__main__':
    unittest.main()
