""" System-Web stage B2/B3: release held BBS mails (F3) and incoming mails to the trash (F2) (web/sys_actions_bbs.py;
KOORDINATION R43: admin only, question, audit, off by default). Through the real ActionGate, the real SysApi and the real BBSHold over a fake DB.
Calls MD<n>xxx, addresses RFC 5737, ports 0 (the OS picks one). """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import json
import time
import os
import re
import unittest
from types import SimpleNamespace
from unittest import mock

from bbs.bbs_hold import BBSHold
from web.api_sys import SysApi
from web.auth import hash_web_password
from web.sys_actions import ACT_WINDOW, SUDO_WINDOW
from web.sys_actions_bbs import HOLD_BATCH_MAX, NAME_HOLD_RELEASE, NAME_MAIL_TRASH
from web.sys_auth import SysAccounts
from web.sys_facade import SysFacade
from tests.test_web_sys import PW, Entry, StubFacade, user_db
from tests.test_web_server import WebEnv
from tests.test_web_sys_actions import ActHelpers, Clock

PATH = '/api/act/' + NAME_HOLD_RELEASE


class HoldDB:
    """ the DB side of BBSHold.apply: held BIDs; a BID released by somebody else meanwhile is not changed """
    def __init__(self, held):
        self.held = set(held)
        self.calls = []
        self.fail = None

    def bbs_hold_list(self, limit):
        return []

    def bbs_trash_apply(self, bids, action, by_call='', via=''):
        return self.bbs_hold_apply(bids, action, by_call, via)

    def bbs_hold_apply(self, bids, action, by_call='', via=''):
        if self.fail:
            raise self.fail
        self.calls.append((list(bids), action, by_call, via))
        done = [bid for bid in bids if bid in self.held]
        self.held -= set(done)
        return done


class HoldFacade(StubFacade):
    """ the read side as the facade of DEV-BBS gives it (bid, fp per row), the release through the real
    SysFacade.bbs_hold_release over the real BBSHold """
    def __init__(self, db):
        super().__init__()
        self.db = db
        self.rows = {'MD1AAA-1': 'fp-a', 'MD1BBB-2': 'fp-b', 'MD1CCC-3': 'fp-c'}
        self.available = True
        self.real = SysFacade(popt_core=SimpleNamespace(get_bbs=lambda: SimpleNamespace(
            get_hold=lambda: BBSHold(db), get_mail_trash=lambda: _trash_of(db))))
        self.mail_rows = {('P', None): {'MD1PPP-1': 'fp-p1', 'MD1PPP-2': 'fp-p2'}, ('B', 150): {'MD1BBB-9': 'fp-b9'}}

    def bbs(self, part, args=None):
        self.bbs_calls.append((part, args))
        if not self.available:
            return None
        if part == 'mail':
            rows = self.mail_rows.get((args.get('typ'), args.get('before')), {})
            return {'items': [{'bid': bid, 'fp': fp} for bid, fp in rows.items()]}
        if part != 'hold':
            return None
        return {'items': [{'bid': bid, 'fp': fp, 'typ': 'P'} for bid, fp in self.rows.items()]}

    def bbs_hold_release(self, bids, by_call):
        return self.real.bbs_hold_release(bids, by_call)

    def bbs_mail_trash(self, bids, by_call):
        return self.real.bbs_mail_trash(bids, by_call)


class FakeTrash:
    """ BBSMailTrash of DEV-BBS (feature/bbs-mail-trash-r43): apply(bids, action, by, via) -> changed BIDs """
    def __init__(self, db):
        self.db = db

    def apply(self, bids, action, by_call, via):
        if len(bids) > HOLD_BATCH_MAX:
            raise ValueError('more than 50')
        return self.db.bbs_trash_apply(bids, action, by_call, via)


def _trash_of(db):
    """ the real BBSMailTrash of DEV-BBS over the fake DB where it is in the tree, else the stand-in """
    try:
        from bbs.bbs_trash import BBSMailTrash
    except ImportError:
        return FakeTrash(db)
    return BBSMailTrash(lambda: db)


def _trash_module():
    """ bbs/bbs_trash.py of DEV-BBS (feature/bbs-mail-trash-r43 96b575bb8); where that branch is not in the tree
    yet, a stand-in with its constants (the SysFacade imports ACT_TRASH and VIA_WEB from it) """
    try:
        import bbs.bbs_trash                                    # noqa: F401
        return {}
    except ImportError:
        return {'bbs.bbs_trash': SimpleNamespace(ACT_TRASH='trash', ACT_UNTRASH='untrash', VIA_WEB='WEB')}


class TestHoldRelease(ActHelpers, WebEnv):
    area = 'sys'

    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict('sys.modules', _trash_module())
        patcher.start()
        self.addCleanup(patcher.stop)
        self.db = user_db()
        self.db.db['MD6OPR'] = Entry(gui_role='operator', gui_pw_hash=hash_web_password(PW), blocked=False)
        self.hold_db = HoldDB(['MD1AAA-1', 'MD1BBB-2', 'MD1CCC-3', 'MD1PPP-1', 'MD1PPP-2', 'MD1BBB-9'])
        self.facade = HoldFacade(self.hold_db)
        self.api = SysApi(self.listener, SysAccounts(self.db, {'block_list': []}), self.facade)
        self.gate = self.api.actions
        self.clock = Clock()
        self.gate._clock = self.clock
        self.listener.cfg['sys_actions'] = True

    def release(self, bids, fps=None, who=None):
        cookie, csrf = who or self.login()
        fp = ','.join(fps if fps is not None else [self.facade.rows.get(b, '') for b in bids])
        return self.post(PATH, {'target': bids, 'fp': fp}, cookie, csrf)

    def test_admin_releases_with_the_hold_log_way_web(self):
        status, data = self.release(['MD1AAA-1', 'MD1CCC-3'])
        self.assertEqual((status, data), (200, {'released': ['MD1AAA-1', 'MD1CCC-3'], 'skipped': 0, 'ok': True}))
        self.assertEqual(self.hold_db.calls, [(['MD1AAA-1', 'MD1CCC-3'], 'release', 'MD1SYS', 'WEB')])
        line = self.audits()[-1][2]
        self.assertEqual((line['act'], line['result'], line['target']), (NAME_HOLD_RELEASE, 'ok', 'n=2: MD1AAA-1 MD1CCC-3'))

    def test_released_meanwhile_is_skipped_not_an_error(self):
        self.hold_db.held.discard('MD1BBB-2')                  # another sysop between check and run
        self.assertEqual(self.release(['MD1AAA-1', 'MD1BBB-2']),
                         (200, {'released': ['MD1AAA-1'], 'skipped': 1, 'ok': True}))

    def test_only_admin(self):
        for call in ('MD2VWR', 'MD6OPR'):
            self.assertEqual(self.release(['MD1AAA-1'], who=self.login(call)), (403, {'error': 403, 'key': 'role'}))
        self.assertEqual(self.hold_db.calls, [])

    def test_me_lists_the_action_only_for_admin_and_switch_on(self):
        def me(call):
            cookie, _csrf = self.login(call)
            c = self.conn()
            c.request('GET', '/api/me', headers={'Host': self.host(), 'Cookie': cookie})
            return json.loads(c.getresponse().read())['actions']
        self.assertEqual(me('MD1SYS'), [NAME_HOLD_RELEASE, NAME_MAIL_TRASH, 'login_unlock', 'rule_off', 'rule_off_guarded',
                                         'sec_unban', 'web_account_down'])
        self.assertEqual((me('MD6OPR'), me('MD2VWR')), (['rule_off', 'web_account_down'], []))
        self.listener.cfg['sys_actions'] = False
        self.assertEqual(me('MD1SYS'), [])
        self.assertEqual(self.release(['MD1AAA-1'])[0], 404)                    # off: no action at all

    def test_targets_checked(self):
        who = self.login()
        many = ['MD1X%d' % i for i in range(HOLD_BATCH_MAX + 1)]
        for bad in ([], many, ['MD1AAA-1', 'MD1AAA-1'], ['MD1 AAA'], ['A' * 13], [''], [5], 'MD1AAA-1',
                    ['MD1\x00A'], None):
            status, data = self.post(PATH, {'target': bad, 'fp': 'fp-a'}, *who)
            self.assertEqual((status, data), (400, {'error': 400, 'key': 'target'}), repr(bad)[:30])
        self.assertEqual(self.hold_db.calls, [])
        self.facade.rows.update({b: 'fp-x' for b in many[:HOLD_BATCH_MAX]})
        self.hold_db.held.update(many[:HOLD_BATCH_MAX])
        self.clock.now += ACT_WINDOW                                    # the bad tries counted in the rate too
        status, data = self.release(many[:HOLD_BATCH_MAX], who=who)            # 50: one call
        self.assertEqual((status, len(data['released'])), (200, HOLD_BATCH_MAX))
        self.assertTrue(self.audits()[-1][2]['target'].startswith('n=50: MD1X0 '))   # the count survives the cut

    def test_changed_or_gone_is_409_and_nothing_released(self):
        who = self.login()
        cases = (
            (['MD1AAA-1', 'MD1BBB-2'], ['fp-b', 'fp-a']),              # fps in the wrong order
            (['MD1AAA-1'], ['fp-old']),                                 # the row changed since the page read it
            (['MD1ZZZ-9'], ['fp-z']),                                   # no longer held
        )
        for bids, fps in cases:
            self.assertEqual(self.release(bids, fps, who=who), (409, {'error': 409, 'key': 'changed'}), bids)
        self.facade.rows['MD1BBB-2'] = ''                               # a row without fp never matches
        self.assertEqual(self.release(['MD1BBB-2'], [''], who=who)[0], 409)
        self.facade.available = False                                   # BBS not there: nothing happens
        self.assertEqual(self.release(['MD1AAA-1'], who=who)[0], 409)
        self.assertEqual(self.hold_db.calls, [])

    def test_sudo_window(self):
        who = self.login()
        self.clock.now = time.monotonic() + SUDO_WINDOW + 1    # login stamps auth_at by the real clock
        self.assertEqual(self.release(['MD1AAA-1'], who=who), (403, {'error': 403, 'key': 'sudo'}))
        self.assertEqual(self.hold_db.calls, [])

    def test_db_error_is_500_and_audited(self):
        self.hold_db.fail = OSError('db')
        self.assertEqual(self.release(['MD1AAA-1']), (500, {'error': 500, 'key': 'action_failed'}))
        self.assertEqual(self.audits()[-1][2]['result'], 'failed')

    # ------------------------------------------------------------------ B3 mails to the trash
    def trash(self, typ, before, bids, fps=None, who=None):
        cookie, csrf = who or self.login()
        rows = self.facade.mail_rows.get((typ, before), {})
        fp = ','.join(fps if fps is not None else [rows.get(b, '') for b in bids])
        return self.post('/api/act/' + NAME_MAIL_TRASH, {'target': {'typ': typ, 'before': before, 'bids': bids},
                                                          'fp': fp}, cookie, csrf)

    def test_trash_page_rows_with_way_web(self):
        who = self.login()
        self.assertEqual(self.trash('P', None, ['MD1PPP-2'], who=who),
                         (200, {'trashed': ['MD1PPP-2'], 'skipped': 0, 'ok': True}))
        self.assertEqual(self.trash('B', 150, ['MD1BBB-9'], who=who)[0], 200)        # an older page: read again
        self.assertIn(('mail', {'typ': 'B', 'before': 150}), self.facade.bbs_calls)
        self.assertEqual(self.hold_db.calls, [(['MD1PPP-2'], 'trash', 'MD1SYS', 'WEB'),
                                              (['MD1BBB-9'], 'trash', 'MD1SYS', 'WEB')])
        self.assertEqual(self.audits()[-1][2]['target'], 'B n=1: MD1BBB-9')
        self.hold_db.held.discard('MD1PPP-1')                         # held or already in the trash: DEV-BBS skips
        self.assertEqual(self.trash('P', None, ['MD1PPP-1'], who=who)[1], {'trashed': [], 'skipped': 1, 'ok': True})

    def test_trash_checks(self):
        who = self.login()
        for bad in ({'typ': 'X', 'before': None, 'bids': ['MD1PPP-1']}, {'typ': 'P', 'before': 0, 'bids': ['MD1PPP-1']},
                    {'typ': 'P', 'before': True, 'bids': ['MD1PPP-1']}, {'typ': 'P', 'before': '5', 'bids': ['MD1PPP-1']},
                    {'typ': 'P', 'before': 10 ** 12, 'bids': ['MD1PPP-1']}, {'typ': 'P', 'bids': []},
                    {'typ': 'P', 'bids': ['MD1PPP-1'], 'subject': 'x'}, ['MD1PPP-1'], None):
            self.assertEqual(self.post('/api/act/' + NAME_MAIL_TRASH, {'target': bad, 'fp': 'fp-p1'}, *who),
                             (400, {'error': 400, 'key': 'target'}), repr(bad)[:40])
        self.clock.now += ACT_WINDOW                                    # the bad tries counted in the rate too
        self.assertEqual(self.trash('B', None, ['MD1BBB-9'], ['fp-b9'], who=who)[0], 409)   # not on that page
        self.assertEqual(self.trash('P', None, ['MD1PPP-1'], ['fp-old'], who=who)[0], 409)
        self.assertEqual(self.trash('P', None, ['MD1PPP-1'], who=self.login('MD6OPR')),
                         (403, {'error': 403, 'key': 'role'}))
        self.assertEqual(self.hold_db.calls, [])

    def test_roles_match_the_table_of_dev_bbs(self):
        """ the role of each BBS action matches ROLES of bbs/bbs_web_sysop.py (DEV-BBS) where that branch is in """
        try:
            from bbs.bbs_web_sysop import ROLES
        except ImportError:
            self.skipTest('bbs/bbs_web_sysop.py (DEV-BBS) not in this tree')
        reg = self.gate.registry
        for name, key in ((NAME_HOLD_RELEASE, ('hold', 'release')), (NAME_MAIL_TRASH, ('mail', 'trash'))):
            if key in ROLES:
                self.assertEqual(reg.get(name).role, ROLES[key], name)

    def test_facade_uses_the_hold_facade_of_dev_bbs(self):
        db = HoldDB(['MD1AAA-1'])
        facade = SysFacade(popt_core=SimpleNamespace(get_bbs=lambda: SimpleNamespace(get_hold=lambda: BBSHold(db))))
        self.assertEqual(facade.bbs_hold_release(('MD1AAA-1', 'MD1BBB-2'), 'MD1SYS'), ['MD1AAA-1'])
        self.assertEqual(db.calls, [(['MD1AAA-1', 'MD1BBB-2'], 'release', 'MD1SYS', 'WEB')])
        with self.assertRaises(LookupError):                            # no core: raised, the gate answers 500
            SysFacade().bbs_hold_release(['MD1AAA-1'], 'MD1SYS')


class TestHoldPage(unittest.TestCase):
    ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web', 'static', 'sys')

    def read(self, name):
        with open(os.path.join(self.ROOT, name), encoding='utf-8') as f:
            return f.read()

    def test_release_asks_and_the_password_never_in_the_page_state(self):
        js, html = self.read('sys.js'), self.read('index.html')
        self.assertIn("path.indexOf('/api/act/') === 0) { opt.headers['X-Act'] = '1'; }", js)
        self.assertIn('window.confirm(text)', js)                       # the question before every release
        self.assertIn("act('bbs_hold_release', bids, fps,", js)
        self.assertIn('<input id="sudo-pw" type="password"', html)
        # cleared before it is sent; W2 (PRIO 100): the same form sends to /api/sudo or the facade's step-up
        self.assertIn("$('sudo-pw').value = '';\n    api('POST', pendingWay", js)
        self.assertEqual(set(re.findall(r"pendingWay = '([^']+)'", js)), {'/api/sudo', '/api/ui/step_up'})
        self.assertIn('id="sel-acts" hidden', html)                     # only when /api/me offers the action
        self.assertIn("actions.indexOf(SEL_ACT[bbsPart][0]) >= 0", js)
        self.assertIn("act('bbs_mail_trash', { typ: bbsPart, before: bbsBefore, bids: bids }", js)
        self.assertNotRegex(js, r'del_trash|untrash|delete_final')                # F2: never a final delete
        self.assertNotRegex(js, r'innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(')


if __name__ == '__main__':
    unittest.main()
