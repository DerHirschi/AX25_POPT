"""PRIO 153 T4 wiring (bbs_netx.md 3.11.2-3.11.4, SECURITY>BBS-117 SOLL 1-3), cross-check of DEV-Testwache on the
build of DEV-BBS (1276f048b, e95337128, BBS>TESTWACHE-32): the fake BBS of tests/test_bbs_wp_link_t4 with the real
WpServer / WpAsk / WpIn. Invented calls only.
- SOLL 1: the answer limits count the SESSION partner - forged changing senders and BBS over one partner: 6 a day;
  the answer PN goes over that partner only, whatever the mail's From / R: lines name
- SOLL 2: an answer to our open request counts only in the asked partner's session; a forged one over another
  partner is an ordinary WP update (lowest rank)
- a user's WP request that comes from the asked partner while our request is open is a request, not our answer
- the audit carries no contents; server off (kept config) / own mail: nothing; the note once
- SOLL 3: NEG LOC into the partner config only for a configured partner, never over the sysop's value
- the request PN to WP@<partner> goes out (also for a partner without a regio in its config)
"""
import cli  # noqa: F401  (import order)
import json
import shutil
import tempfile
import unittest
from unittest import mock

try:
    from bbs import bbs_wp_link as link
    from tests.test_bbs_wp_link_t4 import FakeBBS, record, OWN, P1, P2, NOW, Base
    HAVE = True
except ImportError:         # before the build
    HAVE = False
    Base = unittest.TestCase
HOUR = 3600.0


@unittest.skipUnless(HAVE, 'T4 wiring (bbs_wp_link) not built')
class TestServerLimits(Base):
    def clocked(self, bbs):
        clock = [NOW]
        server = link.get_server(bbs)
        server._clock = lambda: clock[0]            # the pure WpServer of fbdca3472 takes the clock as an argument
        for name in ('clock', '_now'):
            if hasattr(server, name) and callable(getattr(server, name)):
                setattr(server, name, lambda: clock[0])
        return clock

    def test_forged_changing_senders_over_one_partner_6_a_day(self):
        bbs = FakeBBS()
        clock = self.clocked(bbs)
        with mock.patch('time.time', lambda: clock[0]):
            for n in range(10):
                link.on_wp_pn(bbs, record('MD5USR ?\r', sender=f'MD8U{chr(65 + n)}',
                                          sender_bbs=f'MD{n % 7 + 2}X{chr(65 + n)}.#TST.DEU.EU'))
                clock[0] += HOUR + 1
        self.assertEqual(len(bbs.queued), 6)
        self.assertEqual({via for _mid, via in bbs.queued}, {P1})

    def test_answer_over_the_session_partner_whatever_the_mail_names(self):
        bbs = FakeBBS()
        rec = record('MD5USR ?\r', sender_bbs=f'{P2}.#TST.DEU.EU')                   # From names the other partner
        rec['path'] = [b'R:261231/1200Z @:MD7EVL.#TST.DEU.EU #:1']                  # and a forged first R: line
        link.on_wp_pn(bbs, rec)
        self.assertEqual([via for _mid, via in bbs.queued], [P1])

    def test_audit_without_contents(self):
        bbs = FakeBBS()
        link.on_wp_pn(bbs, record('MD5USR ?\r'))
        audits = [kw for svc, act, kw in self.sec.audits if (svc, act) == ('bbs', 'bbs_wp_server')]
        self.assertEqual(len(audits), 1)
        text = json.dumps(audits)
        for secret in ('MD5USR', 'Ann', 'Town', '12345'):
            self.assertNotIn(secret, text)
        self.assertEqual((audits[0]['kind'], audits[0]['answered']), ('call', 'yes'))

    def test_server_off_for_a_kept_config_and_the_note_once(self):
        bbs = FakeBBS(server=None)                          # a config without the key: taken over, off
        self.assertEqual(link.on_wp_pn(bbs, record('MD5USR ?\r')), '')
        self.assertEqual(bbs.queued, [])
        with mock.patch.object(link, '_save_note'):
            self.assertTrue(link.server_note(bbs))
            self.assertFalse(link.server_note(bbs))
        self.assertEqual(len(bbs.sysop), 1)
        with mock.patch.object(link, '_save_note'):
            self.assertFalse(link.server_note(FakeBBS(server=True)))       # a new installation: no note

    def test_own_mail_never_answered(self):
        bbs = FakeBBS()
        self.assertEqual(link.on_wp_pn(bbs, record('MD5USR ?\r', sender_bbs=f'{OWN}.#TST.DEU.EU')), '')
        self.assertEqual(bbs.queued, [])


@unittest.skipUnless(HAVE, 'T4 wiring (bbs_wp_link) not built')
class TestAnswers(Base):
    ANSWER = 'On 261229 MD6USR @ MD6BBS.#TST.DEU.EU zip ? Bob Village\r[ From WP @ MD2BBB ]\r'

    def setUp(self):
        super().setUp()
        self.dir = tempfile.mkdtemp(prefix='popt_wplink_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.bbs = FakeBBS(data_dir=self.dir)
        ask = link.get_ask(self.bbs)
        ask.start(P1, calls=['MD6USR'])
        self.assertTrue(ask.next_request(P1))               # our request to P1 is open

    def test_answer_counts_only_in_the_asked_partners_session(self):
        self.assertNotEqual(link.on_wp_pn(self.bbs, record(self.ANSWER, partner=P2, sender='WP',
                                                           sender_bbs=f'{P1}.#TST.DEU.EU')), 'answer')
        self.assertTrue((link.get_ask(self.bbs).state(P1) or {}).get('open'))      # still open
        self.assertEqual(link.on_wp_pn(self.bbs, record(self.ANSWER, partner=P1, sender='WP',
                                                        sender_bbs=f'{P1}.#TST.DEU.EU')), 'answer')

    def test_a_users_request_from_the_asked_partner_is_no_answer(self):
        """ a user at P1 asks our WP while our request to P1 is open: served, and our request stays open """
        res = link.on_wp_pn(self.bbs, record('MD5USR ?\r', partner=P1, sender='MD8USR',
                                             sender_bbs=f'{P1}.#TST.DEU.EU'))
        self.assertEqual(res, 'served')
        self.assertEqual(len(self.bbs.queued), 1)
        self.assertTrue((link.get_ask(self.bbs).state(P1) or {}).get('open'))


@unittest.skipUnless(HAVE, 'T4 wiring (bbs_wp_link) not built')
class TestAskTask(Base):
    def setUp(self):
        super().setUp()
        self.dir = tempfile.mkdtemp(prefix='popt_wplink_')
        self.addCleanup(shutil.rmtree, self.dir, True)

    def test_request_pn_to_wp_at_the_partner(self):
        bbs = FakeBBS(data_dir=self.dir)
        link.get_ask(bbs).start(P1, calls=['MD6USR'])
        self.assertEqual(link.ask_task(bbs, NOW), 1)
        (mid, via), = bbs.queued
        msg = bbs.msgs[mid]
        self.assertEqual((via, msg['receiver'], msg['sender']), (P1, 'WP', 'WP'))
        self.assertTrue(msg['recipient_bbs'].startswith(P1))
        self.assertIn(b'MD6USR ?', msg['msg'])

    def test_partner_without_regio_is_asked_too(self):
        """ the request goes over the partner itself (a direct partner) - its regio is not needed for that """
        bbs = FakeBBS(data_dir=self.dir)
        bbs._fwd_cfg[P1] = {'pn_fwd': True}                 # a partner configured without a regio
        link.get_ask(bbs).start(P1, calls=['MD6USR'])
        self.assertEqual(link.ask_task(bbs, NOW), 1)

    def test_switched_off_partner_ends_the_run(self):
        bbs = FakeBBS(data_dir=self.dir)
        link.get_ask(bbs).start(P1, calls=['MD6USR'])
        bbs._fwd_cfg[P1]['pn_fwd'] = False
        self.assertEqual(link.ask_task(bbs, NOW), 0)
        self.assertEqual(bbs.queued, [])


@unittest.skipUnless(HAVE, 'T4 wiring (bbs_wp_link) not built')
class TestLoc(unittest.TestCase):
    def take(self, pms, draft_loc, call=P1):
        from gui.bbs_gui.bbs_settings import partner_model as pm
        draft = dict(call=call, side='A', haddr=f'{call}.#TST.DEU.EU', path=[], bin=['B'], pn=True, bl=True,
                     dist_out=[], topic_out=[], window='', source='fwdneg', loc=draft_loc)
        new, err = pm.partner_from_draft(pms, draft)
        self.assertEqual(err, '')
        return new

    def entry(self, new, call=P1):
        for value in (new.get('fwd_bbs_cfg', {}) if isinstance(new, dict) else {}).values():
            pass
        if isinstance(new, dict) and call in new:
            return new[call]
        if isinstance(new, dict) and 'loc' in new:
            return new
        cfg = (new or {}).get('fwd_bbs_cfg', {}) if isinstance(new, dict) else {}
        return cfg.get(call, {})

    def pms(self, **entry):
        return {'user': OWN, 'fwd_bbs_cfg': {P1: dict({'dest_call': P1, 'regio': '#TST.DEU.EU'}, **entry)}}

    def test_known_partner_gets_the_fwdneg_loc(self):
        e = self.entry(self.take(self.pms(), 'AA00AA'))
        self.assertEqual((e.get('loc', '').upper(), e.get('loc_src')), ('AA00AA', 'FWDNEG'))

    def test_sysop_value_kept(self):
        e = self.entry(self.take(self.pms(loc='BB11BB'), 'AA00AA'))
        self.assertEqual(e.get('loc', '').upper(), 'BB11BB')

    def test_fwdneg_value_renewed_bad_one_dropped(self):
        e = self.entry(self.take(self.pms(loc='BB11BB', loc_src='FWDNEG'), 'CC22CC'))
        self.assertEqual(e.get('loc', '').upper(), 'CC22CC')
        e = self.entry(self.take(self.pms(), 'ZZ99ZZ'))
        self.assertFalse(e.get('loc'))

    def test_new_partner_gets_none(self):
        e = self.entry(self.take({'user': OWN, 'fwd_bbs_cfg': {}}, 'AA00AA', call='MD4NEW'), call='MD4NEW')
        self.assertFalse(e.get('loc'))


if __name__ == '__main__':
    unittest.main()
