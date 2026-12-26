"""'Mark all as read' of the message center (KOORDINATION>GUI-179, DEV-BBS): command bbs.msg_all_read(folder)
(operator, slow, local only, result {count}) -> BbsCenterWrite.all_read -> SQL bbs_web_in_set_read. It marks
exactly the mails the folder shows: pms_in = PN to the own calls without the archive mark, pms_bl = bulletins
without the archive mark, bbs_pn = every PN, bbs_bl = every bulletin; never trashed (DL) or held (H) mails.
Invented calls and mails only."""
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

from bbs import bbs_ui_port_center  # noqa: F401  (registers the commands)
from bbs.bbs_center_write import BbsCenterWrite
from core.ui_port import COMMANDS, CommandRefused, NetSession
from bbs_facade_world import FacadeWorld
from db_fixtures import lock_is_free, make_memory_db

ARCHIVED = 'MC:A'


def add_in(db, n, typ='P', to_call='MD1ABC', new=1, flag='IN'):
    rx = datetime(2026, 12, 24, 18, 0).strftime('%Y-%m-%d %H:%M:%S')
    db.db.conn.execute(
        "INSERT INTO pms_in_msg (BID, from_call, from_bbs, to_call, to_bbs, size, subject, header, msg, time, "
        "rx_time, new, flag, typ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (f'{n}_MD2XYZ', 'MD2XYZ', 'MD2BBS', to_call, 'MD1BBS.#BLN.DEU.EU', 10, b'Test', b'R:hdr', b'text', rx, rx,
         new, flag, typ))
    return f'{n}_MD2XYZ'


def unread(db):
    return sorted(r[0] for r in db.db.conn.execute("SELECT BID FROM pms_in_msg WHERE new = 1;").fetchall())


class World:
    """ a memory DB with one mail of every kind; own call MD1ABC """

    def __init__(self):
        self.db = db = make_memory_db(with_data=False)
        self.own = add_in(db, 1)                                     # PN to the own call
        self.own_ssid = add_in(db, 2, to_call='MD1ABC')
        self.own_read = add_in(db, 3, new=0)
        self.own_arch = add_in(db, 4)
        db.bbs_add_in_marks(self.own_arch, [ARCHIVED])
        self.own_dl = add_in(db, 5, flag='DL')
        self.own_h = add_in(db, 6, flag='H')
        self.other = add_in(db, 7, to_call='MD3CCC')                 # PN to another user
        self.bl = add_in(db, 8, typ='B', to_call='ALLE')
        self.bl_arch = add_in(db, 9, typ='B', to_call='TECH')
        db.bbs_add_in_marks(self.bl_arch, [ARCHIVED])
        self.bl_dl = add_in(db, 10, typ='B', to_call='ALLE', flag='DL')
        bbs = SimpleNamespace(get_db=lambda: db)
        self.writer = BbsCenterWrite(lambda: bbs, own_calls=lambda: ['MD1ABC'])


class TestSql(unittest.TestCase):
    def test_count_and_filter(self):
        w = World()
        self.assertEqual(w.db.bbs_web_in_set_read('P', to_call='MD1ABC', exclude_flags=('DL', 'H'),
                                                  unmarked=ARCHIVED), 2)
        self.assertNotIn(w.own, unread(w.db))
        for bid in (w.own_arch, w.own_dl, w.own_h, w.other, w.bl):
            self.assertIn(bid, unread(w.db), bid)
        self.assertEqual(w.db.bbs_web_in_set_read('P', to_call='MD1ABC', exclude_flags=('DL', 'H'),
                                                  unmarked=ARCHIVED), 0)                 # nothing left: 0
        self.assertTrue(lock_is_free(w.db))

    def test_marked_only(self):
        w = World()
        self.assertEqual(w.db.bbs_web_in_set_read('B', exclude_flags=('DL', 'H'), marked=ARCHIVED), 1)
        self.assertEqual(unread(w.db), sorted([w.own, w.own_ssid, w.own_arch, w.own_dl, w.own_h, w.other, w.bl,
                                               w.bl_dl]))

    def test_db_off(self):
        w = World()
        w.db.db = None
        self.assertIsNone(w.db.bbs_web_in_set_read('P'))


class TestWriter(unittest.TestCase):
    def test_each_folder_exactly_what_it_shows(self):
        cases = (('pms_in', 2, ('own', 'own_ssid')),
                 ('pms_bl', 1, ('bl',)),
                 ('bbs_pn', 4, ('own', 'own_ssid', 'own_arch', 'other')),
                 ('bbs_bl', 2, ('bl', 'bl_arch')))
        for folder, count, gone in cases:
            with self.subTest(folder):
                w = World()
                before = unread(w.db)
                self.assertEqual(w.writer.all_read(folder), (True, count))
                self.assertEqual(sorted(set(before) - set(unread(w.db))), sorted(getattr(w, n) for n in gone))
                self.assertIn(w.own_dl, unread(w.db))                          # trash and hold stay unread
                self.assertIn(w.own_h, unread(w.db))

    def test_other_folders_refused(self):
        w = World()
        for folder in ('important', 'archive', 'trash', 'hold', 'outbox', ''):
            self.assertEqual(w.writer.all_read(folder), (False, 'unknown folder'), folder)
        self.assertEqual(len(unread(w.db)), 9)

    def test_db_failure_fails_closed(self):
        w = World()
        w.db.bbs_web_in_set_read = mock.Mock(return_value=None)
        self.assertEqual(w.writer.all_read('pms_in'), (False, 'all_read failed'))
        w.db.bbs_web_in_set_read = mock.Mock(side_effect=RuntimeError('x'))
        self.assertEqual(w.writer.all_read('pms_in'), (False, 'all_read failed'))


def bbs_of(db):
    """ the BBS for the facade world: a MagicMock (the snapshots of the other BBS modules read it too) """
    bbs = mock.MagicMock()
    bbs.get_db.return_value = db
    bbs.get_status_snapshot.return_value = {}
    return bbs


class TestCommand(unittest.TestCase):
    def setUp(self):
        self.w = World()
        bbs = bbs_of(self.w.db)
        patch = mock.patch('bbs.bbs_center_write.BbsCenterWrite',
                           side_effect=lambda get_bbs: BbsCenterWrite(get_bbs, own_calls=lambda: ['MD1ABC']))
        patch.start()
        self.addCleanup(patch.stop)
        self.world = FacadeWorld(self, bbs, role='operator')
        self.seen = []
        sub = self.world.client.subscribe(lambda kind, fields: self.seen.append((kind, dict(fields))),
                                          kinds={'job_done', 'bbs_changed'})
        self.drain = sub.drain

    def call(self, **args):
        job = self.world.client.call('bbs.msg_all_read', **args)
        self.assertTrue(job)
        self.world.pump()
        self.drain()
        return [f for k, f in self.seen if k == 'job_done' and f['id'] == job][-1]

    def test_operator_slow_local_result(self):
        c = COMMANDS['bbs.msg_all_read']
        self.assertEqual((c.role, c.slow, c.local_only), ('operator', True, True))
        done = self.call(folder='pms_in')
        self.assertTrue(done['ok'], done)
        self.assertEqual(done.get('result'), {'count': 2})
        self.assertIn(('bbs_changed', {'what': 'mail'}), self.seen)
        self.assertEqual(self.call(folder='pms_in').get('result'), {'count': 0})

    def test_bad_folder_is_an_error_and_changes_nothing(self):
        done = self.call(folder='trash')
        self.assertFalse(done['ok'])
        self.assertEqual(len(unread(self.w.db)), 9)

    def test_db_failure_is_an_error(self):
        self.w.db.bbs_web_in_set_read = mock.Mock(return_value=None)
        done = self.call(folder='bbs_pn')
        self.assertEqual((done['ok'], done['error']), (False, 'all_read failed'))

    def test_viewer_and_network_refused(self):
        world = FacadeWorld(self, bbs_of(self.w.db), role='viewer')
        with self.assertRaises(CommandRefused):
            world.client.call('bbs.msg_all_read', folder='pms_in')
        net = NetSession(FacadeWorld(self, bbs_of(self.w.db)).core, 'operator')     # a network admin: S4
        with self.assertRaises(CommandRefused):
            net.call('bbs.msg_all_read', folder='pms_in')
        self.assertEqual(len(unread(self.w.db)), 9)


if __name__ == '__main__':
    unittest.main()
