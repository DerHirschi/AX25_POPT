"""
R83-2 D2 + D3 (user 02.01.): the station MD2AAA-2 (partner entry MD2AAA on the box, level admin on the base call)
got 'Function <userdb_sync> not allowed for your access level' + sync_reject on the box, and the sync window said
only 'the other station does not know you as partner'.
D3: NAK why=not-partner also stands for 'no PRP login or no right userdb_sync there' (spec 5, no new reason on the
wire: an older receiver takes an unsigned NAK only as not-partner/header, and the word would tell a stranger who is
a partner). The fetching side knows itself whether it is logged in there (PRP remote login_ok): the hub keeps it
per link (set_login, link_state 'login', facade udbsync.link 'login'), the window says 'no PRP login there' or
'no partner or no right userdb_sync there' - before it lost the hint (R83-1 B8).
D2: the box logs why the logged in partner has no right (call at the link, level and its source, login); the SSID
call inherits the base call's level admin over real PRP (handshake, login by the auth handler, real user DB).
Calls MD<n>xxx, keys and passwords made up.
"""
import os
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir
from cfg.string_tab_userdb import STR_TABLE_USERDB
from UserDB.sync import keys, session, state
from tests.prp_uds1_link import PrpEnd, Link
from uds1_hub_link import Clock

STATION, AT_LINK, BOX = 'MD2AAA', 'MD2AAA-2', 'MD2BBB'
KEY = '5e' * 16


def _de(key):
    return STR_TABLE_USERDB[key][0]


class Env(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from UserDB.UserDBmain import UserDB
        self.clock = Clock()
        tmp = os.getcwd()
        hubs = {}
        for name, call in (('s', STATION), ('b', BOX)):
            hubs[call] = session.SyncHub(UserDB(), keys.SyncPartners(os.path.join(tmp, f'{name}_keys.json')),
                                         state.SyncState(os.path.join(tmp, f'{name}_sync.json')),
                                         own_calls=lambda c=call: [c], clock=self.clock,
                                         audit=lambda *a, **k: None)
        self.hs, self.hb = hubs[STATION], hubs[BOX]
        self.hs.partners.set_partner(BOX)
        self.hb.partners.set_partner(STATION)
        self.hs.partners.set_key(BOX, KEY)
        self.hb.partners.set_key(STATION, KEY)
        self.s, self.b = PrpEnd(AT_LINK, self.hs), PrpEnd(BOX, self.hb)
        self.link = Link(self.s, self.b)

    def fetch(self):
        self.link.task()
        self.assertTrue(self.hs.has_link(BOX))
        self.assertEqual(self.hs.fetch(BOX), '')
        self.link.pump()
        self.clock.t += 130                             # the unsigned NAK ends the fetch, else the timeout does
        self.hs.tick()
        return self.hs.link_state(BOX)

    def window(self, link):
        from gui.UserDB.userdb_sync_model import SyncModel
        from UserDB.userdb_sync_ui_port import _login_there
        m = SyncModel(SimpleNamespace(query=lambda *a, **k: None, call=lambda *a, **k: 0), BOX, _de)
        m.link = {'own': link['own'], 'login': _login_there(self.hs, BOX)}
        return m.error_text(link['error'])


class TestWindowCause(Env):
    def test_not_logged_in_there(self):
        """ the box logged in at the station (link up), the station not at the box: the box refuses """
        self.s.peer_logged_in = self.b.we_logged_in = True
        link = self.fetch()
        self.assertTrue(link['error'].startswith('nak:not-partner'), link)
        self.assertIs(link['login'], False)
        self.assertEqual(self.b.right_calls, [])                 # no login there: no rights check
        text = self.window(link)
        self.assertIn('kein PRP-Login', text)
        self.assertIn(AT_LINK, text)

    def test_logged_in_but_no_right(self):
        self.s.we_logged_in = self.b.peer_logged_in = True
        self.b.right = False
        link = self.fetch()
        self.assertTrue(link['error'].startswith('nak:not-partner'), link)
        self.assertIs(link['login'], True)
        self.assertEqual(self.b.right_calls, [(AT_LINK, 'userdb_sync')])     # the call at the link is checked
        text = self.window(link)
        self.assertIn('userdb_sync', text)
        self.assertIn('Partner', text)
        self.assertNotIn('kein PRP-Login', text)

    def test_logged_in_with_right_goes_through(self):
        self.hb.db.update('MD5ABC', {'name': 'Boxname'}, 'U', ts=int(self.clock()) - 100, create=True)
        self.s.we_logged_in = self.b.peer_logged_in = True
        self.link.task()
        self.assertEqual(self.hs.fetch(BOX), '')
        self.link.pump()
        self.assertEqual(self.hs.link_state(BOX)['error'], '')
        self.assertEqual([r['partner'] for r in self.hs.reviews()], [BOX])

    def test_login_follows_the_prp_state(self):
        self.s.peer_logged_in = True
        self.link.task()
        self.assertIs(self.hs.link_state(BOX)['login'], False)
        self.s.we_logged_in = True
        self.link.task()
        self.assertIs(self.hs.link_state(BOX)['login'], True)


class TestHeadNotTwice(unittest.TestCase):
    def test_head_leaves_out_what_the_status_line_shows(self):
        from gui.UserDB.userdb_sync_model import SyncModel
        m = SyncModel(SimpleNamespace(query=lambda *a, **k: None, call=lambda *a, **k: 0), BOX, _de)
        m.link = {'partner': BOX, 'link': True, 'error': 'nak:not-partner', 'own': AT_LINK, 'login': False}
        text = m.error_text('nak:not-partner')
        self.assertIn(text, m.header())                         # no message: the head names the error
        m._say(text, ok=False)
        self.assertNotIn(text, m.header())                      # the status line shows it (red)
        m._say('anders', ok=True)
        self.assertIn(text, m.header())


class TestHubLogin(Env):
    def test_unknown_without_link(self):
        self.assertIsNone(self.hs.link_state(BOX)['login'])
        self.hs.set_login(BOX, True)                            # no link: nothing kept
        self.assertIsNone(self.hs.link_state(BOX)['login'])

    def test_link_down_forgets(self):
        self.hs.set_link(BOX, lambda data: True, AT_LINK)
        self.assertIsNone(self.hs.link_state(BOX)['login'])     # not told yet
        self.hs.set_login(BOX, True)
        self.assertIs(self.hs.link_state(BOX)['login'], True)
        self.hs.link_down(BOX)
        self.hs.set_link(BOX, lambda data: True, AT_LINK)
        self.assertIsNone(self.hs.link_state(BOX)['login'])

    def test_facade_field(self):
        from UserDB.userdb_sync_ui_port import NO_LINK, _login_there
        self.assertIsNone(NO_LINK['login'])
        self.hs.set_link(BOX, lambda data: True, AT_LINK)
        self.assertIsNone(_login_there(self.hs, BOX))
        self.hs.set_login(BOX, False)
        self.assertIs(_login_there(self.hs, BOX), False)


class TestTexts(unittest.TestCase):
    def test_eleven_languages_with_the_call(self):
        for key in ('sync_win_err_not_partner_own', 'sync_win_err_not_logged_in'):
            texts = STR_TABLE_USERDB[key]
            self.assertEqual(len(texts), 11, key)
            for text in texts:
                self.assertEqual(text.count('{}'), 1, (key, text))
                self.assertIn('PRP' if key.endswith('logged_in') else 'userdb_sync', text)
                self.assertEqual(text.format(AT_LINK).count(AT_LINK), 1)


class TestRightOverRealPrp(TmpDataDirMixin, unittest.TestCase):
    """ D2: the box's real PRP end (handshake, login by the auth handler, the real user DB and rights) """

    def chain(self, base_rights='admin', own_rights=None):
        from UserDB.UserDBmain import UserDB
        from ax25.ax25_netrom.l4_session import NetRomL4Session
        from tests import test_prp_local_link_r83_1 as ll
        db = UserDB()
        for call in (STATION, BOX):
            ent = db.get_entry(call, add_new=True)
            ent.rights, ent.prp_pw_sha256, ent.prp_auto_login = 'admin', ll.PW_SHA, True
        db.get_entry(STATION).rights = base_rights
        if own_rights:
            db.get_entry(AT_LINK, add_new=True, with_ssid=True).rights = own_rights
        eng = ll._Engine()

        def core():
            popt = ll._core(eng)
            popt.userDB = db
            return popt
        with mock.patch.object(NetRomL4Session, '_init_cli', lambda s: setattr(s, 'cli', ll._cli(s))):
            box = ll.LocalLinkSession(core(), dest_call=AT_LINK, own_call=BOX, incoming=True)
            station = ll.LocalLinkSession(core(), dest_call=BOX, own_call=AT_LINK)
        station._wire, box._wire = box, station
        self.assertTrue(station.prp.manual_handshake())
        ll._spin(station, box, n=60)
        self.assertTrue(station.prp.get_rem_state_by_key('login_ok'), 'no PRP login at the box')
        return box.prp.prp_userdb_sync

    def test_ssid_inherits_admin(self):
        sync = self.chain()
        with self.assertRaises(AssertionError):
            with self.assertLogs('PoPT', 'WARNING'):
                self.assertTrue(sync._peer_right())
        self.assertTrue(sync.sysop_ok(b'UDS1 REQ MD2AAA x'))

    def test_refusal_names_level_and_source(self):
        sync = self.chain(base_rights='basic')
        with self.assertLogs('PoPT', 'WARNING') as logs:
            self.assertFalse(sync._peer_right())
        line = [r for r in logs.output if 'user DB sync refused' in r]
        self.assertEqual(len(line), 1, logs.output)
        self.assertIn(f'for {AT_LINK}: right userdb_sync missing - level basic (base call), PRP login yes', line[0])

    def test_own_ssid_entry_named(self):
        sync = self.chain(own_rights='basic')
        with self.assertLogs('PoPT', 'WARNING') as logs:
            self.assertFalse(sync._peer_right())
        self.assertTrue(any('level basic (own entry)' in r for r in logs.output), logs.output)


if __name__ == '__main__':
    unittest.main()
