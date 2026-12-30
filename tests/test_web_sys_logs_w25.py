"""
PRIO 100 W2-5 (berichte/PLAN_P100_W2W3_R83.md W2-5): logs and audit in System-Web - the end of the security
system's audit and event archive (facade query security.archive), masked and page by page.

- views 'Audit' and 'Sicherheits-Ereignisse': one facade query as two views (web/sys_views ALIASES); the kind and
  'since' are the bridge's, the page sends only the core's cursor (until, skip) - another key or type: 400;
- masks: no IPv4 / IPv6 address in plain in the answer, and no host name under the security system's address keys
  (peer, src, target ...; inside free texts only addresses: net_mask), also where the facade answered plain (a
  remote admin with secrets_plain); a mask that cannot run shows '***' (fail closed);
- at most PAGE_ROWS rows and at most 192 KiB per answer, also for a full archive page of the core (its budget);
- a slow read (job): its job_done comes as the view of the alias, masked;
- the views are offered only with security.archive in the login's queries.
Gegenprobe: with mask_addresses returning the text as it is, test_no_address_in_plain is red.
Calls MD<n>xxx, addresses RFC 5737 / RFC 3849.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import time
import unittest
from unittest import mock

from core.ui_port import queries
from test_web_sys_bridge_w2 import W2Env
from web import sys_bridge, sys_views

V4, V6, HOST = '198.51.100.23', '2001:db8::17', 'gw.example.net'


def audit_rows(n, detail=''):
    now = time.time()
    return [{'t': now - n + i, 'service': 'web', 'action': 'login_ok', 'call': 'MD1ABC', 'ip': V4,
             'detail': {'via': f'{V6} {detail}', 'peer': HOST, 'n': i}} for i in range(n)]


class LogEnv(W2Env):
    def setUp(self):
        super().setUp()
        self.answer = {'rows': audit_rows(3), 'more': False, 'until': None, 'skip': 0}
        self.args = []
        patcher = mock.patch.dict(queries.QUERIES)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.register(slow=False)

    def register(self, slow):
        queries.QUERIES.pop('security.archive', None)

        def archive(core, kind, since, until=None, skip=0):
            self.args.append({'kind': kind, 'since': since, 'until': until, 'skip': skip})
            return self.answer
        queries.query('security.archive', role='admin', local_only=True, slow=slow,
                      args={'kind': str, 'since': float, 'until': (float, None), 'skip': (int, 0)})(archive)

    def view(self, sess, name='sec.audit', offset=0, args=None):
        body = {'name': name, 'offset': offset}
        if args is not None:
            body['args'] = args
        return self.bridge.query(self.req(sess, body))


class TestLogViews(LogEnv):
    def test_no_address_in_plain(self):
        sess = self.admin()
        resp = self.view(sess)
        self.assertEqual(resp.status, 200, resp.body)
        text = resp.body.decode('utf-8')
        for plain in (V4, V6, HOST):
            self.assertNotIn(plain, text)
        view = self.body(resp)['view']
        self.assertEqual(view['cols'][:3], ['Zeit', 'Dienst', 'Aktion'])
        self.assertEqual(len(view['rows']), 3)
        self.assertTrue(view['rows'][0][4].startswith('***'))           # the address column: a token
        self.assertIn('"n": 2', view['rows'][0][5])                     # newest first

    def test_kind_and_since_are_the_bridges_the_page_sends_only_the_cursor(self):
        sess = self.admin()
        self.assertEqual(self.view(sess).status, 200)
        self.assertEqual(self.view(sess, 'sec.events').status, 200)
        self.assertEqual([a['kind'] for a in self.args], ['audit', 'events'])
        self.assertAlmostEqual(self.args[0]['since'], time.time() - sys_bridge.ALIAS_SINCE_DAYS * 86400, delta=60)
        self.assertEqual(self.view(sess, args={'until': 1700000000.5, 'skip': 4}).status, 200)
        self.assertEqual((self.args[-1]['until'], self.args[-1]['skip'], self.args[-1]['kind']),
                         (1700000000.5, 4, 'audit'))
        for args in ({'kind': 'events'}, {'since': 0.0}, {'until': 'x'}, {'until': True}, {'skip': -1},
                     {'skip': 1.5}, {'match': 'web'}):
            with self.subTest(args=args):
                resp = self.view(sess, args=args)
                self.assertEqual((resp.status, self.body(resp)['key']), (400, 'args'))
        self.assertEqual(len(self.args), 3)

    def test_a_full_archive_page_stays_under_192_kib(self):
        sess = self.admin()
        # a full page of the core: as many rows as its byte budget takes (security_ui_window.BUDGET, about 170 KB)
        self.answer = {'rows': audit_rows(850, 'x' * 8), 'more': True, 'until': 1700000000.0, 'skip': 1}
        seen, offset = 0, 0
        while True:
            resp = self.view(sess, offset=offset)
            self.assertEqual(resp.status, 200)
            self.assertLessEqual(len(resp.body), 192 * 1024)
            view = self.body(resp)['view']
            self.assertLessEqual(len(view['rows']), sys_views.PAGE_ROWS)
            seen += len(view['rows'])
            if not view['more']:
                break
            self.assertNotIn('cursor', view)                            # inside the core's page: by offset
            offset = view['offset'] + len(view['rows'])
        self.assertEqual(seen, 850)
        self.assertEqual(view['cursor'], {'until': 1700000000.0, 'skip': 1})     # then the core's next page

    def test_a_slow_read_comes_as_the_view_of_the_alias(self):
        self.register(slow=True)
        sess = self.admin()
        resp = self.view(sess)
        self.assertEqual(resp.status, 200, resp.body)
        self.assertIsNotNone(self.body(resp).get('job_id'))
        done = []
        for _ in range(60):
            done = [e for e in self.events(sess) if e['kind'] == 'job_done' and 'view' in e['f']]
            if done:
                break
        self.assertEqual(len(done), 1)
        view = done[0]['f']['view']
        self.assertEqual(view['cols'][2], 'Aktion')
        text = str(view)
        for plain in (V4, V6, HOST):
            self.assertNotIn(plain, text)

    def test_offered_only_with_the_archive_query(self):
        names = [v['name'] for v in sys_views.views_for('admin', ['security.archive'])]
        self.assertTrue({'ui_audit', 'ui_sec_events'} <= set(names))
        names = [v['name'] for v in sys_views.views_for('admin', ['security.lines'])]
        self.assertFalse({'ui_audit', 'ui_sec_events'} & set(names))


class TestMask(unittest.TestCase):
    def test_mask_fails_closed(self):
        with mock.patch('core.security.net_mask.mask_text', side_effect=RuntimeError):
            self.assertEqual(sys_views.mask_addresses(f'from {V4}'), '***')
        self.assertNotIn(V4, sys_views.mask_addresses(f'from {V4}'))
        self.assertEqual(sys_views.mask_addresses('login_ok 12:30:45'), 'login_ok 12:30:45')
        with mock.patch('core.security.net_mask.mask', side_effect=RuntimeError):
            self.assertIsNone(sys_views.mask_row({'ip': V4}))

    def test_every_alias_names_a_real_read_only_query(self):
        from core.ui_port import areas
        areas.load()
        from web.sys_views.areas import READ_SIDE_EFFECTS
        for name, (real, _fixed, cursor) in sys_views.ALIASES.items():
            with self.subTest(name=name):
                self.assertIn(real, queries.QUERIES)
                self.assertNotIn(real, READ_SIDE_EFFECTS)
                self.assertIn(name, sys_views.FORMATS)
                self.assertTrue(set(cursor) <= set(queries.QUERIES[real].args))


if __name__ == '__main__':
    unittest.main()
