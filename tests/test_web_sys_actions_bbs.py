""" System-Web stage B2: release held BBS mails (web/sys_actions_bbs.py; KOORDINATION R43 F3: admin only, question,
audit, off by default). Through the real ActionGate, the real SysApi and the real BBSHold over a fake DB.
Calls MD<n>xxx, addresses RFC 5737, ports 0 (the OS picks one). """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import json
import os
import unittest
from types import SimpleNamespace

from bbs.bbs_hold import BBSHold
from web.api_sys import SysApi
from web.auth import hash_web_password
from web.sys_actions import ACT_WINDOW, SUDO_WINDOW
from web.sys_actions_bbs import HOLD_BATCH_MAX, NAME_HOLD_RELEASE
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
        self.real = SysFacade(popt_core=SimpleNamespace(get_bbs=lambda: SimpleNamespace(get_hold=lambda: BBSHold(db))))

    def bbs(self, part, args=None):
        self.bbs_calls.append((part, args))
        if part != 'hold' or not self.available:
            return None
        return {'items': [{'bid': bid, 'fp': fp, 'typ': 'P'} for bid, fp in self.rows.items()]}

    def bbs_hold_release(self, bids, by_call):
        return self.real.bbs_hold_release(bids, by_call)


class TestHoldRelease(ActHelpers, WebEnv):
    area = 'sys'

    def setUp(self):
        super().setUp()
        self.db = user_db()
        self.db.db['MD6OPR'] = Entry(gui_role='operator', gui_pw_hash=hash_web_password(PW), blocked=False)
        self.hold_db = HoldDB(['MD1AAA-1', 'MD1BBB-2', 'MD1CCC-3'])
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
        self.assertEqual(me('MD1SYS'), [NAME_HOLD_RELEASE])
        self.assertEqual((me('MD6OPR'), me('MD2VWR')), ([], []))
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
        self.clock.now += SUDO_WINDOW + 1
        self.assertEqual(self.release(['MD1AAA-1'], who=who), (403, {'error': 403, 'key': 'sudo'}))
        self.assertEqual(self.hold_db.calls, [])

    def test_db_error_is_500_and_audited(self):
        self.hold_db.fail = OSError('db')
        self.assertEqual(self.release(['MD1AAA-1']), (500, {'error': 500, 'key': 'action_failed'}))
        self.assertEqual(self.audits()[-1][2]['result'], 'failed')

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
        self.assertIn("act('bbs_hold_release', bids, fp,", js)
        self.assertIn('<input id="sudo-pw" type="password"', html)
        self.assertIn("$('sudo-pw').value = '';\n    api('POST', '/api/sudo'", js)   # cleared before it is sent
        self.assertIn('id="hold-acts" hidden', html)                    # only when /api/me offers the action
        self.assertIn("actions.indexOf('bbs_hold_release') >= 0", js)
        self.assertNotRegex(js, r'innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(')


if __name__ == '__main__':
    unittest.main()
