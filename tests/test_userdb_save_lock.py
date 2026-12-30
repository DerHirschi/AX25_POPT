"""KOORDINATION>USERDB-30: save_data (autosave thread) takes a snapshot under the user DB lock and runs json.dumps
and the write outside of it, so port threads and the GUI do not wait for it. Calls invented (MD<n>xxx)."""
import json
import threading
import time
import unittest
from unittest import mock

from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain as udbm


def _call(i):
    letters = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'
    j = i // 10
    return 'MD%d%s%s%s' % (i % 10, letters[j % 26], letters[(j // 26) % 26], letters[(j // 676) % 26])


def _db(n):
    db = udbm.UserDB()
    for i in range(n):
        e = db.get_entry(_call(i), add_new=True)
        e.Name = 'Name %d' % i
        e.routes = [['MD9DIG']]
    return db


class SaveOutsideLockTest(TmpDataDirMixin, unittest.TestCase):
    def test_get_entry_does_not_wait_for_dumps(self):
        db = _db(300)
        real = json.dumps
        started = threading.Event()

        def slow(obj, *a, **k):
            started.set()
            time.sleep(0.5)
            return real(obj, *a, **k)
        with mock.patch.object(udbm.json, 'dumps', slow):
            t = threading.Thread(target=db.save_data)
            t.start()
            self.assertTrue(started.wait(5))
            t0 = time.monotonic()
            db.get_entry(_call(1), add_new=False)
            waited = time.monotonic() - t0
            t.join(10)
        self.assertLess(waited, 0.05)
        with open('data/UserDB.json', encoding='utf-8') as f:
            self.assertEqual('Name 1', json.load(f)[_call(1)]['Name'])

    def test_change_while_dumping_is_not_in_the_file_and_kept(self):
        db = _db(50)
        real = json.dumps
        ent = db.get_entry(_call(2), add_new=False)

        def change_then_dump(obj, *a, **k):
            ent.routes.append(['MD8DIG'])            # a port thread appends while the autosave dumps
            ent.Name = 'Neu'
            return real(obj, *a, **k)
        with mock.patch.object(udbm.json, 'dumps', change_then_dump):
            db.save_data()
        with open('data/UserDB.json', encoding='utf-8') as f:
            saved = json.load(f)[_call(2)]
        self.assertEqual(('Name 2', [['MD9DIG']]), (saved['Name'], saved['routes']))    # the snapshot
        db.save_data()
        with open('data/UserDB.json', encoding='utf-8') as f:
            saved = json.load(f)[_call(2)]
        self.assertEqual(('Neu', [['MD9DIG'], ['MD8DIG']]), (saved['Name'], saved['routes']))

    def test_snapshot_same_as_convert_obj_to_dict(self):
        from cfg.cfg_fnc import convert_obj_to_dict
        db = _db(3)
        ent = db.get_entry(_call(1), add_new=False)
        ent.rights = {'no_login': ['Q']}
        ent.extra_note = 'x'                         # an instance attribute the class does not have
        ent.helper = len                             # callables are left out, as before
        # B19: without the class defaults (SNAPSHOT_KEEP always)
        full = {k: v for k, v in convert_obj_to_dict(ent).items()
                if k in udbm.SNAPSHOT_KEEP or not udbm._is_class_default(type(ent), k, v)}
        self.assertEqual(json.dumps(full), json.dumps(udbm._entry_snapshot(ent)))

    def test_lock_time_measured(self):
        """ not an assertion of speed: prints the lock time of one save (5 000 entries) for the report """
        db = _db(5000)
        held = []
        lock = db._lock

        class Timed:
            def __enter__(self):
                lock.acquire()
                self.t = time.perf_counter()

            def __exit__(self, *exc):
                held.append(time.perf_counter() - self.t)
                lock.release()
        db._lock = Timed()
        t0 = time.perf_counter()
        db.save_data()
        total = time.perf_counter() - t0
        db._lock = lock
        print(f'MEASURE save 5000: total {total:.3f} s, longest lock {max(held):.3f} s')


class BigSaveYieldsTest(TmpDataDirMixin, unittest.TestCase):
    """ bug hunt 12 000 entries: a reader waited 0.9 s during the save (snapshot of all entries under the lock,
        json's C encoder keeps the GIL for a whole dump). Now batches and an entry by entry dump. """

    def test_dump_text_is_the_same_as_json_dumps(self):
        from UserDB.UserDBmain import _dumps_yielding
        data = {'MD1ABC': {'Name': 'Ä "x"', 'routes': [['MD2X', 1]], 'n': None}, 'ALL': {}, 'MD2X-3': {'a': 1.5}}
        self.assertEqual(json.dumps(data), _dumps_yielding(data, step=1))
        self.assertEqual(json.dumps(data), _dumps_yielding(data, step=2))
        self.assertEqual('{}', _dumps_yielding({}))

    def test_lock_is_released_between_batches(self):
        from UserDB import UserDBmain as m
        db = m.UserDB()
        for i in range(1200):
            db.get_entry('MD%dA%s%s' % (i % 10, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'[i % 26],
                                        'ABCDEFGHIJKLMNOPQRSTUVWXYZ'[(i // 26) % 26]), add_new=True)
        holds = []
        real = db._lock

        class Counting:
            def __enter__(self):
                holds.append(1)
                return real.__enter__()

            def __exit__(self, *a):
                return real.__exit__(*a)
        db._lock = Counting()
        with mock.patch.object(m, 'SAVE_BATCH', 100):
            db.save_data()
        db._lock = real
        self.assertGreaterEqual(len(holds), len(db.db) // 100)
        with open('data/UserDB.json', encoding='utf-8') as f:
            self.assertEqual(set(json.load(f)), set(db.db))


if __name__ == '__main__':
    unittest.main()
