"""
R83-1 B8 (KOORDINATION>CORE-353, user 01.01.): the station MD2AAA connects as MD2AAA-2 by PRP to the box MD2BBB;
on MD2BBB the partner and its key are set as MD2AAA (without SSID). Before: 'userdb sync_reject by MD2AAA-2' ->
NAK not-partner unsigned, the sync window showed the raw text 'sync_win_err_not_partner:unsi'; a new key from the
remote GUI was refused ("its result is a secret").
Now (rule as B1): a partner without SSID holds for every SSID of its call - key, rank, on/off and cursor of that
entry; a partner set with its SSID comes first; a foreign call stays not-partner. Both ways (fetch, offer, the
box asking by the partner's call). The window maps the cut error to its text (with the own call at the link) in
11 languages; key_new goes with reveal from a remote GUI, after a warning. Real hubs over the real PRP OPT 29
(tests/prp_uds1_link). Calls MD<n>xxx, keys made up.
"""
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir
from UserDB.sync import keys, session, state
from tests.prp_uds1_link import PrpEnd, Link
from uds1_hub_link import Clock

STATION, AT_LINK, BOX = 'MD2AAA', 'MD2AAA-2', 'MD2BBB'
KEY = '7f' * 16


class Env(TmpDataDirMixin, unittest.TestCase):
    with_key = True

    def setUp(self):
        super().setUp()
        from UserDB.UserDBmain import UserDB
        self.clock = Clock()
        tmp = os.getcwd()
        self.audit = []
        hubs = {}
        for name, call in (('s', STATION), ('b', BOX)):
            hubs[call] = session.SyncHub(UserDB(), keys.SyncPartners(os.path.join(tmp, f'{name}_keys.json')),
                                         state.SyncState(os.path.join(tmp, f'{name}_sync.json')),
                                         own_calls=lambda c=call: [c], clock=self.clock,
                                         audit=lambda *a, **k: self.audit.append((a, k)))
        self.hs, self.hb = hubs[STATION], hubs[BOX]
        self.hs.partners.set_partner(BOX)
        self.hb.partners.set_partner(STATION)               # on the box: the base call only
        if self.with_key:
            self.hs.partners.set_key(BOX, KEY)
            self.hb.partners.set_key(STATION, KEY)
        self.hb.db.update('MD5ABC', {'name': 'Boxname'}, 'U', ts=int(self.clock()) - 100, create=True)
        self.hs.db.update('MD6ABC', {'name': 'Stationsname'}, 'U', ts=int(self.clock()) - 100, create=True)
        self.s, self.b = PrpEnd(AT_LINK, self.hs), PrpEnd(BOX, self.hb)
        self.link = Link(self.s, self.b)
        self.s.we_logged_in = self.b.peer_logged_in = True
        self.b.we_logged_in = self.s.peer_logged_in = True
        self.link.task()

    def rejects(self):
        return [a for a, _k in self.audit if a[1] == 'sync_reject']


class TestSsidPartner(Env):
    def test_station_fetches_from_the_box(self):
        self.assertEqual(self.hs.fetch(BOX), '')
        self.link.pump()
        self.assertEqual([r['partner'] for r in self.hs.reviews()], [BOX])
        self.assertEqual(self.hs.link_state(BOX)['error'], '')
        self.assertEqual(self.rejects(), [])

    def test_station_offers_to_the_box(self):
        self.assertEqual(self.hs.offer(BOX), '')
        self.link.pump()
        self.assertEqual([r['partner'] for r in self.hb.reviews()], [STATION])     # the partner's entry
        self.assertEqual(self.rejects(), [])

    def test_box_asks_by_the_partner_call(self):
        """ the box's window asks by the partner (MD2AAA): the link runs as MD2AAA-2 """
        self.assertTrue(self.hb.has_link(STATION))
        self.assertEqual(self.hb.link_state(STATION)['own'], BOX)
        self.assertEqual(self.hb.fetch(STATION), '')
        self.link.pump()
        rev = self.hb.reviews()
        self.assertEqual([r['partner'] for r in rev], [STATION])
        self.assertEqual(self.hb.apply(rev[0]['id'])[0], '')
        self.assertGreater(self.hb.state.cursor(STATION), 0)                      # the cursor of the entry
        self.assertEqual(self.hb.state.partners(), [STATION])                     # no second one for -2

    def test_partner_with_ssid_comes_first(self):
        p = self.hb.partners
        p.set_partner(AT_LINK, cap='C')
        p.set_key(AT_LINK, 'a1' * 16)
        self.assertEqual((p.resolve(AT_LINK), p.resolve('MD2AAA-3'), p.resolve(STATION)),
                         (AT_LINK, STATION, STATION))
        self.assertEqual(p.key_bytes(AT_LINK), bytes.fromhex('a1' * 16))
        self.assertEqual(p.key_bytes('MD2AAA-3'), bytes.fromhex(KEY) if self.with_key else None)
        self.assertEqual((p.cap(AT_LINK), p.get('MD2AAA-3')['call']), ('C', STATION))

    def test_foreign_call_still_not_partner(self):
        p = self.hb.partners
        for call in ('MD3CCC', 'MD3CCC-2', 'MD2AA-2', 'MD2AAAA-2'):
            with self.subTest(call=call):
                self.assertEqual((p.get(call), p.accepts(call), p.key_bytes(call)), ({}, False, None))
        self.hb.partners.remove(STATION)
        self.assertFalse(self.hb.partners.accepts(AT_LINK))
        self.assertEqual(self.hs.fetch(BOX), '')
        self.link.pump()
        self.assertEqual(self.hs.reviews(), [])
        self.assertTrue(self.rejects())

    def test_off_of_the_base_holds_for_the_ssid(self):
        self.hb.partners.set_partner(STATION, enabled=False)
        self.assertFalse(self.hb.partners.accepts(AT_LINK))


class TestSsidPartnerNoKey(TestSsidPartner):
    with_key = False


class TestErrorText(unittest.TestCase):
    def model(self, own=''):
        from gui.UserDB.userdb_sync_model import SyncModel
        tr = {'sync_win_err_not_partner_own': 'NP {}', 'sync_win_err_not_partner': 'NP',
              'sync_win_unsigned': '(u)', 'sync_win_error': 'E {}'}
        m = SyncModel(SimpleNamespace(query=lambda *a, **k: None, call=lambda *a, **k: 0), BOX,
                      lambda k: tr.get(k, k))
        m.link = {'own': own}
        return m

    def test_cut_error_mapped(self):
        from UserDB.userdb_sync_ui_port import ERROR_MAX
        cut = 'nak:not-partner:unsigned'[:ERROR_MAX]
        self.assertEqual(cut, 'nak:not-partner:unsi')                       # as the window gets it
        self.assertEqual(self.model(AT_LINK).error_text(cut), f'NP {AT_LINK} (u)')
        self.assertEqual(self.model().error_text(cut), 'NP (u)')
        self.assertEqual(self.model().error_text('nak:not-partner'), 'NP')
        self.assertEqual(self.model().error_text('nak:not-partner:unsigned'), 'NP (u)')
        self.assertEqual(self.model().error_text('nak:odd:x'), 'E nak:odd')

    def test_texts_in_11_languages(self):
        from cfg.string_tab_userdb import STR_TABLE_USERDB as T
        for key in ('sync_win_err_not_partner_own', 'sync_win_key_remote_q', 'sync_win_key_no_tls'):
            with self.subTest(key=key):
                self.assertEqual(len(T[key]), 11)
                self.assertTrue(all(t.strip() for t in T[key]))
                if key.endswith('_own'):
                    self.assertTrue(all(t.count('{}') == 1 for t in T[key]))

    def test_link_query_has_the_own_call(self):
        from UserDB import userdb_sync_ui_port as U
        hub = SimpleNamespace(link_state=lambda c: {'own': 'md2aaa-2'})
        self.assertEqual(U._own_at_link(hub, STATION), AT_LINK)
        hub = SimpleNamespace(link_state=lambda c: {'own': 'x y\x1b'})
        self.assertEqual(U._own_at_link(hub, STATION), '')


class TestKeyNewRemote(unittest.TestCase):
    def test_model_sends_key_new_with_reveal(self):
        from gui.UserDB.userdb_sync_model import SyncModel
        sent = []
        port = SimpleNamespace(query=lambda *a, **k: None,
                               call=lambda name, done, **a: sent.append(('call', name)) or 1,
                               call_reveal=lambda name, done, **a: sent.append(('reveal', name)) or 1)
        m = SyncModel(port, BOX, lambda k: k)
        m.key_new(lambda key: None)
        m.key_set('ab' * 16)
        self.assertEqual(sent, [('reveal', 'udbsync.key_new'), ('call', 'udbsync.key_set')])

    def test_model_no_tls_text(self):
        from gui.UserDB.userdb_sync_model import SyncModel
        from core.ui_port.net.api import SECRET_NO_TLS
        m = SyncModel(SimpleNamespace(query=lambda *a, **k: None, call=lambda *a, **k: 0), BOX, lambda k: k)
        self.assertEqual(m._error_text(SECRET_NO_TLS), 'sync_win_key_no_tls')

    def test_facade_port_and_warning(self):
        from gui.UserDB import guiUserDBsync as W
        with mock.patch.object(W, 'core_call_reveal', return_value=7) as reveal, \
                mock.patch.object(W, 'remote', return_value=True):
            port = W.facade_port('owner')
            self.assertEqual(port.call_reveal('udbsync.key_new', None, call=BOX), 7)
            self.assertTrue(port.remote())
        reveal.assert_called_once_with('owner', 'udbsync.key_new', None, call=BOX)
        for is_remote, answer, asked in ((False, False, False), (True, True, True), (True, False, True)):
            with self.subTest(remote=is_remote, answer=answer), \
                    mock.patch.object(W.messagebox, 'askyesno', return_value=answer) as ask:
                fake = SimpleNamespace(_port=SimpleNamespace(remote=lambda r=is_remote: r),
                                       _getTabStr=lambda k: k)
                self.assertEqual(W.UserDBSyncWindow._remote_ok(fake), answer or not is_remote)
                self.assertEqual(ask.called, asked)
                if asked:
                    self.assertEqual(ask.call_args.args[1], 'sync_win_key_remote_q')

    def test_core_gives_the_key_to_a_remote_admin_with_reveal(self):
        """ the core side (PRIO 137 / R69 S4) already lets it through with reveal; without reveal refused """
        import UserDB.userdb_sync_ui_port  # noqa: F401  registers udbsync.*
        from core.ui_port import commands as C
        with self.assertRaisesRegex(C.CommandRefused, 'its result is a secret'):
            C.check('net', 'admin', 'udbsync.key_new', {'call': BOX})
        cmd, _a = C.check('net', 'admin', 'udbsync.key_new', {'call': BOX}, reveal=True)
        self.assertEqual(cmd.name, 'udbsync.key_new')


if __name__ == '__main__':
    unittest.main()
