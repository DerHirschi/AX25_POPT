"""
SECURITY>BBS-139: bbs.netx_state for the remote GUI (admin; a network admin reaches it already as a local_only name,
N172 / net_admin). The conditions of the release as tests:
1. the keys of the answer are a fixed list - a new field turns this test red and must be added on purpose; no value
   looks like host:port or an IP address (throttle included)
2. over the real line (GuiListener on loopback, real login): admin gets the answer and has it in the login list,
   operator and viewer are refused for the role
Calls MD<n>xxx, addresses invented (RFC 5737 / 10.0.0.x only in the counter tests).
"""
import cli  # noqa: F401  (import order)
import re
import shutil
import tempfile
import time
import unittest
from unittest import mock

import bbs.bbs_ui_port_settings  # noqa: F401  (registers bbs.netx_state)
from bbs import bbs_netx as nx
from bbs import bbs_netx_send as ns
from test_gui_listener_loopback_r66 import Env
from test_gui_net_api_r66 import PW

TOP = {'box', 'partners', 'reader', 'sender', 'auto_changes'}    # R83 A6 stage 2 (3.6.2): calls, ids, times
PARTNER = {'call', 'keys', 'popt', 'version', 'capable', 'sid_known', 'sendable', 'kinds', 'throttle',
           'wp'}                                                  # R83 P120 (f)
BOX = {'netx_tell_ip_links', 'netx_change_update', 'netx_change_quiet_min', 'wp_ask'}     # R83 F5
WP = {'out', 'interval', 'last', 'rx', 'ask_auto'}                 # R83 P120 (f): no address, no text
PKEYS = {'netx', 'netx_routes', 'netx_links', 'netx_udb', 'netx_interval'}
KIND = {'seq', 'ts'}
THROTTLE = {'last_change', 'sent_day', 'sent_n'}
READER = {'stored', 'damaged'}
SENDER = {'whole', 'delta', 'went_back', 'ip_dropped', 'no_seq', 'not_queued', 'wp_joined', 'wp_alone', 'udb',
          'udb_none'}
_ADDR = re.compile(r'(?:\d{1,3}\.){3}\d{1,3}|\[?[0-9a-fA-F:]*:[0-9a-fA-F:]+\]?:\d+|[A-Za-z0-9.-]+:\d{2,5}\Z')


def _values(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield str(k)
            yield from _values(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from _values(v)
    else:
        yield str(obj)


def looks_like_address(text: str) -> bool:
    return bool(_ADDR.search(text))


def box_with_state():
    """ a BBS with two partners, one run sent (kinds, throttle) and the reader / sender counts """
    from bbs.bbs_main import BBS
    from bbs.bbs_partner_sid import PartnerSid
    folder = tempfile.mkdtemp()
    b = object.__new__(BBS)
    b._logTag = 't '
    b._pms_cfg = {'user': 'MD2BBX', 'netx_change_update': True}
    b._own_bbs_address = 'MD2BBX.#AB.DEU.EU'
    b._fwd_cfg = {'MD9BBS': {'netx': True, 'netx_routes': True, 'regio': '#CD.DEU.EU'},
                  'MD8BBS': {'regio': '#CD.DEU.EU'}}
    sid = b._partner_sid = PartnerSid(folder, persist=False)
    sid.note('MD9BBS', 'PoPTBOX', '2.127.101')
    now = time.time()
    sender = b._netx_sender = ns.Sender(ns.SendState(folder, persist=False), nx.SeqStore(folder, persist=False),
                                        {'call': 'MD2BBX', 'bbs': 'MD2BBX.#AB.DEU.EU', 'sw': 'PoPT/2.127.101'})
    sender.send_now('MD9BBS', b._fwd_cfg['MD9BBS'], lambda k: ([('MD3BBS', 'B', 'MD3BBS', 1, 0, 5)], False),
                    lambda c: None, lambda *a: True, now=now)
    sender._state.partner('MD9BBS')['throttle'] = {'last_change': now, 'sent_day': '2026-12-30', 'sent_n': 1}
    b._netx_reader = mock.Mock(counts={'stored': 3, 'damaged': 0})
    return b, folder


class Keys(unittest.TestCase):
    def setUp(self):
        self.box, folder = box_with_state()
        self.addCleanup(shutil.rmtree, folder, True)
        self.st = self.box.netx_state()

    def test_fixed_list(self):
        st = self.st
        self.assertEqual(set(st), TOP)
        self.assertEqual(set(st['box']), BOX)
        self.assertEqual(set(st['reader']), READER)
        self.assertEqual(set(st['sender']), SENDER)
        self.assertEqual([p['call'] for p in st['partners']], ['MD8BBS', 'MD9BBS'])
        for p in st['partners']:
            with self.subTest(call=p['call']):
                self.assertEqual(set(p), PARTNER)
                self.assertEqual(set(p['wp']), WP)
                self.assertTrue(all(isinstance(p['wp'][k], (float, int)) for k in ('last', 'rx')))
                self.assertIn(p['wp']['out'], ('off', 'on', 'auto'))
                self.assertIsInstance(p['wp']['ask_auto'], bool)
                self.assertEqual(set(p['keys']), PKEYS)
                self.assertLessEqual(set(p['throttle']), THROTTLE)
                for kind, val in p['kinds'].items():
                    self.assertIn(kind, ('routes', 'links'))
                    self.assertEqual(set(val), KIND)
        md9 = st['partners'][1]
        self.assertEqual(set(md9['throttle']), THROTTLE)                  # the throttle really in the test
        self.assertEqual(set(md9['kinds']), {'routes'})

    def test_no_value_looks_like_an_address(self):
        found = [v for v in _values(self.st) if looks_like_address(v)]
        self.assertEqual(found, [], found)

    def test_counter_test_of_the_check(self):
        for text in ('10.0.0.5', '192.0.2.7:10093', 'box.example:10094', '[2001:db8::1]:10095'):
            with self.subTest(text=text):
                self.assertTrue(looks_like_address(text))
        for text in ('2.127.101', 'MD2BBX', '2026-12-30', '1798588614.05', 'MD2BBX.#AB.DEU.EU', 'weekly'):
            with self.subTest(text=text):
                self.assertFalse(looks_like_address(text))

    def test_the_answer_goes_over_the_wire(self):
        from core.ui_port.wire import dumps, loads
        from bbs.bbs_ui_port_center import plain_out
        self.assertEqual(loads(dumps(plain_out(self.st))), plain_out(self.st))


ROLES = {'viewer': 'MD4VIE', 'operator': 'MD4OPE', 'admin': 'MD4ADM'}


class Wire(Env):
    """ the real listener and login: only admin gets bbs.netx_state """
    # the password check can take longer than the harness's 2 s in a busy test process (GUI tests before it)
    extra = {'login_deadline_s': 10.0, 'head_timeout': 10.0, 'body_timeout': 10.0}

    def setUp(self):
        super().setUp()
        for role, call in ROLES.items():
            self.acc.users[call] = [role, PW, 'h-' + role, False]
        self.box, folder = box_with_state()
        self.addCleanup(shutil.rmtree, folder, True)
        self.core.get_bbs = lambda: self.box

    def query(self, call):
        c = self.conn()
        self.addCleanup(c.close)
        status, a, _ = self.login(c, call=call)
        self.assertEqual(status, 200, a)
        for _ in range(40):
            status, b, _ = self.send(c, 'POST', '/gui/v1/query', {'name': 'bbs.netx_state'}, a['token'])
            if status not in (429, 504):        # 504: the core round was late (a busy test process)
                return status, b
            time.sleep(0.25)
        return status, b

    def listed(self, call):
        c = self.conn()
        self.addCleanup(c.close)
        status, a, _ = self.login(c, call=call)
        self.assertEqual(status, 200, a)
        return 'bbs.netx_state' in (a.get('queries') or ())

    def test_in_the_login_list_of_admin_only(self):
        """ the remote GUI asks only what the login lists (has_query): admin yes, operator and viewer no """
        self.assertTrue(self.listed(ROLES['admin']))
        self.assertFalse(self.listed(ROLES['operator']))
        self.assertFalse(self.listed(ROLES['viewer']))

    def test_admin_gets_it(self):
        status, b = self.query(ROLES['admin'])
        self.assertEqual(status, 200, b)
        text = repr(b)
        self.assertIn('MD9BBS', text)
        self.assertIn('capable', text)

    def test_operator_and_viewer_refused(self):
        for role in ('operator', 'viewer'):
            with self.subTest(role=role):
                status, b = self.query(ROLES[role])
                self.assertIn(status, (401, 403), (role, b))
                self.assertNotIn('MD9BBS', repr(b))
                self.assertNotIn('unknown', repr(b))          # refused for the role, not as unknown


if __name__ == '__main__':
    unittest.main()
