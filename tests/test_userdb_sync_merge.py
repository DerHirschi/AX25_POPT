"""A3 S1: UDS1 delta, preview, apply and cursor with the real UserDB (doc/protokolle/userdb_sync.md 3 and 5.2).

Two user DBs in temp dirs play station A and B. Calls and values invented (MD<n>xxx), no user data.
"""
import json
import os
import stat
import tempfile
import unittest

from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir
from UserDB.sync import merge, state, uds1

T0 = 1798000000
NOW = T0 + 3600


def _new_db():
    from UserDB.UserDBmain import UserDB
    return UserDB()


def send(db, since, sender='MD2BBB', key=None, limit=uds1.MAX_RECORDS):
    """ B answers REQ since=: all parts through the codec and the collector, like on the wire. """
    records, more, rev_to = merge.export_delta(db, since, limit)
    params = {'r': str(rev_to)}
    if more:
        params['m'] = '1'
    col = uds1.PartCollector()
    out = None
    for wire in uds1.encode_parts('DATA', sender, NOW, params, records, key):
        out = col.add(uds1.decode(wire, key))
    return out, rev_to


class SyncTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.db = _new_db()              # station A (receiver) in the temp dir
        self.db.get_entry('MD1AAA', add_new=True)

    def items(self, msg, cap=merge.DEFAULT_CAP, own=('MD1AAA',)):
        return merge.preview(self.db, msg, own_calls=own, cap=cap, now=NOW)

    def msg(self, *records, sender='MD2BBB'):
        return uds1.Message('DATA', sender, NOW, {}, tuple(records))

    @staticmethod
    def rec(call, *fields):
        return uds1.Record(call, tuple(fields))

    def act(self, items, key):
        return [it.action for it in items if it.key == key]

    def test_export_only_public_fields_with_meta(self):
        ent = self.db.get_entry('MD1AAA', add_new=False)
        ent.Email = 'x@example.org'
        ent.Info = 'private note'
        ent.rights = 'admin'
        ent.telnet_pw_hash = 'h'
        self.db.update('MD1AAA', {'name': 'Otto', 'qth': 'Musterstadt', 'typ': 'NODE'}, 'U', ts=T0)
        records, more, rev_to = merge.export_delta(self.db, 0)
        self.assertFalse(more)
        self.assertEqual(rev_to, self.db.current_rev)
        wire = uds1.encode('DATA', 'MD1AAA', NOW, {}, records)
        for secret in (b'example.org', b'private', b'admin', b'Email'):
            self.assertNotIn(secret, uds1.decode(wire).__repr__().encode())
        keys = {f.key for r in records for f in r.fields}
        self.assertEqual(keys, {'name', 'qth', 'typ'})
        self.assertEqual(merge.export_delta(self.db, rev_to)[0], [])                  # nothing new

    def test_typ_sysop_never_sent_nor_taken(self):
        """ SECURITY>USERDB-3 SOLL-1: SYSOP is a local key (chiefs list, name handling) """
        self.db.update('MD1AAA', {'typ': 'SYSOP', 'name': 'Otto'}, 'M', ts=T0)
        records, _more, _rev = merge.export_delta(self.db, 0)
        self.assertEqual({f.key for r in records for f in r.fields}, {'name'})
        m = self.msg(self.rec('MD5ABC', uds1.Field('typ', 'SYSOP', T0, 'U')),
                     self.rec('MD6ABC', uds1.Field('typ', 'NODE', T0, 'U')))
        items = self.items(m, cap='U')
        self.assertEqual([it.action for it in items], [merge.INVALID, merge.NEW])
        merge.apply(self.db, items)
        self.assertIsNone(self.db.get_entry('MD5ABC', add_new=False))

    def test_delta_limit_and_cursor(self):
        for i in range(12):
            self.db.update('MD3A%s' % 'ABCDEFGHIJKL'[i], {'qth': 'Ort %d' % i}, 'U', ts=T0, create=True)
        first, more, rev_to = merge.export_delta(self.db, 0, limit=5)
        self.assertEqual((len(first), more), (5, True))
        rest, more2, rev_to2 = merge.export_delta(self.db, rev_to, limit=500)
        self.assertFalse(more2)
        calls = {'MD3A%s' % c for c in 'ABCDEFGHIJKL'}
        self.assertLessEqual(calls, {r.call for r in first} | {r.call for r in rest})
        self.assertFalse({r.call for r in first} & {r.call for r in rest})
        self.assertGreater(rev_to2, rev_to)

    def test_rank_rules_in_preview(self):
        self.db.update('MD1AAA', {'name': 'Sysop', 'qth': 'Selbst', 'zip': '12345'}, 'M', ts=T0)
        self.db.update('MD1AAA', {'qth': 'Selbst'}, 'U', ts=T0)          # same value: stays M (only better)
        self.db.update('MD4AAA', {'name': 'Eigen'}, 'U', ts=T0, create=True)
        self.db.update('MD4AAA', {'qth': 'Gelernt'}, 'A', ts=T0, create=True)
        m = self.msg(self.rec('MD1AAA', uds1.Field('name', 'Fremd', NOW, 'M', 0, 'MD2BBB')),
                     self.rec('MD4AAA', uds1.Field('name', 'Neuer', NOW, 'U', 0, 'MD4AAA'),
                              uds1.Field('qth', 'Besser', T0 - 99, 'W', 0, 'MD2BBB')))
        items = self.items(m)
        self.assertEqual(self.act(items, 'name'), [merge.LOSE])               # U only by U (cap W)
        self.assertNotIn('MD1AAA', {it.call for it in items})                 # own entry: left out (F3)
        self.assertEqual(self.act(items, 'qth'), [merge.REPLACE])             # W beats A, even when older
        self.assertTrue(all(it.src != 'M' for it in items))
        trusted = self.items(m, cap='M')                                      # cap M is treated as U
        self.assertEqual([it.src for it in trusted], ['U', 'W'])
        self.assertEqual(self.act(trusted, 'name'), [merge.REPLACE])

    def test_apply_and_idempotent(self):
        m = self.msg(self.rec('MD5ABC', uds1.Field('name', 'Erika', T0, 'U', 0, 'MD5ABC'),
                              uds1.Field('loc', 'jo50ab', T0, 'U', 0, 'MD5ABC')),
                     self.rec('MD5ABC-7', uds1.Field('typ', 'NODE', T0, 'A', 0, 'MD2BBB')))
        items = self.items(m)
        self.assertEqual([it.action for it in items], [merge.NEW] * 3)
        self.assertTrue(all(it.new_entry for it in items))
        self.assertEqual(merge.apply(self.db, items), 3)
        self.assertEqual(self.db.get_entry('MD5ABC', add_new=False).LOC, 'JO50AB')
        self.assertEqual(self.db.get_entry('MD5ABC-7', add_new=False).TYP, 'NODE')
        meta = self.db.get_meta('MD5ABC')['name']
        self.assertEqual((meta['src'], meta['origin'], meta['hops']), ('W', 'MD5ABC', 1))
        again = self.items(m)
        self.assertEqual([it.action for it in again], [merge.SAME] * 3)
        self.assertEqual(merge.apply(self.db, again), 0)

    def test_selected_only(self):
        m = self.msg(self.rec('MD5ABC', uds1.Field('name', 'Erika', T0, 'U'), uds1.Field('qth', 'Ort', T0, 'U')))
        items = self.items(m)
        self.assertEqual(merge.apply(self.db, items, selected=[1, 99, -1]), 1)
        self.assertEqual(self.db.get_entry('MD5ABC', add_new=False).Name, '')

    def test_invalid_values_and_calls(self):
        m = self.msg(self.rec('MD5ABC', uds1.Field('loc', 'XX99', T0, 'U'), uds1.Field('typ', 'KAISER', T0, 'U'),
                              uds1.Field('http', 'ftp://x', T0, 'U'),
                              uds1.Field('home_bbs', 'MD5ABC@' + 'A' * 70, T0, 'U')),
                     self.rec('MD6ABC', uds1.Field('zip', 'Z' * 30, T0, 'U')))
        items = self.items(m)
        self.assertEqual([it.action for it in items], [merge.INVALID] * 4 + [merge.NEW])
        lone = self.items(self.msg(self.rec('MD5ABC', uds1.Field('home_bbs', '@MD1BBS.#XX.EU', T0, 'U'))))
        self.assertEqual(lone[0].action, merge.INVALID)                       # '@...' names no station
        self.assertEqual(items[4].value, 'Z' * 10)                            # text fields are cut
        self.assertEqual(merge.apply(self.db, items), 1)
        self.assertIsNone(self.db.get_entry('MD5ABC', add_new=False))

    def test_future_time_and_own_origin(self):
        m = self.msg(self.rec('MD5ABC', uds1.Field('name', 'Zukunft', NOW + 5 * 86400, 'U', 0, 'MD5ABC'),
                              uds1.Field('qth', 'Zurueck', T0, 'R', 0, 'MD1AAA-3')))
        items = self.items(m)
        self.assertEqual(items[0].ts, NOW)
        old = self.items(self.msg(self.rec('MD5ABC', uds1.Field('name', 'Alt', -10 ** 12, 'U'))))
        self.assertEqual(old[0].ts, merge.MIN_TS)                             # very old: set to 2020
        self.assertEqual(items[1].origin, '')                                 # our own value came back

    def test_home_bbs_of_local_user_goes_to_check_list(self):
        self.db.update('MD7ABC', {'home_bbs': 'MD7ABC@MD1AAA.#XX.DEU.EU'}, 'R', ts=T0, create=True)
        self.db.update('MD8ABC', {'home_bbs': 'MD8ABC@MD9BBS.#XX.DEU.EU'}, 'R', ts=T0, create=True)
        m = self.msg(self.rec('MD7ABC', uds1.Field('home_bbs', 'MD7ABC@MD2BBB.#XX.DEU.EU', NOW, 'W')),
                     self.rec('MD8ABC', uds1.Field('home_bbs', 'MD8ABC@MD2BBB.#XX.DEU.EU', NOW, 'W')))
        items = self.items(m)
        self.assertEqual([it.action for it in items], [merge.CHECK, merge.REPLACE])
        merge.apply(self.db, items)
        self.assertEqual(self.db.get_PRmail('MD7ABC'), 'MD7ABC@MD1AAA.#XX.DEU.EU')

    def test_clear_only_same_origin(self):
        self.db.update('MD5ABC', {'qth': 'Ort', 'zip': '111'}, 'R', ts=T0, origin='MD2BBB', create=True)
        self.db.update('MD5ABC', {'name': 'Otto'}, 'R', ts=T0, origin='MD3CCC', create=True)
        m = self.msg(self.rec('MD5ABC', uds1.Field('qth', '', NOW, 'R', 0, 'MD2BBB'),
                              uds1.Field('name', '', NOW, 'R', 0, 'MD2BBB'),
                              uds1.Field('land', '', NOW, 'R', 0, 'MD2BBB')))
        items = self.items(m)
        # land is empty here: the clearing is kept as tombstone (spec d811a2d3), not counted as a change
        self.assertEqual([it.action for it in items], [merge.CLEAR, merge.LOSE, merge.TOMB])
        self.assertEqual(merge.apply(self.db, items), 1)
        ent = self.db.get_entry('MD5ABC', add_new=False)
        self.assertEqual((ent.QTH, ent.Name, ent.ZIP), ('', 'Otto', '111'))

    def test_clear_with_our_own_origin_refused(self):
        """ a partner names our call as origin of a clear: never applied (it would clear even a self entry U) """
        self.db.update('MD5ABC', {'name': 'Selbst', 'qth': 'Hier'}, 'U', ts=T0, create=True)
        self.db.update('MD5ABC', {'zip': '111'}, 'A', ts=T0)
        m = self.msg(self.rec('MD5ABC', uds1.Field('name', '', NOW, 'W', 0, 'MD1AAA'),
                              uds1.Field('qth', '', NOW, 'I', 0, 'MD1AAA-5'),
                              uds1.Field('zip', '', NOW, 'W', 0, 'MD1AAA'),
                              uds1.Field('land', '', NOW, 'W', 0, 'MD1AAA')))
        items = self.items(m)
        self.assertEqual([merge.LOSE, merge.LOSE, merge.LOSE, merge.SAME], [it.action for it in items])
        self.assertEqual(0, merge.apply(self.db, items))
        ent = self.db.get_entry('MD5ABC', add_new=False)
        self.assertEqual(('Selbst', 'Hier', '111'), (ent.Name, ent.QTH, ent.ZIP))
        # the header sender itself claiming to be us gives the same origin
        m2 = uds1.Message('DATA', 'MD1AAA', NOW, {}, (self.rec('MD5ABC', uds1.Field('name', '', NOW, 'W')),))
        self.assertEqual([merge.LOSE], [it.action for it in self.items(m2)])

    def test_new_entry_limit(self):
        old = merge.MAX_NEW
        merge.MAX_NEW = 3
        try:
            recs = [self.rec('MD5A%sA' % c, uds1.Field('name', 'N', T0, 'U'), uds1.Field('qth', 'Q', T0, 'U'))
                    for c in 'ABCDE']
            items = self.items(self.msg(*recs))
        finally:
            merge.MAX_NEW = old
        self.assertEqual(merge.summary(items), {merge.NEW: 6, merge.LIMIT: 4})

    def test_two_stations_end_to_end(self):
        """ A fetches from B over the codec (parts, signature), applies, sets the cursor; again = nothing. """
        a = self.db
        a.update('MD1AAA', {'name': 'Anton'}, 'M', ts=T0)
        b_dir = tempfile.TemporaryDirectory()
        here = os.getcwd()
        try:
            os.chdir(b_dir.name)
            os.makedirs(os.path.join('data', 'userdata'))
            b = _new_db()
            for i in range(60):
                b.update('MD2%sA%d' % ('ABCDEFGHIJKLMNOPQRSTUVWXYZ'[i % 26], i // 26),
                         {'name': 'Name %d' % i, 'qth': 'Ort', 'home_bbs': 'MD2BBB.#XX.DEU.EU'}, 'U', ts=T0,
                         create=True)
            b.update('MD1AAA', {'name': 'Fremd', 'qth': 'Von B'}, 'U', ts=T0, create=True)
            msg, rev_to = send(b, 0, key=b'k')
        finally:
            os.chdir(here)
            b_dir.cleanup()
        st = state.SyncState()
        dropped = []
        items = merge.preview(a, msg, own_calls=('MD1AAA',), now=NOW, dropped=dropped)
        summary = merge.summary(items)
        self.assertEqual(dropped, [2])                                        # A's own entry: not even offered
        self.assertNotIn('MD1AAA', {it.call for it in items})
        self.assertEqual(merge.apply(a, items), summary[merge.NEW])
        self.assertTrue(st.set_cursor('MD2BBB', rev_to, full=True, now=NOW))
        self.assertEqual(state.SyncState().cursor('MD2BBB'), rev_to)
        self.assertEqual(a.get_entry('MD1AAA', add_new=False).Name, 'Anton')
        self.assertEqual(a.get_entry('MD1AAA', add_new=False).QTH, '')        # own entry: nothing from B
        self.assertEqual(merge.summary(merge.preview(a, msg, own_calls=('MD1AAA',), now=NOW)),
                         {merge.SAME: summary[merge.NEW]})
        # A answers a REQ from B: values that came from B go back with origin B and change nothing there
        back, _ = send(a, 0, sender='MD1AAA')
        origins = {f.origin for r in back.records for f in r.fields if r.call.startswith('MD2')}
        self.assertEqual(origins, {'MD2BBB'})


class StateTest(TmpDataDirMixin, unittest.TestCase):
    def test_cursor_file(self):
        st = state.SyncState()
        self.assertEqual(st.cursor('MD2BBB'), 0)
        self.assertTrue(st.set_cursor('md2bbb', 40))
        self.assertTrue(st.set_cursor('MD2BBB', 30))                          # never backwards
        self.assertFalse(st.set_cursor('not a call', 1))
        self.assertFalse(st.set_cursor('MD2BBB', -1))
        self.assertEqual(state.SyncState().cursor('MD2BBB'), 40)
        self.assertEqual(stat.S_IMODE(os.stat(st.path).st_mode), 0o600)
        st.reset('MD2BBB')
        self.assertEqual(state.SyncState().partners(), [])

    def test_broken_file(self):
        path = os.path.join('data', state.STATE_FILE)
        for content in ('{broken', '[]', json.dumps({'partners': {'MD2BBB': {'cursor': -5, 'x': 1},
                                                                  'bad call': {'cursor': 1}}})):
            with open(path, 'w') as f:
                f.write(content)
            st = state.SyncState()
            self.assertEqual(st.cursor('MD2BBB'), 0)
            self.assertNotIn('bad call', st.partners())


if __name__ == '__main__':
    unittest.main()
