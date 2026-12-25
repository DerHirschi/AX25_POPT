"""UDS1 decisions of 2026-12-22 (doc/protokolle/userdb_sync.md 3.1, 5.2 rules 5a and 7): clearings travel as
tombstones, times more than 10 minutes ahead are set to now, r= is checked before the cursor moves.

Two user DBs in temp dirs play station A and B. Calls and values invented (MD<n>xxx), no user data.
"""
import contextlib
import os
import tempfile
import unittest

from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir
from UserDB import userdb_meta as udb_meta
from UserDB.sync import merge, state, uds1

NOW = udb_meta.now()
T0 = NOW - 7200


def _new_db():
    from UserDB.UserDBmain import UserDB
    return UserDB()


@contextlib.contextmanager
def station_dir():
    """ cwd in a fresh data dir for a second station; the caller keeps the DB object """
    tmp = tempfile.TemporaryDirectory()
    here = os.getcwd()
    try:
        os.chdir(tmp.name)
        os.makedirs(os.path.join('data', 'userdata'))
        yield
    finally:
        os.chdir(here)
        tmp.cleanup()


def wire(db, since, sender):
    """ db answers REQ since=: through the codec and the part collector, like on the wire """
    records, more, rev_to = merge.export_delta(db, since)
    col = uds1.PartCollector()
    out = None
    for data in uds1.encode_parts('DATA', sender, NOW, {'r': str(rev_to)}, records):
        out = col.add(uds1.decode(data))
    return out


class TombstoneTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.a = _new_db()                   # station MD1AAA (sysop clears here)

    def sync(self, src_db, dst_db, sender, own):
        msg = wire(src_db, 0, sender)
        items = merge.preview(dst_db, msg, own_calls=(own,), now=NOW)
        merge.apply(dst_db, items)
        return items

    def test_clearing_travels_and_value_does_not_come_back(self):
        a = self.a
        a.update('MD5ABC', {'name': 'Erika', 'qth': 'Musterstadt'}, 'M', ts=T0, create=True)
        with station_dir():
            b = _new_db()
            self.sync(a, b, 'MD1AAA', 'MD2BBB')
            self.assertEqual('Erika', b.get_entry('MD5ABC', add_new=False).Name)
            with station_dir():
                c = _new_db()                # C got the old value from B before the clearing
                self.sync(b, c, 'MD2BBB', 'MD3CCC')
                self.assertEqual('Erika', c.get_entry('MD5ABC', add_new=False).Name)
                # the sysop of A clears the name in the editor
                ent = a.get_entry('MD5ABC', add_new=False)
                ent.Name = ''
                self.assertEqual(['name'], a.note_local_edit('MD5ABC', 'M'))
                rec = [f for r in merge.export_delta(a, 0)[0] for f in r.fields if f.key == 'name']
                self.assertEqual([('', 'M', '')], [(f.value, f.src, f.origin) for f in rec])
                items = self.sync(a, b, 'MD1AAA', 'MD2BBB')
                self.assertIn(merge.CLEAR, [it.action for it in items if it.key == 'name'])
                self.assertEqual('', b.get_entry('MD5ABC', add_new=False).Name)
                self.assertEqual('Musterstadt', b.get_entry('MD5ABC', add_new=False).QTH)
                # C still sends the old value (origin A): B keeps it out, and B passes the clearing on to C
                items = self.sync(c, b, 'MD3CCC', 'MD2BBB')
                self.assertEqual([merge.LOSE], [it.action for it in items if it.key == 'name'])
                self.assertEqual('', b.get_entry('MD5ABC', add_new=False).Name)
                self.sync(b, c, 'MD2BBB', 'MD3CCC')
                self.assertEqual('', c.get_entry('MD5ABC', add_new=False).Name)
            # B's tombstone back at A: nothing changes, and the old value never returns to A
            self.sync(b, a, 'MD2BBB', 'MD1AAA')
            self.assertEqual('', a.get_entry('MD5ABC', add_new=False).Name)
            old = uds1.Message('DATA', 'MD2BBB', NOW, {}, (uds1.Record('MD5ABC', (
                uds1.Field('name', 'Erika', T0, 'W', 1, 'MD1AAA'),)),))
            self.assertEqual([merge.LOSE], [it.action for it in merge.preview(a, old, ('MD1AAA',), now=NOW)])
            self.assertEqual([merge.LOSE], [it.action for it in merge.preview(b, old, ('MD2BBB',), now=NOW)])

    def test_foreign_origin_not_cleared_and_newer_value_wins(self):
        a = self.a
        a.update('MD5ABC', {'qth': 'Altort'}, 'U', ts=T0, create=True)
        a.update('MD5ABC', {'qth': ''}, 'U', ts=T0 + 60)
        with station_dir():
            b = _new_db()
            b.update('MD5ABC', {'qth': 'Fremdort'}, 'R', ts=T0, origin='MD9XYZ', create=True)
            items = self.sync(a, b, 'MD1AAA', 'MD2BBB')
            self.assertEqual([merge.LOSE], [it.action for it in items if it.key == 'qth'])
            self.assertEqual('Fremdort', b.get_entry('MD5ABC', add_new=False).QTH)
            # a value of another origin, or a newer one of the cleared origin, fills the empty field at A
            for origin, ts, expect in (('MD9XYZ', T0, merge.NEW), ('MD1AAA', T0 + 30, merge.LOSE),
                                       ('MD1AAA', T0 + 120, merge.NEW)):
                m = uds1.Message('DATA', 'MD2BBB', NOW, {}, (uds1.Record('MD5ABC', (
                    uds1.Field('qth', 'Neu', ts, 'R', 0, origin),)),))
                self.assertEqual([expect], [it.action for it in merge.preview(a, m, ('MD1AAA',), now=NOW)],
                                 (origin, ts))

    def test_old_clearing_does_not_empty_newer_value(self):
        self.a.update('MD5ABC', {'name': 'Neu'}, 'R', ts=NOW - 60, origin='MD2BBB', create=True)
        m = uds1.Message('DATA', 'MD2BBB', NOW, {}, (uds1.Record('MD5ABC', (uds1.Field('name', '', T0, 'R'),)),))
        self.assertEqual([merge.LOSE], [it.action for it in merge.preview(self.a, m, ('MD1AAA',), now=NOW)])

    def test_tombstone_gone_after_180_days(self):
        a = self.a
        old = NOW - udb_meta.TOMBSTONE_AGE - 60
        a.update('MD5ABC', {'name': 'Erika'}, 'M', ts=old - 60, create=True)
        a.update('MD5ABC', {'name': ''}, 'M', ts=old)
        self.assertEqual([], [f for r in merge.export_delta(a, 0)[0] for f in r.fields if f.key == 'name'])
        self.assertTrue(udb_meta.wins(a.peek_field('MD5ABC', 'name')[1], 'R', old - 3600, '', False))
        a.save_data()
        a2 = _new_db()
        self.assertNotIn('name', a2.get_entry('MD5ABC', add_new=False).meta)
        # a young tombstone survives save and load
        a2.update('MD5ABC', {'qth': 'Ort'}, 'M', ts=T0)
        a2.update('MD5ABC', {'qth': ''}, 'M', ts=T0 + 1)
        a2.save_data()
        self.assertTrue(udb_meta.is_tombstone(_new_db().get_entry('MD5ABC', add_new=False).meta['qth']))
        self.assertNotIn('qth', _new_db().get_meta('MD5ABC'))           # get_meta: only fields with a value

    def test_learned_clearing_without_meta_makes_no_tombstone(self):
        """ a field emptied by an old writer (no M/U edit) loses its meta as before """
        self.a.update('MD5ABC', {'name': 'Erika'}, 'R', ts=T0, origin='MD2BBB', create=True)
        self.a.get_entry('MD5ABC', add_new=False).Name = '   '
        self.a.changed_since(0)
        self.assertNotIn('name', self.a.get_entry('MD5ABC', add_new=False).meta)


class FutureTimeTest(TmpDataDirMixin, unittest.TestCase):
    def test_more_than_ten_minutes_ahead_set_to_now(self):
        db = _new_db()
        m = uds1.Message('DATA', 'MD2BBB', NOW, {}, (uds1.Record('MD5ABC', (
            uds1.Field('name', 'A', NOW + 599, 'U'), uds1.Field('qth', 'B', NOW + 601, 'U'),
            uds1.Field('zip', '1', NOW + 3 * 3600, 'U'))),))
        self.assertEqual([NOW + 599, NOW, NOW], [it.ts for it in merge.preview(db, m, now=NOW)])


class EmptyFieldTombstoneTest(TmpDataDirMixin, unittest.TestCase):
    """ USERDB-28 (spec d811a2d3): a station whose field is already empty keeps a winning clearing and passes it
        on - else it would travel only over stations that still had the value. """
    def sync(self, src_db, dst_db, sender, own):
        msg = wire(src_db, 0, sender)
        items = merge.preview(dst_db, msg, own_calls=(own,), now=NOW)
        merge.apply(dst_db, items)
        return items

    def test_clearing_travels_over_a_station_without_the_value(self):
        a = _new_db()                                                   # MD1AAA
        a.update('MD5ABC', {'name': 'Erika'}, 'M', ts=T0, create=True)
        with station_dir():
            c = _new_db()                                               # MD3CCC has the name from A
            self.sync(a, c, 'MD1AAA', 'MD3CCC')
            self.assertEqual('Erika', c.get_entry('MD5ABC', add_new=False).Name)
            with station_dir():
                b = _new_db()                                           # MD2BBB knows MD5ABC, never the name
                b.update('MD5ABC', {'qth': 'Musterstadt'}, 'U', ts=T0, create=True)
                ent = a.get_entry('MD5ABC', add_new=False)
                ent.Name = ''
                a.note_local_edit('MD5ABC', 'M')                        # sysop of A clears
                rev = b.current_rev
                items = self.sync(a, b, 'MD1AAA', 'MD2BBB')
                self.assertEqual([merge.TOMB], [it.action for it in items if it.key == 'name'])
                self.assertEqual('', b.get_entry('MD5ABC', add_new=False).Name)
                self.assertTrue(udb_meta.is_tombstone(b.get_entry('MD5ABC', add_new=False).meta['name']))
                self.assertGreater(b.current_rev, rev)                  # so it is in B's next delta
                self.assertNotIn('name', b.get_meta('MD5ABC'))           # nothing shown as a value
                again = self.sync(a, b, 'MD1AAA', 'MD2BBB')             # same clearing again: nothing to do
                self.assertEqual([merge.SAME], [it.action for it in again if it.key == 'name'])
                # B passes it on, C still has the value of the same origin: cleared
                items = self.sync(b, c, 'MD2BBB', 'MD3CCC')
                self.assertEqual([merge.CLEAR], [it.action for it in items if it.key == 'name'])
                self.assertEqual('', c.get_entry('MD5ABC', add_new=False).Name)

    def test_no_new_entry_for_a_clearing_and_sysop_tombstone_stays(self):
        a = _new_db()
        a.update('MD5ABC', {'name': 'Erika'}, 'M', ts=T0, create=True)
        ent = a.get_entry('MD5ABC', add_new=False)
        ent.Name = ''
        a.note_local_edit('MD5ABC', 'M')
        with station_dir():
            b = _new_db()
            items = self.sync(a, b, 'MD1AAA', 'MD2BBB')
            self.assertEqual([merge.SAME], [it.action for it in items if it.key == 'name'])
            self.assertIsNone(b.get_entry('MD5ABC', add_new=False))
            # B's sysop cleared it too (M): a foreign newer clearing does not replace that tombstone
            b.update('MD5ABC', {'qth': 'Ort'}, 'M', ts=T0, create=True)
            b.update('MD5ABC', {'name': 'X'}, 'M', ts=T0)
            b.update('MD5ABC', {'name': ''}, 'M', ts=T0 + 1)
            mine = list(b.get_entry('MD5ABC', add_new=False).meta['name'])
            items = self.sync(a, b, 'MD1AAA', 'MD2BBB')
            self.assertEqual([merge.SAME], [it.action for it in items if it.key == 'name'])
            self.assertEqual(mine, b.get_entry('MD5ABC', add_new=False).meta['name'])

    def test_editor_clearing_right_after_update_is_seen(self):
        """ update() set the value after the drift snapshot: clearing it in the editor must still count """
        a = _new_db()
        a.update('MD5ABC', {'name': 'Erika'}, 'M', ts=T0, create=True)
        a.get_entry('MD5ABC', add_new=False).Name = ''
        self.assertEqual(['name'], a.note_local_edit('MD5ABC', 'M'))
        self.assertTrue(udb_meta.is_tombstone(a.get_entry('MD5ABC', add_new=False).meta['name']))

    def test_update_without_the_flag_keeps_the_old_behaviour(self):
        a = _new_db()
        a.update('MD5ABC', {'qth': 'Ort'}, 'U', ts=T0, create=True)
        self.assertEqual([], a.update('MD5ABC', {'name': ''}, 'W', ts=T0, origin='MD9ZZZ'))
        self.assertNotIn('name', a.get_entry('MD5ABC', add_new=False).meta)
        self.assertEqual([], a.update('MD5ABC', {'name': ''}, 'W', ts=T0, origin='MD9ZZZ', keep_tombstone=True))
        self.assertTrue(udb_meta.is_tombstone(a.get_entry('MD5ABC', add_new=False).meta['name']))


class RangeTest(TmpDataDirMixin, unittest.TestCase):
    def data(self, r):
        return uds1.Message('DATA', 'MD2BBB', NOW, {'r': r} if r is not None else {}, ())

    def test_check_range(self):
        """ S3: r=<to> (the from is always since + 1) """
        self.assertEqual(50, uds1.check_range(self.data('50'), 40))
        self.assertEqual(40, uds1.check_range(self.data('40'), 40))                 # nothing new
        self.assertEqual(100040, uds1.check_range(self.data('100040'), 40))
        for r in ('39', '100041', '2147483648', '41-50', '', 'x', None, '-1'):
            with self.assertRaises(uds1.UDSError, msg=r) as cm:
                uds1.check_range(self.data(r), 40)
            self.assertEqual('range', cm.exception.reason)
        with self.assertRaises(uds1.UDSError):
            uds1.check_range(uds1.Message('REQ', 'MD2BBB', NOW, {'r': '50'}), 40)

    def test_cursor_stays_on_bad_range(self):
        st = state.SyncState()
        self.assertTrue(st.set_cursor('MD2BBB', 40))
        for r in ('39', '900000'):
            with self.assertRaises(uds1.UDSError):
                st.set_cursor_from('MD2BBB', self.data(r), 40)
            self.assertEqual(40, state.SyncState().cursor('MD2BBB'))
        self.assertEqual(60, st.set_cursor_from('MD2BBB', self.data('60'), 40))
        self.assertEqual(60, state.SyncState().cursor('MD2BBB'))

if __name__ == '__main__':
    unittest.main()
