"""PRIO 153 T4 (bbs_netx.md 3.11, SECURITY>BBS-117): the BBS side of the WP server and the WP ask (bbs_wp_link), and
the NEG LOC chain into the partner config. A fake BBS with the real WpServer / WpAsk / WpIn. Invented calls only."""
import cli  # noqa: F401  (import order)
import shutil
import tempfile
import unittest
from unittest import mock

from bbs import bbs_fwdneg as neg
from bbs import bbs_wp_link as link
from bbs.bbs_wp_ask import WpAsk
from bbs.bbs_wp_in import WpIn
from gui.bbs_gui.bbs_settings import partner_model as pm

OWN, P1, P2 = 'MD1BBS', 'MD2BBB', 'MD3CCC'
NOW = 1798761600.0


class _Sec:
    def __init__(self):
        self.audits = []

    def audit(self, service, action, **kw):
        self.audits.append((service, action, kw))


class FakeBBS:
    def __init__(self, server=True, data_dir=None, ask=True):
        self._pms_cfg = {'user': OWN}
        if server is not None:
            self._pms_cfg['wp_server'] = server
        if ask is not None:                     # R83 F5: the box key wp_ask (the tests of asking switch it on)
            self._pms_cfg['wp_ask'] = ask
        self._fwd_cfg = {P1: {'pn_fwd': True, 'regio': '#TST.DEU.EU'}, P2: {'pn_fwd': True, 'regio': '#TST.DEU.EU'}}
        self._own_bbs_address = OWN + '.#TST.DEU.EU'
        self.msgs, self.queued, self.sysop, self.applied = {}, [], [], []
        self.user_db = mock.Mock()
        self.user_db.wp_rows.side_effect = lambda cursor, limit: (
            [dict(call='MD5USR', haddr='MD1BBS.#TST.DEU.EU', zip='12345', name='Ann', qth='Town',
                  changed_date=NOW - 86400)] if cursor == 0 else [], 1)
        self._wp_in = WpIn(own_calls=[OWN], apply=lambda rows, rank, partner, now: self.applied.append(
            (rank, partner, [r['call'] for r in rows])) or {'taken': len(rows)}, clock=lambda: NOW)
        if data_dir:
            self._wp_ask = WpAsk(data_dir, lambda: NOW)
        self.sid = mock.Mock()
        self.sid.is_popt.return_value = False

    def get_userDB(self):
        return self.user_db

    def get_wp_in(self):
        return self._wp_in

    def get_partner_sid(self):
        return self.sid

    def new_msg(self, msg):
        mid = len(self.msgs) + 1
        self.msgs[mid] = dict(msg)
        return mid

    def add_local_msg_to_fwd_by_id(self, mid, fwd_bbs_call=''):
        self.queued.append((mid, fwd_bbs_call))
        return True

    def send_sysop_msg(self, topic, msg):
        self.sysop.append((topic, msg))


def record(text, partner=P1, sender='MD8USR', sender_bbs='MD9FAR.#TST.DEU.EU'):
    return dict(bid='7_MD9FAR', kind='WP', partner=partner, sender=sender, sender_bbs=sender_bbs, subject='x',
                path=[], header=b'', msg=text.encode('latin-1'))


class Base(unittest.TestCase):
    def setUp(self):
        self.sec = _Sec()
        p = mock.patch('core.security.get_security', lambda: self.sec)
        p.start()
        self.addCleanup(p.stop)


class TestServerSide(Base):
    def test_request_answered_over_the_session_partner(self):
        bbs = FakeBBS()
        self.assertEqual(link.on_wp_pn(bbs, record('MD5USR ?\r')), 'served')
        (mid, via), = bbs.queued
        self.assertEqual(via, P1)                                  # the session partner, nothing else
        msg = bbs.msgs[mid]
        self.assertEqual((msg['receiver'], msg['recipient_bbs'], msg['subject'], msg['sender']),
                         ('MD8USR', 'MD9FAR.#TST.DEU.EU', 'WP Reply', 'WP'))
        self.assertEqual(msg['msg'], b'On 261231 MD5USR @ MD1BBS.#TST.DEU.EU zip 12345 Ann Town\r'
                                     b'[ From WP @ MD1BBS ]\r')
        self.assertEqual(self.sec.audits, [('bbs', 'bbs_wp_server', dict(call='MD9FAR', kind='call', lines=1,
                                                                         answered='yes', reason='ok'))])

    def test_server_off_or_kept_config(self):
        for server in (False, None):                               # None: a kept config without the key
            bbs = FakeBBS(server=server)
            self.assertEqual(link.on_wp_pn(bbs, record('MD5USR ?\r')), '')
            self.assertEqual(bbs.queued, [])

    def test_no_request_no_answer(self):
        bbs = FakeBBS()
        self.assertEqual(link.on_wp_pn(bbs, record('On 261230 MD5USR/U @ MD5BBS zip ? ? ?\r')), '')
        self.assertEqual(bbs.queued, [])

    def test_own_box_never(self):
        bbs = FakeBBS()
        self.assertEqual(link.on_wp_pn(bbs, record('? \r', sender_bbs=OWN + '.#TST.DEU.EU')), '')

    def test_limit_audited_without_pn(self):
        bbs = FakeBBS()
        link.on_wp_pn(bbs, record('MD5USR ?\r'))
        self.assertEqual(link.on_wp_pn(bbs, record('MD5USR ?\r', sender='MD8XYZ')), 'served')
        self.assertEqual(len(bbs.queued), 1)
        self.assertEqual(self.sec.audits[-1][2]['answered'], 'no')
        self.assertEqual(self.sec.audits[-1][2]['reason'], 'rate_gap')

    def test_audit_has_no_contents(self):
        bbs = FakeBBS()
        link.on_wp_pn(bbs, record('MD5USR ?\r'))
        self.assertNotIn('Ann', repr(self.sec.audits))
        self.assertNotIn('MD5USR', repr(self.sec.audits))


class TestAskSide(Base):
    def setUp(self):
        super().setUp()
        self.dir = tempfile.mkdtemp(prefix='popt_wplink_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.bbs = FakeBBS(data_dir=self.dir)

    def test_auto_run_sends_the_patterns_to_wp_at_the_partner(self):
        self.bbs._fwd_cfg[P1]['wp_ask_auto'] = True
        self.bbs.sid.get.return_value = {'software': 'FBB', 'version': '7.0.15'}
        self.assertEqual(link.ask_task(self.bbs, NOW), 1)
        (mid, via), = self.bbs.queued
        msg = self.bbs.msgs[mid]
        self.assertEqual((via, msg['receiver'], msg['recipient_bbs'], msg['subject']),
                         (P1, 'WP', P1 + '.#TST.DEU.EU', 'WP Request'))
        self.assertTrue(msg['msg'].startswith(b'A* ?\rB* ?\r'))
        self.assertEqual(link.ask_task(self.bbs, NOW + 1), 0)            # once a minute at most
        self.assertEqual(link.ask_task(self.bbs, NOW + 61), 0)           # one open request

    def test_auto_waits_for_an_fbb_sid(self):
        self.bbs._fwd_cfg[P1]['wp_ask_auto'] = True
        self.bbs.sid.get.return_value = {}
        self.assertEqual(link.ask_task(self.bbs, NOW), 0)               # no SID read yet
        self.bbs.sid.get.return_value, self.bbs.sid.is_popt.return_value = {'software': 'POPT'}, True
        self.assertEqual(link.ask_task(self.bbs, NOW + 100), 0)         # PoPT: asked by NETX, not here
        self.assertIsNone(self.bbs._wp_ask.state(P1))

    def test_need_list_weekly_after_the_first_run(self):
        self.bbs._fwd_cfg[P1]['wp_ask_auto'] = True
        self.bbs._wp_ask.start(P1, calls=['MD6OLD'])
        self.bbs._wp_ask.end(P1)
        link.need_add(self.bbs, ['md7new', 'MD7NEW', 'not a call', 'MD7NEX'])
        self.assertEqual(link.ask_task(self.bbs, NOW), 0)               # the week is not over
        self.bbs._wp_ask._clock = lambda: NOW + link.NEED_EVERY_S + 1
        self.assertEqual(link.ask_task(self.bbs, NOW + link.NEED_EVERY_S + 1), 1)
        mid, _via = self.bbs.queued[-1]
        self.assertEqual(self.bbs.msgs[mid]['msg'], b'MD7NEW ?\rMD7NEX ?\r')
        self.assertEqual(link.need_take(self.bbs), [])

    def test_no_way_fills_the_need_list(self):
        from bbs.bbs_main import BBS
        box = BBS.__new__(BBS)
        box._fwd_cfg, box._pms_cfg, box._logTag = {}, {'pn_auto_path': 0, 'user': OWN}, ''
        box._global_block_list = lambda key: []
        box._path_and_heard = lambda msg: []
        box._pn_lookup(dict(mid=1, receiver='MD7NEW', recipient_bbs='MD9FAR.#TST.DEU.EU',
                            recipient_bbs_call='MD9FAR'))
        self.assertEqual(link.need_take(box), ['MD7NEW'])
        box._pn_lookup(dict(mid=1, receiver='MD7NEW', recipient_bbs='MD9FAR.#TST.DEU.EU',
                            recipient_bbs_call='MD9FAR'), trace=[])
        self.assertEqual(link.need_take(box), [])                       # route_why's trace: never

    def test_no_auto_without_the_switch(self):
        self.assertEqual(link.ask_task(self.bbs, NOW), 0)
        self.assertIsNone(self.bbs._wp_ask.state(P1))

    def test_answer_only_from_the_asked_partners_session(self):
        self.bbs._wp_ask.start(P1, calls=['MD5USR'])
        self.bbs._wp_ask.next_request(P1)
        answer = 'On 261229 MD5USR @ MD5BBS.#TST.DEU.EU zip ? Ann ?\r[ From WP @ MD2BBB ]\r'
        self.assertNotEqual(link.on_wp_pn(self.bbs, record(answer, partner=P2, sender='WP',
                                                           sender_bbs=P1)), 'answer')     # forged: other session
        self.assertEqual(link.on_wp_pn(self.bbs, record(answer, partner=P1, sender='MD2BBB', sender_bbs=P1)),
                         'answer')
        self.assertEqual(self.bbs.applied, [('W', P1, ['MD5USR'])])

    def test_a_request_from_the_asked_partner_is_no_answer(self):
        """ TESTWACHE-155 (1): a user at P1 asks our WP while our request to P1 is open """
        self.bbs._wp_ask.start(P1, calls=['MD5USR'])
        self.bbs._wp_ask.next_request(P1)
        self.assertEqual(link.on_wp_pn(self.bbs, record('MD5USR ?\r', partner=P1, sender_bbs=P1)), 'served')
        self.assertTrue(self.bbs._wp_ask.state(P1)['open'])

    def test_partner_without_regio_gets_the_bare_call(self):
        """ TESTWACHE-155 (2): never silent - the bare call of the direct partner, a WARNING """
        self.bbs._fwd_cfg[P1] = {'pn_fwd': True}
        self.bbs._wp_ask.start(P1, calls=['MD5USR'])
        with self.assertLogs('BBS', 'WARNING') as logs:
            self.assertEqual(link.ask_task(self.bbs, NOW), 1)
        self.assertEqual(self.bbs.msgs[self.bbs.queued[0][0]]['recipient_bbs'], P1)
        self.assertIn('without regio', '\n'.join(logs.output))

    def test_partner_gone_ends_the_run(self):
        self.bbs._wp_ask.start(P2, calls=['MD5USR'])
        del self.bbs._fwd_cfg[P2]
        link.ask_task(self.bbs, NOW)
        self.assertTrue(self.bbs._wp_ask.state(P2)['ended'])


class TestFacade(Base):
    """ SECURITY>BBS-121: bbs.wp_ask_* admin, local only, a configured partner only, calls checked """
    def setUp(self):
        super().setUp()
        import bbs.bbs_ui_port  # noqa: F401  (registers the names)
        from core.ui_port.commands import COMMANDS
        from core.ui_port.queries import QUERIES
        self.cmds, self.queries = COMMANDS, QUERIES
        self.dir = tempfile.mkdtemp(prefix='popt_wpfac_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.bbs = FakeBBS(data_dir=self.dir)
        self.core = mock.Mock()
        self.core.get_bbs.return_value = self.bbs

    def run_cmd(self, name, **args):
        cmd = self.cmds[name]
        return cmd.fnc(self.core, **cmd.check_args(args))

    def test_names_admin_local_only(self):
        for name in ('bbs.wp_ask_start', 'bbs.wp_ask_cancel', 'bbs.wp_ask_restart'):
            self.assertEqual((self.cmds[name].role, self.cmds[name].local_only), ('admin', True), name)
        self.assertEqual((self.queries['bbs.wp_ask_state'].role, self.queries['bbs.wp_ask_state'].local_only),
                         ('admin', True))

    def test_start_state_cancel_restart(self):
        from core.ui_port.jobs import JobFailed
        self.assertTrue(self.run_cmd('bbs.wp_ask_start', partner=P1.lower(), calls=['md5usr', 'MD*']))
        self.assertFalse(self.run_cmd('bbs.wp_ask_start', partner=P1, calls=[]))       # one runs already
        state = self.queries['bbs.wp_ask_state'].fnc(self.core)
        self.assertEqual(list(state), [P1])
        self.assertEqual((state[P1]['kind'], state[P1]['todo']), ('calls', 2))
        self.assertNotIn('MD5USR', repr(state))                                      # counters, never the calls
        self.assertTrue(self.run_cmd('bbs.wp_ask_cancel', partner=P1))
        self.assertTrue(self.run_cmd('bbs.wp_ask_restart', partner=P1))
        self.assertEqual(self.bbs._wp_ask.state(P1)['todo'], ['MD5USR', 'MD*'])
        with self.assertRaises(JobFailed):
            self.run_cmd('bbs.wp_ask_start', partner='MD4NEW', calls=[])                # not configured
        with self.assertRaises(JobFailed):
            self.run_cmd('bbs.wp_ask_cancel', partner='MD4NEW')

    def test_calls_checked(self):
        from core.ui_port.jobs import JobFailed
        for calls in (['MD5USR ?'], ['ABCD*'], ['*'], [3], ['MD5USR'] * 101):
            with self.assertRaises(JobFailed, msg=repr(calls)):
                self.run_cmd('bbs.wp_ask_start', partner=P2, calls=calls)
        self.assertIsNone(self.bbs._wp_ask.state(P2))
        self.assertTrue(self.run_cmd('bbs.wp_ask_start', partner=P2, calls=['MD5USR', 'md5usr']))
        self.assertEqual(self.bbs._wp_ask.state(P2)['todo'], ['MD5USR'])                # once each

    def test_audit_counts_the_calls_never_names_them(self):
        from core.ui_port.commands import _audit_args
        self.run_cmd('bbs.wp_ask_start', partner=P1, calls=['MD5USR', 'MD*'])
        self.assertEqual(self.sec.audits[-1], ('bbs', 'bbs_wp_ask', dict(call=P1, calls=2, started='yes')))
        self.assertNotIn('MD5USR', repr(_audit_args('bbs.wp_ask_start', {'partner': P1, 'calls': ['MD5USR']})))

    def test_bbs_off(self):
        from core.ui_port.jobs import JobFailed
        self.core.get_bbs.return_value = None
        with self.assertRaises(JobFailed):
            self.run_cmd('bbs.wp_ask_start', partner=P1, calls=[])
        self.assertEqual(self.queries['bbs.wp_ask_state'].fnc(self.core), {})


class TestNote(Base):
    def test_once_for_a_kept_config(self):
        bbs = FakeBBS(server=None)
        with mock.patch('cfg.popt_config.POPT_CFG') as cfg:
            cfg.get_BBS_cfg.return_value = {}
            self.assertTrue(link.server_note(bbs))
            self.assertFalse(link.server_note(bbs))
            self.assertEqual(cfg.set_BBS_cfg.call_args[0][0], {link.NOTE_KEY: True})
        self.assertEqual(len(bbs.sysop), 1)

    def test_none_for_a_new_installation(self):
        bbs = FakeBBS(server=True)
        self.assertFalse(link.server_note(bbs))
        self.assertEqual(bbs.sysop, [])


class TestLocChain(unittest.TestCase):
    def test_draft_takes_the_partners_loc(self):
        offer = neg.new_offer(haddr='MD2BBB.#TST.DEU.EU', pn=True, loc='JO62QM')
        agreed = neg.agreement(offer, None)
        self.assertEqual(neg.make_draft(P1, 'B', offer, None, agreed)['loc'], 'JO62QM')
        counter = neg.new_offer(haddr='MD2BBB.#TST.DEU.EU', pn=True, loc='jo62qm')
        self.assertEqual(neg.make_draft(P1, 'A', offer, counter, neg.agreement(offer, counter))['loc'], 'JO62QM')
        self.assertEqual(neg.make_draft(P1, 'A', offer, None, agreed)['loc'], '')

    def cfg(self, **entry):
        return {'user': OWN, 'fwd_bbs_cfg': {P1: dict({'regio': '#TST.DEU.EU', 'pn_fwd': True}, **entry)}}

    def draft(self, loc='JO62QM', call=P1):
        return dict(call=call, haddr=call + '.#TST.DEU.EU', pn=True, bl=False, bin=[], dist_out=[], topic_out=[],
                    loc=loc)

    def test_into_a_known_partner_with_source(self):
        new, err = pm.partner_from_draft(self.cfg(), self.draft())
        self.assertEqual(err, '')
        self.assertEqual((new['fwd_bbs_cfg'][P1]['loc'], new['fwd_bbs_cfg'][P1]['loc_src']), ('JO62QM', 'FWDNEG'))

    def test_never_over_a_sysop_value(self):
        new, _err = pm.partner_from_draft(self.cfg(loc='JO50AA'), self.draft())
        self.assertEqual(new['fwd_bbs_cfg'][P1]['loc'], 'JO50AA')
        new, _err = pm.partner_from_draft(self.cfg(loc='JO50AA', loc_src='FWDNEG'), self.draft())
        self.assertEqual(new['fwd_bbs_cfg'][P1]['loc'], 'JO62QM')           # an earlier FWDNEG value: renewed

    def test_not_for_a_new_partner_nor_a_bad_value(self):
        new, err = pm.partner_from_draft(self.cfg(), self.draft(call=P2))
        if not err:
            self.assertNotIn('loc', new['fwd_bbs_cfg'][P2])
        new, _err = pm.partner_from_draft(self.cfg(), self.draft(loc='10.0.0.1'))
        self.assertNotIn('loc', new['fwd_bbs_cfg'][P1])

    def test_gui_copy_of_the_loc_rule_equals_fwdneg(self):
        """ partner_model keeps its own copy (S2 guard: gui/ imports no bbs module at runtime) """
        self.assertEqual(pm._LOC_RE.pattern, neg._LOC_RE.pattern)

    def test_own_offer_has_loc_and_netx(self):
        from bbs.bbs_main import BBS
        box = BBS.__new__(BBS)
        box._pms_cfg, box._own_bbs_address = {'bin_mode': True}, OWN + '.#TST.DEU.EU'
        with mock.patch('bbs.bbs_main.POPT_CFG') as cfg:
            cfg.get_guiCFG_locator.return_value = 'jo62qm12'
            offer = box.fwdneg_caps()
        self.assertEqual((offer['loc'], offer['netx']), ('JO62QM', ['status', 'routes', 'links', 'udb']))  # R83 A6
        self.assertIn('NEG NETX status,routes,links,udb', neg.encode_offer(offer))
        self.assertIn('NEG LOC JO62QM', neg.encode_offer(offer))


if __name__ == '__main__':
    unittest.main()
