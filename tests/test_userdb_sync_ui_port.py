"""UDS1 S3c (PRIO 91): the facade udbsync.* - all admin, local only, never a key out (except key_new's one
result), JobFailed error keys with texts, audit lines without key or values. Two stations wired back to back as in
tests/test_userdb_sync_s3 (no PRP). Calls and values invented (MD<n>xxx), keys made up here, no user data."""
import os
import threading
import time
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports, as the Testwache tests)
import UserDB.userdb_sync_ui_port  # noqa: F401  registers the udbsync.* area
from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir
from core.ui_port import COMMANDS, QUERIES, CommandRefused, LocalClient, QueryRefused
from test_ui_port_s2_facade import fake_core
from test_userdb_sync_s3 import Clock, Station, wire
from ui_port_area_check import AreaContract
from UserDB.sync import hub as hub_mod

KEY = 'c0ffee00' * 8
NAMES_Q = ('udbsync.partners', 'udbsync.status', 'udbsync.reviews', 'udbsync.review', 'udbsync.link')
NAMES_C = ('udbsync.partner_set', 'udbsync.partner_remove', 'udbsync.key_new', 'udbsync.key_set',
           'udbsync.key_clear', 'udbsync.fetch', 'udbsync.offer', 'udbsync.apply',
           'udbsync.discard')


class Rec:
    def __init__(self):
        self.got = []

    def __call__(self, kind, fields):
        self.got.append((kind, fields))


class Base(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.clock = Clock()
        self.a = Station(os.getcwd(), 'a', 'MD1AAA', self.clock)
        self.b = Station(os.getcwd(), 'b', 'MD2BBB', self.clock)
        hub_mod.reset()
        hub_mod._HOLD['hub'] = self.a.hub
        self.addCleanup(hub_mod.reset)
        self.core = fake_core()
        self.core.get_userDB = lambda: self.a.db
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()
        self.admin = LocalClient(self.core)
        self.op = LocalClient(self.core, role='operator')
        self.rec = Rec()
        self.admin.subscribe(self.rec, kinds={'job_done'})
        self.sec = mock.Mock()
        patcher = mock.patch('core.security.get_security', return_value=self.sec)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_cmd(self, name, **args):
        job = self.admin.call(name, **args)
        self.core.ui_jobs.run_fast()
        end = time.monotonic() + 5
        while time.monotonic() < end:
            self.core.ui_events.drain_owned()
            done = [f for k, f in self.rec.got if k == 'job_done' and f.get('id') == job]
            if done:
                return done[-1]
            time.sleep(0.01)
        self.fail(f'{name}: no job_done')


class TestContract(TmpDataDirMixin, AreaContract, unittest.TestCase):
    MODULE = 'UserDB.userdb_sync_ui_port'
    AREA = 'udbsync'
    SAMPLE_ARGS = {'call': 'MD2BBB', 'cap': 'W', 'enabled': True, 'key': KEY, 'full': False, 'id': 1, 'offset': 0,
                   'partner': 'MD2BBB'}

    def make_core(self):
        hub_mod.reset()
        self.addCleanup(hub_mod.reset)
        st = Station(os.getcwd(), 'c', 'MD1AAA', Clock())
        hub_mod._HOLD['hub'] = st.hub
        core = fake_core()
        core.get_userDB = lambda: st.db
        return core


class TestFacade(Base):
    def test_roles_local_only_not_net(self):
        for n in NAMES_Q:
            self.assertEqual((QUERIES[n].role, QUERIES[n].local_only), ('admin', True), n)
        for n in NAMES_C:
            self.assertEqual((COMMANDS[n].role, COMMANDS[n].local_only), ('admin', True), n)
        from test_ui_port_s2_security import NET_COMMANDS, NET_QUERIES
        self.assertFalse(set(NAMES_Q + NAMES_C) & (set(NET_QUERIES) | set(NET_COMMANDS)))
        with self.assertRaises(QueryRefused):
            self.op.query('udbsync.partners')
        with self.assertRaises(CommandRefused):
            self.op.call('udbsync.fetch', call='MD2BBB')
        from core.ui_port import areas
        self.assertIn('UserDB.userdb_sync_ui_port', areas.AREA_MODULES)

    def test_partner_mail_direct(self):
        """ PRIO 122 S4: mail_direct 1/0 sets the switch, -1 (default) keeps it; it is audited """
        self.run_cmd('udbsync.partner_set', call='MD2BBB')
        self.assertIs(self.admin.query('udbsync.partners')[0]['apply_mail_direct'], False)
        self.assertTrue(self.run_cmd('udbsync.partner_set', call='MD2BBB', mail_direct=1)['ok'])
        self.run_cmd('udbsync.partner_set', call='MD2BBB', cap='C')
        self.assertIs(self.admin.query('udbsync.partners')[0]['apply_mail_direct'], True)
        self.run_cmd('udbsync.partner_set', call='MD2BBB', mail_direct=0)
        self.assertIs(self.admin.query('udbsync.partners')[0]['apply_mail_direct'], False)

    def test_partner_and_key_never_out(self):
        self.assertTrue(self.run_cmd('udbsync.partner_set', call='md2bbb', cap='C')['ok'])
        self.assertTrue(self.run_cmd('udbsync.key_set', call='MD2BBB', key=KEY)['ok'])
        (p,) = self.admin.query('udbsync.partners')
        self.assertEqual((p['call'], p['cap'], p['key_set'], p['link']), ('MD2BBB', 'C', True, False))
        self.assertNotIn(KEY, repr(p) + repr(self.rec.got) + repr(self.sec.mock_calls))
        done = self.run_cmd('udbsync.key_new', call='MD2BBB')
        new = done['result']['key']
        self.assertEqual(len(new), 64)
        self.assertNotIn(new, repr(self.sec.mock_calls) + repr(self.admin.query('udbsync.partners')))
        self.assertTrue(self.run_cmd('udbsync.key_clear', call='MD2BBB')['ok'])
        self.assertFalse(self.admin.query('udbsync.partners')[0]['key_set'])
        self.assertTrue(self.run_cmd('udbsync.partner_remove', call='MD2BBB')['ok'])
        self.assertEqual(self.admin.query('udbsync.partners'), [])

    def test_error_keys_have_texts(self):
        cases = (('udbsync.partner_set', dict(call='KEIN CALL'), 'uds_err_call'),
                 ('udbsync.partner_set', dict(call='MD2BBB', cap='M'), 'uds_err_cap'),
                 ('udbsync.key_set', dict(call='MD2BBB', key='zz'), 'uds_err_key'),
                 ('udbsync.key_set', dict(call='MD9ZZZ', key=KEY), 'uds_not_partner'),
                 ('udbsync.fetch', dict(call='MD9ZZZ'), 'uds_not_partner'),
                 ('udbsync.discard', dict(id=4711), 'uds_no_review'),
                 ('udbsync.apply', dict(id=0), 'uds_no_review'))
        self.run_cmd('udbsync.partner_set', call='MD2BBB')
        from fnc.str_fnc import get_strTab
        for name, args, key in cases:
            with self.subTest(name, **{k: str(v) for k, v in args.items()}):
                done = self.run_cmd(name, **args)
                self.assertFalse(done['ok'])
                self.assertEqual(done['error'], key)
                self.assertNotEqual(get_strTab(key, 0), key)
        self.assertEqual(self.run_cmd('udbsync.fetch', call='MD2BBB')['error'], 'uds_no_link')

    def test_fetch_review_pages_apply(self):
        self.run_cmd('udbsync.partner_set', call='MD2BBB')
        self.b.partners.set_partner('MD1AAA')
        for i in range(250):
            call = 'MD%d%s' % (i % 9 + 1, ''.join(chr(65 + (i // 26 ** k) % 26) for k in range(3)))
            self.b.db.update(call, {'name': f'N\x1b{i}'}, 'U', ts=int(self.clock()) - 100, create=True)
        wire(self.a, self.b)
        self.assertTrue(self.run_cmd('udbsync.fetch', call='MD2BBB', full=True)['ok'])
        (rev,) = self.admin.query('udbsync.reviews')
        page = self.admin.query('udbsync.review', id=rev['id'])
        self.assertEqual(len(page['items']), 200)
        self.assertTrue(page['more'])
        self.assertNotIn('\x1b', repr(page))
        rest = self.admin.query('udbsync.review', id=rev['id'], offset=200)
        self.assertEqual(page['total'], 200 + len(rest['items']))
        self.assertFalse(rest['more'])
        done = self.run_cmd('udbsync.apply', id=rev['id'], selected=[0, 1])
        self.assertTrue(done['ok'], done)
        self.assertEqual(done['result'], {'changed': 2, 'warning': ''})
        self.assertEqual(self.admin.query('udbsync.reviews'), [])
        self.assertGreater(self.admin.query('udbsync.partners')[0]['cursor'], 0)
        self.assertFalse(self.run_cmd('udbsync.apply', id=rev['id'])['ok'])        # gone after apply

    # -- partner list without a QSO (L1-L5, USERDB-34)
    def test_partners_times_and_open_reviews(self):
        self.run_cmd('udbsync.partner_set', call='MD2BBB')
        (p,) = self.admin.query('udbsync.partners')
        self.assertEqual((p['last_fetch'], p['last_offer'], p['reviews']), (0, 0, 0))
        self.b.partners.set_partner('MD1AAA')
        self.b.db.update('MD5ABC', {'name': 'Erika'}, 'U', ts=int(self.clock()) - 100, create=True)
        wire(self.a, self.b)
        self.run_cmd('udbsync.fetch', call='MD2BBB', full=True)
        (p,) = self.admin.query('udbsync.partners')
        self.assertEqual(p['reviews'], 1)
        self.assertEqual(p['last_fetch'], 0)                    # not applied yet
        (rev,) = self.admin.query('udbsync.reviews')
        self.run_cmd('udbsync.apply', id=rev['id'])
        self.a.db.update('MD6XYZ', {'name': 'Neu'}, 'U', ts=int(self.clock()), create=True)
        self.clock.t += 60
        self.assertTrue(self.run_cmd('udbsync.offer', call='MD2BBB')['ok'])
        (p,) = self.admin.query('udbsync.partners')
        self.assertEqual((p['reviews'], p['last_fetch'] > 0, p['last_offer'] > 0), (0, True, True))
        self.assertTrue(all(isinstance(p[k], int) for k in ('last_fetch', 'last_offer', 'reviews')))

    def test_remove_drops_previews_apply_refused(self):
        """ USERDB-34 SOLL 1: a removed partner keeps no preview that could still be applied """
        self.run_cmd('udbsync.partner_set', call='MD2BBB')
        self.b.partners.set_partner('MD1AAA')
        self.b.db.update('MD5ABC', {'name': 'Erika'}, 'U', ts=int(self.clock()) - 100, create=True)
        wire(self.a, self.b)
        self.run_cmd('udbsync.fetch', call='MD2BBB', full=True)
        (rev,) = self.admin.query('udbsync.reviews')
        self.assertTrue(self.run_cmd('udbsync.partner_remove', call='MD2BBB')['ok'])
        self.assertEqual(self.admin.query('udbsync.reviews'), [])
        self.assertEqual(self.run_cmd('udbsync.apply', id=rev['id'])['error'], 'uds_no_review')
        self.assertFalse(self.a.db.get_entry('MD5ABC', add_new=False))

    def test_remove_and_register_again_fetches_at_once(self):
        """ Testwache: removed and registered again, the first fetch is not braked by the old full-fetch time;
            the open link stays, the replay guard too """
        self.run_cmd('udbsync.partner_set', call='MD2BBB')
        self.b.partners.set_partner('MD1AAA')
        wire(self.a, self.b)
        self.assertTrue(self.run_cmd('udbsync.fetch', call='MD2BBB', full=True)['ok'])
        self.assertEqual(self.run_cmd('udbsync.fetch', call='MD2BBB', full=True)['error'], 'uds_rate')
        seen = dict(self.a.hub._seen)
        self.assertTrue(self.run_cmd('udbsync.partner_remove', call='MD2BBB')['ok'])
        self.assertTrue(self.run_cmd('udbsync.partner_set', call='MD2BBB')['ok'])
        self.assertTrue(self.admin.query('udbsync.link', call='MD2BBB')['link'])
        self.clock.t += 1                               # a new REQ (the same bytes in the same second: replay at B)
        self.assertTrue(self.run_cmd('udbsync.fetch', call='MD2BBB', full=True)['ok'])
        self.assertTrue(set(seen) <= set(self.a.hub._seen))
        # B's own brake answers NAK rate; that failure does not brake us (Nachtest 123 B1)
        self.assertEqual(self.admin.query('udbsync.link', call='MD2BBB')['error'], 'nak:rate')

    def test_apply_refused_when_partner_gone_behind_the_facade(self):
        self.run_cmd('udbsync.partner_set', call='MD2BBB')
        self.b.partners.set_partner('MD1AAA')
        self.b.db.update('MD5ABC', {'name': 'Erika'}, 'U', ts=int(self.clock()) - 100, create=True)
        wire(self.a, self.b)
        self.run_cmd('udbsync.fetch', call='MD2BBB', full=True)
        (rev,) = self.admin.query('udbsync.reviews')
        self.a.partners.remove('MD2BBB')                       # not over partner_remove: apply checks too
        self.assertEqual(self.run_cmd('udbsync.apply', id=rev['id'])['error'], 'uds_not_partner')
        self.assertEqual(self.admin.query('udbsync.reviews'), [])
        self.assertFalse(self.a.db.get_entry('MD5ABC', add_new=False))

    def test_register_own_call_refused_core_validator(self):
        for call, err in (('MD1AAA', 'uds_err_own'), ('md1aaa-7', 'uds_err_own'), ('KEIN CALL', 'uds_err_call'),
                          ('MD2BBB-16', 'uds_err_call')):
            with self.subTest(call=call):
                self.assertEqual(self.run_cmd('udbsync.partner_set', call=call)['error'], err)
        self.assertEqual(self.admin.query('udbsync.partners'), [])
        self.assertTrue(self.run_cmd('udbsync.partner_set', call='MD2BBB')['ok'])      # Gegenprobe
        self.a.hub._own_calls = mock.Mock(side_effect=RuntimeError('x'))
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertEqual(self.run_cmd('udbsync.partner_set', call='MD3CCC')['error'], 'uds_err_own')
        self.assertTrue(self.run_cmd('udbsync.partner_set', call='MD2BBB', cap='C')['ok'])  # known: no own check

    def test_status_and_review_offset(self):
        self.assertEqual(self.admin.query('udbsync.status'), {'keys_load_failed': False, 'udb_get_enabled': False})
        self.assertEqual(self.admin.query('udbsync.review', id=99)['gone'], True)

    def test_remove_and_key_clear_save_error_key(self):
        """ R65 hunt F1: a partner file that cannot be written - the error key, not the raw exception; nothing
            changed """
        self.run_cmd('udbsync.partner_set', call='MD2BBB')
        self.run_cmd('udbsync.key_set', call='MD2BBB', key=KEY)
        for name in ('udbsync.partner_remove', 'udbsync.key_clear'):
            with self.subTest(name=name), \
                    mock.patch('UserDB.sync.keys.write_file_atomic', side_effect=OSError('full')), \
                    self.assertLogs('PoPT', 'ERROR'):
                self.assertEqual(self.run_cmd(name, call='MD2BBB')['error'], 'uds_err_save')
        (row,) = self.admin.query('udbsync.partners')
        self.assertEqual((row['call'], row['key_set']), ('MD2BBB', True))

    def test_offer_unsaved_is_a_warning(self):
        """ R65 hunt H2: sent, its mark not saved - ok with a warning """
        self.run_cmd('udbsync.partner_set', call='MD2BBB')
        with mock.patch('UserDB.sync.session.SyncHub.offer', return_value='uds_offer_unsaved'):
            done = self.run_cmd('udbsync.offer', call='MD2BBB')
        self.assertEqual((done['ok'], done.get('result')), (True, {'warning': 'uds_offer_unsaved'}))

    def test_save_error_key(self):
        self.run_cmd('udbsync.partner_set', call='MD2BBB')
        with mock.patch('UserDB.sync.keys.write_file_atomic', side_effect=OSError('full')), \
                self.assertLogs('PoPT', 'ERROR'):
            done = self.run_cmd('udbsync.key_set', call='MD2BBB', key=KEY)
        self.assertEqual(done['error'], 'uds_err_save')
        self.assertFalse(self.admin.query('udbsync.partners')[0]['key_set'])

    def test_apply_selected_checked(self):
        for bad in (['x'], [True], list(range(5001))):
            self.assertFalse(self.run_cmd('udbsync.apply', id=1, selected=bad)['ok'])

    def test_link_one_partner(self):
        """ PRIO 92: udbsync.link - invalid or unknown call answers empty, never a key, error cut and clean """
        for bad in ('KEIN CALL', '', 'MD9ZZZ', 'x' * 300):
            with self.subTest(bad=bad):
                self.assertEqual(self.admin.query('udbsync.link', call=bad)['partner'], '')
        self.run_cmd('udbsync.partner_set', call='md2bbb', cap='C')
        self.run_cmd('udbsync.key_set', call='MD2BBB', key=KEY)
        got = self.admin.query('udbsync.link', call=' md2bbb ')
        self.assertEqual(set(got), {'partner', 'enabled', 'cap', 'key_set', 'key_expected', 'link', 'state',
                                    'error', 'own', 'cursor', 'next_full', 'peer_full', 'login'})   # login: R83-2
        self.assertEqual((got['partner'], got['cap'], got['key_set'], got['link'], got['state']),
                         ('MD2BBB', 'C', True, False, 'idle'))
        self.assertNotIn(KEY, repr(got))
        with mock.patch.object(self.a.hub, 'link_state',
                               return_value={'state': 'requested', 'link': True, 'error': '\x1b[31m' + 'E' * 40}):
            got = self.admin.query('udbsync.link', call='MD2BBB')
        self.assertEqual((got['state'], got['link']), ('requested', True))
        self.assertLessEqual(len(got['error']), 20)
        self.assertNotIn('\x1b', got['error'])
        with self.assertRaises(QueryRefused):
            self.op.query('udbsync.link', call='MD2BBB')

    def test_reviews_of_one_partner(self):
        self.run_cmd('udbsync.partner_set', call='MD2BBB')
        self.b.partners.set_partner('MD1AAA')
        self.b.db.update('MD3CCC', {'name': 'N'}, 'U', ts=int(self.clock()) - 100, create=True)
        wire(self.a, self.b)
        self.assertTrue(self.run_cmd('udbsync.fetch', call='MD2BBB', full=True)['ok'])
        (rev,) = self.admin.query('udbsync.reviews')
        self.assertEqual(self.admin.query('udbsync.reviews', partner='md2bbb'), [rev])
        self.assertEqual(self.admin.query('udbsync.reviews', partner='MD4DDD'), [])
        self.assertEqual(self.admin.query('udbsync.reviews', partner='KEIN CALL'), [])
        self.assertEqual(self.admin.query('udbsync.reviews', partner=''), [])


if __name__ == '__main__':
    unittest.main()
