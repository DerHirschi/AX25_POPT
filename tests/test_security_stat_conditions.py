import cli  # noqa: F401  (import order: avoids circular imports)
"""
Security statistics provider, states NOW (C6, doc/specs/statistics_provider.txt section 10): every open notice is a
Condition, 'seen' from the statistics/audit window goes to the security system's own acknowledgement (one state).
B-0318: an error acknowledges nothing. All notices, calls and addresses are invented.
"""
import unittest

from core.security import stat_provider as sp
from core.security.stat_provider import SecurityStatProvider

NEEDS_HUB = unittest.skipIf(sp.Condition is None, 'statistics hub without conditions (feature/statistik 20d76c23)')


class Admin:
    def __init__(self, sec):
        self.sec = sec
        self.calls = []
        self.fail = False

    def notice_state(self, ids, state, who=''):
        self.calls.append((list(ids), state, who))
        if self.fail:
            raise RuntimeError('store broken')
        done = []
        for ntc in self.sec.notices:
            if ntc['id'] in ids and ntc['state'] != state:
                ntc['state'] = state
                done.append(ntc['id'])
        return done


class Sec:
    active = True

    def __init__(self):
        self.notices = [
            {'id': 1, 'state': 'open', 'severity': 'alarm', 'first': 100.0, 'text_key': 'sec_ntc_cfg_import_weaker',
             'args': {'n': 2, 'paths': 'security.x'}, 'text': '', 'kind': 'import_weaker'},
            {'id': 2, 'state': 'open', 'severity': 'warn', 'first': 200.0, 'text_key': '',
             'args': {}, 'text': 'MD1ABC seen from 192.0.2.7', 'kind': 'own_call'},
            {'id': 3, 'state': 'seen', 'severity': 'warn', 'first': 50.0, 'text_key': '', 'args': {}, 'text': 'x'},
            {'id': 4, 'state': 'done', 'severity': 'info', 'first': 60.0, 'text_key': '', 'args': {}, 'text': 'y'},
            {'id': 5, 'state': 'open', 'severity': 'odd', 'first': 0, 'text_key': '', 'args': {}, 'text': ''},
        ]
        self.admin = Admin(self)
        self.broken = False

    def snapshot(self):
        if self.broken:
            raise RuntimeError('snapshot broken')
        return {'notices': [dict(n) for n in self.notices]}


class TestConditions(unittest.TestCase):

    def setUp(self):
        self.sec = Sec()
        self.prov = SecurityStatProvider(lambda: self.sec, clock=lambda: 1000.0)

    @NEEDS_HUB
    def test_open_notices_only(self):
        conds = {c.key: c for c in self.prov.conditions()}
        self.assertEqual(sorted(conds), ['notice:1', 'notice:2', 'notice:5'])
        one = conds['notice:1']
        self.assertEqual((one.title_key, one.severity, one.since, one.entity_id),
                         ('sec_ntc_cfg_import_weaker', 'alarm', 100.0, None))
        self.assertEqual(one.args['n'], 2)
        self.assertEqual(one.open, ['security', 'notices', '1'])

    @NEEDS_HUB
    def test_plain_text_and_odd_values(self):
        conds = {c.key: c for c in self.prov.conditions()}
        self.assertEqual(conds['notice:2'].title_key, 'sec_ntc_plain')
        self.assertEqual(conds['notice:2'].args, {'text': 'MD1ABC seen from 192.0.2.7'})
        self.assertEqual(conds['notice:5'].severity, 'warn')      # unknown severity: never hidden as info
        self.assertIsNone(conds['notice:5'].since)

    @NEEDS_HUB
    def test_inactive_security_gives_nothing(self):
        self.sec.active = False
        self.assertEqual(self.prov.conditions(), [])

    def test_ack_own_keys_only(self):
        self.assertTrue(self.prov.acks)
        done = self.prov.ack(['notice:1', 'notice:3', 'silent:3', 'notice:x', 'notice:', ''], who='Statistik')
        self.assertEqual(done, 1)                                   # 3 was seen already
        self.assertEqual(self.sec.admin.calls, [([1, 3], 'seen', 'Statistik')])
        self.assertEqual(self.sec.notices[0]['state'], 'seen')

    def test_ack_without_own_keys_touches_nothing(self):
        self.assertEqual(self.prov.ack(['silent:3', 'ports:1']), 0)
        self.assertEqual(self.prov.ack([]), 0)
        self.assertEqual(self.sec.admin.calls, [])

    def test_ack_error_acknowledges_nothing(self):
        """ B-0318: a failing store never counts as acknowledged; logged, not raised """
        self.sec.admin.fail = True
        with self.assertLogs(level='WARNING'):
            self.assertEqual(self.prov.ack(['notice:1'], who='Statistik'), 0)
        self.assertEqual(self.sec.notices[0]['state'], 'open')

    @NEEDS_HUB
    def test_ack_removes_from_conditions(self):
        self.prov.ack(['notice:1'], who='GUI')
        self.assertNotIn('notice:1', [c.key for c in self.prov.conditions()])

    def test_plain_text_key_exists(self):
        from cfg.string_tab_security import _DE_EN, _OTHER
        self.assertEqual(_DE_EN['sec_ntc_plain'], ('{text}', '{text}'))
        self.assertEqual(len(_OTHER['sec_ntc_plain']), len(_OTHER['sec_ntc_cfg_import_weaker']))


@NEEDS_HUB
class TestThroughHub(unittest.TestCase):
    """ the hub of feature/statistik: worst first, ack at the owner, a broken snapshot gives nothing """

    def setUp(self):
        from core.statistics.hub import StatisticsHub
        self.sec = Sec()
        self.hub = StatisticsHub(factories=[])
        self.hub.register(SecurityStatProvider(lambda: self.sec, clock=lambda: 1000.0))

    def test_hub_order_and_ack(self):
        rows = self.hub.conditions('security')
        self.assertEqual([c.key for _, c in rows][0], 'notice:1')   # alarm first
        self.assertTrue(self.hub.can_ack('security'))
        self.assertEqual(self.hub.ack('security', ['notice:2'], who='Statistik'), 1)
        self.assertEqual(self.sec.admin.calls[-1], ([2], 'seen', 'Statistik'))
        self.assertEqual(self.hub.conditions('security', public_only=True), [])   # sysop area

    def test_broken_snapshot_gives_nothing(self):
        self.sec.broken = True
        with self.assertLogs(level='WARNING'):
            self.assertEqual(self.hub.conditions('security'), [])


if __name__ == '__main__':
    unittest.main()
