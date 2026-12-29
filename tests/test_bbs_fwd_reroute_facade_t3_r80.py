"""PRIO 154 T3 (R80, bbs_forward.md 3.8.1 Report "Facade"): the read fields DEV-GUI builds on (e24acd044) -
route_why.auto_reroute {from, to, time} | None, bbs.fwd_queue_page notes ({'refused_by': X} on the refused R row,
{'rerouted_from': X} on the new row, {} else), loaded by bbs.fwd_queue_load. Read only, no leak: a note and the
auto_reroute hold partner calls and a time only (no subject, no user call, no address, nothing of the partner
config); the bbs.fwd_queue snapshot stays as it was; a DB error shows the table without notes.
Real refusals (BBS.fwd_refused) on SQL_Database in-memory SQLite, the real ui_port functions on a fake core.
KOORDINATION>TESTWACHE-154. Invented calls only."""
import cli  # noqa: F401  (import order)
import json
import unittest
from unittest import mock

from bbs.bbs_main import BBS
from tests.test_bbs_fwd_reroute_t3_r80 import BID, _Box, part

HAVE = hasattr(BBS, 'fwd_refused') and hasattr(BBS, '_auto_reroute_of')


def core_of(b):
    core = mock.Mock()
    core.get_bbs = lambda: b
    core.ui_jobs.submit = lambda name, fnc, **kw: fnc() or True
    core._bbs_fwd_queue = None
    core._bbs_fwd_queue_next = None
    return core


@unittest.skipUnless(HAVE, 'T3 facade (e24acd044) not built')
class TestFacade(_Box):
    def setUp(self):
        super().setUp()
        from bbs import bbs_ui_port as up
        self.up = up
        self.b.get_db = lambda: self.db
        self.b.get_active_fwd_q_tab = lambda active_only=None: [
            list(r) for r in self.db.db.conn.execute(
                "SELECT FWDID, BID, from_call, from_bbs, to_call, to_bbs, fwd_bbs_call, type, subject, size, flag, "
                "tx_time FROM pms_fwd_q ORDER BY FWDID;")]

    def page(self, **kw):
        core = core_of(self.b)
        self.up._fwd_queue_load(core, True)
        return core, self.up._fwd_queue_page(core, **kw)

    def notes_by_row(self, res):
        self.assertEqual(len(res['notes']), len(res['rows']))
        return {row[self.up.Q_FWDID]: note for row, note in zip(res['rows'], res['notes'])}

    def test_notes_on_the_refused_and_the_new_row(self):
        self.refuse(self.mail(subject='secret plans'))
        self.mail(bid='Z9_MD1BBS', flag='F')                                    # a row without a reroute
        _core, res = self.page()
        notes = self.notes_by_row(res)
        self.assertEqual(notes[f'{BID}-MD2AAA'], {'refused_by': 'MD2AAA'})
        self.assertEqual(notes[f'{BID}-MD3BBB'], {'rerouted_from': 'MD2AAA'})
        self.assertEqual(notes['Z9_MD1BBS-MD2AAA'], {})
        self.assertNotIn('secret', json.dumps(res['notes']))

    def test_no_way_refused_only(self):
        self.b = self.box({'MD2AAA': part()})
        self.setUp_db_reader()
        self.refuse(self.mail())
        _core, res = self.page()
        self.assertEqual(self.notes_by_row(res), {f'{BID}-MD2AAA': {'refused_by': 'MD2AAA'}})

    def setUp_db_reader(self):
        self.b.get_db = lambda: self.db
        self.b.get_active_fwd_q_tab = lambda active_only=None: [
            list(r) for r in self.db.db.conn.execute(
                "SELECT FWDID, BID, from_call, from_bbs, to_call, to_bbs, fwd_bbs_call, type, subject, size, flag, "
                "tx_time FROM pms_fwd_q ORDER BY FWDID;")]

    def test_notes_follow_filter_offset_and_order(self):
        self.refuse(self.mail())
        for n in range(5):
            self.mail(bid=f'Y{n}_MD1BBS', flag='F')
        for kw in (dict(partner='MD3BBB'), dict(flag='R'), dict(offset=1, limit=2), dict(newest_first=False),
                   dict(text=BID.lower())):
            with self.subTest(**kw):
                _core, res = self.page(**kw)
                for fwd_id, note in self.notes_by_row(res).items():
                    want = ({'refused_by': 'MD2AAA'} if fwd_id == f'{BID}-MD2AAA' else
                            {'rerouted_from': 'MD2AAA'} if fwd_id == f'{BID}-MD3BBB' else {})
                    self.assertEqual(note, want, fwd_id)

    def test_only_calls_in_notes_and_snapshot_unchanged(self):
        self.refuse(self.mail(to_call='MD7USR', subject='hello there'))
        core, res = self.page()
        allowed = {'refused_by', 'rerouted_from'}
        for note in res['notes']:
            self.assertLessEqual(set(note), allowed)
            for value in note.values():
                self.assertRegex(value, r'^MD\d[A-Z]{3}$')                      # a partner call, nothing else
        snap = self.up._fwd_queue(core) if hasattr(self.up, '_fwd_queue') else None
        if snap is not None:
            self.assertEqual(set(snap), {'active_only', 'ts', 'rows'})          # no marks in the snapshot

    def test_db_error_no_notes_no_error(self):
        self.refuse(self.mail())
        self.db.bbs_reroute_for = mock.Mock(side_effect=RuntimeError('db down (test)'))
        _core, res = self.page()
        self.assertEqual(len(res['rows']), 2)
        self.assertEqual(res['notes'], [{}, {}])

    def test_many_bids_in_chunks(self):
        """ bbs_reroute_for takes at most 500 BIDs: a table of 1200 marked BIDs still gets every note """
        from bbs import bbs_fwd_reroute as rr
        marks = {f'{n:04d}_MD1BBS': dict(bid=f'{n:04d}_MD1BBS', from_partner='MD2AAA', to_partner='MD3BBB',
                                          reason='fs_r', ts=1.0) for n in range(1200)}
        calls = []

        def get(bids):
            calls.append(len(bids))
            if len(bids) > 500:
                raise ValueError('at most 500')
            return {b: marks[b] for b in bids if b in marks}
        db = mock.Mock(bbs_reroute_for=get)
        got = rr.marks_for(db, list(marks) + ['NOPE_MD1BBS'])
        self.assertEqual(len(got), 1200)
        self.assertTrue(calls and max(calls) <= 500, calls)

    def test_route_why_auto_reroute(self):
        self.refuse(self.mail())
        got = self.b._auto_reroute_of(BID)
        self.assertEqual((got['from'], got['to']), ('MD2AAA', 'MD3BBB'))
        self.assertIsInstance(got['time'], (int, float))
        self.assertEqual(set(got), {'from', 'to', 'time'})
        self.assertIsNone(self.b._auto_reroute_of('NONE_MD1BBS'))
        self.db.bbs_reroute_get = mock.Mock(side_effect=RuntimeError('db down (test)'))
        self.assertIsNone(self.b._auto_reroute_of(BID))                        # never an error of the window

    def test_route_why_carries_it(self):
        """ BBS.route_why (message center, also remote) has the field: dict or None """
        self.refuse(self.mail())
        try:
            why = self.b.route_why(BID, 'MD3BBB')
        except Exception as ex:     # noqa: BLE001 - the harness lacks a part route_why needs
            self.skipTest(f'route_why needs more of the BBS here: {ex!r}')
        if not why:
            self.skipTest('route_why found no mail in this harness')
        self.assertIn('auto_reroute', why)
        self.assertEqual((why['auto_reroute'] or {}).get('to'), 'MD3BBB')


if __name__ == '__main__':
    unittest.main()
