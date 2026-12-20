"""
Security Center C2: notices with acknowledgement - core/security/notices.py, engine (alerts become notices,
notices.json), API sec.notice, admin.notice_state (audited), GUI model and tab. IPs from RFC 5737, calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import json
import os
import shutil
import tempfile
import unittest

from core.security.admin import SecurityAdmin
from core.security.api import NullSecurity, SecurityAPI
from core.security.notices import Notices
from tests.test_security_core import Clock, make_engine

IP = '198.51.100.31'


class TestNotices(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.n = Notices(self.clock, keep_days=30, max_notices=5)

    def test_same_key_is_counted_and_reopened(self):
        a = self.n.add('bbs', 'login_fail', text='x', ref='call:MD1ABC')
        b = self.n.add('bbs', 'login_fail', text='y', ref='call:MD1ABC', severity='alarm')
        self.assertEqual(a, b)
        ent = self.n.get(a)
        self.assertEqual((ent['count'], ent['text'], ent['severity']), (2, 'y', 'alarm'))
        self.assertEqual(self.n.set_state([a], 'done', 'GUI'), [a])
        self.assertEqual(self.n.count('open'), 0)
        self.n.add('bbs', 'login_fail', ref='call:MD1ABC')
        self.assertEqual((self.n.get(a)['state'], self.n.get(a)['count']), ('open', 3))
        self.assertNotEqual(self.n.add('bbs', 'login_fail', ref='call:MD2XYZ'), a)

    def test_prune_and_trim(self):
        ids = [self.n.add('x', 'k', ref=str(i)) for i in range(5)]
        self.n.set_state(ids[:2], 'done')
        self.n.set_state(ids[2:3], 'seen')
        self.n.add('x', 'k', ref='new')                                   # 6 > 5: one done one goes
        self.assertEqual(len(self.n), 5)
        self.assertIsNone(self.n.get(ids[0]))
        self.clock.add(31 * 86400)
        self.assertEqual(self.n.prune(), 2)                               # done + seen, older than 30 days
        self.assertEqual(self.n.count('open'), 3)

    def test_bad_input_and_roundtrip(self):
        self.assertEqual(self.n.set_state(['x', 999], 'seen'), [])
        self.assertEqual(self.n.set_state([1], 'nonsense'), [])
        nid = self.n.add('x', 'k', args={f'a{i}': 'v' * 500 for i in range(40)}, severity='bogus')
        ent = self.n.get(nid)
        self.assertEqual(ent['severity'], 'warn')
        self.assertLessEqual(len(ent['args']), 12)
        data = json.loads(json.dumps(self.n.to_dict()))
        other = Notices(self.clock)
        other.load_dict(data)
        self.assertEqual(other.get(nid)['args'], ent['args'])
        self.assertGreater(other.add('y', 'k'), nid)
        other.load_dict({'items': [{'id': 'bad'}, {'id': 3, 'state': 'nope', 'severity': 'warn'}]})
        self.assertEqual(len(other), 0)


class TestEngine(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_sec_')
        self.clock = Clock()
        self.eng = make_engine(self.clock, self.dir)
        self.admin = SecurityAdmin(self.eng)
        self.api = SecurityAPI(self.eng, self.admin)

    def tearDown(self):
        self.eng.store.stop()
        self.eng.f2b.set_enabled(False)
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_alert_becomes_notice_and_file(self):
        for _ in range(25):
            self.eng.report('cli', IP, 'cmd_unknown', 2)
        self.eng.pump()
        notices = self.eng.notices.list()
        self.assertTrue(notices)
        self.assertEqual((notices[0]['kind'], notices[0]['ref']), ('alert', f'ip:{IP}'))
        self.eng._save(force=True)
        self.assertTrue(os.path.exists(os.path.join(self.dir, 'notices.json')))
        snap = self.eng.publish_snapshot()
        self.assertEqual(snap['status']['notices_open'], len(notices))

    def test_api_notice_and_acknowledge_audited(self):
        nid = self.api.notice('bbs', 'login_fail', text='3 failed logins', severity='warn', ref='call:MD1ABC')
        self.assertGreater(nid, 0)
        self.assertEqual(self.admin.notice_state([nid], 'seen', who='CLI MD8TES'), [nid])
        rec = self.eng._audit[-1]
        self.assertEqual((rec['service'], rec['action'], rec['call']), ('cli', 'notice_seen', 'MD8TES'))
        self.assertEqual(NullSecurity().notice('bbs', 'x'), 0)

    def test_keep_days_configurable(self):
        self.assertEqual(self.eng.notices.keep_days, 30)
        self.admin.update(save=False, notice_keep_days=7)
        self.assertEqual(self.eng.notices.keep_days, 7)
        self.assertTrue(self.admin.update(save=False, notice_keep_days=0))   # out of range: refused
        self.assertEqual(self.eng.notices.keep_days, 7)

    def test_state_for_status_icon(self):
        st = self.api.state()
        self.assertEqual((st['level'], st['notices_open']), ('ok', 0))
        self.assertTrue(self.api.is_active())
        gen = st['generation']
        self.api.notice('bbs', 'x', text='t', severity='warn')
        self.assertEqual(self.api.state()['level'], 'warn')
        nid = self.api.notice('bbs', 'y', text='t', severity='alarm')
        st = self.api.state()
        self.assertEqual((st['level'], st['notices_alarm'], st['notices_open']), ('alarm', 1, 2))
        self.assertGreater(st['generation'], gen)
        self.admin.notice_state([nid], 'done')
        self.assertEqual(self.api.state()['level'], 'warn')
        self.admin.update(save=False, enabled=False)
        self.assertEqual(self.api.state()['level'], 'off')
        self.assertFalse(self.api.is_active())
        self.assertEqual(NullSecurity().state()['level'], 'none')
        self.assertFalse(NullSecurity().is_active())

    def test_notice_never_raises(self):
        self.assertEqual(self.api.notice('x', 'y', args=object()), 0)


class TestModel(unittest.TestCase):
    def test_rows_text_and_target(self):
        from gui.security import model
        notices = [{'id': 2, 'state': 'open', 'severity': 'alarm', 'last': 1, 'count': 3, 'area': 'security',
                    'text_key': 'sec_ntc_alert', 'text': 'r', 'args': {'rule': 'flood', 'ip': IP, 'service': 'axip'}},
                   {'id': 1, 'state': 'done', 'severity': 'info', 'last': 0, 'count': 1, 'area': 'bbs',
                    'text': 'plain', 'text_key': '', 'args': {}}]
        s = {'sec_ntc_alert': 'A {rule} {ip} {service}: {text}'}.get
        rows = model.notice_rows(notices, s=lambda k: s(k, k))
        self.assertEqual([r[0] for r in rows], ['2'])
        self.assertEqual(rows[0][1][5], f'A flood {IP} axip: r')
        self.assertEqual(rows[0][2], ('login',))
        self.assertEqual(len(model.notice_rows(notices, s=lambda k: k, with_done=True)), 2)
        self.assertEqual(model.notice_text({'text_key': 'sec_ntc_alert', 'args': {}, 'text': 't'},
                                           s=lambda k: s(k, k)), 't')       # missing args: plain text
        self.assertEqual(model.notice_target(f'ip:{IP}'), ('events', {'search': IP, 'service': ''}))
        self.assertEqual(model.notice_target('call:MD1ABC'), ('calls', {'call': 'MD1ABC'}))
        self.assertIsNone(model.notice_target('nothing'))


if __name__ == '__main__':
    unittest.main()
