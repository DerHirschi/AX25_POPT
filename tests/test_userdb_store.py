"""DEV-UserDB R0: characterization tests of UserDB load/save (UserDB/UserDBmain.py).

Pins the behaviour that stays: JSON round trip, fallback to the old pickle file, unknown fields,
SSID lookup. All calls are invented (MD<n>xxx); everything runs in an empty temp data dir.
"""
import json
import os
import pickle
import unittest

from cfg_tmpdir import TmpDataDirMixin


def _write_json(data, path='data/UserDB.json'):
    with open(path, 'w') as file:
        json.dump(data, file)


def _new_db():
    from UserDB.UserDBmain import UserDB
    return UserDB()


class UserDBLoadTest(TmpDataDirMixin, unittest.TestCase):
    def test_no_files_gives_only_all_entry(self):
        db = _new_db()
        self.assertEqual(list(db.db.keys()), ['ALL'])

    def test_json_roundtrip(self):
        _write_json({'MD1ABC': {'call_str': 'MD1ABC', 'Call': 'MD1ABC', 'SSID': 0, 'Name': 'Erika',
                                'QTH': 'Musterstadt', 'LOC': 'JO50AB', 'Connects': 3}})
        db = _new_db()
        ent = db.get_entry('MD1ABC', add_new=False)
        self.assertEqual((ent.Name, ent.QTH, ent.LOC, ent.Connects), ('Erika', 'Musterstadt', 'JO50AB', 3))
        db.save_data()
        db2 = _new_db()
        self.assertEqual(db2.get_entry('MD1ABC', add_new=False).Name, 'Erika')

    def test_unknown_fields_are_dropped_on_load(self):
        # Behaviour of all versions so far (report U12); kept until the format round R2.
        _write_json({'MD1ABC': {'call_str': 'MD1ABC', 'Call': 'MD1ABC', 'SSID': 0, 'no_such_field': 1}})
        db = _new_db()
        self.assertFalse(hasattr(db.get_entry('MD1ABC', add_new=False), 'no_such_field'))

    def test_old_pickle_is_read_when_json_is_missing(self):
        with open('data/UserDB.popt', 'wb') as file:
            pickle.dump({'MD2ABC': {'call_str': 'MD2ABC', 'Call': 'MD2ABC', 'SSID': 0, 'Name': 'Otto'}}, file, 2)
        db = _new_db()
        self.assertEqual(db.get_entry('MD2ABC', add_new=False).Name, 'Otto')

    def test_repair_of_call_and_ssid_from_key(self):
        _write_json({'MD3ABC-2': {'call_str': 'MD3ABC-2', 'Name': 'X'}})
        ent = _new_db().get_entry('MD3ABC-2', add_new=False)
        self.assertEqual((ent.Call, ent.SSID), ('MD3ABC', 2))


class UserDBLookupTest(TmpDataDirMixin, unittest.TestCase):
    def test_ssid_lookup_falls_back_to_base_entry(self):
        db = _new_db()
        base = db.get_entry('MD4ABC', add_new=True)
        self.assertIs(db.get_entry('MD4ABC-7', add_new=True), base)

    def test_ssid_entry_is_preferred_when_it_exists(self):
        db = _new_db()
        ssid_ent = db.get_entry('MD5ABC-1', add_new=True)      # heard with SSID first
        base = db._new_entry('MD5ABC')
        self.assertIsNot(ssid_ent, base)
        self.assertIs(db.get_entry('MD5ABC-1', add_new=False), ssid_ent)

    def test_invalid_call_is_not_added(self):
        db = _new_db()
        self.assertFalse(db.get_entry('MD1ABCDEFG', add_new=True))
        self.assertNotIn('MD1ABCDEFG', db.db)


class UserDBSaveTest(TmpDataDirMixin, unittest.TestCase):
    def test_save_writes_all_fields_of_each_entry(self):
        from UserDB.UserDBmain import Client
        db = _new_db()
        db.get_entry('MD6ABC', add_new=True).Name = 'Anna'
        db.save_data()
        with open('data/UserDB.json') as file:
            data = json.load(file)
        self.assertEqual(data['MD6ABC']['Name'], 'Anna')
        fields = {a for a in dir(Client) if '__' not in a and not callable(getattr(Client, a))}
        self.assertTrue(fields <= set(data['MD6ABC']))
        self.assertEqual(sorted(os.listdir('data')), ['UserDB.json', 'userdata'])


if __name__ == '__main__':
    unittest.main()
